"""Local, opt-in retention after a completed upgrade. Never acquire the upgrade lock twice."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

import cleanup
from maintenance import BASE, ROOT, Maintenance, image_id, lock, require

INVALID = "自动清理设置异常，已禁用自动删除。请检查实例的 .auto-cleanup 设置文件。"


def path_for(name):
    return ROOT / (".auto-cleanup-" + name)


def binding(job):
    scope = [str(ROOT), str(BASE), job.name, job.scope]
    return hashlib.sha256(json.dumps(scope).encode("ascii")).hexdigest()


def read(name):
    path = path_for(name)
    if not os.path.lexists(path):
        return None
    require(cleanup.plain(path).st_size < 160, INVALID)
    match = re.fullmatch(rb"VoidDeck auto-cleanup v1 ([1-9][0-9]{0,3}) ([0-9a-f]{64})\n",
                         path.read_bytes())
    require(match, INVALID)
    return int(match[1]), match[2].decode("ascii")


def save(job, keep):
    path = path_for(job.name)
    old = read(job.name)
    data = f"VoidDeck auto-cleanup v1 {keep} {binding(job)}\n"
    tmp = tempfile.NamedTemporaryFile(dir=ROOT, prefix=".auto-cleanup-", delete=False)
    staged = Path(tmp.name)
    try:
        with tmp:
            tmp.write(data.encode("ascii"))
        require(read(job.name) == old, cleanup.CHANGED)
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def status(name):
    policy = read(name)
    if policy:
        print(f"实例 {name} 已开启升级后自动清理，保留 {policy[0]} 份备份和 {policy[0]} 个不同回滚版本。")
        if os.getenv("VOIDDECK_AUTO_CLEANUP") == "0":
            print("当前环境已临时跳过自动清理。")
    else:
        print(f"实例 {name} 的升级后自动清理已关闭。")
    return policy


def configure(mode, name, raw):
    if mode == "status":
        status(name)
        return
    setup = mode == "setup"
    if setup:
        require(sys.stdin.isatty() and sys.stdout.isatty(), "请在交互终端中设置自动清理。")
        policy = status(name)
        choice = input("[1] 开启或修改保留数量  [2] 关闭  [回车] 取消  ").strip()
        if choice not in ("1", "2"):
            print("未修改设置。")
            return
        mode = "on" if choice == "1" else "off"
        if mode == "on":
            default = str(policy[0]) if policy else "3"
            raw = input(f"分别保留多少份备份和不同回滚版本？[{default}] ").strip() or default
    if mode == "off":
        if read(name):
            path_for(name).unlink()
        status(name)
        return
    keep = cleanup.retention("3" if raw is None else raw)
    cleanup.check_root()
    with lock():
        job = Maintenance(name)
        print(f"实例 {name}，备份目录 {BASE}，保留数量 {keep}。")
        print("以后每次升级成功后将自动删除超出范围的备份和历史标签，不再逐次询问。")
        if setup:
            print("以下仅预览当前清单。升级会增加新备份，实际清单会重新计算。")
            cleanup.preview(job, keep, *cleanup.plan(job, keep))
            phrase = f"AUTO {name} {keep}"
            if input(f"删除不可撤销。输入 {phrase} 保存设置，其他输入取消：").strip() != phrase:
                print("未修改设置。")
                return
        save(job, keep)
        status(name)
        print("本次仅保存设置，未删除备份或镜像。")


def prepare(job):
    """Freeze consent before switching versions. An invalid preference must not block an upgrade."""
    try:
        policy = read(job.name)
        if not policy:
            return None
        if os.getenv("VOIDDECK_AUTO_CLEANUP") == "0":
            print("本次升级跳过自动清理。")
            return None
        require(cleanup.check_root() and policy[1] == binding(job),
                "目录、引擎或配置卷已变更，请确认后重新开启。")
        print(f"已启用升级后自动清理，实例 {job.name}，保留数量 {policy[0]}。")
        return policy
    except (OSError, RuntimeError) as exc:
        print("跳过自动清理，升级继续。", exc)
        return None


def after_success(previous, desktop_id, policy):
    # Called inside install_release's existing lock, outside the rollback block.
    try:
        current = Maintenance(previous.name)
        keep, scope = policy
        require(current.image == previous.image and current.was_running and current.desktop["Id"] == desktop_id
                and desktop_id != previous.desktop["Id"] and binding(current) == scope
                and current.net["Id"] == previous.net["Id"] and current.net["State"]["Running"]
                and current.mounts == previous.mounts, cleanup.CHANGED)
        print("正在核验升级后的自动清理清单…")
        before = cleanup.plan(current, keep)
        rows, skipped = before
        # If the clock went backwards or the safety snapshot is missing, damaged
        # or no longer tagged, refuse the entire sweep.
        require(rows and rows[0][0].tag == previous.tag and rows[0][1],
                "本次升级备份不是最新的已核验备份。")
        newest = rows[0][0]
        require(newest.image == previous.old and (newest.path / "source.zip").is_file()
                and (previous.old == current.old or
                     (newest.switched and (newest.path / "activated").read_text().strip() == current.old)),
                "本次升级备份或镜像记录不匹配。")
        candidates = cleanup.preview(current, keep, rows, skipped)
        if not candidates:
            print("自动清理无需删除任何内容。")
            return

        def guard(tags):
            require(read(current.name) == policy and cleanup.check_root()
                    and image_id(current.image) == current.old, cleanup.CHANGED)
            desktop = current.inspect("desktop")
            require(desktop["Id"] == desktop_id and desktop["State"]["Running"], cleanup.CHANGED)
            for snap, reason in rows:
                if reason:
                    require(tags.get(snap.tag) == snap.image and
                            cleanup.fingerprint(snap.path) == snap.files, cleanup.CHANGED)

        cleanup.apply_plan(current, keep, before, candidates, guard)
    except (Exception, KeyboardInterrupt) as exc:
        # A cleanup failure must never be reported as a failed version switch.
        print("升级已成功，自动清理已停止。请用 cleanup --check 复核剩余清单。", exc)
