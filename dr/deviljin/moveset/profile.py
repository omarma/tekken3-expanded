"""Devil Jin's DR moveset: his entries in the shared DR tables (tools/dr_profile.py fill())."""

# tools/psp/dr_pack.py (each table's meaning is written there).
DR_PACK = dict(
    NAMES=True,
    REORDER=True,
    REACH=60,
    # Spinning Demon's 2nd hit sends the falling victim up on aDw_ym_y01L, Tekken 3's reaction_air dropped him face
    # up (review of 2026-10-31).
    AIR_OWN=('aDw_ym_', 'aDw_c_'),
    # 6, 7, 8 and 9 DR's 1+2, u+1+2, the flight's 1+2 and its dive (Cross Infernal Destruction) frame by frame
    # (measured in PPSSPP; the flight's sweeps down then up into the sky, which TTT1's Devil Blaster, type 2, did
    # not: 2026-10-30). Their beams: engine.json. 12 and 13 the 1+2 swept by d or u held in its frames 1 to 20
    # (Dv_beam_00L / R, Hellfire Blast aimed), their beams turning from the facing by up to 46 degrees as in DR
    # (DR's turns with the other sign: the two games' worlds mirror each other, L goes into the background);
    # without them the move played its animation with no beam and no hit (2026-12-18).
    LASERS={'Dv_beam_00': 6, 'Dv_beam_01': 7, 'Dv_beam_03': 8, 'Dv_beam_05': 9, 'Dv_Beam_n': 10, 'Dv_beam_dw': 11,
            'Dv_beam_00L': 12, 'Dv_beam_00R': 13},
    # His throw into the laser, Dv_Beam_n, burns the thrown fighter nine times, 40 in all (Tekken 3 dealt the
    # pack's 5 once as he landed).
    THROW_HITS={'Dv_Beam_n': ((61, 5), (66, 5), (71, 5), (76, 5), (81, 4), (112, 4), (122, 4), (127, 4), (132, 4))},
    # Infinite Power's levels push the victim in the air by DR's curve (condition 289), as Paul's Demolition Man:
    # the top level sent him far in DR (2026-11-25).
    AIR_PUSH=('Jz_boost_Lv1', 'Jz_boost_Lv2', 'Jz_boost_Lv3'),
    # Infinite Power, b+1+2.
    CHARGES=dict(command='b+1+2', start='Jz_zettai_0', charge='HEIHACHI_TEST', buttons=0x3,
                 levels=('Jz_boost_Lv1', 'Jz_boost_Lv2', 'Jz_boost_Lv3'), cancel='Dv_boost_00E'),
    # Dv_beam_04 turns at its frame 65 (Command List demo 13), so Cross Infernal Destruction (Dv_beam_05) faces the
    # opponent it flew over (2026-10-31).
    HEADING_TURNS=('Dv_beam_05',),
    # His 4~3.
    TWIN_WINDOWS=True,
    # Dj_Direct picks his wins; Dj_Win_B 404 and Dj_Win_D_n 301 frames are played faster; alias 1: DR's stance
    # (TTT1's 128 frames put him in a guard of their own between the win and the fight, 2026-10-30).
    CEREMONIES={0: 'Dj_Start_A', 1: 'Jz_sKAM00_', 2: 'Dj_Start_A', 0xd67: 'Dj_Win_A', 0xd68: 'Dj_Win_B',
                0xd69: 'Dj_Win_C', 0xd6a: 'Dj_Win_D_n', 0xd6c: ('Male_Rnd_Lose_01', 'lose01Lp')},
    # 0xB1..0xB3, his three lines.
    LINES=0xb1,
    # Win 2 (404 frames) with its whole line (2026-10-30).
    CEREMONY_WHOLE=('Dj_Win_B',),
    CEREMONY_SCRIPTS=4000,
    # The second chain's event scripts of his DR moves (tools/psp/dr_v2/sounds.py), apart from Jin's 3700 + n: both
    # fighters share the engine's 4096 ids, Jin against Devil Jin would mix them (2026-11-29).
    MOVE_SCRIPTS=2400,
    # His electric sparks: his stance's, walk's, Mukurowari...; Infinite Power's charge, 30 / 40 / 47 / 55; win 2's
    # fist (2026-10-30).
    DR_EFFECTS=True,
    # His 10-hit strings, Wind God Step's follow-ups (2026-10-30).
    DEEP_FOLLOWUPS=True,
    # 26 opens his Mukurowari from the jump and Ultimate Tackle from the side step.
    DR_CHARACTER=26,
    # Thrmv_B2_01 (the throw into the laser, Dv_Beam_n) is stored N,f,d+1, DR takes the half circle
    # f,b,d/b,d,d/f,f+1+2 (its Command List demo 75 and the sheet).
    COMMANDS={'Thrmv_B1_L0': 'd,d/b,b+1+3', 'Thrmv_B2_01': 'f,b,d/b,d,d/f,f+1+2'},
    # Devil Twister, SS+2, played Jin's TTT1 move (2026-10-31).
    NO_TTT1=True,
    # Devil Twister (Dv_meiouken) is N+2 from his step in DR, under condition 143 on him.
    SIDE_STEPS=(('8003d06c', '8003d0a0', 'sSTEP_01L'), ('8003d0d4', '8003d108', 'sSTEP_01R')),
    # His flight (3+4, then Dv_beam_02off: 1+2 Infernal Destruction, design choice of 2026-10-29).
    STANCES=('Dv_beam_02', 'Dv_beam_02off'),
    # 1+2+3+4 (the charge) ahead of his throws in the stance's list, as in his DR file and in TTT1 (R502): without it 1+3 took it.
    FOUR_BUTTONS_FIRST=True,
    # The charge from the gesture's first frame and for DR's 150 frames (R513): the engine armed it at the gesture's end.
    CHARGE_FROM_START=True,
    # The opponent answers the tackle, as in DR (R505).
    VICTIM_ANSWERS=True,
)

