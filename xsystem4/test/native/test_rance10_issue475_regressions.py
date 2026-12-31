#!/usr/bin/env python3
"""Regression tests for Rance 10 Issue #475 (Item Card clipping & War Situation gauge offset).

Compiles the real production implementations from:
  - xsystem4/src/parts/construction.c (build_draw_cut_cg)
  - xsystem4/src/parts/parts.c        (calculate_offset, parts_common_recalculate_hitbox,
                                       parts_recalculate_hitbox, parts_local_position,
                                       parts_apply_local_matrix, parts_apply_local_transform,
                                       parts_world_matrix, parts_set_dims)
  - xsystem4/src/parts/layoutbox.c    (parts_get_child_layout_size, parts_get_layout_size_impl,
                                       parts_do_layout_impl, parts_update_layout_tree_impl,
                                       parts_update_layout_tree)
against the real parts_internal.h header to verify:
  1. PARTS_CP_ALPHA_BLEND_CUT_CG adds straight-alpha coverage for all games (including Rance 10
     item cards where the gold arch & element emblem bezel extend into dst.a == 0), while
     PARTS_CP_DRAW_CUT_CG still preserves destination alpha.
  2. Centered user components (component_type == 15, origin_mode == 5) whose first child also
     carries origin_mode == 5 (Rance 10 SituationGauge inside Gauge_0..7) do not double-shift
     by (-w/2, -h/2) and scale symmetrically during FadeIn.
  3. Non-centered children inside centered/edge-aligned user components (Dohna Dohna ResultImage,
     Rance 10 FriendPanel / TextButton, Dohna Dohna MoneyView / DungeonSelector) keep their full
     container origin offset.
  4. Top-left user components (origin_mode == 1) with centered children (Rance 10 NumberJp2) keep
     their child's centering without cancellation.
  5. Multi-child user components offset all children using the first child's origin_offset, and
     mutating the first child's origin_mode invalidates sibling world_matrix caches via
     parts_update_layout_tree.

Run: python3 xsystem4/test/native/test_rance10_issue475_regressions.py
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


def extract_c_function(path: Path, signature_prefix: str) -> str:
    src = path.read_text(encoding="utf-8")
    pos = 0
    while True:
        idx = src.find(signature_prefix, pos)
        if idx < 0:
            raise AssertionError(f"Could not find definition of {signature_prefix!r} in {path}")
        semi = src.find(";", idx)
        brace = src.find("{", idx)
        if brace >= 0 and (semi < 0 or brace < semi):
            break
        pos = idx + len(signature_prefix)
    start = src.rfind("\n", 0, idx) + 1
    depth = 1
    i = brace + 1
    while depth:
        ch = src[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        i += 1
    return src[start:i]


def pkg_flags(pkg: str, flag: str = "--cflags"):
    try:
        res = subprocess.run(
            ["pkg-config", flag, pkg],
            check=True,
            capture_output=True,
            text=True,
        )
        return res.stdout.strip().split()
    except Exception:
        return None


class Rance10Issue475RegressionTests(unittest.TestCase):
    def test_alpha_blend_cut_cg_applies_straight_alpha_for_rance10_item_cards(self):
        build_fn = extract_c_function(
            ROOT / "src/parts/construction.c",
            "static bool build_draw_cut_cg(",
        )
        self.assertNotIn("game_okusama", build_fn)

        code = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

enum { PARTS_CP_DRAW_CUT_CG = 1, PARTS_CP_ALPHA_BLEND_CUT_CG = 2 };
typedef struct { int handle, w, h; float alpha; } Texture;
struct parts_construction_process { struct { Texture texture; } common; };
struct parts_cp_cut_cg { int cg_name, dx, dy, dw, dh, sx, sy, sw, sh; };
struct parts_cp_op { int type; struct parts_cp_cut_cg cut_cg; };

static Texture g_src = { 10, 208, 312, 1.0f };
static int g_straight_calls = 0;
static int g_amap_calls = 0;

static Texture *cproc_get_cached_texture(int name) { return name ? &g_src : NULL; }

static void gfx_copy_stretch_blend_straight_alpha(Texture *dst, int dx, int dy, int dw, int dh,
        Texture *src, int sx, int sy, int sw, int sh) {
    assert(dst->handle == 1 && src == &g_src);
    assert(dx == 0 && dy == 0 && dw == 208 && dh == 312);
    assert(sx == 0 && sy == 0 && sw == 208 && sh == 312);
    g_straight_calls++;
    dst->alpha = src->alpha + dst->alpha * (1.0f - src->alpha);
}

static void gfx_copy_stretch_blend_amap(Texture *dst, int dx, int dy, int dw, int dh,
        Texture *src, int sx, int sy, int sw, int sh) {
    assert(dst->handle == 1 && src == &g_src);
    assert(dx == 0 && dy == 0 && dw == 208 && dh == 312);
    assert(sx == 0 && sy == 0 && sw == 208 && sh == 312);
    g_amap_calls++;
    /* Preserves dst->alpha (GL_ZERO, GL_ONE on alpha). */
}
""" + build_fn + r"""
int main(void) {
    /* Simulate Rance 10 CardConstructProcessCacheFrontItem@Create:
     * Base card arch has alpha == 0 outside the inner dome; BlendCgMaxAlpha
     * (PARTS_CP_ALPHA_BLEND_CUT_CG) draws the gold ring and emblem bezel there. */
    struct parts_construction_process cproc = {
        .common.texture = { .handle = 1, .w = 208, .h = 312, .alpha = 0.0f }
    };
    struct parts_cp_op draw_cmd = { PARTS_CP_DRAW_CUT_CG, { 1, 0, 0, 208, 312, 0, 0, 208, 312 } };
    assert(build_draw_cut_cg(&cproc, &draw_cmd));
    assert(g_amap_calls == 1 && g_straight_calls == 0);
    assert(cproc.common.texture.alpha == 0.0f);

    struct parts_cp_op alpha_cmd = { PARTS_CP_ALPHA_BLEND_CUT_CG, { 1, 0, 0, 208, 312, 0, 0, 208, 312 } };
    assert(build_draw_cut_cg(&cproc, &alpha_cmd));
    assert(g_amap_calls == 1 && g_straight_calls == 1);
    assert(cproc.common.texture.alpha == 1.0f);

    /* Semi-transparent antialiased rim pixel: 0.5 over 0.5 -> 0.75 straight-alpha coverage. */
    cproc.common.texture.alpha = 0.5f;
    g_src.alpha = 0.5f;
    assert(build_draw_cut_cg(&cproc, &alpha_cmd));
    assert(g_straight_calls == 2 && cproc.common.texture.alpha == 0.75f);

    puts("rance10_item_card_alpha_blend_ok");
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            c_path = Path(tmp) / "item_card.c"
            exe_path = Path(tmp) / "item_card"
            c_path.write_text(code, encoding="utf-8")
            subprocess.run(
                [os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra", "-Werror",
                 str(c_path), "-o", str(exe_path)],
                check=True,
            )
            res = subprocess.run([str(exe_path)], check=True, capture_output=True, text=True)
            self.assertEqual(res.stdout.strip(), "rance10_item_card_alpha_blend_ok")

    def test_user_component_origin_deduplication_and_layout_tree(self):
        parts_path = ROOT / "src/parts/parts.c"
        layout_path = ROOT / "src/parts/layoutbox.c"

        extracted_parts = "\n\n".join(
            extract_c_function(parts_path, sig)
            for sig in (
                "static Point calculate_offset(",
                "static void parts_common_recalculate_hitbox(",
                "void parts_recalculate_hitbox(",
                "void parts_set_dims(",
                "SDL_FPoint parts_local_position(",
                "static void parts_apply_local_matrix(",
                "static void parts_apply_local_transform(",
                "void parts_world_matrix(",
            )
        )
        extracted_layout = "\n\n".join(
            extract_c_function(layout_path, sig)
            for sig in (
                "static float layout_wrap_limit(",
                "static void parts_get_child_layout_size(",
                "static void parts_get_layout_size_impl(",
                "void parts_get_layout_size(",
                "static int align_offset_x(",
                "static int align_offset_y(",
                "static void parts_layout_calc_size_horizontal(",
                "static void parts_layout_calc_size_vertical(",
                "static void parts_do_layout_impl(",
                "static void parts_update_layout_tree_impl(",
                "void parts_update_layout_tree(",
            )
        )

        sdl_flags = pkg_flags("sdl2", "--cflags")
        sdl_libs = pkg_flags("sdl2", "--libs")
        self.assertIsNotNone(sdl_flags, "sdl2 pkg-config flags required")
        self.assertIsNotNone(sdl_libs, "sdl2 pkg-config libs required")

        harness = f"""
