#!/bin/bash
# claude-vm-hostrun：宿主机端配置。在宿主机上执行（setup-vm.sh 会通过 ssh 自动调用；也可以在宿主机上直接 bash setup-host.sh）。
# 可选功能。安装 tmux，更新非交互 shell 的 PATH，准备日志目录。
# --keychain on 还会安装登录会话的 LaunchAgent。
umask 077
set -u

KEYCHAIN=""
while [ $# -gt 0 ]; do
  case "$1" in
    --keychain) KEYCHAIN="${2:-}"; shift 2 ;;
    *) shift ;;
  esac
done

BEGIN_MARK='# >>> claude-vm-hostrun >>>'
END_MARK='# <<< claude-vm-hostrun <<<'
ZSHENV="$HOME/.zshenv"

log() { printf '[setup-host] %s\n' "$*"; }

# ---------- 找 Homebrew ----------
BREW=""
for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
  [ -x "$b" ] && { BREW="$b"; break; }
done

# ---------- 1. tmux ----------
TMUX_BIN=""
for t in /opt/homebrew/bin/tmux /usr/local/bin/tmux; do
  [ -x "$t" ] && { TMUX_BIN="$t"; break; }
done
if [ -z "$TMUX_BIN" ]; then
  if [ -n "$BREW" ]; then
    log "安装 tmux…"
    HOMEBREW_NO_AUTO_UPDATE=1 "$BREW" install tmux >/dev/null 2>&1 || "$BREW" install tmux
    for t in /opt/homebrew/bin/tmux /usr/local/bin/tmux; do
      [ -x "$t" ] && { TMUX_BIN="$t"; break; }
    done
  else
    log "警告：宿主机没有 Homebrew，跳过 tmux 安装；后台任务（hostrun -d）将不可用。"
  fi
fi
[ -n "$TMUX_BIN" ] && log "tmux：$("$TMUX_BIN" -V)"

