"""The common rules of the body builder: what every fighter's body is made of, whatever the fighter.

They are Namco's rules for TTT1 as measured on its 119 models, kept to
what the engine draws (half welds only). A fighter's recipe (dr/<fighter>/model/body.json) may override the numbers
marked "recipe" ; it never changes the scheme.

Pieces and rows. One piece per animated bone, in the rows of the TTT1 file ; the engine draws them in this order,
which is also the order that decides which piece draws a shared polygon (the last one).

Limbs. A limb is a tube: rings of SIDES vertices across the bone. Along a two-bone limb (upper bone, lower bone):
    start   first ring of the upper bone (the piece above welds to it) ;
    mids    rings placed where the profile of DR's limb bends most (count: the budget) ;
    pre     last rigid ring of the upper bone, at PRE of its length ;
    joint   the ring of the elbow or knee, half on each bone, at JOINT of the upper bone's length ;
    post    first rigid ring of the lower bone, at POST of its length ;
    end     last ring of the lower bone: the wrist ring the hand borrows, the ankle ring or the hem of a trouser leg.
On Namco's Jin (slot 18) the right arm reads: rigid rings at 0.37, 0.61 and 0.84 of the upper arm, the elbow ring
at 0.94 (half welds, 6 vertices), forearm rings at 0.14 (a double ring: the edge of the gauntlet), 0.36 and 0.94
(the 6 vertices the hand borrows) ; every ring has 6 vertices.
"""

# piece -> (TTT1 rows, part of the two studies, side: D = the fighter's right, G = its left)
PIECES = {
    'chest': ((1, 2), 'torso', ''), 'pelvis': ((4, 6), 'pelvis', ''),
    'thigh_r': ((7,), 'thighs', 'D'), 'shin_r': ((8,), 'tibias', 'D'), 'foot_r': ((9,), 'feet', 'D'),
    'thigh_l': ((10,), 'thighs', 'G'), 'shin_l': ((11,), 'tibias', 'G'), 'foot_l': ((12,), 'feet', 'G'),
    'shoulder_r': ((13,), 'shoulders', 'D'), 'arm_r': ((14,), 'arm', 'D'), 'forearm_r': ((15,), 'forearm', 'D'),
    'hand_r': ((16,), 'hands', 'D'),
    'shoulder_l': ((17,), 'shoulders', 'G'), 'arm_l': ((18,), 'arm', 'G'), 'forearm_l': ((19,), 'forearm', 'G'),
    'hand_l': ((20,), 'hands', 'G'),
    'head': ((21, 22, 23), 'head', ''),
}
DRAW = [1, 2, 4, 6, *range(7, 24)]            # the engine's drawing order, in TTT1 rows

