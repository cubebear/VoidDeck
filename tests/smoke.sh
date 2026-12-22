#!/bin/bash
# 用独立的临时 Compose 项目测试，故意让 SOCKS5 不可用，不读取用户 .env。
set -euo pipefail
cd "$(dirname "$0")/.."
. mac/lib-instance.sh
tmp="$(mktemp -d "$PWD/.smoke.XXXXXXXX")"
project="voiddeck-smoke-$(printf '%s' "${tmp##*.}" | tr '[:upper:]' '[:lower:]')"
port="${TEST_PORT:-13080}"
export DESKTOP_PORT="$port" BOX_HOSTNAME=smoke-test BOX_SCALE="${TEST_SCALE:-1}" MEM_LIMIT=3g
export DATA_VOLUME="${project}_home" SINGBOX_CONFIG="$tmp/sing-box.json"
export DESKTOP_IMAGE="${TEST_IMAGE:-voiddeck-desktop:latest}"
export DATA_DIR='' SKILLS_DIR='' DESKTOP_DIR='' DOWNLOADS_DIR='' CODE_DIR=''
sed 's/"server": "host.docker.internal"/"server": "127.0.0.1"/;s/"server_port": 7890/"server_port": 1/' proxy/sing-box.json.example > "$SINGBOX_CONFIG"
files=(-f compose.yaml -f compose.volume.yaml)
check_dmi=0
if docker run --rm --network none --entrypoint test "$DESKTOP_IMAGE" -d /sys/devices/virtual/dmi/id; then
  files+=(-f compose.dmi.yaml)
  check_dmi=1
fi
compose() { docker compose -p "$project" --env-file .env.example "${files[@]}" "$@"; }
cleanup() {
  if [ "$?" -ne 0 ]; then compose logs --tail 45 || true; fi
  compose down -v --timeout 5
  docker volume rm "$DATA_VOLUME" "${project}_gateway"
  rm -f "$SINGBOX_CONFIG"
  rmdir "$tmp"
}
docker volume create "$DATA_VOLUME" >/dev/null
trap cleanup EXIT
sync_gateway "$project" "$SINGBOX_CONFIG"
compose up -d --no-build
wait_for_session() {
  local deadline=$((SECONDS + 105))
  while [ "$SECONDS" -lt "$deadline" ]; do
    if desktop_ready "$port" && compose exec -T desktop pgrep -x xfce4-session >/dev/null; then return 0; fi
    sleep 2
  done
  echo "未检测到 Selkies 页面或 XFCE 会话" >&2
  return 1
}
wait_for_session
page="$(curl --noproxy '*' -fsS -m 4 "http://127.0.0.1:$port/")"
[[ "$page" == *"/*dpr*/$BOX_SCALE/*/dpr*/"* ]]
if grep -Eiq 'gc-notice|goldcage|douyin|抖音|jidouqie' <<<"$page"; then exit 1; fi
compose exec -T desktop bash -eu <<'CHECK'
test -s /usr/local/share/licenses/voiddeck/LICENSE
test -s /config/.identity
test -s /config/Desktop/claude-code.desktop
test -s /config/Desktop/claude-update.desktop
test "$GTK_IM_MODULE" = keysync
test -s /usr/lib/*/gtk-3.0/3.0.0/immodules/im-keysync.so
if grep -aFq KEYSYNC_LOG /usr/lib/*/gtk-3.0/3.0.0/immodules/im-keysync.so; then exit 1; fi
box-check | grep -q '仅显示本地状态'
test ! -e /usr/local/share/notice
test ! -e /etc/profile.d/zz-notice.sh
test ! -e /config/.config/autostart/desktop-wallpaper.desktop
test ! -e /config/.local/share/applications/about-this-desktop.desktop
if grep -Eail 'douyin|抖音|吉豆茄' /usr/lib/*/gtk-3.0/3.0.0/immodules/im-keysync.so /etc/motd /config/Desktop/*; then exit 1; fi
ip link show tun0 >/dev/null
if curl --noproxy '*' --max-time 5 -s https://1.1.1.1/ -o /dev/null; then echo '代理不可用时仍能访问外网' >&2; exit 1; fi
dpkg-query -W claude-desktop
google-chrome-stable --version || chromium --version
CHECK
read_identity() {
  compose exec -T desktop cat /etc/machine-id || return 1
  if [ "${check_dmi:-0}" = 1 ]; then
    compose exec -T desktop bash -eu <<'DMI'
dir=/sys/devices/virtual/dmi/id
mountpoint -q /var/lib/desktop-dmi
test "$dir" -ef /var/lib/desktop-dmi
awk '$5 == "/sys/devices/virtual/dmi/id" {ok=($6 ~ /(^|,)ro(,|$)/); exit} END {exit !ok}' /proc/self/mountinfo
box-check | grep -qx '只读挂载 就绪'
box-check --details | grep -q 'DMI 目录以只读方式挂载'
test -s "$dir/sys_vendor"
test -s "$dir/product_name"
test -s "$dir/product_uuid"
test "$(stat -c %a "$dir/product_uuid")" = 400
cat "$dir/product_uuid"
DMI
  fi
}
check_work() {
  compose exec -T -u abc desktop bash -ec '
    for d in /workspace/code /workspace/Desktop /workspace/Downloads /skills; do
      f=$(mktemp "$d/.test.XXXXXX")
      echo test > "$f"; test "$(cat "$f")" = test; unlink "$f"
    done'
}
check_work
# Reproduce old root-owned volumes and verify startup never recurses into data.
compose exec -T -u root desktop bash -ec '
  touch /workspace/code/preserved
  ln -s /workspace/code/preserved /skills/link
  chown 0:0 /workspace/code /workspace/Desktop /workspace/Downloads /skills'
before="$(read_identity)"
compose restart -t 5 desktop
wait_for_session
test -n "$before"
after="$(read_identity)"
check_work
compose exec -T desktop bash -ec '
  test "$(stat -c %u:%g /workspace/code/preserved)" = 0:0
  test "$(stat -c %u:%g /skills/link)" = 0:0
  test -L /skills/link'
echo "PASS new and legacy volumes writable as abc, nested owners unchanged"
test "$before" = "$after"
echo "PASS: Selkies / XFCE / keysync / proxy outage / persistent profile / DMI (if present)"
