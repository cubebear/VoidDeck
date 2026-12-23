"""Host dependencies for the interactive installer. No package changes during discovery."""
import os
import platform
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

SYSTEM = platform.system()
MAC, WIN = SYSTEM == "Darwin", SYSTEM == "Windows"
ARCH = platform.machine().lower()
ENV = os.environ
POWERSHELL = "powershell.exe"
DESKTOP = (Path(ENV.get("ProgramFiles", "C:/Program Files")) / "Docker/Docker/Docker Desktop.exe"
           if WIN else Path("/Applications/Docker.app"))
CONTEXT = Path(".docker-context")
PLUGINS = ("compose", "buildx")


class Pause(Exception):
    pass


def probe(*args):
    try:
        p = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode == 0:
        # wsl.exe on older Windows emits UTF-16 even through a pipe.
        return p.stdout.replace(b"\0", b"").decode("utf-8", "replace").strip()
    return None


def confirm(message):
    print("\n" + message)
    if not sys.stdin.isatty():
        raise Pause("需要交互终端，未授权执行。")
    if input("确认执行这一步？[y/N] ").strip().lower() not in ("y", "yes"):
        raise Pause("已取消本步骤。")


def execute(*args):
    if subprocess.call(args):
        raise Pause(f"{Path(args[0]).name} 未完成，请检查上方提示。")


def report_host():
    if SYSTEM not in ("Linux", "Darwin", "Windows") or ARCH not in ("x86_64", "amd64", "arm64", "aarch64"):
        raise Pause("需要 x86_64 或 arm64 的 macOS、Windows 或 Linux。")
    disk = shutil.disk_usage(".").free / 1e9
    ram = None
    if MAC:
        ram = probe("sysctl", "-n", "hw.memsize")
    elif WIN:
        ram = probe(POWERSHELL, "-NoProfile", "-Command", "(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory")
    elif Path("/proc/meminfo").exists():
        ram = str(int(Path("/proc/meminfo").read_text().split()[1]) * 1024)
    memory = f"{int(ram)/1e9:.1f} GB" if ram and ram.isdigit() else "未知"
    print(f"{SYSTEM} {platform.release()} {ARCH} · Python {platform.python_version()} · "
          f"{os.cpu_count() or '?'} CPU · 内存 {memory} · 当前盘剩余 {disk:.1f} GB")
    print("建议主机 16 GB 内存，Docker 约 8 GB，磁盘预留 15 GB。首次构建约 6 GB，另需系统软件空间。")
    if disk < 15:
        print("注意，当前盘可用空间偏少。请检查 Docker 存储盘。")


def context():
    saved = CONTEXT.read_text(encoding="utf-8").strip() if CONTEXT.exists() else None
    selected = ENV.get("DOCKER_CONTEXT")
    if ENV.get("DOCKER_HOST") or (selected and saved is not None and selected != saved):
        raise Pause("请取消 DOCKER_HOST 或与本目录不一致的 DOCKER_CONTEXT，核对本机引擎后再试。")
    name = selected or (saved if saved is not None else probe("docker", "context", "show") or "default")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", name):
        raise Pause("Docker 上下文无效。")
    if saved is not None:
        ENV["DOCKER_CONTEXT"] = saved
    return name


def engine(name):
    endpoint = probe("docker", "context", "inspect", name, "--format", "{{.Endpoints.docker.Host}}")
    if not endpoint:
        return None
    if not endpoint.startswith(("unix:///", "npipe:////./pipe/")):
        raise Pause("仅支持本机 Docker 套接字，拒绝连接远程上下文。")
    info = probe("docker", "--context", name, "info", "--format",
                 "{{.OSType}} {{.Architecture}} {{.NCPU}} {{.MemTotal}} {{.ID}}")
    if not info:
        return None
    values = info.split()
    if (len(values) != 5 or values[0] != "linux" or
            values[1] not in ("amd64", "arm64", "x86_64", "aarch64") or not values[3].isdigit()):
        raise Pause("需要 amd64 / arm64 Linux 容器，请检查引擎模式。")
    return values


