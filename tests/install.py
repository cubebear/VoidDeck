"""Offline host tests. Package managers and Docker are never invoked on the host."""
import contextlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, call

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import dependencies as dep
import install as app
import maintenance


class Installer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.use = self.stack.enter_context
        self.use(contextlib.redirect_stdout(io.StringIO()))
        env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "PATHEXT", "ComSpec", "TEMP", "TMP",
                                          "ProgramFiles", "LOCALAPPDATA", "APPDATA",
                                          "SystemDrive", "WINDIR", "ProgramData", "ProgramFiles(x86)") if k in os.environ}
        env.update(HOME=tmp.name, USERPROFILE=tmp.name)
        self.use(patch.dict(os.environ, env, clear=True))
        self.use(patch.object(maintenance, "BASE", Path(tmp.name)/"backup"))
        Path("proxy").mkdir()
        for f in (".env.example", "compose.dmi.yaml", "compose.yaml", "proxy/sing-box.json.example"):
            shutil.copy(ROOT/f, f)
        self.info = ["linux", "arm64", "4", "8000000000", "test-id"]
        self.use(patch.object(dep, "report_host"))
        self.use(patch.object(dep, "DESKTOP", Path("uninstalled")))
        self.use(patch.object(dep, "SYSTEM", "Linux"))
        self.use(patch.object(dep, "MAC", False))
        self.use(patch.object(dep, "WIN", False))
        self.use(patch.object(dep, "admin", return_value=["sudo"]))
        self.run_cmd = self.use(patch.object(dep, "execute"))
        self.launch = self.use(patch.object(app, "launch"))
        self.confirm = self.use(patch.object(dep, "confirm"))
        self.accept = self.use(patch.object(app, "confirm"))
        self.probe = self.use(patch.object(dep, "probe", return_value=None))
        self.rows, self.volumes = "", ""
        self.use(patch.object(app, "engine", return_value=self.info))
        self.use(patch.object(app, "probe", side_effect=lambda *a: self.rows if a[1] == "ps" else self.volumes))
        self.use(patch.object(app, "dependencies", return_value=("default", "test-id")))

    def test_preflight_and_denial(self):
        before = set(Path(".").rglob("*"))
        app.wizard(True, False)
        self.accept.assert_not_called()
        self.accept.side_effect = dep.Pause()
        with self.assertRaises(dep.Pause):
            app.wizard(False, False)
        self.launch.assert_not_called()
        self.assertEqual(before, set(Path(".").rglob("*")))

    def test_collisions(self):
        self.volumes = "voiddeck_scratch-code"
        with self.assertRaises(dep.Pause):
            app.wizard(False, False)
        self.volumes = ""
        self.rows = "net\trunning\t/another/project"
        with self.assertRaises(dep.Pause):
            app.wizard(False, False)
        self.rows = ""
        if os.name == "nt":
            os.link(".env.example", ".env")
        else:
            Path(".env").symlink_to(".env.example")
        with self.assertRaises(dep.Pause):
            app.wizard(False, False)
        self.launch.assert_not_called()
        self.accept.assert_not_called()

    def test_directory_identity(self):
        root = Path.cwd()
        self.assertTrue(app.owns_directory(str(root)))
        self.assertTrue(app.owns_directory(str(root / "proxy" / "..")))
        self.assertFalse(app.owns_directory("."))
        self.assertFalse(app.owns_directory(str(root / "proxy")))
        self.assertFalse(app.owns_directory(str(root / "missing")))
        if os.name == "nt":
            self.assertFalse(app.owns_directory(r"\\server\share\folder"))
        else:
            Path("alias").symlink_to(root, target_is_directory=True)
            self.assertTrue(app.owns_directory(str(root / "alias")))

    def test_partial_and_remote(self):
        app.CONFIG.write_text("DATA_DIR=\n")
        with self.assertRaises(dep.Pause):
            app.safe_files()
        app.MARK.write_text(app.token("default", "other-id"))
        with self.assertRaises(dep.Pause):
            app.inventory("default", "test-id")
        self.probe.return_value = "ssh://example.org"
        with self.assertRaises(dep.Pause):
            dep.engine("default")
        self.assertEqual(self.probe.call_count, 1)
        dep.ENV["DOCKER_HOST"] = "tcp://example.org"
        with self.assertRaises(dep.Pause):
            dep.context()

    def test_resume(self):
        dep.ENV.update(VOIDDECK_PROXY="7890", VOIDDECK_BUILD_PROXY="direct")
        def start(action, _):
            if action == "start" and not app.CONFIG.exists():
                app.CONFIG.write_text("DATA_DIR=\n")
                raise KeyboardInterrupt()
            if action == "start":
                self.assertEqual(app.CONFIG.read_text(), "DATA_DIR=\n")
                app.PROXY.write_text("fixture")
                self.rows = "\n".join(s + "\trunning\t" + str(Path.cwd()) for s in ("desktop", "net"))
        self.launch.side_effect = start
        with self.assertRaises(KeyboardInterrupt):
            app.wizard(False, True)
        self.assertEqual(app.MARK.read_text().strip(), app.token("default", "test-id"))
        app.wizard(False, True)
        self.assertFalse(app.MARK.exists())
        self.assertEqual(self.launch.call_args_list, [call("start", True), call("start", True), call("doctor", True)])
        self.launch.reset_mock()
        app.wizard(False, True)
        self.launch.assert_called_once_with("doctor", True)
        self.assertEqual(app.PROXY.read_text(), "fixture")
        self.rows = self.rows.replace("running", "exited")
        with self.assertRaises(dep.Pause):
            app.wizard(False, True)
        self.assertEqual(self.launch.call_count, 1)

    def test_proxy(self):
        with patch.object(app.socket, "create_connection") as connect:
            conn = connect.return_value.__enter__.return_value
            conn.recv.side_effect = [b"HT", b"\x05\x00"]
            self.assertEqual(app.local_proxy(), "7891")
            self.assertTrue(all(c.args[0][0] == "127.0.0.1" for c in connect.call_args_list))
        dep.ENV["VOIDDECK_PROXY"] = "invalid@host:1080"
        with self.assertRaises(dep.Pause):
            app.proxy_input()

    def test_windows(self):
        self.assertEqual(dep.wsl_step(), "--install --no-distribution")
        self.probe.return_value = "WSL 2.0.0.0"
        self.assertEqual(dep.wsl_step(), "--update")
        with self.assertRaises(dep.Pause):
            dep.install_windows(["docker"], "--update")
        self.assertIn("RunAs", self.run_cmd.call_args.args[-1])
        self.assertNotIn("Restart-Computer", self.run_cmd.call_args.args[-1])
        self.run_cmd.reset_mock()
        self.probe.return_value = "WSL 2.1.5.0"
        self.assertEqual(dep.wsl_step(), "")
        with patch.object(shutil, "which", side_effect=lambda n: n if n == "winget.exe" else None):
            dep.install_windows(["docker"], "")
        self.assertIn("--no-upgrade", self.run_cmd.call_args.args)
        self.assertIn("Docker.DockerDesktop", self.run_cmd.call_args.args)

    def test_colima(self):
        with patch.object(dep, "engine", return_value=self.info):
            dep.start_engine("colima", "colima-voiddeck", False)
            self.assertIn("--activate=false", self.run_cmd.call_args.args)
            Path(".colima/work").mkdir(parents=True)
            dep.start_engine("colima", "colima-work", True)
            self.assertNotIn("--memory", self.run_cmd.call_args.args)
        self.probe.side_effect = lambda *a: str(Path.cwd()) if a[0] == "brew" else None
        src = Path("lib/docker/cli-plugins/docker-compose")
        src.parent.mkdir(parents=True)
        src.write_text("fixture")
        dest = Path(".docker/cli-plugins/docker-compose")
        dest.parent.mkdir(parents=True)
        dest.write_text("local")
        with self.assertRaises(dep.Pause):
            dep.colima_plugins(["compose"])
        self.assertEqual(dest.read_text(), "local")

    def test_linux(self):
        pkgs = ["docker", "compose", "buildx"]
        self.assertIn("docker-compose-v2", dep.linux_packages(pkgs, "ubuntu")[1])
        self.assertIn("docker-cli", dep.linux_packages(pkgs, "debian")[1])
        self.assertIn("moby-engine", dep.linux_packages(pkgs, "fedora")[1])
        self.probe.return_value = "install ok installed"
        self.assertEqual(dep.linux_packages(["compose"], "ubuntu")[1], ["docker-compose-plugin"])
        with self.assertRaises(dep.Pause):
            dep.linux_packages(pkgs, "unknown")
        with patch.object(Path, "exists", return_value=True), patch.object(Path, "read_text", return_value="ID=debian"):
            self.probe.return_value = "Candidate: 1.29.2"
            with self.assertRaises(dep.Pause):
                dep.install_linux(["compose"])
            self.run_cmd.assert_called_once_with("sudo", "apt-get", "update")
            self.probe.return_value = "Candidate: 2.21.0"
            dep.install_linux(["compose"])
            self.assertIn("--no-remove", self.run_cmd.call_args.args)
            self.assertIn("--no-upgrade", self.run_cmd.call_args.args)

    def test_detection_missing_and_recheck(self):
        self.probe.side_effect = lambda *a: {("docker", "context", "show"): "default",
                                            ("docker", "compose", "version"): "Docker Compose version v2.1.0"}.get(a)
        with patch.object(dep, "engine", return_value=self.info), patch.object(shutil, "which", side_effect=lambda n:n), \
                patch.object(dep, "install_linux") as install:
            with self.assertRaises(dep.Pause):
                dep.dependencies(True)
            install.assert_not_called()
            with self.assertRaises(dep.Pause):
                dep.dependencies(False)
            install.assert_called_once_with(["buildx"])
            self.probe.side_effect = lambda *a: "v2.1.0" if a[-1] == "version" else "default"
            self.assertEqual(dep.dependencies(False), ("default", "test-id"))
            self.assertEqual(install.call_count, 1)

    @unittest.skipIf(os.name == "nt", "Bash bootstrap")
    def test_no_python(self):
        for f in ("tools/bootstrap.sh", "voiddeck"):
            Path(f).parent.mkdir(exist_ok=True)
            shutil.copy(ROOT/f, f)
        Path("bin").mkdir()
        for cmd, body in {"python3":"exit 1", "uname":'case "$1" in -m) echo x86_64;; *) echo Linux;; esac',
                          "apt-get":"touch unauthorized", "sudo":"touch unauthorized"}.items():
            tool = Path("bin")/cmd
            tool.write_text("#!/bin/sh\n" + body + "\n")
            tool.chmod(0o755)
        for args in (["--check"], []):
            result = subprocess.run(["bash", "voiddeck", "install", *args], text=True, stdin=subprocess.DEVNULL,
                                    env=dict(os.environ, PATH=str(Path.cwd()/"bin") + ":/usr/bin:/bin"),
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Python 3.9+", result.stdout)
            self.assertFalse(Path("unauthorized").exists())

    def test_native_entries(self):
        if os.name != "nt":
            for script in ("Install.command", "Repair.command", "tools/bootstrap.sh"):
                self.assertTrue(os.access(ROOT/script, os.X_OK))
                subprocess.run(["bash", "-n", str(ROOT/script)], check=True)
            if not shutil.which("pwsh"):
                self.skipTest("PowerShell unavailable")
        Path("windows").mkdir()
        shutil.copy(ROOT/"windows/install.ps1", "windows")
        shutil.copy(ROOT/"windows/voiddeck.ps1", "windows")
        Path("tools").mkdir()
        Path("tools/repair.py").write_text("import sys\nassert sys.argv[1:] == ['--check']\n")
        Path("tools/install.py").write_text("import sys\nassert sys.argv[1:] == ['--check','--no-browser']\n")
        if os.name == "nt":
            for entry in ("Install.bat", "Repair.bat", "Start.bat"):
                shutil.copy(ROOT/entry, entry)
            # Exercise the real batch file and Windows PowerShell without scanning
            # every hosted toolchain or invoking a Store alias under a test profile.
            system = Path(os.environ["SystemRoot"]) / "System32"
            env = dict(os.environ, PATH=os.pathsep.join(map(str, (
                Path(sys.executable).parent, system, system / "WindowsPowerShell/v1.0"))))
            install = ["Install.bat", "-Check", "-NoBrowser"]
            for args in (install, install, ["Repair.bat", "-Check"], ["Start.bat", "repair", "-Check"]):
                with subprocess.Popen([str(system/"cmd.exe"), "/d", "/c", *args],
                                      stdin=subprocess.DEVNULL, env=env) as child:
                    try:
                        self.assertEqual(child.wait(timeout=90), 0)
                    except subprocess.TimeoutExpired:
                        subprocess.run([str(system/"taskkill.exe"), "/PID", str(child.pid), "/T", "/F"],
                                       timeout=10, check=False)
                        child.kill()
                        raise
            return
        Path("py.exe").write_text('#!/bin/sh\nshift\nexec python3 "$@"\n')
        Path("py.exe").chmod(0o755)
        dep.ENV["PATH"] = str(Path.cwd()) + os.pathsep + dep.ENV["PATH"]
        subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-File", "windows/install.ps1",
                        "-Check", "-NoBrowser"], timeout=20, check=True)
        for args in (["windows/install.ps1", "-Repair"], ["windows/voiddeck.ps1", "-Action", "repair"]):
            subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-File", *args,
                            "-Check"], timeout=20, check=True)


if __name__ == "__main__":
    program = unittest.main(verbosity=2, exit=False)
    result = program.result
    if os.getenv("GITHUB_ACTIONS") == "true":
        for case, trace in result.errors + result.failures:
            # Only include frames and the error, never the subprocess environment.
            frames = [s.strip().split(", line ")[-1] for s in trace.splitlines() if ", line " in s]
            detail = " > ".join(frames[-4:]) + " " + trace.strip().splitlines()[-1][:240]
            print(f"::error file=tests/install.py::{case.id()} {detail.replace('%', '%25')}")
    sys.exit(0 if result.wasSuccessful() else 1)
