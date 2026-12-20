"""King: who the Dark Resurrection import knows (tools/dr_profile.py)."""
KEY = 'king'
NAME = 'King'
# A Tekken 3 fighter: the DR moveset is one more of his movesets.
KIND = 'native'
RADICAL = 'King'
# What tools/release/public_check.py looks for while this character's DR content is not released: its
# name, and its DR animation prefixes (a form ending in "_"), read in his DR file. The name is looked for
# in the DR files only (he is a Tekken 3 fighter, named all over the game's own code); the prefixes
# everywhere. His names with no "_" after the stem (KgnewEsc77n, Kgnewcok2Bn, KgDWULsESCn...) have no
# prefix form.
CHECK = ['King', 'Kg_', 'Kgnewco_', 'KgnewcoL_', 'KgnewcoR_', 'Kgnewcok3_', 'Kgnewcok4_', 'Kgnewcok5_', 'Kgnewcok6_',
         'KgnewEsc_', 'SPKgA_', 'SPKgB_', 'SPKgC_', 'AteKgmove_', 'AteKgmove2_', 'Hkg_']
