#!/usr/bin/env python3
"""Host C regression tests for GitHub Issue #487 (Beat Valkyrie Ixseal ENG).

Covers:
1. Trailing-space auto-wrap followed by explicit newline (' \n', ' \r\n', '   \n',
   closing tag + '\n') in both parts_message_window and PARTS_TEXT (single-call and
   chunked PE_AddPartsText), preserving intentional '\n\n' blank lines and non-empty
   wrapped continuation newlines.
2. PartsEngine v2 User Component (component_type == 15) origin-offset deduplication
   when the first child has a non-zero local position (e.g. origin_mode=8 at (640,720)
   or origin_mode=5 at (W/2,H/2)) and dynamic parent invalidation via parts_set_posf().
"""

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from native_harness import link_stubs

ROOT = Path(__file__).resolve().parents[2]


def extract_function(rel_path: str, name: str) -> str:
    source = (ROOT / rel_path).read_text(encoding="utf-8")
    pattern = re.compile(
        rf"^(?:static\s+)?(?:inline\s+)?[A-Za-z_][A-Za-z0-9_\s\*]*\b{re.escape(name)}\([^;{{}}]*\)\s*\r?\n?\{{",
        re.MULTILINE,
    )
    match = pattern.search(source)
    if not match:
        raise ValueError(f"Function definition not found: {name} in {rel_path}")
    start = match.start()
    brace = source.index("{", start)
    depth = 1
    end = brace + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


def pkg_flags(pkg: str, flag: str) -> list[str]:
    return subprocess.check_output(["pkg-config", flag, pkg], text=True).split()