#include <assert.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <SDL.h>
#include <cglm/cglm.h>

#include "system4.h"
#include "system4/ain.h"
#include "system4/string.h"
#include "xsystem4.h"
#include "parts/parts_internal.h"

struct config config = {{ .view_width = 1920, .view_height = 1080 }};
static struct ain fake_ain = {{ .version = 12 }};
struct ain *ain = &fake_ain;
uint64_t parts_render_gen = 1;
bool parts_v2 = true;
bool parts_hierarchical_matrix = true;
static struct parts_context ctx = {{0}};
struct parts_context *parts_current = &ctx;
static struct parts_context *v2_synced_ctx = &ctx;
static int v2_synced_view_w = 1920;
static int v2_synced_view_h = 1080;
static Point root_pos = {{ 0, 0 }};

bool parts_flat_is_origin_centered(const struct parts_flat *f) {{ (void)f; return false; }}
void parts_widget_get_size(struct parts *parts, int *w, int *h) {{ (void)parts; *w = *h = 0; }}
struct parts *parts_try_get(int no) {{ (void)no; return NULL; }}
void parts_dirty(struct parts *p) {{ (void)p; }}
void parts_component_dirty(struct parts *p) {{ parts_mark_transform_dirty(p); }}
struct parts_state *parts_display_state(struct parts *parts) {{
    if (parts->message_box || parts->panel) return &parts->states[0];
    if (parts->component_type == 1 && parts->widget && parts->widget->checked)
        return parts->widget->enabled ? &parts->widget->checked_states[parts->state] : &parts->widget->checked_disabled;
    return parts->widget && !parts->widget->enabled
        ? &parts->widget->disabled : &parts->states[parts->state];
}}
static void parts_layout_calc_size_horizontal(struct parts_layout_box *lb, struct parts *parts,
        bool cached, int *out_w, int *out_h);
