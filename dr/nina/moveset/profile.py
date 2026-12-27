"""Nina's DR moveset in development: her entries in the shared DR tables (tools/dr_profile.py fill())."""

# The pack builder's tables (tools/psp/dr_v2/assemble.py reads DR_CHARACTER, MOVE_SCRIPTS).
DR_PACK = dict(
    # 5: in her file only the entries under 143 5 lead to moves of her own (Ni_koplp00, Ni_shorp00, Ni_sdsyrk00,
    # Ni_sdtsuki, Ni_2hitlprk), and DR's table of moveset numbers reads 5 Nina. Her voice lines' container is 5 too.
    DR_CHARACTER=5,
    # The ids of her moves' event scripts (timed sounds): 2750 on. 147 of her moves have timed sounds (Heihachi: 113
    # moves for 142 ids, King: 342 for 522), so she needs some 200 ids. 2750 to 2999 is clear of every pack made (TTT1
    # 1025 to 1682, King 1700, Devil Jin 2400, Heihachi 2600 to 2741, Jin and Paul 3700) and of the ids from 3000 on,
    # kept for the next characters; the engine's table holds 4096.
    MOVE_SCRIPTS=2750,
    # The reach of her hits, as Jin's, Paul's and Devil Jin's. Measured on 2026-12-23 against DR: without it d/b+1+2 misses at
    # nearly every distance and six of nine commands fall short; 90 is no nearer to DR (4 gains a step, 3 loses one).
    REACH=60,
    # 1+2+3+4 (the charge) ahead of her throws in the stance's list, as in her DR file and in TTT1 (R502): without it 1+3 took it.
    FOUR_BUTTONS_FIRST=True,
    # Her charge (1+2+3+4) from the gesture's first frame, her hands red with it, and for DR's 150 frames (R513): the engine
    # armed it at the gesture's end (design choice of 2026-12-24).
    CHARGE_FROM_START=True,
    # The point her Evil Mist strikes from (Ni_DVLKiss, active 21 to 30): no bone; the engine's cloud has it (R503).
    MIST_POINT=0x7A,
    # 19 of her kicks strike with the toe (4, d+2, 4, b+1+4's second hit...): on their foot (R504), else the knee alone struck.
    TOES=True,
    # DR's playback speed, baked into the clips: her f, f+2 holds both fighters some ten frames as it grabs (Finish_n, Finish_y),
    # and the punch of d/f+3, 2 (Ni_lkrp00) plays a quarter faster.
    PLAYBACK_SPEED=True,
    # The opponent answers the ripostes of her parries (f+1+3 on a left punch, f+2+4 on the others), as in DR (R505).
    VICTIM_ANSWERS=True,
    # Her second entrance (Ni_Start_B, 251 frames) kept her still 101 frames into the fight: its last 150 frames (R507).
    ENTRANCES_IN_TIME=True,
    # Her first entrance (Ni_Start_A) ends 163 units off her place: moved whole onto it, else she slid sideways into her stance (R511).
    ENTRANCE_OFF_PLACE=100,
    # Her win poses are filmed close, and her TTT1 body's rigid upper arms stood in points over her collar: her shoulders go
    # down until the arms' tops are 30 units under it (R512; design choice of 2026-12-24, over a softer 5).
    WIN_SHOULDERS=30,
)

# The animation fit (tools/psp/dr_convert.py calibrate): on the common pairs, not on her sheet's identical moves.
# Her file has the eight pairs: fitted on them her skeleton sits 0.2 degrees off (each pair 0.2 to 0.3), her root's
# scale 1.000; on her sheet's 11 identical moves 21.9 degrees, unusable (measured 2026-12-23).
DR_CONVERT = dict(FIT_ON='common')

# tools/ttt1/combos.py: her square of the Practice grid (Tekken 3 number).
COMBOS = dict(DR_NATIVE=5)

# tools/dr_setup.py: her COMMAND LIST, on the model of her own Tekken 3 list, chain throws included: its 8 strikes (Sadistic
# Cupid in the place of the Panther Claw, whose command it took), four moves new in DR, then the same throws. 416 bytes of
# the 416 the screen reads: the Neck Crusher and the Leg Stretch Arm Lock are on one line each, "From 2 4".
DR_SETUP = dict(MOVELIST=(
    'Sadistic Cupid', 'Double Slap', 'Shut Up', 'Lift Shot', 'Spiral Explosion', 'Bad Habit', 'Geyser Cannon Combo',
    'Heel Slicer', "Siren's Kiss", 'Ivory Cutter', 'Shockwave Palm', 'Hellbringer', 'Elbow Smash [Throw]',
    'Backhand Slap (1) [Chain Throw]', 'Triple Slaps (2) [Chain Throw]', 'Betrayer (3) [Throw]',
    'Twisted Nightmare (4) [Chain Throw]', 'Neck Crusher [Chain Throw]', 'Leg Stretch Arm Lock [Chain Throw]',
    'Arm Break (5) [Chain Throw]', 'Double Arm Break [Chain Throw]', 'Falling Arm Break [Chain Throw]'),
    MOVELIST_WORDS=True)

# tools/t5/move_sheet.py.
MOVE_SHEET = dict(
    FIGHTERS=('Nina', 'nina', 'Nina'),
    # DR's paths written as Tekken 3's and TTT1's, so that each move stands beside its own twin. Her while-rising moves
    # are DR's d, f, 1 to 4 and Tekken 3's u, u+1 to 4 (u, u+3: the Spider Knee), while d, f, 3 and 4 there are the Bad
    # Habit and the Kneel Kick (f,f, f+3 and f+4). Sequences read as another command: the Spider Knee's b, f+3, the
    # Hellbringer (d,d/f,f+1), the Elbow Smash (d/f, d/f+1) and the Evil Mist.
    RENAME=(('d, f, 1+2', 'd, f, 1+2'), ('d, f, 3+4', 'd, f, 3+4'), ('d, f, f+3', 'd, f, 3'), ('d, f, f+4', 'd, f, 4'),
            ('d, f, 1', 'u, u+1'), ('d, f, 2', 'u, b+2'), ('d, f, 3', 'u, u+3'), ('d, f, 4', 'u, u+4'),
            ('d, f, d,d/b,b+3', 'd, f, N,d/b,N,d/b+2+3'), ('N,f,d,d/b+1', 'N,b,N,f+3'),
            ('2,N,N+1,N,N+1+2,N,N+1+2+3', 'N,d/f,N,d/f+1'), ('b, d,d/b,b,u/b,u,u/f,f+1+2', 'd,d/f,f+1'),
            ('d,d/b,b,u/b,u,u/f,f+1+2', 'd,d/f,f+1')))
