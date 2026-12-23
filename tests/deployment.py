"""Offline CLI regression tests. All state lives under a disposable temporary directory."""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def invoke(root, args, ok=True, **extra):
    env = dict(PATH=str(root / "bin") + os.pathsep + os.environ["PATH"],
               HOME=str(root), DOCKER_CONTEXT="default", SystemRoot=str(root), **extra)
    result = subprocess.run(args, text=True, cwd=root, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=25)
    if (result.returncode == 0) != ok:
        raise AssertionError(result.stdout)
    return result.stdout


def make_fixture(root):
    for folder in ("mac", "windows"):
        shutil.copytree(ROOT / folder, root / folder)
    (root / "tools").mkdir()
    shutil.copy(ROOT / "tools/diagnose.sh", root / "tools")
    shutil.copy(ROOT / "tools/maintenance.py", root / "tools")
    for src in ("voiddeck", "Start.command", ".env.example", "compose.dmi.yaml"):
        shutil.copy(ROOT / src, root / src)
    (root / "proxy").mkdir()
    shutil.copy(ROOT / "proxy/sing-box.json.example", root / "proxy")
    (root / "bin").mkdir()
    (root / "System32").mkdir()
    scripts = {
        "bin/py.exe": 'printf "%s\\n" "$@" > pyargs; exit "${PY_RESULT:-0}"',
        "bin/uname": "echo Linux",
        "bin/lsof": 'case "$*" in *TCP:3080*) exit 0 ;; *) exit 1 ;; esac',
        "bin/curl": 'case "$*" in *http://127.0.0.1:*) echo "/*dpr*/" ;; *) echo 204 ;; esac',
        "System32/curl.exe": "echo 204",
        "bin/docker": """
echo "$*" >> commands
case "$*" in
  "info --format "*MemTotal*) echo 4/4000000000 ;;
  "info --format "*) echo "${PLATFORM:-linux/amd64}" ;;
  "volume inspect "*) exit 1 ;;
  *"--entrypoint awk"*) echo 172.17.0.1 ;;
  *"check -c stdin"*) cat >/dev/null ;;
  *" --device "*) cat > engine.input; exit "${TUN_RESULT:-0}" ;;
  *"ps --status running --services") if [ -n "$SERVICES" ]; then echo "$SERVICES"; fi ;;
  *"exec -T desktop sh -s -- desktop") cat > desktop.input; exit "${PROBE_RESULT:-0}" ;;
esac
exit 0
""",
    }
    for name, body in scripts.items():
        path = root / name
        path.write_text("#!/bin/bash\n" + body + "\n")
        path.chmod(0o755)


def test_doctor(root, cli):
    invoke(root, cli + ["doctor"], SERVICES="net", ok=False)
    invoke(root, cli + ["doctor"], SERVICES="net\ndesktop")
    invoke(root, cli + ["doctor"], SERVICES="net\ndesktop", PROBE_RESULT="1", ok=False)
    expected = (root / "tools/diagnose.sh").read_text().strip()
    for stage in ("engine", "desktop"):
        assert (root / (stage + ".input")).read_text().strip() == expected
    assert "engine 4/4000000000" in (root / "commands").read_text()


def diagnostics(root):
    # No real mounts, account data or network. Feed the same POSIX script as the launchers.
    script = (ROOT / "tools/diagnose.sh").read_text()
    script = script.replace("test -c /dev/net/tun", "true").replace("/sys/class/net/tun0", "./tun0")
    script = script.replace("/config/", "./config/").replace("dpkg-query", "package_status")
    (root / "probe").write_text("""
ip() { :; }
df() { echo "overlay 1000 0 1000 0% /"; }
package_status() { echo 'install ok installed'; }
chromium() { :; }
curl() {
    case "$*" in
        *gstatic*) return 6 ;;
        *google.com*) echo "${HTTP_RESULT:-204}" ;;
        *) return 1 ;;
    esac
}
""" + script)
    output = invoke(root, ["sh", "probe", "engine", "4/4000000000"])
    assert "单套建议" in output and "15 GB" in output
    assert "单套建议" not in invoke(root, ["sh", "probe", "engine", "8/9000000000"])
    cli = ["sh", "probe", "desktop"]
    assert "tun0 未就绪" in invoke(root, cli, ok=False)
    (root / "tun0").mkdir()
    output = invoke(root, cli)
    assert "Claude Code 尚未就绪" in output and "等待 Claude 扩展" in output
    assert "域名解析失败" in output and "www.google.com 返回 HTTP 204" in output
    assert "实际为 200" in invoke(root, cli, HTTP_RESULT="200", ok=False)
    for browser in ("chromium", "google-chrome"):
        manifest = root / "config/.config" / browser / "Profile 1/Extensions/fcoeoabgfenejglbffodgkkbkcdhcgfn/1/manifest.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text("{}")
    assert "已检测到 Claude 扩展文件" in invoke(root, cli)
    print("PASS resource warnings, missing TUN, app hints, DNS fallback and unexpected HTTP response")


