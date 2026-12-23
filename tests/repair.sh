#!/usr/bin/env bash
# Real Docker fault injection. Only use the uniquely named disposable fixture.
set -eo pipefail
. "$(dirname "$0")/fixture.sh"
[[ "$project" == voiddeck-mt-???????? && "$PWD" == "$source_root"/.smoke.????????/"Test Project" ]]
desktop=$(dc ps -q desktop)
net=$(dc ps -q net)
test -n "$desktop" && test -n "$net"
# If requested, test the full network path with the caller's own local test proxy.
if [ -n "${TEST_SOCKS_PORT:-}" ]; then
  valid_port "$TEST_SOCKS_PORT"
  gateway=$(colima_host_ipv4)
  dc stop
  set_colima_proxy "$dir/sing-box.json" "$gateway" "$gateway" "$TEST_SOCKS_PORT"
  prepare_gateway
  dc start
fi
wait_healthy() {
  for i in $(seq 1 120); do
    if desktop_ready "$(get_env DESKTOP_PORT)" && dc exec -T desktop pgrep -x xfce4-session >/dev/null 2>&1; then return; fi
    sleep 2
  done
  return 1
}
wait_healthy
cp "$dir/.env" "$tmp/env"
cp "$dir/sing-box.json" "$tmp/proxy"
docker exec -u 0 "$desktop" sh -ec '
  echo sample > /workspace/code/untouched
  chmod 640 /workspace/code/untouched
  ln -s /config/marker /workspace/code/reference
  chown 0:0 /workspace/code
  chmod 555 /workspace/code
'
before=$(docker exec "$desktop" stat -c '%u:%g:%a' /config/marker)
assert_unchanged() {
  cmp "$tmp/env" "$dir/.env"
  cmp "$tmp/proxy" "$dir/sing-box.json"
  test "$(dc ps -a -q desktop)" = "$desktop" && test "$(dc ps -a -q net)" = "$net"
  test "$(docker exec "$desktop" stat -c '%u:%g:%a' /config/marker)" = "$before"
  docker exec "$desktop" sh -ec '
    test "$(stat -c %a /workspace/code/untouched)" = 640
    grep -qx sample /workspace/code/untouched
    test -L /workspace/code/reference
    grep -qx keep /config/marker'
}
# Feed exactly one answer to the real interactive launcher. No unattended bypass.
answer() {
  python3 - "$name" "$1" "${2:-manual}" <<'PY'
import os, pty, select, subprocess, sys, time
master, slave = pty.openpty()
startup = sys.argv[3] == "start"
cmd = (["bash", "Start.command", sys.argv[1], "--no-update-check", "--no-browser"]
       if startup else ["bash", "voiddeck", "repair", sys.argv[1]])
proc = subprocess.Popen(cmd, stdin=slave, stdout=slave, stderr=slave)
os.close(slave)
data = b""
count = 0
prompted = False
deadline = time.monotonic()+420
try:
    while True:
        if not select.select([master], [], [], max(0, deadline-time.monotonic()))[0]:
            raise RuntimeError("timeout")
        try:
            chunk = os.read(master, 4096)
        except OSError:
            break
        if not chunk:
            break
        os.write(1, chunk)
        data += chunk
        if startup and "关闭自动诊断".encode() in data:
            assert not prompted and "桌面地址".encode() in data and "进入修复向导".encode() in data
            prompted = True
            os.write(master, sys.argv[2].encode()+b"\n")
            data = b""
        if b"[y/N]" in data:
            count += 1
            os.write(master, (sys.argv[2] if count==1 else "n").encode()+b"\n")
            data = b""
    if startup:
        assert prompted
    assert count == (0 if startup and sys.argv[2] != "y" else 1)
    rc = proc.wait(timeout=10)
    expected = 0 if startup or (sys.argv[2] == "y" and os.getenv("TEST_SOCKS_PORT")) else 1
    assert rc == expected, (rc, expected)
finally:
    os.close(master)
    if proc.poll() is None:
        proc.terminate()
PY
}
if bash voiddeck repair "$name" --check >"$tmp/preview"; then exit 1; fi
grep -q '/workspace/code 权限异常' "$tmp/preview"
answer n
answer n start
test "$(docker exec "$desktop" stat -c '%u:%g:%a' /workspace/code)" = 0:0:555
assert_unchanged
echo "PASS read-only preview and cancellation"
answer y start
test "$(docker exec "$desktop" stat -c '%u:%g:%a' /workspace/code)" = 1000:1000:755
docker exec -u abc "$desktop" sh -ec 'test -w /workspace/code'
assert_unchanged
echo "PASS root-only permission repair, contents and symlink targets preserved"
dc stop
answer y
assert_unchanged
bash voiddeck verify "$name"
echo "PASS verified backup and original service startup"
if [ -z "${TEST_SOCKS_PORT:-}" ]; then
  if bash voiddeck repair "$name" --check >"$tmp/network"; then exit 1; fi
  grep -q '桌面外网探测失败' "$tmp/network"
  echo "PASS bad proxy detected without rewriting the original"
else
  printf '{broken' > "$dir/sing-box.json"
  if bash voiddeck repair "$name" --check > "$tmp/proxy-preview"; then exit 1; fi
  grep -q '原网关仍能联网' "$tmp/proxy-preview"
  test "$(cat "$dir/sing-box.json")" = '{broken'
  answer y start
  assert_unchanged
  cmp "$VOIDDECK_BACKUP_DIR"/repair-*.bak <(printf '{broken')
  mv "$dir/sing-box.json" "$tmp/saved"
  answer y start
  assert_unchanged
  bash voiddeck repair "$name" --check
  echo "PASS damaged and absent proxy recovery, original bytes preserved"
fi
