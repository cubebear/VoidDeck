"""Offline publication checks with synthetic secrets in a throwaway repository."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from release_check import check_content, collect, check_index, manifest


def rejected(func, *args):
    try:
        func(*args)
    except ValueError:
        return
    raise AssertionError("Unsafe input was accepted")


def test(work):
    files = collect()
    assert b"KEYSYNC_LOG" not in files["desktop/keysync/im-keysync.c"]
    assert b"curl " not in files["desktop/root/usr/local/bin/box-check"]
    setup = files["desktop/root/usr/local/bin/box-hostrun-setup"]
    assert b"WRITE_CLAUDE_MD=0" in setup.split(b"usage()")[0]
    assert b"__E__" not in files["desktop/root/opt/claude-vm-hostrun/scripts/setup-host.sh"]
    for name, raw in files.items():
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, work / name)
    for name in (".env", ".env.local", ".env.8Xt9", "proxy/.setup.123", "proxy/sing-box.json",
                 "instances/work/.env", "desktop/root/some.log", "desktop/root/.ssh/id_rsa",
                 "personal-profile/Local State", "backup/volumes.tar.gz", "notes.txt",
                 ".docker-context", ".setup.install", ".auto-cleanup-default", ".auto-diagnose-disabled", "compose.override.yaml", "dist/debug.zip"):
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text("private fixture")
    def git(*args):
        subprocess.run(["git", "-c", "core.autocrlf=false", *args], cwd=work, check=True)
    git("init", "-q")
    git("add", ".")
    check_index(files, work)
    git("add", "-f", ".env")
    rejected(check_index, files, work)
    for token in ("gh" + "p_" + "Q" * 32, "-----BEGIN " + "OPENSSH PRIVATE KEY-----",
                  "https://" + "name:pass" + "@example.org", "password=" + "demo-secret",
                  "/Users/" + "private-account/work", "sk-" + "ant-" + "a" * 32):
        rejected(check_content, "test", token.encode())
    rejected(check_content, "test", b"demo" + b"@local.invalid")
    rejected(check_content, "LICENSE", files["LICENSE"] + b" ")
    rejected(check_content, ".env.example", files[".env.example"] + b"SETTING=1")
    rejected(check_content, "proxy/sing-box.json.example",
             files["proxy/sing-box.json.example"].replace(b"7890", b"7777"))
    listing = work / "tools/release-files.txt"
    ok = listing.read_bytes()
    for path in (".env.local", ".auto-cleanup-default", ".auto-diagnose-disabled", "proxy/sing-box.json", "backup/volumes.tar.gz", "../README.md"):
        listing.write_text("\n".join(sorted([*files, path])) + "\n")
        rejected(manifest, work)
    listing.write_bytes(ok)
    readme = work / "README.md"
    readme.unlink()
    readme.symlink_to(work / ".env")
    rejected(collect, work)
    print("PASS Git allowlist, staged secrets, credentials, templates, licenses and links")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        test(Path(tmp).resolve())
