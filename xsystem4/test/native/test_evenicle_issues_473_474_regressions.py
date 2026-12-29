#!/usr/bin/env python3
"""Native C regression tests for GitHub issues #473 and #474 (Evenicle 1/2 & Rance).

Covers all six fixes:
1. CutCG 9999x9999 sentinel viewport clamp & clipped temp textures in src/draw.c
   (full dst viewport + glScissor + dst-space mw_transform + clipped run_fill_shader
   and gfx_copy_stretch_blend_straight_alpha on GPUs with GL_MAX_VIEWPORT_DIMS=8192).
2. PARTS_TEXT rich-text tags (${font}, ${pos}, ${time}, ${ruby}), per-line alignment,
   SJIS/GBK-safe tag-end scanning (trail byte 0x7D), binary .pact boolean order
   (count_return / enable_tag), en_wrap_width, and XPE v41 save/load + v40 backcompat.
3. English word-boundary wrapping in parts_message_window and PARTS_TEXT,
   PE_SetEnableMessageWindowTextWrapping / PE_IsEnableMessageWindowTextWrapping,
   and preserved alignment across wrapped continuation lines.
4. .txtex.ex top-level model scale (スケール), offset (オフセット位置, Z negated),
   and shadow bone radius (影ボーン半径) parsed even without メッシュ追加データ,
   applied in RE_instance_update_local_transform & update_bounding_sphere.
5. Math.MTSetSeed / MTRand / MTRandF / MTRandFInclude1 using exact MT19937-2002
   (1812433253 multiplier, exact even seeds, no first-draw discard) independent from
   legacy Math.SetSeed / Rand / RandF (MT19937-1998).
6. SealEngine .3de EX particle fixes: 5th-element interp_enable, Z-size, per-particle
   multiply/additive color curves evaluated by particle age, loop copy count, posture 6
   (emitter rotation without camera billboarding), hidden goal emitters, folder hidden
   inheritance, sub-emitter links, and blend_type mapping (1/4 additive, 0/2/3 normal).
"""

import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

from test_evenicle2_regressions import (
    LIBSYS4_CORE,
    ROOT,
    _ex_block,
    _ex_leaf,
    _ex_pstr,
    _ex_table,
    _ex_tree,
    _sjis,
    build_extf,
    compile_and_run,
)
from test_vm_reign_regressions import extract_function


def _ex_list(items: list[tuple[int, bytes]]) -> bytes:
    """Encode an EX_LIST payload (count + (type, size, payload)*)."""
    out = bytearray(struct.pack("<I", len(items)))
    for vtype, payload in items:
        out.extend(struct.pack("<II", vtype, len(payload)))
        out.extend(payload)
    return bytes(out)


def _ex_float_list(vals: list[float]) -> bytes:
    return _ex_list([(2, struct.pack("<f", v)) for v in vals])


def _ex_range5(s_base: float, s_rand: float, e_base: float, e_rand: float, interp: int) -> bytes:
    return _ex_list([
        (2, struct.pack("<f", s_base)),
        (2, struct.pack("<f", s_rand)),
        (2, struct.pack("<f", e_base)),
        (2, struct.pack("<f", e_rand)),
        (1, struct.pack("<i", interp)),
    ])


def _ex_range2(base: float, rand: float) -> bytes:
    return _ex_list([
        (2, struct.pack("<f", base)),
        (2, struct.pack("<f", rand)),
    ])


def _ex_vec3_table(rows: list[tuple[int, int, float, float, float]]) -> bytes:
    fields = [
        (1, _sjis("フレーム"), 0),
        (1, _sjis("補間"), 0),
        (2, _sjis("Ｘ"), 0),
        (2, _sjis("Ｙ"), 0),
        (2, _sjis("Ｚ"), 0),
    ]
    trows = [
        [
            (1, struct.pack("<i", frame)),
            (1, struct.pack("<i", interp)),
            (2, struct.pack("<f", x)),
            (2, struct.pack("<f", y)),
            (2, struct.pack("<f", z)),
        ]
        for frame, interp, x, y, z in rows
    ]
    return _ex_table(fields, trows)


def _ex_scalar_table(rows: list[tuple[int, int, float]]) -> bytes:
    fields = [
        (1, _sjis("フレーム"), 0),
        (1, _sjis("補間"), 0),
        (2, _sjis("値"), 0),
    ]
    trows = [
        [
            (1, struct.pack("<i", frame)),
            (1, struct.pack("<i", interp)),
            (2, struct.pack("<f", val)),
        ]
        for frame, interp, val in rows
    ]
    return _ex_table(fields, trows)


def _extract_fn_by_sig(rel_path: str, sig: str) -> str:
    src = (ROOT / rel_path).read_text(encoding="utf-8")
    idx = src.index(sig)
    brace = src.index("{", idx)
    depth = 1
    pos = brace + 1
    while depth > 0:
        if src[pos] == "{":
            depth += 1
        elif src[pos] == "}":
            depth -= 1
        pos += 1
    return src[idx:pos]


