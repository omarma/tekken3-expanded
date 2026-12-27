"""Dark Resurrection's win pose cameras, read from the ISO, for the engine (src/tekken3_dr_camera.c).

In DR a win pose (and an entrance) starts a camera of its own: the pose's timed property 0x8153 (at its first
frame, 0x8001) names an animated shot of the character's ceremony bank, number value & 0x3FFF, the bank of the
character's own file when bit 0x4000 is set (every win pose and entrance of the DR movesets read, 2026-12-18).
The bank is sub-file 5 of the character's group file 9: resource 0x1C's container (u16 1, u16 count, u16 vectors,
u16 2, u32 offset of each shot, u16 type of each vector), five vectors. Read in DR's code (0x08947AF8, a camera
shot of kind 8, each 30 Hz tick t of the pose sampled at frame 2t + 2): the shot's frames 0 and 1 are the scales
and offsets of the others, v = raw / (frame 0 x 0.01) + frame 1 x 10 for the eye (vector 0) and the point looked at
(vector 1), in the winner's frame (DR's world turned by its heading: origin on the floor under the winner, z
forward, y up); the field of view is vector 2's x / 100 degrees; vectors 3 and 4 hold nothing a camera needs
(8000 and 0 in every shot). A shot has the pose's frames and two: pose frame k samples shot frame k + 2, and the
camera DR shows is the one of the tick before (pose frame k: shot frame k).
DR keeps the eye above a floor that is its stage's: 500 on some, 200 on others, none on others (the same pose's
shot held at 500 in one match, down to 487 in another): the eye is kept at 500 at least, the floor DR held it on
most (3 matches of 5 where it held one), a camera lower looking up past the winner's head at the sky.

Checked against DR's camera in 21 matches filmed in PPSSPP (every win pose of four characters held at the final
K.O., dr/<key>/moveset/win-camera-check.json, tools/tests/test_dr_win_cameras.py): a tick late, the shot read
here and DR's own camera are the same (0 apart at the median, beyond the stage's floor), the field of view too.

Out, <Radical>-DR-win-camera.txt: "DRWIN 2", then per record of a win pose "pose <record> <offset> <frames> <paired>"
(offset: the pose's frame at the record's first, 255 per record before it in a pose cut into records; paired: 1 on
the first record of a paired pose, see PAIRED) and a line
per pose frame: eye (across, up, forward), target, projection distance, in Tekken 3 units (dr_camera.py's scales:
the root's, ACROSS and UP). Across is Tekken 3's: DR's world mirrored across the fighter's forward line
(dr_camera.py, the converter's reflection).
Framing, matched on Jin's Win_B filmed in DR and in Tekken 3 side by side (2026-12-19): a ceremony's field of view
gives the projection distance PROJECTION_SCALE / tan(fov / 2), 3/4 of a move's (dr_camera.py), as if across a 4:3
picture (a move's zoom framed these shots 1.6 times too close, a field of view up 1.6 times too far); and the point
looked at shows a quarter of the half height below the middle (CENTER), Tekken 3's fighter standing taller on the
same hips than DR's (looked at where DR looks, his head was out of the picture).
A character's profile may move a pose's eye back from the point looked at (WIN_CAMERA BACK, dr/<key>/moveset/
profile.py): by its units up to a frame, then less down to none at another, the eye no lower than EYE_FLOOR unless
DR's was. Where Tekken 3's model comes nearer DR's eye than DR's own (a limb thicker or held otherwise), the close
shot shows that limb over the whole picture; moved back, the picture is DR's again.
"""
import math
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / 'tools/psp'), str(ROOT / 'tools')]
import dr_iso as D
import dr_camera as C

CEREMONY = 0x8153                     # the pose's camera property (read at its frame 0x8001)
OWN_BANK = 0x4000                     # its value's bit: the character's own bank
WINS = (0xd67, 0xd68, 0xd69, 0xd6a)   # the engine's win poses, buttons 1 to 4
EYE_FLOOR = 500                       # the eye no lower above the floor (DR's stage floor most seen)
# A paired win pose: DR's property 0x80CB (value 1, at the pose's first frame) has the loser play, with the winner and
# from the same spot and facing, the move the pose's reaction list names in its first cell (Devil Jin's Dj_Win_D_n
# lifts the loser, who plays Dj_Win_D_y, then lies on its back). The pack holds that move and the row naming it; the
# engine starts the win pose alone, so the file marks the pose for it.
PAIRED = 0x80CB
MIRROR = -1                           # DR's across (x) to Tekken 3's
CUT = 255                             # a record's frames at most (assemble.py _chain_long)
PROJECTION_SCALE = C.PROJECTION_SCALE * 3 / 4   # a ceremony's projection distance times tan(fov / 2): 184
CENTER = -0.25                        # where the point looked at shows, in half heights above the middle
OFFS = [0, -84, -20, -4, 1, 5, 21, 0]     # the bit stream's codes (DR's tables 0x08B30600, 0x08B30608)
WIDTH = [0, 6, 4, 2, 2, 4, 6, 12]


