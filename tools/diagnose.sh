#!/bin/sh
# Both launchers stream this file into the selected container. No image rebuild required.
engine() {
    test -c /dev/net/tun && command -v ip >/dev/null || return 1
    # The container filesystem reflects Docker storage, not free space on the Mac.
    available=$(df -Pk / 2>/dev/null | awk 'END {print $4}')
    awk -v resources="$1" -v disk="$available" 'BEGIN {
        split(resources, r, "/")
        if (r[1] > 0 && r[2] > 0) {
            printf "Docker 可用上限  %d CPU，%.1f GB 内存\n", r[1], r[2]/1e9
            if (r[2] < 8e9) print "提示  单套建议给 Docker 分配约 8 GB 内存。多开时每套再预留 4–6 GB。"
        } else print "提示  未能读取 Docker 资源上限。"
        if (disk ~ /^[0-9]+$/) {
            printf "Docker 根文件系统剩余约 %.1f GB\n", disk*1024/1e9
            if (disk*1024 < 15e9) print "提示  首次构建建议预留 15 GB 磁盘空间，请同时检查宿主机剩余空间。"
        } else print "提示  未能读取 Docker 磁盘空间。"
    }'
}

desktop() {
    printf '桌面环境  %s  %s\n' "${LANG:-未知语言}" "${TZ:-未知时区}"
    if [ "$(dpkg-query -W -f='${Status}' claude-desktop 2>/dev/null)" = 'install ok installed' ]; then
        echo "Claude Desktop 已安装"
    else
        echo "提示  未检测到 Claude Desktop 软件包，请检查镜像构建日志。"
    fi
    if [ -x /config/.local/bin/claude ]; then
        echo "Claude Code 已安装"
    else
        echo "提示  Claude Code 尚未就绪。联网恢复后可运行桌面上的 Update Claude。"
    fi
    if command -v google-chrome-stable >/dev/null; then
        browser=google-chrome
    elif command -v chromium >/dev/null; then
        browser=chromium
    else
        browser=
        echo "提示  未检测到 Chrome 或 Chromium，请检查桌面镜像。"
    fi
    if [ -n "$browser" ]; then
        ext=fcoeoabgfenejglbffodgkkbkcdhcgfn
        found=no
        for manifest in /config/.config/"$browser"/*/Extensions/"$ext"/*/manifest.json; do
            if [ -s "$manifest" ]; then found=yes; break; fi
        done
        if [ "$found" = yes ]; then
            echo "$browser 已检测到 Claude 扩展文件，启用状态请在浏览器内确认。"
        else
            echo "提示  请在桌面内打开 $browser，等待 Claude 扩展下载，再查看 chrome://extensions。"
        fi
    fi
    if [ ! -d /sys/class/net/tun0 ]; then
        echo "网关 tun0 未就绪，请检查 net 服务日志。" >&2
        return 1
    fi
    for host in www.gstatic.com www.google.com; do
        code=$(curl -q -s --noproxy '*' --connect-timeout 5 -m 10 -o /dev/null -w '%{http_code}' "https://$host/generate_204")
        rc=$?
        if [ "$rc" = 0 ] && [ "$code" = 204 ]; then
            echo "桌面联网正常  $host 返回 HTTP 204"
            return 0
        fi
        case "$rc" in
            0) reason="预期 HTTP 204，实际为 $code" ;;
            6) reason="域名解析失败，请检查网关 DNS" ;;
            28) reason="连接超时" ;;
            *) reason="curl 错误码 $rc" ;;
        esac
        echo "提示  $host 检查未通过，$reason"
    done
    return 1
}

case "$1" in
    engine) engine "$2" ;;
    desktop) desktop ;;
    *) exit 2 ;;
esac
exit $?
