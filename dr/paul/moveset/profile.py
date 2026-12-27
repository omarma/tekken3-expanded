"""Paul's DR moveset: his entries in the shared DR tables (tools/dr_profile.py fill())."""

# tools/psp/dr_pack.py (each table's meaning is written there).
DR_PACK = dict(
    NAMES=True,
    # reorder() since 2026-10-31 (design choice: DR's follow-ups on a hit, Demolition Man, come with it).
    REORDER=True,
    # What reorder() adds: his d+4 hits on 14, DR's on 15; Demolition Man; Incomplete Somersault landing face down.
    LATE_REORDER=True,
    # The reach of every DR move, Jin's and Devil Jin's (design choice, 2026-10-28); his pack was validated on
    # 2026-10-26, before the reach existed, and takes it since 2026-11-25.
    REACH=60,
    # Demolition Man's last hit sent the victim 1860 in DR (he landed 3600 from Paul, 2000 in Tekken 3; 2026-10-31).
    AIR_PUSH=('Pl_raklpW', 'Pl_raklp'),
    # The push of his launchers (f,f, 3: 48 frames) ends as DR's does, when the victim is hit again in the air (R514,
    # 2026-12-24). Left running, a juggle's last hit fell short (Command List demo 79: 3 hits of 4).
    AIR_HIT_ENDS_PUSH=True,
    # Demolition Man (its just frame), Incomplete Somersault and Down Strike (2026-10-31).
    DEEP_FOLLOWUPS=True,
    # Event scripts of his DR moves' timed sounds (dr/paul/moveset/sounds.json).
    MOVE_SCRIPTS=3700,
    # 0: his side step's 1 and 3 (Pl_sdhzlp00, Pl_shiranui: SS+1 / SS+3 of the wiki's movelist) are 143 0.
    DR_CHARACTER=0,
    # Burning Spear (Pl_Fvlbo00) is stored N,f,d,d/b+1 as Devil Jin's Laser Cannon: DR takes b, f+1 (filmed
    # 2026-10-31; Tekken 3 played f+1 there). Push Away, stored as a 5-button chain.
    COMMANDS={'Pl_Fvlbo00': 'N,b,N,f+1', 'Thrmv_B2_00': 'N,f,N,f+1+2'},
    NO_TTT1=True,
    SIDE_STEPS=(('8003d344', '8003d378', 'sSTEP_01L'), ('8003d3ac', '8003d3e0', 'sSTEP_01R')),
    # 1+2+3+4 (the charge) ahead of his throws in the stance's list, as in his DR file and in TTT1 (R502): without it 1+3 took it.
    FOUR_BUTTONS_FIRST=True,
    # The charge from the gesture's first frame and for DR's 150 frames (R513): the engine armed it at the gesture's end.
    CHARGE_FROM_START=True,
    # The opponent answers the tackle, as in DR (R505).
    VICTIM_ANSWERS=True,
)

# tools/t5/move_sheet.py.
MOVE_SHEET = dict(
    FIGHTERS=('Paul', 'paul', 'Paul'),
    # Push Away (Thrmv_B2_00, f, f+1+2: DR's Command List demo 68) reads 1,N,N+2,N,N+4,N,N+3,N,N+1+2+3 (the "chain
    # throw" no pad brought out); Tekken 3 and TTT1 write it N,f,N,f+1+2.
    RENAME=(('1,N,N+2,N,N+4,N,N+3,N,N+1+2+3', 'N,f,N,f+1+2'),),
)

# tools/ttt1/combos.py: his square of the Practice grid (Tekken 3 number).
COMBOS = dict(DR_NATIVE=0)

# tools/psp/dr_v2/win_cameras.py: the opening shot of Win D passes by his raised arm, whose upper arm Tekken 3's model
# holds nearer DR's eye than DR's: the whole picture was his shoulder; 300 back to frame 18, none from 32 (2026-12-19).
WIN_CAMERA = dict(BACK={'Pl_Win_D': (300, 18, 32)})

# tools/psp/dr_camera.py: the just frame's late press, played with the just frame's take.
DR_CAMERA = dict(SHARED={'Pl_hazlp01': 'Pl_hazlpJST'})