# Limbs: rows of the upper bone, the lower bone and the bone beyond ; DR parts a cut may cross ; the world direction
# the first vertex of a ring looks at (arms: up ; legs: forward), so that left and right rings mirror each other ;
# the girths of the build target that size each bone ; how far from the bone a cut looks (millimetres at scale 1).
LIMBS = {
    'arm': dict(rows={'D': (14, 15, 16), 'G': (18, 19, 20)}, pieces=('arm', 'forearm'),
                parts=('shoulders', 'arm', 'forearm', 'hands'), reference=(0.0, 1.0, 0.0),
                girths=('arm', 'forearm'), reach=230.0),
    'leg': dict(rows={'D': (7, 8, 9), 'G': (10, 11, 12)}, pieces=('thigh', 'shin'),
                parts=('thighs', 'tibias', 'feet'), reference=(0.0, 0.0, 1.0),
                girths=('thigh', 'shin'), reach=260.0, hem=('tibias',)),
}
# Numbers a recipe may override, per limb (recipe key "arm" / "leg").
# end : a fraction of the lower bone, or "hem" : the limb ends where its garment does (a trouser leg that hangs over
# the foot), on a cut of the lower bone's own part alone.
# cuff : the lower bone wears a garment of its own (a gauntlet, a boot leg : the DR objects that hold its part and
# nothing of the upper bone's). Then, as Namco doubles a ring at the edge of a gauntlet :
#   - the rings of the upper bone and of the joint are cut from what is not that garment (the skin of the elbow) ;
#   - the first ring of the lower bone sits `cuff_in` mm inside the place where the garment starts to go all the
#     way round the bone, and is cut from the garment alone : the edge of the garment stands off the joint ;
#   - a piece of the garment that reaches `cuff_reach` of the lower bone's length behind the joint without going
#     round the bone is not tube. A piece joined to nothing else (a horn laid back over the upper arm) is rebuilt
#     as a rigid solid of the lower bone's piece, with the outline DR gives it ; the object it is made of is
#     ornament and none of it widens a ring. What is left behind the edge (the pointed tongue of a plate that
#     covers the elbow) becomes a fan of four triangles drawn from both sides, from the edge ring to its tip :
#     rigid too, it stands away from the upper arm when the joint bends.
# opaque : the rings are cut from DR's opaque surface alone. What DR lays over it with alpha (a painted mark, a
# chain wound round an arm) is not surface: a ring cut around a loose chain swells the arm where the chain hangs.
# outline : 'girth', a ring is the cut's outline in the ring's directions, scaled to the outline's girth ; 'box', the
# rings of the upper bone (not the joint ring) are stretched instead to be as tall and as wide as the outline: a
# ring of six points has no point where an upper arm is widest (the biceps and the triceps, between two of its
# directions). 'boxall' : every ring of the limb, the joint ring and the lower bone's too (a trouser leg).
# root_mid : the root piece of the limb (the shoulder piece, between the trunk's socket and the ring at the shoulder
# joint) gets a loop of vertices of its own, halfway, each moved out to DR's skin (no farther than `root_mid_most`
# times its distance from the middle of the piece): a band of six flat quads 100 mm wide passes up to 36 mm under
# the round of a shoulder. TTT1's shoulder pieces have 14 vertices of their own.
# root_mid 'weld' : that loop is welded half to the trunk's piece and half to the root piece, as TTT1 welds a
# shoulder piece to the torso (9 welded vertices on average): each band takes half of the turn of the root's bone.
# root_two : the bands that hold a vertex of the root piece are drawn from both sides. Measured on Devil Jin (16
# poses, 6 views): a guard that brings the shoulder forward turns those bands inside out ; holes 0.99 % of the
# fighter's pixels without it, 0.96 % with the weld alone, 0.82 % with the bands of the root piece drawn from both
# sides. TTT1 seldom does it (1.1 % of shoulder polygons): its arms are rigid tubes that slide under the shoulder.
# start : a fraction of the upper bone, or 'parted' : the legs of a pair of trousers start a few millimetres under
# the lowest vertex of the garment on the middle plane of the body (where its two legs part).
# start_weld : the first ring is welded half to the root piece (TTT1's way) ; False: it is the limb's own, and the band
# from the trunk's loop to it takes the whole turn of the limb, as DR's long triangles do between its pelvis and its thigh.
# seams : the vertex of each ring nearest to a seam between two images of the limb's garment sits on that seam (with
# `phase`, the turn of the rings in degrees, chosen so that a vertex is near each seam): no face lies across two images.
# hem_foot : with end 'hem', the hem ring belongs to the foot's piece and the ring above it is half shin, half foot.
# hem_lid : the leg is closed under its hem by polygons that face down.
# same_sides : the middle rings chosen on the first side built serve the other side too.
# loops : such a layer that goes all the way round the upper bone and stands off it (a chain worn as a bracelet)
# is rebuilt as a band of the upper bone's piece: two rings with its own outline seen along the bone, at its two
# ends, joined by polygons drawn from both sides ; its image is cut out where DR draws nothing.
LIMB_DEFAULTS = {
    'arm': dict(sides=6, phase=0.0, start=0.12, pre=0.84, joint=0.94, post=0.14, end=0.94, mids=(2, 2), pick='bend',
                cuff=False, cuff_in=4.0, cuff_reach=0.2, opaque=False, loops=False, root_mid=False, root_mid_most=1.6, root_two=False, outline='girth', same_sides=False, seams=False, hem_foot=False, hem_lid=False, start_weld=True),
    'leg': dict(sides=6, phase=0.0, start=0.16, pre=0.84, joint=1.0, post=0.14, end=0.93, mids=(2, 2), pick='bend',
                cuff=False, cuff_in=4.0, cuff_reach=0.2, opaque=False, loops=False, root_mid=False, root_mid_most=1.6, root_two=False, outline='girth', same_sides=True, seams=False, hem_foot=False, hem_lid=False, start_weld=True),
}
SIDE_SUFFIX = {'D': '_r', 'G': '_l'}
# How a limb joins the trunk: the root piece (* = side suffix) ; the arm's shoulder piece gets a ring of its own at
# the shoulder joint (t of the upper arm), between the trunk's socket and the first ring of the arm.
LIMBS['arm'].update(root='shoulder*', root_ring=0.0)
LIMBS['leg'].update(root='pelvis', root_ring=None)

