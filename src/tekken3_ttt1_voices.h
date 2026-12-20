/* The TTT1 voices (src/tekken3_ttt1_voices.c): what the other files of the
 * mod call in it. */
#ifndef TEKKEN3_TTT1_VOICES_H
#define TEKKEN3_TTT1_VOICES_H

void tekken3_ttt1_voices_tick(void);
/* B230: a hit interrupting player p's sound script cuts the cry it started. */
void tekken3_ttt1_voices_cut_scripted_cry(unsigned p);

#endif