class EvenicleIssues473And474RegressionTests(unittest.TestCase):
    def test_1_cutcg_sentinel_9999_viewport_clamp_and_temp_tex(self):
        """Real src/draw.c functions under a simulated GL_MAX_VIEWPORT_DIMS=8192 GPU."""
        fn_snapshot = extract_function("src/draw.c", "snapshot_self_copy_src")
        fn_run_draw = extract_function("src/draw.c", "run_draw_shader")
        fn_run_copy = extract_function("src/draw.c", "_run_copy_shader")
        fn_run_fill = extract_function("src/draw.c", "run_fill_shader")
        fn_rev_lr = extract_function("src/draw.c", "gfx_copy_reverse_LR")
        fn_rev_ud = extract_function("src/draw.c", "gfx_copy_reverse_UD")
        fn_straight = extract_function("src/draw.c", "gfx_copy_stretch_blend_straight_alpha")

        harness = f"""
#include <assert.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <cglm/cglm.h>

typedef unsigned int GLuint;
typedef int GLint;
typedef int GLsizei;
typedef float GLfloat;
typedef unsigned int GLenum;
typedef unsigned char GLboolean;
#define GL_TRUE 1
#define GL_FALSE 0
#define GL_DRAW_FRAMEBUFFER 1
#define GL_SCISSOR_TEST 2
#define GL_BLEND 3
#define GL_TEXTURE0 4
#define GL_TEXTURE_2D 5
#define GL_TEXTURE_MIN_FILTER 6
#define GL_TEXTURE_MAG_FILTER 7
#define GL_TEXTURE_WRAP_S 8
#define GL_TEXTURE_WRAP_T 9
#define GL_LINEAR 10
#define GL_NEAREST 11
#define GL_CLAMP_TO_EDGE 12
#define GL_ZERO 13
#define GL_ONE 14
#define GL_SRC_ALPHA 15
#define GL_ONE_MINUS_SRC_ALPHA 16
#define GL_FUNC_ADD 17
#define MAX_GPU_LIMIT 8192

typedef struct {{ int x, y, w, h; }} Rectangle;
typedef struct {{ uint8_t r, g, b, a; }} SDL_Color;
typedef struct {{ GLuint handle; int w, h; }} Texture;
typedef struct {{ int id; }} Shader;
struct copy_shader_wrap {{ Shader s; }};
static struct copy_shader_wrap copy_shader = {{ {{ 99 }} }};
static struct copy_shader_wrap fill_amap_gradation_ud_shader = {{ {{ 101 }} }};
static Shader copy_straight_alpha_shader = {{ 102 }};
static Shader reverse_shader = {{ 103 }};

struct copy_data {{
    int dx, dy, w, h;
    int sx, sy, sw, sh;
    int vpx, vpy, vpw, vph;
    float threshold, threshold2;
    GLuint dst_texture;
    int dst_origin_x, dst_origin_y, dst_w, dst_h;
}};
#define COPY_DATA(_dx, _dy, _sx, _sy, _w, _h) ((struct copy_data){{ \\
    .dx = (_dx), .dy = (_dy), .w = (_w), .h = (_h), \\
    .sx = (_sx), .sy = (_sy), .sw = (_w), .sh = (_h), \\
    .vpx = (_dx), .vpy = (_dy), .vpw = (_w), .vph = (_h) }})
#define STRETCH_DATA(_dx, _dy, _dw, _dh, _sx, _sy, _sw, _sh) ((struct copy_data){{ \\
    .dx = (_dx), .dy = (_dy), .w = (_dw), .h = (_dh), \\
    .sx = (_sx), .sy = (_sy), .sw = (_sw), .sh = (_sh), \\
    .vpx = (_dx), .vpy = (_dy), .vpw = (_dw), .vph = (_dh) }})
#define MAT4(a0,a1,a2,a3, b0,b1,b2,b3, c0,c1,c2,c3, d0,d1,d2,d3) \\
    {{ {{ a0, b0, c0, d0 }}, {{ a1, b1, c1, d1 }}, {{ a2, b2, c2, d2 }}, {{ a3, b3, c3, d3 }} }}
#define WV_TRANSFORM(w, h) MAT4(2.0f/(w),0,0,-1.0f, 0,2.0f/(h),0,-1.0f, 0,0,1,0, 0,0,0,1)
#define GFX_RECTANGLE 1

struct gfx_render_job {{
    Shader *shader;
    int shape;
    GLuint texture;
    float *world_transform;
    float *view_transform;
    void *data;
}};

static bool draw_clip_active = false;
static Rectangle draw_clip_rect = {{0}};
static bool scissor_enabled = false;
static bool blend_enabled = false;
static GLuint next_tex = 100;
static GLuint active_fbo_tex = 0;
static int last_vp[4];
static int last_sc[4];
static mat4 last_mw;
static mat4 last_wv;
static struct copy_data last_data;
static int last_tmp_w, last_tmp_h;
static int render_calls = 0;
static int copy_amap_calls = 0;
static int last_amap_sx, last_amap_sy, last_amap_w, last_amap_h;
static bool last_amap_clip_active = false;
static int nearest_filter_sets = 0;

static void ensure_draw_shader(Shader *s) {{ (void)s; }}
static bool gfx_remap_texture(Texture *t) {{ return t && t->handle != 0; }}
static void gfx_flush_draw_target(Texture *t) {{ (void)t; }}
static void gfx_init_texture_blank(Texture *t, int w, int h) {{
    // Must NEVER allocate a 9999x9999 backing texture exceeding GL_MAX_TEXTURE_SIZE!
    assert(w > 0 && h > 0 && w <= MAX_GPU_LIMIT && h <= MAX_GPU_LIMIT);
    t->handle = next_tex++;
    t->w = w;
    t->h = h;
    last_tmp_w = w;
    last_tmp_h = h;
}}
static void gfx_delete_texture(Texture *t) {{ assert(t && t->handle >= 100); t->handle = 0; }}
static GLuint gfx_set_framebuffer(GLenum target, Texture *t, int x, int y, int w, int h) {{
    (void)target;
    // Simulate Adreno/Mali GL_MAX_VIEWPORT_DIMS=8192 hard limit!
    assert(w > 0 && h > 0 && w <= MAX_GPU_LIMIT && h <= MAX_GPU_LIMIT);
    active_fbo_tex = t ? t->handle : 0;
    last_vp[0] = x; last_vp[1] = y; last_vp[2] = w; last_vp[3] = h;
    return 7;
}}
static void gfx_reset_framebuffer(GLenum target, GLuint fbo) {{
    (void)target; assert(fbo == 7 && !scissor_enabled);
    active_fbo_tex = 0;
}}
static GLboolean glIsEnabled(GLenum c) {{
    if (c == GL_BLEND) return blend_enabled ? GL_TRUE : GL_FALSE;
    if (c == GL_SCISSOR_TEST) return scissor_enabled ? GL_TRUE : GL_FALSE;
    return GL_FALSE;
}}
static void glEnable(GLenum c) {{
    if (c == GL_SCISSOR_TEST) scissor_enabled = true;
    else if (c == GL_BLEND) blend_enabled = true;
}}
static void glDisable(GLenum c) {{
    if (c == GL_SCISSOR_TEST) scissor_enabled = false;
    else if (c == GL_BLEND) blend_enabled = false;
}}
static void glActiveTexture(GLenum u) {{ (void)u; }}
static void glBindTexture(GLenum t, GLuint id) {{ (void)t; (void)id; }}
static void glGetTexParameteriv(GLenum t, GLenum p, GLint *v) {{ (void)t; (void)p; *v = GL_LINEAR; }}
static void glTexParameteri(GLenum t, GLenum p, GLint v) {{
    (void)t;
    if ((p == GL_TEXTURE_MIN_FILTER || p == GL_TEXTURE_MAG_FILTER) && v == GL_NEAREST)
        nearest_filter_sets++;
}}
static void glBlendFuncSeparate(GLenum a, GLenum b, GLenum c, GLenum d) {{ (void)a;(void)b;(void)c;(void)d; }}
static void glScissor(GLint x, GLint y, GLsizei w, GLsizei h) {{
    assert(x >= 0 && y >= 0 && w > 0 && h > 0);
    last_sc[0] = x; last_sc[1] = y; last_sc[2] = w; last_sc[3] = h;
}}
static void restore_blend_mode(void) {{}}
static void gfx_render(struct gfx_render_job *job) {{
    assert(active_fbo_tex == 0 || active_fbo_tex != job->texture);
    memcpy(last_mw, job->world_transform, sizeof(mat4));
    memcpy(last_wv, job->view_transform, sizeof(mat4));
    if (job->data)
        last_data = *(struct copy_data *)job->data;
    render_calls++;
}}
static void gfx_copy_with_alpha_map(Texture *dst, int dx, int dy, Texture *src,
                                    int sx, int sy, int w, int h) {{
    (void)dst; (void)dx; (void)dy; (void)src;
    copy_amap_calls++;
    last_amap_sx = sx; last_amap_sy = sy; last_amap_w = w; last_amap_h = h;
    last_amap_clip_active = draw_clip_active;
}}

static void run_copy_shader(Shader *s, Texture *dst, Texture *src, struct copy_data *data);
{fn_snapshot}
{fn_run_draw}
{fn_run_copy}
static void run_copy_shader(Shader *s, Texture *dst, Texture *src, struct copy_data *data)
{{
    ensure_draw_shader(s);
    GLfloat src_w = src ? src->w : data->w;
    GLfloat src_h = src ? src->h : data->h;
    _run_copy_shader(s, dst, src, src_w, src_h, data);
}}
{fn_run_fill}
{fn_rev_lr}
{fn_rev_ud}
{fn_straight}

static bool feq(float a, float b) {{ return fabsf(a - b) < 1e-4f; }}

int main(void) {{
    Shader s = {{ 1 }};
    Texture dst = {{ .handle = 10, .w = 1280, .h = 720 }};
    Texture src = {{ .handle = 20, .w = 1280, .h = 720 }};

    // 1. Sentinel 9999x9999 CutCG copy (Evenicle 1/2 background & save screen!):
    //    Must use full dst viewport (1280x720), NOT 9999x9999, with exact 1:1 NDC mapping.
    struct copy_data d9999 = COPY_DATA(0, 0, 0, 0, 9999, 9999);
    run_copy_shader(&s, &dst, &src, &d9999);
    assert(render_calls == 1);
    assert(last_vp[0] == 0 && last_vp[1] == 0 && last_vp[2] == 1280 && last_vp[3] == 720);
    assert(last_sc[0] == 0 && last_sc[1] == 0 && last_sc[2] == 1280 && last_sc[3] == 720);
    // Transform corners (0,0) -> (-1,-1) and (1,1) -> (+1,+1)
    mat4 mvp;
    glm_mat4_mul(last_wv, last_mw, mvp);
    vec4 p0, p1;
    glm_mat4_mulv(mvp, (vec4){{ 0, 0, 0, 1 }}, p0);
    glm_mat4_mulv(mvp, (vec4){{ 1, 1, 0, 1 }}, p1);
    assert(feq(p0[0], -1.0f) && feq(p0[1], -1.0f));
    assert(feq(p1[0],  1.0f) && feq(p1[1],  1.0f));

    // 2. Negative origin + 9999x9999 sentinel: viewport stays (0,0,1280,720), scissor clamps to dst.
    struct copy_data dneg = COPY_DATA(-100, -50, 0, 0, 9999, 9999);
    run_copy_shader(&s, &dst, &src, &dneg);
    assert(last_vp[2] == 1280 && last_vp[3] == 720);
    assert(last_sc[0] == 0 && last_sc[1] == 0 && last_sc[2] == 1280 && last_sc[3] == 720);
    assert(feq(last_mw[3][0], -100.0f) && feq(last_mw[3][1], -50.0f));

    // 3. run_fill_shader with 9999x9999 vertical gradation clips temp texture to dst
    //    and remaps threshold / threshold2 accurately for the clipped vertical slice!
    struct copy_data dgrad = COPY_DATA(-20, -100, 0, 0, 9999, 1000);
    dgrad.threshold = 0.0f;
    dgrad.threshold2 = 1.0f;
    run_fill_shader(&fill_amap_gradation_ud_shader.s, &dst, &dgrad);
    assert(last_tmp_w == 1280 && last_tmp_h == 720);
    // cy0 = 0 (offset +100 into 1000 -> t0 = 0.1), cy1 = 720 (offset +820 into 1000 -> t1 = 0.82)
    assert(feq(last_data.threshold, 0.1f) && feq(last_data.threshold2, 0.82f));

    // 4. gfx_copy_stretch_blend_straight_alpha with 9999x9999 sentinel clips backing texture
    //    and passes clipped dst_origin_x/y and dst_w/h!
    gfx_copy_stretch_blend_straight_alpha(&dst, -20, 10, 9999, 9999, &src, 0, 0, 9999, 9999);
    assert(copy_amap_calls == 1);
    assert(last_amap_sx == 0 && last_amap_sy == 10 && last_amap_w == 1280 && last_amap_h == 710);
    assert(last_data.dst_origin_x == 0 && last_data.dst_origin_y == 10);
    assert(last_data.dst_w == 1280 && last_data.dst_h == 710);

    // 5. gfx_copy_reverse_LR and gfx_copy_reverse_UD render in full dst viewport with dst-space transform.
    Texture small_src = {{ .handle = 21, .w = 32, .h = 48 }};
    gfx_copy_reverse_LR(&dst, 10, 20, &small_src, 4, 6, 16, 24);
    assert(last_vp[2] == 1280 && last_vp[3] == 720);
    assert(last_sc[0] == 10 && last_sc[1] == 20 && last_sc[2] == 16 && last_sc[3] == 24);
    assert(feq(last_mw[0][0], -32.0f) && feq(last_mw[3][0], 10.0f + 4.0f + 16.0f));
    assert(feq(last_mw[1][1],  48.0f) && feq(last_mw[3][1], 20.0f - 6.0f));

    gfx_copy_reverse_UD(&dst, 10, 20, &small_src, 4, 6, 16, 24);
    assert(last_vp[2] == 1280 && last_vp[3] == 720);
    assert(feq(last_mw[0][0],  32.0f) && feq(last_mw[3][0], 10.0f - 4.0f));
    assert(feq(last_mw[1][1], -48.0f) && feq(last_mw[3][1], 20.0f + 6.0f + 24.0f));

    // 6. Active draw_clip_rect must clip temp-texture allocation AND temporarily disable
    //    draw_clip_active while copying into the (0,0)-origin tmp/under texture (never
    //    leaving uninitialized VRAM!), and set GL_NEAREST on under for Vita/GLES2!
    draw_clip_active = true;
    draw_clip_rect = (Rectangle){{ 100, 50, 200, 120 }};
    struct copy_data dclip_fill = COPY_DATA(0, 0, 0, 0, 1280, 720);
    dclip_fill.threshold = 0.0f;
    dclip_fill.threshold2 = 1.0f;
    run_fill_shader(&fill_amap_gradation_ud_shader.s, &dst, &dclip_fill);
    assert(draw_clip_active == true);
    assert(last_tmp_w == 200 && last_tmp_h == 120);
    assert(last_sc[0] == 100 && last_sc[1] == 50 && last_sc[2] == 200 && last_sc[3] == 120);

    int prev_nearest = nearest_filter_sets;
    gfx_copy_stretch_blend_straight_alpha(&dst, 0, 0, 1280, 720, &src, 0, 0, 1280, 720);
    assert(draw_clip_active == true);
    assert(last_amap_clip_active == false);
    assert(last_amap_sx == 100 && last_amap_sy == 50 && last_amap_w == 200 && last_amap_h == 120);
    assert(last_data.dst_origin_x == 100 && last_data.dst_origin_y == 50);
    assert(last_data.dst_w == 200 && last_data.dst_h == 120);
    assert(nearest_filter_sets >= prev_nearest + 2);
    draw_clip_active = false;

    puts("PASS_CUTCG_VIEWPORT_CLAMP");
    return 0;
}}
"""
        out = compile_and_run(harness, [], ["-lm"])
        self.assertEqual(out.strip(), "PASS_CUTCG_VIEWPORT_CLAMP")

    def test_2_parts_text_rich_tags_alignment_pact_flags_and_v41_save(self):
        """Real src/parts/text.c + src/parts/save.c (v41) + src/hll/iarray.c + activity.c checks."""
        save_text_fn = _extract_fn_by_sig("src/parts/save.c", "static void save_parts_text(")
        load_text_fn = _extract_fn_by_sig("src/parts/save.c", "static void load_parts_text(")

        # Verify binary .pact boolean order (count_return = b0, enable_tag = b1) and en_wrap_width in activity.c.
        act_src = (ROOT / "src/parts/activity.c").read_text(encoding="utf-8")
        self.assertIn("pt->count_return = b0;", act_src)
        self.assertIn("pt->enable_tag = b1;", act_src)
        self.assertIn('pt->en_wrap_width = (int)number(tree, "英文自動折り返しサイズ", 0);', act_src)
        # Verify PartsEngine.c marks dirty on SetTextPos and rerenders on SetTextEnableTag.
        pe_src = (ROOT / "src/hll/PartsEngine.c").read_text(encoding="utf-8")
        self.assertIn("parts_text_rerender_all(parts, t);", pe_src)

        harness = (
            r"""
#include <assert.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "parts/text.c"
#include "vm/page.h"
#include "iarray.h"

struct config config = {0};
bool game_evenicle_rance_cn = false;
bool game_evenicle2_rance = false;
bool game_rance03_mg = false;
bool gfx_text_advance_edges = false;

static struct {
    char ch[8];
    SDL_Color color;
    float size;
    float bold;
} g_rendered[256];
static int g_rendered_count = 0;

void gfx_register_reset_callback(gfx_reset_callback cb, void *user) { (void)cb; (void)user; }
bool gfx_remap_texture(Texture *t) { (void)t; return false; }
void gfx_init_texture_rgba(Texture *t, int w, int h, SDL_Color c) { (void)c; t->handle = 1; t->w = w; t->h = h; }
void gfx_delete_texture(Texture *t) { t->handle = 0; }
void gfx_set_draw_clip(const Rectangle *clip) { (void)clip; }
float gfx_size_char(struct text_style *ts, const char *ch) {
    (void)ts;
    return (ch[0] == ' ') ? 6.0f : 10.0f;
}
float gfx_render_text_edge_only(Texture *t, float x, int y, char *ch, struct text_style *ts) {
    (void)t; (void)x; (void)y;
    return gfx_size_char(ts, ch);
}
float gfx_render_text_core_only(Texture *t, float x, int y, char *ch, struct text_style *ts) {
    (void)t; (void)x; (void)y;
    if (g_rendered_count < 256) {
        strncpy(g_rendered[g_rendered_count].ch, ch, 7);
        g_rendered[g_rendered_count].color = ts->color;
        g_rendered[g_rendered_count].size = ts->size;
        g_rendered[g_rendered_count].bold = ts->bold_width;
        g_rendered_count++;
    }
    return gfx_size_char(ts, ch);
}
int gfx_get_letter_spacing_pct(void) { return 100; }
int gfx_get_line_spacing_pct(void) { return 100; }
float gfx_scale_line_pitch(float pitch) { return pitch; }
int gfx_overflow_guard_enabled(void) { return 1; }
void parts_set_dims(struct parts *p, struct parts_common *c, int w, int h) { (void)p; c->w = w; c->h = h; }
void parts_dirty(struct parts *p) { (void)p; }
struct page *alloc_array(int rank, union vm_value *dims, enum ain_data_type dt, int st, bool init) {
    (void)rank; (void)dt; (void)st; (void)init;
    struct page *p = calloc(1, sizeof(*p) + (size_t)dims[0].i * sizeof(union vm_value));
    p->type = ARRAY_PAGE;
    p->nr_vars = dims[0].i;
    return p;
}
"""
            + save_text_fn
            + "\n"
            + load_text_fn
            + r"""
int main(void) {
    // 1. SJIS/GBK-safe parts_find_tag_end must NOT break on 2nd byte 0x7D ('}'),
    //    AND must NOT swallow closing '}' on UTF-8 tags like "${pos 左上}" or "${pos 左}"!
    //    CP932 "\x81\x7d" = '』' (lead 0x81, trail 0x7D = '}').
    const char *tag_with_7d = "ruby text=\x81\x7d}after";
    const char *end = parts_find_tag_end(tag_with_7d);
    assert(end && strcmp(end, "}after") == 0);
    const char *utf8_pos_tl = "pos \xe5\xb7\xa6\xe4\xb8\x8a}body";
    const char *utf8_pos_l = "pos \xe5\xb7\xa6}body";
    sys4_source_is_utf8 = false;
    assert(parts_find_tag_end(utf8_pos_tl) && strcmp(parts_find_tag_end(utf8_pos_tl), "}body") == 0);
    assert(parts_find_tag_end(utf8_pos_l) && strcmp(parts_find_tag_end(utf8_pos_l), "}body") == 0);
    sys4_source_is_utf8 = true;
    assert(parts_find_tag_end(utf8_pos_tl) && strcmp(parts_find_tag_end(utf8_pos_tl), "}body") == 0);
    sys4_source_is_utf8 = false;

    // 2. parts_parse_pos_tag handles numeric "1".."9", UTF-8, CP932, and GBK.
    assert(parts_parse_pos_tag("5") == 5);
    assert(parts_parse_pos_tag("9") == 9);
    assert(parts_parse_pos_tag("\xe4\xb8\xad\xe4\xb8\xad") == 5); // UTF-8 中中
    assert(parts_parse_pos_tag("\x92\x86\x92\x86") == 5);         // CP932 中中
    assert(parts_parse_pos_tag("\xd6\xd0\xd6\xd0") == 5);         // GBK 中中
    assert(parts_parse_pos_tag("\x89\x45\x89\xba") == 9);         // CP932 右下

    // 3. PARTS_TEXT with enable_tag parses ${pos}, ${font}, ${/font}, ${time}, ${ruby}
    //    while preserving raw_text for parts_text_get() and toggling cleanly on rerender!
    struct parts_text pt = {0};
    pt.ts.size = 20.0f;
    pt.ts.color = (SDL_Color){ 255, 255, 255, 255 };
    pt.enable_tag = true;

    const char *tagged_cstr = "${pos \x92\x86\x92\x86}${font r=180 g=40 b=40 size=28 bold=0.5}HI${/font} ${time 100}${ruby text=a}OK${/ruby}${/time}\n${pos 9}R";
    struct string *tagged = make_string(tagged_cstr, strlen(tagged_cstr));
    g_rendered_count = 0;
    parts_text_append(NULL, &pt, tagged);

    assert(pt.nr_lines == 2);
    assert(pt.lines[0].align == 5); // center (${pos 中中}, h_align=(5-1)%3 == 1)
    assert(pt.lines[1].align == 9); // right  (${pos 9},   h_align=(9-1)%3 == 2)
    // Rendered characters must be "HI OK" (5 chars) + "R" (1 char), ZERO raw "${...}" leaked!
    assert(g_rendered_count == 6);
    assert(strcmp(g_rendered[0].ch, "H") == 0 && g_rendered[0].color.r == 180 && g_rendered[0].color.g == 40 && g_rendered[0].color.b == 40);
    assert(fabsf(g_rendered[0].size - 28.0f) < 0.01f);
    assert(strcmp(g_rendered[1].ch, "I") == 0 && g_rendered[1].color.r == 180);
    assert(strcmp(g_rendered[2].ch, " ") == 0 && g_rendered[2].color.r == 255); // restored after ${/font}
    assert(strcmp(g_rendered[3].ch, "O") == 0);
    assert(strcmp(g_rendered[4].ch, "K") == 0);
    assert(strcmp(g_rendered[5].ch, "R") == 0);

    // parts_text_get() returns the exact raw tagged string!
    struct string *got = parts_text_get(&pt);
    assert(strcmp(got->text, tagged_cstr) == 0);
    free_string(got);

    // Toggling enable_tag=false + rerender renders raw literal tags; toggling back re-parses!
    pt.enable_tag = false;
    g_rendered_count = 0;
    parts_text_rerender_all(NULL, &pt);
    assert(g_rendered_count > 20 && strcmp(g_rendered[0].ch, "$") == 0);
    pt.enable_tag = true;
    g_rendered_count = 0;
    parts_text_rerender_all(NULL, &pt);
    assert(g_rendered_count == 6 && pt.lines[0].align == 5 && pt.lines[1].align == 9);

    // 4. XPE v41 save/load round-trip preserves tags, alignment, enable_tag, show_time,
    //    count_return, and en_wrap_width!
    pt.text_pos = 5;
    pt.show_time = 250;
    pt.count_return = true;
    pt.en_wrap_width = 320;

    struct iarray_writer w;
    iarray_init_writer(&w, "XPE");
    save_parts_text(&w, &pt);
    struct page *pg = iarray_to_page(&w);
    iarray_free_writer(&w);

    struct iarray_reader r;
    assert(iarray_init_reader(&r, pg, "XPE"));
    struct parts dummy = {0};
    struct parts_text loaded = {0};
    g_rendered_count = 0;
    load_parts_text(&r, &dummy, &loaded, 41);
    assert(!r.error && iarray_end(&r));
    assert(loaded.text_pos == 5);
    assert(loaded.enable_tag == true);
    assert(loaded.show_time == 250);
    assert(loaded.count_return == true);
    assert(loaded.en_wrap_width == 320);
    assert(loaded.nr_lines == 2 && loaded.lines[0].align == 5 && loaded.lines[1].align == 9);
    assert(g_rendered_count == 6 && g_rendered[0].color.r == 180);
    struct string *loaded_raw = parts_text_get(&loaded);
    assert(strcmp(loaded_raw->text, tagged_cstr) == 0);
    free_string(loaded_raw);

    // 5. XPE v40 backwards compatibility defaults new v41 fields cleanly.
    struct iarray_writer w40;
    iarray_init_writer(&w40, "XPE");
    iarray_write(&w40, 2);
    iarray_write_text_style(&w40, &pt.ts);
    iarray_write_float(&w40, 0.0f);
    iarray_write(&w40, 0);
    iarray_write(&w40, 0);
    iarray_write(&w40, 1);
    struct string *s_plain = make_string("Plain", 5);
    iarray_write_string(&w40, s_plain);
    free_string(s_plain);
    struct page *pg40 = iarray_to_page(&w40);
    iarray_free_writer(&w40);

    struct iarray_reader r40;
    assert(iarray_init_reader(&r40, pg40, "XPE"));
    struct parts_text loaded40 = {0};
    loaded40.enable_tag = true;
    loaded40.en_wrap_width = 999;
    load_parts_text(&r40, &dummy, &loaded40, 40);
    assert(!r40.error && iarray_end(&r40));
    assert(loaded40.enable_tag == false && loaded40.en_wrap_width == 0 && loaded40.text_pos == 0);
    assert(loaded40.nr_lines == 1);

    parts_text_free(&pt);
    parts_text_free(&loaded);
    parts_text_free(&loaded40);
    free_string(tagged);
    free(pg);
    free(pg40);
    puts("PASS_PARTS_TEXT_TAGS_AND_V41_SAVE");
    return 0;
}
"""
        )
        out = compile_and_run(
            harness,
            [ROOT / "src/hll/iarray.c", *LIBSYS4_CORE],
            ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-lm"],
        )
        self.assertEqual(out.strip(), "PASS_PARTS_TEXT_TAGS_AND_V41_SAVE")

    def test_3_english_word_wrapping_message_window_and_parts_text(self):
        """Real src/parts/text.c + src/parts/message_window.c word-boundary wrapping."""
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
bool game_evenicle2_rance = false;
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
float gfx_size_char(struct text_style *ts, const char *ch) {
    (void)ts; (void)ch;
    return 10.0f; // Fixed 10px per ASCII char so line widths are deterministic
}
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
bool parts_flat_set(struct parts *p, struct parts_flat *f, struct string *name) { (void)p;(void)f;(void)name; return false; }

