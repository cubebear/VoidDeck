#!/bin/bash
# This entry must also work on machines without Python.
set -eu
cd "$(dirname "$0")/.." || exit 1
system="$(uname -s)"
if [ "$system" = Darwin ]; then
  export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin:$HOME/.docker/bin:/Applications/Docker.app/Contents/Resources/bin"
  if [ "$(command -v python3 || true)" = /usr/bin/python3 ]; then
    for prefix in /opt/homebrew/bin /usr/local/bin; do
      if [ -x "$prefix/python3" ]; then export PATH="$prefix:$PATH"; break; fi
    done
  fi
fi
abort() { echo "$*" >&2; exit 1; }
confirm() {
  echo "$1"
  [ -t 0 ] && read -r -p '确认执行这一步？[y/N] ' reply || abort '已暂停，请在终端重新运行。'
  case "$reply" in y|Y|yes|YES) ;; *) abort '已取消。重新运行可继续。';; esac
}
brew_ready() {
  command -v brew >/dev/null && return 0
  [ "$system" = Darwin ] || exit 1
  confirm '需要 Homebrew。将从 https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh 下载并执行官方安装器，可能安装苹果命令行工具并要求管理员密码。'
  script="$(mktemp)"
  trap 'rm -f "$script"' EXIT
  /usr/bin/curl -qfsSL --proto '=https' --proto-redir '=https' --max-time 120 \
    https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh -o "$script"
  /bin/bash "$script"
  rm -f "$script"
  trap - EXIT
  command -v brew >/dev/null || abort '请按 Homebrew 提示完成环境设置，重新打开终端后继续。'
}
if [ "${1:-}" = --bootstrap-brew ] && [ "$#" = 1 ]; then brew_ready; exit; fi
python_ready() {
  local exe
  exe="$(command -v python3)" || return 1
  if [ "$system" = Darwin ] && [ "$exe" = /usr/bin/python3 ] && ! xcode-select -p >/dev/null 2>&1; then
    return 1
  fi
  python3 -I -B -c 'import sys; sys.exit(sys.version_info < (3,9))' >/dev/null 2>&1
}
case "$system/$(uname -m)" in
  Darwin/arm64|Darwin/x86_64|Linux/x86_64|Linux/aarch64|Linux/arm64) ;;
  *) abort '需要 Intel 或 Apple 芯片 Mac，或 x86_64 / arm64 Linux。' ;;
esac
target=tools/install.py
if [ "${1:-}" = --repair ]; then target=tools/repair.py; shift; fi
check=0
for arg in "$@"; do
  case "$arg" in
    --check) check=1 ;;
    --no-browser) [ "$target" = tools/install.py ] || abort '诊断入口只支持实例名和 --check' ;;
    -h|--help) echo 'bash voiddeck install [--check] [--no-browser] 或 bash voiddeck repair [实例] [--check]'; exit ;;
    *) [[ "$target" = tools/repair.py && "$arg" =~ ^[a-z0-9][a-z0-9-]{0,19}$ && "$arg" != all ]] || abort "未知参数，请运行 bash voiddeck help" ;;
  esac
done
if ! python_ready; then
  echo "$system $(uname -m)  缺少可用的 Python 3.9+。"
  for tool in docker curl; do command -v "$tool" >/dev/null || echo "未发现 $tool"; done
  if command -v docker >/dev/null; then
    for plugin in compose buildx; do docker "$plugin" version || echo "缺少 $plugin"; done
  fi
  [ "$check" = 0 ] || abort '完整检查需要 Python 3.9+。'
  if [ "$system" = Darwin ]; then
    brew_ready
    if ! python_ready; then
      confirm '将使用 Homebrew 安装 python 及其依赖。'
      HOMEBREW_NO_INSTALL_CLEANUP=1 brew install python
      export PATH="$(brew --prefix)/bin:$PATH"
    fi
  else
    admin=()
    if [ "$(id -u)" != 0 ]; then
      command -v sudo >/dev/null || abort '需要管理员安装 Python 3.9+。'
      admin=(sudo)
    fi
    if command -v apt-get >/dev/null; then
      confirm '将以管理员权限刷新 APT 索引并安装 python3 及其依赖。'
      "${admin[@]}" apt-get update
      "${admin[@]}" apt-get install --no-upgrade --no-remove -y python3
    elif command -v dnf >/dev/null; then
      confirm '将以管理员权限通过 DNF 安装 python3 及其依赖。'
      "${admin[@]}" dnf install -y python3
    else
      abort '请使用本系统的软件管理器安装 Python 3.9+ 后重新运行。'
    fi
  fi
  hash -r
  python_ready || abort '请先使 python3 指向 Python 3.9+，再运行向导。不会替换系统 Python。'
fi
exec python3 -I -B -u "$target" "$@"