static void parts_layout_calc_size_vertical(struct parts_layout_box *lb, struct parts *parts,
        bool cached, int *out_w, int *out_h);

{extracted_parts}

{extracted_layout}

static void init_part(struct parts *p, int no, int origin_mode, float x, float y) {{
    memset(p, 0, sizeof(*p));
    p->no = no;
    p->origin_mode = origin_mode;
    p->local.pos = (SDL_FPoint){{ x, y }};
    p->local.scale.x = 1.0f;
    p->local.scale.y = 1.0f;
    p->local.show = true;
    p->world_matrix_self = p;
    TAILQ_INIT(&p->children);
}}

static void attach_child(struct parts *parent, struct parts *child) {{
    child->parent = parent;
    TAILQ_INSERT_TAIL(&parent->children, child, child_list_entry);
    parts_mark_subtree_dirty(parent);
    parts_mark_transform_dirty(child);
}}

static void render_quad_bounds(struct parts *p, float *x0, float *y0, float *x1, float *y1) {{
    mat4 m;
    parts_world_matrix(p, m);
    struct parts_common *c = &p->states[p->state].common;
    glm_translate(m, (vec3){{ (float)c->origin_offset.x, (float)c->origin_offset.y, 0.0f }});
    glm_scale(m, (vec3){{ (float)c->w, (float)c->h, 1.0f }});
    *x0 = m[3][0];
    *y0 = m[3][1];
    *x1 = m[3][0] + m[0][0];
    *y1 = m[3][1] + m[1][1];
}}

