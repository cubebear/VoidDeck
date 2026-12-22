#!/usr/bin/env bash
# Real Docker test, two disposable projects, no real account or proxy required.
set -eo pipefail
if [ "$#" -eq 0 ]; then
  transfer=$(mktemp -d)
  trap 'if [ -n "$transfer" ]; then rm -rf "$transfer"; fi' EXIT
  bash "$0" source "$transfer"
  bash "$0" target "$transfer"
  echo "PASS restore, refusal, migration, proxy selection, old data retained and failure recovery"
  exit 0
fi
phase=$1
transfer=$2
. "$(dirname "$0")/fixture.sh"
desktop() { dc exec -T desktop bash -ec "$1"; }
vol() { docker inspect -f '{{range .Mounts}}{{if eq .Destination "/config"}}{{.Name}}{{end}}{{end}}' "$(dc ps -q desktop)"; }
check_work_roots() {
  dc exec -T -u abc desktop bash -ec '
    for dir in /workspace/code /workspace/Desktop /workspace/Downloads /skills; do
      f=$(mktemp "$dir/.test.XXXXXX")
      echo test > "$f"; test "$(cat "$f")" = test; unlink "$f"
    done'
}
check_work_roots
if [ "$phase" = source ]; then
  desktop 'mkdir -p /config/.config/google-chrome/Default
    echo simulated > /config/.config/google-chrome/Default/Cookies
    echo original > /workspace/code/source
    echo desktop > /workspace/Desktop/file
    echo download > /workspace/Downloads/file
    echo skills > /skills/file
    # Simulate a legacy, nonempty v1.0.0 volume with a root-owned file and a symlink.
    ln -s /config/marker /workspace/code/link
    chown 0:0 /workspace/code /workspace/Desktop /workspace/Downloads /skills'
  bash voiddeck backup "$name"
  snap=$(basename "$(find "$VOIDDECK_BACKUP_DIR" -mindepth 1 -maxdepth 1 -type d | head -1)")
  cp -R "$VOIDDECK_BACKUP_DIR/$snap" "$transfer/"
  desktop 'echo current > /workspace/code/source; echo current > /config/marker'
  if printf 'wrong\n' | bash voiddeck restore "$name" --parts all --snapshot "$snap"; then exit 1; fi
  test "$(vol)" = "${project}_config"
  test "$(desktop 'cat /workspace/code/source')" = current
  printf '1\n1\nRESTORE %s\n' "$name" | ./mac/restore.command "$name"
  test "$(vol)" != "${project}_config"
  test "$(desktop 'cat /config/marker')" = keep
  test "$(desktop 'cat /workspace/code/source')" = original
  docker run --rm --network none --entrypoint bash -v "${project}_config:/config:ro" -v "${project}_scratch-code:/old:ro" "$img" -ec '
    test "$(cat /config/marker)" = current
    test "$(cat /old/source)" = current'
  bash voiddeck verify "$name"
  echo "PASS saved newer files survived on original volumes"
else
  mkdir -p "$VOIDDECK_BACKUP_DIR"
  cp -R "$transfer"/* "$VOIDDECK_BACKUP_DIR/"
  snap=$(basename "$(find "$transfer" -mindepth 1 -maxdepth 1 -type d | head -1)")
  # A new machine has its own proxy endpoint and instance names.
  sed 's/"server_port": 1,/"server_port": 2,/' "$dir/sing-box.json" > "$dir/proxy.tmp"
  mv "$dir/proxy.tmp" "$dir/sing-box.json"
  set_env PROXY_URL http://127.0.0.1:2
  prepare_gateway
  dc up -d --no-build --force-recreate
  gateway=$(dc ps -q net)
  printf 'RESTORE %s\n' "$name" | bash voiddeck restore "$name" --parts profile,work --snapshot "$snap"
  test "$(dc ps -q net)" = "$gateway"
  test "$(get_env PROXY_URL)" = http://127.0.0.1:2
  desktop 'test "$(cat /config/.config/google-chrome/Default/Cookies)" = simulated
    test "$(cat /workspace/code/source)" = original
    test "$(cat /workspace/Desktop/file)" = desktop
    test "$(cat /workspace/Downloads/file)" = download
    test "$(cat /skills/file)" = skills
    test -L /config/.local/bin/claude
    test -x /config/.local/bin/claude
    test -L /config/dangling'
  check_work_roots
  desktop 'test "$(stat -c %u /workspace/code/source)" = 0
    test -L /workspace/code/link
    test "$(readlink /workspace/code/link)" = /config/marker'
  echo "PASS writable restored roots, preserved nested owner and symlink"
  retained=$(vol)
  printf 'RESTORE %s\n' "$name" | bash voiddeck restore "$name" --parts proxy --snapshot "$snap"
  test "$(vol)" = "$retained"
  test -z "$(get_env PROXY_URL)"
  dc exec -T net cat /etc/sing-box/config.json | grep -q '"server_port": 1,'
  desktop 'echo newer > /workspace/code/source'
  # Simulate a failed health check only on the first switch.
  cat > tools/inject_failure.py <<'PY'
import maintenance,restore
real = restore.start
def fail_once(job, proxy):
    restore.start = real
    real(job, proxy)
    raise RuntimeError('simulated failure')
restore.start = fail_once
maintenance.main()
PY
  if printf 'RESTORE %s\n' "$name" | python3 -u tools/inject_failure.py restore "$name" --parts work --snapshot "$snap" > failure.log 2>&1; then exit 1; fi
  cat failure.log
  grep -q '原实例已恢复' failure.log
  test "$(desktop 'cat /workspace/code/source')" = newer
  test "$(vol)" = "$retained"
fi
