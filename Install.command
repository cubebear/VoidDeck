#!/bin/bash
cd "$(dirname "$0")" || exit 1
bash voiddeck install "$@"
result=$?
if [ "$#" -eq 0 ] && [ -t 0 ]; then read -r -p "按回车关闭窗口。" _; fi
exit "$result"
