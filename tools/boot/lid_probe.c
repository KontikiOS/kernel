/* SPDX-License-Identifier: MIT */
/* Copyright (c) 2026 KontikiOS contributors */

/*
 * Freestanding AArch64 evdev EV_SW/SW_LID verification and event watcher.
 * Uses direct Linux AArch64 syscalls so it builds with only clang + lld
 * and runs on minimal RAM initramfs or Debian tmpfs guests.
 */

typedef unsigned long u64;
typedef long s64;
typedef unsigned int u32;
typedef int s32;
typedef unsigned short u16;
typedef short s16;
typedef unsigned char u8;

#define __NR_ioctl 29L
#define __NR_openat 56L
#define __NR_close 57L
#define __NR_read 63L
#define __NR_write 64L
#define __NR_ppoll 73L
#define __NR_exit 93L
#define __NR_clock_gettime 113L

#define AT_FDCWD (-100L)
#define O_RDONLY 0
#define O_NONBLOCK 04000
#define EAGAIN 11
#define EINTR 4
#define POLLIN 0x0001
#define CLOCK_MONOTONIC 1

#define EV_SYN 0x00
#define EV_SW 0x05
#define EV_MAX 0x1f
#define SW_LID 0x00
#define SW_MAX 0x0f

#define IOC_READ 2U
#define IOC(dir, type, nr, size) \
	(((u32)(dir) << 30) | ((u32)(size) << 16) | ((u32)(type) << 8) | (u32)(nr))
#define EVIOCGNAME(len) IOC(IOC_READ, 'E', 0x06, (len))
#define EVIOCGSW(len) IOC(IOC_READ, 'E', 0x1b, (len))
#define EVIOCGBIT(ev, len) IOC(IOC_READ, 'E', 0x20 + (ev), (len))

struct timespec64 {
	s64 tv_sec;
	s64 tv_nsec;
};

struct pollfd_k {
	s32 fd;
	s16 events;
	s16 revents;
};

struct input_event64 {
	s64 tv_sec;
	s64 tv_usec;
	u16 type;
	u16 code;
	s32 value;
};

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

static long sys5(long n, long a0, long a1, long a2, long a3, long a4)
{
	register long x8 __asm__("x8") = n;
	register long x0 __asm__("x0") = a0;
	register long x1 __asm__("x1") = a1;
	register long x2 __asm__("x2") = a2;
	register long x3 __asm__("x3") = a3;
	register long x4 __asm__("x4") = a4;
	__asm__ volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4) : "memory");
	return x0;
}

static u64 slen(const char *s)
{
	u64 n = 0;
	while (s[n])
		n++;
	return n;
}

static int streq(const char *a, const char *b)
{
	while (*a && *a == *b) {
		a++;
		b++;
	}
	return *a == *b;
}

static void write_str(int fd, const char *s)
{
	(void)sys4(__NR_write, fd, (long)s, (long)slen(s), 0);
}

static void write_u64(int fd, u64 v)
{
	char buf[24];
	int i = 0;

	if (v == 0) {
		write_str(fd, "0");
		return;
	}
	while (v > 0) {
		buf[i++] = (char)('0' + (v % 10));
		v /= 10;
	}
	while (i > 0) {
		i--;
		(void)sys4(__NR_write, fd, (long)&buf[i], 1, 0);
	}
}

static void write_u64_pad6(int fd, u64 v)
{
	char buf[6];
	int i;

	for (i = 5; i >= 0; i--) {
		buf[i] = (char)('0' + (v % 10));
		v /= 10;
	}
	(void)sys4(__NR_write, fd, (long)buf, 6, 0);
}

static int parse_pos_long(const char *s, long *out)
{
	long val = 0;

	if (!s || !*s)
		return -1;
	while (*s) {
		if (*s < '0' || *s > '9')
			return -1;
		val = val * 10 + (*s - '0');
		s++;
	}
	if (val <= 0)
		return -1;
	*out = val;
	return 0;
}

static int test_bit_u64(u32 bit, const u64 *arr)
{
	return (int)((arr[bit / 64] >> (bit % 64)) & 1ULL);
}

static int usage(const char *prog)
{
	write_str(2, "usage: ");
	write_str(2, prog ? prog : "lid_probe");
	write_str(2, " <evdev-path> [state | watch <timeout_s> <max_events>]\n");
	return 2;
}

