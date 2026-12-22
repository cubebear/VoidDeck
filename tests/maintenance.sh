#!/usr/bin/env bash
# Run an offline desktop with a disposable profile. No user .env or host mounts.
set -eo pipefail
. "$(dirname "$0")/fixture.sh"
current() { docker inspect -f '{{.Image}}' "$(dc ps -q desktop)"; }
old=$(current)
gateway=$(dc ps -q net)
original=$(dc ps -q desktop)
./mac/backup.command "$name"
./mac/verify.command "$name"
python3 - "$VOIDDECK_BACKUP_DIR" <<'PY'
import sys,tarfile
from pathlib import Path
backup = next(p for p in Path(sys.argv[1]).iterdir() if p.is_dir())
with tarfile.open(backup / "volumes.tar.gz") as t:
    cli = t.getmember("config/.local/bin/claude")
    assert cli.issym() and cli.linkname == "/config/.local/share/claude/versions/test"
    assert t.getmember("config/dangling").issym()
    assert t.extractfile("config/marker").read() == b"keep\n"
assert ".local/bin/claude" in (backup / "profile.sha256").read_text()
PY
# Reject changed archives before attempting a switch.
first=$(basename "$(find "$VOIDDECK_BACKUP_DIR" -mindepth 1 -maxdepth 1 -type d | head -1)")
printf 'corrupt' >> "$VOIDDECK_BACKUP_DIR/$first/volumes.tar.gz"
if bash voiddeck verify "$name" --snapshot "$first"; then echo 'Corrupt backup accepted' >&2; exit 1; fi
# Use the local image as the build base, so the smoke test never downloads software.
printf 'FROM %s\nLABEL voiddeck_test=rebuilt\n' "$base_image" > desktop/Dockerfile
./mac/rebuild.command --check "$name"
test "$(docker image inspect "$img" -f '{{.Id}}')" = "$old"
test "$(dc ps -q desktop)" = "$original"
./mac/rebuild.command "$name"
test "$(current)" != "$old"
first_id=$(dc ps -q desktop)
test "$first_id" != "$original"
# Repeat the exact build. Even a cache hit with the same Compose image label
# must create a new desktop, without changing the gateway or losing the profile.
./mac/rebuild.command "$name"
second_id=$(dc ps -q desktop)
test "$first_id" != "$second_id"
test "$(current)" = "$(docker image inspect "$img" -f '{{.Id}}')"
test "$(dc ps -q net)" = "$gateway"
echo "PASS repeated build created a new desktop and retained the gateway"
dc exec -T desktop sh -c 'echo newer > /config/marker'
# The second rebuild may have created another image ID. Select the first switch.
initial_switch=$(find "$VOIDDECK_BACKUP_DIR" -name activated | sort | head -1)
./mac/rollback.command "$name" --snapshot "$(basename "$(dirname "$initial_switch")")"
test "$(current)" = "$old"
rolled_back=$(dc ps -q desktop)
test "$rolled_back" != "$second_id"
test "$(dc exec -T desktop cat /config/marker)" = newer
printf 'FROM %s\n' "$img" > desktop/Dockerfile
# Simulate a readiness failure without deleting any files or waiting five minutes.
printf 'ENV GTK_IM_MODULE=keysync\nENTRYPOINT ["/bin/false"]\n' >> desktop/Dockerfile
if bash voiddeck rebuild "$name" > failure.log 2>&1; then echo 'Expected failure' >&2; exit 1; fi
cat failure.log
grep -q '已恢复原镜像' failure.log
test "$(dc ps -q desktop)" != "$rolled_back"
test "$(current)" = "$old"
test "$(dc exec -T desktop cat /config/marker)" = newer
test "$(dc ps -q net)" = "$gateway"
echo 'PASS backup, links, rebuild, manual and automatic rollback, data and original gateway'
