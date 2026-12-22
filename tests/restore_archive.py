"""Offline archive and settings checks without access to a desktop."""
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from restore import edit_env, source_info
from restore_volume import unpack


def archive(entries):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as tar:
        for name, kind, link in [("config", tarfile.DIRTYPE, "")] + entries:
            member = tarfile.TarInfo(name)
            member.type, member.linkname = kind, link
            tar.addfile(member)
    stream.seek(0)
    return stream


def reject(entries):
    try:
        unpack(archive(entries), {"config": "profile"})
    except ValueError:
        return
    raise AssertionError("unexpected archive accepted")


reject([("config/../escape", tarfile.REGTYPE, "")])
reject([("/etc/file", tarfile.REGTYPE, "")])
reject([("config/device", tarfile.CHRTYPE, "")])
reject([("config/link", tarfile.SYMTYPE, "/etc"), ("config/link/child", tarfile.REGTYPE, "")])
reject([("config/hard", tarfile.LNKTYPE, "other/target")])
reject([("config/dup", tarfile.REGTYPE, "")] * 2)
with tempfile.TemporaryDirectory() as d:
    root = Path(d)
    (root / "profile").mkdir()
    (root / "profile/existing").write_text("retain")
    try:
        unpack(archive([]), {"config": "profile"}, root)
    except ValueError:
        assert (root / "profile/existing").read_text() == "retain"
    else:
        raise AssertionError("nonempty mount accepted")
    assert source_info(root)[3]["/config"] == "voiddeck_config"
    (root / "mounts").write_text("prior_config /config true\nprior_scratch-code /workspace/code true\n")
    assert source_info(root)[3] == {"/config":"prior_config","/workspace/code":"prior_scratch-code"}
    meta = dict(scope=["host", "voiddeck-demo", "home"], paths=["config", "volumes/voiddeck-demo_scratch-code"])
    (root / "manifest.json").write_text(json.dumps(meta))
    assert source_info(root)[3]["/workspace/code"] == "volumes/voiddeck-demo_scratch-code"
    meta["restore_paths"] = {"/config":"config", "/workspace/code":"shared/code"}
    (root / "manifest.json").write_text(json.dumps(meta))
    assert source_info(root)[3]["/workspace/code"] == "shared/code"
    assert edit_env(b"PORT=123\nTARGET=old\n", {"TARGET":"new"}) == b"PORT=123\nTARGET=new\n"
print("PASS legacy, portable shares, occupied destinations and unsafe archive rejection")