# tools/t5/move_sheet.py.
MOVE_SHEET = dict(
    # No native: Tekken 3's Jin for the T3 column, the easter egg's pack (Jin TTT1 with Devil's moves grafted,
    # tools/ttt1_devil_jin_moves.py) for the TTT1 one and as the DR pack's base.
    FIGHTERS=('Devil Jin', 'jin', 'DevilJin'),
    # His sequences read as another command: N,f,d,d/b+1 is the b, f+2 of his Laser Cannon (b, f+2, 1, 2, written
    # N,b,N,f+2 in Tekken 3 and TTT1, where Jin has it too); b,d,d/f,f+1+2 (Thrmv_B2_00) his Stonehead, f, f+1+2
    # (N,f,N,f+1+2 there: the DR take of f,f+1+2 played it); N,f,d+1 (Thrmv_B2_01) the half circle of the demo 91,
    # f, b, d/b, d, d/f, f+1+2 (not yet seen in DR: too long a motion for the bench's wall clock).
    RENAME=(('N,f,d,d/b+1', 'N,b,N,f+2'), ('b,d,d/f,f+1+2', 'N,f,N,f+1+2'), ('N,f,d+1', 'f,b,d/b,d,d/f,f+1+2'),
            ('b, N,d/f,N,d/f+2+4', 'd,d/b,b+1+3')),
)

# tools/dr_catalog.py: on Jin's TTT1 moveset (9) and in his arena (9), his hands following the attacks (DD).
DR_CATALOG = dict(ROW=('9', '9', 'DD'))

# tools/dr_setup.py: his move sounds start from TTT1 Jin's bank; his strong-hit lightning and laser images
# (tools/psp/dr_hitspark.py).
DR_SETUP = dict(SFX_BASE='Jin-TTT1-sfx.jus')

# tools/psp/dr_hitspark.py: his DR name, the effect's animation list and the vertex colour's tint; the laser's star
# and ribbon (list, tint).
DR_HITSPARK = dict(EFFECT=('Devil Jin', 0, (0xf, 0x6, 0x7)), LASER=((1, (0xf, 0x5, 0x8)), (2, (0xf, 0xf, 0xf))))
