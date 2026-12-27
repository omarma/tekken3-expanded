"""Lili's DR model: her entries in the shared DR tables (tools/dr_profile.py fill())."""

# tools/psp/dr_pack.py: her model has DR's hands (thirteen poses a hand).
# GUARD_DEFAULT: her guard has no request of its own, and DR falls back on its OPEN hands; without this entry
# they stay shut until the first move.
DR_PACK = dict(HANDS=True, GUARD_DEFAULT=True)

# tools/dr_setup.py: the costume the import builds, and the TTT1 slot the eyes of her face mask's donor (body.json,
# head.mask.donor) are measured on: the donor's own, Xiaoyu's first costume.
DR_SETUP = dict(MODEL=('Lili c0', 84))