def update_status(root):
    # Isolate package and CLI status handling from the actual updater and system paths.
    code = (ROOT / "desktop/root/usr/local/bin/box-update").read_text()
    code = (code[code.index("cli_version()"):code.index("# 3)")] +
            code[code.index('if [ "$after_desktop"'):])
    (root / "update").write_text("""
set -uo pipefail
QUIET=0
log() { echo "$*"; }
before_desktop=1
after_desktop=1
ext_ver=""
browser=chromium
su() {
    case "$*" in
        *--version*) if [ -f installed ]; then echo 1.0; else return 1; fi ;;
        *) if [ "$UPDATE" = fail ]; then return 1; else touch installed; fi ;;
    esac
}
""" + code.replace("/config/.local/bin/claude", "./cli"))
    args = ["bash", "update"]
    out = invoke(root, args, ok=False, UPDATE="fail")
    assert "版本检查失败" in out and "CLI 已是最新" not in out
    assert "CLI 已安装" in invoke(root, args, UPDATE="ok")
    (root / "cli").touch(mode=0o755)
    assert "版本检查失败" in invoke(root, args, ok=False, UPDATE="fail")
    assert "CLI 已是最新" in invoke(root, args, UPDATE="ok")
    print("PASS failed installation, successful retry, failed and unchanged CLI update")


def hostrun_options(root):
    # Exercise mapping selection and SSH error handling without connecting or writing SSH files.
    source = (ROOT / "desktop/root/usr/local/bin/box-hostrun-setup").read_text()
    setup = source[source.index('ALIAS="host"'):source.index("replace_block()")]
    handshake = source[source.index("SSH_ERR="):source.index('ok "ssh $ALIAS')]
    (root / "setup").write_text("""
set -u
CONF_DIR="$PWD/empty"
HOST_SKILLS_DIR=/would-be-auto-added
KEY="$PWD/key"
ssh() { echo "$SSH_ERROR" >&2; return 255; }
""" + setup.replace('[ -d "$vm_p" ]', 'true') + """
printf 'MAP=%s\\n' "${MAPS[@]}"
""" + handshake)
    (root / "key.pub").write_text("TEST_PUBLIC_KEY")
    cli = ["bash", "setup", "--host-user", "demo", "--map", "/workspace/code=/Users/demo/project"]
    out = invoke(root, cli, ok=False, SSH_ERROR="Permission denied (publickey).")
    assert "TEST_PUBLIC_KEY" in out and "MAP=/workspace/code=/Users/demo/project" in out
    assert "would-be-auto-added" not in out
    out = invoke(root, cli, ok=False, SSH_ERROR="Host key verification failed.")
    assert "主机指纹" in out and "TEST_PUBLIC_KEY" not in out
    print("PASS explicit hostrun mappings and SSH failure handling")


