#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

"""Build a private, key-only SSH initramfs from verified Trixie ARM64 packages."""

import argparse
import base64
import os
from pathlib import Path
import stat

from build_ram_probe import BUSYBOX, checked, initramfs


ED25519_HEADER = b'\0\0\0\x0bssh-ed25519\0\0\0 '


def authorized_key(public_key):
    line = public_key.strip()
    fields = line.split()
    if b'\n' in line or b'\r' in line or len(fields) < 2 or fields[0] != b'ssh-ed25519':
        raise ValueError('expected one OpenSSH Ed25519 public key')
    blob = base64.b64decode(fields[1], validate=True)
    if len(blob) != len(ED25519_HEADER) + 32 or not blob.startswith(ED25519_HEADER):
        raise ValueError('invalid Ed25519 public key blob')
    return b'no-agent-forwarding,no-port-forwarding,no-X11-forwarding ssh-ed25519 ' + fields[1] + b'\n'


def build(root, public_key, host_key):
    if stat.S_IMODE(host_key.stat().st_mode) & 0o077:
        raise ValueError('private host key must not be accessible to group or other')
    key = host_key.read_bytes()
    if len(key) != 83 or not key.startswith(ED25519_HEADER[:-1] + b'@'):
        raise ValueError('expected a Dropbear Ed25519 private host key')
    busybox = checked(root / 'usr/bin/busybox', BUSYBOX, 4 << 20)
    tools = Path(__file__).parent
    extra = [(name, stat.S_IFDIR | mode) for name, mode in (
        ('etc', 0o755), ('etc/dropbear', 0o700), ('root', 0o700), ('root/.ssh', 0o700),
        ('run', 0o755), ('tmp', 0o1777), ('usr', 0o755), ('usr/sbin', 0o755),
        ('usr/lib', 0o755), ('usr/lib/aarch64-linux-gnu', 0o755),
    )]
    extra += [('lib', stat.S_IFLNK | 0o777, b'usr/lib')]
    extra += [(name, stat.S_IFREG | mode, data) for name, mode, data in (
        ('etc/passwd', 0o644, b'root:!:0:0:root:/root:/bin/sh\n'),
        ('etc/group', 0o644, b'root:x:0:\n'),
        ('etc/shells', 0o644, b'/bin/sh\n'),
        ('root/.ssh/authorized_keys', 0o600, authorized_key(public_key.read_bytes())),
        ('etc/dropbear/host_key', 0o600, key),
        ('bin/start-ssh', 0o755, (tools / 'start-ssh.sh').read_bytes()),
        ('bin/reboot-android', 0o755, (tools / 'reboot-android.sh').read_bytes()),
        ('usr/sbin/dropbear', 0o755, (root / 'usr/sbin/dropbear').read_bytes()),
        ('usr/lib/sftp-server', 0o755, (root / 'usr/lib/openssh/sftp-server').read_bytes()),
        ('usr/lib/ld-linux-aarch64.so.1', 0o755, (root / 'usr/lib/ld-linux-aarch64.so.1').read_bytes()),
    )]
    for soname in ('libc.so.6', 'libcrypt.so.1', 'libgcc_s.so.1', 'libgmp.so.10',
                   'libtomcrypt.so.1', 'libtommath.so.1', 'libz.so.1'):
        path = f'usr/lib/aarch64-linux-gnu/{soname}'
        extra.append((path, stat.S_IFREG | 0o755, (root / path).read_bytes()))
    return initramfs((tools / 'ram-init.sh').read_bytes(), busybox, extra)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('debian_root', type=Path)
    p.add_argument('public_key', type=Path)
    p.add_argument('host_key', type=Path)
    p.add_argument('output', type=Path, help='new private output archive')
    args = p.parse_args()
    try:
        data = build(args.debian_root, args.public_key, args.host_key)
        with os.fdopen(os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'wb') as f:
            f.write(data)
    except (OSError, ValueError) as e:
        p.exit(1, f'Build failed: {e}\n')


if __name__ == '__main__':
    main()