# Trunk (recipe key "trunk"): rings of `sides` vertices (a multiple of 12: the crotch splits it in two, each socket
# takes a sixth of it on each flank). Heights: crotch `crotch_above` mm above the thighs' first rings ; waist,
# belly, chest as fractions of the shoulder height above the hips (the waist and chest are where the girth
# targets are measured) ; armpit and shoulder top in diameters of the upper arm under and over the shoulder joint ;
# neck ring `neck_drop` under the neck joint, and at least `neck_rise` over the shoulder top.
# The shoulders are not trunk: from the armpit up the trunk stops at a wall `shoulder_inset` arm diameters inside
# each shoulder joint (what DR draws beyond is brought onto the wall) ; the deltoid is the shoulder piece and the
# top of the arm, which turn with the arm. The neck ring looks no farther than `neck_reach` of that wall.
# shoulder_skin: the armpit and shoulder-top rings are cut from what DR weighs on the shoulders' bones too, as far as
# the wall (the outer top of the chest is weighed there).
# pec: a ring more, at that fraction of the way from the armpit ring to the shoulder-top ring. A chest stands forward
# up to the collarbone and then falls back: one band from the armpit to the shoulder top falls back from the armpit
# (30 to 40 mm behind DR's upper pectoral on Devil Jin). The shoulder socket is then two bands high.
# sternum: names of rings whose front vertex sits on DR's skin on the middle line instead of on the outline (an
# outline is convex: it bridges the hollow between two pectorals, 17 to 27 mm in front of DR's sternum).
# rim: when the garment of the pelvis ends between the hips and the belly (a trouser's waistband), the belt ring is
# the garment `rim_under` mm under its edge and the waist ring the body `rim_over` mm over it: the step of the
# waistband, as Namco doubles a ring at the edge of a gauntlet. rim_edge: a waistband does not sit level (low under
# the belly, high on the back): each vertex of those two rings is cut at the height of the garment's edge in its own
# direction, so the skin of the belly comes down to the garment where the garment is low.
# armpit_floor: the flank vertex of the armpit ring (the floor of the shoulder socket) is not brought onto the wall: it
# goes out to the arm's underside, as far as the shoulder joint.
# waistband, seat (recipe: [first row, last row] of the garment's images, in texels): DR draws a belt as a strip of its
# own between two loops of vertices, and its mapping bends at each loop. The pelvis then gets a ring on the lower loop
# of the strip (`beltlow`) and one on the loop named `seat`, each vertex at the loop's height in its own direction ;
# the belt ring sits `belt_under` mm under the garment's edge ; the rings of the pelvis get a vertex more on each seam
# between two images of the garment, so that no face lies across two images (the paint reads DR's images as they
# are) ; a vertex of the strip that lies on neither loop is a stud: the quad it stands on becomes a pyramid ; a piece
# of the garment joined to nothing that does not go round the trunk (the loose end of the belt) and what DR lays over
# the garment with alpha (a buckle) are copied with DR's own triangles, rigid pieces of the pelvis.
# hips_ring: False drops the ring at the hip joints when the seat ring makes it idle.
# cleft: the back vertex of the crotch ring on DR's surface on the middle line (off: without a ring close above it,
# the groove runs up 130 mm and is 25 mm too deep there).
# belt_bias: steps of the drawing order the belt's strip and what it carries are brought forward by.
# crotch_rise: mm the crotch ring stands higher on the flanks than on the middle line (0: level), as the sine of the
# direction to the power crotch_rise_power: the loop a thigh hangs from then follows the line of the groin, up to the hip.
# weld: the ring welded half pelvis, half chest. 'waist' is TTT1's great weld. 'belly': the waist ring is the pelvis's
# and the belly ring is the weld. With one bone for the whole torso, a waist ring that follows the torso by half sinks
# into the trousers when the fighter leans forward and the belly covers the belt (Devil Jin's guard: two thirds of
# the belt and of its buckle hidden from the front) ; welded at the belly, the bend is spread higher, as DR's spine does.
# 'navel': the waist ring is the pelvis's, a ring `navel_over` mm over the garment's edge (cut direction by direction, as the
# waist ring) is the weld, and the belly ring is the chest's: where DR's own weights pass from the pelvis to the chest
# (Devil Jin: pelvis up to 25 to 50 mm over the edge, chest above). Welded at the belly, 100 mm higher, the whole waist
# followed the chest by half only: in a guard that leans forward the belly stood back from DR carried by the same bones
# and the small of the back stood out (seen in game on 2026-11-24).
TRUNK_DEFAULTS = dict(sides=12, crotch_above=12.0, waist=0.10, belly=0.35, chest=0.60, armpit=0.45, armpit_cut=0.15,
                      shoulder_top=0.20, shoulder_inset=0.30, neck_rise=15.0, neck_drop=10.0, neck_reach=0.75, reach=420.0,
                      rim=True, rim_under=8.0, rim_over=8.0, rim_edge=True, shoulder_skin=True, pec=None, sternum=(),
                      armpit_floor=True, belt_under=2.0, waistband=None, seat=None, hips_ring=True, cleft=False, belt_bias=0, weld='waist', navel_over=30.0, crotch_rise=0.0, crotch_rise_power=1.0)
