/* Records, rankings and the memory card's side files
 * (src/tekken3_ttt1_records.c): what the other files of the mod call in it. */
#ifndef TEKKEN3_TTT1_RECORDS_H
#define TEKKEN3_TTT1_RECORDS_H
#include <stddef.h>

int tekken3_card_file(char *out,size_t size,const char *suffix,int shared);
int tekken3_ranking_guest_slot(unsigned id);
void tekken3_ranking_tick(void);

#endif
