"""DR's hand poses on the records of a pack, for a model that has DR's hands (<Name>-DR-hands.bin).

A DR character whose model was rebuilt with DR's hands (its model profile, DR_PACK HANDS) stores one list of
the model's hand table per pose its moves ask for, named beside the model in <Name>-DR-handlists.txt
(tools/psp/dr_model_install.py): one line per hand, "hand first-entry pose pose ...", the k-th DR pose at
entry first-entry + k of that hand's table. DR sets a hand pose by a move's properties: 0x814A both hands,
0x814C hand 0, 0x814B hand 1, the pose being the value's high bytes, the frames the hand takes to reach it
its low byte; 0x814D puts DR's defaults back (poses 2 and 1). On each record made from a DR move, the
same requests at the same frames (pose k of a record made from a DR move is DR's frame k), and on the
base's records dressed in a DR move's animation, that move's; a pose the
model does not store leaves the hand as it is. A pose stays until another record sets one, as in DR (a
jab sets none).

Whose stance keeps DR's default hands (DR_PACK GUARD_DEFAULT) goes back to the stance's hands on every
record without a request of its own, in GUARD_FADE frames: Tekken 3 comes back to its stance through
records DR has no property on.

The file (JHD1 version 3, src/tekken3_dr_hands.c): magic, version, record count n, n offsets (0: no
change on that record), then at each offset a u16 count and count x (frame, hand 0, hand 1, fade) bytes,
255 for a hand left as it is. The same file as the first chain's (tools/psp/dr_pack.py hands_long), on
this pack's records.
"""
import struct
from pathlib import Path

import dr_profile

HAND_KINDS = (0x814A, 0x814B, 0x814C, 0x814D)
GUARD_FADE = 8
LEFT = 255                              # a hand left as it is


def lists(catalogue, radical):
    """({DR pose: table entry} of hand 0, of hand 1) from <Radical>-DR-handlists.txt, None without it."""
    f = Path(catalogue) / f'{radical}-DR-handlists.txt'
    if not f.is_file(): return None
    rows = {int(r[0]): (int(r[1]), [int(x) for x in r[2:]]) for r in (ln.split() for ln in f.read_text().splitlines()) if r}
    return tuple({pose: first + k for k, pose in enumerate(poses)} for first, poses in (rows[0], rows[1]))


def events(m, move, table):
    """The hand requests of DR move `move`: [(frame, hand 0, hand 1, fade)]."""
    entry = lambda h, pose: table[h].get(pose, LEFT)
    out = []
    for frame, kind, value in m.properties(move):
        if kind not in HAND_KINDS or frame >= 0x4000: continue
        pose = value >> 8
        h0, h1 = {0x814A: (entry(0, pose), entry(1, pose)), 0x814C: (entry(0, pose), LEFT),
                  0x814B: (LEFT, entry(1, pose)), 0x814D: (entry(0, 2), entry(1, 1))}[kind]
        out.append((min(frame, 255), h0, h1, max(1, min(value & 0xff, 255))))
    return sorted(out)


def build(a, key, catalogue):
    """{record: events} for the pack of Assembly `a`, None when the character's model has no DR hands."""
    model = dr_profile.profile(key, 'model').get('DR_PACK', {})
    if not model.get('HANDS'): return None
    table = lists(catalogue, a.who['RADICAL'])
    if table is None: return None
    m = a.m
    out = {r.number: ev for d, r in a.rec_of.items() if (ev := events(m, d, table))}
    # The base's records dressed in a DR move's animation (the stance, the walks) ask for that move's hands:
    # the stance's claw.
    for r, d in a.partner.items():
        if r.number not in out and (ev := events(m, d, table)): out[r.number] = ev
    if model.get('GUARD_DEFAULT'):
        stance = events(m, m.stance, table)
        guard = stance[-1][1:3] if stance else (table[0].get(2, LEFT), table[1].get(1, LEFT))
        for k in range(len(a.pk.recs)):
            if k not in out: out[k] = [(0, *guard, GUARD_FADE)]
    return out


def data(hands, count):
    head = bytearray(struct.pack('<4sII', b'JHD1', 3, count)) + bytes(4 * count)
    body = bytearray()
    for k, ev in sorted(hands.items()):
        struct.pack_into('<I', head, 12 + 4 * k, len(head) + len(body))
        body += struct.pack('<H', len(ev)) + b''.join(struct.pack('<4B', *e) for e in ev)
    return bytes(head + body)


def write(a, key, catalogue, out):
    """<Radical>-DR-hands.bin into `out` when the character's model has DR's hands; the records with requests."""
    path = Path(out) / f"{a.who['RADICAL']}-DR-hands.bin"
    path.unlink(missing_ok=True)
    hands = build(a, key, catalogue)
    if not hands: return 0
    path.write_bytes(data(hands, len(a.pk.recs)))
    return len(hands)