# 仅获取登录 shell 的 PATH，不枚举或持久化其他导出变量。
DUMP=$(env -i HOME="$HOME" USER="$(id -un)" LOGNAME="$(id -un)" SHELL=/bin/zsh TERM=dumb CLAUDE_VM_HOSTRUN_SKIP=1 \
  perl -e 'alarm 20; exec @ARGV' /bin/zsh -lic '
print -r -- "__P__$PATH"
' </dev/null 2>/dev/null)
LOGIN_PATH=$(printf '%s\n' "$DUMP" | sed -n 's/^.*__P__//p' | tail -n 1)
[ -z "$LOGIN_PATH" ] && log "读取登录 shell 的 PATH 失败，改用常见目录"

# 用户自己装的工具目录；系统目录（/usr/bin 等）和 macOS 自动注入的目录不需要写
is_user_dir() {
  case "$1" in
    ""|/usr/bin|/bin|/usr/sbin|/sbin|/System/*|/var/run/*|/private/*|/pkg/*|/Library/Apple/*) return 1 ;;
  esac
  [[ "$1" == /* && -d "$1" && "$1" != *[[:cntrl:]]* ]]
}

ENTRIES=""
add_entry() {
  is_user_dir "$1" || return 0
  case ":$ENTRIES:" in *":$1:"*) return 0 ;; esac
  ENTRIES="${ENTRIES:+$ENTRIES:}$1"
}

if [ -n "$LOGIN_PATH" ]; then
  OLDIFS=$IFS; IFS=:
  for d in $LOGIN_PATH; do add_entry "$d"; done
  IFS=$OLDIFS
fi
# 兜底：常见目录（不存在的会被自动跳过）
for d in "$HOME/.local/bin" /opt/homebrew/bin /opt/homebrew/sbin /usr/local/bin \
         "$HOME/.bun/bin" "$HOME/.cargo/bin" "$HOME/go/bin"; do
  add_entry "$d"
done

BLOCK=$(mktemp) || exit 1
{
  echo "$BEGIN_MARK"
  echo "# 由 claude-vm-hostrun/scripts/setup-host.sh 生成：PATH 快照，取自交互登录 shell。"
  echo "# 作用是让虚拟机通过 ssh 下发的非交互命令和终端里的环境一致。重新运行 setup-host.sh 会刷新这一段。"
  echo 'if [[ -z ${CLAUDE_VM_HOSTRUN_SKIP-} ]]; then'
  echo "typeset -U path"
  echo "path=("
  OLDIFS=$IFS; IFS=:
  for d in $ENTRIES; do
    printf '  %q\n' "$d"
  done
  IFS=$OLDIFS
  echo '  $path'
  echo ")"
  echo "export PATH"
  echo "fi"
  echo "$END_MARK"
} > "$BLOCK"

touch "$ZSHENV" || exit 1
# 标记必须成对：只有开始标记、没有结束标记时，awk 会把后面的内容全部当成旧段落删掉
NB=$(grep -cxF -- "$BEGIN_MARK" "$ZSHENV"); NE=$(grep -cxF -- "$END_MARK" "$ZSHENV")
if [ "$NB" != "$NE" ] || [ "$NB" -gt 1 ]; then
  log "错误：~/.zshenv 里的 claude-vm-hostrun 标记不成对（开始 $NB 个，结束 $NE 个）。为避免误删配置，没有改动它；请手动修好后重跑。"
  rm -f "$BLOCK"
  exit 1
fi
TMP=$(mktemp) || exit 1
awk -v b="$BEGIN_MARK" -v e="$END_MARK" -v cf="$BLOCK" '
  $0 == b { while ((getline l < cf) > 0) print l; skip = 1; found = 1; next }
  skip && $0 == e { skip = 0; next }
  !skip { print }
  END {
    if (!found) {
      if (NR > 0) print ""
      while ((getline l < cf) > 0) print l
    }
  }' "$ZSHENV" > "$TMP" && cat "$TMP" > "$ZSHENV"
rm -f "$TMP" "$BLOCK"
log "已更新 ~/.zshenv：PATH $(printf '%s' "$ENTRIES" | tr ':' '\n' | grep -c .) 个目录"
# ---------- 3. 日志目录 ----------
mkdir -p "$HOME/.cache/vmjobs"

# ---------- 4. 钥匙串：tmux 服务运行在桌面登录会话里 ----------
LABEL=com.claude-vm-hostrun.tmux
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
TCONF="$HOME/.config/claude-vm-hostrun/tmux.conf"
GUI_DOMAIN="gui/$(id -u)"
HOST_KEYCHAIN=0
case "$KEYCHAIN" in
  on)
    if [ -z "$TMUX_BIN" ]; then
      log "警告：没有 tmux，没法启用钥匙串访问"
    elif ! launchctl print "$GUI_DOMAIN" >/dev/null 2>&1; then
      log "警告：宿主机现在没有桌面登录会话（没人登录桌面），没法启用钥匙串访问。登录桌面后重新运行"
    else
      mkdir -p "$(dirname "$TCONF")" "$HOME/Library/LaunchAgents"
      # exit-empty off：没有任务时 tmux 服务也不退出
      printf '%s\n' '# claude-vm-hostrun：任务用的 tmux 服务（tmux -L vmjobs）的配置' 'set -s exit-empty off' > "$TCONF"
      NEW=$(mktemp)
      cat > "$NEW" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<!-- claude-vm-hostrun：登录桌面后启动任务用的 tmux 服务，让 hostrun 的任务能读钥匙串。卸载：setup-vm.sh --keychain off -->
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$TMUX_BIN</string><string>-L</string><string>vmjobs</string>
    <string>-f</string><string>$TCONF</string><string>-D</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>LimitLoadToSessionType</key><string>Aqua</string>
  <key>ProcessType</key><string>Interactive</string>
</dict>
</plist>
EOF
      # 内容没变、服务也在运行时什么都不做，避免打断正在跑的任务
      if cmp -s "$NEW" "$PLIST" && launchctl print "$GUI_DOMAIN/$LABEL" 2>/dev/null | grep -q 'state = running'; then
        rm -f "$NEW"
      else
        mv "$NEW" "$PLIST"
        launchctl bootout "$GUI_DOMAIN/$LABEL" >/dev/null 2>&1 || true
        # 从 SSH 启动的旧 tmux 服务读不到钥匙串；没有任务在跑时换掉它
        if "$TMUX_BIN" -L vmjobs ls >/dev/null 2>&1; then
          log "注意：已有任务在旧的 tmux 服务里运行，等它们结束后重新运行本脚本，钥匙串才会生效"
        fi
        launchctl bootstrap "$GUI_DOMAIN" "$PLIST" >/dev/null 2>&1 || log "警告：launchctl bootstrap 失败"
        sleep 1
      fi
      if launchctl print "$GUI_DOMAIN/$LABEL" 2>/dev/null | grep -q 'state = running'; then
        HOST_KEYCHAIN=1
        log "钥匙串：任务用的 tmux 服务运行在桌面登录会话里（LaunchAgent ${LABEL}）"
      else
        log "警告：LaunchAgent 没有运行起来"
      fi
    fi ;;
  off)
    if [ -f "$PLIST" ]; then
      launchctl bootout "$GUI_DOMAIN/$LABEL" >/dev/null 2>&1 || true
      rm -f "$PLIST" "$TCONF"
      log "钥匙串：已卸载 LaunchAgent $LABEL"
    fi ;;
esac

# ---------- 结果（setup-vm.sh 会解析这几行）----------
CPU=$(sysctl -n machdep.cpu.brand_string)
NCPU=$(sysctl -n hw.ncpu)
MEM_GB=$(( $(sysctl -n hw.memsize) / 1024 / 1024 / 1024 ))
echo "HOST_HOME=$HOME"
echo "HOST_SPEC=${CPU}，$NCPU 核，$MEM_GB GB 内存"
echo "HOST_HAS_TMUX=$([ -n "$TMUX_BIN" ] && echo 1 || echo 0)"
# 不管这次有没有改动，都报告实际状态
launchctl print "$GUI_DOMAIN/$LABEL" 2>/dev/null | grep -q 'state = running' && HOST_KEYCHAIN=1
echo "HOST_KEYCHAIN=$HOST_KEYCHAIN"
