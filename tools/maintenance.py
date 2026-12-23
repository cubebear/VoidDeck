#!/usr/bin/env python3
"""Local desktop maintenance. Never load a shell program from a backup."""
import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
BASE = Path(os.environ.get("VOIDDECK_BACKUP_DIR") or Path.home() / "voiddeck-backups").expanduser().resolve()
SWITCH = ("rebuild", "rollback")
WORK = {"/workspace/Desktop": "DESKTOP", "/workspace/Downloads": "DOWNLOADS",
        "/workspace/code": "CODE", "/skills": "SKILLS"}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


# Aggregated diagnostics translate failures into guidance without printing config values.
QUIET_DOCKER = False


def docker(*args, env=None, **kwargs):
    if QUIET_DOCKER:
        kwargs.setdefault("stderr", subprocess.DEVNULL)
        if "run" not in args:
            kwargs.setdefault("timeout", 30)
    kwargs.setdefault("stdout", subprocess.PIPE)
    result = subprocess.run(["docker", *args], cwd=ROOT, env=env, **kwargs)
    # Do not echo proxy arguments, compose config or the contents of a profile.
    require(result.returncode == 0, f"Docker {args[0]} 失败（退出码 {result.returncode}）。")
    return (result.stdout or b"").decode("utf-8").strip()


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as src:
        for block in iter(lambda: src.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def checksums(folder):
    files = sorted(p for p in folder.iterdir() if p.is_file())
    (folder / "SHA256SUMS").write_text("".join(
        f"{digest(p)}  {p.name}\n" for p in files), encoding="ascii")


def verify_files(folder, quiet=False):
    require(folder.is_dir() and not folder.is_symlink(), "未找到指定备份。")
    require(not (folder / "SHA256SUMS").is_symlink(), "校验清单不能为软链接。")
    names = set()
    for line in (folder / "SHA256SUMS").read_text(encoding="ascii").splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})  ([a-zA-Z0-9_.-]+)", line)
        require(match, "校验清单格式错误。")
        expected, name = match.groups()
        file = folder / name
        require(file.is_file() and not file.is_symlink() and digest(file) == expected,
                f"备份校验失败，文件 {name} 可能已损坏。")
        names.add(name)
    required = {"settings.tar.gz", "volumes.tar.gz"}
    required.update({"manifest.json", "profile.sha256"} if (folder / "manifest.json").exists()
                    else {"old-image", "net-id"})
    require(required <= names, "备份校验清单不完整。")
    with tarfile.open(folder / "settings.tar.gz") as archive:
        require(any(Path(m.name).name == ".env" for m in archive), "缺少 .env 备份。")
    if not quiet:
        print("备份校验通过", folder)


def lock():
    # The OS releases the advisory lock even after a forced exit.
    require(ROOT / "desktop" not in [BASE, *BASE.parents],
            "请不要把私密备份放在桌面镜像构建目录中。")
    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle = (BASE / ".maintenance.lock").open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise RuntimeError("已有维护任务运行中，请等待完成。")
    return handle


def image_id(name):
    return docker("image", "inspect", "-f", "{{.Id}}", name)


def mount(kind, source, target):
    line = io.StringIO()
    csv.writer(line, lineterminator="").writerow(
        ["type=" + kind, "source=" + source, "target=" + target, "readonly"] +
        (["volume-nocopy"] if kind == "volume" else []))
    return ["--mount", line.getvalue()]


def layout(info):
    return {m["Destination"]: (m["Type"], m.get("Name") or m["Source"], m["RW"])
            for m in info["Mounts"]}


