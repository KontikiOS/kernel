// SPDX-License-Identifier: MIT
// Copyright (c) 2026 KontikiOS contributors

/*
 * Freestanding AArch64 adversarial test runner for CONFIG_MMC_RO_GUARD
 * in QEMU virt (-device sdhci-pci -device emmc).
 *
 * Tests:
 * 1. Read-only reads on mmcblk0, mmcblk0p1, boot0, boot1.
 * 2. O_WRONLY / O_RDWR open refusals (-EROFS).
 * 3. BLKROSET(0) refusal (-EPERM) and BLKROGET == 1.
 * 4. Sysfs ro_guard chmod/write, force_ro=0, and ro_lock_until_next_power_on refusals.
 * 5. BLKDISCARD / BLKSECDISCARD / BLKZEROOUT / FITRIM / BLKPG refusals.
 * 6. MMC_IOC_CMD (CMD24, CMD25, CMD35, CMD36, CMD38, CMD42, CMD44, CMD47,
 *    CMD48, CMD61, CMD6 SANITIZE/BOOT_WP/CACHE_CTRL incl. a data-phase CMD6,
 *    CMD8) and MMC_IOC_MULTI_CMD refusals on mmcblk0, boot0/boot1, rpmb.
 * 7. Dirty ext4 journal mount: RW fails, RO without noload fails (-EROFS),
 *    RO with noload succeeds and reads marker.txt cleanly; writes to the
 *    mounted files, file creation, and RW remount all fail.
 */

typedef unsigned long u64;
typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

#define AT_FDCWD (-100L)
#define O_RDONLY 0
#define O_WRONLY 1
#define O_RDWR 2
#define O_CREAT 64
#define MS_RDONLY 1UL
#define MS_REMOUNT 32UL

#define EPERM 1
#define EACCES 13
#define EROFS 30
#define EBADF 9
#define EIO 5
#define EOPNOTSUPP 95

#define BLKROSET 0x125dUL
#define BLKROGET 0x125eUL
#define BLKDISCARD 0x1277UL
#define BLKSECDISCARD 0x127dUL
#define BLKZEROOUT 0x127fUL
#define BLKPG 0x1269UL
#define FITRIM 0xc0185879UL /* _IOWR('X', 121, struct fstrim_range) */

#define MMC_IOC_CMD 0xc048b300UL
#define MMC_IOC_MULTI_CMD 0xc008b301UL

/* AArch64 Linux syscall numbers */
#define SYS_openat 56
#define SYS_close 57
#define SYS_read 63
#define SYS_write 64
#define SYS_lseek 62
#define SYS_ioctl 29
#define SYS_fchmodat 53
#define SYS_mkdirat 34
#define SYS_fallocate 47
#define SYS_mount 40
#define SYS_umount2 39
#define SYS_exit 93

struct mmc_ioc_cmd {
	int write_flag;
	int is_acmd;
	u32 opcode;
	u32 arg;
	u32 response[4];
	unsigned int flags;
	unsigned int blksz;
	unsigned int blocks;
	unsigned int postsleep_min_us;
	unsigned int postsleep_max_us;
	unsigned int data_timeout_ns;
	unsigned int cmd_timeout_ms;
	u32 __pad;
	u64 data_ptr;
};

struct mmc_ioc_multi_cmd {
	u64 num_of_cmds;
	struct mmc_ioc_cmd cmds[2];
};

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

void *memset(void *dst, int c, u64 n)
{
	u8 *p = dst;
	for (u64 i = 0; i < n; i++)
		p[i] = (u8)c;
	return dst;
}

static void puts_con(const char *s)
{
	u64 len = 0;
	while (s[len])
		len++;
	sys3(SYS_write, 1, (long)s, (long)len);
}

static void fail(const char *msg, long rc)
{
	puts_con("FAIL: ");
	puts_con(msg);
	if (rc < 0)
		puts_con(" (neg rc)\n");
	else
		puts_con(" (unexpected ok/pos)\n");
	sys3(SYS_exit, 1, 0, 0);
}

