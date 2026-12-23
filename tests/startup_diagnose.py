"""Offline tests for bounded startup diagnostics and interactive launchers."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import startup_diagnosis as sd


def policies(work):
    marker = work / ".auto-diagnose-disabled"
    settings = work / ".env"
    settings.write_bytes(b"original")
    with patch.object(sd, "DISABLED", marker):
        for mode in ("status", "off", "off", "on", "on"):
            sd.preference(mode)
            assert marker.exists() == (mode == "off")
        marker.write_bytes(b"foreign")
        for mode in ("on", "off"):
            try:
                sd.preference(mode)
            except ValueError:
                pass
            else:
                raise AssertionError("foreign file accepted")
        assert marker.read_bytes() == b"foreign"
        marker.unlink()
        if os.name != "nt":
            marker.symlink_to(settings)
            try:
                sd.preference("on")
            except ValueError:
                pass
            else:
                raise AssertionError("linked setting accepted")
            assert marker.is_symlink() and settings.read_bytes() == b"original"
            marker.unlink()
        with patch.object(sys.stdin, "isatty", return_value=True), patch.object(sys.stdout, "isatty", return_value=True), \
                patch.object(sd, "choice") as ask, patch.object(subprocess, "run") as run, \
                patch.object(subprocess, "call") as repair, patch.dict(os.environ, VOIDDECK_AUTO_DIAGNOSE="1"):
            sd.preference("off")
            sd.startup("work")
            run.assert_not_called()
            sd.preference("on")
            run.side_effect = subprocess.TimeoutExpired("check", sd.PROBE_SECONDS)
            sd.startup("work")
            assert run.call_args.kwargs["timeout"] == 12 and run.call_args.kwargs["stdin"] == subprocess.DEVNULL
            ask.assert_not_called()
            run.side_effect = None
            run.return_value.stdout = b'[["blocked"], ""]'
            ask.return_value = "y"
            sd.startup("work")
            ask.assert_called_once_with(False)
            repair.assert_not_called()
            run.return_value.stdout = b'[["issue"], "repair"]'
            for reply in ("", "n", "other"):
                ask.return_value = reply
                sd.startup("work")
            repair.assert_not_called()
            ask.return_value = "y"
            sd.startup("work")
            assert repair.call_count == 1 and repair.call_args.args[0][-1] == "work"
            assert settings.read_bytes() == b"original"
    print("PASS preferences, untrusted settings, timeout, refusal and repair handoff")


def interactive(work):
    from deployment import make_fixture, invoke
    from startup_update import terminal
    make_fixture(work)
    shutil.copy(ROOT / "tools/startup_diagnosis.py", work / "tools")
    # Exercise the real controller in an isolated process with a deterministic report.
    (work / "tools/repair.py").write_text('''
import os, time
from pathlib import Path
from types import SimpleNamespace
if __name__ == "__main__":
    print("wizard entered")
    raise SystemExit(1)
dep = SimpleNamespace(CONTEXT=Path(".docker-context"), dependencies=lambda check: ("context","id"), Pause=RuntimeError)
m = SimpleNamespace()
def require(value, msg): assert value, msg
def validate_job(name):
    return SimpleNamespace(engine="id")
def inspect_instance(job, quiet, quick):
    assert quiet and quick
    mode = os.getenv("PROBE")
    if mode == "hang": time.sleep(25)
    if mode == "error": raise ValueError("private-detail")
    return SimpleNamespace(advice=["attention"] if mode else [], errors=bool(mode), blocked=False)
def describe(report):
    return "fix" if report.advice else ""
''')
    invoke(work, ["bash","Start.command","--proxy","9876","--no-browser"])
    initial = (work/".env").read_bytes()
    cmd = ["bash", "Start.command", "--no-browser", "--no-update-check"]
    pref = ["bash", "voiddeck", "auto-diagnose"]
    opts = dict(PATH=str(work/"bin")+os.pathsep+os.environ["PATH"], HOME=str(work), PROBE="",
                SystemRoot=str(work), DOCKER_CONTEXT="default", SERVICES="net\ndesktop", VOIDDECK_AUTO_DIAGNOSE="1")

    def launch(answer=None, args=cmd, **overrides):
        return terminal(work, args, answer, prompt="关闭自动诊断", **{**opts, **overrides})

    for services, message in (("net\ndesktop", "桌面地址"), ("", "已启动")):
        output = launch(SERVICES=services)
        assert "启动诊断通过" in output, output
        assert output.index(message) < output.index("启动诊断通过"), output
    assert "启动诊断" not in invoke(work, cmd, SERVICES="net\ndesktop")
    assert "启动诊断" not in launch(args=cmd+["--no-diagnose"])
    assert "启动诊断" not in launch(VOIDDECK_AUTO_DIAGNOSE="0")
    assert "跳过本次修复" in launch("", PROBE="issue")
    assert "wizard entered" in launch("Y", PROBE="issue")
    out = launch(PROBE="error")
    assert "未完成" in out and "private-detail" not in out
    assert "诊断超时" in launch(PROBE="hang")
    assert "跳过本次修复" in launch(PROBE="issue", timeout=22)
    assert "已关闭" in launch("D", PROBE="issue")
    assert "已关闭" in invoke(work, pref)
    assert "启动诊断" not in launch(PROBE="issue")
    assert "已开启" in invoke(work, pref+["on"])
    other = work / "instances/work"
    other.mkdir(parents=True, exist_ok=True)
    (other / ".env").write_bytes(initial.replace(b"3100", b"3170"))
    out = launch(args=["bash","mac/start.command","all"], VOIDDECK_AUTO_CHECK="0")
    assert out.index("3170") < out.index("启动诊断") and out.count("启动诊断通过") == 2, out
    assert "启动诊断 · work" in out
    if shutil.which("pwsh"):
        (work / "bin/py.exe").write_text('#!/bin/bash\nshift\nexec python3 "$@"\n')
        ps = ["pwsh","-NoProfile","-File","windows/voiddeck.ps1","auto-diagnose","-Mode"]
        for value in ("off","on"):
            assert ("已开启" if value == "on" else "已关闭") in invoke(work, ps+[value])
        (work / "launch.ps1").write_text("""
function Invoke-WebRequest { [PSCustomObject]@{ Content = '/*dpr*/' } }
& "$PSScriptRoot/windows/voiddeck.ps1" -Action start -NoBrowser -NoUpdateCheck -NoDiagnose:($args[0] -eq 'skip')
""")
        ps = ["pwsh","-NoProfile","-File","launch.ps1"]
        assert "启动诊断通过" in launch(args=ps)
        assert "启动诊断" not in launch(args=ps+["skip"])
        assert "跳过本次修复" in launch("n",args=ps,PROBE="issue")
        print("PASS PowerShell startup, skip, preference and refusal")
    assert initial == (work / ".env").read_bytes()
    (work / "proxy/sing-box.json").unlink()
    assert "首次配置" not in launch(args=cmd+["--no-diagnose"])
    assert not (work/"proxy/sing-box.json").exists() and initial == (work/".env").read_bytes()
    print("PASS cold start, reopen, all, named instance, missing proxy, opt-out, error isolation")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        policies(Path(tmp))
    if os.name != "nt":
        with tempfile.TemporaryDirectory(prefix="VoidDeck automatic diagnosis ") as tmp:
            interactive(Path(tmp))
