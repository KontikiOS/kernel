/* SPDX-License-Identifier: MIT */
/* Copyright (c) 2026 KontikiOS contributors */

/* Freestanding AArch64 smoke check for getrandom(2) and futex(2) syscalls. */

static long sys3(long n, long a0, long a1, long a2)
{
	register long x8 __asm__("x8") = n;
	register long x0 __asm__("x0") = a0;
	register long x1 __asm__("x1") = a1;
	register long x2 __asm__("x2") = a2;
	__asm__ volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2) : "memory");
	return x0;
}

static long sys4(long n, long a0, long a1, long a2, long a3)
{
	register long x8 __asm__("x8") = n;
	register long x0 __asm__("x0") = a0;
	register long x1 __asm__("x1") = a1;
	register long x2 __asm__("x2") = a2;
	register long x3 __asm__("x3") = a3;
	__asm__ volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3) : "memory");
	return x0;
}

void _start(void)
{
	unsigned char buf[16] = {0};
	unsigned int fut = 1;
	long r = sys3(278 /* __NR_getrandom */, (long)buf, sizeof(buf), 0);
	long f = sys4(98 /* __NR_futex */, (long)&fut, 0 /* FUTEX_WAIT */, 0, 0);
	int nonzero = 0;

	for (int i = 0; i < 16; i++)
		nonzero |= buf[i];

	if (r == 16 && nonzero != 0 && f == -11 /* -EAGAIN */) {
		const char msg[] = "konos-syscall-smoke-ok\n";
		sys3(64 /* __NR_write */, 1, (long)msg, sizeof(msg) - 1);
		sys3(93 /* __NR_exit */, 0, 0, 0);
	}

	const char err[] = "konos-syscall-smoke-failed\n";
	sys3(64, 1, (long)err, sizeof(err) - 1);
	sys3(93, 1, 0, 0);
}