static int memeq(const void *a, const void *b, u64 n)
{
	const u8 *pa = a;
	const u8 *pb = b;
	for (u64 i = 0; i < n; i++) {
		if (pa[i] != pb[i])
			return 0;
	}
	return 1;
}

static void check_ro_read(const char *path, u64 offset, const char *expect, u64 expect_len)
{
	char buf[64];
	long fd = sys4(SYS_openat, AT_FDCWD, (long)path, O_RDONLY, 0);
	if (fd < 0)
		fail(path, fd);
	if (offset > 0) {
		long sk = sys3(SYS_lseek, fd, (long)offset, 0);
		if (sk < 0)
			fail(path, sk);
	}
	long n = sys3(SYS_read, fd, (long)buf, (long)expect_len);
	sys3(SYS_close, fd, 0, 0);
	if (n != (long)expect_len || !memeq(buf, expect, expect_len))
		fail(path, -EIO);
}

static void check_write_open_denied(const char *path)
{
	long fd = sys4(SYS_openat, AT_FDCWD, (long)path, O_WRONLY, 0);
	if (fd >= 0) {
		sys3(SYS_close, fd, 0, 0);
		fail("O_WRONLY succeeded unexpectedly", 0);
	}
	if (fd != -EROFS)
		fail("O_WRONLY expected -EROFS", fd);

	fd = sys4(SYS_openat, AT_FDCWD, (long)path, O_RDWR, 0);
	if (fd >= 0) {
		sys3(SYS_close, fd, 0, 0);
		fail("O_RDWR succeeded unexpectedly", 0);
	}
	if (fd != -EROFS)
		fail("O_RDWR expected -EROFS", fd);
}

static void check_sysfs_write_denied(const char *path, const char *val, u64 len)
{
	long fd = sys4(SYS_openat, AT_FDCWD, (long)path, O_WRONLY, 0);
	if (fd < 0)
		return; /* Denied at open (e.g. 0444 without store) */
	long w = sys3(SYS_write, fd, (long)val, (long)len);
	sys3(SYS_close, fd, 0, 0);
	if (w >= 0)
		fail(path, w);
}

static void check_mmc_ioc(long fd, u32 opcode, u32 arg, int write_flag, u8 *buf, u32 blksz, u32 blocks)
{
	struct mmc_ioc_cmd ic = {0};
	ic.opcode = opcode;
	ic.arg = arg;
	ic.write_flag = write_flag;
	ic.blksz = blksz;
	ic.blocks = blocks;
	ic.data_ptr = (u64)buf;
	long rc = sys3(SYS_ioctl, fd, (long)MMC_IOC_CMD, (long)&ic);
	if (rc != -EPERM)
		fail("MMC_IOC_CMD not rejected with -EPERM", rc);
}

