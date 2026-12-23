#!/bin/bash
# 多开与每套独立身份（被 mac/*.command 调用：source mac/lib-instance.sh）。兼容 macOS 自带的 bash 3.2。
#
# 实例：
#   default    项目根目录的 .env + proxy/sing-box.json，compose 项目名 voiddeck
#   <名字>     instances/<名字>/.env + instances/<名字>/sing-box.json，compose 项目名 voiddeck-<名字>
# 每套有自己的端口、数据卷（登录状态彼此独立，可以登录不同账号）、主机名、硬件身份和上游代理配置。

INSTANCES_DIR="instances"
# 仅影响这些启动脚本，显式传入的 Docker 环境优先。
if [ -z "${DOCKER_CONTEXT:-}${DOCKER_HOST:-}" ] && [ -s .docker-context ]; then
  DOCKER_CONTEXT="$(head -n 1 .docker-context)"
  export DOCKER_CONTEXT
fi
# shellcheck source=lib-dirs.sh
. mac/lib-dirs.sh
. mac/lib-deploy.sh

fail() {
  echo; echo "✗ $*"
  if [ -n "${diagnose_on_error:-}" ]; then
    startup_diagnosis "$diagnose_on_error"
    echo "请核对上方提示，处理后重新启动。"
  fi
  [ -t 0 ] && { echo "按回车关闭"; read -r; }
  exit 1
}

