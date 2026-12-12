#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

# Test Dropbear, PTY, SFTP and reboot via a QEMU-only virtio network.
# This deliberately does not emulate or test the reader's USB gadget.
set -euo pipefail
umask 077
export LC_ALL=C
if [[ $# != 5 ]]; then
    echo "Usage: $0 VIRT_IMAGE CLIENT_KEY HOST_PUBLIC_KEY HOST_PORT NEW_OUTPUT_DIR" >&2
    exit 2
fi

image=$(realpath -e "$1")
client=$(realpath -e "$2")
host_pub=$(realpath -e "$3")
port=$4
[[ $port =~ ^[0-9]{4,5}$ ]] && (( 10#$port >= 1024 && 10#$port <= 65535 ))
mkdir "$5"
cd "$5"
read -r type key _ < "$host_pub"
[[ $type == ssh-ed25519 && -n $key ]]
printf '[127.0.0.1]:%s %s %s\n' "$port" "$type" "$key" > known_hosts

cat > qemu-init <<'EOF'
#!/bin/busybox sh
set -e
b=/bin/busybox
( "$b" sleep 100; "$b" reboot -nf ) &
"$b" mount -t proc proc /proc
"$b" mount -t sysfs sysfs /sys
"$b" ifconfig eth0 192.168.249.2 netmask 255.255.255.252 up
/bin/start-ssh
wait
EOF
chmod 755 qemu-init
printf 'qemu-init\n' | cpio -o -H newc --owner=0:0 --quiet > virt.cpio

timeout -k 2s 115s "${QEMU:-qemu-system-aarch64}" -machine virt,gic-version=3 \
    -cpu cortex-a53 -m 256M -nodefaults -display none -monitor none -no-reboot \
    -serial file:serial.log -kernel "$image" -initrd virt.cpio \
    -append 'console=ttyAMA0 rdinit=/qemu-init panic=10' \
    -netdev "user,id=n,net=192.168.249.0/24,host=192.168.249.1,hostfwd=tcp:127.0.0.1:$port-192.168.249.2:22" \
    -device virtio-net-device,netdev=n > qemu.log 2>&1 &
vm=$!
trap 'kill "$vm" 2>/dev/null || :; wait "$vm" 2>/dev/null || :' EXIT

opts=(-F /dev/null -o "Port=$port" -o BatchMode=yes -o IdentitiesOnly=yes
      -o IdentityAgent=none -o UserKnownHostsFile="$PWD/known_hosts"
      -o GlobalKnownHostsFile=/dev/null -o StrictHostKeyChecking=yes -o ConnectTimeout=5)
remote=root@127.0.0.1
deadline=$((SECONDS+50))
until timeout 8s ssh "${opts[@]}" -i "$client" "$remote" 'id -u; uname -m' > command.log 2>ssh.log; do
    if (( SECONDS >= deadline )) || ! kill -0 "$vm" 2>/dev/null; then
        cat qemu.log ssh.log >&2
        tail -20 serial.log >&2
        exit 1
    fi
    sleep 1
done
[[ $(cat command.log) == $'0\naarch64' ]]
ssh-keygen -q -t ed25519 -N '' -f unauthorized
rc=0
timeout 5s ssh "${opts[@]}" -i unauthorized "$remote" true > auth.log 2>&1 || rc=$?
[[ $rc == 255 ]]
grep -Fq 'Permission denied (publickey)' auth.log
# Keep the input pipe open until the shell reports its tty; immediate EOF can
# close the master before Dropbear's child has attached to the slave.
coproc PTY_SSH { timeout 12s ssh -tt "${opts[@]}" -i "$client" "$remote"; }
pty_pid=$PTY_SSH_PID pty_in=${PTY_SSH[1]} pty_out=${PTY_SSH[0]}
printf 'tty\n' >&"$pty_in"
found=
while IFS= read -r -t 8 -u "$pty_out" line; do
    printf '%s\n' "$line" >> pty.log
    if [[ ${line%$'\r'} =~ ^/dev/pts/[0-9]+$ ]]; then
        found=$line
        break
    fi
done
[[ -n $found ]]
printf 'exit\n' >&"$pty_in"
while IFS= read -r -t 3 -u "$pty_out" line 2>/dev/null; do printf '%s\n' "$line" >> pty.log; done
wait "$pty_pid"

head -c 65536 /dev/urandom > upload
timeout 10s scp "${opts[@]}" -i "$client" upload "$remote:/tmp/konos-upload"
timeout 10s scp "${opts[@]}" -i "$client" "$remote:/tmp/konos-upload" download
cmp upload download

# The socket may close before the reboot command returns an SSH status.
rc=0
timeout 10s ssh "${opts[@]}" -i "$client" "$remote" 'reboot-android' || rc=$?
[[ $rc == 0 || $rc == 255 ]]
if ! timeout 10s tail --pid="$vm" -f /dev/null; then
    tail -20 serial.log >&2
    exit 1
fi
wait "$vm"
trap - EXIT
tr -d '\r' < serial.log | grep -Fx 'reboot: Restarting system'
echo 'QEMU: key-only SSH, PTY, two-way SFTP and requested reset passed'
