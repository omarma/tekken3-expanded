"""Heihachi: who the Dark Resurrection import knows (tools/dr_profile.py)."""
KEY = 'heihachi'
NAME = 'Heihachi'
# A Tekken 3 fighter: the DR moveset is one more of his movesets.
KIND = 'native'
RADICAL = 'Heihachi'
# What tools/release/public_check.py looks for while this character's DR content is not released: its
# name, and its DR animation prefixes (a form ending in "_"), read in his DR file. The name is looked for
# in the DR files only (he is a Tekken 3 fighter, named all over the game's own code); the prefixes
# everywhere. He_ and hei_ themselves are not prefixes here: shared DR names hold them after a "_"
# (sGrd_He_lkG, dwup_hei_xe), so his He_ names are covered by their second "_" (He_m_, He_funsai_...);
# He_shoryu_ is left out (He_shoryu_w is in other files). Not his either: the moves of other characters
# his file holds (Jz_, SPJzA_, kz_, F_, hp2_, ThrC_...). His names with no such form (He_lp00,
# He_hadoh03, HeSHINJYUKU, HeSHINJY111, p_bom_n...) are not looked for outside the DR files.
CHECK = ['Heihachi', 'He_m_', 'He_funsai_', 'He_funsaiken_', 'He_otoko_', 'He_Win_', 'He_Start_', 'He_t_', 'He_s_',
         'He_saisoku_', 'He_tk5com_', 'He_Kaiten_', 'He_atebom_', 'He_kawara_', 'He_kawaraE_', 'He_ponken_',
         'He_st2cr00_', 'He_Esc_', 'He_washi_', 'He_3lplp_', 'He_SUPER_', 'He_sFUN00_', 'He_sKAM00_',
         'SPHeB_', 'SPHeC_', 'SPHeD_', 'SHINJYUKU_', 'HEI_', 'hpFF_', 'hpFF2_', 'hp2K_', 'hp2K3_', 'hp3K_',
         'hp2Esc_', 'hp3Esc_', 'guri_', 'siri_', 'nagexx33_']
