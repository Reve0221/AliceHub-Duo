#!/usr/bin/env python3
"""Modifiers of games that keep both sides in one table must only help the player's.

Runs the real locks and actions on records laid out as in the games' .ain files.
"""
from pathlib import Path
import sys
import unittest

_THIS_DIR = str(Path(__file__).resolve().parent)
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

from test_evenicle2_regressions import compile_and_run, ROOT
from test_modifier_cint_regressions import EXTRA_INC, MODIFIER_C, extract_defines
from test_vm_reign_regressions import extract_function

COMMON = r"""
#include <assert.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "cJSON.h"

/* A record is a list of named integers and a list of named pages. */
struct page {
    int len;
    struct page *elem;
    struct { const char *name; int32_t v; } f[12];
    struct { const char *name; struct page *p; } sub[3];
    const char *text;
};

static struct page *slots[16];
static int32_t vm_dd_clamp(int32_t n, int32_t lo, int32_t hi) { return n < lo ? lo : n > hi ? hi : n; }
static struct page globals;
static struct page *vm_get_field_page(struct page *p, const char *n, const char *n2);
static struct page *vm_get_global_page(const char *n, const char *n2) { return vm_get_field_page(&globals, n, n2); }
static struct page *vm_get_field_page(struct page *p, const char *n, const char *n2)
{
    (void)n2;
    for (int i = 0; p && i < 3; i++)
        if (p->sub[i].name && !strcmp(p->sub[i].name, n)) return p->sub[i].p;
    return NULL;
}
static int vm_dd_array_len(struct page *p) { return p ? p->len : 0; }
static int vm_dd_array_elem_slot(struct page *p, int i)
{
    static int next;
    next = (next + 1) & 15;
    slots[next] = &p->elem[i];
    return next;
}
static struct page *vm_safe_get_page(int slot) { return slots[slot]; }
static int32_t *field(struct page *p, const char *n)
{
    for (int i = 0; p && i < 12; i++)
        if (p->f[i].name && !strcmp(p->f[i].name, n)) return &p->f[i].v;
    return NULL;
}
static int32_t vm_get_field_int(struct page *p, const char *n, const char *n2, int32_t def)
{
    (void)n2;
    int32_t *f = field(p, n);
    return f ? *f : def;
}
static void vm_set_field_int(struct page *p, const char *n, const char *n2, int32_t v)
{
    (void)n2;
    int32_t *f = field(p, n);
    assert(f);
    *f = v;
}
static char *vm_dd_get_field_utf8(struct page *p, const char *n, const char *n2) { (void)n; (void)n2; return strdup(p->text); }
static int32_t ex_get_global_int(const char *n, const char *n2, int32_t def) { return vm_get_field_int(&globals, n, n2, def); }
static bool ex_set_global_int(const char *n, const char *n2, int32_t v) { vm_set_field_int(&globals, n, n2, v); return true; }
static int32_t ex_arr_int_get(struct page *p, int i, int32_t def) { return p ? p->f[i].v : def; }
static bool ex_arr_int_set(struct page *p, int i, int32_t v) { if (p) p->f[i].v = v; return p != NULL; }

#define GET(p, name) (*field(&(p), name))
"""