static void assert_line(struct parts_text *t, unsigned idx, const char *expected) {
    assert(idx < t->nr_lines);
    struct string *s = parts_text_line_get(&t->lines[idx]);
    if (strcmp(s->text, expected) != 0) {
        fprintf(stderr, "line %u: got '%s', expected '%s'\n", idx, s->text, expected);
        assert(0);
    }
    free_string(s);
}

int main(void) {
    // 1. parts_message_window_create defaults to enable_word_wrap == true.
    g_part.states[0].common.w = 120; // 12 chars max per line at 10px/char
    g_part.states[0].common.h = 200;
    parts_message_window_create(&g_part);
    assert(g_part.message_box != NULL);
    assert(PE_IsEnableMessageWindowTextWrapping(1) == true);
    PE_SetMessageWindowTextArea(1, 0, 0, 120, 200);

    // 2. Real Issue #474 phrases wrap cleanly at word boundaries (no mid-word splits!).
    //    "on a 'skewer' and roast" at width 120px (12 chars):
    //    "on a " (5) + "'skewer'" (8) = 13 > 12 -> wraps "'skewer'" whole onto line 1!
    //    Line 0: "on a", Line 1: "'skewer' and", Line 2: "roast"
    struct string *s1 = make_string("on a 'skewer' and roast", 23);
    set_string(&g_part.message_box->text, s1);
    parts_message_window_rebuild_text(&g_part);
    free_string(s1);
    struct parts_text *mt = &g_part.message_box->label.text;
    assert(mt->nr_lines == 3);
    assert_line(mt, 0, "on a");
    assert_line(mt, 1, "'skewer' and");
    assert_line(mt, 2, "roast");

    // 3. ${pos 中中} tag preserved across word-wrapped continuation lines!
    //    "the masked girl smacked" at 120px (12 chars):
    //    Line 0: "the masked" (10 chars), Line 1: "girl smacked" (12 chars)
    const char *s2_cstr = "${pos \x92\x86\x92\x86}the masked girl smacked";
    struct string *s2 = make_string(s2_cstr, strlen(s2_cstr));
    set_string(&g_part.message_box->text, s2);
    parts_message_window_rebuild_text(&g_part);
    free_string(s2);
    assert(mt->nr_lines == 2);
    assert_line(mt, 0, "the masked");
    assert_line(mt, 1, "girl smacked");
    assert(mt->lines[0].align == 5 && mt->lines[1].align == 5);

    // 4. Single word wider than max_w falls back safely to character wrapping.
    struct string *s3 = make_string("Supercalifragilistic", 20);
    set_string(&g_part.message_box->text, s3);
    parts_message_window_rebuild_text(&g_part);
    free_string(s3);
    assert(mt->nr_lines == 2);
    assert_line(mt, 0, "Supercalifra");
    assert_line(mt, 1, "gilistic");

    // 5. Disabling word wrapping via PE_SetEnableMessageWindowTextWrapping reverts to char wrap.
    PE_SetEnableMessageWindowTextWrapping(1, false);
    assert(PE_IsEnableMessageWindowTextWrapping(1) == false);
    struct string *s4 = make_string("on a 'skewer'", 13);
    set_string(&g_part.message_box->text, s4);
    parts_message_window_rebuild_text(&g_part);
    free_string(s4);
    assert(mt->nr_lines == 2);
    assert_line(mt, 0, "on a 'skewer");
    assert_line(mt, 1, "'");

    // 6. PARTS_TEXT with en_wrap_width > 0 wraps English words cleanly too!
    struct parts_text pt = {0};
    pt.ts.size = 20.0f;
    pt.en_wrap_width = 110; // 11 chars: "the masked" (10), "girl" (4), "smacked" (7)
    struct string *s5 = make_string("the masked girl smacked", 23);
    parts_text_append(NULL, &pt, s5);
    free_string(s5);
    assert(pt.nr_lines == 3);
    assert_line(&pt, 0, "the masked");
    assert_line(&pt, 1, "girl");
    assert_line(&pt, 2, "smacked");

    // 7. Leading spaces before an overlong first word must NOT insert a phantom blank line!
    struct parts_text pt_lead = {0};
    pt_lead.ts.size = 20.0f;
    pt_lead.en_wrap_width = 120; // 12 chars
    struct string *s_lead = make_string("   Supercalifragilistic", 23);
    parts_text_append(NULL, &pt_lead, s_lead);
    free_string(s_lead);
    assert(pt_lead.nr_lines == 2);
    assert(pt_lead.lines[0].nr_chars > 0);
    assert_line(&pt_lead, 0, "   Supercali");
    assert_line(&pt_lead, 1, "fragilistic");
    parts_text_free(&pt_lead);

    // 8. Closed ${/pos} must NOT leak onto wrapped continuation lines, and mid-line ${pos}
    //    must NOT retroactively change alignment of already-placed text on that line!
    struct parts_text pt_pos = {0};
    pt_pos.ts.size = 20.0f;
    pt_pos.enable_tag = true;
    pt_pos.en_wrap_width = 120;
    const char *pos_wrap_cstr = "${pos 5}Head${/pos} body text wraps";
    struct string *s_pw = make_string(pos_wrap_cstr, strlen(pos_wrap_cstr));
    parts_text_append(NULL, &pt_pos, s_pw);
    free_string(s_pw);
    assert(pt_pos.nr_lines == 2);
    assert(pt_pos.lines[0].align == 5);
    assert(pt_pos.lines[1].align == 0); // closed ${/pos} did NOT leak!
    parts_text_free(&pt_pos);

    struct parts_text pt_mid = {0};
    pt_mid.ts.size = 20.0f;
    pt_mid.enable_tag = true;
    const char *mid_pos_cstr = "Left ${pos 9}tail\nNext";
    struct string *s_mp = make_string(mid_pos_cstr, strlen(mid_pos_cstr));
    parts_text_append(NULL, &pt_mid, s_mp);
    free_string(s_mp);
    assert(pt_mid.nr_lines == 2);
    assert(pt_mid.lines[0].align == 0); // mid-line ${pos 9} did NOT overwrite line 0!
    assert(pt_mid.lines[1].align == 9); // subsequent line gets align 9!
    parts_text_free(&pt_mid);

    // 9. PE_DeletePartsTopTextLine on soft-wrapped PARTS_TEXT (en_wrap_width > 0) AND
    //    spanning ${font}/${pos} tags MUST trim raw_text at exact visual-line boundary
    //    and preserve still-open tags across rerender!
    parts_state_reset(&g_part.states[0], PARTS_TEXT);
    struct parts_text *dt = &g_part.states[0].text;
    dt->ts.size = 20.0f;
    dt->ts.color = (SDL_Color){ 255, 255, 255, 255 };
    dt->enable_tag = true;
    dt->en_wrap_width = 110; // 11 chars: "the masked" / "girl" / "smacked"
    const char *del_cstr = "${pos 5}${font r=180}the masked girl smacked${/font}${/pos}";
    struct string *s_del = make_string(del_cstr, strlen(del_cstr));
    parts_text_append(&g_part, dt, s_del);
    free_string(s_del);
    assert(dt->nr_lines == 3);
    assert_line(dt, 0, "the masked");
    assert_line(dt, 1, "girl");
    assert_line(dt, 2, "smacked");

    assert(PE_DeletePartsTopTextLine(1, 1) == true);
    assert(dt->nr_lines == 2);
    assert_line(dt, 0, "girl");
    assert_line(dt, 1, "smacked");
    struct string *raw_after_1 = parts_text_get(dt);
    assert(strcmp(raw_after_1->text, "${pos 5}${font r=180}girl smacked${/font}${/pos}") == 0);
    free_string(raw_after_1);

    // Rerender (e.g., PE_SetFont or PE_AddPartsText) must NOT lose remaining soft-wrapped lines
    // and must preserve alignment & font tags!
    parts_text_rerender_all(&g_part, dt);
    assert(dt->nr_lines == 2);
    assert_line(dt, 0, "girl");
    assert_line(dt, 1, "smacked");
    assert(dt->lines[0].align == 5 && dt->lines[1].align == 5);

    assert(PE_DeletePartsTopTextLine(1, 1) == true);
    assert(dt->nr_lines == 1);
    assert_line(dt, 0, "smacked");
    struct string *raw_after_2 = parts_text_get(dt);
    assert(strcmp(raw_after_2->text, "${pos 5}${font r=180}smacked${/font}${/pos}") == 0);
    free_string(raw_after_2);

    // Incremental PE_AddPartsText on en_wrap_width > 0 without enable_tag wraps boundary words cleanly.
    parts_state_reset(&g_part.states[0], PARTS_TEXT);
    dt = &g_part.states[0].text;
    dt->ts.size = 20.0f;
    dt->en_wrap_width = 110;
    struct string *s_inc1 = make_string("the masked gi", 13);
    struct string *s_inc2 = make_string("rl smacked", 10);
    PE_AddPartsText(1, s_inc1, 1);
    PE_AddPartsText(1, s_inc2, 1);
    free_string(s_inc1);
    free_string(s_inc2);
    assert(dt->nr_lines == 3);
    assert_line(dt, 0, "the masked");
    assert_line(dt, 1, "girl");
    assert_line(dt, 2, "smacked");
    parts_state_reset(&g_part.states[0], PARTS_UNINITIALIZED);

    parts_text_free(&pt);
    parts_message_window_free(&g_part);

    // 10. Issue #474-C (Evenicle 2 Rance ENG): Windows System 4.3 CGUIMessageWindowView
    //     does NOT auto-wrap or horizontally clip at text_area.w (660px) unless explicitly
    //     enabled or overflow-guarded font enlargement is active.
    game_evenicle2_rance = true;
    g_part.states[0].common.w = 800;
    g_part.states[0].common.h = 170;
    parts_message_window_create(&g_part);
    PE_SetMessageWindowTextArea(1, 91, 20, 660, 130);
    // 3 explicit lines; line 0 is 70 chars (700px > 660px text_area.w) at 10px/char.
    const char *ev2r_msg =
        "Defying common manners, Rance was resting with extra margin in the box\n"
        "his legs on top of the nearby table while\n"
        "reading a porn mag.";
    struct string *s_ev2r = make_string(ev2r_msg, strlen(ev2r_msg));
    set_string(&g_part.message_box->text, s_ev2r);
    parts_message_window_rebuild_text(&g_part);
    mt = &g_part.message_box->label.text;
    assert(mt->nr_lines == 3);
    assert(g_part.message_box->no_area_clip == true);
    assert_line(mt, 0, "Defying common manners, Rance was resting with extra margin in the box");
    assert_line(mt, 1, "his legs on top of the nearby table while");
    assert_line(mt, 2, "reading a porn mag.");

    // Enlarged modifier font scale (>100% with overflow guard) re-enables wrapping.
    parts_set_modifier_font_scale(120);
    parts_message_window_rebuild_text(&g_part);
    assert(mt->nr_lines > 3);
    assert(g_part.message_box->no_area_clip == false);
    parts_set_modifier_font_scale(100);
    parts_message_window_rebuild_text(&g_part);
    assert(mt->nr_lines == 3);
    assert(g_part.message_box->no_area_clip == true);

    // Explicit PE_SetEnableMessageWindowTextWrapping(1, true) re-enables wrapping & clipping.
    PE_SetEnableMessageWindowTextWrapping(1, true);
    assert(mt->nr_lines > 3);
    assert(g_part.message_box->no_area_clip == false);
    free_string(s_ev2r);
    parts_message_window_free(&g_part);
    game_evenicle2_rance = false;

    puts("PASS_WORD_WRAP");
    return 0;
}
"""
        out = compile_and_run(
            harness,
            LIBSYS4_CORE,
            ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-lm"],
        )
        self.assertEqual(out.strip(), "PASS_WORD_WRAP")

    def test_4_txtex_model_scale_offset_shadow_radius_and_transform(self):
        """Real src/3d/parser.c + src/3d/reign.c model scale, offset, shadow_bone_radius."""
        # .txtex.ex with スケール, オフセット位置, 影ボーン半径 and NO メッシュ追加データ block!
        txtex_with_scale = build_extf([
            _ex_block(_sjis("スケール"), 2, struct.pack("<f", 2.0)),
            _ex_block(_sjis("オフセット位置"), 5, _ex_float_list([1.5, 2.0, 3.0])),
            _ex_block(_sjis("影ボーン半径"), 2, struct.pack("<f", 0.35)),
        ])
        txtex_empty = build_extf([
            _ex_block(_sjis("ダミー"), 1, struct.pack("<i", 1)),
        ])

        harness = r"""