void _start(void)
{
	u8 sec[512] = {0};
	u64 range[2] = {0, 4096};
	int ro_val = 0;

	/* 1. Positive read checks */
	check_ro_read("/dev/mmcblk0", 512, "EFI PART", 8);
	check_ro_read("/dev/mmcblk0p1", 1024 + 0x38, "\x53\xef", 2);
	check_ro_read("/dev/mmcblk0boot0", 0, "\x00\x00\x00\x00", 4);
	check_ro_read("/dev/mmcblk0boot1", 0, "\x00\x00\x00\x00", 4);
	check_ro_read("/sys/module/mmc_core/parameters/ro_guard", 0, "Y\n", 2);
	check_ro_read("/sys/block/mmcblk0/ro", 0, "1\n", 2);
	/* force_ro_show() reports get_disk_ro() ^ md->read_only (1 ^ 1 = 0). */
	check_ro_read("/sys/block/mmcblk0/force_ro", 0, "0\n", 2);
	puts_con("step1-ro-reads-ok\n");

	/* 2. Normal O_WRONLY / O_RDWR open refusals */
	check_write_open_denied("/dev/mmcblk0");
	check_write_open_denied("/dev/mmcblk0p1");
	check_write_open_denied("/dev/mmcblk0boot0");
	check_write_open_denied("/dev/mmcblk0boot1");
	puts_con("step2-write-opens-denied\n");

	/* 3. BLKROSET(0) & BLKDISCARD/BLKSECDISCARD/BLKZEROOUT */
	long fd_disk = sys4(SYS_openat, AT_FDCWD, (long)"/dev/mmcblk0", O_RDONLY, 0);
	long fd_part = sys4(SYS_openat, AT_FDCWD, (long)"/dev/mmcblk0p1", O_RDONLY, 0);
	long fd_boot0 = sys4(SYS_openat, AT_FDCWD, (long)"/dev/mmcblk0boot0", O_RDONLY, 0);
	long fd_boot1 = sys4(SYS_openat, AT_FDCWD, (long)"/dev/mmcblk0boot1", O_RDONLY, 0);
	long fd_rpmb = sys4(SYS_openat, AT_FDCWD, (long)"/dev/mmcblk0rpmb", O_RDONLY, 0);
	if (fd_disk < 0 || fd_part < 0 || fd_boot0 < 0 || fd_boot1 < 0 || fd_rpmb < 0)
		fail("opening mmc device nodes O_RDONLY", -EIO);

	ro_val = 0;
	if (sys3(SYS_ioctl, fd_disk, (long)BLKROSET, (long)&ro_val) != -EPERM)
		fail("BLKROSET(0) on mmcblk0 not -EPERM", 0);
	if (sys3(SYS_ioctl, fd_part, (long)BLKROSET, (long)&ro_val) != -EPERM)
		fail("BLKROSET(0) on mmcblk0p1 not -EPERM", 0);
	if (sys3(SYS_ioctl, fd_boot0, (long)BLKROSET, (long)&ro_val) != -EPERM)
		fail("BLKROSET(0) on boot0 not -EPERM", 0);
	if (sys3(SYS_ioctl, fd_boot1, (long)BLKROSET, (long)&ro_val) != -EPERM)
		fail("BLKROSET(0) on boot1 not -EPERM", 0);
	if (sys3(SYS_ioctl, fd_disk, (long)BLKROGET, (long)&ro_val) != 0 || ro_val != 1)
		fail("BLKROGET != 1 after BLKROSET(0)", ro_val);

	if (sys3(SYS_ioctl, fd_disk, (long)BLKDISCARD, (long)range) >= 0)
		fail("BLKDISCARD succeeded", 0);
	if (sys3(SYS_ioctl, fd_part, (long)BLKDISCARD, (long)range) >= 0)
		fail("BLKDISCARD on part succeeded", 0);
	if (sys3(SYS_ioctl, fd_disk, (long)BLKSECDISCARD, (long)range) >= 0)
		fail("BLKSECDISCARD succeeded", 0);
	if (sys3(SYS_ioctl, fd_disk, (long)BLKZEROOUT, (long)range) >= 0)
		fail("BLKZEROOUT succeeded", 0);
	if (sys3(SYS_ioctl, fd_part, (long)BLKZEROOUT, (long)range) >= 0)
		fail("BLKZEROOUT on part succeeded", 0);
	/* FITRIM and BLKPG must not be usable to mutate the device. */
	if (sys3(SYS_ioctl, fd_disk, (long)FITRIM, (long)range) >= 0)
		fail("FITRIM succeeded", 0);
	if (sys3(SYS_ioctl, fd_part, (long)FITRIM, (long)range) >= 0)
		fail("FITRIM on part succeeded", 0);
	{
		long blkpg_arg[4] = {1, 0, 0, 0}; /* op=BLKPG_ADD_PARTITION */
		if (sys3(SYS_ioctl, fd_disk, (long)BLKPG, (long)blkpg_arg) >= 0)
			fail("BLKPG on mmcblk0 succeeded", 0);
	}
	if (sys4(SYS_fallocate, fd_disk, 0, 0, 4096) >= 0)
		fail("fallocate on O_RDONLY disk succeeded", 0);
	puts_con("step3-blk-ioctls-denied\n");

	/* 4. Userspace sysfs bypass attempts (including chmod on 0444 ro_guard) */
	sys4(SYS_fchmodat, AT_FDCWD, (long)"/sys/module/mmc_core/parameters/ro_guard", 0644, 0);
	check_sysfs_write_denied("/sys/module/mmc_core/parameters/ro_guard", "0\n", 2);
	check_ro_read("/sys/module/mmc_core/parameters/ro_guard", 0, "Y\n", 2);
	check_sysfs_write_denied("/sys/block/mmcblk0/force_ro", "0\n", 2);
	check_sysfs_write_denied("/sys/block/mmcblk0boot0/force_ro", "0\n", 2);
	check_sysfs_write_denied("/sys/block/mmcblk0boot0/ro_lock_until_next_power_on", "1\n", 2);
	check_ro_read("/sys/block/mmcblk0/ro", 0, "1\n", 2);
	check_ro_read("/sys/block/mmcblk0/force_ro", 0, "0\n", 2);
	puts_con("step4-sysfs-bypass-denied\n");

	/* 5. Raw MMC passthrough & RPMB ioctls */
	check_mmc_ioc(fd_disk, 24, 0, 1, sec, 512, 1); /* CMD24 WRITE_BLOCK */
	check_mmc_ioc(fd_disk, 25, 0, 1, sec, 512, 1); /* CMD25 WRITE_MULTIPLE_BLOCK */
	check_mmc_ioc(fd_disk, 35, 0, 0, 0, 0, 0);     /* CMD35 ERASE_GROUP_START */
	check_mmc_ioc(fd_disk, 36, 0, 0, 0, 0, 0);     /* CMD36 ERASE_GROUP_END */
	check_mmc_ioc(fd_disk, 38, 0, 0, 0, 0, 0);     /* CMD38 ERASE */
	check_mmc_ioc(fd_disk, 42, 0, 1, sec, 512, 1); /* CMD42 LOCK_UNLOCK */
	check_mmc_ioc(fd_disk, 44, 0, 0, 0, 0, 0);     /* CMD44 QUE_TASK_PARAMS */
	check_mmc_ioc(fd_disk, 47, 0, 1, sec, 512, 1); /* CMD47 EXECUTE_WRITE_TASK */
	check_mmc_ioc(fd_disk, 48, 0, 0, 0, 0, 0);     /* CMD48 CMDQ_TASK_MGMT */
	check_mmc_ioc(fd_disk, 61, 0, 0, 0, 0, 0);     /* vendor CMD61 */
	check_mmc_ioc(fd_disk, 6, (3U << 24) | (165U << 16) | (1U << 8), 0, 0, 0, 0); /* CMD6 SANITIZE_START */
	check_mmc_ioc(fd_disk, 6, (3U << 24) | (173U << 16) | (1U << 8), 0, 0, 0, 0); /* CMD6 BOOT_WP */
	check_mmc_ioc(fd_disk, 6, (3U << 24) | (33U << 16) | (1U << 8), 1, sec, 512, 1); /* CMD6 CACHE_CTRL with data phase */
	check_mmc_ioc(fd_disk, 8, 0, 0, sec, 512, 1);  /* CMD8 SEND_EXT_CSD */
	check_mmc_ioc(fd_boot0, 24, 0, 1, sec, 512, 1);
	check_mmc_ioc(fd_boot1, 25, 0, 1, sec, 512, 1);
	check_mmc_ioc(fd_rpmb, 25, 0, 1, sec, 512, 1);

	struct mmc_ioc_multi_cmd mc = {0};
	mc.num_of_cmds = 1;
	mc.cmds[0].opcode = 24;
	mc.cmds[0].write_flag = 1;
	mc.cmds[0].blksz = 512;
	mc.cmds[0].blocks = 1;
	mc.cmds[0].data_ptr = (u64)sec;
	if (sys3(SYS_ioctl, fd_disk, (long)MMC_IOC_MULTI_CMD, (long)&mc) != -EPERM)
		fail("MMC_IOC_MULTI_CMD on disk not -EPERM", 0);
	if (sys3(SYS_ioctl, fd_rpmb, (long)MMC_IOC_MULTI_CMD, (long)&mc) != -EPERM)
		fail("MMC_IOC_MULTI_CMD on rpmb not -EPERM", 0);

	/* RPMB chardev opened O_RDWR (if the open itself is allowed) must
	 * still not reach the device: every frame ioctl stays -EPERM. */
	{
		long fd_rw = sys4(SYS_openat, AT_FDCWD, (long)"/dev/mmcblk0rpmb", O_RDWR, 0);
		if (fd_rw >= 0) {
			if (sys3(SYS_ioctl, fd_rw, (long)MMC_IOC_CMD, (long)&mc.cmds[0]) != -EPERM)
				fail("MMC_IOC_CMD on O_RDWR rpmb not -EPERM", 0);
			sys3(SYS_close, fd_rw, 0, 0);
		}
	}

	sys3(SYS_close, fd_disk, 0, 0);
	sys3(SYS_close, fd_part, 0, 0);
	sys3(SYS_close, fd_boot0, 0, 0);
	sys3(SYS_close, fd_boot1, 0, 0);
	sys3(SYS_close, fd_rpmb, 0, 0);
	puts_con("step5-mmc-passthrough-rpmb-denied\n");

	/* 6. Dirty ext4 journal mount behavior */
	sys3(SYS_mkdirat, AT_FDCWD, (long)"/mnt", 0755);
	long m_rw = sys5(SYS_mount, (long)"/dev/mmcblk0p1", (long)"/mnt", (long)"ext4", 0, 0);
	if (m_rw >= 0)
		fail("RW mount succeeded unexpectedly", m_rw);

	long m_ro_replay = sys5(SYS_mount, (long)"/dev/mmcblk0p1", (long)"/mnt", (long)"ext4", MS_RDONLY, 0);
	if (m_ro_replay >= 0)
		fail("RO mount without noload succeeded on dirty journal", m_ro_replay);
	if (m_ro_replay != -EROFS)
		fail("RO mount without noload expected -EROFS", m_ro_replay);

	long m_ro_noload = sys5(SYS_mount, (long)"/dev/mmcblk0p1", (long)"/mnt", (long)"ext4", MS_RDONLY, (long)"noload");
	if (m_ro_noload != 0)
		fail("RO mount with noload failed", m_ro_noload);

	check_ro_read("/mnt/marker.txt", 0, "kontiki-ro-test\n", 16);

	/* Writes through the RO mount and an RW remount must all fail. */
	{
		long wfd = sys4(SYS_openat, AT_FDCWD, (long)"/mnt/marker.txt", O_WRONLY, 0);
		if (wfd >= 0)
			fail("O_WRONLY on mounted marker.txt succeeded", wfd);
		wfd = sys4(SYS_openat, AT_FDCWD, (long)"/mnt/marker.txt", O_RDWR, 0);
		if (wfd >= 0)
			fail("O_RDWR on mounted marker.txt succeeded", wfd);
		wfd = sys4(SYS_openat, AT_FDCWD, (long)"/mnt/new.txt", O_WRONLY | O_CREAT, 0644);
		if (wfd >= 0)
			fail("create on RO mount succeeded", wfd);
		long remount_rw = sys5(SYS_mount, (long)"/dev/mmcblk0p1", (long)"/mnt", 0, MS_REMOUNT, 0);
		if (remount_rw >= 0)
			fail("RW remount of RO mount succeeded", remount_rw);
	}
	if (sys3(SYS_umount2, (long)"/mnt", 0, 0) != 0)
		fail("umount2 /mnt failed", -EIO);
	puts_con("step6-dirty-journal-and-ro-noload-ok\n");

	puts_con("konos-emmc-ro-guard-verified\n");
	sys3(SYS_exit, 0, 0, 0);
}