# DR parts a trunk cut may cross, per ring (the arms and the head are left out where they would add to it)
_LOW = ('pelvis', 'thighs', 'torso'); _UP = ('torso', 'pelvis')
TRUNK_PARTS = dict(crotch=_LOW, hips=_LOW, seat=_LOW, beltlow=_LOW, belt=_LOW, waist=_UP, navel=_UP, belly=_UP, chest=_UP, armpit=_UP, pec=_UP, shoulder=_UP + ('head',),
                   neck=('torso', 'head'))

# Head (recipe key "head" ; without it the body is built headless and its neck stays open). The head is built piece
# by piece, as Namco builds its heads in TTT1, each piece with its own key in the recipe:
#   neck   the neck and the collar (NECK_DEFAULTS) ;
#   (to come: the mask of the face, the forehead, the temples and ears, the hair, the locks, the horns).
# TTT1 has no neck bone: the neck is the chest's and the head turns about its own joint.
# shell : words of the names of DR's objects that are the opaque base of the hair (it stands for the skull: DR models
# no skull under it) ; leave : words of what is not head volume (horns: solids of their own).
HEAD_DEFAULTS = dict(shell=('kami_base',), leave=('tuno',), neck=None, mask=None)
# Neck. Heights and depths are millimetres of DR's rest pose (y up, z forward), a ring is [y, z, tilt]: the plane through
# (0, y, z) that leans by `tilt` degrees, its back higher than its front ; its vertices are the outline of DR's skin
# cut by that plane within `reach` mm of the point (farther lies the ragged skirt of skin DR hangs out to the
# shoulders), spread evenly round it, left and right mirrored.
#   weld   the ring welded half chest, half head, round the head's joint, as many vertices as the trunk's rings ;
#          [y, z, tilt, rise] : a saddle, `rise` mm higher on the sides than in front and behind (the trapezius
#          joins the neck higher than the throat's pit and the nape do: a level ring gives flat shoulders) ;
#   top    the ring rigid with the head, `sides` vertices: low in front (under the chin, where the neck meets the
#          jaw), high behind (on the nape, where the hair starts). On Namco's Jin: 2 units over the head's joint in
#          front, 82 behind (32 degrees) ; welded ring 4 to 22 units over the joint.
#   ridge  the trunk's own neck ring stays rigid with the chest and goes on the trapezius: each vertex at that share of
#          the way from the trunk's last ring to the welded ring, in the plan, at the height of DR's skin there.
#   shoulder_top  millimetres: the vertices of the trunk's last ring go up to DR's skin, that far at most (0: they stay
#          level). The trunk builder lays that ring level at the shoulder joints ; the trapezius stands above it.
#   foot_on_skin  millimetres: each vertex of the welded ring goes up to the top of the trunk's skin over it, that far at
#          most (0: the ring stays on its plane).
#   ridge_weld  the vertices of the ridge that lie over a shoulder are welded half chest, half that shoulder's piece.
NECK_DEFAULTS = dict(weld=None, top=None, sides=8, reach=115.0, ridge=0.5, shoulder_top=0.0, foot_on_skin=0.0, ridge_weld=False)

