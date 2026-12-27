"""Nina: who the Dark Resurrection import knows (tools/dr_profile.py)."""
KEY = 'nina'
NAME = 'Nina'
# A Tekken 3 fighter: the DR moveset is one more of her movesets.
KIND = 'native'
RADICAL = 'Nina'
# What tools/release/public_check.py looks for while this character's DR content is not released: its
# name, and its DR animation prefixes (a form ending in "_"), read in her DR file: the ones no other of the
# 34 files holds. The name is looked for in the DR files only (she is a Tekken 3 fighter, named all over the
# game's own code); the prefixes everywhere. Ni_ and Ni_sab are not here: every character's file holds the
# parries Ni_sab*. Nor are the forms one other file holds too (SPNiA_, Ni_t_, shoaku_, tatiwa_, takaba_...), nor
# NINA_ (the engine's texture settings name it). Her names with no such form (Ni_abise, Ni_rk00, Ni_dwkiA...)
# are not looked for outside the DR files.
CHECK = ['Nina', 'SPNiB_', 'SPNiC_', 'Ni_2hit_', 'Ni_SUPER_', 'Ni_Start_', 'Ni_Up2hit_', 'Ni_Win_', 'Ni_abise_',
         'Ni_back_', 'Ni_ds_', 'Ni_kinlk00_', 'Ni_lk00F_', 'Ni_lkBcomb3_', 'Ni_lprk_', 'Ni_newsiho_', 'Ni_rk_',
         'Ni_sKAM00_', 'Ni_sjrk_', 'Ni_srk_', 'Ate_shoaku_', 'Esc_izori_', 'Esc_siho_', 'I_Lnina_', 'I_Rnina_',
         'Spharakao_', 'Spmatasaki_', 'bankao_', 'banmat_', 'banzai_', 'capt_', 'harakao_', 'izori_', 'izori2_',
         'izori3_', 'kani00_', 'kani01_', 'kani02_', 'kani03_', 'kani03ESC_', 'kani04_', 'matasaki_', 'siho_',
         'sikyak_', 'sthiza_', 'tatigyak_', 'tatisute_', 'tatitaka_', 'udehara_']
