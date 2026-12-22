"""Stream a trusted archive into empty, isolated Linux mounts. No host extraction."""
import json
import os
from pathlib import Path
import shutil
import sys
import tarfile


def normal(name):
    while name.startswith("./"):
        name = name[2:]
    if not name or name.startswith("/") or any(part in ("", "..", ".") for part in name.split("/")):
        raise ValueError("备份包含不安全的路径。")
    return name


def unpack(stream, roots, destination=None):
    """The dry run and isolated writer use the same member selection and path rules."""
    seen, directories, links, hard = {}, [], [], []
    size = 0
    for key in roots:
        normal(key)
    if destination:
        for slot in roots.values():
            mount = destination / slot
            if not mount.is_mount() and not mount.is_dir():
                raise ValueError("新卷未挂载。")
            if any(mount.iterdir()):
                raise ValueError("恢复目标必须为空。")
    with tarfile.open(fileobj=stream, mode="r|gz", bufsize=1024*512) as archive:
        for item in archive:
            if item.isdir() and item.name in (".", "./"):
                continue
            name = normal(item.name)
            prefix = next((k for k in roots if name == k or name.startswith(k + "/")), None)
            if prefix is None:
                continue
            local = roots[prefix] + name[len(prefix):]
            path = destination / local if destination else None
            if name in seen or (name == prefix and not item.isdir()):
                raise ValueError("备份包含重复路径或非目录的卷根。")
            seen[name] = item.type
            if item.isdir():
                directories.append((path, item))
                if path:
                    path.mkdir(parents=True, exist_ok=True)
                continue
            if item.issym():
                links.append((path, item))
                continue
            if item.islnk():
                target = normal(item.linkname)
                if not target.startswith(prefix + "/") or seen.get(target) not in tarfile.REGULAR_TYPES:
                    raise ValueError("备份中存在跨卷或无效硬链接。")
                hard.append((path, roots[prefix] + target[len(prefix):]))
                continue
            if not item.isfile() or item.size < 0:
                raise ValueError("不支持的设备或特殊文件。")
            size += item.size
            if path:
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(item) as src, path.open("xb") as out:
                    shutil.copyfileobj(src, out, 1024 * 1024)
                attributes(path, item)
    if set(roots) - seen.keys():
        raise ValueError("备份缺少所选卷。")
    # Never traverse an archived symlink during writes, including directory metadata.
    for name in seen:
        parent = name.rpartition("/")[0]
        while parent:
            if parent in seen and seen[parent] != tarfile.DIRTYPE:
                raise ValueError("备份路径穿过软链接或普通文件。")
            parent = parent.rpartition("/")[0]
    if destination:
        for path, target in hard:
            path.parent.mkdir(parents=True, exist_ok=True)
            os.link(destination / target, path)
        for path, item in links:
            path.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(item.linkname, path)
            os.lchown(path, item.uid, item.gid)
        for path, item in reversed(directories):
            attributes(path, item)
    return len(seen), size


def attributes(path, item):
    os.chown(path, item.uid, item.gid)
    os.chmod(path, item.mode & 0o1777)
    os.utime(path, (item.mtime, item.mtime))


if __name__ == "__main__":
    unpack(sys.stdin.buffer, json.loads(sys.argv[1]), Path("/out"))
