#!/bin/bash
# macOS 与 Linux 的部署检查。所有命令使用同一个引擎上下文。
valid_port() { [[ "$1" =~ ^[1-9][0-9]{0,4}$ ]] && [ "$1" -le 65535 ]; }

validate_options() {
  case "${VOIDDECK_SCALE:-}" in ''|1|2) ;; *) fail "缩放 --scale 只能填 1 或 2" ;; esac
  [ -z "${VOIDDECK_PORT:-}" ] || valid_port "$VOIDDECK_PORT" || fail "--port 应在 1 到 65535 之间"
  case "${VOIDDECK_BUILD_PROXY:-}" in ''|direct) ;; *) valid_port "$VOIDDECK_BUILD_PROXY" || fail "--build-proxy 需要端口号或 direct" ;; esac
  if [ -n "${VOIDDECK_PROXY:-}" ]; then
    [[ "$VOIDDECK_PROXY" =~ ^([a-zA-Z0-9.-]+:)?[0-9]{1,5}$ ]] && valid_port "${VOIDDECK_PROXY##*:}" ||
      fail "--proxy 请输入端口号或主机:端口，不要包含密码或协议"
  fi
}

# 不切换全局 Docker 上下文。只在首次安装且默认引擎不可用时查找本机引擎。
find_local_engine() {
  local ctx found=""
  [ ! -e .env ] && [ -z "${DOCKER_CONTEXT:-}${DOCKER_HOST:-}" ] && [ "$(docker context show)" = default ] || return 1
  for ctx in $(docker context ls --format '{{.Name}}' | grep -E '^(colima(-[a-zA-Z0-9_.-]+)?|desktop-linux)$'); do
    case "$(docker context inspect "$ctx" --format '{{.Endpoints.docker.Host}}')" in unix://*) ;; *) continue ;; esac
    docker --context "$ctx" info >/dev/null 2>&1 || continue
    [ -z "$found" ] || fail "发现多个本机引擎，请用 DOCKER_CONTEXT 指定其中一个。"
    found="$ctx"
  done
  [ -n "$found" ] || return 1
  export DOCKER_CONTEXT="$found"
  printf '%s\n' "$found" > .docker-context || fail "无法保存引擎设置，请将文件解压到可写目录"
  echo "使用本机 Docker 上下文 $found"
}

ensure_docker() {
  validate_options
  command -v docker >/dev/null || fail "未安装 Docker。请安装 Docker Desktop 或 Linux Docker Engine 和 Compose 插件。"
  command -v curl >/dev/null || fail "缺少 curl，请安装后再运行。"
  docker compose version >/dev/null 2>&1 || fail "找不到 docker compose，请安装 Compose 插件。"
  if ! docker info >/dev/null 2>&1 && ! find_local_engine; then
    if [ "$(uname -s)" = Darwin ] && [ -z "${DOCKER_HOST:-}${DOCKER_CONTEXT:-}" ] && [ -d /Applications/Docker.app ]; then
      echo "正在启动 Docker Desktop..."
      open -a Docker
      local i
      for i in $(seq 1 60); do docker info >/dev/null 2>&1 && break; sleep 2; done
    fi
  fi
  local platform
  platform="$(docker info --format '{{.OSType}}/{{.Architecture}}' 2>/dev/null)" ||
    fail "Docker 不可用。请先启动引擎并检查 docker info、docker context ls 和当前用户权限。"
  case "$platform" in
    linux/amd64|linux/x86_64|linux/arm64|linux/aarch64) echo "Docker 已连接  $platform" ;;
    *) fail "需要 amd64 或 arm64 Linux 容器，当前为 $platform" ;;
  esac
}

probe_engine() {
  local resources
  resources="$(docker info --format '{{.NCPU}}/{{.MemTotal}}' 2>/dev/null)"
  echo "检查网关镜像和 TUN 设备..."
  docker run --rm -i --network none --device /dev/net/tun --cap-add NET_ADMIN \
    --entrypoint sh ghcr.io/sagernet/sing-box:latest -s -- engine "${resources:-unknown}" < tools/diagnose.sh ||
    fail "无法启动网关探测容器，请检查 ghcr.io 镜像拉取、/dev/net/tun 和 NET_ADMIN 权限。"
}

check_config() {
  local sb
  sb="$(get_env SINGBOX_CONFIG)"
  sb="${sb:-proxy/sing-box.json}"
  [ -f "$sb" ] || fail "缺少 ${sb}，请重新运行启动向导。"
  dc config --quiet || fail "Compose 配置不兼容，请检查 $ENV_FILE 及 Compose 版本。"
  docker run --rm -i --network none ghcr.io/sagernet/sing-box:latest check -c stdin < "$sb" ||
    fail "代理配置校验失败，请检查 $sb"
}

listening() {
  if command -v lsof >/dev/null; then
    lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1
  elif command -v ss >/dev/null; then
    ss -H -ltn "sport = :$1" | grep -q .
  else
    (: >/dev/tcp/127.0.0.1/"$1") >/dev/null 2>&1
  fi
}

# 只在创建配置时选择端口和缩放。保留手工设置的已有实例。
init_defaults() {
  local port="$1" scale=2
  [ "$(uname -s)" != Linux ] || scale=1
  port="${VOIDDECK_PORT:-$port}"
  if listening "$port"; then
    [ -z "${VOIDDECK_PORT:-}" ] || fail "端口 $port 已占用"
    port="$(free_port)"
    echo "默认端口已占用，改用 $port"
  fi
  set_env DESKTOP_PORT "$port" && set_env BOX_SCALE "${VOIDDECK_SCALE:-$scale}" || fail "无法保存 $ENV_FILE"
}