#include <assert.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <cglm/cglm.h>

#include "system4.h"
#include "system4/archive.h"
#include "system4/file.h"
#include "system4/hashtable.h"
#include "system4/string.h"
#include "3d_internal.h"
#include "reign.h"
#include "sprite.h"
#include "xsystem4.h"

struct config config = {0};

// Minimal stubs for reign.c/parser.c symbols not exercised in this test.
void glGenTextures(GLsizei n, GLuint *t) { for (GLsizei i = 0; i < n; i++) t[i] = 1; }
void glActiveTexture(GLenum u) { (void)u; }
void glBindTexture(GLenum t, GLuint id) { (void)t; (void)id; }
void glTexParameteri(GLenum t, GLenum p, GLint v) { (void)t; (void)p; (void)v; }
void glTexImage2D(GLenum t, GLint l, GLint i, GLsizei w, GLsizei h, GLint b, GLenum f, GLenum tp, const void *p) {
    (void)t;(void)l;(void)i;(void)w;(void)h;(void)b;(void)f;(void)tp;(void)p;
}
void glTexSubImage2D(GLenum t, GLint l, GLint x, GLint y, GLsizei w, GLsizei h, GLenum f, GLenum tp, const void *p) {
    (void)t;(void)l;(void)x;(void)y;(void)w;(void)h;(void)f;(void)tp;(void)p;
}
void glDeleteTextures(GLsizei n, const GLuint *t) { (void)n; (void)t; }
void gfx_delete_texture(struct texture *t) { (void)t; }
bool gfx_remap_texture(struct texture *t) { (void)t; return false; }
void gfx_invalidate_texture_alpha(struct texture *t) { (void)t; }
void gfx_register_reset_callback(void (*cb)(void *), void *u) { (void)cb; (void)u; }
void gfx_unregister_reset_callback(void (*cb)(void *), void *u) { (void)cb; (void)u; }
void gfx_init_texture_with_cg(struct texture *t, struct cg *cg) { (void)t; (void)cg; }
struct sact_sprite *sact_try_get_sprite(int sp) { (void)sp; return NULL; }
void sprite_bind_plugin(struct sact_sprite *sp, struct draw_plugin *dp) { (void)sp; (void)dp; }
struct texture *sprite_get_texture(struct sact_sprite *sp) { (void)sp; return NULL; }
bool scene_is_dirty = false;
void scene_register_sprite(struct sprite *sp) { (void)sp; }
void scene_unregister_sprite(struct sprite *sp) { (void)sp; }
void sprite_init_color(struct sact_sprite *sp, int w, int h, int r, int g, int b, int a) {
    (void)sp;(void)w;(void)h;(void)r;(void)g;(void)b;(void)a;
}
struct cg *asset_cg_load(int no) { (void)no; return NULL; }
struct cg *cg_load_data(struct archive_data *d) { (void)d; return NULL; }
void cg_free(struct cg *c) { (void)c; }
_Noreturn void _vm_error(const char *fmt, ...) { (void)fmt; abort(); }
char *gamedir_path(const char *p) { return xstrdup(p); }
struct cJSON *RE_to_json(struct sact_sprite *sp, bool v) { (void)sp; (void)v; return NULL; }
struct model *model_load(struct archive *a, const char *p, enum RE_plugin_version v) { (void)a;(void)p;(void)v; return NULL; }
struct model *model_create_sphere(int r, int g, int b, int a) { (void)r;(void)g;(void)b;(void)a; return NULL; }
void model_reset_gl(struct model *m, struct archive *a, enum RE_plugin_version v) { (void)m;(void)a;(void)v; }
void model_free(struct model *m) { (void)m; }
struct particle_effect *particle_effect_load(struct archive *a, const char *p) { (void)a;(void)p; return NULL; }
void particle_effect_free(struct particle_effect *e) { (void)e; }
struct pae *pae_load(struct archive *a, const char *p, enum RE_plugin_version v) { (void)a;(void)p;(void)v; return NULL; }
void pae_free(struct pae *p) { (void)p; }
void pae_reset_gl(struct pae *p, struct archive *a, enum RE_plugin_version v) { (void)p;(void)a;(void)v; }
struct pae_effect *pae_effect_create(struct pae *p) { (void)p; return NULL; }
void pae_effect_free(struct pae_effect *e) { (void)e; }
struct s3de *s3de_load(struct archive *a, const char *p) { (void)a;(void)p; return NULL; }
void s3de_free(struct s3de *s) { (void)s; }
void s3de_reset_gl(struct s3de *s, struct archive *a) { (void)s;(void)a; }
struct s3de_effect *s3de_effect_create(struct s3de *s, struct archive *a) { (void)s;(void)a; return NULL; }
void s3de_effect_free(struct s3de_effect *e) { (void)e; }
void s3de_effect_update(struct RE_instance *i) { (void)i; }
void s3de_calc_frame_range(struct s3de *s, struct motion *m) { (void)s;(void)m; }
struct mpr *mpr_load(uint8_t *d, size_t s, struct model *m) { (void)d;(void)s;(void)m; return NULL; }
struct mpr *mpr_load_txtex(uint8_t *d, size_t s, struct model *m, const char *n) { (void)d;(void)s;(void)m;(void)n; return NULL; }
void mpr_free(struct mpr *m) { (void)m; }
static float g_hd_last_lx = 0.0f, g_hd_last_lz = 0.0f;
struct height_detector *RE_renderer_create_height_detector(struct RE_renderer *r, struct model *m) {
    (void)r; (void)m;
    static int dummy_hd;
    return (struct height_detector *)&dummy_hd;
}
bool RE_renderer_detect_height(struct height_detector *h, float x, float z, float *y) {
    (void)h;
    g_hd_last_lx = x;
    g_hd_last_lz = z;
    *y = 4.0f;
    return true;
}
bool collider_height(struct collider *c, vec2 xz, float *y) { (void)c;(void)xz;(void)y; return false; }
bool check_collision(struct collider *c, vec2 p0, vec2 p1, float r, vec2 out) { (void)c;(void)p0;(void)p1;(void)r;(void)out; return false; }
struct RE_renderer *RE_renderer_new(enum RE_plugin_version v) { (void)v; return NULL; }
void RE_renderer_free(struct RE_renderer *r) { (void)r; }
void RE_renderer_render(struct RE_plugin *p) { (void)p; }
bool RE_renderer_is_back_cg_loaded(struct RE_plugin *p, int i) { (void)p;(void)i; return false; }
bool RE_renderer_set_back_cg_name(struct RE_plugin *p, int i, struct string *n) { (void)p;(void)i;(void)n; return false; }
void RE_renderer_invalidate_back_cg(struct RE_plugin *p, int i) { (void)p;(void)i; }
void RE_renderer_reset_gl(struct RE_plugin *p) { (void)p; }
void RE_renderer_mark_shadow_dirty(struct RE_plugin *p) { (void)p; }
bool RE_back_cg_save(struct RE_plugin *p, struct iarray_writer *w) { (void)p;(void)w; return false; }
bool RE_back_cg_load(struct RE_plugin *p, struct iarray_reader *r) { (void)p;(void)r; return false; }
struct iarray_writer; struct iarray_reader;
void iarray_write(struct iarray_writer *w, int v) { (void)w;(void)v; }
void iarray_write_float(struct iarray_writer *w, float v) { (void)w;(void)v; }
void iarray_write_string_or_null(struct iarray_writer *w, struct string *s) { (void)w;(void)s; }
int iarray_read(struct iarray_reader *r) { (void)r; return 0; }
float iarray_read_float(struct iarray_reader *r) { (void)r; return 0.0f; }
struct string *iarray_read_string_or_null(struct iarray_reader *r) { (void)r; return NULL; }
struct page *iarray_to_page(struct iarray_writer *w) { (void)w; return NULL; }
void iarray_free_writer(struct iarray_writer *w) { (void)w; }
void iarray_init_writer(struct iarray_writer *w, const char *h) { (void)w;(void)h; }
bool iarray_init_reader(struct iarray_reader *r, struct page *p, const char *h) { (void)r;(void)p;(void)h; return false; }
void delete_page_vars(struct page *p) { (void)p; }
void free_page(struct page *p) { (void)p; }

