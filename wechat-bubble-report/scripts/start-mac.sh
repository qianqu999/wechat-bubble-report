#!/bin/bash
# Run with /bin/bash. Does not require chmod, Xcode, Homebrew or sudo.
set -eu
set -o pipefail
umask 077
here="$(cd -P "$(dirname "$0")" && pwd)"
fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ "$(/usr/bin/uname -s)" == Darwin ]] || fail '此入口只适用于 macOS。'
if [[ $# == 0 ]]; then set -- setup; fi
os_version="$(/usr/bin/sw_vers -productVersion)"
[[ "${os_version%%.*}" -ge 14 ]] || fail '本版自动配置支持 macOS 14 及以上。'
cpu="$(/usr/bin/uname -m)"
case "$cpu" in
  arm64)
    arch=aarch64
    digest=d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8
    binary=a0aa36c828963a644da9922a8a6a18c790c50f8bf7dc2a603f8a7c5327e92ac8 ;;
  x86_64)
    arch=x86_64
    digest=f42a1c210e73a27dcbecb5bafc0ef6733b5d9f2606c73fc714ecef3e3428cfc0
    binary=e980a76cc6ff378df352d8911870f8f143a7e09f3a2217f9f70de1d8b9d08de3 ;;
  *) fail '需要 Apple Silicon 或 Intel 64 位 Mac。' ;;
esac
root="${WBR_HOME:-$HOME/Library/Application Support/WechatBubbleReport}"
[[ "$root" = /* ]] || fail '请给 WBR_HOME 指定绝对路径。'
/bin/mkdir -p "$root"
export WBR_HOME="$(cd -P "$root" && pwd)"
case "$WBR_HOME/" in "${here%/*}/"*) fail '请将运行环境放在技能目录外。' ;; esac
base="$WBR_HOME/cpython-3.13.18-20261215-$arch"
private="$base/python/bin/python3.13"
hash_file() {
    local output
    output="$(/usr/bin/shasum -a 256 "$1")" || return 1
    [[ "${output%% *}" == "$2" ]]
}
usable() {
    [[ "$1" = /* && -x "$1" && "$1" != /usr/bin/* && "${1%/*}" != "$PWD" ]] || return 1
    "$1" -I -S -B -c 'import sys,platform,sysconfig,venv,ensurepip,ssl
assert sys.implementation.name=="cpython" and (3,12)<=sys.version_info[:2]<=(3,14)
assert not sysconfig.get_config_var("Py_GIL_DISABLED") and platform.machine()==sys.argv[1]' "$cpu" >/dev/null 2>&1
}
use_private() {
    hash_file "$private" "$binary" || fail '专用解释器校验失败。请换用新的私有运行目录。'
    usable "$private" || fail '专用解释器无法运行。请核对芯片架构和本机运行权限。'
    py="$private"
}
py=''
if [[ -f "$private" ]]; then
    use_private
elif [[ "${WBR_PYTHON:-}" != portable ]]; then
    for version in python3.13 python3.14 python3.12 python3; do
        for candidate in "/opt/homebrew/bin/$version" "/usr/local/bin/$version" "$(type -P "$version" || true)"; do
            if usable "$candidate"; then py="$candidate"; break 2; fi
        done
    done
fi
if [[ -z "$py" ]]; then
    [[ "${WBR_OFFLINE:-0}" != 1 ]] || fail '离线模式没有找到兼容的 Python。'
    [[ ! -e "$base" ]] || fail '解释器目录不完整，请指定新的 WBR_HOME。'
    stage="$(/usr/bin/mktemp -d "$WBR_HOME/.python-XXXXXXXX")"
    archive="$stage/interpreter.tar.gz"
    trap '/bin/rm -f "$archive"; /bin/rmdir "$stage" 2>/dev/null || true' EXIT
    asset="cpython-3.13.18%2B20261215-$arch-apple-darwin-install_only_stripped.tar.gz"
    printf '正在为 %s 安装独立 Python，保留系统环境。\n' "$cpu"
    /usr/bin/curl -q -fsSL --proto '=https' --proto-redir '=https' --retry 3 --connect-timeout 20 --max-time 300 \
        -o "$archive" "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/$asset" ||
        fail '专用 Python 下载失败，请检查联网权限并重试。'
    hash_file "$archive" "$digest" || fail '安装包校验失败，已停止。'
    /usr/bin/tar -xzf "$archive" -C "$stage"
    /bin/rm -f "$archive"
    hash_file "$stage/python/bin/python3.13" "$binary" || fail '解释器校验失败，已停止。'
    if /bin/mkdir "$base" 2>/dev/null; then
        /bin/mv "$stage/python" "$base/python"
        /bin/rmdir "$stage"
        trap - EXIT
    else
        fail '另一个进程正在安装或目标目录已被占用，请稍后重试。'
    fi
    use_private
fi
exec "$py" -I -B -X utf8 "$here/report.py" "$@"
