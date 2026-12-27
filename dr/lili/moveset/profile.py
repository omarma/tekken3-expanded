"""Lili's DR moveset in development: her entries in the shared DR tables (tools/dr_profile.py fill())."""

# The pack builder's tables (tools/psp/dr_v2/assemble.py reads DR_CHARACTER and BASE).
DR_PACK = dict(
    # 30: DR's table of moveset numbers (29 Armor King, 30 Lili, 31 Dragunov), and the entries under 143 30 in her
    # own file lead to her moves alone (AteN_move_0, Mn_wfumi00B, Mn_sid_lk00, Mn_chopL, Mn_chopR). Not the high
    # byte of her voice lines (0x22nn = 34): that is her voice container.
    DR_CHARACTER=30,
    # Her walk is her own (Mn_) and no TTT1 character's: the general base would be Jin's. Julia's moves alike, and
    # keeps three of her moves his takes away (Mn_hadoh00, Mn_hadoh02, the attack Mn_slidk2). Design choice of
    # 2026-12-22.
    BASE='Julia',
    # The Dew Glide (d, f): a step TTT1's list has not from the crouch, with four attacks of its own.
    STEPS=('Mn_hadoh02',),
    # Her hips are higher than TTT1's when she walks (56 to 97 units forward, 20 to 59 back, 45 to 61 in the back dash):
    # at TTT1's height her feet went into the floor. DR's height on the base, TTT1's distances kept (R305).
    HEIGHTS=True,
    # Her timed sounds, cries and lines (sounds.json, voices.json): script ids 3300 to 3599.
    MOVE_SCRIPTS=3300,
    # Four attacks light her own effect on the limb as they touch, whatever their damage (R408): Mn_lrk01F, Mn_R_clkrk,
    # Mn_swan00 (Slashing Vine, 18), SPMnA_04B (10).
    HIT_GLOWS=True,
    # Her entrances of round 1 (R308), chosen on 2026-12-24. A's line is longer than the 150 frames shown: said to its end (R409).
    ENTRANCES=('Mn_Start_A', 'Mn_Start_C'),
    LINES_SAID_WHOLE=('Mn_Start_A',),
    # Her charge (1+2+3+4) armed from the gesture's first frame, for 150 (R513): the base armed it on leaving the 60-frame
    # gesture, for 120. Design choice of 2026-12-24.
    CHARGE_FROM_START=True,
    # Her attacks fell 100 to 250 units short of DR's: with 30 (R59), 8 gaps of a distance step are left on 106 cases, 12 without
    # and 12 with 60. Design choice of 2026-12-24.
    REACH=30,
    # 1+2+3+4 is her charge, not the throw 1+3 (R502).
    FOUR_BUTTONS_FIRST=True,
    # Six commands slammed an opponent in the air to the floor where DR lifts him again (R410): b+2, d+1,2, f+3+4, d/b+3,
    # 3+4, d/f+3+4.
    AIR_LIFTS=('Mn_now', 'Mn_Hawk', 'Mn_lrk00F', 'Mn_t_slk00B', 'Mn_wfumi00F', 'Mn_soku00'),
)

# The animation fit (tools/psp/dr_convert.py calibrate): on the common pairs, her sheet having two identical moves
# only. sDASH_00B is a back dash of her own under the shared name (31.1 degrees off, left out by the fit); on the
# seven others 0.2 degrees (measured 2026-12-22).
DR_CONVERT = dict(FIT_ON='common')

# tools/t5/move_sheet.py.
MOVE_SHEET = dict(
    # She is neither in Tekken 3 nor in TTT1: Julia for both columns, the closest body of the TTT1 women.
    FIGHTERS=('Lili', 'julia', 'Julia'),
)

# tools/dr_catalog.py: on Julia's TTT1 moveset (key 10), in Julia's arena (Tekken 3 fighter 10), her hands following the
# attacks (DD) on the records DR gives no hand pose for.
DR_CATALOG = dict(ROW=('10', '10', 'DD'))

# tools/psp/dr_hitspark.py: her strong-hit effect, DR's 30 images, in DR's tint (255, 192, 255 on four bits a colour). The game
# plays the 64 x 64 pack the moveset builder writes (its three squares with it); these are the 32 x 32 images the catalogue asks for.
DR_HITSPARK = dict(EFFECT=('Lili', 0, (0xf, 0xb, 0xf)))

# tools/dr_setup.py: her COMMAND LIST, 22 rows in the order DR's own list has them, her throw last: 416 bytes of the 416 the
# screen reads.
DR_SETUP = dict(MOVELIST=(
    'Broken Heart', 'Divine Step', 'Garland Kick Combo', 'Dominating Heel', 'Backflip Spinning Edge', 'Heavy Languish',
    'Matterhorn Ascension', 'Edelweiss', 'Heliotrope', "Rabbit's Foot", 'Dendrobium', 'Mirror Image',
    'Piercing Thorn Fortissimo', 'Angel Knee Ascension', 'Sunflower Lance', 'Alstroemeria', 'Root of Evil', 'Dew Glide',
    'Slashing Vine', 'Angel Heart', 'Minuet', 'Rafflesia [Throw]'))
