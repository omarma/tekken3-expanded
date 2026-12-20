/* The left stick as the d-pad, for a pad that presents itself as a DualShock.
 *
 * Tekken 3 builds its button word from the two button bytes only (its pad
 * reader at 0x80029C10): it never reads a DualShock's stick bytes. The
 * launcher sets every controller to Analog, where the stick drives those bytes
 * alone, so the left stick did nothing in the game or in its menus. Here the
 * stick also presses the d-pad bits of the pad word, before anything reads it.
 *
 * Eight sectors of 45 degrees past a travel threshold, taken from the stick
 * bytes the pad reports (after the launcher's dead zone). A direction already
 * held keeps a lower threshold and a wider sector, so a stick resting on a
 * boundary does not chatter between two directions.
 */
#ifndef TEKKEN3_STICK_DPAD_H
#define TEKKEN3_STICK_DPAD_H

#include <stdint.h>

/* PS1 pad word, active low. */
#define TEKKEN3_STICK_UP    0x0010u
#define TEKKEN3_STICK_RIGHT 0x0020u
#define TEKKEN3_STICK_DOWN  0x0040u
#define TEKKEN3_STICK_LEFT  0x0080u

/* Travel from the centre (0x80), out of 127: a direction starts at PRESS and
 * holds down to RELEASE. */
#define TEKKEN3_STICK_PRESS   0x38
#define TEKKEN3_STICK_RELEASE 0x2c
/* An axis counts when it is more than this many 128ths of the other one:
 * tan(25 degrees) to start, tan(20 degrees) to hold (22.5 is the boundary). */
#define TEKKEN3_STICK_SECTOR_PRESS 60
#define TEKKEN3_STICK_SECTOR_HOLD  47

/* buttons: the pad word; lx, ly: the left stick's bytes (0x80 centred, 0x00
 * left / up); held: the directions this stick pressed last time (one byte of
 * state per pad, 0 at first). Returns the word with the stick's directions
 * pressed too. */
static inline uint16_t tekken3_stick_dpad(uint16_t buttons, uint8_t lx, uint8_t ly,
                                          uint8_t *held)
{
    const int x = (int)lx - 0x80, y = (int)ly - 0x80;
    const int ax = x < 0 ? -x : x, ay = y < 0 ? -y : y;
    const uint8_t before = *held;
    const int reach = before ? TEKKEN3_STICK_RELEASE : TEKKEN3_STICK_PRESS;
    uint8_t now = 0;

    if (ax * ax + ay * ay >= reach * reach) {
        const uint8_t h = (uint8_t)(x < 0 ? TEKKEN3_STICK_LEFT : TEKKEN3_STICK_RIGHT);
        const uint8_t v = (uint8_t)(y < 0 ? TEKKEN3_STICK_UP : TEKKEN3_STICK_DOWN);
        if (ax * 128 > ay * ((before & h) ? TEKKEN3_STICK_SECTOR_HOLD : TEKKEN3_STICK_SECTOR_PRESS))
            now |= h;
        if (ay * 128 > ax * ((before & v) ? TEKKEN3_STICK_SECTOR_HOLD : TEKKEN3_STICK_SECTOR_PRESS))
            now |= v;
    }
    *held = now;
    return (uint16_t)(buttons & ~(uint16_t)now);
}

#endif
