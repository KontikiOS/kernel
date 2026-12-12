# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

import base64
import unittest

from build_ssh_initramfs import ED25519_HEADER, authorized_key


class SshInitramfsTest(unittest.TestCase):
    def test_exactly_one_ed25519_key(self):
        key = b'ssh-ed25519 ' + base64.b64encode(ED25519_HEADER + bytes(range(32)))
        self.assertEqual(authorized_key(key + b' comment\n'),
                         b'no-agent-forwarding,no-port-forwarding,no-X11-forwarding ' + key + b'\n')
        for invalid in (b'', key + b'\n' + key, b'ssh-ed25519 AAAA', b'command="sh" ' + key):
            with self.subTest(key=invalid), self.assertRaises(ValueError):
                authorized_key(invalid)