DAITEIKOKU = r"""
static struct page star[6], admiral[5], ship[1], atk[1];
static struct page stars = { .len = 6, .elem = star }, admirals = { .len = 5, .elem = admiral };
static struct page ships = { .len = 1, .elem = ship };
static struct page context = {
    .f = { {"myNation", 2}, {"resource", 5}, {"technology", 5}, {"turn", 1}, {"japanize", 0}, {"admiralMaxLevel", 10} },
    .sub = { {"star", &stars}, {"admiral", &admirals}, {"ship", &ships} },
};

static pthread_mutex_t g_mod_mutex = PTHREAD_MUTEX_INITIALIZER;
static int lock_mask;
static int ex_get_lock_mask_locked(const char *id) { assert(!strcmp(id, "daiteikoku")); return lock_mask; }

FUNCS

static void reset(int japanize)
{
    static const int peace[6] = { 3, 0, 100, 5, 100, 9 }, nation[6] = { 2, 2, 2, 1, 1, 2 };
    context.f[4].v = japanize;
    for (int i = 0; i < 6; i++)
        star[i] = (struct page){ .f = { {"manageNationIndex_", nation[i]}, {"peace_", peace[i]} } };
    /* ours, an enemy, a captive, one who left, and an unused entry */
    static const int state[5] = { 0, 1, 2, 3, -1 };
    for (int i = 0; i < 5; i++)
        admiral[i] = (struct page){
            .f = { {"state_", state[i]}, {"hp_", 10}, {"maxHp_", 90}, {"movedCount_", 1}, {"level_", 2}, {"exp_", 7}, {"scout_", 1} },
            .sub = { {"atk_", atk} }, .text = i == 0 ? "ours" : "other",
        };
}

static void send(const char *json)
{
    cJSON *act = cJSON_Parse(json);
    assert(act);
    ex_dt_action(act);
    cJSON_Delete(act);
}

int main(void)
{
    globals.sub[0].name = "context"; globals.sub[0].p = &context;
    atk[0].len = 1;

    /* The HP and move locks help our admirals and nobody else. */
    reset(0);
    ex_dt_locks((1 << 2) | (1 << 3));
    assert(GET(admiral[0], "hp_") == 90 && GET(admiral[0], "movedCount_") == 0);
    for (int i = 1; i < 5; i++)
        assert(GET(admiral[i], "hp_") == 10 && GET(admiral[i], "movedCount_") == 1);

    /* Public order: 8 is the most a star has, 9 after the japanization. */
    reset(0);
    ex_dt_locks(1 << 4);
    assert(GET(star[0], "peace_") == 8 && GET(star[1], "peace_") == 8 && GET(star[2], "peace_") == 8);
    assert(GET(star[3], "peace_") == 5 && GET(star[4], "peace_") == 8 && GET(star[5], "peace_") == 9);
    reset(1);
    ex_dt_locks(1 << 4);
    assert(GET(star[0], "peace_") == 9 && GET(star[2], "peace_") == 9 && GET(star[3], "peace_") == 5);

    /* Saves with the old value of 100 recover without that lock, too. */
    for (int k = 0; k < 2; k++) {
        reset(0);
        cJSON *root = cJSON_CreateObject();
        if (k) ex_dt_locks(1); else ex_dt_populate(root);
        assert(GET(star[0], "peace_") == 3 && GET(star[1], "peace_") == 0 && GET(star[2], "peace_") == 8);
        assert(GET(star[3], "peace_") == 5 && GET(star[4], "peace_") == 8);
        if (!k) {
            /* The editor offers our admirals. */
            cJSON *chars = cJSON_GetObjectItem(root, "exCharacters");
            assert(cJSON_GetArraySize(chars) == 1);
            assert(!strcmp(cJSON_GetObjectItem(cJSON_GetArrayItem(chars, 0), "name")->valuestring, "ours"));
        }
        cJSON_Delete(root);
    }

    /* Editing everyone means everyone on our side; levels end at 10. */
    reset(0);
    send("{\"exCharEdit\":{\"target\":-1,\"lv\":99,\"exp\":5000,\"fullHeal\":true}}");
    assert(GET(admiral[0], "level_") == 10 && GET(admiral[0], "exp_") == 999 && GET(admiral[0], "hp_") == 90);
    for (int i = 1; i < 5; i++)
        assert(GET(admiral[i], "level_") == 2 && GET(admiral[i], "hp_") == 10);
    reset(0);
    send("{\"cheat\":\"fullHeal\"}");
    assert(GET(admiral[0], "hp_") == 90 && GET(admiral[1], "hp_") == 10);

    /* A fleet shot down in one attack is restored before the script looks for survivors. */
    reset(0);
    GET(admiral[0], "hp_") = 0;
    lock_mask = 1 << 3;
    ex_dt_on_battle_damage();
    assert(GET(admiral[0], "hp_") == 0);
    lock_mask = 1 << 2;
    ex_dt_on_battle_damage();
    assert(GET(admiral[0], "hp_") == 90 && GET(admiral[0], "movedCount_") == 1 && GET(admiral[1], "hp_") == 10);
    return 0;
}
"""


