#!/usr/bin/env bash
# Real launchers, packaging, Docker and backups. Only GitHub responses are local.
set -eo pipefail
isolated_image=1
export VOIDDECK_AUTO_CLEANUP=1
. "$(dirname "$0")/fixture.sh"
current() { docker inspect -f '{{.Image}}' "$(dc ps -q desktop)"; }
gateway=$(dc ps -q net)
# The original fixture image will lose its last tag when the oldest backup is pruned.
obsolete=$(current)
printf 'FROM %s\nLABEL upgrade_seed=%s\n' "$base_image" "$name" > desktop/Dockerfile
bash voiddeck rebuild "$name"
oldest=$(find "$VOIDDECK_BACKUP_DIR" -name activated -exec dirname {} \; | head -1)
test -d "$oldest"
initial=$(current)
test "$obsolete" != "$initial"
bash voiddeck backup "$name"
pinned=$(find "$VOIDDECK_BACKUP_DIR" -name manifest.json -exec dirname {} \; | sort | tail -1)
test "$pinned" != "$oldest"
touch "$pinned/.keep"
bash voiddeck auto-cleanup status "$name" | grep -q '已关闭'
bash voiddeck auto-cleanup on "$name" --keep 1
bash voiddeck auto-cleanup status "$name" | grep -q '保留 1 份'
test -d "$oldest"

dc exec -T desktop sh -ec '
  mkdir -p /config/.config/google-chrome/Default
  echo simulated > /config/.config/google-chrome/Default/Cookies
  for d in /workspace/code /workspace/Downloads /workspace/Desktop /skills; do echo ok > "$d/marker"; done'
cp "$dir/.env" "$tmp/env"
cp "$dir/sing-box.json" "$tmp/settings"
export HOST_CURL="$(command -v curl)"
mkdir "$tmp/bin"
cat > "$tmp/bin/curl" <<'STUB'
#!/usr/bin/env bash
set -eu
case "$*" in *http://127.0.0.1:*) exec "$HOST_CURL" "$@" ;; esac
while [ "$1" != -o ]; do shift; done
case "$3" in
  https://api.github.com/repos/cubebear/VoidDeck/releases/latest) file=latest ;;
  https://github.com/cubebear/VoidDeck/releases/download/v*/VoidDeck.zip) file=VoidDeck.zip ;;
  https://github.com/cubebear/VoidDeck/releases/download/v*/SHA256SUMS) file=SHA256SUMS ;;
  *) exit 12 ;;
esac
cp "$FIXTURE/$file" "$2"
STUB
chmod +x "$tmp/bin/curl"
export FIXTURE="$tmp/release/dist"
for phase in success failure disabled manual; do
  if [ "$phase" = failure ]; then
    # Extra copies eligible for cleanup must survive a failed switch.
    bash voiddeck backup "$name"
    bash voiddeck backup "$name"
    bash voiddeck cleanup "$name" --keep 1 --check | grep '待删'
  elif [ "$phase" = disabled ]; then
    bash voiddeck auto-cleanup off "$name"
  elif [ "$phase" = manual ]; then
    bash voiddeck auto-cleanup on "$name" --keep 2
  fi
  find "$VOIDDECK_BACKUP_DIR" -name manifest.json | sort > "$tmp/before"

  PYTHONPATH=tools python3 -B - "$phase" "$tmp/release" "$img" <<'PY'
import hashlib, json, subprocess, sys
from pathlib import Path
from release_check import collect
phase, folder, image = sys.argv[1:]
root = Path(folder)
number = {"success":"9.9.1", "failure":"9.9.2", "disabled":"9.9.3", "manual":"9.9.4"}[phase]
files = collect()
files["VERSION"] = (number+"\n").encode()
files["desktop/Dockerfile"] = f"FROM {image}\nLABEL upgrade_test={phase}\n".encode()
if phase == "failure":
    files["desktop/Dockerfile"] += b'ENTRYPOINT ["/bin/false"]\n'
