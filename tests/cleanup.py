"""Offline cleanup policy and refusal tests. Never contact the user's Docker engine."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import cleanup as c
import maintenance as m


def image(i):
    return f"sha256:{i:064x}"


job = SimpleNamespace(name="work", project="voiddeck-work", scope=["engine", "voiddeck-work", "vol"],
                      image="test:local", old=image(0), engine="engine", desktop={"Id": "desktop"})


def test_inventory():
    stable = "desktop\nstopped"
    changed = stable + "\ntransient"
    details = f"{job.old} test:local\n{image(16)} retained:old"
    with patch.object(c, "docker", side_effect=[changed, RuntimeError("gone"), stable,
                                               stable, details, stable]):
        images, refs = c.container_refs(job)
        assert images == {job.old, image(16)} and refs == {"test:local", "retained:old"}
    for sequence in ([stable, details, changed] * 3, ["stopped"],
                     [stable, RuntimeError("failed"), stable], [stable, details.splitlines()[0], stable]):
        with patch.object(c, "docker", side_effect=sequence):
            try:
                c.container_refs(job)
            except RuntimeError:
                continue
            raise AssertionError("Unstable or incomplete container inventory accepted")


def test(root, state):
    tags, busy, refs = state

    def fixture(n, version, switched=True, shares=False, **extra):
        path = root / f"voiddeck-work-20260101-0101{n:02d}-abcdef"
        path.mkdir()
        tag = "voiddeck-history:" + path.name
        tags[tag] = image(version)
        data = dict(scope=job.scope, instance=job.name, image=image(version), tag=tag, paths=["config"])
        if shares:
            data["paths"].append("shared/code")
        data.update(extra)
        (path / "manifest.json").write_text(json.dumps(data))
        with tarfile.open(path / "settings.tar.gz", "w:gz") as t:
            t.addfile(tarfile.TarInfo(".env"))
        with tarfile.open(path / "volumes.tar.gz", "w:gz") as t:
            t.addfile(tarfile.TarInfo("config/marker"))
        (path / "profile.sha256").touch()
        m.checksums(path)
        if switched:
            (path / "activated").write_text(image(99))
        return path

    latest = fixture(20, 0, False)
    fixture(19, 0, False)
    first = fixture(18, 1)
    duplicate = fixture(17, 1)
    second = fixture(16, 2)
    victim = fixture(15, 3)
    shared = fixture(14, 4, shares=True)
    pinned = fixture(13, 5)
    (pinned / ".keep").touch()
    (fixture(12, 6) / "volumes.tar.gz").write_bytes(b"corrupt")
    fixture(11, 7, scope=["engine", job.project, "other"])
    fixture(10, 8, tag="test:local")
    fixture(9, 9, instance="other")
    fixture(8, 10, scope=["other", job.project, "vol"])
    (fixture(7, 11) / "notes").touch()
    tags["voiddeck-history:" + fixture(6, 12).name] = image(99)
    del tags["voiddeck-history:" + fixture(5, 13).name]
    link = fixture(4, 14) / "profile.sha256"
    link.unlink()
    link.symlink_to(latest / link.name)
    os.link(fixture(3, 15) / "profile.sha256", root / "linked")
    (root / "voiddeck-work-20260101-010102-abcdef").symlink_to(victim, target_is_directory=True)
    in_use = fixture(1, 16)
    busy.add(image(16))
    (root / ".unfinished.partial").mkdir()
    (root / "VoidDeck-20260101-000000").mkdir()
    (root / "voiddeck-work-other-20260101-010101-abcdef").mkdir()
    rows, skipped = c.plan(job, 2)
    assert len(skipped) == 12, skipped
    assert [s.path for s, reason in rows if not reason] == [duplicate, victim]
    assert [s.path for s, reason in rows if "回滚版本" in reason] == [first, second]
    assert all(reason for s, reason in rows if s.path in (latest, in_use, shared))
    assert not any(not reason for s, reason in c.plan(job, 100)[0])
    assert any(s.path == second and not r for s, r in c.plan(job, 1)[0])
    args = SimpleNamespace(keep="2", check=False, instance="work")
    for invalid in ("0", "-1", "1.0", " 2", "", "10000"):
        try:
            c.run(SimpleNamespace(keep=invalid, check=False))
        except RuntimeError:
            continue
        raise AssertionError("Invalid retention accepted")

    with patch.object(c, "Maintenance", return_value=job), patch("sys.stdin.isatty", return_value=True), \
            patch("sys.stdout.isatty", return_value=True), patch.object(c, "remove") as remove:
        with patch("builtins.input", side_effect=AssertionError):
            c.run(SimpleNamespace(keep=None, check=True, instance="work"))
        def change(prompt):
            (victim / ".keep").touch()
            return "CLEAN work 2"
        with patch("builtins.input", side_effect=change):
            try:
                c.run(args)
            except RuntimeError as exc:
                assert str(exc) == c.CHANGED
            else:
                raise AssertionError("Plan changed after preview")
        remove.assert_not_called()
        (victim / ".keep").unlink()

    target = next(s for s, _ in rows if s.path == victim)
    with patch.object(c, "image_id", return_value=target.image):
        with patch.object(c, "docker", side_effect=RuntimeError("busy")) as docker:
            try:
                c.remove(job, target)
            except RuntimeError as exc:
                assert str(exc) == "busy"
            docker.assert_called_once_with("image", "rm", "--no-prune", target.tag)
            assert victim.is_dir() and c.read_snapshot(job, victim) == target
        with patch.object(c, "docker") as docker:
            c.remove(job, target)
            docker.assert_called_once_with("image", "rm", "--no-prune", target.tag)
            assert not victim.exists() and latest.exists() and pinned.exists()
    (second / "activated").unlink()
    assert any(s.path == second and "手选" in reason for s, reason in c.plan(job, 7)[0])


test_inventory()
with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
    base = Path(tmp).resolve()
    with patch.dict(os.environ, VOIDDECK_BACKUP_DIR=str(base)), patch.object(m, "BASE", base), \
            patch.object(c, "BASE", base), patch.object(c, "inventory") as inventory:
        # Reuse the fixture's exact tag map without invoking Docker.
        state = ({}, set(), set())
        inventory.return_value = state
        test(base, state)
print("PASS retention, distinct rollbacks, pins, shares, corruption, links, scope, races, untag failure")
