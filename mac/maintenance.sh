#!/bin/bash
cd "$(dirname "$0")/.." || exit 1
action="$1"; shift
. mac/lib-instance.sh
name=""
args=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    --check|--list|--include-shares) args+=("$1") ;;
    --snapshot|--parts|--keep) [ "$#" -ge 2 ] || fail "缺少参数值"; args+=("$1" "$2"); shift ;;
    -*) fail "未知选项 $1" ;;
    *) [ -z "$name" ] || fail "请只指定一个实例"; name="$1" ;;
  esac
  shift
done
if [ "$action" = check-update ] || { [ "$action" = upgrade ] && [ "${args[0]:-}" = --check ]; }; then
  PICKED="${name:-default}"
else
  instance_pick "$name"
fi
bash voiddeck "$action" "$PICKED" "${args[@]}"
rc=$?
if [ -t 0 ]; then echo "按回车关闭"; read -r; fi
exit "$rc"
