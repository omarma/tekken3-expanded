/* The Dark Resurrection content's switch (src/tekken3_dr_content.c). */
#ifndef TEKKEN3_DR_CONTENT_H
#define TEKKEN3_DR_CONTENT_H

int tekken3_dr_content_enabled(void);
/* GAME OPTION's DR BALANCE row: nonzero when a DR moveset is played with its
 * balance layer (<Name>-DR-balance.txt), zero for Dark Resurrection's numbers. */
int tekken3_dr_balance_on(void);

#endif
