"""Fetch official releases and switch only audited, distribution-managed files."""
import hashlib
import json
import os
from pathlib import Path
from io import BytesIO
import re
import stat
import subprocess
import sys
import tempfile
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED

from maintenance import ROOT, Maintenance, docker, image_id, lock, maintain, require, verify_files
from release_check import collect

REPO = "cubebear/VoidDeck"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
ARCHIVE = "VoidDeck.zip"
LIMIT = 16 * 1024**2


def version(value):
    require(isinstance(value, str) and re.fullmatch(r"(?:0|[1-9]\d{0,7})(?:\.(?:0|[1-9]\d{0,7})){2}", value, re.ASCII),
            "正式版版本号无效。")
    return tuple(map(int, value.split(".")))


def fetch(url, limit, *, quick=False):
    # Ignore user curl config (in particular, never send stored credentials).
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "download"
        result = subprocess.run(["curl.exe" if os.name == "nt" else "curl", "-q", "-fsSL",
            "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "2" if quick else "12",
            "--max-time", "3" if quick else "90", "--max-filesize", str(limit),
            "--retry", "0" if quick else "2", "-A", "VoidDeck-updater", "-o", str(dest), url],
            timeout=4 if quick else None, stderr=subprocess.DEVNULL if quick else None)
        require(result.returncode == 0 and dest.is_file() and dest.stat().st_size <= limit,
                "GitHub 请求失败，请检查主机网络、API 限流或附件大小。")
        return dest.read_bytes()


def latest(*, quick=False):
    data = json.loads(fetch(LATEST, 2**20, quick=quick))
    require(isinstance(data, dict) and data.get("draft") is False and data.get("prerelease") is False,
            "未找到公开正式版。")
    tag = data["tag_name"]
    require(isinstance(tag, str) and tag.startswith("v"), "发布标签无效。")
    version(tag[1:])
    return tag[1:], data["assets"]


def asset(assets, number, name, limit):
    matches = [a for a in assets if a["name"] == name and a["state"] == "uploaded"]
    require(len(matches) == 1, "缺少或重复的正式版附件 " + name)
    info = matches[0]
    url = f"https://github.com/{REPO}/releases/download/v{number}/{name}"
    require(info["browser_download_url"] == url and 0 < info["size"] <= limit, "附件地址或大小异常。")
    raw = fetch(url, limit)
    require(len(raw) == info["size"] and info["digest"] == "sha256:" + hashlib.sha256(raw).hexdigest(),
            "GitHub 附件摘要校验失败 " + name)
    return raw


def download(number, assets):
    sums = asset(assets, number, "SHA256SUMS", 16384).decode("ascii").splitlines()
    raw = asset(assets, number, ARCHIVE, LIMIT)
    require([s for s in sums if s.endswith("  " + ARCHIVE)] ==
            [hashlib.sha256(raw).hexdigest() + "  " + ARCHIVE], "SHA256SUMS 不匹配。")
    return raw


def unpack(raw, root, number):
    total = 0
    seen = set()
    try:
        with ZipFile(BytesIO(raw)) as z:
            for entry in z.infolist():
                parts = entry.orig_filename.split("/")
                require(len(seen) < 1000 and len(parts) >= 2 and parts[0] == "VoidDeck" and
                        all(re.fullmatch(r"[a-zA-Z0-9._-]+", p) and not p.endswith(".") and
                            not re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", p)
                            for p in parts[1:]) and stat.S_ISREG(entry.external_attr >> 16),
                        "压缩包包含异常路径或文件类型。")
                name = "/".join(parts[1:])
                total += entry.file_size
                require(total <= LIMIT and entry.file_size <= 2**20 and name.casefold() not in seen,
                        "压缩包过大或文件名冲突。")
                seen.add(name.casefold())
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as out:
                    out.write(z.read(entry))
                path.chmod(0o755 if entry.external_attr >> 16 & 0o111 else 0o644)
    except (BadZipFile, EOFError, NotImplementedError) as exc:
        raise RuntimeError("ZIP 文件损坏。") from exc
    files = collect(root)
    require(len(files) == len(seen) and files["VERSION"].decode().strip() == number and
            {"voiddeck", "tools/upgrade.py", "tools/maintenance.py", "desktop/Dockerfile",
             "compose.yaml", "compose.volume.yaml", "compose.dmi.yaml"} <= files.keys(),
            "包内版本或文件清单不匹配。")
    return files


def prepare(path, raw, mode):
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("xb") as out:
        out.write(raw)
        out.flush()
        os.fsync(out.fileno())
    path.chmod(mode)


