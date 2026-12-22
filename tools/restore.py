"""Stage selected VoidDeck data in new Docker volumes and switch only after confirmation."""
import json
import os
from pathlib import Path
import re
import tarfile
import tempfile

from maintenance import BASE, ROOT, WORK, Maintenance, digest, docker, image_id, require, verify_files
from restore_volume import normal, unpack

PARTS = {"profile": "登录资料及个人目录", "work": "工作文件", "proxy": "上游和构建代理"}
SLOTS = {"/config": "profile", **{dst: key.lower() for dst, key in WORK.items()}}


def snapshots():
    return sorted((p for p in BASE.iterdir() if p.is_dir() and not p.is_symlink()
                   and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", p.name)
                   and all((p / n).is_file() for n in ("SHA256SUMS", "volumes.tar.gz", "settings.tar.gz"))),
                  key=lambda p: p.stat().st_mtime, reverse=True)


def select(args):
    folders = snapshots()
    require(folders, "未找到备份。请将完整备份目录复制到 " + str(BASE))
    if args.list or not args.snapshot:
        print("备份目录", BASE)
        for i, path in enumerate(folders, 1):
            print(f"  {i}. {path.name}  {path.joinpath('volumes.tar.gz').stat().st_size/2**20:.1f} MiB")
        if args.list:
            return
        answer = input("选择备份编号（回车取消） ").strip()
        require(answer.isdecimal() and 1 <= int(answer) <= len(folders), "已取消，未修改目标。")
        folder = folders[int(answer)-1]
    else:
        folder = BASE / args.snapshot
        require(folder in folders and folder.name == args.snapshot, "无效的备份目录名。")
    verify_files(folder)
    return folder


def source_info(folder):
    meta = folder / "manifest.json"
    if meta.is_file():
        header = json.loads(meta.read_text(encoding="utf-8"))
        engine, project, _ = header["scope"]
        roots = header.get("restore_paths")
        if roots is None:
            roots = {"/config": "config"}
            for dest, key in WORK.items():
                prefix = "volumes/" + project + "_scratch-" + key.lower()
                if prefix in header["paths"]:
                    roots[dest] = prefix
        arch = header.get("architecture")
    else:
        # First manual backup uses the original volume names as top level directories.
        # Early archives carry the original Docker names in a mount inventory.
        # Use that inventory even if the source project has since been renamed.
        volumes = {}
        inventory = folder / "mounts"
        if inventory.is_file() and not inventory.is_symlink():
            for line in inventory.read_text(encoding="utf-8").splitlines():
                fields = line.split()
                if len(fields) == 3 and fields[1] in SLOTS and fields[2] == "true":
                    volumes[fields[1]] = fields[0]
        engine, arch = None, None
        project = volumes.get("/config", "voiddeck_config").removesuffix("_config")
        roots = volumes or {"/config": "voiddeck_config", **{
            dst: "voiddeck_scratch-" + key.lower() for dst, key in WORK.items()}}
    require(isinstance(roots, dict) and "/config" in roots and set(roots) <= set(SLOTS)
            and len(set(roots.values())) == len(roots), "备份卷映射无效。")
    for path in roots.values():
        require(re.fullmatch(r"(?:volumes/|shared/)?[a-zA-Z0-9][a-zA-Z0-9_.-]*", path),
                "无效的卷目录名。")
    return engine, project, arch, roots


def settings(folder):
    values = {}
    with tarfile.open(folder / "settings.tar.gz") as archive:
        for member in archive:
            name = Path(member.name).name
            if name not in (".env", "sing-box.json"):
                continue
            require(name not in values and member.isfile() and member.size < 2**20,
                    "代理配置文件重复、过大或类型异常。")
            values[name] = archive.extractfile(member).read().decode("utf-8-sig")
    return values


def upstream(config):
    matches = [o for o in config["outbounds"] if o.get("tag") == "upstream-proxy"]
    require(len(matches) == 1 and matches[0].get("type") == "socks", "只支持 VoidDeck 的 SOCKS 上游。")
    return matches[0]


