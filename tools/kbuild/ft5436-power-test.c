// SPDX-License-Identifier: MIT
// Compile the actual probe and devres callbacks against an ordered event log.
#include <assert.h>
#include <errno.h>
#include <string.h>

struct edt_ft5x06_ts_data { int vcc, iovcc; void *reset_gpio; };
struct chip { int ft5436; };
static char events[16];
static int n, count, fault;
static void (*actions[3])(void *);
static void *args[3];
#define event(c) (events[n++] = (c))
#define EPROBE_DEFER 517
#define devm_regulator_get(dev, name) 'I'
#define dev_err(...) ((void)0)
#define dev_err_probe(dev, err, ...) (err)
#define IS_ERR(x) ((long)(x) < 0)
#define PTR_ERR(x) ((long)(x))
#define GPIOD_OUT_HIGH 1
#define devm_gpiod_get(dev, name, flags) get_gpio('R', flags)
#define devm_gpiod_get_optional(dev, name, flags) get_gpio('O', flags)
static void *get_gpio(int c, int flags)
{
    assert(flags == GPIOD_OUT_HIGH);
    event(c);
    return fault == c ? (void *)-EPROBE_DEFER : events;
}
static void gpiod_set_value_cansleep(void *gpio, int asserted)
{
    assert(gpio == events && asserted);
    event('r');
}
static void usleep_range(int min, int max)
{
    assert(min <= max);
    if (n && events[n - 1] == 'R') {
        assert(min >= 100);
        event('T');
    } else {
        assert(min >= 10);
        event('t');
    }
}
static int regulator_enable(int rail)
{
    event(rail);
    return fault == rail ? -EIO : 0;
}
static void regulator_disable(int rail) { event(rail == 'V' ? 'v' : 'i'); }
static int devm_add_action_or_reset(void *dev, void (*fn)(void *), void *arg)
{
    assert(count < 3);
    actions[count] = fn;
    args[count++] = arg;
    return 0;
}
static void disable_vddio(void *unused) { event('d'); }
static int devm_regulator_get_enable_optional(void *dev, const char *name)
{
    assert(!strcmp(name, "vddio"));
    event('D');
    if (fault == 'A')
        return -ENODEV;
    if (fault == 'D')
        return -EPROBE_DEFER;
    return devm_add_action_or_reset(dev, disable_vddio, NULL);
}
/* ACTIONS */
static int probe(struct edt_ft5x06_ts_data *tsdata, const struct chip *chip_data)
{
    struct { int dev; } client_data, *client = &client_data;
    int error;
    /* PROBE */
    return 0;
}
static void check(int ft, int fail, int result, const char *want)
{
    struct edt_ft5x06_ts_data data = { .vcc = 'V' };
    n = 0;
    fault = fail;
    assert(probe(&data, &(struct chip){ft}) == result);
    while (count) {
        --count;
        actions[count](args[count]);
    }
    assert(n == strlen(want) && !memcmp(events, want, n));
}
int main(void)
{
    check(1, 'D', -EPROBE_DEFER, "D");
    check(1, 'R', -EPROBE_DEFER, "DRd");
    check(1, 'I', -EIO, "DRTId");
    check(1, 'V', -EIO, "DRTItVid");
    check(1, 0, 0, "DRTItVrvid");
    check(1, 'A', 0, "DRTItVrvi");
    check(0, 0, 0, "ItVOvi");
    check(0, 'O', -EPROBE_DEFER, "ItVOvi");
}