instance_list() {
  echo default
  local d
  for d in "$INSTANCES_DIR"/*/; do [ -f "${d}.env" ] && basename "$d"; done 2>/dev/null
}

# 切换到某个实例：设置 INSTANCE / ENV_FILE / PROJECT
instance_use() {
  [[ "$1" =~ ^[a-z0-9][a-z0-9-]{0,19}$ ]] || return 1
  INSTANCE="$1"
  if [ "$INSTANCE" = default ]; then ENV_FILE=".env"; PROJECT="voiddeck"
  else ENV_FILE="$INSTANCES_DIR/$INSTANCE/.env"; PROJECT="voiddeck-$INSTANCE"; fi
  [ -f "$ENV_FILE" ] || { echo "找不到实例 $INSTANCE 的配置：$ENV_FILE"; return 1; }
}

is_colima() {
  [[ "${DOCKER_CONTEXT:-$(docker context show)}" == colima* ]]
}

use_config_volume() {
  case "${VOIDDECK_CONFIG_VOLUME:-auto}" in
    1) return 0 ;;
    0) return 1 ;;
    *) is_colima ;;
  esac
}

dc() {
  local files=(-f compose.yaml)
  [ ! -f compose.override.yaml ] || files+=(-f compose.override.yaml)
  if use_config_volume; then files+=(-f compose.volume.yaml); fi
  docker compose -p "$PROJECT" --env-file "$ENV_FILE" "${files[@]}" "$@"
}

# 通过 Docker 标准输入传送配置，虚拟机无需共享宿主机的仓库目录。
# 使用独立临时文件，校验通过后再替换，桌面容器只读挂载 DNS 文件。
sync_gateway() {
  local project="$1" config="$2" image=ghcr.io/sagernet/sing-box:latest
  [ -f "$config" ] || { echo "找不到 $config" >&2; return 1; }
  docker volume create "${project}_gateway" >/dev/null || return 1
  docker run --rm -i --network none --entrypoint sh -v "${project}_gateway:/cfg" "$image" -ec '
    umask 077
    cat > /cfg/config.new
    sing-box check -c /cfg/config.new
    mv /cfg/config.new /cfg/config.json
  ' < "$config" || return 1
  docker run --rm -i --network none --entrypoint sh -v "${project}_gateway:/cfg" "$image" -ec '
    cat > /cfg/resolv.new
    chmod 644 /cfg/resolv.new
    mv /cfg/resolv.new /cfg/resolv.conf
  ' < proxy/resolv.conf
}

prepare_gateway() {
  local config
  use_config_volume || return 0
  config="$(get_env SINGBOX_CONFIG)"
  sync_gateway "$PROJECT" "${config:-./proxy/sing-box.json}" || fail "网关配置同步失败"
}

port_of() { ( instance_use "$1" >/dev/null 2>&1 && p="$(get_env DESKTOP_PORT)" && echo "${p:-3080}" ); }

# 选择实例：参数里给了就用参数；只有一套时直接用；否则列出来让用户选。ALLOW_ALL=1 时多一个"全部"。
# 结果放在 PICKED（实例名或 all）
instance_pick() {
  local arg="${1:-}" names=() n i ans name
  if [ -n "$arg" ]; then PICKED="$arg"; return 0; fi
  for name in $(instance_list); do names+=("$name"); done
  n=${#names[@]}
  if [ "$n" -le 1 ]; then PICKED=default; return 0; fi
  echo
  echo "【选择实例】"
  for ((i = 0; i < n; i++)); do printf '  %d) %-14s http://127.0.0.1:%s\n' $((i + 1)) "${names[$i]}" "$(port_of "${names[$i]}")"; done
  [ "${ALLOW_ALL:-0}" = 1 ] && echo "  a) 全部"
  read -r -p "  请输入编号（直接回车选 1）：" ans
  ans="${ans:-1}"
  if [ "${ALLOW_ALL:-0}" = 1 ] && [[ "$ans" == [aA] ]]; then PICKED=all; return 0; fi
  if [[ "$ans" =~ ^[0-9]+$ ]] && [ "$ans" -ge 1 ] && [ "$ans" -le "$n" ]; then PICKED="${names[$((ans - 1))]}"; return 0; fi
  fail "无效的编号：$ans"
}

# ---------- 身份 ----------

# 像真实 Linux 电脑的主机名：常见英文名 + 常见后缀，例如 maya-desktop。不用 box-3f9a 这种一眼可识别的格式。
gen_hostname() {
  local names=(alex amy andrew anna ben beth brian carlos chris claire daniel david diana emily emma eric ethan
    grace hannah henry isaac jack james jason jen jenny jessica john jordan josh julia kate kevin kyle laura leo
    linda lucas luke maria mark matt maya megan michael mike nate nick nina noah olivia omar paul peter rachel
    ryan sam sara sean sophia steve tom tony tyler victor will zoe aaron adam alan amber angela ashley austin
    blake brandon caleb cameron chloe cody colin dan derek dylan elena eli evan felix frank gavin hailey ian
    ivan jake jared jeff joel kai karen leah lily logan mason max mia nathan owen quinn ray riley rob ruby
    scott seth simon tara theo tim tina wes xavier yuri zack)
  local suf=(desktop desktop desktop pc pc workstation linux debian dev home office tower)
  local n="${names[$((RANDOM % ${#names[@]}))]}"
  if [ $((RANDOM % 10)) -eq 0 ]; then printf '%s\n' "$n"
  else printf '%s-%s\n' "$n" "${suf[$((RANDOM % ${#suf[@]}))]}"; fi
}

# 旧版本 .env.example / compose 的固定默认值：碰到就当成没设置，重新生成
is_old_default_hostname() { case "$1" in ""|debian-desktop) return 0 ;; esac; return 1; }

# 确保当前实例有自己的主机名和数据卷名（只在缺失或还是旧默认值时生成，之后保持不变）
ensure_identity() {
  local h v
  h="$(get_env BOX_HOSTNAME)"
  if is_old_default_hostname "$h"; then
    h="$(gen_hostname)"; set_env BOX_HOSTNAME "$h"
    echo "  已为实例 $INSTANCE 生成主机名：$h"
  fi
  v="$(get_env DATA_VOLUME)"
  if [ -z "$v" ]; then
    if [ "$INSTANCE" = default ]; then
      v=voiddeck_config
    else
      v="voiddeck-${INSTANCE}_config"
    fi
    set_env DATA_VOLUME "$v"
  fi
}

# ---------- 新建实例 ----------

port_in_use() {
  local p="$1" i
  for i in $(instance_list); do [ "$(port_of "$i")" = "$p" ] && return 0; done
  listening "$p"
}

free_port() { local p=3100; while port_in_use "$p"; do p=$((p + 1)); done; echo "$p"; }

new_instance() {
  local name="$1" dir base_env base_sb port cur
  [[ "$name" =~ ^[a-z0-9][a-z0-9-]{0,19}$ ]] || fail "实例名只能用小写字母、数字和连字符，最多 20 个字符：$name"
  case "$name" in default|all) fail "default 和 all 是保留名，请换一个" ;; esac
  dir="$INSTANCES_DIR/$name"
  [ ! -e "$dir" ] || fail "实例 $name 已经存在：$dir"

  base_env=".env"; [ -f "$base_env" ] || base_env=".env.example"
  base_sb="proxy/sing-box.json"; [ -f "$base_sb" ] || base_sb="proxy/sing-box.json.example"
  local dest="$dir"
  mkdir -p "$INSTANCES_DIR" || fail "无法创建实例目录"
  dir="$(mktemp -d "$INSTANCES_DIR/.setup.XXXXXXXX")" || fail "无法创建临时实例"
  trap "rm -f '$dir/.env' '$dir/sing-box.json'; rmdir '$dir' 2>/dev/null || true" EXIT
  cp "$base_env" "$dir/.env" && cp "$base_sb" "$dir/sing-box.json" || fail "无法复制模板"
  chmod 600 "$dir/.env" "$dir/sing-box.json"

  ENV_FILE="$dir/.env"
  port="${VOIDDECK_PORT:-$(free_port)}"
  if [ -f .env ]; then
    set_env DESKTOP_PORT "$port"
    if [ -n "${VOIDDECK_SCALE:-}" ]; then set_env BOX_SCALE "$VOIDDECK_SCALE"; fi
  else
    init_defaults "$port"
  fi
  set_env BOX_HOSTNAME "$(gen_hostname)"
  set_env DATA_VOLUME "voiddeck-${name}_config"
  set_env SINGBOX_CONFIG "./$dest/sing-box.json"
  set_env DATA_DIR ""      # 数据放在这套自己的 Docker 数据卷里
  # 恢复出来的私有工作卷只属于原实例，不能由新实例继承。
  local work_key
  for work_key in CODE SKILLS DESKTOP DOWNLOADS; do
    if grep -q "^RESTORED_${work_key}_" "$ENV_FILE"; then
      set_env "RESTORED_${work_key}_VOLUME" ""
      set_env "RESTORED_${work_key}_EXTERNAL" false
    fi
  done

  local cur_host def
  cur_host="$(sed -nE '/"outbounds"/,/\}/ s/.*"server": "([^"]*)".*/\1/p' "$dir/sing-box.json" | head -n1)"
  cur="$(sed -nE 's/.*"server_port": ([0-9]+).*/\1/p' "$dir/sing-box.json" | head -n1)"
  def="${cur:-7890}"
  if [ -n "$cur_host" ] && [ "$cur_host" != host.docker.internal ]; then def="${cur_host}:${def}"; fi
  echo
  echo "【实例 $name 的上游代理】"
  echo "  这套桌面的全部流量会经这个代理出去。不同实例可以用不同的代理（不同的出口）。"
  ask_proxy "$dir/sing-box.json" "$def"
  mv "$dir" "$dest" || fail "无法保存实例配置"
  trap - EXIT
  dir="$dest"
  instance_use "$name" || fail "实例配置创建失败"

  echo
  echo "  已创建实例 ${name}：端口 ${port}，主机名 $(get_env BOX_HOSTNAME)，数据卷 $(get_env DATA_VOLUME)"
  echo "  提示：每多开一套，建议给 Docker 多分配 4–6 GB 内存，并按需调低 $dir/.env 里的 MEM_LIMIT。"
}

