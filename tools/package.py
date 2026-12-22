"""Package only audited source bytes, without host file names, IDs or timestamps."""
import gzip
import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from release_check import ROOT, collect


def main():
    files = collect()
    out = ROOT / "dist"
    if out.is_symlink():
        raise ValueError("Refusing linked output directory")
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        archive = Path(tmp) / "VoidDeck.zip"
        tar = Path(tmp) / "VoidDeck.tar.gz"
        with ZipFile(archive, "w") as z, tar.open("wb") as fd, \
                gzip.GzipFile(filename="", mode="wb", fileobj=fd, mtime=0) as gz, \
                tarfile.open(fileobj=gz, mode="w") as t:
            for name, raw in files.items():
                member = "VoidDeck/" + name
                entry = tarfile.TarInfo(member)
                entry.size = len(raw)
                entry.mode = 0o755 if raw.startswith(b"#!") or name.endswith((".command", ".sh")) else 0o644
                t.addfile(entry, io.BytesIO(raw))
                info = ZipInfo(member)
                info.create_system = 3
                info.external_attr = (0o100000 | entry.mode) << 16
                z.writestr(info, raw, compress_type=ZIP_DEFLATED)
        with ZipFile(archive) as z, tarfile.open(tar, "r:gz") as t:
            expected = ["VoidDeck/" + name for name in files]
            if z.namelist() != expected or t.getnames() != expected or z.testzip():
                raise ValueError("Archive verification failed")
            for name, raw in files.items():
                member = "VoidDeck/" + name
                if z.read(member) != raw or t.extractfile(member).read() != raw:
                    raise ValueError(f"Archive contents differ: {name}")
        checksums = Path(tmp) / "SHA256SUMS"
        checksums.write_bytes("".join(
            f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in (archive, tar)
        ).encode("ascii"))
        for p in (archive, tar, checksums):
            p.replace(out / p.name)
    print(f"Verified {len(files)} files in {archive.name} and {tar.name}")


if __name__ == "__main__":
    main()
