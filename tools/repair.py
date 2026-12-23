"""Read-only diagnosis followed by narrowly scoped, opt-in repairs."""
import argparse
from dataclasses import dataclass, field
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import time
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import dependencies as dep
import maintenance as m
from install import owns_directory

URLS = ("https://www.gstatic.com/generate_204", "https://www.google.com/generate_204")
SLOTS = {path: slot.lower() for path, slot in m.WORK.items()}


@dataclass
class Report:
    errors: list = field(default_factory=list)
    corrections: dict = field(default_factory=dict)
    action: str = ""
    recovery: str = ""
    blocked: bool = False
    quiet: bool = False
    advice: list = field(default_factory=list)

    def note(self, message):
        if not self.quiet:
            print("  ✓", message)

    def issue(self, problem, advice, block=False):
        self.errors.append(problem)
        self.advice.append(problem + "。建议 " + advice)
        self.blocked |= block
        if not self.quiet:
            print("  !", problem, "\n    建议", advice)


def require(value, message):
    if not value:
        raise dep.Pause(message)


def dc(*args):
    return dep.probe("docker", *args)


def regular(path, directory=False):
    s = path.lstat()
    ok = stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode) and s.st_nlink == 1
    return ok and not (getattr(s, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def config_files(name):
    folder = ROOT if name == "default" else ROOT / "instances" / name
    proxy = (ROOT/"proxy" if name == "default" else folder) / "sing-box.json"
    env = folder/".env"
    for path in (ROOT/"proxy", ROOT/"instances", folder):
        if os.path.lexists(path):
            require(regular(path, True), "配置目录存在链接，停止操作。请在原目录检查。")
    for path in (env, proxy, ROOT/"compose.yaml", ROOT/"proxy/resolv.conf", ROOT/"compose.volume.yaml",
                 ROOT/"compose.dmi.yaml", ROOT/"compose.override.yaml", ROOT/".docker-context"):
        if os.path.lexists(path):
            require(regular(path), "发现配置链接或异常文件，请先核对原文件。")
    require(env.exists(), "缺少实例配置。首次使用请运行 Install，已有数据请先核对原目录和备份。")
    require(not re.search(r"(?m)^\s*(?:export\s+)?(?:COMPOSE_|DOCKER_)", env.read_text(encoding="utf-8-sig")),
            "实例配置含自定义 Docker 或 Compose 设置，请人工核对。")
    override = ROOT/"compose.override.yaml"
    require(not override.exists() or override.read_bytes() == (ROOT/"compose.dmi.yaml").read_bytes(),
            "发现自定义 Compose 覆盖配置，请按原部署方式检查，未执行修复。")
    require(not any(os.getenv(k) for k in ("COMPOSE_FILE", "COMPOSE_PROJECT_NAME", "COMPOSE_ENV_FILES",
                "DATA_DIR", "DATA_VOLUME", "SINGBOX_CONFIG", "DESKTOP_IMAGE", "DESKTOP_PORT",
                "CODE_DIR", "SKILLS_DIR", "DESKTOP_DIR", "DOWNLOADS_DIR"))
            and not any(k.startswith("RESTORED_") for k in os.environ),
            "存在外部项目、端口或挂载设置，请在干净终端运行。")
    return proxy


def parse_proxy(raw):
    try:
        data = json.loads(raw)
        upstream, = [x for x in data["outbounds"] if x.get("tag") == "upstream-proxy"]
        if (upstream["type"] == "socks" and upstream.get("version", "5") in (5, "5")
                and isinstance(upstream["server"], str) and upstream["server"].strip()
                and type(upstream["server_port"]) is int and 0 < upstream["server_port"] <= 65535):
            return upstream
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


def validate_job(name):
    proxy = config_files(name)
    project = "voiddeck" if name == "default" else "voiddeck-" + name
    rows = dc("ps", "-a", "--no-trunc", "--filter", "label=com.docker.compose.project=" + project,
              "--format", '{{.Label "com.docker.compose.service"}}\t{{.ID}}\t{{.Label "com.docker.compose.project.working_dir"}}')
    require(rows is not None, "无法列出容器。请确认本机 Docker 正在运行且当前用户有访问权限。")
    ids = {}
    for row in rows.splitlines():
        fields = row.split("\t")
        require(len(fields) == 3 and fields[0] in ("desktop", "net") and fields[0] not in ids
                and owns_directory(fields[2]), "无法确认容器归属或检测到重名服务，请回到原部署目录。")
        ids[fields[0]] = fields[1]
    require(set(ids) == {"desktop", "net"}, "缺少原桌面或网关容器。请核对 Docker 上下文和备份后使用 Start，不会新建或接管卷。")
    try:
        job = m.Maintenance(name, include_shares=True)
        require(job.proxy == proxy and job.desktop["Id"] == ids["desktop"] and job.net["Id"] == ids["net"],
                "配置来源或容器编号已变化，请重新诊断。")
        require(job.desktop["HostConfig"]["NetworkMode"] == "container:" + job.net["Id"],
                "桌面未使用原网关，请核对网络模式。")
        bindings = job.net["HostConfig"]["PortBindings"]
        require(bindings == {"3000/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(job.port)}]},
                "网关端口未按预期绑定到本机回环地址，请核对配置，不要对外开放桌面。")
        for target in ("/config", *SLOTS):
            require(target in job.mounts, "桌面挂载不完整，请核对原配置与备份。")
        return job
    except (KeyError, IndexError, TypeError, RuntimeError, ValueError, StopIteration):
        raise dep.Pause("Compose 配置、容器归属或挂载与当前目录不一致。请核对原引擎、数据卷和共享路径。") from None


def signature(job):
    return (job.engine, job.port, job.mounts, job.gateway,
            [(c["Id"], c["State"]["Status"], c["State"]["StartedAt"]) for c in (job.net, job.desktop)],
            {n: m.digest(p) if p.is_file() else None for n, p in job.settings().items()})


def http_ready(port):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
    try:
        client.request("GET", "/")
        reply = client.getresponse()
        return reply.status == 200 and b"/*dpr*/" in reply.read(2**20)
    except (OSError, http.client.HTTPException):
        return False
    finally:
        client.close()


def reachable(cid=None, port=None, quick=False):
    connect, total = ("2", "2") if quick else ("4", "8")
    for url in URLS:
        args = ["curl", "-q", "-s", "--connect-timeout", connect, "--max-time", total, "-o",
                "NUL" if dep.WIN and not cid else "/dev/null", "-w", "%{http_code}"]
        if cid:
            code = dc("exec", cid, *args, "--noproxy", "*", url)
        else:
            code = dep.probe(*args, "--noproxy", "", "--socks5-hostname", "127.0.0.1:" + str(port), url)
        if code == "204":
            return True
    return False


def local_upstream(net, upstream):
    # Never send credentials, probe arbitrary hosts, or guess another proxy.
    if "username" in upstream or "password" in upstream:
        return False
    host = upstream["server"]
    if host in ("host.docker.internal", "localhost", "127.0.0.1"):
        return True
    gateway = dc("exec", net, "awk", '$2=="host.docker.internal" {print $1;exit}', "/etc/hosts")
    return bool(gateway and host == gateway)


def damaged(path):
    if not path.exists():
        return True
    if path.stat().st_size > 1024**2:
        return False
    try:
        json.loads(path.read_bytes())
    except (json.JSONDecodeError, UnicodeError):
        return True
    return False


def active_proxy(job):
    # Only recover the exact bytes in this project's independent gateway volume.
    # Never dump the stream into the CLI, logs, the report or process arguments.
    net = job.net["Id"]
    if (job.gateway != ("volume", job.project + "_gateway", False)
            or not job.net["State"]["Running"] or not job.was_running or not tunnel(net)
            or not damaged(job.proxy)):
        return None
    remote = "/etc/sing-box/config.json"
    dns = dc("exec", net, "sha256sum", "/etc/resolv.conf") or ""
    if (not dns.startswith(m.digest(ROOT/"proxy/resolv.conf") + " ")
            or dc("exec", net, "sing-box", "check", "-c", remote) is None):
        return None
    result = subprocess.run(["docker", "exec", net, "head", "-c", "1048577", remote],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10)
    raw = result.stdout
    if (result.returncode or len(raw) > 1024**2 or not parse_proxy(raw) or
            not (dc("exec", net, "sha256sum", remote) or "").startswith(hashlib.sha256(raw).hexdigest() + " ")):
        return None
    return raw


def restore_proxy(job, expected, fingerprint):
    raw = active_proxy(job)
    require(raw and hashlib.sha256(raw).hexdigest() == expected, "网关副本已经变化，拒绝覆盖。")
    path = job.proxy
    previous = path.read_bytes() if path.exists() else None
    if previous is not None:
        backup = m.BASE / ("repair-" + job.project + "-" + job.stamp + ".bak")
        with os.fdopen(os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
            handle.write(previous)
            handle.flush()
            os.fsync(handle.fileno())
        require(backup.read_bytes() == previous, "原代理文件备份失败。")
        print("原代理文件已备份至备份目录", backup.name)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".setup.", delete=False) as handle:
        tmp = Path(handle.name)
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        require(tmp.read_bytes() == raw and signature(validate_job(job.name)) == fingerprint
                and damaged(path) and (previous is None or path.read_bytes() == previous),
                "代理文件、挂载或容器已经变化，未替换。")
        if previous is None:
            os.link(tmp, path)  # fail if the path was created while we were checking
        else:
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    require(path.read_bytes() == raw, "代理文件写入后校验异常，请核对备份。")


def gateway_ok(job):
    net = job.net["Id"]
    for source, dest in ((job.proxy, "/etc/sing-box/config.json"), (ROOT/"proxy/resolv.conf", "/etc/resolv.conf")):
        if not (dc("exec", net, "sha256sum", dest) or "").startswith(m.digest(source) + " "):
            return False
    return dc("exec", net, "sing-box", "check", "-c", "/etc/sing-box/config.json") is not None


def tunnel(net):
    return dc("exec", net, "sh", "-ec", "test -c /dev/net/tun && ip link show tun0 >/dev/null") is not None


def managed(job, target):
    kind, name, rw = job.mounts[target]
    slot = SLOTS[target]
    if kind != "volume" or not rw or not re.fullmatch(
            re.escape(job.project) + r"_(scratch|restore-[0-9]{8}-[0-9]{6}-[0-9a-f]{6})-" + slot, name):
        return False
    details = json.loads(dc("volume", "inspect", name) or "[]")
    if len(details) != 1:
        return False
    meta = details[0]
    if meta["Driver"] != "local" or meta.get("Options") or meta.get("Name") != name:
        return False
    labels = meta.get("Labels") or {}
    if name.startswith(job.project + "_scratch-") and (
            labels.get("com.docker.compose.project") != job.project or
            labels.get("com.docker.compose.volume") != "scratch-" + slot):
        return False
    return dc("ps", "-aq", "--no-trunc", "--filter", "volume=" + name) == job.desktop["Id"]


# Recheck the volume root from inside the existing container. Operations use the
# opened working directory, never a recursively traversed or user-supplied path.
ROOT_CHECK = r'''
set -eu
path=$1
volume=$2
[ ! -L "$path" ] && [ -d "$path" ] || exit 1
cd -P "$path"
[ "$PWD" = "$path" ] || exit 1
awk -v path="$path" -v suffix="/volumes/$volume/_data" '
  $5==path { n++; if (substr($4,length($4)-length(suffix)+1)==suffix && $6 ~ /(^|,)rw(,|$)/) ok++ }
  END {exit !(n==1 && ok==1)}
' /proc/self/mountinfo
state() { stat -c '%d:%i:%u:%g:%a' .; }
'''
CHANGE = ROOT_CHECK + r'''
[ "$(state)" = "$3" ] || exit 1
old_uid=$4; old_gid=$5; old_mode=$6
restore() { chown "$old_uid:$old_gid" . && chmod "$old_mode" .; }
trap restore EXIT
chown --from="$old_uid:$old_gid" "$7:$8" .
chmod "$9" .
[ "$(state)" = "${10}" ] || exit 1
trap - EXIT
'''


def root_state(job, path):
    if not managed(job, path):
        return None
    return dc("exec", "-u", "0", job.desktop["Id"], "sh", "-ec", ROOT_CHECK + "state",
              "check", path, job.mounts[path][1])


def permission_target(before, owner):
    if not before or not re.fullmatch(r"\d+:\d+:\d+:\d+:[0-7]{1,3}", before):
        return None
    dev, inode, uid, gid, mode = before.split(":")
    if owner != "1000:1000" or uid + ":" + gid not in ("0:0", owner):
        return None
    after = f"{dev}:{inode}:{owner}:{int(mode, 8) | 0o700:o}"
    return after if before != after else None


def access(cid, target):
    return dc("exec", "--user", "abc", cid, "sh", "-ec",
              'test -d "$1" && test ! -L "$1" && test -r "$1" && test -w "$1" && test -x "$1"',
              "access", target) is not None


def permissions(job, report):
    cid = job.desktop["Id"]
    owner = dc("exec", cid, "sh", "-ec", 'echo "$(id -u abc):$(id -g abc)"')
    for target in ("/config", *SLOTS):
        if access(cid, target):
            report.note(target + " 普通用户可读写、可进入")
            continue
        before = root_state(job, target) if target in SLOTS else None
        after = permission_target(before, owner)
        if after:
            report.corrections[target] = (before, after)
            report.issue(target + " 权限异常", "仅修复本实例工作卷根目录的所有者及用户读写执行权限。")
        else:
            report.issue(target + " 权限异常或挂载不可访问", "核对共享路径、卷归属和只读选项。登录卷、主机目录和归属不明的卷不会自动改权。", True)


def inspect_instance(job, quiet=False, quick=False):
    report = Report(quiet=quiet)
    net, cid = job.net["Id"], job.desktop["Id"]
    upstream = parse_proxy(job.proxy.read_bytes()) if job.proxy.is_file() and job.proxy.stat().st_size <= 1024**2 else None
    if upstream:
        report.note("SOCKS5 配置结构正常")
    else:
        raw = active_proxy(job)
        if raw and reachable(cid=cid, quick=quick):
            report.recovery = hashlib.sha256(raw).hexdigest()
            report.issue("本地代理文件丢失或损坏，但原网关仍能联网", "可恢复该实例已校验的网关副本。")
        else:
            report.issue("代理文件缺失、损坏或使用了自定义格式", "核对 sing-box.json 与可信备份。没有安全可用的网关副本。", True)
    ns, ds = [c["State"]["Status"] for c in (job.net, job.desktop)]
    if not quiet:
        print(f"  网关 {ns} · 桌面 {ds} · 本机端口 {job.port}")
    if any(s not in ("running", "exited", "created") for s in (ns, ds)):
        report.issue("存在暂停、反复重启或异常退出的容器", "先查看 logs，核对资源和配置。不会强制删除容器。", True)
        return report
    if ns != "running":
        report.issue("网关未运行，无法检查代理出口", "若非有意停止，可按原顺序启动网关和桌面。")
        report.action = "start" if ds != "running" else "network"
    elif not upstream:
        pass
    elif not gateway_ok(job):
        report.issue("网关中的代理或 DNS 与本地文件不一致，或配置校验失败",
                     "请核对原目录与代理配置，先备份再通过原启动入口同步。不会自动覆盖任一版本。", True)
    elif job.net["State"].get("Health", {}).get("Status") == "starting":
        report.issue("网关仍在启动", "请稍候再检查。", True)
    elif not tunnel(net) or job.net["State"].get("Health", {}).get("Status") == "unhealthy":
        report.issue("网关健康检查或 TUN 失败", "可重启原网关。若仍失败请检查 /dev/net/tun 和 NET_ADMIN。")
        report.action = "network"
    else:
        report.note("网关配置与本地一致，TUN 正常")
    if ds != "running":
        report.issue("桌面未运行，部分检查暂不可用", "确认后启动原容器并复查。若有意停止可取消。")
        report.action = report.action or "start"
        return report
    if not http_ready(job.port) or dc("exec", cid, "pgrep", "-x", "xfce4-session") is None:
        report.issue("桌面 HTTP 或 XFCE 未就绪", "刚启动时请先等候。长时间无响应可重启原桌面。")
        report.action = report.action or "desktop"
    else:
        report.note(f"桌面 HTTP 和 XFCE 正常  http://127.0.0.1:{job.port}/")
    if dc("exec", cid, "bash", "-ec", m.HEALTH) is None:
        report.issue("身份文件、输入模块或 DMI 挂载自检异常", "请检查启动日志及只读挂载，勿删除登录卷或身份文件。", True)
    else:
        report.note("身份文件、输入模块和 DMI 自检通过")
    permissions(job, report)
    if upstream and ns == "running" and not report.blocked and report.action != "network":
        if reachable(cid=cid, quick=quick):
            report.note("桌面经网关联网正常，HTTP 204")
        elif not quick and local_upstream(net, upstream) and reachable(port=upstream["server_port"]):
            report.issue("主机 SOCKS5 正常但容器无法联网", "检查 Docker 网桥访问权限，也可重启网关和桌面。")
            report.action = "network"
        else:
            report.issue("桌面外网探测失败", "检查代理服务、SOCKS5 端口、网桥访问权限和 DNS。不会猜测端口或改写代理。")
    elif report.blocked and not quiet:
        print("  已跳过不安全或不完整环境中的外网探测。")
    return report


def change_root(job, path, before, after):
    require(root_state(job, path) == before, "工作卷或权限已变化，请重新检查。")
    args = [*before.split(":")[2:], *after.split(":")[2:]]
    result = dc("exec", "-u", "0", job.desktop["Id"], "sh", "-ec", CHANGE, "repair",
                path, job.mounts[path][1], before, *args, after)
    require(result is not None, "工作卷改权失败，请核对权限记录。")


def fix_permissions(job, changes):
    # No service outage or config writes for a metadata-only repair.
    path = m.BASE / ("repair-" + job.project + "-" + job.stamp + ".json")
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump({"instance": job.name, "volumes": {p: [job.mounts[p][1], *pair]
                                                    for p, pair in changes.items()}}, f)
    print("已记录原权限", path.name)
    applied = []
    try:
        for target, (before, after) in changes.items():
            change_root(job, target, before, after)
            applied.append((target, before, after))
            require(access(job.desktop["Id"], target), "修复后普通用户仍不能写入。")
    except BaseException:
        for target, before, after in reversed(applied):
            try:
                change_root(job, target, after, before)
                print("已恢复原权限", target)
            except Exception:
                print("未能恢复或卷已变化，请核对权限记录", target, path.name)
        raise


def start_gateway(job):
    net = job.net["Id"]
    m.docker("start", net, timeout=90)
    for _ in range(35):
        if dc("inspect", "-f", "{{.State.Health.Status}}", net) == "healthy" and tunnel(net):
            require(gateway_ok(job), "网关配置与本地不一致，停止后续启动。")
            return
        time.sleep(1)
    raise dep.Pause("网关未恢复，请检查 TUN、代理和网关日志。")


def fix_services(job, action):
    # Back up the stopped desktop and verify it before touching the gateway.
    job.preflight()
    job.unchanged()
    cid, net = job.desktop["Id"], job.net["Id"]
    was_net = job.net["State"]["Running"]
    was_desktop = job.was_running
    try:
        if was_desktop:
            m.docker("stop", "--time", "45", cid, timeout=75)
        require(dc("inspect", "-f", "{{.State.Running}}", cid) == "false", "无法确认桌面已停，取消操作。")
        folder = job.backup()
        m.verify_files(folder)
        m.docker("tag", job.old, job.tag)
        job.unchanged()
        if action == "network" and was_net:
            m.docker("stop", "--time", "20", net, timeout=45)
        if not was_net or action == "network":
            start_gateway(job)
        require(gateway_ok(job) and tunnel(net), "网关未就绪，未继续切换。")
        m.docker("start", cid, timeout=90)
        job.wait_ready(job.old)
    except BaseException:
        print("服务恢复未完成，尝试按原容器编号恢复之前的运行状态。")
        # Never stop containers that another process substituted in the meantime.
        if was_net and dc("inspect", "-f", "{{.State.Running}}", net) == "false":
            dc("start", net)
        if was_desktop and dc("inspect", "-f", "{{.State.Running}}", cid) == "false":
            dc("start", cid)
        if not was_desktop and dc("inspect", "-f", "{{.State.Running}}", cid) == "true":
            m.docker("stop", "--time", "45", cid, timeout=75)
        if not was_net and dc("inspect", "-f", "{{.State.Running}}", net) == "true":
            m.docker("stop", "--time", "20", net, timeout=45)
        raise


def describe(report):
    if report.blocked:
        return ""
    if report.recovery:
        return "从本实例正在运行的网关恢复代理 JSON。损坏文件会先单独备份。保留 .env、登录数据和原服务。"
    if report.corrections:
        return ("仅修复 " + "、".join(report.corrections) +
                " 的卷根目录。先记录权限，再将属主设为桌面用户并补齐用户读写执行权限。不递归，不改登录卷或共享目录。")
    if report.action:
        action = {"desktop": "重启原桌面", "network": "恢复原网关和桌面", "start": "启动原有服务"}[report.action]
        return f"{action}。请先保存工作。桌面会短暂停止，先备份配置、登录卷和工作文件（含共享目录）并校验。保留原容器，不重建。"
    return ""


def run(name, check):
    print("VoidDeck 诊断 ·", name, "·", "仅检查" if check else "修复前逐项确认")
    if os.path.lexists(dep.CONTEXT):
        require(regular(dep.CONTEXT), "Docker 上下文文件为链接或异常文件，停止操作。")
    try:
        _, identity = dep.dependencies(True)
    except dep.Pause as error:
        print("  !", error)
        print("    建议  检查 Docker、Compose、Buildx 和用户权限。可用安装向导补齐依赖或启动原引擎。")
        if check:
            return 1
        config_files(name)
        dep.confirm("调用环境向导重新检查。安装软件或启动引擎前会再次询问，不重新部署。")
        _, identity = dep.dependencies(False)
    attempted = set()
    while True:
        job = validate_job(name)
        require(job.engine == identity, "引擎已变化，停止修复。")
        before = signature(job)
        report = inspect_instance(job)
        if not report.errors:
            print("全部检查通过。" if not attempted else "修复后复查通过。")
            return 0
        print(f"发现 {len(report.errors)} 项需要关注。")
        plan = describe(report)
        kind = "proxy" if report.recovery else "permissions" if report.corrections else "services"
        if not plan or kind in attempted:
            print("请按上方建议处理后重新检查。未执行其他变更。")
            return 1
        if check:
            print("可选修复", plan)
            return 1
        dep.confirm(plan)
        with m.lock():
            fresh = validate_job(name)
            require(signature(fresh) == before, "容器、引擎、挂载或配置已变更，请重新诊断。")
            current = inspect_instance(fresh, quiet=True)
            require(not current.blocked and current.recovery == report.recovery and current.action == report.action and
                    current.corrections == report.corrections and current.errors == report.errors,
                    "故障状态已变化，本次未执行修复。请重新诊断。")
            require(signature(fresh) == before, "复查期间配置发生变化，未执行修复。")
            if report.recovery:
                restore_proxy(fresh, current.recovery, before)
            elif report.corrections:
                fix_permissions(fresh, current.corrections)
            else:
                fix_services(fresh, current.action)
        attempted.add(kind)
        print("\n正在复查…")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("instance", nargs="?", default="default")
    parser.add_argument("--check", action="store_true")
    opts = parser.parse_args()
    if not re.fullmatch("[a-z0-9][a-z0-9-]{0,19}", opts.instance) or opts.instance == "all":
        parser.error("实例名无效，请指定单个实例。")
    os.chdir(ROOT)
    m.QUIET_DOCKER = True
    try:
        return run(opts.instance, opts.check)
    except dep.Pause as exc:
        print("诊断暂停。", exc)
    except (KeyboardInterrupt, EOFError):
        print("已中断，请重新检查当前状态。")
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError):
        print("操作未完成。请检查 Docker 权限、磁盘空间、文件完整性及服务状态。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
