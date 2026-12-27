"""Jin's DR moveset: his entries in the shared DR tables (tools/dr_profile.py fill())."""

# tools/psp/dr_pack.py (each table's meaning is written there).
DR_PACK = dict(
    NAMES=True,
    REORDER=True,
    # A reach for every DR move (design choice, 2026-10-28): Jin's 1, 2, 4's 2 passed 340 from the opponent's chest
    # sphere (radius 300) where DR's lands; 60 brings 1, 2, 4 to DR's 3 hits.
    REACH=60,
    # u/f+1+2 (Jz_front_n, the victim's property 0x803C, his life read in PPSSPP): 2, 2, 2, 2, 4 then 28, 40 in
    # all (Tekken 3 dealt 40 at once on frame 191); u/b held (Jz_front2_n) ends on 30, 42 (the pack had 30).
    THROW_HITS={'Jz_front_n': ((51, 2), (52, 2), (53, 2), (54, 2), (65, 4), (171, 28)),
                'Jz_front2_n': ((51, 2), (52, 2), (53, 2), (54, 2), (65, 4), (171, 30))},
    # His pack had its jump attacks on copies of ground moves, which do not vote, and its reactions were
    # validated so (B193).
    JUMP_UNVOTED=True,
    MOVE_SCRIPTS=3700,
    # WS+3 and Black Out, and all DR's follow-ups off the sheet (design choice, 2026-10-31).
    DEEP_FOLLOWUPS=True,
    # Jin is 9 (read at +0x3E in PPSSPP): his u/f+1+2 throw (Thrmv_B2_00) is 143 9 from the jump's take-off, the
    # 151 0 moves of move_sheet.PLAYED (u/f+2, u+2) come in through it too.
    DR_CHARACTER=9,
    # Complicated Wire is stored N,d/f,N,d/f+2+4 (from the walk back), DR takes d, d/b, b+1+3 (the wiki's, filmed
    # in PPSSPP). Evil Intent is stored 3+4,N,N+1+2.
    COMMANDS={'Thrmv_B1_L0': 'd,d/b,b+1+3', 'Jz_karate01': 'N,b,N,f+2'},
    NO_TTT1=True,
    # Mental Alertness 2 (b+1), Mental Alertness 1 (1+3+4), Power Stance (b+1+2), in DR's order on b+1+2: Power
    # Stance first. Lingering Soul Omen and its Soul Rage moves are left out (design choice, 2026-10-26).
    STANCES=('Jz_zettai_0', 'Jz_hadohB00', 'tac02xk'),
    # 1+2+3+4 (the charge) ahead of his throws in the stance's list, as in his DR file and in TTT1 (R502): without it his 1, 2, 3 took it.
    FOUR_BUTTONS_FIRST=True,
    # The charge from the gesture's first frame and for DR's 150 frames (R513): the engine armed it at the gesture's end.
    CHARGE_FROM_START=True,
    # The opponent answers the tackle, as in DR (R505).
    VICTIM_ANSWERS=True,
    # His entrance Jz_Start_B (174 frames) kept him still into the fight: its last 150 frames (R507).
    ENTRANCES_IN_TIME=True,
)

# tools/t5/move_sheet.py.
MOVE_SHEET = dict(
    FIGHTERS=('Jin', 'jin', 'Jin'),
    # His crouch dash (f, N, d, d/f in DR, the motion Tekken 3 has too) is reached by the paths only from Mental
    # Alertness 2 (b+1) then d/f, its moves named 'b+1, d/f, 1'... for what is f,N,d,d/f then 1. Complicated Wire
    # and Evil Intent (Jz_karate01, b, f+2, 1, 2 in the wiki's list, written N,b,N,f+2 in Tekken 3 and TTT1) as
    # COMMANDS above.
    RENAME=(('b+1, d/f, ', 'f,N,d,d/f, '), ('b, N,d/f,N,d/f+2+4', 'd,d/b,b+1+3'), ('3+4,N,N+1+2', 'N,b,N,f+2')),
    # u/f+2 (Jz_yokerp) and u+2's jump (sJUMP_00H, then its punch Co_jprp03H), both played in DR (2026-10-31).
    # Not every 151 entry: his plain jumps are 151 too, and taking them remapped his crouch-dash moves.
    PLAYED={'Jin': ('Jz_yokerp', 'sJUMP_00H')},
)

# tools/ttt1/combos.py: his square of the Practice grid (Tekken 3 number).
COMBOS = dict(DR_NATIVE=9)

# tools/dr_setup.py: the wiki's moves the pack leaves out (Lingering Soul Omen and its Soul Rage moves).
DR_SETUP = dict(LEFT_OUT=('Soul',))
