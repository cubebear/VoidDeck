"""Check launchers and isolated Compose configurations without starting containers."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run(*args, cwd=ROOT, env=None):
    return subprocess.run(args, cwd=cwd, env=env, check=True, text=True, stdout=subprocess.PIPE).stdout


def check_source():
    blocked = re.compile(r"抖音|吉豆茄|douyin|gc-notice|show_notice|notice_hidden|LICENSE_KEY|"
                         r"Test-AuthorMode|DESKTOP_SHORTCUT|web-notice|box-wallpaper|about-this-desktop", re.I)
    for path in ("voiddeck", "windows/voiddeck.ps1", "mac/start.command", "Start.command", "Start.bat", "Upgrade.command", "Upgrade.bat"):
        assert (ROOT / path).is_file(), path
    assert os.access(ROOT / "AutoCleanup.command", os.X_OK)
    run("bash", "-n", "AutoCleanup.command")
    assert 'auto-cleanup -Mode setup' in (ROOT / "AutoCleanup.bat").read_text()
    assert os.access(ROOT / "voiddeck", os.X_OK)
    for entry in ("Upgrade", "Cleanup"):
        assert os.access(ROOT / (entry + ".command"), os.X_OK)
        run("bash", "-n", entry + ".command")
        assert "windows\\" + entry.lower() + ".bat" in (ROOT / (entry + ".bat")).read_text()
    assert 'org.opencontainers.image.title="VoidDeck"' in (ROOT / "desktop/Dockerfile").read_text()
    assert (ROOT / "LICENSE").read_bytes() == (ROOT / "desktop/LICENSE").read_bytes()
    for folder in ("desktop", "mac", "windows", "proxy"):
        for path in (ROOT / folder).rglob("*"):
            if not path.is_file() or path.name == "sing-box.json":
                continue
            data = path.read_text(encoding="utf-8-sig")
            assert not blocked.search(data), path
            if data.startswith("#!") and "bash" in data.splitlines()[0]:
                run("bash", "-n", str(path))
            if path.suffix == ".command":
                assert os.access(path, os.X_OK), path
            if path.suffix == ".bat" and ".ps1" in data:
                assert "voiddeck.ps1" in data, path
    for name in ("compose.yaml", "README.md", "docs/usage.md", "tools/diagnose.sh", "voiddeck"):
        assert not blocked.search((ROOT / name).read_text()), name
    run("sh", "-n", "tools/diagnose.sh")
    if shutil.which("pwsh"):
        with tempfile.TemporaryDirectory() as tmp:
            run("pwsh", "-NoProfile", "-NonInteractive", "-Command",
                '$e=$null; $null=[System.Management.Automation.Language.Parser]::ParseFile('
                '$env:SCRIPT_PATH,[ref]$null,[ref]$e); if($e){$e;exit 1}', cwd=tmp,
                env=dict(os.environ, SCRIPT_PATH=str(ROOT / "windows/voiddeck.ps1")))
    else:
        print("SKIP PowerShell parser (pwsh unavailable)")
    print("PASS source, license, launchers")


def check_dmi_status():
    # The per-mount flag can differ from the filesystem flag after the separator.
    script = (ROOT / "desktop/root/usr/local/bin/box-check").read_text()
    with tempfile.TemporaryDirectory() as tmp:
        fixture = Path(tmp) / "mountinfo"
        for opts, expected in (("ro", "就绪"), ("relatime,ro", "就绪"),
                               ("rw,nosuid", "未标记为只读"), ("", "未单独挂载")):
            root = "/sys/devices/virtual/dmi/id"
            lines = [f"32 18 8:1 /x {root}/other ro - ext4 /dev/test ro"]
            if opts:
                lines.append(f"33 18 8:1 /x {root} {opts} - ext4 /dev/test ro")
            fixture.write_text("\n".join(lines) + "\n")
            output = run("bash", "-c", script.replace("/proc/self/mountinfo", '"$FIXTURE"'),
                         env=dict(os.environ, FIXTURE=str(fixture)))
            assert "只读挂载 " + expected in output.splitlines(), output
    print("PASS DMI read-only, writable and missing mount diagnostics")


def check_colima_proxy(work, env):
    # Simulate a distinct gateway on each installation. No engine or network is used.
    gateway = "192.0.2.7"
    run("bash", "-c", """
        . mac/lib-instance.sh
        colima_host_ipv4() { echo 192.0.2.7; }
        curl() { echo "$*" >> probes; printf 204; }
        first_run_default <<<7891
        instance_use default && ensure_identity
        new_instance local2 <<<""
        new_instance lan <<<192.0.2.8:7892
    """, cwd=work, env=dict(env, DOCKER_CONTEXT="colima-test"))
    template = json.loads((work / "proxy/sing-box.json.example").read_text())
    for subdir, server, port in (("", gateway, 7891), ("instances/local2", gateway, 7891),
                                  ("instances/lan", "192.0.2.8", 7892)):
        folder = work / subdir
        sb = folder / ("sing-box.json" if subdir else "proxy/sing-box.json")
        cfg = json.loads(sb.read_text())
        outbound = cfg["outbounds"][0]
        assert (outbound["server"], outbound["server_port"]) == (server, port)
        assert f"PROXY_URL=http://{server}:{port}" in (folder / ".env").read_text().splitlines()
        assert cfg["dns"] == template["dns"]
        base = template["inbounds"][0]["route_exclude_address"]
        assert cfg["inbounds"][0]["route_exclude_address"] == base + ([gateway + "/32"] if server == gateway else [])
        assert sb.stat().st_mode & 0o077 == 0
    probes = (work / "probes").read_text().splitlines()
    assert len(probes) == 3
    for probe, endpoint in zip(probes, ("127.0.0.1:7891", "127.0.0.1:7891", "192.0.2.8:7892")):
        assert "--socks5-hostname " + endpoint in probe
    print("PASS Colima gateway, inherited proxy, LAN routing, private files")


def check_instances():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for name in ("compose.yaml", "compose.volume.yaml", "compose.dmi.yaml", ".env.example"):
            shutil.copy(ROOT / name, work)
        shutil.copytree(ROOT / "mac", work / "mac")
        (work / "proxy").mkdir()
        for name in ("sing-box.json.example", "resolv.conf"):
            shutil.copy(ROOT / "proxy" / name, work / "proxy")
        # Exercise the macOS first-run flow with a stub for the external connectivity test.
        env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR") if k in os.environ}
        env["DOCKER_CONTEXT"] = "default"
        if shutil.which("jq"):
            with tempfile.TemporaryDirectory() as temp:
                clean = Path(temp) / "clean"
                shutil.copytree(work, clean)
                check_colima_proxy(clean, env)
        else:
            print("SKIP Colima proxy checks (jq unavailable)")
        if os.uname().sysname == "Darwin":
            run("bash", "-c", """
                . mac/lib-instance.sh
                listening() { return 1; }
                curl() { printf 204; }
                first_run_default <<<7891
                instance_use default && ensure_identity
                new_instance work <<<192.0.2.1:7892
                ! instance_use ../escape
            """, cwd=work, env=env)
            for path, addr, port in (("proxy", "host.docker.internal", 7891), ("instances/work", "192.0.2.1", 7892)):
                cfg = json.loads((work / path / "sing-box.json").read_text())
                assert cfg["dns"]["servers"][0]["server"] == "1.1.1.1"
                assert [(x["type"], x["server"], x["server_port"]) for x in cfg["outbounds"]] == [("socks", addr, port)]
        else:
            shutil.copy(work / ".env.example", work / ".env")
            (work / "instances/work").mkdir(parents=True)
            (work / "instances/work/.env").write_text("DATA_VOLUME=voiddeck-work_config\nDESKTOP_PORT=3100\n")
            env["BOX_HOSTNAME"] = "test"
        shutil.copy(work / "compose.dmi.yaml", work / "compose.override.yaml")
        for mode in ("0", "1"):
            for instance in ("default", "work"):
                config = json.loads(run("bash", "-c", '. mac/lib-instance.sh; instance_use "$1" && dc config --format json',
                                        "test", instance, cwd=work, env=dict(env, VOIDDECK_CONFIG_VOLUME=mode)))
                name = "voiddeck" if instance == "default" else "voiddeck-work"
                net, desktop = (config["services"][key] for key in ("net", "desktop"))
                assert config["name"] == name and net["hostname"]
                release = (ROOT / "VERSION").read_text().strip().removesuffix("-dev")
                assert desktop["labels"]["io.voiddeck.release"] == release
                assert "io.voiddeck.release" not in net.get("labels", {})
                assert net["ports"][0]["host_ip"] == "127.0.0.1"
                port = int(net["ports"][0]["published"])
                assert port == 3080 if instance == "default" else port >= 3100
                assert desktop["environment"]["VOIDDECK_WORK_PROJECT"] == name
                assert desktop["environment"]["VOIDDECK_WORK_BINDS"] == ""
                assert desktop["image"] == "voiddeck-desktop:latest"
                assert desktop["environment"]["TITLE"] == "VoidDeck"
                assert desktop["network_mode"] == "service:net" and not desktop.get("cap_add")
                assert desktop["depends_on"]["net"]["condition"] == "service_healthy"
                assert config["volumes"]["data"]["name"] == name + "_config"
                assert config["volumes"]["scratch-code"]["name"] == name + "_scratch-code"
                assert config["volumes"]["desktop-dmi"]["name"] == name + "_desktop-dmi"
                mounts = {v["target"]: v for v in desktop["volumes"] if v["source"] == "desktop-dmi"}
                assert mounts["/sys/devices/virtual/dmi/id"]["read_only"]
                assert not mounts["/var/lib/desktop-dmi"].get("read_only")
                assert all(v["volume"]["nocopy"] for v in mounts.values())
                for v in net["volumes"]:
                    assert v["read_only"]
                    if mode == "1":
                        assert config["volumes"][v["source"]]["name"] == name + "_gateway"
                    else:
                        assert v["type"] == "bind"
        config = json.loads(run("bash", "-c", '. mac/lib-instance.sh; instance_use default && dc config --format json',
                                cwd=work, env=dict(env, CODE_DIR="/tmp/demo-share", SKILLS_DIR="/tmp/demo-skills")))
        desktop = config["services"]["desktop"]
        assert desktop["environment"]["VOIDDECK_WORK_BINDS"] == "code,skills,"
        assert {v["target"] for v in desktop["volumes"] if v["type"] == "bind"} >= {"/workspace/code", "/skills"}
        print("PASS default and second instance, bind mounts and Colima volumes")


if __name__ == "__main__":
    check_source()
    check_dmi_status()
    check_instances()