# Keep /config at its original absolute location. tar stores links as links.
# Only fingerprint the CLI when it actually resolves into the mounted profile.
PROFILE = r"""
cd /config
for file in .identity .machine-id .claude.json .claude/.credentials.json .local/bin/claude \
            .config/{google-chrome,chromium}/"Local State" \
            .config/{google-chrome,chromium}/*/{Cookies,Network/Cookies,"Login Data"} \
            .local/share/keyrings/*.keyring; do
    if [ -f "$file" ]; then
        case "$(readlink -f "$file")" in /config/*) sha256sum -- "$file" ;; esac
    fi
done
"""
HEALTH = r"""
test "$GTK_IM_MODULE" = keysync
test -s /config/.identity && test -s /config/.machine-id || exit 1
cmp /config/.machine-id /etc/machine-id
test -s /config/Desktop/claude-code.desktop
test -s /config/Desktop/claude-update.desktop
if mountpoint -q /var/lib/desktop-dmi; then
    test /var/lib/desktop-dmi -ef /sys/devices/virtual/dmi/id
    awk '$5 == "/sys/devices/virtual/dmi/id" {ok=($6 ~ /(^|,)ro(,|$)/); exit} END {exit !ok}' /proc/self/mountinfo
    test -s /sys/class/dmi/id/product_uuid
fi
"""


