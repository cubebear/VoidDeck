"""Exercise interactive launchers using a pseudo-terminal and local GitHub responses."""
import os
from pathlib import Path
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import time

from deployment import make_fixture, invoke, ROOT


def terminal(root, args, answer=None, timeout=18, prompt="关闭启动检查", **extra):
    master, slave = pty.openpty()
    env = {**os.environ, "NO_BROWSER":"1", "VOIDDECK_AUTO_CHECK":"1", **extra}
    data = bytearray()
    deadline = time.monotonic() + timeout
    try:
        proc = subprocess.Popen(args, cwd=root, env=env, stdin=slave, stdout=slave, stderr=slave)
        while True:
            if time.monotonic() >= deadline:
                proc.kill()
                proc.wait()
                raise AssertionError("Launcher timed out: " + data.decode(errors="replace")[-500:])
            if select.select([master], [], [], 0.1)[0]:
                data.extend(os.read(master, 8192))
                if answer is not None and prompt.encode() in data:
                    os.write(master, (answer + "\n").encode())
                    answer = None
            elif proc.poll() is not None:
                break
        output = data.decode(errors="replace")
        assert proc.returncode == 0 and answer is None, output
        return output
    finally:
        os.close(slave)
        os.close(master)


def offline(root):
    make_fixture(root)
    for file in ("upgrade.py", "release_check.py"):
        shutil.copy(ROOT / "tools" / file, root / "tools")
    (root / "VERSION").write_text("1.0.2\n")
    check = ["bash", "voiddeck", "auto-check"]
    invoke(root, ["bash", "Start.command", "--proxy", "9876", "--no-browser"])
    initial = (root / ".env").read_bytes()
    requests = root / "requests"
    requests.touch()
    (root / "bin/curl").write_text("""#!/bin/bash
case "$*" in *http://127.0.0.1:*) echo '/*dpr*/'; exit 0 ;; esac
echo query >> requests
while [ "$1" != -o ]; do shift; done
case "$3" in *releases/latest) ;; *) exit 70 ;; esac
case "$RESULT" in
    lost) exit 28 ;;
    hang) exec sleep 25 ;;
    invalid) echo 'not json' > "$2"; exit 0 ;;
    *) echo '{"draft":false,"prerelease":false,"tag_name":"v'"${RESULT:-1.0.3}"'","assets":[]}' > "$2" ;;
esac
""")
    cmd = ["bash", "Start.command", "--no-browser"]
    defaults = dict(PATH=str(root / "bin") + os.pathsep + os.environ["PATH"], HOME=str(root),
                    DOCKER_CONTEXT="default", SERVICES="net\ndesktop", SystemRoot=str(root))
    def start(answer=None, args=cmd, **kwargs):
        return terminal(root, args, answer, **{**defaults, **kwargs})

    assert "跳过本次" in start("")
    assert "跳过本次" in start("N", SERVICES="")
    # Starting all instances should ask once, after opening both desktops.
    other = root / "instances/work"
    other.mkdir(parents=True, exist_ok=True)
    (other / ".env").write_bytes(initial.replace(b"3100", b"3170"))
    all_output = start("N", args=["bash", "mac/start.command", "all"])
    assert all_output.count("立即升级") == 1 and "3170" in all_output
    assert "已关闭" in start("D")
    assert "已关闭" in invoke(root, check)
    assert "有新版本" in invoke(root, ["bash","voiddeck","check-update"])
    count = requests.read_bytes()
    assert "桌面地址" in start()
    assert "已开启" in invoke(root, check + ["on"])
    start(args=cmd+["--no-update-check"])
    start(VOIDDECK_AUTO_CHECK="0")
    invoke(root, cmd, SERVICES="net\ndesktop")
    assert requests.read_bytes() == count
    assert "立即升级" not in start(RESULT="1.0.2")
    assert "立即升级" not in start(RESULT="1.0.1")
    for error in ("lost", "invalid", "hang"):
        out = start(RESULT=error)
        assert out.index("桌面地址") < out.index("未能检查更新"), out
    assert "更新操作未完成" in start("Y")
    assert initial == (root / ".env").read_bytes()
    assert "已关闭" in invoke(root, check + ["off"])
    marker = root / ".auto-check-disabled"
    marker.unlink()
    marker.symlink_to(root / ".env")
    invoke(root, check + ["on"], ok=False)
    assert marker.is_symlink() and initial == (root / ".env").read_bytes()
    marker.unlink()
    if shutil.which("pwsh"):
        py = root / "bin/py.exe"
        py.write_text('#!/bin/bash\nshift\nexec python3 "$@"\n')
        ps = ["pwsh", "-NoProfile", "-File", "windows/voiddeck.ps1"]
        assert "已关闭" in invoke(root, ps + ["auto-check","-Mode","off"])
        assert "已开启" in invoke(root, ps + ["auto-check","-Mode","on"])
        harness = root / "launch.ps1"
        harness.write_text("""
function Invoke-WebRequest { [PSCustomObject]@{ Content = '/*dpr*/' } }
& "$PSScriptRoot/windows/voiddeck.ps1" -Action start -NoBrowser -NoUpdateCheck:($args[0] -eq 'skip')
""")
        ps = ["pwsh","-NoProfile","-File","launch.ps1"]
        assert "已关闭" in start("D",args=ps)
        invoke(root, check + ["on"])
        assert "立即升级" not in start(args=ps + ["skip"])
        print("PASS PowerShell prompt, persistent toggle and one-time override")
    print("PASS start, reopen, skip, opt out, re-enable, noninteractive, network failure and timeout")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--accept":
        # Only used inside the disposable Docker fixture.
        assert Path.cwd().name == "Test Project" and sys.argv[2].startswith("mt-")
        output = terminal(Path.cwd(), ["bash","Start.command",sys.argv[2],"--no-browser"],"Y",timeout=420)
        print(output)
        assert "升级完成 v9.9.1" in output
    else:
        with tempfile.TemporaryDirectory(prefix="VoidDeck start ") as tmp:
            offline(Path(tmp))