int lid_probe_main(long argc, char **argv)
{
	const char *path;
	const char *mode = "state";
	long fd, r;
	char name[128];
	u64 evbits[1] = {0};
	u64 swbits[1] = {0};
	u64 swstate[1] = {0};

	if (argc < 2 || argc > 5)
		return usage(argc > 0 ? argv[0] : "lid_probe");

	path = argv[1];
	if (argc >= 3)
		mode = argv[2];

	fd = sys4(__NR_openat, AT_FDCWD, (long)path, O_RDONLY | O_NONBLOCK, 0);
	if (fd < 0) {
		write_str(2, "openat failed err=");
		write_u64(2, (u64)(-fd));
		write_str(2, "\n");
		return 1;
	}

	for (u64 i = 0; i < sizeof(name); i++)
		name[i] = 0;

	r = sys4(__NR_ioctl, fd, (long)EVIOCGNAME(sizeof(name) - 1), (long)name, 0);
	if (r < 0) {
		write_str(2, "EVIOCGNAME failed\n");
		sys4(__NR_close, fd, 0, 0, 0);
		return 1;
	}

	if (sys4(__NR_ioctl, fd, (long)EVIOCGBIT(0, sizeof(evbits)), (long)evbits, 0) < 0 ||
	    sys4(__NR_ioctl, fd, (long)EVIOCGBIT(EV_SW, sizeof(swbits)), (long)swbits, 0) < 0 ||
	    sys4(__NR_ioctl, fd, (long)EVIOCGSW(sizeof(swstate)), (long)swstate, 0) < 0) {
		write_str(2, "evdev ioctl failed\n");
		sys4(__NR_close, fd, 0, 0, 0);
		return 1;
	}

	if (!test_bit_u64(EV_SW, evbits) || !test_bit_u64(SW_LID, swbits)) {
		write_str(2, "missing EV_SW/SW_LID capability\n");
		sys4(__NR_close, fd, 0, 0, 0);
		return 1;
	}

	write_str(1, "device=");
	write_str(1, path);
	write_str(1, " name=");
	write_str(1, name);
	write_str(1, " sw_lid=");
	write_u64(1, (u64)test_bit_u64(SW_LID, swstate));
	write_str(1, "\n");

	if (streq(mode, "state")) {
		sys4(__NR_close, fd, 0, 0, 0);
		return 0;
	}

	if (!streq(mode, "watch") || argc != 5) {
		sys4(__NR_close, fd, 0, 0, 0);
		return usage(argv[0]);
	}

	long timeout_s = 0, max_events = 0;
	if (parse_pos_long(argv[3], &timeout_s) < 0 ||
	    parse_pos_long(argv[4], &max_events) < 0) {
		sys4(__NR_close, fd, 0, 0, 0);
		return usage(argv[0]);
	}

	struct timespec64 now = {0, 0};
	if (sys4(__NR_clock_gettime, CLOCK_MONOTONIC, (long)&now, 0, 0) < 0) {
		sys4(__NR_close, fd, 0, 0, 0);
		return 1;
	}
	s64 deadline_ms = now.tv_sec * 1000LL + now.tv_nsec / 1000000LL + timeout_s * 1000LL;
	long seen = 0;

	while (seen < max_events) {
		if (sys4(__NR_clock_gettime, CLOCK_MONOTONIC, (long)&now, 0, 0) < 0)
			break;
		s64 now_ms = now.tv_sec * 1000LL + now.tv_nsec / 1000000LL;
		s64 rem_ms = deadline_ms - now_ms;
		if (rem_ms <= 0)
			break;

		s64 slice_ms = rem_ms > 1000 ? 1000 : rem_ms;
		struct timespec64 ts = { slice_ms / 1000, (slice_ms % 1000) * 1000000LL };
		struct pollfd_k pfd = { (s32)fd, POLLIN, 0 };
		long pr = sys5(__NR_ppoll, (long)&pfd, 1, (long)&ts, 0, 0);
		if (pr < 0) {
			if (pr == -EINTR)
				continue;
			break;
		}
		if (pr == 0)
			continue;

		struct input_event64 ev;
		long n;
		while ((n = sys4(__NR_read, fd, (long)&ev, sizeof(ev), 0)) == (long)sizeof(ev)) {
			if (ev.type == EV_SW && ev.code == SW_LID) {
				seen++;
				write_u64(1, (u64)ev.tv_sec);
				write_str(1, ".");
				write_u64_pad6(1, (u64)ev.tv_usec);
				write_str(1, " SW_LID=");
				write_u64(1, (u64)(ev.value ? 1 : 0));
				write_str(1, ev.value ? " (closed)\n" : " (open)\n");
				if (seen >= max_events)
					break;
			}
		}
		if (n < 0 && n != -EAGAIN)
			break;
	}

	sys4(__NR_close, fd, 0, 0, 0);
	return 0;
}

__attribute__((naked)) void _start(void)
{
	__asm__ volatile(
		"ldr x0, [sp]\n"
		"add x1, sp, #8\n"
		"bl lid_probe_main\n"
		"mov x8, #93\n"
		"svc #0\n"
	);
}