class Maintenance:
    def __init__(self, name, include_shares=False):
        self.include_shares = include_shares
        self.restore_paths = {}
        self.name = name
        self.project = "voiddeck" if name == "default" else "voiddeck-" + name
        self.envfile = ".env" if name == "default" else f"instances/{name}/.env"
        require((ROOT / self.envfile).is_file(), "实例尚未配置，请先启动一次。")
        if not (os.getenv("DOCKER_HOST") or os.getenv("DOCKER_CONTEXT")) and (ROOT / ".docker-context").exists():
            os.environ["DOCKER_CONTEXT"] = (ROOT / ".docker-context").read_text().strip()
        self.engine = docker("info", "-f", "{{.ID}}")
        self.files = ["compose.yaml"]
        if (ROOT / "compose.override.yaml").exists():
            self.files.append("compose.override.yaml")
        # Read the original config source even when Colima replaces it with a volume.
        base = json.loads(self.dc("config", "--format", "json"))
        self.proxy = Path(next(v["source"] for v in base["services"]["net"]["volumes"]
                               if v["target"] == "/etc/sing-box/config.json"))
        self.desktop = self.inspect("desktop")
        self.net = self.inspect("net")
        self.mounts = layout(self.desktop)
        self.gateway = layout(self.net)["/etc/sing-box/config.json"]
        if self.gateway[0] == "volume":
            self.files.append("compose.volume.yaml")
        self.config = json.loads(self.dc("config", "--format", "json"))
        service = self.config["services"]["desktop"]
        self.image = service["image"]
        self.port = int(self.config["services"]["net"]["ports"][0]["published"])
        self.scale = service["environment"]["GDK_SCALE"]
        require(self.net["NetworkSettings"]["Ports"].get("3000/tcp") == [
            {"HostIp": "127.0.0.1", "HostPort": str(self.port)}] or not self.net["State"]["Running"],
            "网关监听地址或端口与原配置不符，请先核对 DESKTOP_PORT。")
        self.old = self.desktop["Image"]
        self.was_running = self.desktop["State"]["Running"]
        self.scope = [self.engine, self.project, self.mounts["/config"][1]]
        self.archive_paths = []
        self.args = ["run", "--rm", "--network", "none", "--read-only"]
        self.prepare_mounts(service)
        self.args += ["--entrypoint", "bash", self.old]
        self.stamp = time.strftime("%Y%m%d-%H%M%S") + "-" + os.urandom(3).hex()
        self.tag = "voiddeck-history:" + self.project + "-" + self.stamp

    def dc(self, *args, **kwargs):
        files = [s for name in self.files for s in ("-f", name)]
        return docker("compose", "-p", self.project, "--env-file", self.envfile,
                      *files, *args, **kwargs)

    def inspect(self, service):
        cid = self.dc("ps", "-a", "-q", service)
        require(cid and len(cid.splitlines()) == 1, f"未找到唯一的 {service} 容器，请先启动实例。")
        data = json.loads(docker("inspect", cid))[0]
        labels = data["Config"]["Labels"]
        require(labels.get("com.docker.compose.project") == self.project and
                Path(labels["com.docker.compose.project.working_dir"]).resolve() == ROOT,
                "容器属于其他项目目录，请从原目录运行。")
        return data

    def prepare_mounts(self, service):
        expected = set()
        for spec in service["volumes"]:
            dst = spec["target"]
            expected.add(dst)
            kind, src, rw = self.mounts[dst]
            require(kind == spec["type"] and rw == (not spec.get("read_only", False)),
                    "挂载类型发生变化，请核对 " + dst)
            if kind == "volume":
                require(src == self.config["volumes"][spec["source"]]["name"],
                        "配置和实际数据卷不一致，请核对 " + dst)
                dest = "/config" if dst == "/config" else "/volumes/" + src
            elif kind == "bind":
                if dst != "/config" and not (dst in WORK and self.include_shares):
                    if dst in WORK:
                        print("未包含主机共享目录", dst, "（可用 backup --include-shares）")
                    continue
                path = Path(spec["source"]).resolve()
                require(path.is_dir() and BASE.resolve() != path and path not in BASE.resolve().parents,
                        "请检查数据或共享目录是否存在，且不包含备份目录。")
                if os.name != "nt":
                    require(path == Path(src).resolve(), "目录与已有挂载不符，请先核对。")
                src = str(path)
                dest = "/config" if dst == "/config" else "/shared/" + WORK[dst].lower()
            else:
                raise RuntimeError("不支持的挂载 " + dst)
            if dst in WORK or dst == "/config":
                self.restore_paths[dst] = dest[1:]
            if dest[1:] not in self.archive_paths:
                self.archive_paths.append(dest[1:])
                self.args += mount(kind, src, dest)
        require("/config" in expected and expected == set(self.mounts), "挂载清单与现有桌面不一致。")
        if self.gateway[0] == "volume":
            require(self.gateway[1] == self.project + "_gateway" and not self.gateway[2],
                    "网关卷不匹配。")
        for name in self.archive_paths:
            if name.startswith("volumes/"):
                docker("volume", "inspect", name.split("/", 1)[1], "-f", "{{.Name}}")

    def settings(self):
        paths = [ROOT / self.envfile, self.proxy, ROOT / "proxy/resolv.conf"]
        for rel in self.files + [".docker-context", "compose.dmi.yaml"]:
            if (ROOT / rel).is_file():
                paths.append(ROOT / rel)
        return {str(p.relative_to(ROOT)) if ROOT in p.parents else "external/sing-box.json": p
                for p in paths}

    def preflight(self):
        print("实例", self.name, "  归档目录数", len(self.archive_paths))
        paths = self.settings()
        self.fingerprints = {key: digest(p) for key, p in paths.items()}
        if self.net["State"]["Running"]:
            for path, dest in [(self.proxy, "/etc/sing-box/config.json"), (ROOT / "proxy/resolv.conf", "/etc/resolv.conf")]:
                active = docker("exec", self.net["Id"], "sha256sum", dest).split()[0]
                require(active == digest(path), "网关与项目配置不一致，请先核对代理和 DNS。")
        size = docker(*self.args, "-ec", 'set -o pipefail; cd /; test -d /config; du -sk "$@" | awk \'{s+=$1}END{print s}\'',
                      "size", *self.archive_paths)
        require(shutil.disk_usage(BASE).free > int(size) * 1024 + 128 * 1024**2,
                "备份磁盘空间不足，请预留至少一份未压缩数据的空间和 128 MiB 余量。")
        print(f"当前数据约 {int(size) / 1024:.1f} MiB。")

    def unchanged(self):
        require(self.fingerprints == {k: digest(p) for k, p in self.settings().items()},
                "维护期间配置发生变化。")
        require(self.inspect("net")["Id"] == self.net["Id"], "网关发生变化。")

    def backup(self, extra=None):
        pending = BASE / ("." + self.project + "-" + self.stamp + ".partial")
        pending.mkdir(mode=0o700)
        print("正在备份", pending)
        with tarfile.open(pending / "settings.tar.gz", "w:gz", dereference=True) as archive:
            for name, path in self.settings().items():
                require(path.is_file(), "配置源不是文件，请检查 " + name)
                archive.add(path, arcname=name, recursive=False)
        with tarfile.open(pending / "settings.tar.gz") as archive:
            for name, expected in self.fingerprints.items():
                require(hashlib.sha256(archive.extractfile(name).read()).hexdigest() == expected,
                        "配置文件校验失败，请重新备份。")
        with (pending / "profile.sha256").open("wb") as out:
            docker(*self.args, "-ec", PROFILE, stdout=out)
        with (pending / "volumes.tar.gz").open("wb") as out:
            docker(*self.args, "-ec", 'cd /; tar --numeric-owner -czf - -- "$@"',
                   "archive", *self.archive_paths, stdout=out)
        print("正在逐文件核对离线备份…")
        with (pending / "volumes.tar.gz").open("rb") as src:
            docker(*self.args[:2], "-i", *self.args[2:], "-ec",
                   "cd /; tar --numeric-owner -dzf -", stdin=src)
        self.unchanged()
        manifest = dict(scope=self.scope, instance=self.name, image=self.old,
                        tag=self.tag, paths=self.archive_paths, settings=self.fingerprints,
                        restore_paths=self.restore_paths, architecture=docker("image", "inspect",
                            "-f", "{{.Architecture}}", self.old))
        (pending / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        if extra:
            extra(pending)
        checksums(pending)
        final = BASE / (self.project + "-" + self.stamp)
        pending.rename(final)
        print("备份完成", final)
        return final

    def history(self, snapshot, rollback):
        if snapshot:
            require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]+", snapshot), "只填备份目录名。")
            folders = [BASE / snapshot]
        else:
            folders = sorted((p for p in BASE.glob(self.project + "-*")
                              if re.fullmatch(re.escape(self.project) + r"-\d{8}-\d{6}-[a-f0-9]{6}", p.name)),
                             reverse=True)
            if self.name == "default":
                folders += sorted(BASE.glob("VoidDeck-????????-??????"), reverse=True)
        for folder in folders:
            if (folder / "manifest.json").is_file():
                if rollback and not snapshot and not (folder / "activated").is_file():
                    continue
                meta = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
                # A successful restore assigns a fresh /config volume. Its safety
                # snapshot still belongs to this engine and Compose project.
                if meta["scope"][:2] != self.scope[:2] or (rollback and meta["scope"] != self.scope):
                    continue
                old = meta["image"]
                tag = "voiddeck-history:" + folder.name
                require(meta["tag"] == tag, "备份目录名与镜像记录不符。")
            elif self.name == "default" and re.fullmatch(r"VoidDeck-\d{8}-\d{6}", folder.name):
                # The first manual snapshot was taken before manifests were introduced.
                if not (folder / "net-id").is_file() or (folder / "net-id").read_text().strip() != self.net["Id"]:
                    continue
                old = (folder / "old-image").read_text().strip()
                tag = "voiddeck-desktop:backup-" + folder.name.removeprefix("VoidDeck-")
            else:
                continue
            if rollback and not snapshot and self.old == old:
                continue
            verify_files(folder)
            if rollback:
                require(self.old != old, "已经运行该镜像，无需回滚。")
                require(image_id(tag) == old, "历史镜像丢失或标签已改变，已取消回滚。")
                print("回滚目标", tag)
            return old
        raise RuntimeError("未找到与当前实例匹配的备份或不同版本的历史镜像。")

    def candidate(self, action, snapshot):
        if action == "rollback":
            return self.history(snapshot, True)
        stage = "voiddeck-build:" + self.stamp
        print("先用独立标签构建镜像，当前桌面可继续使用。")
        self.dc("build", "-q", "desktop", env=dict(os.environ, DESKTOP_IMAGE=stage),
                stdout=None)
        self.stage = stage
        return image_id(stage)

    def wait_ready(self, expected, previous_id=None):
        actual = self.inspect("desktop")
        require(not previous_id or not actual["Id"].startswith(previous_id),
                "Compose 复用了切换前的桌面容器。")
        require(actual["Image"] == expected,
                f"桌面镜像不符，预期 {expected[:19]}，实际 {actual['Image'][:19]}。")
        require(layout(actual) == self.mounts, "桌面卷挂载与切换前不一致。")
        self.unchanged()
        cid = actual["Id"]
        url = f"http://127.0.0.1:{self.port}/"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            try:
                with opener.open(url, timeout=3) as reply:
                    page = reply.read(2**20)
                if f"/*dpr*/{self.scale}/*/dpr*/".encode() in page:
                    docker("exec", cid, "pgrep", "-x", "xfce4-session", stderr=subprocess.DEVNULL)
                    break
            except (OSError, RuntimeError):
                pass
            state = docker("inspect", "-f", "{{.State.Status}}", cid)
            require(state not in ("exited", "dead", "restarting"), "桌面启动异常。")
            time.sleep(2)
        else:
            raise RuntimeError("等待桌面就绪超时。")
        docker("exec", cid, "bash", "-ec", HEALTH)
        print("桌面、缩放、XFCE、输入模块及挂载检查通过", url)
        return cid

    def activate(self, target):
        # A failed recreate may leave no desktop for the rollback to replace.
        previous = self.dc("ps", "-a", "-q", "desktop")
        require(len(previous.splitlines()) <= 1, "检测到多个桌面容器，请检查实例状态。")
        docker("tag", target, self.image)
        # Two cached builds can share a Compose image label but have distinct
        # image indexes. Always replace just the desktop on an explicit switch.
        self.dc("up", "-d", "--no-build", "--no-deps", "--force-recreate", "desktop", stdout=None)
        return self.wait_ready(target, previous_id=previous)

    def execute(self, action, snapshot, check, upgrade=None):
        if action == "verify":
            self.history(snapshot, False)
            return
        self.preflight()
        change = action in SWITCH
        if change:
            require(self.net["State"]["Running"], "请先启动实例的网关，再执行镜像切换。")
            require("@" not in self.image and self.image == self.desktop["Config"]["Image"],
                    "镜像设置与当前容器不一致或使用固定摘要，请先核对 DESKTOP_IMAGE。")
            self.previous_tag = image_id(self.image)
            target = upgrade.build(self) if upgrade else self.candidate(action, snapshot)
            docker("run", "--rm", "--network", "none", "--entrypoint", "bash", target, "-ec",
                   'test "$GTK_IM_MODULE" = keysync; test -x /usr/local/bin/box-check; '
                   'test -s /usr/lib/*/gtk-3.0/3.0.0/immodules/im-keysync.so')
            print("目标镜像已验证", target[:19])
        if check:
            print("预检完成，未停止桌面或切换镜像。")
            return
        self.unchanged()
        current = self.inspect("desktop")
        require(current["Id"] == self.desktop["Id"] and current["State"]["Running"] == self.was_running,
                "桌面已变化，请重新执行。")
        docker("tag", self.old, self.tag)
        switched = False
        try:
            if self.was_running:
                print("正在停止桌面并保留网关…")
                docker("stop", "--time", "45", self.desktop["Id"])
            require(docker("inspect", "-f", "{{.State.Running}}", self.desktop["Id"]) == "false",
                    "桌面仍在运行，无法制作一致的备份。")
            folder = self.backup(upgrade.snapshot if upgrade else None)
            if not change:
                return
            require(image_id(self.image) == self.previous_tag, "构建期间镜像标签已变化。")
            require(self.inspect("desktop")["Id"] == current["Id"], "备份期间桌面被替换。")
            switched = True
            if upgrade:
                upgrade.install(self, folder)
            cid = self.activate(target)
            before = (folder / "profile.sha256").read_text().splitlines()
            after = set(docker("exec", cid, "bash", "-ec", PROFILE).splitlines())
            missing = set(before) - after
            require(not any(line.endswith(("  .identity", "  .machine-id")) for line in missing),
                    "原实例身份文件发生变化。")
            if upgrade:
                require({line[64:] for line in missing} <= {line[64:] for line in after},
                        "升级后缺少原有登录或用户资料文件。")
            if missing:
                print("提示  部分应用资料在启动期间发生变化，请检查登录状态。")
            else:
                print("用户资料与备份中的关键文件一致。")
            if target != self.old:
                (folder / "activated").write_text(target + "\n", encoding="ascii")
            print("已切换桌面镜像。原镜像保留为", self.tag)
        except BaseException:
            if switched:
                print("新桌面未通过检查，正在切回原镜像…", file=sys.stderr)
                try:
                    if upgrade:
                        upgrade.revert(self)
                    self.activate(self.old)
                finally:
                    if self.previous_tag != self.old:
                        docker("tag", self.previous_tag, self.image)
                print("已恢复原镜像。")
            raise
        finally:
            if not switched and self.was_running:
                docker("start", self.desktop["Id"])
                self.wait_ready(self.old)
        # External connectivity alone must never trigger a destructive rollback.
        try:
            docker("exec", "-i", cid, "sh", "-s", "--", "desktop",
                   input=(ROOT / "tools/diagnose.sh").read_bytes(), stdout=None, timeout=35)
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            print("提示  桌面已启动，联网检查未通过。请用 doctor 检查上游代理。")
        return cid