def proxy_config(job, folder):
    # Never load a backup's .env as code or install its routes, listeners or Compose files.
    files = settings(folder)
    original = json.loads(files["sing-box.json"])
    saved = upstream(original)
    host, port = saved["server"], saved["server_port"]
    require(re.fullmatch("[a-zA-Z0-9.-]+", host) and type(port) == int and 1 <= port <= 65535,
            "备份的代理地址或端口不正确。")
    urls = re.findall(r"^PROXY_URL=([^\r\n]*)", files[".env"], re.M)
    require(len(urls) == 1, "未找到唯一的构建代理配置。")
    build = urls[0]
    match = re.fullmatch(r"(https?://)([a-zA-Z0-9.-]+):(\d{1,5})", build)
    require(not build or (match and 1 <= int(match[3]) <= 65535), "构建代理格式不支持，请保留目标机代理。")
    config = json.loads(job.proxy.read_bytes())
    current = upstream(config)
    old_ip = current["server"]
    tun = next(x for x in config["inbounds"] if x["type"] == "tun")
    routes = tun.get("route_exclude_address", [])
    old_routes = next(x for x in original["inbounds"] if x["type"] == "tun").get("route_exclude_address", [])
    local = host == "host.docker.internal" or host + "/32" in old_routes
    new_host = host
    if local:
        new_host = "host.docker.internal"
        context = os.getenv("DOCKER_CONTEXT") or docker("context", "show")
        if context.startswith("colima") or old_ip + "/32" in routes:
            new_host = docker("run", "--rm", "--network", "none", "--add-host",
                              "host.docker.internal:host-gateway", "--entrypoint", "awk",
                              job.net["Image"], '$2=="host.docker.internal" && $1~/^[0-9.]+$/{print $1;exit}', "/etc/hosts")
            require(re.fullmatch(r"[0-9.]+", new_host), "无法获取本机网关。")
        if match and match[2] == host:
            build = match[1] + new_host + ":" + match[3]
    routes = [v for v in routes if v != old_ip + "/32"]
    if local and new_host != "host.docker.internal":
        routes.append(new_host + "/32")
    tun["route_exclude_address"] = routes
    for key in ("username", "password"):
        current.pop(key, None)
        if key in saved:
            require(isinstance(saved[key], str), "代理认证配置格式不正确。")
            current[key] = saved[key]
    current.update(server=new_host, server_port=port)
    raw = (json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode()
    docker("run", "--rm", "--network", "none", "-i", job.net["Image"], "check", "-c", "stdin", input=raw)
    print("代理预览", "本机代理" if local else "指定网络地址", "端口", port)
    return raw, build


def edit_env(data, changes):
    text = data.decode("utf-8")
    for key, value in changes.items():
        require(key not in os.environ, f"请先取消环境变量 {key}，避免覆盖实例配置。")
        pattern = rf"(?m)^{key}=.*$"
        require(len(re.findall(pattern, text)) <= 1, "配置项重复 " + key)
        line = key + "=" + value
        if re.search(pattern, text):
            text = re.sub(pattern, lambda _: line, text)
        else:
            text = text.rstrip("\n") + "\n" + line + "\n"
    return text.encode()


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def stage(job, folder, mapping, created):
    args = ["run", "--rm", "-i", "--network", "none", "--read-only"]
    for slot in mapping.values():
        name = job.project + "_restore-" + job.stamp + "-" + slot
        token = os.urandom(16).hex()
        docker("volume", "create", "--label", "voiddeck.restore=" + token, name)
        require(docker("volume", "inspect", "-f", '{{index .Labels "voiddeck.restore"}}', name) == token,
                "新卷名发生冲突。")
        created[slot] = name
        args.extend(["--mount", f"type=volume,src={name},dst=/out/{slot},volume-nocopy"])
    if mapping:
        worker = (ROOT / "tools/restore_volume.py").read_text(encoding="utf-8")
        with (folder / "volumes.tar.gz").open("rb") as stream:
            docker(*args, "--entrypoint", "python3", job.old, "-I", "-B", "-c",
                   worker, json.dumps(mapping), stdin=stream)
    if "profile" in created:
        # Do not launch an incompatible native binary after an ARM/x86 move.
        docker("run", "--rm", "--network", "none", "--read-only",
               "--mount", f"type=volume,src={created['profile']},dst=/config,volume-nocopy",
               "--entrypoint", "python3", job.old, "-I", "-B", "-c", PROFILE_CHECK)


PROFILE_CHECK = """
from pathlib import Path
import platform
base = Path('/config')
for key in ('.identity', '.machine-id'):
    p = base / key
    if not p.is_file() or p.is_symlink() or not p.stat().st_size:
        raise SystemExit('Invalid profile identity')
cli = base / '.local/bin/claude'
if cli.is_file() and base in cli.resolve().parents:
    with cli.open('rb') as f:
        header = f.read(20)
    arch = {'aarch64':183, 'x86_64':62}.get(platform.machine())
    if arch and header[:4] == bytes([127,69,76,70]) and int.from_bytes(header[18:20],'little') != arch:
        cli.unlink()
        print('CPU 架构不同，新卷中的 Claude Code 将在启动时重新安装。')
"""


def write_proxy(job, data):
    atomic(job.proxy, data)
    if job.gateway[0] == "volume":
        docker("run", "--rm", "-i", "--network", "none", "--mount",
               "type=volume,src=" + job.gateway[1] + ",dst=/cfg,volume-nocopy",
               "--entrypoint", "sh", job.net["Image"], "-ec",
               'umask 077; f=$(mktemp /cfg/restore.XXXXXX); cat > "$f"; mv "$f" /cfg/config.json',
               input=data)


def start(job, proxy):
    services = ["net", "desktop"] if proxy else ["--no-deps", "desktop"]
    job.dc("up", "-d", "--no-build", "--force-recreate", *services, stdout=None)
    active = Maintenance(job.name)
    active.fingerprints = {k: digest(p)
                           for k, p in active.settings().items()}
    active.wait_ready(job.old)
    if proxy:
        require(docker("exec", active.net["Id"], "sha256sum", "/etc/sing-box/config.json").split()[0]
                == digest(job.proxy), "网关校验失败。")
    return active


def switch(job, proxy, changes, created):
    env = ROOT / job.envfile
    original, previous = env.read_bytes(), job.proxy.read_bytes()
    updated = edit_env(original, changes)
    job.unchanged()
    require(job.inspect("desktop")["Id"] == job.desktop["Id"], "恢复期间目标实例已改变。")
    docker("tag", job.old, job.tag)
    modified = False
    try:
        docker("stop", "--time", "45", job.desktop["Id"])
        require(docker("inspect", "-f", "{{.State.Running}}", job.desktop["Id"]) == "false",
                "桌面没有完全停止。")
        safety = job.backup()
        print("恢复前安全备份", safety)
        require(env.read_bytes() == original and job.proxy.read_bytes() == previous, "目标配置已变化。")
        modified = True
        atomic(env, updated)
        if proxy is not None:
            write_proxy(job, proxy)
        config = json.loads(job.dc("config", "--format", "json"))
        for spec in config["services"]["desktop"]["volumes"]:
            slot = SLOTS.get(spec["target"])
            if slot in created:
                require(spec["type"] == "volume" and config["volumes"][spec["source"]]["name"] == created[slot],
                        "新卷未生效，已中止。")
        active = start(job, proxy is not None)
        for dst, slot in SLOTS.items():
            if slot in created:
                require(active.mounts[dst][1] == created[slot], "挂载检查失败。")
        print("恢复完成。旧数据卷和共享目录已保留。")
    except BaseException:
        if modified:
            print("切换失败，正在恢复原配置和原卷…")
            atomic(env, original)
            if proxy is not None:
                write_proxy(job, previous)
            active = start(job, proxy is not None)
            require(active.mounts == job.mounts, "原挂载恢复未通过，请检查安全备份。")
            print("原实例已恢复。")
        else:
            docker("start", job.desktop["Id"])
        raise


def restore(args):
    folder = select(args)
    if folder is None:
        return
    engine, project, arch, roots = source_info(folder)
    job = Maintenance(args.instance)
    require(job.was_running and job.net["State"]["Running"], "请先正常启动目标实例，再恢复。")
    require(image_id(job.image) == job.old, "目标镜像与运行版本不一致，请先核对。")
    require(not (ROOT / job.envfile).is_symlink() and not job.proxy.is_symlink(), "配置文件不能是软链接。")
    job.preflight()
    print(f"来源 {folder.name}  →  目标 {job.project}（本机端口 {job.port}）")
    if engine is None:
        print("早期手工备份，请确认原主机和目标实例。")
    elif engine != job.engine or project != job.project:
        print("跨实例或跨机迁移。建议保留新机代理，检查旧主机的 SSH 授权。")
    if arch:
        print("来源镜像架构", arch)
    parts = args.parts
    if not parts:
        if args.check:
            parts = "all"
        else:
            print("1 全部   2 登录资料和工作文件（保留本机代理）   3 仅登录资料   4 仅工作文件   5 仅代理")
            parts = {"1":"all", "2":"profile,work", "3":"profile", "4":"work", "5":"proxy"}.get(
                input("选择内容（回车取消） ").strip())
    require(parts, "已取消，未修改目标。")
    keys = set(PARTS) if parts == "all" else set(parts.split(","))
    require(keys <= set(PARTS), "请选择 profile、work、proxy 或 all。")
    print("准备恢复", "、".join(PARTS[k] for k in PARTS if k in keys))
    mapping, changes, proxy = {}, {}, None
    if "profile" in keys:
        mapping[roots["/config"]] = "profile"
        print("将替换整个 /config 视图，包含浏览器、CLI、SSH 密钥和个人设置。")
    if "work" in keys:
        for dst in WORK:
            if dst in roots:
                mapping[roots[dst]] = SLOTS[dst]
                print("新工作卷", dst)
            else:
                print("源备份未含该目录，保留目标挂载", dst)
        require(mapping or "proxy" in keys, "没有可恢复的工作目录。")
    if "proxy" in keys:
        require(image_id(job.config["services"]["net"]["image"]) == job.net["Image"],
                "网关镜像已改变，请先核对。")
        expected = ROOT / ("proxy/sing-box.json" if job.name == "default" else "instances/" + job.name + "/sing-box.json")
        require(job.proxy.resolve() == expected.resolve() and ROOT in job.proxy.resolve().parents,
                "代理文件是自定义共享路径，请保留本机代理。")
        proxy, changes["PROXY_URL"] = proxy_config(job, folder)
    if mapping:
        with (folder / "volumes.tar.gz").open("rb") as stream:
            count, size = unpack(stream, mapping)
        print(f"将写入独立新卷，共 {count} 项，约 {size / 2**20:.1f} MiB。")
        free = docker("run", "--rm", "--network", "none", "--entrypoint", "python3",
                      job.old, "-I", "-c", "import shutil; print(shutil.disk_usage('/').free)")
        require(int(free) > size + 128 * 2**20, "Docker 空间不足，当前数据未切换。")
    if args.check:
        print("恢复预检通过，未停止桌面或切换数据。")
        return
    phrase = "RESTORE " + job.name
    print("只恢复自己可信的备份。保存工作后继续，脚本将先备份当前实例。")
    require(input(f"输入 {phrase} 确认，其他输入取消 ").strip() == phrase, "已取消，未切换数据。")
    verify_files(folder)
    created = {}
    try:
        stage(job, folder, mapping, created)
        for dst, key in WORK.items():
            if SLOTS[dst] in created:
                changes[key + "_DIR"] = ""
                changes["RESTORED_" + key + "_VOLUME"] = created[SLOTS[dst]]
                changes["RESTORED_" + key + "_EXTERNAL"] = "true"
        if "profile" in created:
            changes.update(DATA_DIR="", DATA_VOLUME=created["profile"])
        switch(job, proxy, changes, created)
    except BaseException:
        # Never remove a mounted volume or one still referenced by the target config.
        data = (ROOT / job.envfile).read_text(encoding="utf-8")
        for volume in created.values():
            if volume not in data:
                try:
                    docker("volume", "rm", volume)
                except RuntimeError:
                    print("保留待检查的新卷", volume)
        raise
