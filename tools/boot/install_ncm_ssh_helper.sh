#!/bin/bash -p
# SPDX-License-Identifier: MIT
set -euo pipefail
export LC_ALL=C PATH=/usr/bin:/bin
umask 077

if [[ $EUID != 0 || ! ${SUDO_USER:-} =~ ^[a-z_][a-z0-9_-]*$ || $SUDO_USER == root ]]; then
    echo 'Run this once via sudo from the account that runs OpenCode.' >&2
    exit 2
fi

src=$(dirname -- "${BASH_SOURCE[0]}")/watch_ncm_ssh.sh
helper=/usr/local/bin/kontikios-watch-ncm
policy=/etc/sudoers.d/kontikios-ncm
for target in "$helper" "$policy"; do
    [[ ! -e $target && ! -L $target ]] || { echo "STOP: $target already exists" >&2; exit 1; }
done
bash -n "$src"
visudo -c >/dev/null
rule=$(mktemp /etc/sudoers.d/.kontikios-ncm.XXXXXX)
trap 'rm -f -- "$rule"' EXIT
printf '%s ALL=(root) NOPASSWD: NOSETENV: %s 3-3 --fastboot-quirk\n' "$SUDO_USER" "$helper" > "$rule"
chmod 0440 "$rule"
visudo -csf "$rule"
install -o root -g root -m 0755 -T -- "$src" "$helper"
if ! ln -T -- "$rule" "$policy"; then
    rm -f -- "$helper"
    exit 1
fi
if ! checked=$(visudo -c) || ! grep -Fxq "$policy: parsed OK" <<< "$checked"; then
    rm -f -- "$policy" "$helper"
    echo 'STOP: the new sudoers rule was not loaded; installation rolled back' >&2
    exit 1
fi
echo "Installed: sudo -n $helper 3-3 --fastboot-quirk"