def linux_packages(missing, distro):
    deb = distro in ("ubuntu", "debian")
    if not deb and distro != "fedora":
        raise Pause("未识别为 Ubuntu、Debian 或 Fedora，请按发行版说明补齐所列依赖后重试。")
    ce = probe("dpkg-query", "-W", "-f=${Status}", "docker-ce-cli") == "install ok installed" if deb else (
        probe("rpm", "-q", "docker-ce-cli") is not None)
    names = {"docker": "docker.io" if deb else "moby-engine",
             "compose": "docker-compose-v2" if distro == "ubuntu" else "docker-compose",
             "buildx": "docker-buildx", "curl": "curl"}
    if ce:
        names.update(docker="docker-ce", compose="docker-compose-plugin", buildx="docker-buildx-plugin")
    packages = [names[k] for k in missing]
    if not ce and "docker" in missing and distro in ("debian", "fedora"):
        packages.append("docker-cli")
    return ("apt-get" if deb else "dnf"), packages


def admin():
    if os.geteuid() == 0:
        return []
    if not shutil.which("sudo"):
        raise Pause("需要管理员安装缺少的软件，请联系系统管理员。")
    return ["sudo"]


def install_linux(missing):
    release = Path("/etc/os-release")
    distro = next((s[3:].strip('"') for s in release.read_text().splitlines() if s.startswith("ID=")), "") if release.exists() else ""
    if "docker" in missing and (shutil.which("dockerd") or Path("/var/lib/docker").exists()):
        raise Pause("发现已有 Docker 服务或数据，请先恢复原 Docker 客户端。")
    manager, packages = linux_packages(missing, distro)
    prefix = admin() + [manager]
    print(f"将通过 {manager} 安装 " + "、".join(packages))
    if manager == "apt-get":
        confirm("需管理员权限。将刷新 APT 软件索引，检查包版本后再确认安装。")
        execute(*prefix, "update")
        for package in packages:
            policy = probe("apt-cache", "policy", package) or ""
            version = re.search(r"Candidate:\s+(?:\d+:)?(\d+)", policy)
            if not version or (package == "docker-compose" and int(version[1]) < 2):
                raise Pause(f"软件源缺少适用的 {package}，请按 Docker 官方说明安装 Engine、Compose v2+ 和 Buildx。")
        options = ["--no-remove", "--no-upgrade", "-y"]
    else:
        options = []  # retain DNF's own transaction review
    confirm("使用管理员权限安装 " + "、".join(packages) + " 及其依赖，系统可能自动启动 Docker 服务。")
    execute(*prefix, "install", *options, *packages)


def colima_plugins(missing):
    prefix = probe("brew", "--prefix")
    if not prefix:
        raise Pause("无法确定 Homebrew 安装位置。")
    dest = Path(ENV.get("DOCKER_CONFIG") or Path.home()/".docker") / "cli-plugins"
    for key in PLUGINS:
        if key not in missing or probe("docker", key, "version") is not None:
            continue
        src = Path(prefix) / "lib/docker/cli-plugins" / ("docker-" + key)
        target = dest / src.name
        if not src.is_file() or dest.is_symlink() or os.path.lexists(target):
            raise Pause(f"无法安全启用 {key}，请手动检查 Docker 插件路径。")
        confirm(f"仅为当前用户添加插件链接 {target} → {src}。保留 Docker 配置文件。")
        dest.mkdir(parents=True, exist_ok=True)
        target.symlink_to(src)


def install_mac(missing, mode):
    if "curl" in missing:
        raise Pause("请先恢复系统 curl。")
    if mode == "desktop":
        if DESKTOP.exists() or shutil.which("docker"):
            raise Pause("已发现 Docker，请先完成 Docker Desktop 初始化或修复现有插件。")
        packages = ["--cask", "docker-desktop"]
    else:
        packages = ["docker-" + x if x in PLUGINS else x for x in missing]
    if not shutil.which("brew"):
        execute("bash", "tools/bootstrap.sh", "--bootstrap-brew")
    ENV["HOMEBREW_NO_INSTALL_CLEANUP"] = "1"
    packages = [p for p in packages if p.startswith("--") or not probe("brew", "list", "--versions", p)]
    if packages and packages != ["--cask"]:
        confirm("通过 Homebrew 安装 " + " ".join(packages) + " 及其依赖。可能提示管理员授权。Docker Desktop 另需接受其许可。")
        execute("brew", "install", *packages)
    if mode == "colima":
        colima_plugins(missing)


