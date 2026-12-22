#!/bin/bash
# 双击运行隐私自检，默认只输出状态
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=lib-instance.sh
. mac/lib-instance.sh
instance_pick "${1:-}"
instance_use "$PICKED" || fail "没有这个实例：$PICKED"
dc exec -T -u root desktop bash -s < desktop/root/usr/local/bin/box-check
echo "按回车关闭"; read -r
