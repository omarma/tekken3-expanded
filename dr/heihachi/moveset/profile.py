"""Heihachi's DR moveset in development: his entries in the shared DR tables (tools/dr_profile.py fill())."""

# The pack builder's tables (tools/psp/dr_v2/assemble.py reads DR_CHARACTER, MOVE_SCRIPTS).
DR_PACK = dict(
    # 13: his side step's moves are 143 13 in his file (sSTEP_01L / _R, Grd_STEP_L / _R: 1+2 to He_Gosyouha,
    # 1+4 to He_s_lprk, 2 to He_s_rp), and DR's table of moveset numbers reads 13 Heihachi, 14 Kazuya (143 14
    # in his file: Kazuya's Jz_lpf to Jz_rp1). Not the high byte of his voice lines (0x0Enn): that is his
    # voice container, the character's number for Jin and Paul only (Devil Jin: 0x1Dnn, number 26).
    DR_CHARACTER=13,
    # The ids of his moves' event scripts (timed sounds): 2600 on, past Devil Jin's (2400 on) and clear of
    # King's (1700 on) and of the 3700 of Jin and Paul, the DR packs that can meet him in a fight.
    MOVE_SCRIPTS=2600,
    # 1+2+3+4 (the charge) ahead of his throws in the stance's list, as in his DR file and in TTT1 (R502): without it his taunt took it.
    FOUR_BUTTONS_FIRST=True,
    # The charge from the gesture's first frame and for DR's 150 frames (R513): the engine armed it at the gesture's end.
    CHARGE_FROM_START=True,
    # The opponent answers the tackle, as in DR (R505).
    VICTIM_ANSWERS=True,
    # His entrance He_Start_B (179 frames) kept him still into the fight: its last 150 frames (R507).
    ENTRANCES_IN_TIME=True,
)

# The animation fit (tools/psp/dr_convert.py calibrate): on the common pairs, not on his sheet's identical moves.
# His file has seven of the eight (no sDASH_00B: his back dash is a move of his own, He_sDASHB): fitted on them
# his skeleton sits 0.2 degrees off (each pair 0.2 to 0.3) and his root 1 unit; on his sheet's 25 identical moves
# 2.0 degrees, one row 8.2 (measured 2026-12-21).
DR_CONVERT = dict(FIT_ON='common')

# tools/t5/move_sheet.py.
MOVE_SHEET = dict(FIGHTERS=('Heihachi', 'heihachi', 'Heihachi'))

# tools/ttt1/combos.py: his square of the Practice grid (Tekken 3 number: the cursor's byte is 13 on his cell).
COMBOS = dict(DR_NATIVE=13)

# tools/dr_setup.py: his COMMAND LIST, on the model of his own Tekken 3 list (its rows, its order), and the
# unblockable of his d+3+4 stance.
DR_SETUP = dict(MOVELIST=(
    'Left Right Combo', 'Flash Punch Combo', 'Demon Uppercut', 'Twin Pistons', 'Iron Hand', 'Demon Breath',
    'Demon Shout', 'Demon Executioner', "Demon's Boar", 'Demon Massacre', 'Demon Lair', 'Left Splits Kick',
    'Hell Axle', 'Demon Scissors', 'Dragon Uppercut', 'Rising Uppercut', 'Spinning Demon', 'Jumping Mid Kick',
    'Lightning Hammer', 'Lightning Bolt', 'Stonehead [Throw]'))
