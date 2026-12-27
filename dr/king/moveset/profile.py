"""King's DR moveset in development: his entries in the shared DR tables (tools/dr_profile.py fill())."""

# The pack builder's tables (tools/psp/dr_v2/assemble.py reads DR_CHARACTER, MOVE_SCRIPTS, LASERS,
# HEADING_TURNS; tools/psp/dr_v2/build.py reads REACH).
DR_PACK = dict(
    # 3: the 595 entries of his unfolded lists under 143 3 lead to 30 moves, all his own: his ground throws
    # (ThrmvLOW_00 on d+1+3, ThrmvLOW_01 on d+2+4, ThrmvDWN_00, _01), his reversals (AteKgmove_0, AteKgmove2_0),
    # his side throws (Kg_Thr_side, Kg_ThrLside), Kg_BMSP00, Kg_Inazuma, Kg_Akbrow and the tackle's holds
    # (Ul_tacUdeh_n, Ul_tacHiza_n, Ul_tacArmf_n). The other numbers of 143 in his file lead to his stance
    # or to nothing of his (the lists shared by every character).
    DR_CHARACTER=3,
    # DR's playback speed baked into his clips and frames: 1 (0x8096 on its first 9 frames), b+2 and what follows,
    # the Clothesline Press from its frame 16, one guard reaction.
    PLAYBACK_SPEED=True,
    # The ids of his moves' event scripts (timed sounds): 1700 on, below Devil Jin's (2400 on) and clear of the
    # 3700 of Jin and Paul, the three DR packs that can meet him in a fight.
    MOVE_SCRIPTS=1700,
    # 1+2+3+4: DR's own charge, the wrestler's pose with the arms spread (R515), in the place of the base's gesture. It
    # answers his other moves from its frame 60, as the base's shorter one.
    OWN_CHARGE=True,
    # The second kick of d/f+3, 4 strikes with the toe: on his foot (R504), not the knee alone.
    TOES=True,
    # A reach for every DR move, as Jin, Paul and Devil Jin (design choice, 2026-12-24): his foot is shorter than DR's toe,
    # and the second hits of d/f+3, 4 and f+2, 2, 1 missed a standing opponent where DR's land. Measured by distance, it
    # brings most of his strikes nearer DR's own limit (f+2 2228 for DR's 2254, d/f+2 2226 for 2220).
    REACH=60,
    # The opponent answers the tackle and the rope throw's hold (b+1+2), as in DR (R505).
    VICTIM_ANSWERS=True,
    # His two entrances (173 and 158 frames) kept him still into the fight: their last 150 frames (R507).
    ENTRANCES_IN_TIME=True,
    # Both end off his place: moved whole onto it, else his planted feet slid sideways into his stance (R511).
    ENTRANCE_OFF_PLACE=100,
)

# The animation fit (tools/psp/dr_convert.py calibrate): on the common pairs, not on his sheet's identical moves.
# His sheet has 7 of them, and two are not the same motion in DR (3 and d+3+4, 2: 38 and 21 degrees off under
# any fit): fitted on the 7 his skeleton sat 4.4 degrees off everywhere and his root 14 units off; on the
# common pairs 0.2 degrees and 0.1 unit (measured 2026-12-06).
DR_CONVERT = dict(FIT_ON='common')

# tools/t5/move_sheet.py.
MOVE_SHEET = dict(FIGHTERS=('King', 'king', 'King'))

# tools/ttt1/combos.py: his square of the Practice grid (Tekken 3 number).
COMBOS = dict(DR_NATIVE=3)

# tools/dr_setup.py: his COMMAND LIST row by row, on the model of his Tekken 3 list (2026-12-18 design choice):
# its moves DR has, in its order, attacks then throws, with its [Throw] tags. In the places of the two attacks
# DR does not have, DR moves: Rolling Elbow (K's Flicker's command, f, f+2) and Konvict Kick (Knockout Punch's).
# Tekken 3's third missing move, Falling Headlock, has no place: the screen holds 416 bytes.
DR_SETUP = dict(MOVELIST=(
    'Palm Attack', 'Rolling Elbow', 'Black Bomb', 'Shoulder Tackle', 'Head Spinner', 'Leg Breaker', 'Jaguar Lariat',
    'Moonsault Body Press', 'Disgraceful Kick', 'Konvict Kick', 'Deadly Boomerang', 'Frankensteiner',
    'Giant Swing [Throw]', 'Figure Four Leg Lock [Throw]', 'Knee Bash [Throw]', 'Muscle Buster [Throw]',
    'Throw Away [Throw]', 'Arm Breaker [Throw]', 'Ultimate Tackle'))
