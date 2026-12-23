"""Prune verified, instance-owned snapshot/tag pairs under the maintenance lock."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile

from maintenance import BASE, Maintenance, docker, image_id, lock, require, verify_files

ID = re.compile(r"sha256:[0-9a-f]{64}")
REQUIRED = {"settings.tar.gz", "volumes.tar.gz", "profile.sha256", "manifest.json"}
CHANGED = "备份、实例或镜像已变化，请重新预览。"


@dataclass(frozen=True)
class Snapshot:
    path: Path
    files: tuple
    image: str
    switched: bool
    shares: tuple

    @property
    def tag(self):
        return "voiddeck-history:" + self.path.name

    @property
    def size(self):
        return sum(item[3] for item in self.files[1:])


def plain(path, directory=False):
    s = path.lstat()
    require(not getattr(s, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode) and s.st_nlink == 1),
            "文件类型异常或存在链接")
    return s


def fingerprint(folder):
    s = plain(folder, True)
    require(BASE.resolve() == BASE and s.st_dev == plain(BASE, True).st_dev and not os.path.ismount(folder), "跨文件系统")
    children = {p.name: p for p in folder.iterdir()}
    require(".keep" not in children, "已锁定 .keep")
    names = set(children)
    require(REQUIRED | {"SHA256SUMS"} <= names <= REQUIRED | {"SHA256SUMS", "activated", "source.zip"},
            "缺文件或有额外内容")
    entries = [(s.st_dev, s.st_ino)]
    for name in sorted(names):
        item = plain(children[name])
        entries.append((name, item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns, item.st_ctime_ns))
    return tuple(entries)


def read_snapshot(job, folder):
    files = fingerprint(folder)
    sums = (folder / "SHA256SUMS").read_text(encoding="ascii").splitlines()
    expected = {entry[0] for entry in files[1:]} - {"SHA256SUMS", "activated"}
    require(len(sums) == len(expected) and {line[66:] for line in sums} == expected, "校验清单不完整")
    try:
        verify_files(folder, quiet=True)
    except RuntimeError:
        raise RuntimeError("备份校验失败") from None
    meta = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    require(isinstance(meta, dict) and meta["scope"] == job.scope and meta["instance"] == job.name, "引擎、实例或数据卷不同")
    old = meta["image"]
    require(ID.fullmatch(old) and meta["tag"] == "voiddeck-history:" + folder.name, "镜像记录异常")
    switched = any(entry[0] == "activated" for entry in files[1:])
    if switched:
        target = (folder / "activated").read_text(encoding="ascii").strip()
        require(ID.fullmatch(target) and old != target, "切换记录异常")
    paths = meta["paths"]
    require(isinstance(paths, list) and "config" in paths and all(isinstance(p, str) for p in paths),
            "挂载记录异常")
    require(fingerprint(folder) == files, CHANGED)
    return Snapshot(folder, files, old, switched, tuple(p for p in paths if p.startswith("shared/")))


def container_refs(job):
    # Unrelated short-lived containers can disappear between ps and inspect.
    # Discard partial batches and only accept a stable, complete inventory.
    for attempt in range(3):
        ids = sorted(docker("ps", "-aq", "--no-trunc").splitlines())
        require(job.desktop["Id"] in ids, CHANGED)
        images, refs = set(), set()
        try:
            for i in range(0, len(ids), 64):
                batch = ids[i:i + 64]
                lines = docker("container", "inspect", "-f", "{{.Image}} {{.Config.Image}}",
                               *batch, stderr=subprocess.PIPE).splitlines()
                require(len(lines) == len(batch), CHANGED)
                for line in lines:
                    image, ref = line.split()
                    images.add(image)
                    refs.add(ref)
        except RuntimeError:
            if attempt == 2 or not set(ids).difference(docker("ps", "-aq", "--no-trunc").splitlines()):
                raise
            continue
        if ids == sorted(docker("ps", "-aq", "--no-trunc").splitlines()):
            require(job.old in images, CHANGED)
            return images, refs
    raise RuntimeError("Docker 容器清单持续变化，请稍后重试。")


def inventory(job):
    require(docker("info", "-f", "{{.ID}}") == job.engine and job.engine, CHANGED)
    images, refs = container_refs(job)
    tags = {}
    for line in docker("image", "ls", "--no-trunc", "--format", "{{.Repository}}:{{.Tag}} {{.ID}}",
                       "voiddeck-history:*").splitlines():
        tag, value = line.split()
        require(ID.fullmatch(value) and tag not in tags, "无法核对历史镜像。")
        tags[tag] = value
    # Redundant history tags on the current image can be detached while its
    # independent desktop tag remains. Never target an image ID or a container tag.
    if not job.image.startswith("voiddeck-history:") and image_id(job.image) == job.old:
        images.discard(job.old)
    return tags, images, refs


def plan(job, keep):
    tags, busy, refs = inventory(job)
    pattern = re.compile(re.escape(job.project) + r"-[0-9]{8}-[0-9]{6}-[a-f0-9]{6}")
    skipped, valid = [], []
    for path in sorted(BASE.iterdir(), reverse=True):
        if not pattern.fullmatch(path.name):
            continue
        try:
            snap = read_snapshot(job, path)
            require(tags.get(snap.tag) == snap.image, "历史标签缺失或指向已改变")
            valid.append(snap)
        except RuntimeError as exc:
            skipped.append((path.name, str(exc)))
        except (OSError, ValueError, KeyError, TypeError, EOFError, tarfile.TarError):
            skipped.append((path.name, "文件或清单无法验证"))
    # The random suffix is not chronological when two backups share a second.
    valid.sort(key=lambda s: (s.path.name[:-7], (s.path / "manifest.json").stat().st_mtime_ns),
               reverse=True)
    # Prefer automatic rollback points. When too few exist, also retain
    # explicitly selectable snapshots of other distinct images.
    versions = {}
    for snap in sorted(valid, key=lambda item: not item.switched):
        if len(versions) == keep:
            break
        if snap.image != job.old:
            versions.setdefault(snap.image, snap)
    rows, shares = [], set()
    for index, snap in enumerate(valid):
        reasons = []
        if index < keep:
            reasons.append("近期备份")
        if versions.get(snap.image) == snap:
            reasons.append("回滚版本" if snap.switched else "手选回滚版本")
        if not shares.issuperset(snap.shares):
            reasons.append("最新共享目录备份")
            shares.update(snap.shares)
        if snap.image in busy or snap.tag in refs or snap.tag == job.image:
            reasons.append("容器或配置引用")
        rows.append((snap, "、".join(reasons)))
    return rows, skipped


def size(n):
    return f"{n / 1048576:.2f} MiB" if n < 2**30 else f"{n / 2**30:.2f} GiB"


def preview(job, keep, rows, skipped):
    print(f"\n实例 {job.name}  备份目录 {BASE}\n分别保留最近 {keep} 份有效备份和 {keep} 个不同回滚版本")
    for name, reason in skipped:
        print("跳过", name, reason)
    for snap, reason in rows:
        print("保留" if reason else "待删", snap.path.name, size(snap.size), snap.image[7:19],
              reason or "超出保留范围")
    candidates = [s for s, reason in rows if not reason]
    count = sum("回滚版本" in reason for _, reason in rows)
    print(f"共核验 {len(rows)} 份，保留 {len(rows)-len(candidates)} 份（含 {count} 个回滚版本），"
          f"跳过 {len(skipped)} 份。")
    print(f"已核验备份合计 {size(sum(s.size for s, _ in rows))}，"
          f"所在磁盘可用 {size(shutil.disk_usage(BASE).free)}。")
    print(f"待清理 {len(candidates)} 份备份及其同名 voiddeck-history 标签，"
          f"备份文件合计 {size(sum(s.size for s in candidates))}。镜像共享层不计入估算。")
    return candidates


def remove(job, snap, guard=None):
    path = snap.path
    require(fingerprint(path) == snap.files, CHANGED)
    tags, busy, refs = inventory(job)
    require(tags.get(snap.tag) == snap.image and snap.image not in busy and snap.tag not in refs
            and job.image != snap.tag and image_id(snap.tag) == snap.image, CHANGED)
    if guard:
        guard(tags)
    # Claim this exact directory before untagging. Never recurse into user files.
    pending = BASE / ("." + path.name + ".deleting-" + os.urandom(8).hex())
    path.rename(pending)
    try:
        require(fingerprint(pending) == snap.files, CHANGED)
        docker("image", "rm", "--no-prune", snap.tag)
    except BaseException:
        if not os.path.lexists(path):
            pending.rename(path)
        raise
    try:
        require(fingerprint(pending) == snap.files, CHANGED)
        for name, *_ in snap.files[1:]:
            (pending / name).unlink()
        pending.rmdir()
    except (OSError, RuntimeError) as exc:
        raise RuntimeError(f"历史标签已移除，停止清理。请核对残留目录 {pending}") from exc
    print("已清理", path.name)


def retention(raw):
    require(isinstance(raw, str) and re.fullmatch("[1-9][0-9]{0,3}", raw), "保留数量应为 1–9999。")
    return int(raw)


def check_root():
    root = Path(os.getenv("VOIDDECK_BACKUP_DIR") or Path.home() / "voiddeck-backups").expanduser()
    if not os.path.lexists(root):
        return False
    plain(root, True)
    require(root.resolve() == BASE and BASE != BASE.parent, "请检查备份目录。")
    if os.path.lexists(BASE / ".maintenance.lock"):
        plain(BASE / ".maintenance.lock")
    return True


def apply_plan(job, keep, before, candidates, guard=None):
    print("正在重新核对清单…")
    require(plan(job, keep) == before, CHANGED)
    for snap in reversed(candidates):
        remove(job, snap, guard)
    print(f"清理完成，已移除 {len(candidates)} 份备份及其历史标签。")


def run(args):
    raw = args.keep
    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if raw is None:
        raw = (input("分别保留多少份备份和不同回滚版本？[3] ").strip()
               if interactive and not args.check else "") or "3"
    keep = retention(raw)
    if not check_root():
        print("备份目录不存在，无需清理。")
        return
    with lock():
        job = Maintenance(args.instance)
        print("正在校验备份和 Docker 镜像，请稍候…")
        before = plan(job, keep)
        candidates = preview(job, keep, *before)
        if args.check or not candidates or not interactive:
            print("仅预览，未删除任何内容。")
            return
        phrase = f"CLEAN {job.name} {len(candidates)}"
        if input(f"删除不可撤销。输入 {phrase} 确认，其他输入取消：").strip() != phrase:
            print("已取消，未删除任何内容。")
            return
        apply_plan(job, keep, before, candidates)