def wsl_step():
    version = probe("wsl.exe", "--version") or ""
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", version)
    if not match:
        return "--update" if probe("wsl.exe", "--status") is not None else "--install --no-distribution"
    if tuple(map(int, match.groups())) < (2, 1, 5):
        return "--update"
    if probe("wsl.exe", "--status") is None:
        raise Pause("WSL 未就绪，请检查虚拟化与 Windows 可选功能，按系统提示重启。")
    return ""


def install_windows(missing, wsl):
    if "curl" in missing:
        raise Pause("请先恢复系统 curl.exe。")
    if wsl:
        confirm(f"以管理员权限执行 wsl.exe {wsl}，可能启用虚拟化组件。不会自动重启或删除发行版。")
        execute(POWERSHELL, "-NoProfile", "-Command",
                "$ErrorActionPreference='Stop'; $p=Start-Process -FilePath (Join-Path $env:SystemRoot 'System32\\wsl.exe') "
                f"-ArgumentList '{wsl}' -Verb RunAs -Wait -PassThru; exit $p.ExitCode")
        raise Pause("WSL 步骤已完成。请按系统提示重启，再双击 Install.bat。")
    if DESKTOP.exists() or shutil.which("docker"):
        raise Pause("检测到已有 Docker，请完成 Desktop 初始化或修复客户端插件。")
    if not shutil.which("winget.exe"):
        raise Pause("请安装 Microsoft 应用安装程序 (WinGet) 再重试。")
    confirm("将通过 WinGet 安装 Docker.DockerDesktop。可能需要管理员权限和重启，请阅读 Docker 许可。")
    execute("winget.exe", "install", "--exact", "--source", "winget", "--id",
            "Docker.DockerDesktop", "--no-upgrade", "--interactive")


def linux_access():
    # Never alter group membership or socket permissions on the user's behalf.
    if probe("systemctl", "is-active", "docker") == "active":
        raise Pause("Docker 服务已启动但无法访问。请用当前账号检查 docker info，"
                    "请管理员配置非 root 访问或使用 Rootless Docker，不要放宽套接字权限。")


def start_engine(mode, name, pinned):
    if mode == "desktop" and DESKTOP.exists() and name in ("default", "desktop-linux"):
        confirm("启动 Docker Desktop，请在应用内完成初次设置并使用 Linux 容器。")
        if WIN:
            subprocess.Popen([str(DESKTOP)])
        else:
            execute("open", "-a", "Docker")
    elif mode == "colima":
        if name != "colima" and not name.startswith("colima-"):
            raise Pause("请先确认 Colima 上下文。")
        profile = name[7:] if name != "colima" else "default"
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", profile):
            raise Pause("Colima 配置名不合法。")
        folder = Path(ENV.get("COLIMA_HOME") or Path.home()/".colima") / profile
        flags = []
        if not folder.exists():
            if name != "colima-voiddeck" or Path(".env").exists():
                raise Pause("未找到原 Colima 配置，请先检查原虚拟机。")
            flags = ["--cpu", str(min(os.cpu_count() or 2, 4)), "--memory", "8"]
        confirm(f"启动 Colima 配置 {profile}。新建虚拟机分配最多 4 CPU、8 GiB，不切换全局上下文。")
        execute("colima", "start", "--profile", profile, "--activate=false", *flags)
    elif SYSTEM == "Linux" and name == "default" and shutil.which("systemctl"):
        linux_access()
        confirm("使用管理员权限启动本机 docker.service，可能恢复原服务的容器。")
        execute(*admin(), "systemctl", "start", "docker")
    else:
        raise Pause("请先启动原有本机引擎并检查 docker info。")
    for _ in range(60):
        if engine(name):
            return name
        if not pinned and mode == "desktop" and name == "default" and engine("desktop-linux"):
            return "desktop-linux"
        if SYSTEM == "Linux" and Path("/var/run/docker.sock").exists() and not os.access("/var/run/docker.sock", os.W_OK):
            linux_access()
        time.sleep(2)
    raise Pause("Docker 还未就绪。请确认引擎、用户权限及重启提示。")


