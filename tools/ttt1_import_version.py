"""Version of what the TTT1 import produces, and how an installed roster catches up.

RULE: any change to the import that changes its output files (a converter fix,
a new piece, a new capture, a retrofit) increments TTT1_IMPORT_VERSION and adds
its entry to UPDATES. Without it, existing installs never get the change: the
setup only imports again when the installed roster is older than this version.

tools/ttt1_setup.py writes the stamp (import-version.txt) into
workspace/ttt1-import/roster once a full import is staged; the build copies the
roster, stamp included, to build-release/mods/ttt1. A roster without a stamp
predates the stamp: version 0.

Kept free of other imports: launcher/setup_backend.py reads it at every start.
"""
from pathlib import Path

TTT1_IMPORT_VERSION = 39
STAMP = 'import-version.txt'

# Update steps (implemented in tools/ttt1_setup.py, update_step): name ->
# (needs, what the setup log and window say). needs 'roster': works on the
# roster alone, so on a copy of build-release/mods/ttt1 once workspace/ is
# deleted; 'workspace': needs the import's work files (the ROM regions and the
# captures under workspace/ttt1-import), then the roster is staged again.
STEPS = {
    'hands': ('roster', "Guests' hand poses"),
    'devil-jin': ('workspace', "Devil Jin's model and moves"),
    'panda-tiger': ('workspace', "Panda's and Tiger's portraits"),
    'devil-kick': ('workspace', "Devil's Kick costume (purple model)"),
    'accessories': ('workspace', "Guests' tails, hair and other swinging pieces"),
    'tarzan-crash': ('workspace', "Event scripts: the Jacks' Tarzan crash, Heihachi's"),
    'jin-omen': ('workspace', "Jin's Omen (moves and Devil mark)"),
    'hand-fists': ('roster', "Guests' fists (Baek, Lee, Armor King, Ganryu)"),
    'mist': ('roster', "The poison mist of Nina's, Anna's and Yoshimitsu's TTT1 moves"),
    'half-welds': ('workspace', "Guests' joints (welds on whole vertices)"),
    'unknown-wolf': ('workspace', "Unknown's wolf spirit and its glow"),
    'hit-effect-64': ('workspace', "Strong-hit effects in 64 x 64 (TTT Hitspark)"),
    'native-limbs': ('roster', "Ogre's and True Ogre's left-arm and horn hits (ws2, WS f+2 sparks)"),
    'unknown-hilt': ('workspace', "The hilt of Unknown's blade (Yoshimitsu's and Kunimitsu's moves)"),
    'hit-effect-64-more': ('workspace', "Throw spark, knockdown smoke and poison mist in 64 x 64 (TTT Hitspark)"),
    'exact-welds': ('workspace', "Guests' knees and other joints (exact welds)"),
    'ui-hd': ('workspace', "Guests' portraits and grid tiles: truer colours, the portrait's fade, and HD above x1"),
    'native-models': ('workspace', "Tekken 3's own fighters on their TTT1 arcade models"),
    'native-movelists': ('roster', "Kuma's, Ogre's, Gun Jack's and True Ogre's TTT1 move lists in Practice"),
    'waist-faces': ('workspace', "Guests' and Tekken 3's fighters' waists on their TTT1 models"),
    'tetsujin-name': ('workspace', "The announcer calling Tetsujin's name"),
    'cache-welds': ('workspace', "Joints of the guests and of Tekken 3's fighters on their TTT1 models, faces"),
    'tetsujin-weapons': ('workspace', "Tetsujin's sword and dagger (Yoshimitsu's and Kunimitsu's moves)"),
    'window-kinds': ('roster', "Lows pass under Yoshimitsu's Flea and the other TTT1 low crushes"),
    'tetsujin-tail': ('roster', "Tetsujin's tail (Roger's and Alex's moves)"),
    'hand-rest': ('roster', "Unknown's open hands at rest, whatever style she takes"),
    'spring-pieces': ('workspace', "Skirts, coat tails and hair that swing on their own (TTT1 models)"),
    'guest-engine': ('roster', "Guests' VS colours, Tekken Force bosses, hidden bosses and fist glows, in their own files"),
    'guest-hit-limbs': ('workspace', "Guests' hits with their swinging pieces (Roger's tail)"),
    'tetsujin-donors': ('workspace', "Tetsujin's movesets: Wang's among those he draws"),
    'training-combos': ('roster', "COMBO TRAINING: the 10 hit combos that were missing"),
    'name-plates': ('roster', "Name plates above the life bars: JACK-2's -2, P.JACK's period, KAZUYA's Z, DEVIL's V"),
    'native-voices': ('workspace', "Tekken 3's own fighters' Tekken Tag Tournament voices, on their TTT1 moves"),
}