def switch(source, path):
    if source is None:
        path.unlink(missing_ok=True)
    else:
        path.parent.mkdir(exist_ok=True, parents=True)
        os.replace(source, path)


class Upgrade:
    def __init__(self, root, incoming):
        self.root = root
        self.new = incoming
        self.old = collect()
        self.done = []
        self.before = {}
        self.after = {}
        self.changes = sorted((n for n in self.old.keys() | incoming.keys()
                               if self.old.get(n) != incoming.get(n)), key=lambda n: (n == "VERSION", n))
        for name in self.changes:
            path = ROOT / name
            require(path.resolve() == path and not path.is_symlink() and
                    (name in self.old or not path.exists()), "本地同名文件或链接冲突 " + name)
        require(self.new.get("compose.dmi.yaml") == self.old.get("compose.dmi.yaml")
                or not (ROOT / "compose.override.yaml").exists(),
                "本机已有 DMI 覆盖设置，新版模板有变更，请先手动核对。")

    def stage(self, directory):
        # Both sides of each rename are on the project filesystem. Rollback
        # should not have to allocate another file after a disk-full error.
        for name in self.changes:
            parent = (ROOT / name).parent
            while not parent.exists():
                parent = parent.parent
            require(parent.stat().st_dev == directory.stat().st_dev, "发布文件跨文件系统 " + name)
            if name in self.old:
                mode = stat.S_IMODE((ROOT / name).stat().st_mode) & 0o777
                self.before[name] = directory / "before" / name
                prepare(self.before[name], self.old[name], mode)
            if name in self.new:
                raw = self.new[name]
                mode = 0o755 if raw.startswith(b"#!") or name.endswith((".command", ".sh")) else 0o644
                self.after[name] = directory / "after" / name
                prepare(self.after[name], raw, mode)

    def build(self, job):
        require(job.was_running, "请先启动待升级的桌面。")
        require(job.envfile not in self.changes and job.proxy.resolve() not in
                [ROOT / n for n in self.changes], "代理或实例配置与发布文件重叠。")
        # Render candidate mounts relative to the existing project, without installing it.
        files = [s for n in job.files for s in ("-f", str((self.root if n in self.new else ROOT) / n))]
        args = ["compose", "-p", job.project, "--env-file", str(ROOT / job.envfile), *files]
        config = json.loads(docker(*args, "--project-directory", str(ROOT), "config", "--format", "json"))
        require(config["services"]["net"] == job.config["services"]["net"] and
                self.old["proxy/resolv.conf"] == self.new["proxy/resolv.conf"] and
                config["volumes"] == job.config["volumes"] and
                all(config["services"]["desktop"].get(k) == job.config["services"]["desktop"].get(k)
                    for k in ("image", "volumes", "network_mode")), "网关或挂载变更需要手动迁移。")
        require(self.root != ROOT, "构建目录必须独立。")
        job.stage = "voiddeck-build:" + job.stamp
        env = dict(os.environ, DESKTOP_IMAGE=job.stage)
        candidate = json.loads(docker(*args, "config", "--format", "json", env=env))["services"]["desktop"]
        require(candidate["image"] == job.stage and
                Path(candidate["build"]["context"]).resolve() == self.root / "desktop",
                "独立构建配置无效。")
        print("正在用已校验的源码构建候选镜像，当前桌面可继续使用。")
        docker(*args, "build", "-q", "desktop", env=env, stdout=None)
        return image_id(job.stage)

    def snapshot(self, pending):
        require(self.old == collect(), "升级过程中项目文件已变化。")
        with ZipFile(pending / "source.zip", "x", compression=ZIP_DEFLATED) as archive:
            for name in self.old:
                archive.write(ROOT / name, "VoidDeck/" + name)
        with ZipFile(pending / "source.zip") as archive:
            require(all(archive.read("VoidDeck/" + n) == raw for n, raw in self.old.items()),
                    "源码备份验证失败。")

    def install(self, job, folder):
        verify_files(folder)
        job.unchanged()
        self.previous = job.fingerprints
        for name in self.changes:
            path = ROOT / name
            require(path.resolve() == path and not path.is_symlink() and
                    (path.read_bytes() == self.old[name] if name in self.old else not path.exists()),
                    "本地文件已变化 " + name)
            self.done.append(name)
            switch(self.after.get(name), path)
        require(collect() == self.new, "源码切换校验失败。")
        job.fingerprints = {key: hashlib.sha256(self.new[key]).hexdigest()
                            if key in self.changes else value for key, value in self.previous.items()}
        job.unchanged()

    def revert(self, job):
        if self.done:
            print("正在恢复升级前的源码…")
            for name in reversed(self.done):
                path = ROOT / name
                if name in self.old and path.is_file() and path.read_bytes() == self.old[name]:
                    continue
                switch(self.before.get(name), path)
            job.fingerprints = self.previous
            for name in self.done:
                path = ROOT / name
                require(path.read_bytes() == self.old[name] if name in self.old else not path.exists(),
                        "源码回退未完成，请检查备份中的 source.zip。")


