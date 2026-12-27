#!/usr/bin/env python3
"""Native regression tests for Sengoku Rance personal/dungeon battle (个人战) modifier support.

Compiles the real Sengoku Rance modifier functions from xsystem4/src/modifier.c
against a lightweight VM/AIN fixture and verifies:
  1. Personal-battle character editing (sLevel, sLevelMax, sHp, sHpMax, sExp, meikyuWaza),
     including automatic level-cap & solo HP scaling when raising sLevel.
  2. Live battle-copy sync between gs[pf][c] and gs[0][11..16] (via AA/BB & serial)
     for srBoostAllParty, srHealAllTroops, and srCharEdit.
  3. LOCK_SR_ALLY_FULL_HP and srHealAllTroops restore personal HP (Ｓ体力) and dungeon
     skill uses (迷宮技数) in addition to army troops.
  4. LOCK_SR_ONE_HIT_KILL and srBattle1HpEnemies reduce enemy Ｓ体力 to 1 in solo/dungeon
     battles (◆戦闘タイプ == 1 or ◆迷宮戦闘 == 1) without altering enemy Ｓ体力 during
     normal army battles.
  5. Live HUD refresh calls tagBattleLevel@set in solo/dungeon battles and exports
     inSoloBattle + personal-battle character stats in live JSON.
  6. Cross-platform UI contract parity across Android, iOS/macOS, Windows, Linux Desktop,
     Web, HarmonyOS NEXT, and Switch/Vita.

Run: python3 -m unittest xsystem4/test/native/test_sengoku_rance_personal_battle_regressions.py
"""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = ROOT.parent


def extract_function(rel_path: str, signature_prefix: str) -> str:
    source = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
    idx = source.index(signature_prefix)
    start = source.rfind("\n", 0, idx) + 1
    brace = source.index("{", idx)
    depth = 1
    end = brace + 1
    while depth > 0:
        if source[end] == "{":
            depth += 1
        elif source[end] == "}":
            depth -= 1
        end += 1
    return source[start:end]


def extract_macros(rel_path: str, prefix: str) -> str:
    return "\n".join(
        line for line in (REPO_ROOT / rel_path).read_text(encoding="utf-8").splitlines()
        if line.startswith(prefix)
    )


def compile_and_run_c(code: str, extra_sources=(), extra_includes=()) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        c_path = Path(tmp) / "test.c"
        exe_path = Path(tmp) / "test"
        c_path.write_text(code, encoding="utf-8")
        cmd = [
            os.environ.get("CC", "cc"),
            "-std=c11",
            "-D_DEFAULT_SOURCE",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-I", str(ROOT / "include"),
            "-I", str(ROOT / "src"),
        ]
        for inc in extra_includes:
            cmd.extend(["-I", str(inc)])
        cmd.append(str(c_path))
        for src in extra_sources:
            cmd.append(str(src))
        cmd.extend(["-o", str(exe_path)])
        subprocess.run(cmd, check=True)
        res = subprocess.run([str(exe_path)], check=True, capture_output=True, text=True)
        return res.stdout.strip()