# ---------- 启动 ----------

# 使用与 net 容器相同的 host-gateway 解析，从当前引擎获取地址，不假设 Colima 网段。
colima_host_ipv4() {
  docker run --rm --network none --add-host host.docker.internal:host-gateway \
    --entrypoint awk ghcr.io/sagernet/sing-box:latest \
    '$2 == "host.docker.internal" && $1 ~ /^[0-9.]+$/ {print $1; exit}' /etc/hosts
}

# 只调整本机代理的单地址路由。新实例改用其他代理时移除继承的本机例外。
set_colima_proxy() {
  local file="$1" gateway="$2" server="$3" port="$4" tmp
  tmp="$(mktemp "$file.XXXXXXXX")" || return 1
  if jq -e --arg gateway "$gateway" --arg server "$server" --argjson port "$port" '
    (.outbounds[] | select(.tag == "upstream-proxy")) as $old
    | (.outbounds[] | select(.tag == "upstream-proxy")) |=
        (.server = $server | .server_port = $port)
    | ($gateway + "/32") as $route
    | (.inbounds[] | select(.type == "tun").route_exclude_address) |=
        (if $server == $gateway then
           ((. // []) - [$route] + [$route])
         elif $old.server == $gateway then ((. // []) - [$route])
         else . end)
  ' "$file" > "$tmp" && mv "$tmp" "$file"; then
    return 0
  fi
  rm -f "$tmp"
  return 1
}

# 询问上游代理，写进 <sing-box.json> 的出站和当前 $ENV_FILE 的 PROXY_URL（构建镜像时用）。
# 代理软件在这台 Mac 上只填端口；在局域网另一台电脑上填 IP:端口。填完从 Mac 这一侧试连一次。
# 用法：ask_proxy <sing-box.json> <回车时的默认值，例如 7890 或 192.168.1.10:7890>；结果说明放在 PROXY_SHOWN
ask_proxy() {
  local sb="$1" def="$2" ans yn host port test_host code gateway="" url
  if is_colima || [ "$(uname -s)" = Linux ]; then
    if is_colima; then command -v jq >/dev/null || fail "配置 Colima 代理需要 jq，请先安装 jq"; fi
    gateway="$(colima_host_ipv4)" || fail "无法读取 Docker 的宿主机地址，请检查 Docker 引擎"
    [[ "$gateway" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "Docker 未提供 IPv4 宿主机地址"
    if [[ "$def" == "$gateway:"* ]]; then def="${def#*:}"; fi
  fi
  echo "  代理软件装在本机：只填端口，例如 7890"
  echo "  代理在局域网另一台电脑上：填 IP:端口，例如 192.168.1.10:7890（那台电脑的代理要开启「允许局域网连接」）"
  while true; do
    if [ -n "${VOIDDECK_PROXY:-}" ]; then ans="$VOIDDECK_PROXY"
    else read -r -p "  请输入代理（直接回车用 ${def}）：" ans || fail "没有读到输入，请传入 --proxy 端口"; fi
    ans="${ans:-$def}"; ans="${ans// /}"; ans="${ans#*://}"; ans="${ans%/}"
    if [[ "$ans" =~ ^[0-9]{1,5}$ ]]; then
      host=host.docker.internal; port="$ans"
    elif [[ "$ans" =~ ^([A-Za-z0-9.-]+):([0-9]{1,5})$ ]]; then
      host="${BASH_REMATCH[1]}"; port="${BASH_REMATCH[2]}"
    else
      echo "  ✗ 格式不对：只填端口（7890），或者填 IP:端口（192.168.1.10:7890）"; continue
    fi
    if [ "$port" -lt 1 ] || [ "$port" -gt 65535 ]; then echo "  ✗ 端口要在 1 到 65535 之间"; continue; fi
    # 容器里的 127.0.0.1 是容器自己，宿主机代理通过 Docker 网关访问
    case "$host" in localhost|127.0.0.1) host=host.docker.internal ;; esac
    port=$((10#$port))
    test_host="$host"
    if [ "$host" = host.docker.internal ] || [ "$host" = "$gateway" ]; then
      test_host=127.0.0.1
      host="${gateway:-host.docker.internal}"
    fi
    printf '  正在测试代理...'
    for url in https://www.gstatic.com/generate_204 https://www.google.com/generate_204; do
      code="$(curl -s -o /dev/null -m 8 -w '%{http_code}' --noproxy '' --socks5-hostname "${test_host}:${port}" "$url" 2>/dev/null)"
      [ "$code" != 204 ] || break
    done
    if [ "$code" = 204 ]; then echo " 可以连通"; break; fi
    echo " 连不通"
    [ -z "${VOIDDECK_PROXY:-}" ] || fail "代理测试失败，请检查 SOCKS5 端口、网络和代理服务后重试。"
    read -r -p "  请确认代理软件开着、端口没填错。直接回车重新填写，输入 y 仍然使用这个地址：" yn || fail "没有读到输入，请双击 mac/start.command 运行"
    case "$yn" in [yY]*) break ;; esac
  done
  if is_colima; then
    set_colima_proxy "$sb" "$gateway" "$host" "$port" || fail "写入 Colima 代理配置失败"
  else
    # 两端 sed 的 -i 参数不同。写同目录临时文件后再替换。
    local scratch
    scratch="$(mktemp "$sb.XXXXXXXX")" || fail "无法创建临时文件"
    sed -E '/"outbounds"/,/\}/ {
      s/"server": "[^"]*"/"server": "'"$host"'"/
      s/"server_port": [0-9]+/"server_port": '"$port"'/
    }' "$sb" > "$scratch" && mv "$scratch" "$sb" || fail "写入代理失败"
  fi
  local build_url="http://${host}:${VOIDDECK_BUILD_PROXY:-$port}"
  [ "${VOIDDECK_BUILD_PROXY:-}" != direct ] || build_url=""
  set_env PROXY_URL "$build_url" || fail "写入构建代理失败"
  if [ "$test_host" = 127.0.0.1 ]; then PROXY_SHOWN="本机端口 ${port}"; else PROXY_SHOWN="${host}:${port}"; fi
}

# 首次克隆仓库时：从模板生成默认实例的配置，并询问上游代理
first_run_default() {
  # A lost proxy on an existing desktop is not a first install.
  if [ -f .env ] && [ ! -f proxy/sing-box.json ]; then
    local existing
    [ ! -L proxy/sing-box.json ] || fail "代理路径为链接，请核对原配置。"
    existing="$(docker ps -aq --filter label=com.docker.compose.project=voiddeck)" || fail "无法核对原桌面。"
    if [ -n "$existing" ] || grep -Eq "^BOX_HOSTNAME=.+" .env || docker volume inspect voiddeck_config >/dev/null 2>&1; then
      echo "未找到默认代理文件，保留原配置。可使用 Repair 检查。"
      return 0
    fi
  fi
  if [ ! -f .env ] && [ -f .env.example ]; then
    cp .env.example .env && chmod 600 .env || fail "无法创建 .env"
    init_defaults 3080
  fi
  if [ ! -f proxy/sing-box.json ] && [ -f proxy/sing-box.json.example ]; then
    # 先写到临时文件，填完才放到位：中途关掉窗口的话，下次还会重新询问
    local tmp; tmp="$(mktemp proxy/.setup.XXXXXXXX)" || fail "无法写入代理目录"
    trap "rm -f '$tmp'" EXIT
    cp proxy/sing-box.json.example "$tmp" || fail "无法复制代理模板"
    echo
    echo "【首次配置：上游代理】"
    echo "  默认使用 HTTP 与 SOCKS5 混合端口。构建代理可用 --build-proxy 单独指定。"
    ask_proxy "$tmp" 7890
    chmod 600 "$tmp"
    mv "$tmp" proxy/sing-box.json || fail "无法保存代理配置"
    trap - EXIT
    echo "  已写入上游代理：${PROXY_SHOWN}"
  fi
}

# Docker 虚拟机里有 DMI 硬件信息时，启用伪造覆盖层（对所有实例生效）
apply_dmi_override() {
  local img
  img="$(get_env DESKTOP_IMAGE)"; img="${img:-voiddeck-desktop:latest}"
  if [ -e compose.override.yaml ] && ! cmp -s compose.dmi.yaml compose.override.yaml; then
    echo "已保留自定义 compose.override.yaml，请自行确认 DMI 挂载。"
    return 0
  fi
  if docker run --rm --network none --entrypoint test "$img" -d /sys/devices/virtual/dmi/id; then
    cp compose.dmi.yaml compose.override.yaml || fail "无法生成 DMI 配置"
  elif [ "$?" -ne 1 ]; then
    fail "无法检查桌面镜像的 DMI 目录"
  elif cmp -s compose.dmi.yaml compose.override.yaml; then
    rm -f compose.override.yaml
  fi
}

# 用独立窗口打开桌面（NO_BROWSER=1 时不打开）
open_desktop() {
  [ "${NO_BROWSER:-0}" = 1 ] && return 0
  if [ "$(uname -s)" = Linux ]; then
    if [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && command -v xdg-open >/dev/null; then
      xdg-open "http://127.0.0.1:$1" >/dev/null 2>&1 &
    fi
  elif [ -d "/Applications/Google Chrome.app" ]; then open -na "Google Chrome" --args "--app=http://127.0.0.1:$1"
  else open "http://127.0.0.1:$1"; fi
}

desktop_ready() {
  curl --noproxy '*' -fsS -m 3 "http://127.0.0.1:$1/" 2>/dev/null | grep -Fq '/*dpr*/'
}

startup_diagnosis() {
  [ -t 0 ] && [ -t 1 ] && [ "${VOIDDECK_AUTO_DIAGNOSE:-1}" != 0 ] || return 0
  [ ! -e .auto-diagnose-disabled ] && [ -f tools/startup_diagnosis.py ] && command -v python3 >/dev/null || return 0
  python3 -B -u tools/startup_diagnosis.py start "$1" || echo "已跳过启动诊断，可稍后运行 Repair。"
}

startup_update() {
  # The desktop must already be usable, including when re-opening a running instance.
  [ -t 0 ] && [ -t 1 ] && [ "${VOIDDECK_AUTO_CHECK:-1}" != 0 ] || return 0
  [ ! -e .auto-check-disabled ] && command -v python3 >/dev/null || return 0
  python3 -B -u tools/maintenance.py startup-update "$1" ||
    echo "更新操作未完成，请查看上方提示，必要时运行 bash voiddeck doctor $1。"
}

start_instance() {
  local port img t0 told diagnose_on_error="$1"
  instance_use "$1" || fail "没有这个实例：$1"
  port="$(get_env DESKTOP_PORT)"; port="${port:-3080}"
  [[ "$port" =~ ^[1-9][0-9]{0,4}$ ]] && [ "$port" -le 65535 ] || fail "DESKTOP_PORT 必须为 1 到 65535 的整数"
  echo
  echo "======== 实例 $INSTANCE ========"
  # 容器常驻后台：已经在运行就直接打开窗口
  if dc ps --status running --services 2>/dev/null | grep -qx desktop && desktop_ready "$port"; then
    echo "实例 $INSTANCE 已在运行，正在打开桌面..."
    open_desktop "$port"
    echo "桌面地址 http://127.0.0.1:$port"
    startup_diagnosis "$INSTANCE"
    startup_update "$INSTANCE"
    return 0
  fi
  if listening "$port" && ! dc ps --status running --services 2>/dev/null | grep -qx net; then
    fail "本机端口 $port 已被其他程序占用，请调整 $ENV_FILE 的 DESKTOP_PORT。"
  fi
  local proxy_file
  proxy_file="$(get_env SINGBOX_CONFIG)"
  [ -f "${proxy_file:-proxy/sing-box.json}" ] || fail "代理文件缺失，已保留现有配置。请运行 Repair。"
  setup_dirs
  ensure_identity
  probe_engine
  check_config
  # 先用已有镜像打开桌面，更新检查在桌面就绪后运行。
  img="$(get_env DESKTOP_IMAGE)"; img="${img:-voiddeck-desktop:latest}"
  if ! docker image inspect "$img" >/dev/null 2>&1; then
    echo "第一次运行要下载并构建桌面镜像（约 6 GB），通常需要 10–30 分钟，请不要关闭这个窗口。"
    dc build || fail "构建失败。检查镜像源和构建代理。Linux 本机代理须允许 Docker 网桥访问。可用 bash voiddeck proxy $INSTANCE 重新设置。"
  fi
  apply_dmi_override
  docker volume create "$(get_env DATA_VOLUME)" >/dev/null || fail "无法创建实例数据卷"
  prepare_gateway
  dc up -d --no-build || fail "启动失败，请根据上面的报错排查，或附上这段输出到项目 Issue 反馈"
  echo "等待桌面就绪..."
  t0=$SECONDS; told=0
  while [ $((SECONDS - t0)) -lt 300 ]; do
    desktop_ready "$port" && break
    sleep 2
    if [ "$told" = 0 ] && [ $((SECONDS - t0)) -gt 30 ]; then
      echo "（新数据卷第一次启动时，要在桌面里装好 Claude Code，网络慢时需要几分钟）"; told=1
    fi
  done
  desktop_ready "$port" || fail "桌面未就绪，请运行 bash voiddeck logs $INSTANCE"
  open_desktop "$port"
  echo "实例 $INSTANCE 已启动：http://127.0.0.1:$port"
  startup_diagnosis "$INSTANCE"
  startup_update "$INSTANCE"
  echo "首次使用请先在桌面内打开 Chrome 或 Chromium，等待扩展下载。运行 bash voiddeck doctor $INSTANCE 检查应用与网络。"
}