files["compose.yaml"] += f"\n# {phase}\n".encode()
for name, raw in files.items():
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
subprocess.run([sys.executable, "-B", "tools/package.py"], cwd=root, check=True)
dist = root / "dist"
release = dict(tag_name="v"+number, draft=False, prerelease=False, assets=[])
for name in ("VoidDeck.zip", "SHA256SUMS"):
    raw = (dist/name).read_bytes()
    url = f"https://github.com/cubebear/VoidDeck/releases/download/v{number}/{name}"
    release["assets"].append(dict(name=name, state="uploaded", size=len(raw),
                                  browser_download_url=url, digest="sha256:"+hashlib.sha256(raw).hexdigest()))
(dist/"latest").write_text(json.dumps(release))
PY
  before=$(dc ps -q desktop)
  PATH="$tmp/bin:$PATH" ./Upgrade.command --check </dev/null
  test "$(dc ps -q desktop)" = "$before"
  find "$VOIDDECK_BACKUP_DIR" -name manifest.json | sort | cmp - "$tmp/before"
  expected=9.9.1
  if [ "$phase" = success ]; then
    PATH="$tmp/bin:$PATH" python3 -B tests/startup_update.py --accept "$name"
    test ! -e "$oldest"
    if docker image inspect "$obsolete" >/dev/null 2>&1; then echo "Obsolete fixture image still exists"; exit 1; fi
    test -f "$pinned/.keep"
    bash voiddeck rollback "$name" --check
    good=$(current)
    test "$good" != "$initial"
    cp compose.yaml "$tmp/good-compose"
    cp desktop/Dockerfile "$tmp/good-image"
  elif [ "$phase" = manual ]; then
    PATH="$tmp/bin:$PATH" ./Upgrade.command "$name" </dev/null | tee "$tmp/manual.log"
    grep -q '清理完成' "$tmp/manual.log"
    expected=9.9.4
    test "$good" != "$(current)"
    good=$(current)
    test -f "$pinned/.keep"
    bash voiddeck rollback "$name" --check
  elif [ "$phase" = disabled ]; then
    PATH="$tmp/bin:$PATH" ./Upgrade.command "$name" </dev/null
    expected=9.9.3
    test "$good" != "$(current)"
    good=$(current)
  else
    if PATH="$tmp/bin:$PATH" ./Upgrade.command "$name" </dev/null >"$tmp/failure.log" 2>&1; then
      echo "Broken desktop unexpectedly started" >&2; exit 1
    fi
    cat "$tmp/failure.log"
    grep -q '已恢复原镜像' "$tmp/failure.log"
    cmp compose.yaml "$tmp/good-compose"
    cmp desktop/Dockerfile "$tmp/good-image"
  fi
  test "$(dc ps -q desktop)" != "$before"
  test "$(cat VERSION)" = "$expected"
  if [ "$phase" = disabled ] || [ "$phase" = failure ]; then
    while IFS= read -r manifest; do
      test -f "$manifest"
      docker image inspect "voiddeck-history:$(basename "$(dirname "$manifest")")" >/dev/null
    done < "$tmp/before"
  fi
  echo "PASS upgrade phase $phase, expected backups and historical tags verified"
  test "$(current)" = "$good"
  test "$(docker image inspect "$img" -f '{{.Id}}')" = "$good"
  test "$(dc ps -q net)" = "$gateway"
  cmp "$dir/.env" "$tmp/env"
  cmp "$dir/sing-box.json" "$tmp/settings"
  dc exec -T desktop sh -ec '
    grep -qx simulated /config/.config/google-chrome/Default/Cookies
    test -L /config/dangling
    for d in /workspace/code /workspace/Downloads /workspace/Desktop /skills; do grep -qx ok "$d/marker"; done'
  bash voiddeck verify "$name"
done
test "$(find "$VOIDDECK_BACKUP_DIR" -name source.zip | wc -l | tr -d ' ')" = 2
test "$(find "$VOIDDECK_BACKUP_DIR" -name manifest.json | wc -l | tr -d ' ')" = 3
echo "PASS upgrade, automatic rollback, backups, gateway, profile and work mounts"
