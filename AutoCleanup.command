#!/bin/bash
cd "$(dirname "$0")" || exit 1
. mac/lib-instance.sh
instance_pick "$1"
bash voiddeck auto-cleanup setup "$PICKED"
rc=$?
if [ -t 0 ]; then echo "按回车关闭"; read -r; fi
exit "$rc"