DISABLED = ROOT / ".auto-check-disabled"


def preference(mode):
    require(mode in ("on", "off", "status"), "请选择 on、off 或 status。")
    if mode != "status":
        require(not DISABLED.is_symlink(), "自动检查设置不能是软链接。")
        if mode == "off":
            # Exclusive creation avoids rewriting any existing local file.
            if not DISABLED.exists():
                with DISABLED.open("x", encoding="ascii") as out:
                    out.write("VoidDeck auto-check off\n")
        elif DISABLED.exists():
            require(DISABLED.is_file() and DISABLED.read_bytes() in
                    (b"VoidDeck auto-check off\n", b"VoidDeck auto-check off\r\n"),
                    "设置文件内容异常，已保留原文件。")
            DISABLED.unlink()
    disabled = DISABLED.exists() or DISABLED.is_symlink()
    print("当前目录的启动更新检查" + ("已关闭。" if disabled else "已开启。"))


def startup(instance):
    # Run only after the desktop is available. Never read unattended input.
    if (not sys.stdin.isatty() or not sys.stdout.isatty() or
            os.getenv("VOIDDECK_AUTO_CHECK") == "0" or
            DISABLED.exists() or DISABLED.is_symlink()):
        return
    try:
        local, number, assets, newer = query(quick=True)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        print("本次未能检查更新，桌面可继续使用。可稍后运行 check-update。")
        return
    if not newer:
        return
    print(f"发现 VoidDeck 正式版 v{number}，当前为 v{local}。")
    print(f"升级会自动备份并重启实例 {instance}，请先保存工作。")
    if os.path.lexists(ROOT / (".auto-cleanup-" + instance)) and os.getenv("VOIDDECK_AUTO_CLEANUP") != "0":
        print("本实例有自动清理设置。核验通过后，升级成功会按设置清理历史备份和旧镜像。")
    try:
        answer = input("[Y] 立即升级  [回车/N] 本次跳过  [D] 关闭启动检查  ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if answer == "d":
        preference("off")
        print("重新开启请运行 bash voiddeck auto-check on 或 Start.bat auto-check -Mode on。")
    elif answer in ("y", "yes"):
        # Install only the exact release the user approved, with the normal
        # digest, archive, lock, backup and rollback safeguards.
        install_release(instance, local, number, assets)
        print("请刷新已打开的桌面页面。")
    else:
        print("已跳过本次更新，下次启动仍会检查。")


def query(*, quick=False):
    local = (ROOT / "VERSION").read_text(encoding="ascii").strip()
    current = version(local.removesuffix("-dev"))
    number, assets = latest(quick=quick)
    return local, number, assets, version(number) >= current and local != number


def run(instance, check):
    local, number, assets, newer = query()
    print("本地源码 v" + local, "  GitHub 最新正式版 v" + number)
    if not newer:
        print("没有更新的正式版，保持现状。")
        return
    if check:
        print("有新版本。保存工作后运行 upgrade 即可升级。")
        return
    install_release(instance, local, number, assets)


def install_release(instance, local, number, assets):
    with lock(), tempfile.TemporaryDirectory(prefix="voiddeck-") as tmp:
        root = Path(tmp).resolve()
        require((ROOT / "VERSION").read_text().strip() == local, "本地版本已变化，请重新检查。")
        files = unpack(download(number, assets), root, number)
        upgrade = Upgrade(root, files)
        job = Maintenance(instance, include_shares=True)
        # Load the local policy before the upgrade replaces any Python modules.
        import auto_cleanup
        policy = auto_cleanup.prepare(job)
        with tempfile.TemporaryDirectory(dir=ROOT, prefix=".upgrade-") as scratch:
            upgrade.stage(Path(scratch))
            desktop_id = maintain(job, "rebuild", upgrade=upgrade)
        print("升级完成 v" + number)
        if policy:
            auto_cleanup.after_success(job, desktop_id, policy)
