#!/usr/bin/env bash
# Fetch the pinned, self-contained shell entirely before executing it.
# The final invocation must stay below the complete function for curl | bash.
evuios_bootstrap() (
    set -euo pipefail
    umask 077
    if [ "$(id -u)" != 0 ] || [ "$(uname -s)" != Linux ] || [ "$(uname -m)" != x86_64 ] ||
        [ ! -d /usr/tesla/UI/assets/web-apps ] || ! grep -q AuthenticAMD /proc/cpuinfo; then
        echo '请在 AMD 车机的 root shell 执行此命令。' >&2
        exit 1
    fi
    for cmd in bash curl sha256sum mktemp; do
        command -v "$cmd" >/dev/null || { echo "缺少 $cmd" >&2; exit 1; }
    done
    work="$(mktemp -d /run/evui-setup.XXXXXXXX)"
    trap 'rm -rf -- "$work"' EXIT
    expected="@DIGEST@"
    local_copy=/opt/games/usr/evuios/evuios.sh
    if [ -f "$local_copy" ] && [ "$(sha256sum "$local_copy" | cut -d' ' -f1)" = "$expected" ]; then
        cp "$local_copy" "$work/evuios.sh"
    else
        curl -q -fsS --proto '=https' --connect-timeout 15 --max-time 120 --retry 2 \
            -o "$work/evuios.sh" https://dl.evui.cn/system/releases/@VERSION@/evuios.sh
    fi
    if [ "$(sha256sum "$work/evuios.sh" | cut -d' ' -f1)" != "$expected" ]; then
        echo '安装脚本校验失败，未执行。' >&2
        exit 1
    fi
    bash "$work/evuios.sh" "$@" </dev/null
)
evuios_bootstrap "$@"