def folded(v):
    """An eye or target channel of a shot back in its range, as DR does on reading it (0x08947C28): the steps are
    counted modulo 16384 (12 bits, shifted by 2), a value past 8192 either way is the one 16384 away."""
    return v - 16384 if v > 8192 else v + 16384 if v < -8192 else v


class Bank:
    """A ceremony bank: count shots of 3 x nvec channels, sampled at integer frames as DR's 0x0896D7AC."""
    def __init__(self, data):
        self.b = bytes(data) + bytes(64)      # the bit reader may look past the last word
        self.count, self.nvec = self.u16(2), self.u16(4)
        self.types = [self.u16(8 + 4 * self.count + 2 * i) for i in range(self.nvec)]

    def u16(self, a): return struct.unpack_from('<H', self.b, a)[0]
    def u32(self, a): return struct.unpack_from('<I', self.b, a)[0]
    def entry(self, n): return self.u32(8 + 4 * n) & ~1
    def frames(self, n): return self.u16(self.entry(n))

    def sample(self, n, frame):
        e, nch = self.entry(n), 3 * self.nvec
        if frame + 1 < self.u16(e): base, steps = e + 2, frame
        else: base, steps = e + 2 + 2 * nch, 0
        out = [self.u16(base + 2 * i) for i in range(nch)]
        if steps > 0:
            f = steps - 1
            block, nstep = f >> 4, (f & 15) + 1
            p = e + 2 * self.u16(e + 2 + 4 * nch + 2 * block)
            for ch in range(nch):
                hdr = self.u16(p)
                nxt = p + 2 * (hdr & 0x1FF)
                bits, nb, q = hdr >> 9, 7, p + 2
                code, rep, acc = 0, 0, 0
                for _ in range(nstep):
                    if nb < 16: bits += self.u16(q) << nb; q += 2; nb += 16
                    if rep: rep -= 1
                    else:
                        code = bits & 15; bits >>= 4; nb -= 4
                        if code >= 8: rep = (bits & 15) + 1; bits >>= 4; nb -= 4; code -= 8
                    if code == 7:
                        if nb < 12: bits += self.u16(q) << nb; q += 2; nb += 16
                        out[ch] = 0
                        acc = ((bits & 0xFFF) ^ 0x800) - 0x800
                    elif code:
                        acc = acc + OFFS[code] + (bits & ((1 << WIDTH[code]) - 1))
                        acc = ((acc & 0xFFFF) ^ 0x8000) - 0x8000
                    nb -= WIDTH[code]; bits >>= WIDTH[code]
                shift = 4 if 5 <= self.types[ch // 3] <= 8 else 2
                out[ch] = (out[ch] + (acc << shift)) & 0xFFFF
                p = nxt
        return [v - 0x10000 if v & 0x8000 else v for v in out]

    def shot(self, n):
        """[(eye, target, fov)] of shot n per frame from 2 on, in DR's winner frame (x across, y up, z forward)."""
        f0, f1 = self.sample(n, 0), self.sample(n, 1)
        out = []
        for f in range(2, self.frames(n)):
            raw = self.sample(n, f)
            for i in range(6): raw[i] = folded(raw[i])
            v = [raw[i] / (f0[i] * 0.01) + f1[i] * 10 if f0[i] else raw[i] + f1[i] * 10 for i in range(6)]
            out.append((v[:3], v[3:6], (raw[6] + 16384 if raw[6] < 0 else raw[6]) * 0.01))
        return out


def bank_of(disc, name):
    """The character's ceremony bank (group file 9, sub-file 5)."""
    b = disc.file(D.group_of(name) + 9)
    o, n = struct.unpack_from('<II', b, 4 + 8 * 5)
    return Bank(b[o:o + n])


def shot_number(m, move):
    """The ceremony shot DR move `move` starts (its property 0x8153 in the own bank), None without one."""
    for frame, pid, value in m.properties(move):
        if pid == CEREMONY and value & OWN_BANK: return value & 0x3FFF
    return None


def paired(m, move, rec):
    """1 when DR move `move`, whose record is `rec`, is a paired win pose whose row names a record of the pack."""
    if not any(pid == PAIRED and value for _, pid, value in m.properties(move)): return 0
    victims = getattr(rec.row, 'victims', None)
    return int(bool(victims) and getattr(victims[0], 'number', None) is not None)


def aimed(eye, tgt, fov):
    """The point looked at moved up or down round the eye so that the old one shows CENTER of the picture's half
    height above the middle (Tekken 3 sees C.PROJECTION_SCALE x 9 / 16 / H up from it, dr_camera.py)."""
    d = [tgt[i] - eye[i] for i in range(3)]
    flat = math.hypot(d[0], d[2]) or 1.0
    half = C.PROJECTION_SCALE * 9 / 16 / PROJECTION_SCALE * math.tan(math.radians(fov) / 2)
    pitch = math.atan2(d[1], flat) - math.atan(CENTER * half)
    n = math.sqrt(sum(x * x for x in d))
    return [eye[0] + d[0] / flat * n * math.cos(pitch), eye[1] + n * math.sin(pitch), eye[2] + d[2] / flat * n * math.cos(pitch)]


def moved_back(key, k, back):
    """A key with its eye moved back from its target, `back` = (units, held to frame, none from frame)."""
    units, hold, end = back
    d = units if k <= hold else max(0.0, units * (end - k) / (end - hold))
    if d <= 0: return key
    eye, tgt = key[0:3], key[3:6]
    v = [eye[i] - tgt[i] for i in range(3)]
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    moved = [eye[i] + v[i] / n * d for i in range(3)]
    moved[1] = max(moved[1], min(EYE_FLOOR * C.UP, eye[1]))
    return [round(x) for x in moved] + key[3:]


def keys(shot, frames, back=None):
    """A pose's keys, one per pose frame: eye (across, up, forward), target, projection, in Tekken 3 units, the
    camera DR shows at that frame (the shot a tick late: pose frame k, shot frame k, the first two as frame 2). A
    pose of another length than the shot's (its frames - 2) is mapped onto it end to end. back: moved_back's."""
    out = []
    for k in range(frames):
        i = min(len(shot) - 1, round(k * (len(shot) - 1) / max(1, frames - 1))) if frames != len(shot) else k
        eye, tgt, fov = shot[max(0, i - 2)]
        eye = [eye[0], max(eye[1], EYE_FLOOR), eye[2]]
        tgt = aimed(eye, tgt, fov)
        point = lambda p: [round(MIRROR * p[0] * C.ACROSS), round(p[1] * C.UP), round(p[2] * C.ACROSS)]
        out.append(point(eye) + point(tgt) + [C.projection(fov, PROJECTION_SCALE)])
        if back: out[-1] = moved_back(out[-1], k, back)
    return out


def write(a, out, log=print, back=None):
    """<Radical>-DR-win-camera.txt for an assembled pack (assemble.Assembly, written): its win poses' shots.
    back: DR move name -> moved_back's (units, held to frame, none from frame), the profile's WIN_CAMERA BACK.
    Returns the number of poses written (0: no file)."""
    m = a.m
    bank, lines, poses = None, ['DRWIN 2'], 0
    by_record = {id(r): d for d, r in a.rec_of.items()}
    for alias in WINS:
        rec = a.pk.alia.get(alias)
        d = by_record.get(id(rec)) if rec is not None else None
        n = shot_number(m, d) if d is not None else None
        if n is None: continue
        if bank is None: bank = bank_of(m.disc, m.name)
        if n >= bank.count: continue
        chain = [rec] + [r for r in a.pk.recs if r is not rec and getattr(r, 'source', None) == rec.source
                         and r.note.startswith(f'{rec.note}, from frame ')]
        whole = sum(len(r.poses) for r in chain)
        ks = keys(bank.shot(n), whole, (back or {}).get(m.names[d]))
        at, pair = 0, paired(m, d, rec)
        for r in chain:
            lines.append(f'pose {r.number} {at} {len(r.poses)} {pair if r is rec else 0}')
            lines += [' '.join(map(str, k)) for k in ks[at:at + len(r.poses)]]
            at += len(r.poses)
        poses += 1
        log(f'{m.names[d]}: win pose 0x{alias:X}, shot {n} ({bank.frames(n)} frames), records '
            + ', '.join(str(r.number) for r in chain) + (f', the loser on record {rec.row.victims[0].number}' if pair else ''))
    if not poses: return 0
    Path(out).write_text('\n'.join(lines) + '\n')
    return poses
