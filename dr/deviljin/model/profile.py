"""Devil Jin's DR model: his entries in the shared DR tables (tools/dr_profile.py fill())."""

# tools/psp/dr_pack.py: his model has DR's hands; his stance claw (design choice, 2026-10-29).
DR_PACK = dict(HANDS=True)

# tools/dr_setup.py: costume c0 rebuilt from the discs by the DR model chain (tools/psp/dr_model_install.py,
# validated in game on 2026-11-25); the TTT1 face mask's eyes measured on slot 88.
DR_SETUP = dict(MODEL=('Devil Jin c0', 88))