# What brings a roster from version n - 1 to n: its update steps, in order, or
# None when only a new import does (new MAME captures, a converter change that
# needs them). Each step is idempotent.
UPDATES = {
    # 1: the first stamped import. Since v1.1.3: TTT1 movesets of Kuma, Ogre,
    # Gun Jack and True Ogre and Unknown's final-fight spark (new captures),
    # lasers, Jacks haywire, costume faces, Unknown's costume 2 (converter),
    # hands, wings, Panda and Tiger, juggle aliases 0x128B/0x128C (B07),
    # Jack-2's and P.Jack's metallic hit sounds, Lee's thigh welds, Tetsujin's
    # gold model, the whole strong-hit effect with its fade-out (#14).
    # Captures already made are reused.
    1: None,
    # 2: Devil's Kick costume takes the game's own model (253, purple Devil)
    # instead of costume 1's (175), whose UVs missed its texture.
    2: ['devil-kick'],
    # 3: springs of the accessory bones (tails, hair, skirts, coat tails) from
    # the arcade's table, one .acc per costume (F03).
    3: ['accessories'],
    # 4: an event script entry behind the previous one is left out, not the
    # rest of the script (both engines skip it and go on): the Jacks' Tarzan
    # win pose (script 490) ends on its crash, Heihachi's 410 / 411 (B50).
    4: ['tarzan-crash'],
    # 5: Jin's Omen on his TTT1 moves (Force, then 2,2,3): the partner rule
    # kept for his moveset, and the Devil mark for his Tekken 3 face.
    5: ['jin-omen'],
    # 6: the fist is TTT1's 17th hand pose, not the last: Baek, Lee and Ganryu
    # have an 18th, Armor King an 18th and a 19th, an open hand after the
    # progression, and fought with flat hands (convert.hand_steps).
    6: ['hand-fists'],
    # 7: the mist's virtual limb 25 (Nina's Evil Mist, Yoshimitsu's Poison
    # Breath, a shared record of Nina's and Anna's) kept as a marker for T3's
    # own effect limb 25, instead of limb 0 (B65).
    7: ['mist'],
    # 8: a weld on a whole vertex (TTT1 weights 16 and w) became a copy of it in
    # the converter: the joint followed one bone only (Michelle's third costume:
    # her shorts' hem stayed on her hips, B70). The writing row now drops a half
    # of it for the reader, a PS1 8/8 weld, when w >= 5 (convert.half_welds).
    8: ['half-welds'],
    # 9: Unknown's wolf spirit (TTT1 model 114) and its light effects
    # (archive 06), drawn behind her in every fight (F08, GH#42).
    9: ['unknown-wolf'],
    # 10: the strong-hit effect also in TTT1's 64 x 64 (<Name>-TTT1-hiteffect64.hfx),
    # the guests' and Tekken 3's own cast's, drawn from the upper VRAM half by the TTT
    # Hitspark mod; the 32 x 32 pack stays the fallback (F12, GH#112).
    10: ['hit-effect-64'],
    # 11: Ogre's and True Ogre's TTT1 limb 19 (left-arm moves, ws2 and WS f+2
    # among them) read on their Tekken 3 model: Ogre's left hand 6, True Ogre's
    # arm tip 19, not the converted TTT1 model's bone 20 (empty on Ogre: hit and
    # spark at the arena's centre; True Ogre's tail: at his feet). True Ogre's
    # limb 23 (Buffalo Horn, Demon's Feast) stays his horn tip 23, not his hips 0.
    # B106, GH#152.
    11: ['native-limbs'],
    # 12: the hilt of Unknown's glowing blade, which TTT1 draws by code (0x801042B0)
    # on Yoshimitsu's and Kunimitsu's moves: its quads and points from the ROM, its
    # image kept by the texture packer, one .hilt per costume (B107, GH#150).
    12: ['unknown-hilt'],
    # 13: TTT1's throw spark, knockdown smoke and poison mist in 64 x 64 for the
    # TTT Hitspark mod (Throw-, Smoke-, Mist-TTT1-hiteffect64.hfx, F22).
    13: ['hit-effect-64-more'],
    # 14: a TTT1 weld with free weights (14/2, 12/4...) became the PS1's 8/8: Devil's
    # calves were pulled into his thighs (B145). Both vertices are now scaled about
    # the joint, which makes the 8/8 weld exact in any pose (convert.exact_welds).
    14: ['exact-welds'],
    # 15: the guests', Panda's and Tiger's interface packs again: palettes by
    # k-means in Lab (the median cut turned small coloured parts such as Angel's
    # and Ganryu's eyes to skin), the portrait's colours with the semi-transparency
    # bit (the selector's fade, as the stock portraits), and beside them the grid tile in 64 x 116 and
    # the portrait in 168 x 252 15-bit colour (<Name>-T3-tile-hd.bin,
    # -portrait-hd.bin), drawn from the upper VRAM half above native resolution (F28).
    15: ['ui-hd'],
    # 16: Tekken 3's own fighters on their TTT1 arcade models (F32): each
    # selection button's slot of tools/data/ttt1_native_models.json converted
    # from the ROM regions (tools/ttt1_native_model.py), as
    # <Name>-Native-TTT1-arcade-P<1..5>; the guests' files are unchanged.
    16: ['native-models'],
    # 17: the arcade's accessory bound of mode 1 (accessory_bound_target): a
    # swinging bone does not turn past the direction of a point of another bone.
    # The .acc carries the bound's sign weights (table 0x8019E22C) in its spare
    # halfword, and the converter keeps those bones on a swinging part of their
    # own (convert.convert(keep=...)): Heihachi's right coat panel (LK, RK) was
    # baked onto the left one and went into his right thigh on Tekken 3's kicks.
    # Only natives use mode 1 (Heihachi P2 / P4, Eddy P1, Xiaoyu P5): the
    # guests' files are unchanged.
    17: ['native-models'],
    # 18: Mokujin's wooden sword on Yoshimitsu's moves (F32 E5): TTT1 draws it
    # by code from 20 points and 18 quads of its own atlas (tools/ttt1/stick.py);
    # the packer keeps that image, and a .stick goes beside each Mokujin model
    # (Mokujin-Native-TTT1-arcade-P1 / P2 / P3 / P4 / P5). Nothing else changes.
    18: ['native-models'],
    # 19: Practice's COMMAND LIST for Kuma, Ogre, Gun Jack and True Ogre on their
    # own TTT1 moves (Kuma-, Ogre-, Gunjack-, Trueogre-TTT1-movelist.bin, from
    # tools/data/wiki): tools/ttt1/movelist.py was only given the guests, so they
    # showed Tekken 3's list. Nothing else changes.
    19: ['native-movelists'],
    # 20: Anna's LP and LK models (slots 36 / 37): her dress panel 26 read
    # buffer cells that piece 24 leaves just before it on the cabinet; baked
    # into the right shin, 24 is drawn much earlier, the cells were overwritten
    # and the panel's top hung from her right shoulder (B153, GH#201). Those
    # values now go through the cache (convert.stale_buffer_reads, route_stale).
    # Only Anna-Native-TTT1-arcade-P1 / P2 change.
    20: ['native-models'],
    # 21 (B157, GH#199): Unknown's wolf again. Its glow
    # pack takes TTT1's whole tables (A 36, B 45, C 36 images, C at full size), which the
    # runtime uploads frame by frame (pack version 2), and its model loses the double faces
    # the converter gives a guest's pelvis and legs (convert(double_sided=False)): its
    # back's inner faces showed through the ribs of its belly.
    21: ['unknown-wolf'],
    # 22 (B160, GH#210): the converter's double faces (Lee's knee, 3) only
    # on welds that touch a leg. The pelvis's waist welds (to the chest, or between the pelvis's
    # two meshes) gave it double faces too, drawn at their depth rank: the inside of Hwoarang's
    # jacket (LP, RP) showed over his belly. Guests' and natives' pelvis rows change.
    22: ['waist-faces'],
    # 23 (F37): Xiaoyu's hidden costume, the
    # cabinet's variant 7 (model 85, its random cell's one time in six), as
    # Xiaoyu-Native-TTT1-arcade-P8 (F37); no button picks it.
    23: ['native-models'],
    # 24 (B173, GH#225): Tetsujin's name, which TTT1 splices from three driver samples
    # (driver sound 0x120, tools/ttt1/sfx.py NAME_RAW), in each of its sound
    # packs (index 1025). Nothing else changes.
    24: ['tetsujin-name'],
    # 25 (B176, GH#228): the converter's exact welds (14) on the cache's welds
    # too: a weld of free weights (12/4, 4/12) to a vertex left in the cache became the PS1's 8/8,
    # so Xiaoyu's right thigh (punch models) stuck to her pelvis and her knees bent wrong. Guests'
    # and natives' models change. The natives' faces too: Xiaoyu's gold LK costume, Lei and Anna
    # shut their eyes with a closed-eye image (tools/data/ttt1_native_models.json, eyes_shut).
    25: ['cache-welds'],
    # 26: Tetsujin's and Kinjin's sword and dagger on Yoshimitsu's and Kunimitsu's moves, which
    # TTT1 draws by code for body 15 (tools/ttt1/stick.py, B177, GH#223): their .stick holds the
    # sword then the dagger; model and textures unchanged.
    26: ['tetsujin-weapons'],
    # 27: a record's window kind (attributes bits 11..15) renumbered from TTT1's
    # to Tekken 3's: TTT1's 13, the low crush (Yoshimitsu's Flea, u+1+2: a low
    # passes under him), is T3's 12; T3 read it as 13 and every low hit him on his
    # sword (B179, GH#221). tools/ttt1_retrofit_window_kinds.py.
    27: ['window-kinds'],
    # 28: Tetsujin's and Kinjin's tail on Roger's and Alex's moves (tools/ttt1/tail.py,
    # GH#223): the shapes of Mokujin's in Tekken 5 DR, the body's
    # reflection tile; written from their .stick, which the roster now stages too.
    28: ['tetsujin-tail'],
    # 29 (B194, GH#248): Anna's faces on her TTT1 models. The cabinet's tables give her slots no
    # flag A / B expression (tools/data/ttt1_native_models.json, face_flags): she now shows pain on
    # a hit and shuts her eyes as Tekken 3's board does. Slot 106 (RP) gets its .face: its 16 x 48
    # face is the top of 16 x 64 images (texpack._holds_face). Only Anna's native files change.
    29: ['native-models'],
    # 30 (B196, GH#253): Jin's TTT1 models keep their plain and tattooed foreheads whole and
    # in place (texpack faces), and their .face ends with the forehead's expression 5 and
    # images: the Omen's Devil mark on his forehead, as the cabinet copies it (80104C64).
    # Only Jin's native files change.
    30: ['native-models'],
    # 31 (B195, GH#246): the front panel of Anna's LP and LK dresses (slots 36 / 37), which the arcade aims
    # by hand at a point between two joints (0x80163B68, 0x8016470C) after the spring: the
    # .acc gives it as mode 3 (tools/ttt1/accessories.py AIMED). On the spring alone it stuck
    # out of her hips, stiff, when she lay on the floor (B195, GH#246). Only the .acc of
    # Anna-Native-TTT1-arcade-P1 / P2 change.
    31: ['native-models'],
    # 32 (B199, GH#259): a piece the arcade swings, put on row 25 / 26 when the model has more
    # pieces than the four accessory parts PS1 draws, keeps its own bone, 22 / 23, instead of being
    # baked into its host's: it no longer turns with its neighbour around the neighbour's joint
    # (Xiaoyu's school skirt and hair, Heihachi's coat tail, Julia, Anna, Michelle...). The .3dm
    # of those models and their .acc (six entries, then the bones 22 / 23 hang from) change,
    # guests' and natives'.
    32: ['spring-pieces'],
    # 33 (B223, GH#282): the hand pose the game asks for at rest (a new move without damage, the
    # frames before a hit) is the guest's own, TTT1's table by model (0x80194458, hand_rest in
    # tools/data/ttt1_characters.json): Unknown's open hand, not the fist of Jin's model, which
    # she kept after any move of a style whose moves do not open it again (Xiaoyu's, Paul's...).
    # guests.txt's fourth column gets a third letter; no model changes.
    33: ['hand-rest'],
    # 34: what the game read of each guest from tables of its own (the VS screen's tint, the
    # Tekken Force bosses, Devil's, Angel's and Unknown's place as hidden bosses, the fist reach
    # of the Supercharge's glows, Unknown's TTT stage) comes from tools/data/ttt1_characters.json,
    # as a DR character's from its engine.json: <Name>-TTT1-engine.txt beside its files. The
    # values are the same; the game keeps the old table for a catalogue without those files.
    34: ['guest-engine'],
    # 35 (B235): the guests' move packs hit with the bones of their models. Version 32 put the
    # pieces the arcade swings on their own bones, 22 / 23, and its step converted the models
    # again but not the move packs, which kept the old host bone: Roger's tail moves hit at bone
    # 19, one segment short of the tail tip (bone 22) a new import gives them. Each record's
    # accessory limbs are made again from its TTT1 record (tools/ttt1_retrofit_hit_limbs.py),
    # and every later step that converts a guest's models again does the same.
    35: ['guest-hit-limbs'],
    # 36 (B239, GH#294): Wang among the movesets Tetsujin draws at each round. The cabinet's draw
    # (0x801293F0) allows every code of the ROM mask 0x8001EC1C but 14, 15, 20, 29 and 33: Wang's
    # 24 is in it, but Tetsujin's donor list in tools/data/ttt1_characters.json predated Wang's
    # import. The step imports the donors the list names and the catalogue lacks (Tetsujin@Wang:
    # combat, tables, idle, sounds, move list, combos) and writes Tetsujin-TTT1-donors.txt again.
    36: ['tetsujin-donors'],
    # 37 (B250, GH#297): the 10 hit combos of Tekken Tag Tournament's own command list that COMBO
    # TRAINING lacked on the TTT1 moves (Xiaoyu's, Hwoarang's and Eddy's two, some of Jin's, Law's,
    # Heihachi's, Yoshimitsu's, Nina's and the Jacks'), measured since (tools/data/combos). Only
    # the <Name>-TTT1-combos.bin packs change; a game older than COMBO_MAX 9 leaves out a pack of
    # more than 7.
    37: ['training-combos'],
    # 38 (B254): the name plates' glyphs that the disc's name font lacks (tools/ttt1/glyphs.py) had
    # their whole cell in the outline's colour, a dark block from top to bottom behind the "-2" of
    # JACK-2, the "." of P.JACK, the Z of KAZUYA and the V of DEVIL. Their outline now hugs their
    # ink as the disc's letters' does; the period is the disc's own (DOCTOR B.'s plate), the dash
    # and the 2 are drawn again with the font's shades. Only the <Name>-T3-name.4bpp plates change
    # (Jin-T3-devil-name.4bpp too), from each guest's <Name>-T3-label.txt.
    38: ['name-plates'],
    # 39 (F53, GH#300): Tekken 3's own fighters speak with their cabinet voices on their TTT1
    # moves (tools/ttt1_native_voices.py): one <Name>-TTT1-voices.juv per voice table, Panda's
    # among them. Tekken 3 lacks some of those recordings (the shout of Jin's d/b+1) and played
    # another cry of its own for them. Files are added, none changes; a game older than them
    # does not read them well: Panda and Mokujin would take the voices of the moves' owner.
    39: ['native-voices'],
}


def read_stamp(folder):
    """The import version of a roster; 0 without a readable stamp."""
    try: return int((Path(folder) / STAMP).read_text(encoding='utf-8').split()[0])
    except (OSError, ValueError, IndexError): return 0


def write_stamp(folder, version=TTT1_IMPORT_VERSION):
    (Path(folder) / STAMP).write_text(f'{version}\n', encoding='utf-8')


def update_steps(installed, current=TTT1_IMPORT_VERSION, updates=None):
    """The steps from `installed` up to `current`, in order and without
    repeats; None when one version on the way needs a new import."""
    updates = UPDATES if updates is None else updates
    steps = []
    for version in range(installed + 1, current + 1):
        more = updates.get(version)
        if more is None: return None
        steps += [s for s in more if s not in steps]
    return steps
