// SPDX-License-Identifier: MIT
// Exercise the patched ISR with the input core's slot and frame semantics.
#include <assert.h>
#include <stdbool.h>
#include <string.h>

typedef unsigned char u8;
typedef int irqreturn_t;
enum { TOUCH_EVENT_DOWN, TOUCH_EVENT_UP, TOUCH_EVENT_ON, TOUCH_EVENT_RESERVED };
enum { IRQ_HANDLED, MT_TOOL_FINGER, EDT_M06, EV_FT, GENERIC_FT };
#define INPUT_MT_DROP_UNUSED 0x04
struct device { int unused; };
struct client { struct device dev; };
struct mt { unsigned flags; };
struct input_dev { struct mt *mt; };
struct edt_ft5x06_ts_data {
	struct client *client;
	struct input_dev *input;
	int max_support_points, point_len, tdata_offset, tdata_len, version;
};
static u8 frame[63];
static int active, seen, slot, last_x, last_y, read_error;
#define regmap_bulk_read(map, reg, buf, len) (memcpy(buf, frame, len), read_error)
#define dev_err_ratelimited(...) ((void)0)
#define get_unaligned_be16(p) (((p)[0] << 8) | (p)[1])
#define swap(a, b) do { int tmp = a; a = b; b = tmp; } while (0)
#define touchscreen_report_pos(dev, prop, a, b, mt) (last_x = (a), last_y = (b))
#define input_mt_report_pointer_emulation(dev, count) ((void)0)
#define input_sync(dev) (seen = 0)
#define input_mt_sync_frame(dev) (active &= seen)
static void input_mt_slot(struct input_dev *dev, int id)
{
	assert(id >= 0 && id < 10);
	slot = id;
}
static bool input_mt_report_slot_state(struct input_dev *dev, int tool, bool down)
{
	seen |= 1 << slot;
	active &= ~(1 << slot);
	active |= down << slot;
	return down;
}

/* ISR */

int main(void)
{
	struct client client = {0};
	struct mt mt = {INPUT_MT_DROP_UNUSED};
	struct input_dev input = {&mt};
	struct edt_ft5x06_ts_data ts = {&client, &input, 10, 6, 3, 63, GENERIC_FT};

	memset(frame, 0xff, sizeof(frame));
	frame[2] = 2;
	frame[3] = 1; frame[4] = 0xe1; frame[5] = 0x24; frame[6] = 0x17;
	frame[9] = 0; frame[11] = 0x90;
	edt_ft5x06_ts_isr(0, &ts);
	assert(active == ((1 << 2) | (1 << 9)));
	frame[2] = 1;
	frame[3] |= 0x80;
	frame[9] = frame[11] = 0xff;
	edt_ft5x06_ts_isr(0, &ts);
	assert(active == (1 << 2) && last_x == 481 && last_y == 1047);
	frame[2] = 15;
	edt_ft5x06_ts_isr(0, &ts);
	assert(active == (1 << 2));
	read_error = -1;
	memset(frame, 0, sizeof(frame));
	edt_ft5x06_ts_isr(0, &ts);
	assert(active == (1 << 2));
	read_error = 0;
	edt_ft5x06_ts_isr(0, &ts);
	assert(active == 0);

	memset(frame, 0xff, sizeof(frame));
	frame[2] = 1;
	frame[3] = 0; frame[5] = 0x20;
	frame[9] = 0; frame[11] = 0xa0; /* Invalid ID must not reuse slot 2. */
	edt_ft5x06_ts_isr(0, &ts);
	assert(active == (1 << 2));
	frame[3] = 0x40; /* Explicit UP, followed by another finger. */
	frame[11] = 0x70;
	edt_ft5x06_ts_isr(0, &ts);
	assert(active == (1 << 7));
	mt.flags = 0; /* The incremental path keeps omitted slots. */
	frame[3] = 0;
	frame[9] = frame[11] = 0xff;
	edt_ft5x06_ts_isr(0, &ts);
	assert(active == ((1 << 2) | (1 << 7)));
}