# Mask of the face (head.mask): donor (the slot of the TTT1 mask whose grid is taken: mask_donor.py) ; DR's landmarks, millimetres
# of its rest pose, computed (tools/psp/study/landmarks.py and the study of the head): eyes_y, eye_spacing (irises), mouth_y,
# nose [y, z] of its tip ; smooth: every polygon shaded, whatever the donor does (rule M8).
# bias: steps of the drawing order the hair is brought forward by. The hair lies a few millimetres over the skin of
# the forehead, the temples and the neck ; the engine orders whole polygons by two of their vertices, and without it the
# forehead was drawn over the edge of the hair (4.8 % of the head's pixels seen from the front, in guard).
HAIR_DEFAULTS = dict(bias=1, centre=(0.0, 1765.0, 10.0), lift=1.5, rim=(), margin=0.5, rings=(), top=(), cone=13.0, swell=0.0, over=('kesaki',), clear=1.0, over_built=2.5, ear_from=80.0, tuck=2.0, spike_from=22.0, sink=8.0, ribbons=('kesaki_01l_o', 'kesaki_02l_o', 'kesaki_03l_o', 'kesaki_01back_o'),
                     lengthen=('kesaki_03l_o',), tip_cone=40.0, fade=56, tip_fade=None, fins=(), wedges=None, strands=None)