class SengokuRancePersonalBattleTests(unittest.TestCase):
    def test_real_c_personal_battle_stats_locks_sync_and_hud(self):
        sr_macros = "\n".join([
            extract_macros("xsystem4/src/modifier.c", "#define LOCK_SR_"),
            extract_macros("xsystem4/src/modifier.c", "#define SR_G_"),
            extract_macros("xsystem4/src/modifier.c", "#define SR_M_ITEM_"),
            extract_macros("xsystem4/src/modifier.c", "#define SR_M_CHARA_"),
            extract_macros("xsystem4/src/modifier.c", "#define SR_FN_"),
            extract_macros("xsystem4/src/modifier.c", "#define SR_MAX_ITEMS"),
        ])

        fn_names = [
            "static int sr_find_member_idx(",
            "static bool sr_member_matches_type(",
            "static int sr_find_member_idx_typed(",
            "static void vm_inspect_sr_ain(",
            "static struct page *sr_faction_char_array(",
            "static struct page *sr_get_chara_page(",
            "static struct page *sr_battle_widgets(",
            "static bool sr_is_active_busho(",
            "static int sr_get_busho_index(",
            "static void sr_refresh_battle_hp(",
            "static bool sr_is_solo_battle(",
            "static void sr_refresh_battle_level(",
            "static int sr_detect_player_faction(",
            "static bool sr_has_active_roster_unit(",
            "static bool sr_is_in_battle(",
            "static int32_t sr_calc_solo_max_hp(",
            "static void sr_heal_chara_unit(",
            "static void sr_boost_chara_unit(",
            "static void sr_collect_battle_ally_copies(",
            "static struct page *sr_match_battle_ally_copy(",
            "static struct page *sr_find_battle_ally_copy(",
            "static void sr_iterate_battle_roster(",
            "static void vm_enforce_sr_locks(",
            "static struct page *sr_items_array(",
            "static void sr_clean_item_text(",
            "static struct page *sr_get_item_page(",
            "static char *sr_item_name_utf8(",
            "static bool sr_item_is_stackable(",
            "static void sr_item_unequip_from_faction(",
            "static bool sr_apply_single_item_edit(",
            "static void sr_apply_char_edit(",
            "static void vm_execute_sr_action(",
            "static void vm_sr_populate_live_state_json(",
        ]
        extracted = "\n\n".join(extract_function("xsystem4/src/modifier.c", sig) for sig in fn_names)

        harness = (
            r'''
#include <assert.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "cJSON.h"

static pthread_mutex_t g_mod_mutex = PTHREAD_MUTEX_INITIALIZER;

enum ain_data_type {
    AIN_VOID = 0,
    AIN_INT = 10,
    AIN_STRING = 12,
    AIN_STRUCT = 13,
    AIN_LONG_INT = 55,
};
struct ain_type { enum ain_data_type data; int struc; int rank; };
struct ain_variable { char *name; struct ain_type type; };
struct ain_struct { char *name; int nr_members; struct ain_variable *members; };
struct ain_function { char *name; int nr_args; struct ain_type return_type; };
struct ain {
    int nr_globals;
    struct ain_variable *globals;
    int nr_structures;
    struct ain_struct *structures;
    int nr_functions;
    struct ain_function *functions;
};

enum page_type { GLOBAL_PAGE = 0, ARRAY_PAGE = 1, STRUCT_PAGE = 2 };
union vm_value { int32_t i; float f; };
struct page {
    enum page_type type;
    int index;
    struct { int rank; } array;
    int nr_vars;
    union vm_value *values;
};
struct heap_slot { struct page *page; };
struct string { int size; char text[256]; };

static struct ain *ain = NULL;
static bool game_sengokurance = true;
static struct heap_slot heap[64];
static struct string g_strings[64];
static int g_sr_lock_mask = 0;
static bool g_has_sr_lock_mask_init = false;
static int g_live_lock_mask = 0;

static int hud_hp_calls = 0;
static int hud_lv_calls = 0;
static int last_lv_slot = -1, last_lv_f = -1, last_lv_c = -1;

static bool vm_globals_ready(void) { return ain != NULL && heap[0].page != NULL; }
static union vm_value global_get(int idx) { return heap[0].page->values[idx]; }
static struct page *vm_safe_get_page(int slot) {
    return (slot >= 0 && slot < 64) ? heap[slot].page : NULL;
}
static struct page *vm_get_global_page_idx(int idx) {
    if (!vm_globals_ready() || idx < 0 || idx >= heap[0].page->nr_vars)
        return NULL;
    return vm_safe_get_page(heap[0].page->values[idx].i);
}
static bool string_index_valid(int idx) { return idx >= 1 && idx < 64 && g_strings[idx].size > 0; }
static struct string *heap_get_string(int idx) { return &g_strings[idx]; }
static int vm_find_global_idx(const char *n1, const char *n2) {
    if (!ain) return -1;
    for (int i = 0; i < ain->nr_globals; i++) {
        const char *gn = ain->globals[i].name;
        if (!gn) continue;
        if (n1 && !strcmp(gn, n1)) return i;
        if (n2 && !strcmp(gn, n2)) return i;
    }
    return -1;
}
static int ain_get_struct(struct ain *a, const char *name) {
    if (!a || !name) return -1;
    for (int i = 0; i < a->nr_structures; i++) {
        if (a->structures[i].name && !strcmp(a->structures[i].name, name))
            return i;
    }
    return -1;
}
static int ain_get_function(struct ain *a, const char *name) {
    if (!a || !name) return -1;
    for (int i = 0; i < a->nr_functions; i++) {
        if (a->functions[i].name && !strcmp(a->functions[i].name, name))
            return i;
    }
    return -1;
}
static int vm_find_hud_setter(const char *name) {
    if (!strcmp(name, "tagBattleHp@set")) return 101;
    if (!strcmp(name, "tagBattleLevel@set")) return 102;
    return -1;
}
static bool vm_callstack_has_fno(int fno) { (void)fno; return false; }
static void vm_call_hud_setter(int fno, int slot, int first, int second) {
    if (fno == 101) {
        hud_hp_calls++;
    } else if (fno == 102) {
        hud_lv_calls++;
        last_lv_slot = slot;
        last_lv_f = first;
        last_lv_c = second;
    }
}
static int vm_dd_call_int_0(int fno, int slot, int fallback) {
    (void)fno;
    /* Slot 20 = ally battle widget -> gs[0][11]; Slot 21 = enemy battle widget -> gs[0][21] */
    if (slot == 20) return 11;
    if (slot == 21) return 21;
    return fallback;
}
static int32_t vm_dd_clamp(int32_t v, int32_t lo, int32_t hi) {
    return v < lo ? lo : (v > hi ? hi : v);
}
static char *mod_sjis2utf_safe(const char *src, size_t len) {
    char *out = malloc(len + 1);
    memcpy(out, src, len);
    out[len] = '\0';
    return out;
}
static void vm_apply_ui_scale_from_json(cJSON *act, bool *persist_cfg, int *save_mask) {
    (void)act; (void)persist_cfg; (void)save_mask;
}
static void persist_modifier_config_from_native(int mask) { (void)mask; }
static bool sr_unlock_ng_plus(void) { return false; }
static bool sr_unlock_gallery(void) { return false; }
static bool sr_save_global_data(void) { return false; }

static union vm_value *vm_get_struct_member(struct page *p, const char *n1, const char *n2) {
    (void)n2;
    if (!p || p->type != STRUCT_PAGE || !ain || p->index < 0 || p->index >= ain->nr_structures)
        return NULL;
    struct ain_struct *st = &ain->structures[p->index];
    for (int i = 0; i < st->nr_members && i < p->nr_vars; i++) {
        if (st->members[i].name && !strcmp(st->members[i].name, n1))
            return &p->values[i];
    }
    return NULL;
}
static struct page *vm_get_field_page(struct page *p, const char *n1, const char *n2) {
    union vm_value *v = vm_get_struct_member(p, n1, n2);
    return v ? vm_safe_get_page(v->i) : NULL;
}
static int vm_get_field_int(struct page *p, const char *n1, const char *n2, int fallback) {
    union vm_value *v = vm_get_struct_member(p, n1, n2);
    return v ? v->i : fallback;
}

'''
            + sr_macros
            + r'''

static struct ain *s_sr_inspected_ain = NULL;
static bool s_sr_compatible = false;
static int s_sr_glob_seiryoku = -1;
static int s_sr_glob_gs = -1;
static int s_sr_glob_items = -1;
static int s_sr_glob_turn = -1;
static int s_sr_glob_sat = -1;
static int s_sr_glob_gold = -1;
static int s_sr_glob_troop_lim = -1;
static int s_sr_glob_ap = -1;
static int s_sr_glob_ap_max = -1;
static int s_sr_glob_battle = -1;
static int s_sr_glob_battle_type = -1;
static int s_sr_glob_dungeon_battle = -1;
static int s_sr_glob_pii = -1;
static int s_sr_glob_system_bar = -1, s_sr_glob_battle_place = -1;
static int s_sr_glob_gm = -1, s_sr_glob_gsave = -1;
static int s_sr_glob_cg_mode = -1, s_sr_glob_music_mode = -1;
static int s_sr_glob_prolog = -1, s_sr_glob_end_flag = -1;
static int s_sr_glob_global_data = -1;
static int s_sr_fn_set_number = -1, s_sr_fn_set_battle_hp = -1, s_sr_fn_set_battle_level = -1, s_sr_fn_get_busho_no = -1;
static int s_sr_fn_save_global = -1, s_sr_fn_global_data_save = -1, s_sr_fn_clear_flag = -1;
static int s_sr_st_chara = -1;
static int s_sr_st_seiryoku = -1;
static int s_sr_st_item = -1;
static int s_sr_m_item_count = -1;
static int s_sr_m_item_name = -1;
static int s_sr_m_item_desc = -1;
static int s_sr_m_item_type = -1;
static int s_sr_m_item_found = -1;
static int s_sr_m_chara_item = -1;
static int s_sr_m_chara_meikyu = -1;
static int s_sr_m_chara_s_hp = -1;
static int s_sr_m_chara_s_hp_max = -1;
static int s_sr_m_chara_s_lv = -1;
static int s_sr_m_chara_s_lv_max = -1;
static int s_sr_m_chara_s_class = -1;
static int s_sr_m_chara_s_exp = -1;
static int s_sr_m_chara_aa = -1;
static int s_sr_m_chara_bb = -1;
static int s_sr_m_chara_kojin = -1;
static bool s_sr_extra_gm_scanned = false;
static uint64_t s_sr_extra_gm_lo = 0, s_sr_extra_gm_hi = 0;

struct sr_battle_ally_cache {
    struct page *copies[9];
    int count;
};

'''
            + extracted
            + r'''

static void set_str(int idx, const char *s) {
    size_t n = strlen(s);
    g_strings[idx].size = (int)n;
    memcpy(g_strings[idx].text, s, n + 1);
}

int main(void) {
    memset(heap, 0, sizeof(heap));
    memset(g_strings, 0, sizeof(g_strings));
    set_str(1, "Rance");
    set_str(2, "Sill");
    set_str(3, "BossDemon");

    static struct ain_variable chara_members[70];
    memset(chara_members, 0, sizeof(chara_members));
    for (int i = 0; i < 70; i++) chara_members[i].type.data = AIN_LONG_INT;
    chara_members[0].type.data = AIN_STRING;
    chara_members[21].name = "\x95\xba\x90\x94";
    chara_members[23].name = "\x95\xba\x90\x94\x8d\x87\x90\xed";
    chara_members[31].name = SR_M_CHARA_MEIKYU_SJIS;
    chara_members[53].name = SR_G_ITEMS_SJIS;
    chara_members[54].name = SR_M_CHARA_S_HP_SJIS;
    chara_members[55].name = SR_M_CHARA_S_HP_MAX_SJIS;
    chara_members[56].name = SR_M_CHARA_S_LV_SJIS;
    chara_members[57].name = SR_M_CHARA_S_LV_MAX_SJIS;
    chara_members[58].name = SR_M_CHARA_S_CLASS_SJIS;
    chara_members[59].name = SR_M_CHARA_S_EXP_SJIS;
    chara_members[60].name = SR_M_CHARA_AA_SJIS;
    chara_members[61].name = SR_M_CHARA_BB_SJIS;
    chara_members[68].name = SR_M_CHARA_KOJIN_SJIS;

    static struct ain_variable battle_members[2] = {
        { "m_nEnable", { AIN_INT, -1, 0 } },
        { "m_nMikataNo", { AIN_INT, -1, 0 } },
    };
    static struct ain_variable place_members[2] = {
        { "m_asMikaBusho", { AIN_STRUCT, -1, 1 } },
        { "m_asTekiBusho", { AIN_STRUCT, -1, 1 } },
    };
    static struct ain_variable busho_members[6] = {
        { "m_sBushoNo", { AIN_STRUCT, 4, 0 } },
        { "m_bBattle",  { AIN_INT, -1, 0 } },
        { "m_bDestroy", { AIN_INT, -1, 0 } },
        { "m_bShow",    { AIN_INT, -1, 0 } },
        { "m_sHp",      { AIN_STRUCT, 5, 0 } },
        { "m_sLevel",   { AIN_STRUCT, 5, 0 } },
    };
    static struct ain_variable id_members[2] = {
        { "m_nSeiryokuNo", { AIN_INT, -1, 0 } },
        { "m_nCharaNo",    { AIN_INT, -1, 0 } },
    };
    static struct ain_variable widget_members[1] = {
        { "m_bShow", { AIN_INT, -1, 0 } },
    };

    static struct ain_struct structs[6] = {
        { "s\x83L\x83\x83\x83\x89", 70, chara_members },
        { "tagBattle", 2, battle_members },
        { "tagBattlePlace", 2, place_members },
        { "tagBattleBusho", 6, busho_members },
        { "tagBushoNo", 2, id_members },
        { "tagWidget", 1, widget_members },
    };

    static struct ain_variable globals[12] = {
        { "gs", { AIN_STRUCT, 0, 2 } },
        { SR_G_GOLD, { AIN_LONG_INT, -1, 0 } },
        { SR_G_AP, { AIN_LONG_INT, -1, 0 } },
        { SR_G_AP_MAX, { AIN_LONG_INT, -1, 0 } },
        { SR_G_TURN, { AIN_LONG_INT, -1, 0 } },
        { SR_G_SATISFACTION, { AIN_LONG_INT, -1, 0 } },
        { SR_G_TROOP_LIMIT, { AIN_LONG_INT, -1, 0 } },
        { "g_sBattle", { AIN_STRUCT, 1, 0 } },
        { "g_sPlace", { AIN_STRUCT, 2, 0 } },
        { SR_G_BATTLE_TYPE_SJIS, { AIN_LONG_INT, -1, 0 } },
        { SR_G_DUNGEON_BATTLE_SJIS, { AIN_LONG_INT, -1, 0 } },
        { SR_G_PII_SJIS, { AIN_LONG_INT, -1, 0 } },
    };
    static struct ain_function funcs[1] = {
        { "tagBattleBusho@getBushoNo", 0, { AIN_INT, -1, 0 } },
    };
    static struct ain test_ain = { 12, globals, 6, structs, 1, funcs };
    ain = &test_ain;

    static union vm_value gvals[12];
    static struct page gpage = { GLOBAL_PAGE, 0, {0}, 12, gvals };
    heap[0].page = &gpage;

    /* gs[2] = { row0 (battle scratch), row1 (player faction 1) } */
    static union vm_value gs_rows[2] = { {2}, {3} };
    static struct page gs_page = { ARRAY_PAGE, 0, {2}, 2, gs_rows };
    static union vm_value row0_slots[24];
    static struct page row0_page = { ARRAY_PAGE, 0, {1}, 24, row0_slots };
    static union vm_value row1_slots[4] = { {0}, {4}, {5}, {0} };
    static struct page row1_page = { ARRAY_PAGE, 0, {1}, 4, row1_slots };
    heap[1].page = &gs_page;
    heap[2].page = &row0_page;
    heap[3].page = &row1_page;

    /* Strategic roster characters: Rance (faction 1, idx 1) & Sill (faction 1, idx 2) */
    static union vm_value rance_vals[70], sill_vals[70];
    static struct page rance_p = { STRUCT_PAGE, 0, {0}, 70, rance_vals };
    static struct page sill_p  = { STRUCT_PAGE, 0, {0}, 70, sill_vals };
    memset(rance_vals, 0, sizeof(rance_vals));
    memset(sill_vals, 0, sizeof(sill_vals));
    rance_vals[0].i = 1; rance_vals[1].i = 1000; rance_vals[2].i = 77;
    rance_vals[19].i = 0; /* male */
    rance_vals[21].i = 200; rance_vals[22].i = 500; rance_vals[23].i = 200;
    rance_vals[29].i = 3; rance_vals[30].i = 1; rance_vals[31].i = 1;
    rance_vals[54].i = 80; rance_vals[55].i = 230; rance_vals[56].i = 20; rance_vals[57].i = 30;
    rance_vals[58].i = 34; /* warrior mult=9 */

    sill_vals[0].i = 2; sill_vals[1].i = 1001; sill_vals[2].i = 78;
    sill_vals[19].i = 1; /* female (90% HP) */
    sill_vals[21].i = 100; sill_vals[22].i = 300; sill_vals[23].i = 100;
    sill_vals[29].i = 4; sill_vals[30].i = 0; sill_vals[31].i = 0;
    sill_vals[54].i = 50; sill_vals[55].i = 100; sill_vals[56].i = 15; sill_vals[57].i = 35;
    sill_vals[58].i = 40; /* mage mult=3 */
    heap[4].page = &rance_p;
    heap[5].page = &sill_p;

    /* Battle copies in gs[0][11] (Rance), gs[0][12] (story ally, AA=0), gs[0][21] (Boss enemy) */
    static union vm_value b_rance_vals[70], b_story_vals[70], b_boss_vals[70];
    static struct page b_rance_p = { STRUCT_PAGE, 0, {0}, 70, b_rance_vals };
    static struct page b_story_p = { STRUCT_PAGE, 0, {0}, 70, b_story_vals };
    static struct page b_boss_p  = { STRUCT_PAGE, 0, {0}, 70, b_boss_vals };
    memcpy(b_rance_vals, rance_vals, sizeof(rance_vals));
    b_rance_vals[60].i = 1; /* AA = player faction */
    b_rance_vals[61].i = 1; /* BB = charIdx 1 */
    b_rance_vals[54].i = 42; /* damaged mid-battle */

    memset(b_story_vals, 0, sizeof(b_story_vals));
    b_story_vals[0].i = 2; b_story_vals[1].i = 1099; b_story_vals[2].i = 0;
    b_story_vals[21].i = 100; b_story_vals[22].i = 300; b_story_vals[23].i = 100;
    b_story_vals[29].i = 2; b_story_vals[30].i = 0; b_story_vals[31].i = 0;
    b_story_vals[54].i = 30; b_story_vals[55].i = 150; b_story_vals[56].i = 10; b_story_vals[57].i = 25;

    memset(b_boss_vals, 0, sizeof(b_boss_vals));
    b_boss_vals[0].i = 3; b_boss_vals[1].i = 1093; b_boss_vals[2].i = 999;
    b_boss_vals[21].i = 500; b_boss_vals[22].i = 500; b_boss_vals[23].i = 500;
    b_boss_vals[54].i = 9999; b_boss_vals[55].i = 9999; b_boss_vals[56].i = 80; b_boss_vals[57].i = 99;

    heap[6].page = &b_rance_p;
    heap[7].page = &b_story_p;
    heap[8].page = &b_boss_p;
    row0_slots[11].i = 6;
    row0_slots[12].i = 7;
    row0_slots[21].i = 8;

    /* Battle structs & widgets */
    static union vm_value bt_vals[2] = { {1}, {1} }; /* m_nEnable=1, m_nMikataNo=1 */
    static struct page bt_p = { STRUCT_PAGE, 1, {0}, 2, bt_vals };
    static union vm_value mika_arr[1] = { {20} };
    static union vm_value teki_arr[1] = { {21} };
    static struct page mika_p = { ARRAY_PAGE, 3, {1}, 1, mika_arr };
    static struct page teki_p = { ARRAY_PAGE, 3, {1}, 1, teki_arr };
    static union vm_value place_vals[2] = { {11}, {12} };
    static struct page place_p = { STRUCT_PAGE, 2, {0}, 2, place_vals };

    static union vm_value wid_show[1] = { {1} };
    static struct page hp_wid_p = { STRUCT_PAGE, 5, {0}, 1, wid_show };
    static struct page lv_wid_p = { STRUCT_PAGE, 5, {0}, 1, wid_show };
    static union vm_value ally_id_vals[2] = { {0}, {77} };
    static union vm_value enemy_id_vals[2] = { {0}, {999} };
    static struct page ally_id_p = { STRUCT_PAGE, 4, {0}, 2, ally_id_vals };
    static struct page enemy_id_p = { STRUCT_PAGE, 4, {0}, 2, enemy_id_vals };
    static union vm_value ally_busho_vals[6]  = { {15}, {1}, {0}, {1}, {13}, {14} };
    static union vm_value enemy_busho_vals[6] = { {16}, {1}, {0}, {1}, {13}, {14} };
    static struct page ally_busho_p  = { STRUCT_PAGE, 3, {0}, 6, ally_busho_vals };
    static struct page enemy_busho_p = { STRUCT_PAGE, 3, {0}, 6, enemy_busho_vals };

    heap[10].page = &bt_p;
    heap[11].page = &mika_p;
    heap[12].page = &teki_p;
    heap[13].page = &hp_wid_p;
    heap[14].page = &lv_wid_p;
    heap[15].page = &ally_id_p;
    heap[16].page = &enemy_id_p;
    heap[17].page = &place_p;
    heap[20].page = &ally_busho_p;
    heap[21].page = &enemy_busho_p;

    gvals[0].i = 1;  /* gs */
    gvals[1].i = 5000;
    gvals[2].i = 2;
    gvals[3].i = 3;
    gvals[4].i = 10; /* turn */
    gvals[7].i = 10; /* g_sBattle */
    gvals[8].i = 17; /* g_sPlace */
    gvals[9].i = 0;  /* ◆戦闘タイプ = 0 (army battle) */
    gvals[10].i = 0; /* ◆迷宮戦闘 = 0 */
    gvals[11].i = 1; /* ◆Ｐｉｉ = 1 */

    vm_inspect_sr_ain();
    assert(s_sr_compatible);
    assert(s_sr_m_chara_s_hp == 54 && s_sr_m_chara_s_lv == 56 && s_sr_m_chara_meikyu == 31);

    /* 1. Army battle: ONE_HIT_KILL drops enemy battleTroops (23) to 1, leaves enemy Ｓ体力 (54) intact */
    vm_enforce_sr_locks(LOCK_SR_ONE_HIT_KILL);
    assert(b_boss_vals[23].i == 1);
    assert(b_boss_vals[54].i == 9999);
    sr_refresh_battle_level(true);
    assert(hud_lv_calls == 0); /* not solo battle -> skips tagBattleLevel@set */

    /* 2. Switch to personal battle (◆戦闘タイプ = 1): ONE_HIT_KILL & srBattle1HpEnemies drop enemy Ｓ体力 to 1 */
    gvals[9].i = 1;
    b_boss_vals[23].i = 500;
    vm_execute_sr_action("{\"srBattle1HpEnemies\":true}");
    assert(b_boss_vals[54].i == 1);
    assert(b_boss_vals[23].i == 500);

    /* 3. HUD HP & level refresh both run in solo battle */
    sr_refresh_battle_hp(true);
    assert(hud_hp_calls == 1);
    sr_refresh_battle_level(true);
    assert(hud_lv_calls == 1 && last_lv_slot == 14 && last_lv_f == 0 && last_lv_c == 11);

    /* 4. Live JSON reflects inSoloBattle=true and live battle copy HP (42, not strategic 80) */
    cJSON *live = cJSON_CreateObject();
    vm_sr_populate_live_state_json(live);
    assert(cJSON_IsTrue(cJSON_GetObjectItem(live, "inSoloBattle")));
    assert(cJSON_GetObjectItem(live, "enemyTotalTroops")->valueint == 1);
    cJSON *chars = cJSON_GetObjectItem(live, "srCharacters");
    assert(cJSON_GetArraySize(chars) == 2);
    cJSON *jr = cJSON_GetArrayItem(chars, 0);
    assert(cJSON_GetObjectItem(jr, "sLevel")->valueint == 20);
    assert(cJSON_GetObjectItem(jr, "sHp")->valueint == 42);
    assert(cJSON_GetObjectItem(jr, "meikyuWaza")->valueint == 1);
    cJSON_Delete(live);

    /* 5. srCharEdit raising sLevel=99 auto-raises sLevelMax=99, scales sHpMax/sHp, and syncs live battle copy! */
    vm_execute_sr_action("{\"srCharEdit\":{\"factionIdx\":1,\"charIdx\":1,\"sLevel\":99,\"meikyuWaza\":3}}");
    /* Warrior mult=9: 50 + 99*9 = 941 */
    assert(rance_vals[56].i == 99 && rance_vals[57].i == 99);
    assert(rance_vals[55].i == 941 && rance_vals[54].i == 80 + (941 - 230));
    assert(rance_vals[31].i == 3);
    assert(b_rance_vals[56].i == 99 && b_rance_vals[57].i == 99);
    assert(b_rance_vals[55].i == 941 && b_rance_vals[54].i == 42 + (941 - 230));
    assert(b_rance_vals[31].i == 3 && b_rance_vals[30].i == 3);

    /* Female mage Sill: mult=3, 90% -> (50 + 99*3) * 90 / 100 = 347 * 90 / 100 = 312 */
    vm_execute_sr_action("{\"srCharEdit\":{\"factionIdx\":1,\"charIdx\":2,\"sLevel\":99}}");
    assert(sill_vals[56].i == 99 && sill_vals[57].i == 99 && sill_vals[55].i == 312);

    /* Explicit sHpMax/sHp=9999 is respected without clobbering */
    vm_execute_sr_action("{\"srCharEdit\":{\"factionIdx\":1,\"charIdx\":2,\"sLevel\":50,\"sHpMax\":9999,\"sHp\":9999}}");
    assert(sill_vals[56].i == 50 && sill_vals[55].i == 9999 && sill_vals[54].i == 9999);

    /* 6. LOCK_SR_ALLY_FULL_HP & srHealAllTroops restore personal HP and dungeon skill uses */
    b_rance_vals[54].i = 10;
    b_rance_vals[31].i = 0;
    sill_vals[54].i = 5;
    sill_vals[31].i = 0;
    vm_enforce_sr_locks(LOCK_SR_ALLY_FULL_HP);
    assert(b_rance_vals[54].i == 941 && b_rance_vals[31].i == 3);
    assert(sill_vals[54].i == 9999 && sill_vals[31].i == 4);

    /* 7. srBoostAllParty boosts BOTH strategic roster AND battle copies (including story-only AA=0 ally) */
    vm_execute_sr_action("{\"srBoostAllParty\":true}");
    assert(rance_vals[56].i == 99 && rance_vals[57].i == 99 && rance_vals[55].i == 9999 && rance_vals[54].i == 9999);
    assert(b_rance_vals[56].i == 99 && b_rance_vals[55].i == 9999 && b_rance_vals[54].i == 9999);
    assert(b_story_vals[56].i == 99 && b_story_vals[57].i == 99 && b_story_vals[55].i == 9999 && b_story_vals[54].i == 9999);
    assert(b_story_vals[31].i == 2 && b_story_vals[30].i == 2);

    /* 8. Dungeon battle flag (◆迷宮戦闘 = 1) alone also triggers solo-battle 1-HP enemy drain */
    gvals[9].i = 0;
    gvals[10].i = 1;
    b_boss_vals[54].i = 4500;
    vm_enforce_sr_locks(LOCK_SR_ONE_HIT_KILL);
    assert(b_boss_vals[54].i == 1);

    /* 9. Individual-HP boss (個人 == 1, member 68) in standard army battle (solo == false)
     *    must ALSO have Ｓ体力 (54) drained to 1 HP! */
    gvals[9].i = 0;
    gvals[10].i = 0;
    b_boss_vals[68].i = 1;
    b_boss_vals[23].i = 800;
    b_boss_vals[54].i = 6666;
    vm_enforce_sr_locks(LOCK_SR_ONE_HIT_KILL);
    assert(b_boss_vals[54].i == 1);
    assert(b_boss_vals[23].i == 800);
    b_boss_vals[68].i = 0;

    /* 10. Full-form UI submit in solo battle:
     *     (a) Editing wazaNow while submitting unchanged pre-filled meikyuWaza must NOT clobber wazaNow!
     *     (b) Increasing sLevel while submitting unchanged pre-filled sHpMax/sHp must still auto-scale! */
    gvals[9].i = 1;
    rance_vals[30].i = 1;
    rance_vals[31].i = 1;
    b_rance_vals[30].i = 1;
    b_rance_vals[31].i = 1;
    vm_execute_sr_action("{\"srCharEdit\":{\"factionIdx\":1,\"charIdx\":1,\"wazaNow\":5,\"meikyuWaza\":1}}");
    assert(rance_vals[30].i == 5 && rance_vals[31].i == 5);
    assert(b_rance_vals[30].i == 5 && b_rance_vals[31].i == 5);

    sill_vals[56].i = 10;
    sill_vals[57].i = 50;
    sill_vals[55].i = 72;
    sill_vals[54].i = 50;
    vm_execute_sr_action("{\"srCharEdit\":{\"factionIdx\":1,\"charIdx\":2,\"sLevel\":99,\"sHpMax\":72,\"sHp\":50}}");
    assert(sill_vals[56].i == 99 && sill_vals[57].i == 99);
    assert(sill_vals[55].i == 312 && sill_vals[54].i == 50 + (312 - 72));

    /* 11. inSoloBattle must be false when inBattle is false even if dungeon flag remains set */
    bt_vals[0].i = 0; /* g_sBattle.m_nEnable = 0 */
    gvals[9].i = 1;
    cJSON *live_oob = cJSON_CreateObject();
    vm_sr_populate_live_state_json(live_oob);
    assert(cJSON_IsFalse(cJSON_GetObjectItem(live_oob, "inBattle")));
    assert(cJSON_IsFalse(cJSON_GetObjectItem(live_oob, "inSoloBattle")));
    cJSON_Delete(live_oob);

    puts("PERSONAL_BATTLE_OK");
    return 0;
}
'''
        )

        out = compile_and_run_c(
            harness,
            extra_sources=[ROOT / "src/cJSON.c"],
            extra_includes=[ROOT / "src"],
        )
        self.assertEqual(out, "PERSONAL_BATTLE_OK")

    def test_cross_platform_sr_personal_battle_fields_parity(self):
        required_keys = {"sLevel", "sLevelMax", "sHp", "sHpMax", "meikyuWaza"}

        # 1. Android FloatingModifierOverlay.kt
        kt = (REPO_ROOT / "project/app/src/main/java/io/github/kichikuou/xsystem4/FloatingModifierOverlay.kt").read_text(encoding="utf-8")
        for k in required_keys:
            self.assertIn(f'Triple("{k}"', kt, f"Android missing field {k}")
        self.assertIn('put("sLevel", 99)', kt)
        self.assertIn('put("sHpMax", 9999)', kt)

        # 2. iOS & macOS ModifierGamePanels.swift
        swift = (REPO_ROOT / "ios/App/ModifierGamePanels.swift").read_text(encoding="utf-8")
        for k in required_keys:
            self.assertIn(f'.init("{k}"', swift, f"iOS/macOS missing field {k}")
        self.assertIn('"sLevel": 99', swift)

        # 3. Windows ModifierGameCatalog.cs
        win_cs = (REPO_ROOT / "windows/AliceHub.Core/ModifierGameCatalog.cs").read_text(encoding="utf-8")
        for k in required_keys:
            self.assertIn(f'F("{k}"', win_cs, f"Windows missing field {k}")

        # 4. Linux Desktop modifier-catalog.json
        linux_cat = json.loads((REPO_ROOT / "linux-desktop/data/modifier-catalog.json").read_text(encoding="utf-8"))
        sr_linux = next(g for g in linux_cat["games"] if g["id"] == "sengokurance")
        linux_keys = {f["key"] for f in sr_linux["charGroups"][0]["fields"]}
        self.assertTrue(required_keys.issubset(linux_keys), f"Linux missing {required_keys - linux_keys}")

        # 5. Web modifier_catalog.js
        web_js = (REPO_ROOT / "web/js/modifier_catalog.js").read_text(encoding="utf-8")
        sr_block = web_js.split('"sengokurance": {', 1)[1].split('"rance01": {', 1)[0]
        web_keys = set(re.findall(r'"key":\s*"([^"]+)"', sr_block))
        self.assertTrue(required_keys.issubset(web_keys), f"Web missing {required_keys - web_keys}")

        # 6. HarmonyOS NEXT ModifierCatalog.ets
        ohos = (REPO_ROOT / "ohos/entry/src/main/ets/overlay/ModifierCatalog.ets").read_text(encoding="utf-8")
        for k in required_keys:
            self.assertIn(f"'{k}', '{k}'", ohos, f"OHOS missing field {k}")
        self.assertIn('"sLevel":99', ohos)

        # 7. Switch / Vita runtime_menu_system4.c
        sw = (REPO_ROOT / "cmake/switch/hub/runtime_menu_system4.c").read_text(encoding="utf-8")
        self.assertIn('"sHp"', sw)
        self.assertIn('"sHpMax"', sw)
        m = re.search(r"LIVE_MAX_FIELDS\s*=\s*(\d+)", sw)
        self.assertIsNotNone(m, "LIVE_MAX_FIELDS enum not found")
        self.assertGreaterEqual(int(m.group(1)), 20, "LIVE_MAX_FIELDS too small for SR personal battle fields")

        # 8. Android GameModifierActivity & OHOS fallback labels updated
        act_kt = (REPO_ROOT / "project/app/src/main/java/io/github/kichikuou/xsystem4/GameModifierActivity.kt").read_text(encoding="utf-8")
        self.assertIn("个人HP", act_kt)
        ohos_panel = (REPO_ROOT / "ohos/entry/src/main/ets/overlay/ModifierPanel.ets").read_text(encoding="utf-8")
        self.assertIn("我方兵力/个人HP常满", ohos_panel)
        self.assertIn("敌方 1 兵/1 HP 秒杀", ohos_panel)


if __name__ == "__main__":
    unittest.main()