def unix(root):
    cli = ["bash", "voiddeck"]
    for params in (["../other"], ["--port","0"], ["--scale","3"], ["--proxy","host:99999"]):
        invoke(root, cli + ["start"] + params, ok=False)
    invoke(root, cli + ["doctor"], PLATFORM="windows/amd64", ok=False)
    invoke(root, cli + ["doctor"], TUN_RESULT="1", ok=False)
    invoke(root, cli + ["start","--port","3080"], ok=False)
    assert not (root / ".env").exists()
    invoke(root, ["bash", "Start.command", "--proxy", "9876", "--build-proxy", "9877", "--no-browser"])
    env = (root / ".env").read_text()
    assert "DESKTOP_PORT=3100" in env and "BOX_SCALE=1" in env
    assert "PROXY_URL=http://172.17.0.1:9877" in env
    cfg = json.loads((root / "proxy/sing-box.json").read_text())
    assert cfg["outbounds"][0]["server"] == "172.17.0.1"
    invoke(root, cli + ["start","--no-browser"])
    assert env == (root / ".env").read_text()
    invoke(root, cli + ["proxy","--proxy","192.0.2.1:9090","--build-proxy","direct"])
    assert "PROXY_URL=" in (root / ".env").read_text().splitlines()
    assert "up -d --no-build" in (root / "commands").read_text()
    test_doctor(root, cli)
    print("PASS Linux-like CLI, port conflict, separate proxy, restart and validation")


def windows(root):
    if not shutil.which("pwsh"):
        print("SKIP PowerShell runtime")
        return
    # PowerShell runs the actual entry point. Substitute the OS-specific network/UI commands.
    # Test a deterministic port conflict without needing permission to bind host sockets.
    entry = root / "windows/voiddeck.ps1"
    code = entry.read_text()
    code = code[:code.index("function Test-FreePort")] + (
        "function Test-FreePort([int]$Number) { return $Number -ne 3080 }\n"
        + code[code.index("if ($Action -in 'backup','rebuild'"):])
    entry.write_text(code)
    harness = root / "run.ps1"
    harness.write_text("""
# Socket binding is not available in all test sandboxes. The listener remains real on Windows.
function Invoke-WebRequest { [PSCustomObject]@{ Content = '/*dpr*/' } }
& "$PSScriptRoot/windows/voiddeck.ps1" -Action $args[0] -Proxy 8765 -BuildProxy 8766 -Scale 1 -NoBrowser
exit $LASTEXITCODE
""")
    cli = ["pwsh","-NoProfile","-NonInteractive","-File",str(harness)]
    for action in ("backup", "rebuild", "rollback", "verify", "restore", "check-update", "upgrade", "cleanup"):
        invoke(root, cli + [action])
        args = (root / "pyargs").read_text().splitlines()
        assert args == ["-3", "-u", str(root / "tools/maintenance.py"), action], args
    invoke(root, ["pwsh", "-NoProfile", "-File", str(entry), "cleanup", "-Keep", "5", "-Check"])
    assert (root / "pyargs").read_text().splitlines()[-4:] == ["cleanup", "--check", "--keep", "5"]
    policy = ["pwsh", "-NoProfile", "-File", str(entry), "auto-cleanup"]
    for flags, expected in [([], ["status"]), (["-Mode", "on", "-Keep", "5"], ["on", "--keep", "5"]),
                            (["-Mode", "off"], ["off"]), (["-Mode", "setup"], ["setup"])]:
        invoke(root, policy + flags)
        assert (root / "pyargs").read_text().splitlines()[3:] == ["auto-cleanup", *expected]
    invoke(root, policy + ["-Mode", "on", "-Keep", "0"], ok=False)
    invoke(root, cli + ["rollback"], PY_RESULT="1", ok=False)
    invoke(root, cli + ["doctor"])
    assert not (root / ".env").exists()
    invoke(root, cli + ["start"])
    env = (root / ".env").read_text()
    assert "DESKTOP_PORT=3081" in env
    assert "PROXY_URL=http://host.docker.internal:8766" in env and "BOX_SCALE=1" in env
    assert json.loads((root / "proxy/sing-box.json").read_text())["outbounds"][0]["server_port"] == 8765
    assert "up -d --no-build" in (root / "commands").read_text()
    invoke(root, cli + ["proxy"])
    invoke(root, cli + ["stop"])
    test_doctor(root, cli)
    print("PASS PowerShell launcher with simulated Docker and browser")


if __name__ == "__main__":
    if os.name != "posix":
        raise SystemExit("These mock Docker tests run on macOS and Linux.")
    for test in (diagnostics, update_status, hostrun_options, unix, windows):
        with tempfile.TemporaryDirectory(prefix="VoidDeck Test ") as temp:
            make_fixture(Path(temp))
            test(Path(temp))
