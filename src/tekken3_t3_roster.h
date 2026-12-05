/* Tekken 3's own fighters: the one table the mod's tables of them are made
 * from. tools/t3_roster.py holds the same table for the tools, and
 * tools/tests/test_t3_roster.py fails when the two differ.
 *
 * A row: the fighter's ID in the game, its name in the code
 * (TEKKEN3_T3_<NAME>), its key (options, settings, the tools' arguments),
 * the name its installed files start with, and the name shown to the
 * player. A fighter with no files of its own (Gon, Dr. Bosconovitch, Crow)
 * has no file name.
 *
 * The three spellings are not interchangeable. "Gunjack" and "Trueogre" are
 * in the names of files installed at players' (Gunjack-TTT1-combat.jmv):
 * they stay as they are. Crow has no key.
 *
 * The table is a list of macro calls, in the order of the IDs: F(id, NAME,
 * key, files, shown) for a fighter with files of its own, N(id, NAME, key,
 * shown) for one without. A file builds the table it needs by giving the two
 * macros, so that it holds those columns and those rows only:
 *
 *     #define KEY_F(id, NAME, key, files, shown) key,
 *     #define KEY_N(id, NAME, key, shown) key,
 *     static const char *const keys[] = { TEKKEN3_T3_ROSTER_0_16(KEY_F, KEY_N) };
 *
 * The list comes in the pieces the mod's tables stop at: 0..16 (Paul to Gun
 * Jack), 17..19 (Gon, Anna, Dr. Bosconovitch), 20 (True Ogre), 21 (Crow). */
#ifndef TEKKEN3_T3_ROSTER_H
#define TEKKEN3_T3_ROSTER_H

#define TEKKEN3_T3_ROSTER_0_16(F, N) \
    F( 0, PAUL,       "paul",       "Paul",       "Paul") \
    F( 1, LAW,        "law",        "Law",        "Law") \
    F( 2, LEI,        "lei",        "Lei",        "Lei") \
    F( 3, KING,       "king",       "King",       "King") \
    F( 4, YOSHIMITSU, "yoshimitsu", "Yoshimitsu", "Yoshimitsu") \
    F( 5, NINA,       "nina",       "Nina",       "Nina") \
    F( 6, HWOARANG,   "hwoarang",   "Hwoarang",   "Hwoarang") \
    F( 7, XIAOYU,     "xiaoyu",     "Xiaoyu",     "Xiaoyu") \
    F( 8, EDDY,       "eddy",       "Eddy",       "Eddy") \
    F( 9, JIN,        "jin",        "Jin",        "Jin") \
    F(10, JULIA,      "julia",      "Julia",      "Julia") \
    F(11, KUMA,       "kuma",       "Kuma",       "Kuma") \
    F(12, BRYAN,      "bryan",      "Bryan",      "Bryan") \
    F(13, HEIHACHI,   "heihachi",   "Heihachi",   "Heihachi") \
    F(14, OGRE,       "ogre",       "Ogre",       "Ogre") \
    F(15, MOKUJIN,    "mokujin",    "Mokujin",    "Mokujin") \
    F(16, GUN_JACK,   "gunjack",    "Gunjack",    "Gun Jack")
#define TEKKEN3_T3_ROSTER_17_19(F, N) \
    N(17, GON,        "gon",                      "Gon") \
    F(18, ANNA,       "anna",       "Anna",       "Anna") \
    N(19, DR_B,       "drb",                      "Dr. Bosconovitch")
#define TEKKEN3_T3_ROSTER_20(F, N) \
    F(20, TRUE_OGRE,  "trueogre",   "Trueogre",   "True Ogre")
#define TEKKEN3_T3_ROSTER_21(F, N) \
    N(21, CROW,       0,                          "Crow")
#define TEKKEN3_T3_ROSTER(F, N) \
    TEKKEN3_T3_ROSTER_0_16(F, N) TEKKEN3_T3_ROSTER_17_19(F, N) TEKKEN3_T3_ROSTER_20(F, N) TEKKEN3_T3_ROSTER_21(F, N)

/* The IDs: TEKKEN3_T3_PAUL 0 ... TEKKEN3_T3_CROW 21, and their number. An ID
 * is its row's place in the list, and each row is checked to say so. */
#define TEKKEN3_T3_ID_F(id, NAME, key, files, shown) TEKKEN3_T3_##NAME,
#define TEKKEN3_T3_ID_N(id, NAME, key, shown) TEKKEN3_T3_##NAME,
enum { TEKKEN3_T3_ROSTER(TEKKEN3_T3_ID_F, TEKKEN3_T3_ID_N) TEKKEN3_T3_FIGHTERS };
#undef TEKKEN3_T3_ID_F
#undef TEKKEN3_T3_ID_N
#define TEKKEN3_T3_AT_F(id, NAME, key, files, shown) \
    _Static_assert(TEKKEN3_T3_##NAME == id, "tekken3_t3_roster.h: a row is not at its ID");
#define TEKKEN3_T3_AT_N(id, NAME, key, shown) \
    _Static_assert(TEKKEN3_T3_##NAME == id, "tekken3_t3_roster.h: a row is not at its ID");
TEKKEN3_T3_ROSTER(TEKKEN3_T3_AT_F, TEKKEN3_T3_AT_N)
#undef TEKKEN3_T3_AT_F
#undef TEKKEN3_T3_AT_N
#endif
