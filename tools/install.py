"""Install into an empty project, resume an interrupted installation, or diagnose in place."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import socket
import stat
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from maintenance import lock
from dependencies import (CONTEXT, ENV, POWERSHELL, WIN, Pause, confirm, dependencies,
                          engine, execute, probe)

CONFIG = Path(".env")
PROXY = Path("proxy/sing-box.json")
MARK = Path(".setup.install")
OVERRIDE = Path("compose.override.yaml")
STATE = (CONFIG, PROXY, CONTEXT, MARK, OVERRIDE)


def safe_files():
    if any(k.startswith("RESTORED_") for k in ENV) or any(ENV.get(k) for k in (
                                 "COMPOSE_FILE", "COMPOSE_PROJECT_NAME", "COMPOSE_ENV_FILES",
                                 "DATA_VOLUME", "DATA_DIR", "SINGBOX_CONFIG", "DESKTOP_IMAGE",
                                 "CODE_DIR", "DESKTOP_DIR", "DOWNLOADS_DIR", "SKILLS_DIR")):
        raise Pause("检测到外部 Compose 或挂载设置。请在干净的终端运行向导。")
    for item in (*STATE, PROXY.parent, Path(".env.example"), Path("proxy/sing-box.json.example"),
                 Path("compose.yaml"), Path("compose.dmi.yaml")):
        if not os.path.lexists(item):
            if item not in STATE:
                raise Pause("缺少项目模板，请完整解压分发包。")
            continue
        s = item.lstat()
        if (stat.S_ISLNK(s.st_mode) or getattr(s, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or (not item.is_dir() if item == PROXY.parent else not item.is_file() or s.st_nlink != 1)):
            raise Pause(f"发现链接或异常文件 {item}，已停止。")
    if (OVERRIDE.exists() and OVERRIDE.read_bytes() != Path("compose.dmi.yaml").read_bytes()
            or any(Path(x).exists() for x in ("compose.override.yml", "docker-compose.override.yml", "docker-compose.override.yaml"))):
        raise Pause("发现自定义 Compose 覆盖配置，请在原目录按原方式管理。")
    if PROXY.exists() and not CONFIG.exists():
        raise Pause("仅找到已有代理配置，请先恢复对应的 .env。")
    if CONFIG.exists() and not MARK.exists() and not PROXY.exists():
        raise Pause("已有配置缺少代理，请先检查原文件或恢复备份。")
    if CONFIG.exists() and re.search(r"(?m)^\s*(?:export\s+)?(?:COMPOSE_|DOCKER_)", CONFIG.read_text(encoding="utf-8-sig")):
        raise Pause("发现自定义 Compose 或 Docker 设置，向导不会修改它们。")


def token(name, engine_id):
    return hashlib.sha256(f"{Path.cwd()}\0{name}\0{engine_id}".encode()).hexdigest()


def owns_directory(value):
    # Windows can expose the same directory through both an 8.3 and a long name.
    # Compare filesystem identities on both sides, never guess from path prefixes.
    directory = Path(value)
    if not directory.is_absolute() or (os.name == "nt" and not re.fullmatch(r"[A-Za-z]:", directory.drive)):
        return False
    try:
        return directory.samefile(Path.cwd())
    except (OSError, ValueError):
        return False


def inventory(name, engine_id):
    safe_files()
    running = engine(name)
    if not running or running[4] != engine_id:
        raise Pause("Docker 引擎已变化。")
    if MARK.exists() and MARK.read_text().strip() != token(name, engine_id):
        raise Pause("未完成的安装属于其他目录或引擎。请回原目录继续。")
    rows = probe("docker", "ps", "-a", "--filter", "label=com.docker.compose.project=voiddeck",
                 "--format", '{{.Label "com.docker.compose.service"}}\t{{.State}}\t{{.Label "com.docker.compose.project.working_dir"}}')
    volumes = probe("docker", "volume", "ls", "--format", "{{.Name}}")
    if rows is None or volumes is None:
        raise Pause("无法核对 Docker 容器和卷，停止部署。")
    services = {}
    for row in rows.splitlines():
        fields = row.split("\t")
        if (len(fields) != 3 or fields[0] not in ("net", "desktop") or fields[0] in services
                or not owns_directory(fields[2])):
            raise Pause("已有其他目录或无法确认归属的 VoidDeck 容器，请在原目录操作。")
        services[fields[0]] = fields[1]
    data = {v for v in volumes.splitlines() if v.startswith("voiddeck_")}
    if (data or services) and not (CONFIG.exists() and PROXY.exists()):
        raise Pause("已有同名数据卷或容器，拒绝初始化。请在原目录检查或恢复备份。")
    if CONFIG.exists() and not MARK.exists() and not services:
        raise Pause("已有配置但当前引擎没有对应容器。请核对原引擎并使用日常启动入口。")
    if services == {"net": "running", "desktop": "running"}:
        return "running"
    if MARK.exists():
        return "resume"
    if services:
        return "existing"
    return "new"


def local_proxy():
    for port in (7890, 7891, 1080, 10808, 1089):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.35) as conn:
                conn.sendall(b"\x05\x01\x00")
                if conn.recv(2) == b"\x05\x00":
                    return str(port)
        except OSError:
            pass
    return ""


def proxy_input():
    value = ENV.get("VOIDDECK_PROXY")
    if not value:
        candidate = local_proxy()
        hint = f" [检测到本机 {candidate}，回车采用]" if candidate else ""
        value = input("SOCKS5 端口或主机:端口" + hint + " ").strip() or candidate
    if not re.fullmatch(r"(?:[a-zA-Z0-9.-]+:)?[1-9][0-9]{0,4}", value) or int(value.split(":")[-1]) > 65535:
        raise Pause("请输入有效端口，不要填写协议、用户名或密码。")
    ENV["VOIDDECK_PROXY"] = value
    if not ENV.get("VOIDDECK_BUILD_PROXY"):
        build = input("构建 HTTP 端口 [回车使用同一混合端口，输入 direct 直连] ").strip()
        if build:
            ENV["VOIDDECK_BUILD_PROXY"] = build
    build = ENV.get("VOIDDECK_BUILD_PROXY", "direct")
    if build != "direct" and (not re.fullmatch(r"[1-9][0-9]{0,4}", build) or int(build) > 65535):
        raise Pause("构建代理应为端口或 direct。")


def launch(action, no_browser):
    if WIN:
        args = [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                "windows/voiddeck.ps1", "-Action", action, "-NoUpdateCheck", "-NoDiagnose"]
        if no_browser:
            args.append("-NoBrowser")
    else:
        args = ["bash", "voiddeck", action, "--no-update-check", "--no-diagnose"]
        if no_browser:
            args.append("--no-browser")
    execute(*args)


def wizard(check, no_browser):
    safe_files()
    name, identity = dependencies(check)
    state = inventory(name, identity)
    print({"new": "空目录，可首次部署。", "resume": "上次安装未完成，可以继续。",
           "running": "当前目录已有运行中的桌面。", "existing": "已有停止或部分运行的服务。"}[state])
    if check:
        print("环境检查通过。未安装软件、拉取镜像、检测代理或启动服务。")
        return
    if state == "existing":
        raise Pause("已保留原容器，请用 Start 入口启动原桌面。")
    if state == "running":
        confirm("只运行桌面和网络自检，可能拉取网关镜像。保留原容器、配置与数据卷。")
    else:
        confirm("继续部署默认桌面，按需创建本地配置、镜像和数据卷，启动网关和桌面。"
                "首次配置将探测本机常用 SOCKS5 端口，并通过所选代理联网测试。"
                + (f" 将在项目内记录 Docker 上下文 {name}。" if not CONTEXT.exists() else ""))
        if not PROXY.exists():
            proxy_input()
    with lock():
        deploy(name, identity, state, no_browser)


def deploy(name, identity, state, no_browser):
    if inventory(name, identity) != state:
        raise Pause("环境已变化，请重新核对。")
    if state != "running":
        if not CONTEXT.exists():
            with CONTEXT.open("x", encoding="utf-8") as f:
                f.write(name + "\n")
        if not MARK.exists():
            with MARK.open("x", encoding="ascii") as f:
                f.write(token(name, identity) + "\n")
        launch("start", no_browser)
        if inventory(name, identity) != "running":
            raise Pause("容器尚未全部就绪。")
    launch("doctor", True)
    if MARK.exists() and MARK.read_text().strip() == token(name, identity):
        MARK.unlink()
    print("桌面自检已通过。以后请使用 Start 或 bash voiddeck 启动。")


def main():
    os.chdir(ROOT)
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    opts = parser.parse_args()
    try:
        wizard(opts.check, opts.no_browser)
    except (Pause, RuntimeError, EOFError, KeyboardInterrupt, OSError, UnicodeError) as exc:
        print(f"\n部署暂停。{exc} 修复问题后重新运行向导即可继续，每步都会重新检查。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