# strands (head.hair.strands): the polygons of the cap read DR's own image of locks (the one its cap and its ribbons read:
# fine lines along the hair, a band of sheen across, ragged ends), each polygon as one lock laid along the way the hair is
# combed, the ragged end at the points. ribbon: a ribbon of DR that reads that image ; texels_per_mm: across a lock.
# Wedges of the hair (head.hair.wedges): the points DR models in its own cap (spike_from) made vertices of the cap, as
# Namco builds Devil's hair. Degrees: twin: a point that near the middle plane has its mirror beside it, and a hollow
# between them ; near: a vertex of a ring that near a point or a hollow gives way to it ; snap: a foot that near the
# middle plane lies in it. feet: the vertices DR joins a point to are vertices of the cap too (the notches between the
# points) ; inner: millimetres under the outside of DR's cap from which such a vertex is the fold of the point, left out.
# crest: millimetres a point of the middle plane stands out of the hair before and after it along that plane, from which
# it is a vertex of the cap (0: none) ; above: degrees over the edge of the hair from which such a point is looked for.
WEDGE_DEFAULTS = {'twin': 20.0, 'near': 9.0, 'snap': 7.0, 'feet': True, 'inner': 3.0, 'crest': 20.0, 'above': 10.0}
# Fringe (head.fringe): object: word of the name of DR's object whose ribbons are followed (the upper one of the two DR
# draws) ; from_row: row of DR's image where a ribbon leaves the hair ; tolerance: millimetres the straight quads may
# stand off the ribbon's middle line ; fade: opacity (of 255) from which a texel of DR shows ; tuck: millimetres the
# root goes into the built hair ; bias: steps of the drawing order the fringe is brought forward by ; least: rows of
# the image a ribbon must show to be built ; skip: numbers of ribbons left out (body.fringe_info lists them).
# roots: a ribbon that ends where the others leave the hair (the common root of several locks) is built too.
FRINGE_DEFAULTS = dict(object='maegami_omote', from_row=6.0, tolerance=14.0, fade=56, tuck=2.0, bias=3, least=3.0, skip=(), roots=True, fit=True, quads=None, share=True, soft=None, root=None)
# root: {full, until, row}: the rows of the fringe's image down to `full` are painted with the hair's image of locks (its row
# `row` + the row), and the two are mixed down to the row `until`: the roots of the fringe lie on the built hair.
# soft: opacity (of 255) under which a texel of DR that shows is semi-transparent in the game (None: every texel that shows is opaque).
# share: with `quads`, the whole count is shared out from one quad a ribbon (False: from what the tolerance asks for).
# fit: the corners of the quads are laid where the strip's two edges lie nearest DR's, not on DR's ribbon at the rows kept.
# quads: so many quads in all (None: what the tolerance asks for): each quad more goes where it brings the strips nearest DR's.
# Horns (head.horns): object: word of the name of DR's object ; flat: every triangle one shade (Namco's horns are all flat) ;
# bias: steps of the drawing order the horns are brought forward by.
# root_bias: the same for the triangles that touch the open end of a horn, in the hair (None: as the others).
HORN_DEFAULTS = dict(object='tuno', flat=True, bias=0, root_bias=None)
MASK_DEFAULTS = dict(under_hair=15.0, joint=True, ear_from=80.0, ear='donor', side=False, plate=None, front=False, magnify=(), resize=(), resize_mm=(2.4, 2.4), shape='dr', donor_mouth_z=None, under_nose=None, donor=None, eyes_y=None, eye_spacing=None, mouth_y=None, nose=None, smooth=True)

# Weld fit (recipe key "weld_fit"): the vertices of welded rings are laid where DR's skin is in a pose of the moveset
# (body.weld_fit), before the inflation.
WELD_FIT_DEFAULTS = dict(rings=(), pose=1, share=1.0, parts=('torso', 'pelvis'), mirror=True, target='arc', turn=0.5)

# Inflate (recipe key "inflate"): after everything is built, the surface of a zone is brought to DR's skin (body.inflate).
INFLATE_DEFAULTS = dict(rings=(), parts=('torso', 'shoulders', 'arm', 'head'), rounds=4, step=0.8, most=40.0, reach=60.0)

# Feet (recipe key "foot"): rings across the foot at these fractions of its length, heel to toes, closed at both ends.
FOOT_DEFAULTS = dict(sides=6, phase=0.0, stations=(0.03, 0.28, 0.55, 0.78, 0.97), reach=200.0, shoe=False)
FOOT_PARTS = ('feet',)

# Colour of each piece on the "one colour per part" sheets and in the flat swatch texture (index 1..15 of its
# palette) : the palette of the study sheets, the fighter's left side darker.
COLOUR_INDEX = {'chest': 1, 'pelvis': 2, 'thigh_r': 3, 'thigh_l': 4, 'shin_r': 5, 'shin_l': 6, 'foot_r': 7, 'foot_l': 8,
                'shoulder_r': 9, 'shoulder_l': 10, 'arm_r': 11, 'arm_l': 12, 'forearm_r': 13, 'forearm_l': 14,
                'hand_r': 15, 'hand_l': 15, 'head': 15}
BASE_COLOUR = {'chest': (230, 80, 70), 'pelvis': (80, 170, 240), 'thigh': (110, 210, 110), 'shin': (240, 190, 60),
               'foot': (190, 120, 230), 'shoulder': (70, 210, 200), 'arm': (240, 130, 180), 'forearm': (250, 150, 70),
               'hand': (160, 160, 160), 'head': (160, 160, 160)}


def colour_of(piece):
    base = BASE_COLOUR[piece.rsplit('_', 1)[0] if piece[-2:] in ('_r', '_l') else piece]
    k = 0.72 if piece.endswith('_l') else 1.0
    return tuple(int(c * k) for c in base)
