#!/usr/bin/env bash
# Exercise the real confirmation, untag and rollback paths using only fixture data.
set -eo pipefail
. "$(dirname "$0")/fixture.sh"
gateway=$(dc ps -q net)
current() { docker inspect -f '{{.Image}}' "$(dc ps -q desktop)"; }
for version in a b c; do
  printf 'FROM %s\nLABEL voiddeck_cleanup_test=%s-%s\n' "$base_image" "$name" "$version" > desktop/Dockerfile
  bash voiddeck rebuild "$name"
  case "$version" in
    a) obsolete=$(current) ;;
    b) previous=$(current) ;;
  esac
done
bash voiddeck backup "$name"
bash voiddeck backup "$name"
desktop=$(dc ps -q desktop)
active=$(current)
test "$active" != "$previous"
test "$previous" != "$obsolete"
./Cleanup.command "$name" --keep 2 --check | tee preview.log
grep -q '含 2 个回滚版本' preview.log
docker image inspect "$obsolete" >/dev/null
python3 - "$name" "$obsolete" <<'PY'
import json, os, pty, select, subprocess, sys, time
from pathlib import Path
name, obsolete = sys.argv[1:]
base = Path(os.environ["VOIDDECK_BACKUP_DIR"])
assert base.parent.name.startswith(".smoke.") and name.startswith("mt-")
folders = sorted(base.glob("voiddeck-" + name + "-*"))
assert len(folders) == 5
victim, duplicate = folders[1], folders[-2]
assert json.loads((victim / "manifest.json").read_bytes())["image"] == obsolete
args = ["bash", "voiddeck", "cleanup", name, "--keep", "1"]
preview = subprocess.check_output(args, input=b"CLEAN "+name.encode()+b" 2\n").decode()
assert "仅预览" in preview and victim.exists() and duplicate.exists(), preview
# Pin the initial base regardless of other users of that Docker image.
(folders[0] / ".keep").touch()
for answer in ("", "CLEAN other 2", "CLEAN " + name + " 1", "CLEAN " + name + " 2"):
    master, slave = pty.openpty()
    try:
        proc = subprocess.Popen(args, stdin=slave, stdout=slave, stderr=slave)
        os.write(master, (answer + "\n").encode())
        output = bytearray()
        deadline = time.monotonic() + 90
        while True:
            if time.monotonic() > deadline:
                proc.kill()
                proc.wait()
                raise AssertionError("cleanup timed out")
            if select.select([master], [], [], 0.1)[0]:
                output.extend(os.read(master, 8192))
            elif proc.poll() is not None:
                break
        data = output.decode()
        print(data)
        assert proc.returncode == 0 and "待清理 2 份" in data
        if answer == "CLEAN " + name + " 2":
            assert "清理完成" in data and not victim.exists() and not duplicate.exists()
        else:
            assert "已取消" in data and victim.exists() and duplicate.exists()
    finally:
        os.close(master)
        os.close(slave)
assert all(p.is_dir() for p in folders if p not in (victim, duplicate))
PY
if docker image inspect "$obsolete" >/dev/null 2>&1; then echo 'Obsolete test image still present'; exit 1; fi
test "$(dc ps -q desktop)" = "$desktop"
test "$(current)" = "$active"
test "$(docker image inspect "$img" -f '{{.Id}}')" = "$active"
test "$(dc ps -q net)" = "$gateway"
bash voiddeck verify "$name"
bash voiddeck rollback "$name" --check
bash voiddeck rollback "$name"
test "$(current)" = "$previous"
test "$(dc ps -q net)" = "$gateway"
test "$(dc exec -T desktop cat /config/marker)" = keep
echo 'PASS cleanup removed obsolete image and duplicate backup, retained working rollback and data'
