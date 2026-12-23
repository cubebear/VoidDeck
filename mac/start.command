#!/bin/bash
# 双击启动 VoidDeck（Mac）。有多套实例时会让你选择启动哪一套，或全部启动。
# 也可以在终端里指定：mac/start.command work      （NO_BROWSER=1 时不自动打开浏览器）
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=lib-instance.sh
. mac/lib-instance.sh

ALLOW_ALL=1 instance_pick "${1:-}"
if [ "$PICKED" = all ]; then
  ensure_docker
  if [ ! -f .env ]; then
    existing="$(docker ps -aq --filter label=com.docker.compose.project=voiddeck)" || fail "无法核对原桌面。"
    if [ -n "$existing" ] || docker volume inspect voiddeck_config >/dev/null 2>&1; then
      fail "已有实例缺少 .env，请从原目录或备份恢复。"
    fi
  fi
  first_run_default
  for i in $(instance_list); do VOIDDECK_AUTO_CHECK=0 VOIDDECK_AUTO_DIAGNOSE=0 start_instance "$i"; done
  for i in $(instance_list); do startup_diagnosis "$i"; done
  startup_update default
else
  bash voiddeck start "$PICKED" || exit 1
fi
echo "提示：如需将 Cmd+W / Cmd+T 优先传进桌面，请点左侧菜单进入全屏（Ctrl+Shift+F），或在窗口模式下直接用 Ctrl+W。"