def main():
    require(sys.version_info >= (3, 9), "维护操作需要 Python 3.9 或更新版本。")
    parser = argparse.ArgumentParser(description="VoidDeck 本地维护")
    parser.add_argument("action", choices=["backup", "rebuild", "rollback", "verify", "restore", "check-update", "upgrade", "startup-update", "auto-check", "cleanup", "auto-cleanup"])
    if sys.argv[1:2] == ["auto-cleanup"]:
        parser.add_argument("mode", choices=["on", "off", "status", "setup"], nargs="?", default="status")
    parser.add_argument("instance", nargs="?", default="default")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--snapshot", help="指定备份目录名")
    parser.add_argument("--parts", help="profile,work,proxy 或 all")
    parser.add_argument("--list", action="store_true", help="列出历史备份")
    parser.add_argument("--include-shares", action="store_true", help="备份时包含已挂载的工作目录")
    parser.add_argument("--keep", help="清理时保留的备份和不同回滚版本数量（默认 3）")
    args = parser.parse_args()
    require(args.keep is None or args.action == "cleanup" or
            (args.action == "auto-cleanup" and args.mode == "on"),
            "仅 cleanup 或 auto-cleanup on 接受 --keep。")
    require(not (args.parts or args.list) or args.action == "restore", "仅 restore 接受 --parts 或 --list。")
    require(not args.include_shares or args.action == "backup", "仅 backup 接受 --include-shares。")
    require(re.fullmatch("[a-z0-9][a-z0-9-]{0,19}", args.instance) and args.instance != "all",
            "实例名不合法。")
    require(not args.snapshot or args.action in ("rollback", "verify", "restore"), "该操作不接受 --snapshot。")
    os.umask(0o077)
    if args.action == "auto-cleanup":
        require(not args.check, "查看自动清理设置请使用 auto-cleanup status。")
        from auto_cleanup import configure
        configure(args.mode, args.instance, args.keep)
        return
    if args.action in ("startup-update", "auto-check"):
        from upgrade import preference, startup
        if args.action == "auto-check":
            preference("status" if args.instance == "default" else args.instance)
        else:
            startup(args.instance)
        return
    if args.action in ("check-update", "upgrade"):
        from upgrade import run
        run(args.instance, args.check or args.action == "check-update")
        return
    if args.list:
        require(BASE.is_dir(), "备份目录尚不存在 " + str(BASE))
        from restore import select
        select(args)
        return
    if args.action == "cleanup":
        from cleanup import run
        run(args)
        return
    with lock():
        if args.action == "verify" and args.snapshot:
            require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]+", args.snapshot), "只填备份目录名。")
            verify_files(BASE / args.snapshot)
            return
        if args.action == "restore":
            from restore import restore
            restore(args)
            return
        job = Maintenance(args.instance, args.include_shares)
        maintain(job, args.action, args.snapshot, args.check)


def maintain(job, action, snapshot=None, check=False, upgrade=None):
    try:
        return job.execute(action, snapshot, check, upgrade)
    finally:
        if getattr(job, "stage", None):
            subprocess.run(["docker", "image", "rm", "--no-prune", job.stage],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    def interrupted(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, interrupted)
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        sys.exit("维护中断，请检查实例状态。")
    except (OSError, RuntimeError, KeyError, ValueError, TypeError, StopIteration, tarfile.TarError) as exc:
        sys.exit(f"维护未完成，{exc}")
