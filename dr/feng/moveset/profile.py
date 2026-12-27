"""Feng's DR moveset in development: his entries in the shared DR tables (tools/dr_profile.py fill())."""

# The pack builder's tables (tools/psp/dr_v2/assemble.py reads DR_CHARACTER, MOVE_SCRIPTS).
DR_PACK = dict(
    # 28: DR's table of moveset numbers (27 Raven, 28 Feng), and the entries under 143 28 in his own file lead to
    # his moves alone (AteN_move_0, Ta_doon, Ta_renga, Ta_zensoutai). Not the high byte of his voice lines
    # (0x1Fnn = 31): that is his voice container.
    DR_CHARACTER=28,
    # The ids of his moves' event scripts (timed sounds): 3000 on, clear of King's
    # (1700 on), Devil Jin's (2400 on), Heihachi's (2600 on), Jin's and Paul's (3700 on) and of Devil Jin's poses
    # (4000 on). Two packs that share an id in a fight play the first one's script.
    MOVE_SCRIPTS=3000,
    # He stands and walks lower than any fighter of TTT1 (hips at 884, Julia's walk at 1039): on her heights his feet
    # left the floor by 160 units as soon as he walked. DR's height on the base, her distances kept (design choice of
    # 2026-12-22).
    HEIGHTS=True,
    # His own step forward (d, f), entered from the way down to the crouch: eight moves come out of it (R306).
    STEPS=('Ta_hadoh02',),
    # Four of his moves set their own turning mode on their first frame (d+2 follows an opponent who sidesteps, as
    # his d/b+3 does); the entries into them say no such thing (R310, design choice of 2026-12-22).
    OWN_TURNING=True,
    # His entrances of round 1 (R308): the first of DR's list, and the stamp on the floor (E) for the second (B),
    # which ends with his back to the opponent (design choice of 2026-12-22).
    ENTRANCES=('Ta_Start_A', 'Ta_Start_E'),
    # 1+2+3+4 (the charge) ahead of his throws in the stance's list, as in his DR file and in TTT1 (R502): without
    # it 1+3 took it.
    FOUR_BUTTONS_FIRST=True,
    # The third kick of u/f+3+4 lifts the opponent for the fourth (R315). DR's card says 100, and DR takes gravity off
    # before the first step, on a scale of 0.944: 88 here puts him at DR's height as the fourth kick strikes, 18 frames
    # later. At 100 he was 230 units above it and the kick passed under him.
    AIR_SPEEDS={'Ta_step_rk03': 88},
    # The line of his second entrance is written n frames after the entry into the move (R311): said at frame 30 of
    # DR's 161, not at the frame of its number in the game (75).
    ENTRY_FRAMES=True,
    # The charge from the gesture's first frame and for DR's 150 frames (R513): the engine armed it at the gesture's end.
    CHARGE_FROM_START=True,
    # The opponent answers the tackle, as in DR (R505).
    VICTIM_ANSWERS=True,
)

# The animation fit (tools/psp/dr_convert.py calibrate): on the common pairs, not on his sheet's identical moves:
# two moves only are Julia's as they are, and fitted on them his skeleton sits 29 degrees off. His file has seven of
# the eight pairs (no sDASH_00B): 0.2 degrees on them (measured 2026-12-22).
DR_CONVERT = dict(FIT_ON='common')

# tools/t5/move_sheet.py.
MOVE_SHEET = dict(
    # He is neither in Tekken 3 nor in TTT1: Julia for both columns. DR gives him her stance, crouch, walk and dash
    # (the Jl_ animations), which makes her the base of his pack (dr/lineage.json); her attacks are not his.
    FIGHTERS=('Feng', 'julia', 'Julia'),
)

# tools/dr_catalog.py: on Julia's TTT1 moveset (key 10), in Lei's arena (Tekken 3 fighter 2), his hands following
# the attacks (DD) on the records DR gives no hand pose for.
DR_CATALOG = dict(ROW=('10', '2', 'DD'))

# tools/psp/dr_hitspark.py: his strong-hit effect, DR's 30 images, in blue; the glow of one image beside it is left out.
DR_HITSPARK = dict(EFFECT=('Feng', 0, (0x5, 0x6, 0xf)))

# tools/dr_setup.py: his COMMAND LIST, 23 rows in the order of movelist.wiki, his throw last, 414 bytes of the 416 the screen reads
# (design choice of 2026-12-23).
DR_SETUP = dict(MOVELIST=(
    'Firestorm', 'Mad Windmill', 'Leaping Whirlwind Combo', 'Iron Shield', "Boar's Tusk", 'Tornado Stomp',
    'Shifting Clouds', 'God Fist', 'Spear of Lu Bu', 'Hellwinds', 'Hungry Tiger', 'Iron Fortress', 'Throat Gouge',
    'Death Palm', "Assassin's Bow", 'Spreading Wings', 'Push Hands', "Falcon's Beak", 'Landslide',
    'Demolishing Fist', 'Severing Sword', 'Dancing Dragon', 'Avalanche [Throw]'))