def compile_and_run(
    c_src: str,
    extra_sources: list[Path],
    extra_flags: list[str] | None = None,
) -> str:
    cc = shutil.which("cc") or shutil.which("gcc")
    assert cc, "C compiler required"
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        src_path = tmp / "harness.c"
        bin_path = tmp / "harness"
        src_path.write_text(c_src, encoding="utf-8")
        cmd = [
            cc,
            "-std=c11",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wno-unused-parameter",
            "-Wno-unused-function",
            "-Wno-sign-compare",
            "-Wno-type-limits",
            "-D_DEFAULT_SOURCE",
            "-DUSE_GLES",
            f"-I{ROOT / 'include'}",
            f"-I{ROOT / 'src'}",
            f"-I{ROOT / 'src' / 'hll'}",
            f"-I{ROOT / 'src' / 'parts'}",
            f"-I{ROOT / 'subprojects' / 'libsys4' / 'include'}",
            *pkg_flags("sdl2", "--cflags"),
            str(src_path),
            *[str(p) for p in extra_sources],
            *(extra_flags or []),
            *link_stubs(extra_flags),
            "-o",
            str(bin_path),
        ]
        res_c = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if res_c.returncode != 0:
            raise AssertionError(f"Compile failed ({res_c.returncode}):\n{res_c.stderr}")
        res_r = subprocess.run([str(bin_path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if res_r.returncode != 0:
            raise AssertionError(
                f"Run failed ({res_r.returncode}):\nstdout:\n{res_r.stdout}\nstderr:\n{res_r.stderr}"
            )
        return res_r.stdout


LIBSYS4_CORE = [
    ROOT / "subprojects/libsys4/src/buffer.c",
    ROOT / "subprojects/libsys4/src/hashtable.c",
    ROOT / "subprojects/libsys4/src/string.c",
    ROOT / "subprojects/libsys4/src/system.c",
    ROOT / "subprojects/libsys4/src/utfsjis.c",
    ROOT / "subprojects/libsys4/src/file.c",
]


class IxsealIssue487RegressionTests(unittest.TestCase):
    def test_trailing_space_wrap_absorbs_following_newline(self):
        harness = r"""
#include <assert.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "parts/text.c"
#include "parts/message_window.c"

struct config config = {0};
bool game_evenicle_rance_cn = false;
bool game_rance03_mg = false;
bool gfx_text_advance_edges = false;

static struct parts g_part = {0};

struct parts *parts_get(int no) { (void)no; return &g_part; }
struct parts *parts_try_get(int no) { (void)no; return &g_part; }
struct parts_text *parts_get_text(struct parts *p, int state) {
    if (p->states[state].type != PARTS_TEXT)
        parts_state_reset(&p->states[state], PARTS_TEXT);
    return &p->states[state].text;
}
void parts_state_reset(struct parts_state *state, enum parts_type type) {
    if (state->type == PARTS_TEXT)
        parts_text_free(&state->text);
    memset(state, 0, sizeof(*state));
    state->type = type;
}
void parts_flat_free(struct parts_flat *f) { (void)f; }
bool parts_flat_update(struct parts_flat *f, int t) { (void)f; (void)t; return false; }
void parts_panel_free(struct parts *p) { (void)p; }
void parts_scrollbar_free(struct parts *p) { (void)p; }
void parts_widget_free(struct parts *p) { (void)p; }
void parts_component_dirty(struct parts *p) { (void)p; }
void parts_dirty(struct parts *p) { (void)p; }
void parts_set_dims(struct parts *p, struct parts_common *c, int w, int h) { (void)p; c->w = w; c->h = h; }
void gfx_register_reset_callback(gfx_reset_callback cb, void *user) { (void)cb; (void)user; }
bool gfx_remap_texture(Texture *t) { (void)t; return false; }
void gfx_init_texture_rgba(Texture *t, int w, int h, SDL_Color c) { (void)c; t->handle = 1; t->w = w; t->h = h; }
void gfx_delete_texture(Texture *t) { t->handle = 0; }
void gfx_set_draw_clip(const Rectangle *clip) { (void)clip; }
float gfx_size_char(struct text_style *ts, const char *ch) { (void)ts; (void)ch; return 10.0f; }
float gfx_render_text_edge_only(Texture *t, float x, int y, char *ch, struct text_style *ts) {
    (void)t; (void)x; (void)y; return gfx_size_char(ts, ch);
}
float gfx_render_text_core_only(Texture *t, float x, int y, char *ch, struct text_style *ts) {
    (void)t; (void)x; (void)y; return gfx_size_char(ts, ch);
}
int gfx_get_letter_spacing_pct(void) { return 100; }
int gfx_get_line_spacing_pct(void) { return 100; }
float gfx_scale_line_pitch(float pitch) { return pitch; }
int gfx_overflow_guard_enabled(void) { return 1; }
struct cg *asset_cg_load_by_name(const char *name, int *no) { (void)name; (void)no; return NULL; }
void cg_free(struct cg *cg) { (void)cg; }
void gfx_init_texture_with_cg(Texture *t, struct cg *cg) { (void)t; (void)cg; }
bool parts_flat_set(struct parts *p, struct parts_flat *f, struct string *name) {
    (void)p; (void)f; (void)name; return false;
}

static void assert_line(struct parts_text *t, unsigned idx, const char *expected) {
    assert(idx < t->nr_lines);
    struct string *s = parts_text_line_get(&t->lines[idx]);
    if (strcmp(s->text, expected) != 0) {
        fprintf(stderr, "line %u: got '%s', expected '%s'\n", idx, s->text, expected);
        assert(0);
    }
    free_string(s);
}

static void set_mw(const char *txt) {
    struct string *s = make_string(txt, (unsigned)strlen(txt));
    set_string(&g_part.message_box->text, s);
    parts_message_window_rebuild_text(&g_part);
    free_string(s);
}

int main(void) {
    // 110px = 11 chars at 10px/char; "Hello world" is 11 chars, so trailing ' ' overflows.
    g_part.states[0].common.w = 110;
    g_part.states[0].common.h = 200;
    parts_message_window_create(&g_part);
    PE_SetMessageWindowTextArea(1, 0, 0, 110, 200);
    struct parts_text *mt = &g_part.message_box->label.text;

    // 1. Pre-wrapped "Hello world \nNext" must NOT emit a phantom blank line.
    set_mw("Hello world \nNext");
    assert(mt->nr_lines == 2);
    assert_line(mt, 0, "Hello world");
    assert_line(mt, 1, "Next");

    // 2. CRLF "Hello world \r\nNext" and multiple trailing spaces "Hello world   \nNext".
    set_mw("Hello world \r\nNext");
    assert(mt->nr_lines == 2);
    assert_line(mt, 0, "Hello world");
    assert_line(mt, 1, "Next");

    set_mw("Hello world   \nNext");
    assert(mt->nr_lines == 2);
    assert_line(mt, 0, "Hello world");
    assert_line(mt, 1, "Next");

    // 3. Tag between overflowing trailing space and '\n' still absorbs '\n',
    //    and preserves ${pos} alignment on the absorbed line.
    set_mw("${pos \x92\x86\x92\x86}${font size=20}Hello world ${/font}\nNext");
    assert(mt->nr_lines == 2);
    assert_line(mt, 0, "Hello world");
    assert_line(mt, 1, "Next");
    assert(mt->lines[0].align == 5 && mt->lines[1].align == 5);

    // 4. Intentional blank paragraph "Hello world \n\nNext" keeps exactly 1 blank line.
    set_mw("Hello world \n\nNext");
    assert(mt->nr_lines == 3);
    assert_line(mt, 0, "Hello world");
    assert_line(mt, 1, "");
    assert_line(mt, 2, "Next");

    // 5. Non-empty word-wrapped continuation followed by '\n' still honors '\n'.
    set_mw("Hello worldX\nNext");
    assert(mt->nr_lines == 3);
    assert_line(mt, 0, "Hello");
    assert_line(mt, 1, "worldX");
    assert_line(mt, 2, "Next");

    // 6. Backlog 4-line pre-wrapped block ending in " \n" stays 4 lines (no clipping).
    set_mw("Line one 01 \nLine two 02 \nLine thr 03 \nLine four");
    assert(mt->nr_lines == 4);
    assert_line(mt, 0, "Line one 01");
    assert_line(mt, 1, "Line two 02");
    assert_line(mt, 2, "Line thr 03");
    assert_line(mt, 3, "Line four");

    // 7. PARTS_TEXT (en_wrap_width > 0) single-call and chunked PE_AddPartsText.
    struct parts_text *pt = parts_get_text(&g_part, 0);
    pt->ts.size = 20.0f;
    pt->en_wrap_width = 110;
    pt->enable_tag = true;

    struct string *t1 = make_string("Hello world \nNext", 17);
    assert(PE_SetText(1, t1, 1));
    free_string(t1);
    assert(pt->nr_lines == 2);
    assert_line(pt, 0, "Hello world");
    assert_line(pt, 1, "Next");

    struct string *t2 = make_string("Hello world \n\nNext", 18);
    assert(PE_SetText(1, t2, 1));
    free_string(t2);
    assert(pt->nr_lines == 3);
    assert_line(pt, 0, "Hello world");
    assert_line(pt, 1, "");
    assert_line(pt, 2, "Next");

    // Chunked PE_AddPartsText with enable_tag=false: trailing-space wrap + "\nNext"
    pt->enable_tag = false;
    struct string *c1 = make_string("Hello world ", 12);
    struct string *c2 = make_string("\nNext", 5);
    assert(PE_SetText(1, c1, 1));
    assert(PE_AddPartsText(1, c2, 1));
    free_string(c1);
    free_string(c2);
    assert(pt->nr_lines == 2);
    assert_line(pt, 0, "Hello world");
    assert_line(pt, 1, "Next");

    // Chunked PE_AddPartsText after explicit newline preserves intentional blank line
    struct string *e1 = make_string("Hello\n", 6);
    struct string *e2 = make_string("\nNext", 5);
    assert(PE_SetText(1, e1, 1));
    assert(PE_AddPartsText(1, e2, 1));
    free_string(e1);
    free_string(e2);
    assert(pt->nr_lines == 3);
    assert_line(pt, 0, "Hello");
    assert_line(pt, 1, "");
    assert_line(pt, 2, "Next");

    parts_text_free(pt);
    parts_message_window_free(&g_part);
    puts("OK");
    return 0;
}
"""
        out = compile_and_run(
            harness,
            LIBSYS4_CORE,
            ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-lm"],
        )
        self.assertEqual(out.strip(), "OK")

    def test_user_component_first_child_positioned_origin(self):
        extracted_parts = "\n\n".join(
            extract_function("src/parts/parts.c", fn)
            for fn in (
                "calculate_offset",
                "parts_common_recalculate_hitbox",
                "parts_recalculate_hitbox",
                "parts_set_dims",
                "parts_local_position",
                "parts_apply_local_matrix",
                "parts_apply_local_transform",
                "parts_world_matrix",
                "parts_update_global_pos_mat",
                "parts_update_global_pos",
                "parts_set_posf",
            )
        )
        extracted_layout = "\n\n".join(
            extract_function("src/parts/layoutbox.c", fn)
            for fn in (
                "layout_wrap_limit",
                "parts_get_child_layout_size",
                "parts_get_layout_size_impl",
                "parts_get_layout_size",
                "align_offset_x",
                "align_offset_y",
                "parts_layout_calc_size_horizontal",
                "parts_layout_calc_size_vertical",
                "parts_do_layout_impl",
                "parts_update_layout_tree_impl",
                "parts_update_layout_tree",
            )
        )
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

struct config config = {{ .view_width = 1280, .view_height = 720 }};
static struct ain fake_ain = {{ .version = 11 }};
struct ain *ain = &fake_ain;
uint64_t parts_render_gen = 1;
bool parts_v2 = true;
bool parts_hierarchical_matrix = true;
static struct parts_context ctx = {{0}};
struct parts_context *parts_current = &ctx;
static struct parts_context *v2_synced_ctx = &ctx;
static int v2_synced_view_w = 1280;
static int v2_synced_view_h = 720;
static Point root_pos = {{ 0, 0 }};

bool parts_flat_is_origin_centered(const struct parts_flat *f) {{ (void)f; return false; }}
void parts_widget_get_size(struct parts *parts, int *w, int *h) {{ (void)parts; *w = *h = 0; }}
struct parts *parts_try_get(int no) {{ (void)no; return NULL; }}
void parts_dirty(struct parts *p) {{ (void)p; }}
void parts_component_dirty(struct parts *p) {{ parts_mark_transform_dirty(p); }}
void parts_list_resort(struct parts *p) {{ (void)p; }}
struct parts_state *parts_display_state(struct parts *parts) {{
    return &parts->states[parts->state];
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
    float x0, y0, x1, y1;

    /* 1. Battle enemy User Component with origin_mode=8 (bottom-center) at (640, 720):
     *    first child is 1280x720 with origin_mode=8 placed at (640, 720) so its top-left
     *    is already (0, 0) in activity space. Must render at [0..1280, 0..720], NOT shifted
     *    off the bottom of the 720p screen to [640..1920, 720..1440]! */
    struct parts enemy_uc, enemy_cg;
    init_part(&enemy_uc, 1, 8, 640.0f, 720.0f);
    enemy_uc.component_type = 15;
    init_part(&enemy_cg, 2, 8, 640.0f, 720.0f);
    enemy_cg.states[0].type = PARTS_CG;
    parts_set_dims(&enemy_cg, &enemy_cg.states[0].common, 1280, 720);
    attach_child(&enemy_uc, &enemy_cg);
    parts_update_layout_tree(&enemy_uc);
    render_quad_bounds(&enemy_cg, &x0, &y0, &x1, &y1);
    assert(fabsf(x0 - 0.0f) < 1e-4f && fabsf(y0 - 0.0f) < 1e-4f);
    assert(fabsf(x1 - 1280.0f) < 1e-4f && fabsf(y1 - 720.0f) < 1e-4f);

    /* 2. Centered User Component (origin_mode=5) at (640, 360) with first child (400x300,
     *    origin_mode=5) placed at (200, 150) inside activity [0..400, 0..300]:
     *    must render centered at [440..840, 210..510]. */
    struct parts center_uc, center_cg;
    init_part(&center_uc, 10, 5, 640.0f, 360.0f);
    center_uc.component_type = 15;
    init_part(&center_cg, 11, 5, 200.0f, 150.0f);
    center_cg.states[0].type = PARTS_CG;
    parts_set_dims(&center_cg, &center_cg.states[0].common, 400, 300);
    attach_child(&center_uc, &center_cg);
    parts_update_layout_tree(&center_uc);
    render_quad_bounds(&center_cg, &x0, &y0, &x1, &y1);
    assert(fabsf(x0 - 440.0f) < 1e-4f && fabsf(y0 - 210.0f) < 1e-4f);
    assert(fabsf(x1 - 840.0f) < 1e-4f && fabsf(y1 - 510.0f) < 1e-4f);

    /* 3. Partial local offset: first (200x100, orig=5, child_off=(-100,-50)) at pos=(30, 0)
     *    protrudes by (-70, -50); canceling only (-70, -50) keeps first centered at parent.pos. */
    struct parts part_uc, part_cg;
    init_part(&part_uc, 20, 5, 500.0f, 300.0f);
    part_uc.component_type = 15;
    init_part(&part_cg, 21, 5, 30.0f, 0.0f);
    part_cg.states[0].type = PARTS_CG;
    parts_set_dims(&part_cg, &part_cg.states[0].common, 200, 100);
    attach_child(&part_uc, &part_cg);
    parts_update_layout_tree(&part_uc);
    render_quad_bounds(&part_cg, &x0, &y0, &x1, &y1);
    assert(fabsf(x0 - 400.0f) < 1e-4f && fabsf(y0 - 250.0f) < 1e-4f);

    /* 4. Negative local offset clamped to child_off so we never over-subtract. */
    struct parts neg_uc, neg_cg;
    init_part(&neg_uc, 30, 5, 500.0f, 300.0f);
    neg_uc.component_type = 15;
    init_part(&neg_cg, 31, 5, -20.0f, 0.0f);
    neg_cg.states[0].type = PARTS_CG;
    parts_set_dims(&neg_cg, &neg_cg.states[0].common, 200, 100);
    attach_child(&neg_uc, &neg_cg);
    parts_update_layout_tree(&neg_uc);
    render_quad_bounds(&neg_cg, &x0, &y0, &x1, &y1);
    assert(fabsf(x0 - 380.0f) < 1e-4f && fabsf(y0 - 250.0f) < 1e-4f);

    /* 5. Dynamic parts_set_posf on first child invalidates UC parent and updates sibling! */
    struct parts dyn_uc, dyn_first, dyn_sib;
    init_part(&dyn_uc, 40, 5, 500.0f, 300.0f);
    dyn_uc.component_type = 15;
    init_part(&dyn_first, 41, 5, 0.0f, 0.0f);
    dyn_first.states[0].type = PARTS_CG;
    parts_set_dims(&dyn_first, &dyn_first.states[0].common, 200, 100);
    init_part(&dyn_sib, 42, 1, 10.0f, 20.0f);
    dyn_sib.states[0].type = PARTS_CG;
    parts_set_dims(&dyn_sib, &dyn_sib.states[0].common, 40, 40);
    attach_child(&dyn_uc, &dyn_first);
    attach_child(&dyn_uc, &dyn_sib);
    parts_update_layout_tree(&dyn_uc);
    dyn_uc.transform_dirty = dyn_uc.subtree_dirty = false;
    dyn_first.transform_dirty = dyn_first.subtree_dirty = false;
    dyn_sib.transform_dirty = dyn_sib.subtree_dirty = false;
    render_quad_bounds(&dyn_sib, &x0, &y0, &x1, &y1);
    /* With dyn_first at (0,0), off=(-100,-50) was fully canceled -> sib at (510, 320). */
    assert(fabsf(x0 - 510.0f) < 1e-4f && fabsf(y0 - 320.0f) < 1e-4f);

    /* Move dyn_first to (100, 50) so its top-left is (0, 0): UC off=(-100,-50) now applies! */
    parts_set_posf(&dyn_first, (SDL_FPoint){{ 100.0f, 50.0f }});
    assert(dyn_uc.transform_dirty);
    render_quad_bounds(&dyn_sib, &x0, &y0, &x1, &y1);
    assert(fabsf(x0 - 410.0f) < 1e-4f && fabsf(y0 - 270.0f) < 1e-4f);
    assert(fabsf(dyn_sib.global.pos.x - 410.0f) < 1e-4f);
    assert(fabsf(dyn_sib.global.pos.y - 270.0f) < 1e-4f);

    puts("OK");
    return 0;
}}
"""
        out = compile_and_run(harness, [], [*pkg_flags("sdl2", "--libs"), "-lm"])
        self.assertEqual(out.strip(), "OK")


if __name__ == "__main__":
    unittest.main()