def plugin_ready(item):
    version = probe("docker", item, "version")
    if not version or item != "compose":
        return bool(version)
    match = re.search(r"(?:^|\s)v?(\d+)\.", version)
    return bool(match and int(match[1]) >= 2)


def dependencies(check):
    report_host()
    if WIN:
        ENV["PATH"] += os.pathsep + str(DESKTOP.parent/"resources/bin")
    if SYSTEM == "Linux":
        ENV["LC_MESSAGES"] = "C"
        ENV.pop("LC_ALL", None)
    name = context()
    info = engine(name)
    pinned = bool(CONTEXT.exists() or ENV.get("DOCKER_CONTEXT") or Path(".env").exists())
    mode = "linux"
    if MAC or WIN:
        mode = "desktop"
        if not info and name == "default" and not pinned and DESKTOP.exists() and engine("desktop-linux"):
            name = "desktop-linux"
            info = engine(name)
        if MAC and name.startswith("colima"):
            mode = "colima"
        elif MAC and not info and name == "default" and not pinned and not DESKTOP.exists():
            if shutil.which("colima") or shutil.which("docker"):
                mode = "colima"
            elif not check:
                if not sys.stdin.isatty():
                    raise Pause("请在终端选择 Docker 引擎。")
                choice = input("新安装选择 1 Docker Desktop 或 2 Colima [1] ").strip()
                if choice not in ("", "1", "2"):
                    raise Pause("未选择引擎。")
                mode = "colima" if choice == "2" else "desktop"
            if mode == "colima":
                names = (probe("docker", "context", "ls", "--format", "{{.Name}}") or "").splitlines()
                local = [n for n in names if n == "colima" or n.startswith("colima-")]
                if len(local) > 1:
                    raise Pause("发现多个 Colima 引擎，请用 DOCKER_CONTEXT 指定一个。")
                name = local[0] if local else "colima-voiddeck"
                info = engine(name)
    missing = []
    cli = shutil.which("docker")
    if not cli:
        missing.append("docker")
    elif SYSTEM == "Linux" and not info and not pinned and name == "default":
        if Path(cli).resolve().name == "podman":
            raise Pause("发现 Podman 兼容命令，请先手动选择 Docker 引擎。")
        if probe("systemctl", "show", "docker.service", "--property=LoadState", "--value") == "not-found":
            missing.append("docker")
    for item in PLUGINS:
        if not plugin_ready(item):
            missing.append(item)
    if not shutil.which("curl"):
        missing.append("curl")
    if mode == "colima":
        for tool in ("jq", "colima"):
            if not shutil.which(tool) and (not info or tool == "jq"):
                missing.append(tool)
    wsl = wsl_step() if WIN and not info and not DESKTOP.exists() and not shutil.which("docker") else ""
    print(f"Docker 上下文 {name} · " + ("已连接" if info else "未连接"))
    print("缺少或不兼容的组件  " + ("、".join(missing + (["WSL 2"] if wsl else [])) or "无"))
    if check and (missing or wsl or not info):
        raise Pause("检查未通过，请运行安装向导或手动补齐环境。")
    if not info and ((name not in ("default", "desktop-linux") and mode != "colima")
                     or (pinned and not shutil.which("docker"))):
        raise Pause("已有引擎设置，无法安全选择其他引擎。请先恢复原 Docker 环境。")
    if not info and mode == "desktop" and not DESKTOP.exists() and name == "default" and shutil.which("docker"):
        raise Pause("已有 Docker 客户端，请先启动原引擎。")
    if missing or wsl:
        if MAC:
            install_mac(missing, mode)
        elif WIN:
            install_windows(missing, wsl)
        else:
            install_linux(missing)
        for item in missing:
            if item in PLUGINS:
                if plugin_ready(item):
                    continue
            elif shutil.which(item):
                continue
            raise Pause(f"{item} 尚未就绪，请检查安装输出及 PATH，重开终端后再试。")
    if not info and not engine(name):
        name = start_engine(mode, name, pinned)
    info = engine(name)
    if not info:
        raise Pause("无法连接原 Docker 引擎。")
    ENV["DOCKER_CONTEXT"] = name
    print(f"Docker Linux/{info[1]} · {info[2]} CPU · {int(info[3])/1e9:.1f} GB 内存 · Compose、Buildx、curl 已就绪")
    return name, info[4]
