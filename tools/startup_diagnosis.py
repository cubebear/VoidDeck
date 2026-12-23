"""Bounded, read-only startup probe. Keep the read-only deadline separate from the repair wizard."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
DISABLED = ROOT / ".auto-diagnose-disabled"
MARK = b"VoidDeck auto-diagnose off\n"
PROBE_SECONDS = 12
ANSWER_SECONDS = 15


def preference(mode):
    exists = os.path.lexists(DISABLED)
    if exists and mode != "status":
        info = DISABLED.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
                getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or
                info.st_size != len(MARK) or DISABLED.read_bytes() != MARK):
            raise ValueError("自动诊断设置异常，已保留原文件。")
        if mode == "on":
            DISABLED.unlink()
    elif mode == "off":
        with DISABLED.open("xb") as handle:
            handle.write(MARK)
    print("当前目录的启动自动诊断" + ("已关闭。" if os.path.lexists(DISABLED) else "已开启。"))


def probe(name):
    import repair as r
    r.m.QUIET_DOCKER = True
    try:
        if os.path.lexists(r.dep.CONTEXT):
            r.require(r.regular(r.dep.CONTEXT), "请检查 Docker 上下文文件，拒绝使用链接。")
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                _, identity = r.dep.dependencies(True)
        except r.dep.Pause as exc:
            return [str(exc)], "可进入修复向导检查依赖和原引擎。"
        job = r.validate_job(name)
        r.require(job.engine == identity, "引擎已变化，请核对原 Docker 上下文。")
        report = r.inspect_instance(job, quiet=True, quick=True)
        plan = r.describe(report)
        if report.errors and not report.blocked and not plan:
            # A short network timeout alone cannot justify restarting a gateway.
            plan = "可先运行完整的联网检查，确认故障后再决定是否修复。"
        return report.advice, plan
    except r.dep.Pause as exc:
        return [str(exc)], ""


def choice(repairable):
    # Keep the update prompt independent. Never pass an unfinished answer to it.
    if repairable:
        print("[Y] 进入修复向导，重新检查并逐项确认")
    print(f"[回车/N] 本次跳过  [D] 关闭自动诊断  {ANSWER_SECONDS} 秒后跳过  ", end="", flush=True)
    if os.name == "nt":
        import msvcrt
        end = time.monotonic() + ANSWER_SECONDS
        answer = ""
        while time.monotonic() < end:
            if not msvcrt.kbhit():
                time.sleep(0.05)
                continue
            key = msvcrt.getwch()
            if key in ("\r", "\n"):
                break
            if key == "\b":
                if answer:
                    print("\b \b", end="", flush=True)
                    answer = answer[:-1]
            else:
                answer += key
                print(key if key.lower() in ("y", "n", "d") else "*", end="", flush=True)
        else:
            answer = ""
        print()
        return answer.lower()
    import select
    import termios
    if select.select([sys.stdin], [], [], ANSWER_SECONDS)[0]:
        return sys.stdin.readline().strip().lower()
    termios.tcflush(sys.stdin, termios.TCIFLUSH)
    print()
    return ""


def startup(name):
    if (os.getenv("VOIDDECK_AUTO_DIAGNOSE") == "0" or os.path.lexists(DISABLED)
            or not sys.stdin.isatty() or not sys.stdout.isatty() or sys.version_info < (3, 9)):
        return
    print(f"启动诊断 · {name} · 只读检查中…")
    try:
        # The deadline applies only to a separate read-only process, never a backup or repair.
        result = subprocess.run([sys.executable, "-B", __file__, "probe", name], cwd=ROOT,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, check=True, timeout=PROBE_SECONDS)
        issues, plan = json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        print("本次启动诊断超时，已跳过。可稍后运行 Repair。")
        return
    if not issues:
        print("启动诊断通过。")
        return
    for issue in issues:
        print("  !", issue)
    if plan:
        print("可选修复", plan)
    else:
        print("没有可安全自动执行的修复，请按建议检查。")
    answer = choice(bool(plan))
    if answer == "d":
        preference("off")
    elif plan and answer == "y":
        # Do not reuse a stale plan or forward the initial answer as consent.
        subprocess.call([sys.executable, "-B", "-u", str(ROOT / "tools/repair.py"), name], cwd=ROOT)
    else:
        print("已跳过本次修复。")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("on", "off", "status", "start", "probe"))
    parser.add_argument("instance", nargs="?", default="default")
    args = parser.parse_args()
    if not re.fullmatch("[a-z0-9][a-z0-9-]{0,19}", args.instance) or args.instance == "all":
        parser.error("请指定单个实例。")
    os.chdir(ROOT)
    if args.action == "probe":
        print(json.dumps(probe(args.instance)))
    elif args.action == "start":
        try:
            startup(args.instance)
        except (Exception, KeyboardInterrupt):
            print("启动诊断未完成。请稍后使用 Repair 核对当前状态。")
    else:
        try:
            preference(args.action)
        except (ValueError, OSError):
            sys.exit("无法更改自动诊断设置，请检查本地标记文件和目录权限。")


if __name__ == "__main__":
    main()
