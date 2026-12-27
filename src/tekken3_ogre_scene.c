/* Ogre's hands in the game's cutscene before True Ogre (fight phases 16 and
 * 17), as on the arcade board.
 *
 * Both versions set the scene up the same way: each fighter's round setup
 * (0x8002BD78) asks for its model's default hands (0x800346FC: the pose
 * argument of model_hand_poses, 0x80095950, over 10 frames); for Ogre that is
 * the fist, the gauges of both hands going to 512. The board then reloads the
 * lifted fighter alone. The PS1 reads the lifted fighter's files from the
 * disc and sets up the parts of both fighters again (0x80035CE8), whose hand
 * reset (0x800347B4) writes the raw pose argument (1) in Ogre's gauges and
 * targets: index 0, an open hand through the whole lift, while the board's
 * Ogre keeps his fist on the one he lifts.
 *
 * After that reset, in phase 16 and for Ogre only, the request the round
 * setup made is made again (0x800344A4's rule for poses 0..7, both hands).
 * The lifted fighter keeps the reset, as on the board. The mod's cinematic
 * engine plays its scenes in phase 17: left alone. */
#include "psx_runtime.h"
#include "mod_plugins.h"
#include "tekken3_game.h"
#include "tekken3_t3_roster.h"
#include "tekken3_state.h"
#include <stdint.h>
#include <stdio.h>
#define LOG_MODULE "Ogre's cutscene"
#include "tekken3_log.h"

enum {
    MODEL_HAND_POSES_COUNT = 0x37,    /* TEKKEN3_MODEL_HAND_POSES's models */
    HAND_GAUGE = 0x127C,              /* s16 per hand: 0 open .. 512 fist, more: a special pose */
    HAND_TARGET = 0x1280,
    HAND_SPEED = 0x1284,
    REQUEST_FRAMES = 10               /* the round setup's request */
};

static void hands_request(uint32_t actor, unsigned pose, int frames) {
    int16_t target = pose == 0 ? 0 : pose == 1 ? 0x200 : (int16_t)(pose + 0x1FF);
    for (unsigned i = 0; i < 2; i++) {
        uint32_t gauge = actor + HAND_GAUGE + 2 * i, speed = actor + HAND_SPEED + 2 * i;
        if ((int16_t)psx_mod_read_half(gauge) >= 0x201 || target >= 0x201) {
            psx_mod_write_half(gauge, (uint16_t)target);
            psx_mod_write_half(speed, 0);
        } else if (frames != 0) {
            psx_mod_write_half(speed, (uint16_t)(0x200 / ((frames < 0 ? -frames : frames) + 1)));
        }
        psx_mod_write_half(actor + HAND_TARGET + 2 * i, (uint16_t)target);
    }
}

/* The reset calls the model's table reader: it returns through one of its
 * continuations (0x800347D4..), which come through here too. The actor and
 * the return address are kept from the entry; the request follows the
 * return. */
extern void __real_func_800347B4(CPUState *cpu);
void __wrap_func_800347B4(CPUState *cpu) {
    static uint32_t actor, back;
    TEKKEN3_KEEP_HERE("ogre_scene.reset.actor",actor);
    TEKKEN3_KEEP_HERE("ogre_scene.reset.back",back);
    if (cpu->pc == 0 || cpu->pc == 0x800347b4u) { actor = cpu->gpr[4]; back = cpu->gpr[31]; }
    __real_func_800347B4(cpu);
    if (!actor || cpu->pc != back) return;
    uint32_t a = actor;
    actor = 0;
    if (tekken3_screen() != TEKKEN3_SCREEN_FIGHT || tekken3_phase() != TEKKEN3_FIGHT_PHASE_OGRE_SCENE) return;
    if (psx_mod_read_half(a + TEKKEN3_ACTOR_ID) != TEKKEN3_T3_OGRE) return;
    uint16_t model = psx_mod_read_half(a + TEKKEN3_ACTOR_MODEL);
    unsigned pose = model < MODEL_HAND_POSES_COUNT ? psx_mod_read_byte(TEKKEN3_MODEL_HAND_POSES + model) : 0;
    hands_request(a, pose, REQUEST_FRAMES);
    LOG_INFO("Ogre's hands back to pose %u, as on the arcade board", pose);
}