SANBIKI = r"""
static struct page chr[104], place, item[1];
static struct page chrs = { .len = 104, .elem = chr }, items = { .len = 1, .elem = item };

FUNCS

static void reset(void)
{
    for (int i = 0; i < 104; i++)
        chr[i] = (struct page){ .f = { {SB_F_HP_CN, 10}, {SB_F_HPMAX_CN, i ? 90 : 0}, {SB_F_ATK_CN, 5}, {SB_F_CATK_CN, 5} }, .text = "x" };
    /* The third hero is replaced by 101, 20 is hired and 40 an enemy on the field. */
    place = (struct page){ .f = { {"", 1}, {"", 2}, {"", 101}, {"", 0}, {"", 40}, {"", 41} } };
}

static bool own(int i) { return (i >= 1 && i <= 3) || i == 20 || i == 101; }

int main(void)
{
    globals = (struct page){
        .f = { {SB_G_GOLD_CN, 0}, {SB_G_LUCK_CN, 0}, {SB_G_BAD_CN, 0}, {SB_G_MERC_CN, 20} },
        .sub = { {SB_G_CHR_CN, &chrs}, {SB_G_PLACE_CN, &place}, {SB_G_ITEM_CN, &items} },
    };
    reset();
    ex_sb_locks(1 << 1);
    for (int i = 0; i < 104; i++)
        assert(GET(chr[i], SB_F_HP_CN) == (own(i) ? 90 : 10));

    reset();
    cJSON *act = cJSON_Parse("{\"exCharEdit\":{\"target\":-1,\"atk\":999}}");
    ex_sb_action(act);
    cJSON_Delete(act);
    for (int i = 0; i < 104; i++)
        assert(GET(chr[i], SB_F_ATK_CN) == (own(i) ? 999 : 5));

    cJSON *root = cJSON_CreateObject();
    ex_sb_populate(root);
    cJSON *list = cJSON_GetObjectItem(root, "exCharacters"), *c;
    assert(cJSON_GetArraySize(list) == 5);
    cJSON_ArrayForEach(c, list) assert(own(cJSON_GetObjectItem(c, "index")->valueint));
    cJSON_Delete(root);
    return 0;
}
"""

HARUURARE = r"""
static struct page members, enable;

FUNCS

static struct page context;
static void reset(int level, int point)
{
    context = (struct page){
        .f = { {"money", 5}, {"creditLevel", level}, {"creditPoint", point}, {"jounou", 1} },
        .sub = { {"member", &members}, {"itemEnableBuy", &enable} },
    };
}

int main(void)
{
    globals.sub[0].name = "g_gameContext"; globals.sub[0].p = &context;

    /* The credit has icons from -3 to 3. */
    reset(-2, 1);
    ex_hu_locks(1 << 2);
    assert(GET(context, "creditLevel") == 3 && GET(context, "creditPoint") == 1);
    ex_hu_action(cJSON_Parse("{\"credit\":99999}"));
    assert(GET(context, "creditLevel") == 3 && GET(context, "creditPoint") == 1);

    /* What the lock used to write is repaired without it, valid values stay. */
    reset(10, 9999);
    ex_hu_locks(1 << 0);
    assert(GET(context, "creditLevel") == 3 && GET(context, "creditPoint") == 0);
    reset(-3, -1);
    ex_hu_locks(1 << 0);
    assert(GET(context, "creditLevel") == -3 && GET(context, "creditPoint") == -1);
    return 0;
}
"""


def run_harness(harness, prefix, functions):
    funcs = extract_defines(EXTRA_INC, prefix) + "\n\n" + "\n\n".join(
        extract_function(EXTRA_INC, name) for name in ("ex_json_int", "ex_json_cheat_is", *functions))
    compile_and_run(COMMON + harness.replace("FUNCS", funcs), [ROOT / "src/cJSON.c"], ["-lm", "-lpthread"])


class ModifierOwnSideTests(unittest.TestCase):
    def test_daiteikoku(self):
        run_harness(DAITEIKOKU, "DT_", ("ex_dt_fix_peace", "ex_dt_populate", "ex_dt_locks",
                                        "ex_dt_on_battle_damage", "ex_dt_action"))

    def test_sanbiki(self):
        run_harness(SANBIKI, "SB_", ("ex_sb_is_own", "ex_sb_populate", "ex_sb_locks", "ex_sb_action"))

    def test_haruurare_credit(self):
        run_harness(HARUURARE, "HU_", ("ex_hu_fix_credit", "ex_hu_locks", "ex_hu_action"))

    def test_battle_damage_hook(self):
        source = (ROOT / MODIFIER_C).read_text(encoding="utf-8")
        self.assertIn('ain_get_function(ain, "SceneBattle@calcResult")', source)
        body = extract_function(MODIFIER_C, "modifier_after_method_return")
        self.assertRegex(body, r"fno == s_dt_fn_calc_result\)\s+ex_dt_on_battle_damage\(\);")


if __name__ == "__main__":
    unittest.main()