int main(void) {{
    /* 1. Rance 10 SituationGaugeCollection:
     *    SituationGauge (orig=1, pos=(205,40)) -> Gauge_0 (UC, orig=5, pos=(151,128))
     *    -> chevron CG (49x49, orig=5, pos=(0,0)).
     *    Must render centered at (356, 168) -> [332..381, 144..193], NOT double-shifted
     *    to [308..357, 120..169]. */
    struct parts sg_root, gauge0, chevron;
    init_part(&sg_root, 1, 1, 205.0f, 40.0f);
    sg_root.component_type = 15;
    init_part(&gauge0, 2, 5, 151.0f, 128.0f);
    gauge0.component_type = 15;
    init_part(&chevron, 3, 5, 0.0f, 0.0f);
    chevron.states[0].type = PARTS_CG;
    parts_set_dims(&chevron, &chevron.states[0].common, 49, 49);
    attach_child(&sg_root, &gauge0);
    attach_child(&gauge0, &chevron);

    parts_update_layout_tree(&sg_root);
    assert(gauge0.states[0].common.w == 49 && gauge0.states[0].common.h == 49);
    assert(gauge0.states[0].common.origin_offset.x == -24 && gauge0.states[0].common.origin_offset.y == -24);
    assert(chevron.states[0].common.origin_offset.x == -24 && chevron.states[0].common.origin_offset.y == -24);

    float x0, y0, x1, y1;
    render_quad_bounds(&chevron, &x0, &y0, &x1, &y1);
    assert(fabsf(x0 - 332.0f) < 1e-4f && fabsf(y0 - 144.0f) < 1e-4f);
    assert(fabsf(x1 - 381.0f) < 1e-4f && fabsf(y1 - 193.0f) < 1e-4f);

    /* During SituationGauge@FadeIn (scale 2.5x), chevron must scale symmetrically around (356, 168)
     * and must NOT mark its UC parent transform_dirty (avoiding sibling matrix cascade). */
    sg_root.transform_dirty = sg_root.subtree_dirty = false;
    gauge0.transform_dirty = gauge0.subtree_dirty = false;
    chevron.transform_dirty = chevron.subtree_dirty = false;
    chevron.local.scale.x = 2.5f;
    chevron.local.scale.y = 2.5f;
    parts_mark_transform_dirty(&chevron);
    parts_update_layout_tree(&sg_root);
    assert(!gauge0.transform_dirty);
    parts_render_gen++;
    render_quad_bounds(&chevron, &x0, &y0, &x1, &y1);
    assert(fabsf(x0 - (356.0f - 24.0f * 2.5f)) < 1e-4f);
    assert(fabsf(y0 - (168.0f - 24.0f * 2.5f)) < 1e-4f);
    assert(fabsf((x1 - x0) - 49.0f * 2.5f) < 1e-4f);

    /* 2. Dohna Dohna WorkResultScreen::ResultImage (UC, orig=5, pos=(210,135)) ->
     *    NsfwCGParts (384x216, orig=1): must still center at (18, 27)..(402, 243). */
    struct parts result_uc, result_cg;
    init_part(&result_uc, 10, 5, 210.0f, 135.0f);
    result_uc.component_type = 15;
    init_part(&result_cg, 11, 1, 0.0f, 0.0f);
    result_cg.states[0].type = PARTS_CG;
    parts_set_dims(&result_cg, &result_cg.states[0].common, 384, 216);
    attach_child(&result_uc, &result_cg);
    parts_update_layout_tree(&result_uc);
    render_quad_bounds(&result_cg, &x0, &y0, &x1, &y1);
    assert(fabsf(x0 - 18.0f) < 1e-4f && fabsf(y0 - 27.0f) < 1e-4f);
    assert(fabsf(x1 - 402.0f) < 1e-4f && fabsf(y1 - 243.0f) < 1e-4f);

    /* 3. Rance 10 SceneFriend::Button1 (UC, orig=5, pos=(714,730)) ->
     *    FriendPanel root LAYOUT_BOX (orig=1) -> Shadow CG (274x268, orig=1). */
    struct parts friend_uc, friend_lb, friend_shadow;
    init_part(&friend_uc, 20, 5, 714.0f, 730.0f);
    friend_uc.component_type = 15;
    init_part(&friend_lb, 21, 1, 0.0f, 0.0f);
    friend_lb.states[0].type = PARTS_LAYOUT_BOX;
    friend_lb.states[0].layout_box.layout_type = PARTS_LAYOUT_FREE;
    init_part(&friend_shadow, 22, 1, 0.0f, 0.0f);
    friend_shadow.states[0].type = PARTS_CG;
    parts_set_dims(&friend_shadow, &friend_shadow.states[0].common, 274, 268);
    attach_child(&friend_uc, &friend_lb);
    attach_child(&friend_lb, &friend_shadow);
    parts_update_layout_tree(&friend_uc);
    render_quad_bounds(&friend_shadow, &x0, &y0, &x1, &y1);
    assert(fabsf(x0 - (714.0f - 137.0f)) < 1e-4f && fabsf(y0 - (730.0f - 134.0f)) < 1e-4f);

    /* 4. Rance 10 SceneClearPoint::ButtonStart (UC, orig=2 top-center, pos=(960,962)) ->
     *    TextButton root LAYOUT_BOX (orig=1) -> Button (200x60, orig=1). */
    struct parts btn_uc, btn_lb, btn_cg;
    init_part(&btn_uc, 30, 2, 960.0f, 962.0f);
    btn_uc.component_type = 15;
    init_part(&btn_lb, 31, 1, 0.0f, 0.0f);
    btn_lb.states[0].type = PARTS_LAYOUT_BOX;
    btn_lb.states[0].layout_box.layout_type = PARTS_LAYOUT_FREE;
    init_part(&btn_cg, 32, 1, 0.0f, 0.0f);
    btn_cg.states[0].type = PARTS_CG;
    parts_set_dims(&btn_cg, &btn_cg.states[0].common, 200, 60);
    attach_child(&btn_uc, &btn_lb);
    attach_child(&btn_lb, &btn_cg);
    parts_update_layout_tree(&btn_uc);
    render_quad_bounds(&btn_cg, &x0, &y0, &x1, &y1);
    assert(fabsf(x0 - 860.0f) < 1e-4f && fabsf(y0 - 962.0f) < 1e-4f);

    /* 5. Rance 10 OrganizationCardCounter::Number (UC, orig=1, pos=(101,62)) ->
     *    NumberJp2 child (60x22, orig=2 top-center): keeps child's (-30, 0) centering. */
    struct parts num_uc, num_child;
    init_part(&num_uc, 40, 1, 101.0f, 62.0f);
    num_uc.component_type = 15;
    init_part(&num_child, 41, 2, 0.0f, 0.0f);
    num_child.states[0].type = PARTS_CG;
    parts_set_dims(&num_child, &num_child.states[0].common, 60, 22);
    attach_child(&num_uc, &num_child);
    parts_update_layout_tree(&num_uc);
    render_quad_bounds(&num_child, &x0, &y0, &x1, &y1);
    assert(fabsf(x0 - 71.0f) < 1e-4f && fabsf(y0 - 62.0f) < 1e-4f);

    /* 6. Multi-child UC: first child (200x100, orig=1) sets UC frame [-100..+100, -50..+50];
     *    second child (40x40, orig=5 at local (100,50)) must land at center [-20..+20, -20..+20],
     *    and mutating first child's origin_mode to 5 must invalidate sibling's cached matrix. */
    struct parts multi_uc, multi_bg, multi_icon;
    init_part(&multi_uc, 50, 5, 500.0f, 300.0f);
    multi_uc.component_type = 15;
    init_part(&multi_bg, 51, 1, 0.0f, 0.0f);
    multi_bg.states[0].type = PARTS_CG;
    parts_set_dims(&multi_bg, &multi_bg.states[0].common, 200, 100);
    init_part(&multi_icon, 52, 5, 100.0f, 50.0f);
    multi_icon.states[0].type = PARTS_CG;
    parts_set_dims(&multi_icon, &multi_icon.states[0].common, 40, 40);
    attach_child(&multi_uc, &multi_bg);
    attach_child(&multi_uc, &multi_icon);
    parts_update_layout_tree(&multi_uc);
    /* Clear dirty flags as parts_update_component_mat would, and prime caches. */
    multi_uc.transform_dirty = multi_uc.subtree_dirty = false;
    multi_bg.transform_dirty = multi_bg.subtree_dirty = false;
    multi_icon.transform_dirty = multi_icon.subtree_dirty = false;
    render_quad_bounds(&multi_icon, &x0, &y0, &x1, &y1);
    assert(fabsf(x0 - 480.0f) < 1e-4f && fabsf(y0 - 280.0f) < 1e-4f);

    /* Now flip multi_bg to origin_mode=5 (same size 200x100): container offset becomes (0,0),
     * and multi_uc must be marked transform_dirty IMMEDIATELY (even BEFORE parts_update_layout_tree)
     * so multi_icon's cached world_matrix is invalidated on direct queries. */
    multi_bg.origin_mode = 5;
    parts_recalculate_hitbox(&multi_bg);
    assert(multi_uc.transform_dirty);
    render_quad_bounds(&multi_icon, &x0, &y0, &x1, &y1);
    assert(fabsf(x0 - 580.0f) < 1e-4f && fabsf(y0 - 330.0f) < 1e-4f);

    /* 7. surface_area cropped first child inside centered UC:
     *    First child is 200x100 with surface_area = {40, 20, 60, 40}, orig=1.
     *    origin_offset = (-40, -20) purely to cancel surface_area.x/y crop offset;
     *    subtracting raw origin_offset would wrongly add (+40, +20)! */
    struct parts crop_uc, crop_cg;
    init_part(&crop_uc, 60, 5, 300.0f, 200.0f);
    crop_uc.component_type = 15;
    init_part(&crop_cg, 61, 1, 0.0f, 0.0f);
    crop_cg.states[0].type = PARTS_CG;
    crop_cg.states[0].common.surface_area = (Rectangle){{ 40, 20, 60, 40 }};
    parts_set_dims(&crop_cg, &crop_cg.states[0].common, 200, 100);
    assert(crop_cg.states[0].common.origin_offset.x == -40 && crop_cg.states[0].common.origin_offset.y == -20);
    attach_child(&crop_uc, &crop_cg);
    parts_update_layout_tree(&crop_uc);
    /* UC inherits 200x100 -> origin_offset = (-100, -50). Effective child alignment is (0, 0),
     * so crop_cg's world origin must be (300 - 100, 200 - 50) = (200, 150), NOT (240, 170). */
    mat4 crop_m;
    parts_world_matrix(&crop_cg, crop_m);
    assert(fabsf(crop_m[3][0] - 200.0f) < 1e-4f && fabsf(crop_m[3][1] - 150.0f) < 1e-4f);

    /* 8. Disabled widget as first child uses parts_display_state(first). */
    struct parts w_uc, w_btn;
    struct parts_widget w_data = {{0}};
    w_data.enabled = false;
    w_data.disabled.type = PARTS_CG;
    w_data.disabled.common.w = 80;
    w_data.disabled.common.h = 40;
    w_data.disabled.common.origin_offset = (Point){{ -40, -20 }};
    init_part(&w_uc, 70, 5, 400.0f, 200.0f);
    w_uc.component_type = 15;
    init_part(&w_btn, 71, 5, 0.0f, 0.0f);
    w_btn.widget = &w_data;
    w_btn.states[0].common.origin_offset = (Point){{ 0, 0 }};
    attach_child(&w_uc, &w_btn);
    w_uc.states[0].common.w = 80;
    w_uc.states[0].common.h = 40;
    w_uc.states[0].common.origin_offset = (Point){{ -40, -20 }};
    mat4 w_m;
    parts_world_matrix(&w_btn, w_m);
    assert(fabsf(w_m[3][0] - 400.0f) < 1e-4f && fabsf(w_m[3][1] - 200.0f) < 1e-4f);

    puts("rance10_user_component_origin_ok");
    return 0;
}}
"""
        with tempfile.TemporaryDirectory() as tmp:
            c_path = Path(tmp) / "uc_origin.c"
            exe_path = Path(tmp) / "uc_origin"
            c_path.write_text(harness, encoding="utf-8")
            cmd = [
                os.environ.get("CC", "cc"),
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-Wno-unused-function",
                "-I", str(ROOT / "include"),
                "-I", str(ROOT / "src"),
                "-I", str(ROOT / "subprojects/libsys4/include"),
                *sdl_flags,
                str(c_path),
                *sdl_libs,
                "-lm",
                "-o", str(exe_path),
            ]
            subprocess.run(cmd, check=True)
            res = subprocess.run([str(exe_path)], check=True, capture_output=True, text=True)
            self.assertEqual(res.stdout.strip(), "rance10_user_component_origin_ok")


if __name__ == "__main__":
    unittest.main()
