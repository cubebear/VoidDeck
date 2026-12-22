"""Offline checks for release selection, payload integrity and partial file replacement."""
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import upgrade as u
import maintenance as m


def reject(func, *args):
    try:
        func(*args)
    except (RuntimeError, ValueError, KeyError):
        return
    raise AssertionError("Accepted unsafe input")


def archive(entries):
    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        for name, raw, mode in entries:
            info = ZipInfo("VoidDeck/" + name)
            info.external_attr = mode << 16
            z.writestr(info, raw)
    return buf.getvalue()


def test_switch():
    job = object.__new__(m.Maintenance)
    job.image = "fixture:desktop"
    job.mounts = {}
    for previous in ("old-container", ""):
        with patch.object(m, "docker") as docker, patch.object(job, "dc", side_effect=[previous, ""]) as dc, \
                patch.object(job, "wait_ready", return_value="new-container") as ready:
            assert job.activate("target") == "new-container"
            docker.assert_called_once_with("tag", "target", job.image)
            assert dc.call_args_list[0].args == ("ps", "-a", "-q", "desktop")
            dc.assert_called_with("up", "-d", "--no-build", "--no-deps", "--force-recreate",
                                  "desktop", stdout=None)
            ready.assert_called_once_with("target", previous_id=previous)
    # A reused container is a failure even if its image ID matches.
    for cid, image, mounts, reason in [
            ("old-container", "target", [], "复用"),
            ("new-container", "stale", [], "镜像不符"),
            ("new-container", "target", [dict(Destination="/config", Type="volume",
                                                Name="different", RW=True)], "挂载")]:
        actual = dict(Id=cid, Image=image, Mounts=mounts)
        with patch.object(job, "inspect", return_value=actual):
            try:
                job.wait_ready("target", previous_id="old-container")
            except RuntimeError as exc:
                assert reason in str(exc)
            else:
                raise AssertionError("Invalid desktop switch accepted")
    print("PASS forced desktop-only replacement, missing desktop and switch checks")


def test(root):
    assert u.version("1.10.0") > u.version("1.9.12")
    for key, value in [("tag_name", "v1.0.0-beta"), ("tag_name", "../bad"),
                       ("draft", True), ("prerelease", True)]:
        release = dict(tag_name="v2.0.0", assets=[], draft=False, prerelease=False)
        release[key] = value
        with patch.object(u, "fetch", return_value=json.dumps(release).encode()):
            reject(u.latest)
    with patch.object(u, "lock", side_effect=AssertionError("unexpected maintenance")):
        for number, check in [("0.0.1", False), ("99.0.0", True)]:
            with patch.object(u, "latest", return_value=(number, [])):
                u.run("default", check)
    info = dict(name=u.ARCHIVE, state="uploaded", size=3, digest="sha256:"+"0"*64,
                browser_download_url=f"https://github.com/{u.REPO}/releases/download/v2.0.0/{u.ARCHIVE}")
    with patch.object(u, "fetch", return_value=b"bad") as fetch:
        reject(u.asset, [info], "2.0.0", u.ARCHIVE, 10)
        assert fetch.call_count == 1
        info["browser_download_url"] = "https://example.org/voiddeck.zip"
        reject(u.asset, [info], "2.0.0", u.ARCHIVE, 10)
        assert fetch.call_count == 1
    with patch.object(u, "asset", side_effect=[b"bad  VoidDeck.zip\n", b"zip"]):
        reject(u.download, "2.0.0", [])
    files = u.collect()
    entries = [(n, raw, 0o100644) for n, raw in files.items()]
    number = files["VERSION"].decode().strip()
    for name, mode in [("../escape", 0o100644), ("link", 0o120777), ("Readme.md", 0o100644),
                       ("secret/.env", 0o100644), ("foo\\bar", 0o100644), ("aux", 0o100644)]:
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            reject(u.unpack, archive(entries+[(name, b"x", mode)]), Path(tmp), number)
    assert not (root / "escape").exists()
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        reject(u.unpack, archive(entries), Path(tmp), "wrong")
    assert u.unpack(archive(entries), root, number) == files
    class Job:
        fingerprints = {}
        def unchanged(self):
            pass
    original_collect, original_switch = u.collect, u.switch
    def fail_second_write(source, path):
        if path.name != "README.md":
            raise RuntimeError("simulated write failure")
        original_switch(source, path)

    with patch.object(u, "ROOT", root), patch.object(u, "collect", lambda: original_collect(root)), \
            patch.object(u, "verify_files"):
        new = dict(files, VERSION=b"2.0.0\n", **{"README.md":b"new", "added":b"new"})
        (root / "added").write_bytes(b"local")
        reject(u.Upgrade, root, new)
        (root / "added").unlink()
        operation = u.Upgrade(root, new)
        operation.stage(root)
        job = Job()
        with patch.object(u, "switch", fail_second_write):
            reject(operation.install, job, root)
        assert (root / "README.md").read_bytes() == b"new"
        with patch.object(u, "prepare", side_effect=AssertionError("reallocated during rollback")):
            operation.revert(job)
        assert u.collect() == files and not (root / "added").exists()


if __name__ == "__main__":
    test_switch()
    with tempfile.TemporaryDirectory() as tmp:
        test(Path(tmp).resolve())
    print("PASS release selection, integrity, safe extraction and partial rollback")
