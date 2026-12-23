"""Upgrade cleanup must be explicitly enabled and strictly downstream of success."""
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import ANY, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import auto_cleanup as auto
import cleanup
import maintenance
import upgrade


def reject(fn, *args):
    try:
        fn(*args)
    except RuntimeError:
        return
    raise AssertionError("Unsafe preference accepted")


def test_preferences(old):
    path = auto.path_for(old.name)
    assert auto.prepare(old) is None
    with patch.object(auto, "Maintenance", return_value=old):
        for invalid in ("0", "10000", "-1", "1.5", "3 ", ""):
            reject(auto.configure, "on", old.name, invalid)
        assert not path.exists()
        auto.configure("on", old.name, None)
        assert auto.prepare(old) == (3, auto.binding(old))
        assert auto.read("default") is None
        with patch.object(cleanup, "plan", return_value=([], [])), \
                patch("sys.stdin.isatty", return_value=True), patch("sys.stdout.isatty", return_value=True):
            for phrase, expected in [("", 3), ("AUTO default 1", 3), ("AUTO work 5", 5)]:
                with patch("builtins.input", side_effect=["1", "5", phrase]):
                    auto.configure("setup", old.name, None)
                assert auto.prepare(old)[0] == expected
        with patch.dict(os.environ, VOIDDECK_AUTO_CLEANUP="0"):
            assert auto.prepare(old) is None
        with patch.object(auto, "BASE", auto.ROOT / "other"):
            assert auto.prepare(old) is None
        with patch.object(old, "scope", ["other", "project", "volume"]):
            assert auto.prepare(old) is None
        auto.configure("off", old.name, None)
        assert auto.read(old.name) is None
        path.write_bytes(b"unrelated content")
        assert auto.prepare(old) is None
        reject(auto.configure, "on", old.name, "4")
        reject(auto.configure, "off", old.name, None)
        assert path.read_bytes() == b"unrelated content"
        path.unlink()
        path.symlink_to(auto.ROOT / "VERSION")
        assert auto.prepare(old) is None
        reject(auto.configure, "on", old.name, "2")
        reject(auto.configure, "off", old.name, None)
        assert path.is_symlink()
        path.unlink()
        auto.configure("on", old.name, "1")


def test_guards(old, new):
    policy = auto.prepare(old)
    folder = auto.BASE / "latest"
    folder.mkdir()
    (folder / "source.zip").touch()
    (folder / "activated").write_text(new.old)
    newest = cleanup.Snapshot(folder, ((1, 1),), old.old, True, ())
    other = cleanup.Snapshot(auto.BASE / "old", (), "earlier", True, ())
    rows = [(newest, "近期备份"), (other, "")]
    def try_remove(job, snap, guard):
        guard({newest.tag:newest.image})
        deleted.append(snap)
        raise OSError("simulated untag failure")
    deleted = []
    with patch.object(auto, "Maintenance", return_value=new), \
            patch.object(cleanup, "plan", return_value=(rows, [])) as plan, \
            patch.object(cleanup, "fingerprint", return_value=newest.files), \
            patch.object(auto, "image_id", side_effect={old.tag:old.old, new.image:new.old}.__getitem__), \
            patch.object(cleanup, "remove", side_effect=try_remove) as remove:
        auto.after_success(old, "different-container", policy)
        with patch.object(new, "was_running", False):
            auto.after_success(old, "new", policy)
        with patch.object(old, "tag", "unknown"):
            auto.after_success(old, "new", policy)
        with patch.object(cleanup, "fingerprint", return_value=("replaced",)):
            auto.after_success(old, "new", policy)
        plan.side_effect = [(rows, []), (rows[:1], [])]
        auto.after_success(old, "new", policy)
        plan.side_effect = None
        with patch.object(auto, "read", return_value=None):
            auto.after_success(old, "new", policy)
        assert not deleted
        remove.reset_mock()
        auto.after_success(old, "new", policy)
        remove.assert_called_once_with(new, other, ANY)
        assert deleted == [other]


def test_upgrade(old):
    # No GitHub requests or Docker operations. Verify both call ordering and failure paths.
    with patch.object(upgrade, "Maintenance", return_value=old), patch.object(upgrade, "Upgrade"), \
            patch.object(upgrade, "download"), patch.object(upgrade, "unpack"), \
            patch.object(upgrade, "maintain", side_effect=RuntimeError("switch failed")) as switch, \
            patch.object(auto, "after_success") as clean:
        args = ("work", "1.0.0", "2.0.0", [])
        reject(upgrade.install_release, *args)
        clean.assert_not_called()
        switch.side_effect = None
        switch.return_value = "new"
        upgrade.install_release(*args)
        clean.assert_called_once_with(old, "new", auto.prepare(old))
        clean.reset_mock()
        auto.configure("off", "work", None)
        upgrade.install_release(*args)
        clean.assert_not_called()


with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()) as output:
    root = Path(tmp).resolve()
    (root / "VERSION").write_text("1.0.0\n")
    base = root / "private backups"
    base.mkdir()
    common = dict(name="work", scope=["engine", "project", "volume"], mounts={},
                  net={"Id":"net", "State":{"Running":True}}, image="desktop:local")
    old = SimpleNamespace(**common, desktop={"Id":"old"}, old="before", tag="voiddeck-history:latest")
    desktop = {"Id":"new", "State":{"Running":True}}
    new = SimpleNamespace(**common, desktop=desktop, old="after", was_running=True, inspect=lambda _: desktop)
    with patch.dict(os.environ, VOIDDECK_BACKUP_DIR=str(base), VOIDDECK_AUTO_CLEANUP="1"), \
            patch.multiple(auto, ROOT=root, BASE=base), patch.object(cleanup, "BASE", base), \
            patch.multiple(maintenance, ROOT=root, BASE=base), patch.object(upgrade, "ROOT", root):
        test_preferences(old)
        test_guards(old, new)
        test_upgrade(old)
    assert "自动清理已停止" in output.getvalue() and "simulated untag failure" in output.getvalue()
print("PASS opt-in, setup, per-instance retention, scope, links, cancellation, switch and cleanup failures")