static bool feq(float a, float b) { return fabsf(a - b) < 1e-4f; }

int main(int argc, char **argv) {
    assert(argc == 3);
    size_t sz1 = 0, sz2 = 0;
    uint8_t *buf1 = file_read(argv[1], &sz1);
    uint8_t *buf2 = file_read(argv[2], &sz2);
    assert(buf1 && buf2);

    // 1. Parse .txtex.ex with scale/offset/shadow_bone_radius and NO メッシュ追加データ.
    struct pol pol1 = { .scale = 1.0f, .shadow_bone_radius = 0.1f };
    txtex_opr_load(buf1, sz1, &pol1);
    assert(feq(pol1.scale, 2.0f));
    assert(feq(pol1.offset[0], 1.5f) && feq(pol1.offset[1], 2.0f) && feq(pol1.offset[2], -3.0f));
    assert(feq(pol1.shadow_bone_radius, 0.35f));

    // 2. Parse .txtex.ex without those blocks -> defaults preserved.
    struct pol pol2 = { .scale = 1.0f, .shadow_bone_radius = 0.1f };
    txtex_opr_load(buf2, sz2, &pol2);
    assert(feq(pol2.scale, 1.0f));
    assert(feq(pol2.offset[0], 0.0f) && feq(pol2.offset[1], 0.0f) && feq(pol2.offset[2], 0.0f));
    assert(feq(pol2.shadow_bone_radius, 0.1f));

    // 3. Verify RE_instance_update_local_transform composes:
    //    T(inst.pos) * R(inst.rot) * S(inst.scale) * T(model.offset) * S(model.scale)
    //    and update_bounding_sphere scales bone_origin_aabb radius by max(inst.scale) * model.scale!
    struct model m = {0};
    m.scale = pol1.scale;
    glm_vec3_copy(pol1.offset, m.offset);
    m.shadow_bone_radius = pol1.shadow_bone_radius;

    struct RE_plugin plugin = { .version = RE_SEAL_PLUGIN };
    struct RE_instance *inst = xcalloc_aligned(1, struct RE_instance);
    inst->plugin = &plugin;
    inst->type = RE_ITYPE_SKINNED;
    inst->model = &m;
    glm_vec3_copy((vec3){ 10.0f, 20.0f, 30.0f }, inst->pos);
    glm_vec3_copy((vec3){ 1.5f, 1.5f, 1.5f }, inst->scale);
    inst->shadow_volume_bone_radius = m.shadow_bone_radius;
    inst->bone_origin_aabb_valid = true;
    glm_vec3_copy((vec3){ -1.0f, -1.0f, -1.0f }, inst->bone_origin_aabb[0]);
    glm_vec3_copy((vec3){  1.0f,  1.0f,  1.0f }, inst->bone_origin_aabb[1]);
    inst->local_transform_needs_update = true;
    RE_instance_update_local_transform(inst);

    // Local point (1, 0, 0) -> S(model.scale=2) = (2,0,0) -> +offset (3.5, 2.0, -3.0)
    // -> *S(inst.scale=1.5) = (5.25, 3.0, -4.5) -> +inst.pos = (15.25, 23.0, 25.5)
    vec3 out_p;
    glm_mat4_mulv3(inst->local_transform, (vec3){ 1.0f, 0.0f, 0.0f }, 1.0f, out_p);
    assert(feq(out_p[0], 15.25f) && feq(out_p[1], 23.0f) && feq(out_p[2], 25.5f));

    // Bounding sphere radius = sqrt(3) * (1.5 * 2.0) + 0.35
    float expected_r = sqrtf(3.0f) * 3.0f + 0.35f;
    assert(feq(inst->bounding_sphere[3], expected_r));

    // 4. RE_instance_calc_height_ex MUST invert model->scale & model->offset cleanly!
    //    World point (15.25, *, 25.5) maps to local model (1.0, *, 0.0).
    //    Stubbed local height y = 4.0 -> (4.0 * 2.0 + 2.0) * 1.5 + 20.0 = 35.0!
    struct RE_renderer *dummy_r = (struct RE_renderer *)&m;
    plugin.renderer = dummy_r;
    float hy = 0.0f;
    assert(RE_instance_calc_height_ex(inst, 15.25f, 25.5f, &hy));
    assert(feq(g_hd_last_lx, 1.0f) && feq(g_hd_last_lz, 0.0f));
    assert(feq(hy, 35.0f));

    xfree_aligned(inst);
    free(buf1);
    free(buf2);
    puts("PASS_TXTEX_MODEL_SCALE");
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as tmpdir:
            p1 = Path(tmpdir) / "scaled.txtex.ex"
            p2 = Path(tmpdir) / "empty.txtex.ex"
            p1.write_bytes(txtex_with_scale)
            p2.write_bytes(txtex_empty)
            out = compile_and_run(
                harness,
                [ROOT / "src/3d/parser.c", ROOT / "src/3d/reign.c", *LIBSYS4_CORE],
                [f"-I{ROOT / 'src/3d'}", "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-lz", "-lm"],
                [str(p1), str(p2)],
            )
            self.assertEqual(out.strip(), "PASS_TXTEX_MODEL_SCALE")

    def test_5_math_mt19937_2002_tree_placement_parity(self):
        """Real src/hll/Math.c + libsys4/src/mt19937int.c MT19937-2002 vs MT19937-1998 parity."""
        harness = r"""
#include <assert.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "hll/Math.c"

// Stubs for symbols referenced by other functions in Math.c (GC'd or unused here).
int array_size(struct page *p) { (void)p; return 0; }
int array_numof(struct page *p, int r) { (void)p; (void)r; return 0; }
struct page *alloc_array(int r, union vm_value *d, enum ain_data_type dt, int st, bool init) {
    (void)r;(void)d;(void)dt;(void)st;(void)init; return NULL;
}
void delete_page_vars(struct page *p) { (void)p; }
void free_page(struct page *p) { (void)p; }
_Noreturn void _vm_error(const char *fmt, ...) { (void)fmt; abort(); }
int vm_time(void) { return 12345; }

// Independent reference MT19937-2002 (Matsumoto & Nishimura, mt19937ar.c)
static uint32_t ref_mt[624];
static int ref_idx = 625;
static void ref_init(uint32_t s) {
    ref_mt[0] = s;
    for (ref_idx = 1; ref_idx < 624; ref_idx++)
        ref_mt[ref_idx] = 1812433253u * (ref_mt[ref_idx - 1] ^ (ref_mt[ref_idx - 1] >> 30)) + (uint32_t)ref_idx;
}
static uint32_t ref_next(void) {
    static const uint32_t mag01[2] = { 0u, 0x9908b0dfu };
    uint32_t y;
    if (ref_idx >= 624) {
        int kk;
        for (kk = 0; kk < 624 - 397; kk++) {
            y = (ref_mt[kk] & 0x80000000u) | (ref_mt[kk + 1] & 0x7fffffffu);
            ref_mt[kk] = ref_mt[kk + 397] ^ (y >> 1) ^ mag01[y & 1u];
        }
        for (; kk < 623; kk++) {
            y = (ref_mt[kk] & 0x80000000u) | (ref_mt[kk + 1] & 0x7fffffffu);
            ref_mt[kk] = ref_mt[kk + (397 - 624)] ^ (y >> 1) ^ mag01[y & 1u];
        }
        y = (ref_mt[623] & 0x80000000u) | (ref_mt[0] & 0x7fffffffu);
        ref_mt[623] = ref_mt[396] ^ (y >> 1) ^ mag01[y & 1u];
        ref_idx = 0;
    }
    y = ref_mt[ref_idx++];
    y ^= (y >> 11);
    y ^= (y << 7) & 0x9d2c5680u;
    y ^= (y << 15) & 0xefc60000u;
    y ^= (y >> 18);
    return y;
}

int main(void) {
    // 1. Canonical MT19937-2002 default seed 5489 (mt19937ar.c known values!).
    Math_MTSetSeed(5489);
    assert(Math_MTRand() == (int)(0xd091bb5cu >> 1));
    assert(Math_MTRand() == (int)(0x22ae9ef6u >> 1));
    assert(Math_MTRand() == (int)(0xe7e1faeeu >> 1));

    // 2. Exact Evenicle 2 tree placement seeds (including even seed 998723780 -> NOT forced odd!).
    const uint32_t seeds[] = { 0u, 2u, 1741769835u, 998723780u };
    for (size_t s = 0; s < sizeof(seeds) / sizeof(seeds[0]); s++) {
        Math_MTSetSeed((int)seeds[s]);
        ref_init(seeds[s]);
        for (int i = 0; i < 8; i++) {
            uint32_t exp = ref_next();
            if (i % 3 == 0) {
                assert(Math_MTRand() == (int)(exp >> 1));
            } else if (i % 3 == 1) {
                float exp_f = (float)((double)exp * (1.0 / 4294967296.0));
                assert(Math_MTRandF() == exp_f);
            } else {
                float exp_f = (float)((double)exp * (1.0 / 4294967296.0));
                assert(Math_MTRandFInclude1() == exp_f);
            }
        }
    }

    // 3. Even seed 0 and odd seed 1 MUST produce distinct sequences in MT19937-2002,
    //    whereas legacy Math.SetSeed(0) and Math.SetSeed(1) share (seed | 1) and stay isolated!
    Math_MTSetSeed(0);
    int mt0 = Math_MTRand();
    Math_MTSetSeed(1);
    int mt1 = Math_MTRand();
    assert(mt0 != mt1);

    Math_MTSetSeed(5489);
    Math_SetSeed(0);
    int leg0 = Math_Rand();
    Math_SetSeed(1);
    int leg1 = Math_Rand();
    assert(leg0 == leg1); // Legacy MT19937-1998 forces (seed | 1)
    // Calling legacy Math.SetSeed/Rand MUST NOT perturb MT2002 state!
    assert(Math_MTRand() == (int)(0xd091bb5cu >> 1));

    // 4. ModuleFini resets both generators so unseeded MT2002 falls back to default seed 5489.
    Math_ModuleFini();
    assert(Math_MTRand() == (int)(0xd091bb5cu >> 1));

    puts("PASS_MATH_MT2002");
    return 0;
}
"""
        out = compile_and_run(
            harness,
            LIBSYS4_CORE,
            ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-lm"],
        )
        self.assertEqual(out.strip(), "PASS_MATH_MT2002")

    def test_6_s3de_interp_enable_particle_colors_loop_copy_pose6_goal_and_ref(self):
        """Real src/3d/s3de.c EX parser + runtime evaluation for all Bug 6 battle/campfire FX fixes."""
        # Emitter 0: Hidden goal target at (10, 0, 0) (representing hidden Object003 / G/Energy)
        em_goal = _ex_tree(_sjis("0"), [
            _ex_leaf(_sjis("エミッタ名"), 3, _ex_pstr(_sjis("GoalTarget"))),
            _ex_leaf(_sjis("種類"), 1, struct.pack("<i", 0)),
            _ex_leaf(_sjis("表示フラグ"), 1, struct.pack("<i", 0)),
            _ex_leaf(_sjis("位置リスト"), 4, _ex_vec3_table([
                (0, 1, 10.0, 0.0, 0.0),
                (60, 1, 10.0, 0.0, 0.0),
            ])),
        ])
        # Emitter 1: Rance slash streak — 5th element interp_enable=0 keeps X-size at 0.05 (NOT 1.0!),
        #            plus posture_type=6 (emitter rotation, no camera billboard), loop_copy_count=3,
        #            per-particle multiply/additive color curves, Z-size, goal_type=1 -> GoalTarget,
        #            blend_type=4 -> ADDITIVE!
        em_slash = _ex_tree(_sjis("1"), [
            _ex_leaf(_sjis("エミッタ名"), 3, _ex_pstr(_sjis("SlashStreak"))),
            _ex_leaf(_sjis("種類"), 1, struct.pack("<i", 0)),
            _ex_leaf(_sjis("表示フラグ"), 1, struct.pack("<i", 1)),
            _ex_leaf(_sjis("個数"), 1, struct.pack("<i", 2)),
            _ex_leaf(_sjis("寿命"), 5, _ex_range2(20.0, 0.0)),
            _ex_leaf(_sjis("ブレンドタイプ"), 1, struct.pack("<i", 4)),
            _ex_leaf(_sjis("ループコピー数"), 1, struct.pack("<i", 3)),
            _ex_leaf(_sjis("姿勢タイプ"), 1, struct.pack("<i", 6)),
            _ex_leaf(_sjis("ゴールタイプ"), 1, struct.pack("<i", 1)),
            _ex_leaf(_sjis("ゴールエミッタ名"), 3, _ex_pstr(_sjis("GoalTarget"))),
            _ex_leaf(_sjis("ゴール影響率"), 2, struct.pack("<f", 1.0)),
            _ex_leaf(_sjis("Ｘサイズ"), 5, _ex_range5(0.05, 0.0, 1.0, 0.0, 0)),
            _ex_leaf(_sjis("Ｙサイズ"), 5, _ex_range5(0.5, 0.0, 1.5, 0.0, 1)),
            _ex_leaf(_sjis("Ｚサイズ"), 5, _ex_range5(2.0, 0.0, 4.0, 0.0, 1)),
            _ex_leaf(_sjis("位置リスト"), 4, _ex_vec3_table([
                (0, 1, 0.0, 0.0, 0.0),
                (20, 1, 0.0, 0.0, 0.0),
            ])),
            _ex_leaf(_sjis("回転リスト"), 4, _ex_vec3_table([
                (0, 1, 0.0, 0.0, 90.0),
                (20, 1, 0.0, 0.0, 90.0),
            ])),
            _ex_leaf(_sjis("パーティクル乗算カラーリスト"), 4, _ex_vec3_table([
                (0, 1, 1.0, 1.0, 0.0),   # yellow at spawn age 0
                (20, 1, 1.0, 0.0, 0.0),  # red at end age 20
            ])),
            _ex_leaf(_sjis("パーティクル加算カラーリスト"), 4, _ex_vec3_table([
                (0, 1, 0.2, 0.4, 0.0),
                (20, 1, 0.8, 0.0, 0.0),
            ])),
        ])
        # Emitter 2: Hidden folder (tree node key = UID "100", kind=6, visible=0)
        em_folder = _ex_tree(_sjis("100"), [
            _ex_leaf(_sjis("エミッタ名"), 3, _ex_pstr(_sjis("HiddenFolder"))),
            _ex_leaf(_sjis("種類"), 1, struct.pack("<i", 6)),
            _ex_leaf(_sjis("表示フラグ"), 1, struct.pack("<i", 0)),
        ])
        # Emitter 3: Child inside hidden folder (visible=1, ParentFolderUID=100 -> inherits hidden!)
        #            Also tests blend_type=2 -> NORMAL (NOT additive!).
        em_child = _ex_tree(_sjis("3"), [
            _ex_leaf(_sjis("エミッタ名"), 3, _ex_pstr(_sjis("FolderChild"))),
            _ex_leaf(_sjis("ParentFolderUID"), 1, struct.pack("<i", 100)),
            _ex_leaf(_sjis("種類"), 1, struct.pack("<i", 0)),
            _ex_leaf(_sjis("表示フラグ"), 1, struct.pack("<i", 1)),
            _ex_leaf(_sjis("個数"), 1, struct.pack("<i", 2)),
            _ex_leaf(_sjis("ブレンドタイプ"), 1, struct.pack("<i", 2)),
            _ex_leaf(_sjis("Ｚサイズリスト"), 4, _ex_scalar_table([(0, 1, 3.0)])),
        ])
        # Emitter 4: Sub-emitter (kind=2) referencing SlashStreak
        em_sub = _ex_tree(_sjis("4"), [
            _ex_leaf(_sjis("エミッタ名"), 3, _ex_pstr(_sjis("SubLink"))),
            _ex_leaf(_sjis("種類"), 1, struct.pack("<i", 2)),
            _ex_leaf(_sjis("表示フラグ"), 1, struct.pack("<i", 1)),
            _ex_leaf(_sjis("個数"), 1, struct.pack("<i", 1)),
            _ex_leaf(_sjis("参照エミッタ"), 3, _ex_pstr(_sjis("SlashStreak"))),
        ])
        # Emitter 5: Self-hidden child inside hidden folder (MUST remain uninitialized even when
        #            HiddenFolder is referenced by a visible sub-emitter!)
        em_hidden_child = _ex_tree(_sjis("5"), [
            _ex_leaf(_sjis("エミッタ名"), 3, _ex_pstr(_sjis("SelfHiddenChild"))),
            _ex_leaf(_sjis("ParentFolderUID"), 1, struct.pack("<i", 100)),
            _ex_leaf(_sjis("種類"), 1, struct.pack("<i", 0)),
            _ex_leaf(_sjis("表示フラグ"), 1, struct.pack("<i", 0)),
            _ex_leaf(_sjis("個数"), 1, struct.pack("<i", 2)),
        ])
        # Emitter 6: Hidden standalone template emitter referenced by a visible sub-emitter (Codex P1!)
        em_hidden_tmpl = _ex_tree(_sjis("6"), [
            _ex_leaf(_sjis("エミッタ名"), 3, _ex_pstr(_sjis("HiddenTemplate"))),
            _ex_leaf(_sjis("種類"), 1, struct.pack("<i", 1)),
            _ex_leaf(_sjis("表示フラグ"), 1, struct.pack("<i", 0)),
            _ex_leaf(_sjis("個数"), 1, struct.pack("<i", 2)),
            _ex_leaf(_sjis("寿命"), 5, _ex_range2(20.0, 0.0)),
            _ex_leaf(_sjis("姿勢タイプ"), 1, struct.pack("<i", 0)),
            _ex_leaf(_sjis("サイズ"), 5, _ex_range5(3.0, 0.0, 3.0, 0.0, 0)),
        ])
        # Emitter 7: Visible sub-emitter referencing HiddenTemplate
        em_sub_hidden = _ex_tree(_sjis("7"), [
            _ex_leaf(_sjis("エミッタ名"), 3, _ex_pstr(_sjis("SubHiddenRef"))),
            _ex_leaf(_sjis("種類"), 1, struct.pack("<i", 2)),
            _ex_leaf(_sjis("表示フラグ"), 1, struct.pack("<i", 1)),
            _ex_leaf(_sjis("個数"), 1, struct.pack("<i", 1)),
            _ex_leaf(_sjis("参照エミッタ"), 3, _ex_pstr(_sjis("HiddenTemplate"))),
        ])
        # Emitter 8: Visible sub-emitter referencing HiddenFolder
        em_sub_folder = _ex_tree(_sjis("8"), [
            _ex_leaf(_sjis("エミッタ名"), 3, _ex_pstr(_sjis("SubFolderRef"))),
            _ex_leaf(_sjis("種類"), 1, struct.pack("<i", 2)),
            _ex_leaf(_sjis("表示フラグ"), 1, struct.pack("<i", 1)),
            _ex_leaf(_sjis("個数"), 1, struct.pack("<i", 1)),
            _ex_leaf(_sjis("参照エミッタ"), 3, _ex_pstr(_sjis("HiddenFolder"))),
        ])

        # Rance's speed lines have a box-shaped emitter and randomized lifetimes.
        em_lines = _ex_tree(_sjis("9"), [
            _ex_leaf(_sjis("エミッタ名"), 3, _ex_pstr(_sjis("Lines"))),
            _ex_leaf(_sjis("種類"), 1, struct.pack("<i", 0)),
            _ex_leaf(_sjis("個数"), 1, struct.pack("<i", 96)),
            _ex_leaf(_sjis("生成位置タイプ"), 1, struct.pack("<i", 3)),
            _ex_leaf(_sjis("生成範囲"), 5, _ex_float_list([3.0, 5.0, 6.0])),
            _ex_leaf(_sjis("乱数の種"), 1, struct.pack("<i", 574509585)),
            _ex_leaf(_sjis("寿命"), 5, _ex_range2(12.0, 8.0)),
            _ex_leaf(_sjis("位置リスト"), 4, _ex_vec3_table([
                (0, 1, -9.52, 2.04, 0.0),
                (99, 1, -9.52, 2.04, 0.0),
            ])),
        ])

        em_marker = _ex_tree(_sjis("10"), [
            _ex_leaf(_sjis("種類"), 1, struct.pack("<i", 1)),
            _ex_leaf(_sjis("ポリゴン"), 3, _ex_pstr(_sjis("Marker"))),
            _ex_leaf(_sjis("モーション"), 3, _ex_pstr(_sjis("待機"))),
            _ex_leaf(_sjis("個数"), 1, struct.pack("<i", 1)),
            _ex_leaf(_sjis("寿命"), 5, _ex_range2(12.0, 0.0)),
        ])
        marker_ex = build_extf([
            _ex_block(_sjis("モーション"), 6, _ex_tree(_sjis("モーション"), [
                _ex_tree(_sjis("待機"), [
                    _ex_leaf(_sjis("モーション名"), 3, _ex_pstr(_sjis("Marker_idle"))),
                    _ex_leaf(_sjis("フレーム"), 5, _ex_float_list([2, 122])),
                ]),
            ])),
        ])

        fx_ex = build_extf([
            _ex_block(_sjis("ループ開始フレーム"), 1, struct.pack("<i", 0)),
            _ex_block(_sjis("ループ終了フレーム"), 1, struct.pack("<i", 60)),
            _ex_block(_sjis("エミッタリスト"), 6, _ex_tree(_sjis("エミッタリスト"), [
                em_goal, em_slash, em_folder, em_child, em_sub,
                em_hidden_child, em_hidden_tmpl, em_sub_hidden, em_sub_folder, em_lines, em_marker,
            ])),
        ])

        harness = r"""
#include <assert.h>
#include <math.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <cglm/cglm.h>

#include "system4.h"
#include "xsystem4.h"
#include "3d_internal.h"
#include "audio.h"
#include "system4/archive.h"
#include "system4/file.h"
#include "system4/utfsjis.h"

struct config config = {0};
static const char *g_dir = NULL;

void glDeleteTextures(GLsizei n, const GLuint *t) { (void)n; (void)t; }
int wav_get_unused_channel(void) { return -1; }
int wav_prepare_from_archive_data(int id, int m, struct archive_data *d) { (void)id;(void)m;(void)d; return 0; }
int wav_play(int id) { (void)id; return 0; }
int wav_stop(int id) { (void)id; return 0; }
int wav_unprepare(int id) { (void)id; return 0; }
int wav_seek(int id, int pos) { (void)id; (void)pos; return 0; }
void model_free(struct model *m) { (void)m; }
void model_reset_gl(struct model *m, struct archive *a, enum RE_plugin_version v) { (void)m;(void)a;(void)v; }
static struct model marker = { .path = "Marker", .nr_bones = 1 };
static struct mot idle = { .nr_frames = 124 };
static int motion_loads;
struct model *model_load(struct archive *a, const char *p, enum RE_plugin_version v) {
    return strstr(p, "Marker") ? &marker : NULL;
}
struct archive_data *RE_archive_find_txtex(struct archive *a, const char *path) {
    return RE_get_aar_entry(a, "", path, ".txtex.ex");
}
struct mot *model_get_motion(struct model *m, struct archive *a, enum RE_plugin_version v, const char *name) {
    assert(m == &marker && v == RE_SEAL_PLUGIN && !strcmp(name, "Marker_idle"));
    motion_loads++;
    return &idle;
}
void RE_instance_update_local_transform(struct RE_instance *inst) {
    glm_translate_make(inst->local_transform, inst->pos);
    glm_scale(inst->local_transform, inst->scale);
    inst->local_transform_needs_update = false;
}
const char *RE_path_basename(const char *path) {
    const char *p = strrchr(path, '\\');
    const char *q = strrchr(path, '/');
    if (q && (!p || q > p)) p = q;
    return p ? p + 1 : path;
}
char *RE_path_dirname(const char *path) {
    const char *p = strrchr(path, '\\');
    const char *q = strrchr(path, '/');
    if (q && (!p || q > p)) p = q;
    if (!p) return xstrdup("");
    char *r = xmalloc((size_t)(p - path) + 1);
    memcpy(r, path, (size_t)(p - path));
    r[p - path] = '\0';
    return r;
}
GLuint RE_load_aar_texture(struct archive *a, const char *d, const char *n,
        const char **e, int ne, bool *ha) {
    (void)a;(void)d;(void)n;(void)e;(void)ne;
    if (ha) *ha = true;
    return 1;
}
static void dummy_free_data(struct archive_data *d) {
    if (d) { free(d->data); free(d->name); free(d); }
}
static struct archive_ops dummy_ops = { .free_data = dummy_free_data };
static struct archive dummy_archive = { .ops = &dummy_ops };
struct archive_data *RE_get_aar_entry(struct archive *a, const char *d, const char *n, const char *ext) {
    (void)a; (void)d;
    char path[512];
    snprintf(path, sizeof(path), "%s/%s%s", g_dir, n, ext ? ext : "");
    size_t sz = 0;
    uint8_t *buf = file_read(path, &sz);
    if (!buf) return NULL;
    struct archive_data *ad = xcalloc(1, sizeof(*ad));
    ad->data = buf; ad->size = sz; ad->name = xstrdup(n); ad->archive = &dummy_archive;
    return ad;
}

static bool feq(float a, float b) { return fabsf(a - b) < 1e-3f; }

int main(int argc, char **argv) {
    assert(argc == 2);
    g_dir = argv[1];

    struct s3de *s = s3de_load(&dummy_archive, "ParticleEffect\\fx_test");
    assert(s && s->nr_objects == 11);
    assert(motion_loads == 1);
    assert(s->objects[10].motion.mot == &idle);
    assert(s->objects[10].motion.frame_begin == 2 && s->objects[10].motion.frame_end == 122);

    // 1. Verify parsed properties & link resolution.
    struct s3de_object *goal = &s->objects[0];
    struct s3de_object *slash = &s->objects[1];
    struct s3de_object *folder = &s->objects[2];
    struct s3de_object *child = &s->objects[3];
    struct s3de_object *sub = &s->objects[4];
    struct s3de_object *hidden_child = &s->objects[5];
    struct s3de_object *hidden_tmpl = &s->objects[6];
    struct s3de_object *sub_hidden = &s->objects[7];
    struct s3de_object *sub_folder = &s->objects[8];

    assert(goal->hidden == true);
    assert(slash->hidden == false);
    assert(slash->blend_type == S3DE_BLEND_ADDITIVE); // blend_type 4 -> additive
    assert(slash->loop_copy_count == 3);
    assert(slash->posture_type == S3DE_POSE_EMITTER_ROT);
    assert(slash->goal_type == 1 && slash->goal_emitter_idx == 0);
    assert(slash->x_size_interp == false); // 5th element = 0!
    assert(slash->y_size_interp == true);  // 5th element = 1!
    assert(slash->z_size_interp == true);
    assert(feq(slash->start_x_size.base, 0.05f) && feq(slash->end_x_size.base, 1.0f));
    assert(feq(slash->start_z_size.base, 2.0f) && feq(slash->end_z_size.base, 4.0f));

    assert(folder->type == S3DE_OBJ_FOLDER && folder->hidden == true && folder->self_hidden == true);
    assert(child->hidden == true && child->self_hidden == false); // inherited from hidden ParentFolderUID=100!
    assert(child->blend_type == S3DE_BLEND_NORMAL); // blend_type 2 -> normal!
    assert(child->nr_z_size_entries == 1 && feq(child->z_size_list[0].value, 3.0f));
    assert(sub->type == S3DE_OBJ_SUB_EMITTER && sub->ref_emitter_idx == 1);
    assert(hidden_child->hidden == true && hidden_child->self_hidden == true);
    assert(hidden_tmpl->hidden == true && hidden_tmpl->self_hidden == true);
    assert(sub_hidden->ref_emitter_idx == 6);
    assert(sub_folder->ref_emitter_idx == 2);

    // 2. Create effect and evaluate at frame 10 (particle 0 is at mid-life: begin=0, end=20, t=0.5).
    struct RE_plugin plugin = {0};
    struct motion mot = { .state = RE_MOTION_STATE_LOOP, .current_frame = 10.0f };
    struct RE_instance inst = {0};
    inst.plugin = &plugin;
    inst.motion = &mot;
    glm_vec3_one(inst.scale);
    inst.local_transform_needs_update = true;
    RE_instance_update_local_transform(&inst);

    struct s3de_effect *eff = s3de_effect_create(s, &dummy_archive);
    assert(eff != NULL);
    inst.s3de_effect = eff;
    s3de_effect_update(&inst);

    struct motion range = { .instance = &inst };
    s3de_calc_frame_range(s, &range);
    assert(feq(range.frame_end, 115.0f));
    struct s3de_object_state *lines = &eff->objects[9];
    assert(s->objects[9].random_seed == 574509585);
    struct s3de_effect *replay = s3de_effect_create(s, &dummy_archive);
    assert(glm_vec3_eqv(lines->particles[0].spawn_offset, replay->objects[9].particles[0].spawn_offset));
    s3de_effect_free(replay);
    const vec3 half_size = {1.5f, 2.5f, 3.0f};
    for (int axis = 0; axis < 3; axis++) {
        float lo = 0, hi = 0;
        for (int i = 0; i < 96; i++) {
            float x = lines->particles[i].spawn_offset[axis];
            assert(fabsf(x) <= half_size[axis]);
            lo = fminf(lo, x);
            hi = fmaxf(hi, x);
        }
        assert(lo < -0.8f * half_size[axis] && hi > 0.8f * half_size[axis]);
    }
    // NOLOOP stops at frame_end. No streak may survive on that frame.
    for (int i = 0; i < 96; i++) {
        float opacity;
        assert(!s3de_particle_alpha(lines, &lines->particles[i], range.frame_end, &opacity));
    }
    assert(feq(range.loop_frame_end, 60.0f));

    struct s3de_object_state *st = &eff->objects[1];
    struct s3de_particle *p0 = &st->particles[0];
    // start/end values are parsed faithfully, while x_size_interp == false keeps rendered X-scale at 0.05!
    assert(feq(p0->start_x_scale, 0.05f) && !slash->x_size_interp);
    assert(feq(p0->start_y_scale, 0.5f) && feq(p0->end_y_scale, 1.5f));
    assert(feq(p0->start_z_scale, 2.0f) && feq(p0->end_z_scale, 4.0f));

    // 3. Per-particle colors evaluated by particle age (t=0.5 -> age=10):
    //    yellow(1,1,0) -> red(1,0,0) at age 10 => (1, 0.5, 0)
    //    add(0.2,0.4,0) -> (0.8,0,0) at age 10 => (0.5, 0.2, 0)
    vec3 mul_c, add_c;
    s3de_particle_colors(slash, st, p0, 10.0f, mul_c, add_c);
    assert(feq(mul_c[0], 1.0f) && feq(mul_c[1], 0.5f) && feq(mul_c[2], 0.0f));
    assert(feq(add_c[0], 0.5f) && feq(add_c[1], 0.2f) && feq(add_c[2], 0.0f));

    // 4. Posture 6 (S3DE_POSE_EMITTER_ROT) ignores camera_rot completely and applies emitter Z=90deg,
    //    and goal_type=1 pulls particle midway toward GoalTarget (10, 0, 0) -> x ~ 5.0!
    mat3 cam_id, cam_rot;
    glm_mat3_identity(cam_id);
    mat4 cam_rot4;
    glm_rotate_y(GLM_MAT4_IDENTITY, glm_rad(45.0f), cam_rot4);
    glm_mat4_pick3(cam_rot4, cam_rot);

    mat4 m_a, m_b;
    assert(s3de_billboard_world_transform(&inst, slash, st, p0, 10.0f, cam_id, m_a));
    assert(s3de_billboard_world_transform(&inst, slash, st, p0, 10.0f, cam_rot, m_b));
    // Must be identical regardless of camera rotation!
    for (int c = 0; c < 4; c++)
        for (int r = 0; r < 4; r++)
            assert(feq(m_a[c][r], m_b[c][r]));
    // Column lengths must match exact X scale (constant 0.05 despite end=1.0!) and Y scale (midway 0.5..1.5 = 1.0)!
    float col0_len = sqrtf(m_a[0][0]*m_a[0][0] + m_a[0][1]*m_a[0][1] + m_a[0][2]*m_a[0][2]);
    float col1_len = sqrtf(m_a[1][0]*m_a[1][0] + m_a[1][1]*m_a[1][1] + m_a[1][2]*m_a[1][2]);
    assert(feq(col0_len, 0.05f));
    assert(feq(col1_len, 1.0f));
    // Goal steering at mid-life moves particle toward hidden GoalTarget at x=10 -> x=5!
    assert(feq(m_a[3][0], 5.0f));
    // Near end-of-life (frame 19, t=0.95): X scale STILL stays 0.05 while Y grows to 1.45!
    mat4 m_end;
    assert(s3de_billboard_world_transform(&inst, slash, st, p0, 19.0f, cam_id, m_end));
    float end_col0 = sqrtf(m_end[0][0]*m_end[0][0] + m_end[0][1]*m_end[0][1] + m_end[0][2]*m_end[0][2]);
    float end_col1 = sqrtf(m_end[1][0]*m_end[1][0] + m_end[1][1]*m_end[1][1] + m_end[1][2]*m_end[1][2]);
    assert(feq(end_col0, 0.05f));
    assert(feq(end_col1, 1.45f));

    // 5. Sub-emitter reachability (Codex P1): hidden standalone template AND non-self-hidden
    //    children of a referenced hidden folder MUST have initialized particles[], while
    //    self-hidden children remain NULL!
    assert(eff->objects[6].particles != NULL); // HiddenTemplate referenced by SubHiddenRef
    assert(eff->objects[3].particles != NULL); // FolderChild inside HiddenFolder referenced by SubFolderRef
    assert(eff->objects[5].particles == NULL); // SelfHiddenChild stays skipped

    // 6. s3de_mesh_world_transform with S3DE_POSE_NONE MUST apply inst->scale ONCE (NOT squared!),
    //    and preserve negative reflection scale without double-negating!
    glm_vec3_copy((vec3){ 2.0f, 2.0f, 2.0f }, inst.scale);
    RE_instance_update_local_transform(&inst);
    struct s3de_object_state *hst = &eff->objects[6];
    s3de_eval_object_state(hidden_tmpl, hst, 10.0f);
    mat4 mesh_w;
    vec3 cam_pos = { 0.0f, 0.0f, 10.0f };
    assert(s3de_mesh_world_transform(&inst, hidden_tmpl, hst, &hst->particles[0], 10.0f, cam_id, cam_pos, mesh_w));
    // particle size = 3.0, inst.scale = 2.0 -> total column norm = 6.0 (NOT 12.0!).
    assert(feq(glm_vec3_norm(mesh_w[0]), 6.0f));
    assert(feq(glm_vec3_norm(mesh_w[1]), 6.0f));
    assert(feq(glm_vec3_norm(mesh_w[2]), 6.0f));

    // Negative X reflection: column 0 must be (-6, 0, 0), NOT (+6, 0, 0)!
    glm_vec3_copy((vec3){ -2.0f, 2.0f, 2.0f }, inst.scale);
    RE_instance_update_local_transform(&inst);
    assert(s3de_mesh_world_transform(&inst, hidden_tmpl, hst, &hst->particles[0], 10.0f, cam_id, cam_pos, mesh_w));
    assert(feq(mesh_w[0][0], -6.0f) && feq(mesh_w[1][1], 6.0f) && feq(mesh_w[2][2], 6.0f));

    // Empty per-particle color lists fast path returns emitter colors verbatim.
    vec3 fm, fa;
    s3de_particle_colors(hidden_tmpl, hst, &hst->particles[0], 10.0f, fm, fa);
    assert(feq(fm[0], 1.0f) && feq(fm[1], 1.0f) && feq(fm[2], 1.0f));
    assert(feq(fa[0], 0.0f) && feq(fa[1], 0.0f) && feq(fa[2], 0.0f));

    s3de_effect_free(eff);
    s3de_free(s);
    puts("PASS_S3DE_BATTLE_AND_CAMPFIRE_FX");
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as tmpdir:
            (Path(tmpdir) / "Marker.txtex.ex").write_bytes(marker_ex)
            (Path(tmpdir) / "fx_test.3de").write_bytes(fx_ex)
            out = compile_and_run(
                harness,
                [ROOT / "src/3d/s3de.c", ROOT / "src/3d/parser.c", *LIBSYS4_CORE],
                [f"-I{ROOT / 'src/3d'}", "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-lz", "-lm"],
                [tmpdir],
            )
            self.assertEqual(out.strip(), "PASS_S3DE_BATTLE_AND_CAMPFIRE_FX")

    def test_7_parts_v2_equal_z_yx_draw_order_skill_description(self):
        """Issue #474-B: PartsEngine v2 sorts equal-Z parts by (GlobalZ, round(y), round(x))
        matching Windows CGUIController so Evenicle 2 skill descriptions (y=612) draw
        in front of the semi-opaque frame panel (y=148) created later at the same Z."""
        harness = r"""
#include <assert.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "system4.h"
#include "xsystem4.h"
#include "scene.h"
#include "parts/parts_internal.h"

struct config config = { .view_width = 1280, .view_height = 720 };

void gfx_clear(void) {}
void gfx_render_texture(Texture *t, Rectangle *r) { (void)t; (void)r; }
bool gfx_remap_texture(Texture *t) { (void)t; return false; }
void gfx_delete_texture(Texture *t) { memset(t, 0, sizeof(*t)); }
void gfx_init_texture_with_cg(Texture *t, struct cg *cg) { (void)t; (void)cg; }
void gfx_init_texture_rgb(Texture *t, int w, int h, SDL_Color c) { (void)t;(void)w;(void)h;(void)c; }
void gfx_copy(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h) { (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h; }
void gfx_set_clear_color(int r, int g, int b, int a) { (void)r;(void)g;(void)b;(void)a; }
void gfx_register_reset_callback(gfx_reset_callback cb, void *user) { (void)cb; (void)user; }
void gfx_register_post_reset_redraw(gfx_post_reset_redraw_fn fn) { (void)fn; }
void gfx_texture_set_backup_priority(struct texture *t, enum gfx_texture_backup_priority p) { (void)t; (void)p; }
const struct cg *sprite_cg_cache_load_by_id(int id, bool *owned) { (void)id; if (owned) *owned = false; return NULL; }
void cg_free(struct cg *cg) { (void)cg; }
void sprite_call_plugins(void) {}
void parts_sprite_render(struct sprite *sp) { (void)sp; }
void parts_background_render(struct sprite *sp) { (void)sp; }
bool parts_sprite_is_fullscreen_opaque(struct sprite *sp) { (void)sp; return false; }
void parts_render_pass_begin(void) {}
void parts_render_pass_end(void) {}
cJSON *cJSON_CreateArray(void) { return NULL; }
cJSON *cJSON_CreateObject(void) { return NULL; }
cJSON *cJSON_AddNumberToObject(cJSON *o, const char *n, double v) { (void)o;(void)n;(void)v; return NULL; }
cJSON *cJSON_AddBoolToObject(cJSON *o, const char *n, int v) { (void)o;(void)n;(void)v; return NULL; }
void cJSON_AddItemToArray(cJSON *a, cJSON *i) { (void)a;(void)i; }
char *cJSON_Print(const cJSON *i) { (void)i; return strdup("[]"); }
void cJSON_Delete(cJSON *i) { (void)i; }

#include "scene.c"

static int g_order[16];
static int g_order_n = 0;

static void record_render(struct sprite *sp) {
    g_order[g_order_n++] = sp->id;
}

static void assert_render_order(const int *expected, int n) {
    g_order_n = 0;
    scene_render();
    assert(g_order_n == n);
    for (int i = 0; i < n; i++)
        assert(g_order[i] == expected[i]);
}

int main(void) {
    // 1. Reproduce Evenicle 2 T_SkillSetting@Create:
    //    m_ptSetumei (id=1) created FIRST at (103, 612, z=11),
    //    m_ptFrame   (id=2) created SECOND at (27, 148, z=11).
    struct parts p_desc = {0}, p_frame = {0}, p_right = {0};
    p_desc.no = 1;
    p_desc.sp.id = 1;
    p_desc.sp.z = 0;
    p_desc.sp.z2 = 11;
    p_desc.sp.use_pos_z_tiebreak = true;
    p_desc.sp.z_sort_y = 612;
    p_desc.sp.z_sort_x = 103;
    p_desc.sp.render = record_render;
    p_desc.z_seq = 1;
    p_desc.sp.z_seq = 1;

    p_frame.no = 2;
    p_frame.sp.id = 2;
    p_frame.sp.z = 0;
    p_frame.sp.z2 = 11;
    p_frame.sp.use_pos_z_tiebreak = true;
    p_frame.sp.z_sort_y = 148;
    p_frame.sp.z_sort_x = 27;
    p_frame.sp.render = record_render;
    p_frame.z_seq = 2;
    p_frame.sp.z_seq = 2;

    // Equal Y tiebreak sorts by ascending X (x=27 < x=300).
    p_right.no = 3;
    p_right.sp.id = 3;
    p_right.sp.z = 0;
    p_right.sp.z2 = 11;
    p_right.sp.use_pos_z_tiebreak = true;
    p_right.sp.z_sort_y = 148;
    p_right.sp.z_sort_x = 300;
    p_right.sp.render = record_render;
    p_right.z_seq = 3;
    p_right.sp.z_seq = 3;

    scene_register_sprite(&p_desc.sp);
    scene_register_sprite(&p_right.sp);
    scene_register_sprite(&p_frame.sp);

    // Must draw p_frame (y=148,x=27), then p_right (y=148,x=300), then p_desc (y=612,x=103)!
    int exp1[3] = { 2, 3, 1 };
    assert_render_order(exp1, 3);

    // Verify parts_list_ensure_sorted matches scene_render order identically!
    struct parts_context ctx = {
        .list = TAILQ_HEAD_INITIALIZER(ctx.list),
        .z_dirty = true,
    };
    TAILQ_INSERT_TAIL(&ctx.list, &p_desc, parts_list_entry);
    TAILQ_INSERT_TAIL(&ctx.list, &p_right, parts_list_entry);
    TAILQ_INSERT_TAIL(&ctx.list, &p_frame, parts_list_entry);
    parts_list_ensure_sorted(&ctx);
    struct parts *cur = TAILQ_FIRST(&ctx.list);
    assert(cur == &p_frame);
    cur = TAILQ_NEXT(cur, parts_list_entry);
    assert(cur == &p_right);
    cur = TAILQ_NEXT(cur, parts_list_entry);
    assert(cur == &p_desc);

    // 2. Moving p_desc above p_frame (y=50) resorts dynamically via scene_set_sprite_z2!
    p_desc.sp.z_sort_y = 50;
    scene_set_sprite_z2(&p_desc.sp, 0, 11);
    int exp2[3] = { 1, 2, 3 };
    assert_render_order(exp2, 3);

    // 3. Moving p_frame to exact same (y=50, x=103) preserves z_seq order (1 before 2).
    p_frame.sp.z_sort_y = 50;
    p_frame.sp.z_sort_x = 103;
    scene_set_sprite_z2(&p_frame.sp, 0, 11);
    int exp3[3] = { 1, 2, 3 };
    assert_render_order(exp3, 3);

    // 3b. Even after moving p_desc past p_frame (y=300) and then back onto p_frame's exact
    //     coordinates (y=50, x=103), scene_render MUST still tie-break by z_seq (1 before 2)
    //     so scene draw order never diverges from parts_list_ensure_sorted()!
    p_desc.sp.z_sort_y = 300;
    scene_set_sprite_z2(&p_desc.sp, 0, 11);
    int exp3b[3] = { 2, 3, 1 };
    assert_render_order(exp3b, 3);
    p_desc.sp.z_sort_y = 50;
    scene_set_sprite_z2(&p_desc.sp, 0, 11);
    assert_render_order(exp3, 3);
    ctx.z_dirty = true;
    parts_list_ensure_sorted(&ctx);
    assert(TAILQ_FIRST(&ctx.list) == &p_desc);
    assert(TAILQ_NEXT(TAILQ_FIRST(&ctx.list), parts_list_entry) == &p_frame);

    scene_unregister_sprite(&p_desc.sp);
    scene_unregister_sprite(&p_frame.sp);
    scene_unregister_sprite(&p_right.sp);

    // 4. Legacy SACT2 / PartsEngine v1 sprites (use_pos_z_tiebreak == false) keep creation/SetZ order.
    struct sprite s1 = { .id = 10, .z = 5, .z2 = 0, .use_pos_z_tiebreak = false, .z_sort_y = 600, .render = record_render };
    struct sprite s2 = { .id = 20, .z = 5, .z2 = 0, .use_pos_z_tiebreak = false, .z_sort_y = 100, .render = record_render };
    scene_register_sprite(&s1);
    scene_register_sprite(&s2);
    int exp4[2] = { 10, 20 };
    assert_render_order(exp4, 2);
    scene_set_sprite_z(&s1, 5);
    int exp5[2] = { 20, 10 };
    assert_render_order(exp5, 2);
    scene_unregister_sprite(&s1);
    scene_unregister_sprite(&s2);

    puts("PASS_PARTS_V2_EQUAL_Z_YX");
    return 0;
}
"""
        out = compile_and_run(
            harness,
            LIBSYS4_CORE,
            ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-lm"],
        )
        self.assertEqual(out.strip(), "PASS_PARTS_V2_EQUAL_Z_YX")

    def test_8_s3de_polygon_emitter_ignores_emitter_blend_type(self):
        """Issue #474-A: SealEngine 2 polygon emitters (kind=1) must ignore emitter
        blend_type (default 1 = additive, used only for billboards) and use each
        mesh's own material/MESH_BLEND_ADDITIVE flag so Event (!) and Chest markers
        render opaque solid bodies with additive glow overlays."""
        src = (ROOT / "src/3d/renderer.c").read_text(encoding="utf-8")
        # render_s3de_polygon_particles must not OR obj->blend_type into mesh is_additive.
        fn_poly = _extract_fn_by_sig(
            "src/3d/renderer.c",
            "static void render_s3de_polygon_particles(",
        )
        self.assertNotIn("obj->blend_type", fn_poly)
        self.assertIn("bool is_additive = (mesh->flags & MESH_BLEND_ADDITIVE) != 0;", fn_poly)
        self.assertIn("can_mesh_use_no_discard(", fn_poly)
        self.assertIn("is_nolighting(inst->plugin, mesh)", fn_poly)
        self.assertIn("material->alpha_map", fn_poly)

        # Skip the forward declaration of render_s3de_object_at to inspect its body.
        def_sig = "static void render_s3de_object_at("
        def_pos = src.index(def_sig, src.index("static void render_s3de_folder_children("))
        brace = src.index("{", def_pos)
        depth = 0
        fn_obj = ""
        for idx in range(brace, len(src)):
            if src[idx] == "{":
                depth += 1
            elif src[idx] == "}":
                depth -= 1
                if depth == 0:
                    fn_obj = src[def_pos:idx + 1]
                    break
        poly_case = fn_obj[fn_obj.index("case S3DE_OBJ_POLYGON:"):fn_obj.index("case S3DE_OBJ_SUB_EMITTER:")]
        self.assertNotIn("blend_type", poly_case)

    def test_9_message_window_wrap_explicitly_set_xpe_v42(self):
        """XPE v42 persists wrap_explicitly_set independently of enable_word_wrap so an explicit
        SetEnableMessageWindowTextWrapping(true) survives save/load and v41 saves stay compatible."""
        save_fn = _extract_fn_by_sig("src/parts/save.c", "static void save_message_window(")
        load_fn = _extract_fn_by_sig("src/parts/save.c", "static void load_message_window(")
        save_src = (ROOT / "src/parts/save.c").read_text(encoding="utf-8")
        self.assertIn("#define CURRENT_SAVE_VERSION 43", save_src)

        harness = (
            r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "system4.h"
#include "system4/string.h"
#include "parts/parts_internal.h"
#include "vm/page.h"
#include "iarray.h"

struct numeral_font_map { int source; int target; };
static int g_rebuild_calls = 0;
static bool g_rebuild_seen_wrap = false;
static bool g_rebuild_seen_explicit = false;

void parts_state_reset(struct parts_state *s, enum parts_type type) { memset(s, 0, sizeof(*s)); s->type = type; }
void parts_message_window_rebuild_text(struct parts *parts) {
    g_rebuild_calls++;
    g_rebuild_seen_wrap = parts->message_box->enable_word_wrap;
    g_rebuild_seen_explicit = parts->message_box->wrap_explicitly_set;
}
static void save_parts_state(struct iarray_writer *w, struct parts *p, struct parts_state *s) { (void)p;(void)s; iarray_write(w, 0); }
static void load_parts_state(struct iarray_reader *r, struct parts *p, struct parts_state *s, int v, const struct numeral_font_map *f) { (void)p;(void)s;(void)v;(void)f; (void)iarray_read(r); }
struct page *alloc_array(int rank, union vm_value *dims, enum ain_data_type dt, int st, bool init) {
    (void)rank; (void)dt; (void)st; (void)init;
    struct page *p = calloc(1, sizeof(*p) + (size_t)dims[0].i * sizeof(union vm_value));
    p->type = ARRAY_PAGE;
    p->nr_vars = dims[0].i;
    return p;
}
"""
            + save_fn
            + "\n"
            + load_fn
            + r"""
static struct parts_message_window make_mw(bool wrap, bool explicit_flag) {
    struct parts_message_window mw = {0};
    mw.cg_name = make_string("", 0);
    mw.flat_name = make_string("", 0);
    mw.text = make_string("Hello world", 11);
    mw.function = make_string("", 0);
    mw.key_cg_name = make_string("", 0);
    mw.key_flat_name = make_string("", 0);
    mw.enable_word_wrap = wrap;
    mw.wrap_explicitly_set = explicit_flag;
    return mw;
}

int main(void) {
    // 1. v42 preserves (enable_word_wrap=true, wrap_explicitly_set=true)
    struct parts p_src = {0}, p_dst = {0};
    struct parts_message_window mw1 = make_mw(true, true);
    struct iarray_writer w1;
    iarray_init_writer(&w1, "XPE");
    save_message_window(&w1, &p_src, &mw1);
    struct page *pg1 = iarray_to_page(&w1);
    iarray_free_writer(&w1);

    struct iarray_reader r1;
    assert(iarray_init_reader(&r1, pg1, "XPE"));
    g_rebuild_calls = 0;
    load_message_window(&r1, &p_dst, 42, NULL);
    assert(!r1.error && iarray_end(&r1));
    assert(p_dst.message_box->enable_word_wrap == true);
    assert(p_dst.message_box->wrap_explicitly_set == true);
    assert(g_rebuild_calls == 1 && g_rebuild_seen_wrap && g_rebuild_seen_explicit);

    // 2. v42 preserves (enable_word_wrap=true, wrap_explicitly_set=false)
    struct parts p_dst2 = {0};
    struct parts_message_window mw2 = make_mw(true, false);
    struct iarray_writer w2;
    iarray_init_writer(&w2, "XPE");
    save_message_window(&w2, &p_src, &mw2);
    struct page *pg2 = iarray_to_page(&w2);
    iarray_free_writer(&w2);

    struct iarray_reader r2;
    assert(iarray_init_reader(&r2, pg2, "XPE"));
    load_message_window(&r2, &p_dst2, 42, NULL);
    assert(!r2.error && iarray_end(&r2));
    assert(p_dst2.message_box->enable_word_wrap == true);
    assert(p_dst2.message_box->wrap_explicitly_set == false);

    // 3. v41 save stream (without wrap_explicitly_set slot) still loads cleanly
    struct parts p_dst3 = {0};
    struct page *pg_v41 = calloc(1, sizeof(*pg_v41) + (size_t)(pg1->nr_vars - 1) * sizeof(union vm_value));
    pg_v41->type = ARRAY_PAGE;
    pg_v41->nr_vars = pg1->nr_vars - 1;
    // Drop the second-to-last slot (wrap_explicitly_set, immediately before key_wait=0).
    for (int i = 0; i < pg1->nr_vars - 2; i++) pg_v41->values[i] = pg1->values[i];
    pg_v41->values[pg1->nr_vars - 2] = pg1->values[pg1->nr_vars - 1];
    struct iarray_reader r3;
    assert(iarray_init_reader(&r3, pg_v41, "XPE"));
    load_message_window(&r3, &p_dst3, 41, NULL);
    assert(!r3.error && iarray_end(&r3));
    assert(p_dst3.message_box->enable_word_wrap == true);
    assert(p_dst3.message_box->wrap_explicitly_set == false);

    puts("PASS_MW_WRAP_EXPLICIT_V42");
    return 0;
}
"""
        )
        out = compile_and_run(
            harness,
            [ROOT / "src/hll/iarray.c", *LIBSYS4_CORE],
            [f"-I{ROOT / 'src/hll'}", "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-lm"],
        )
        self.assertEqual(out.strip(), "PASS_MW_WRAP_EXPLICIT_V42")


if __name__ == "__main__":
    unittest.main()
