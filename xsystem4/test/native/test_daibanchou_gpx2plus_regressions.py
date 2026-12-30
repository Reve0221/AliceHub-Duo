#!/usr/bin/env python3
"""Native C regression tests for Issue #482 (Daibanchou ENG Gpx2Plus AMap text clamping)."""

import os
import pathlib
import subprocess
import tempfile
import unittest

XSYS4_ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC_DIR = XSYS4_ROOT / "src"
INC_DIR = XSYS4_ROOT / "include"
LIBSYS4_INC = XSYS4_ROOT / "subprojects" / "libsys4" / "include"


def find_libsys4_archive():
    candidates = [
        XSYS4_ROOT / "build" / "subprojects" / "libsys4" / "libsys4.a",
        XSYS4_ROOT / "build-linux" / "subprojects" / "libsys4" / "libsys4.a",
    ]
    for p in candidates:
        if p.exists():
            return p
    return None


class TestDaibanchouGpx2PlusRegressions(unittest.TestCase):
    def test_copy_stretch_reduce_amap_extent_clamping(self):
        harness = r'''
#include <assert.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "system4.h"
#include "system4/cg.h"
#include "system4/string.h"
#include "system4/utfsjis.h"
#include "gfx/gfx.h"
#include "gfx/font.h"
#include "xsystem4.h"

struct config config = {
    .view_width = 800,
    .view_height = 600,
    .text_x_scale = 1.0f,
};
bool game_daibanchou_en = false;
bool sys4_text_is_gbk = false;
struct string EMPTY_STRING = { .size = 0, .ref = 1, .text = "" };

void *_xmalloc(size_t n, const char *fn) { (void)fn; void *p = malloc(n ? n : 1); assert(p); return p; }
void *_xcalloc(size_t n, size_t s, const char *fn) { (void)fn; void *p = calloc(n ? n : 1, s ? s : 1); assert(p); return p; }
void *_xrealloc(void *ptr, size_t n, const char *fn) { (void)fn; void *p = realloc(ptr, n ? n : 1); assert(p); return p; }
void sys_warning(const char *fmt, ...) { (void)fmt; }
_Noreturn void _vm_error(const char *fmt, ...) { (void)fmt; abort(); }
char *sjis2utf(const char *str, size_t len) { (void)len; return strdup(str ? str : ""); }
const char *display_utf0(const char *str) { return str ? str : ""; }

static Texture g_main = { .handle = 1, .w = 800, .h = 600 };
static int g_font_size = 16;
static int g_font_space = 0;
static int g_last_sw = -1;
static int g_last_dw = -1;
static int g_last_sx = -1;
static int g_last_dx = -1;
static int g_fill_amap_count = 0;
static int g_last_fill_x = -1;
static int g_last_fill_y = -1;
static int g_last_fill_w = -1;
static int g_last_fill_h = -1;
static int g_last_fill_a = -1;
static Texture *g_last_fill_dst = NULL;
static int g_op_seq = 0;
static int g_last_copy_seq = 0;
static int g_last_fill_seq = 0;

int gfx_init(void) { return 0; }
void gfx_font_init(void) {}
void audio_init(void) {}
Texture *gfx_main_surface(void) { return &g_main; }
void gfx_clear(void) {}
void gfx_swap(void) {}
void gfx_render_texture(Texture *t, Rectangle *r) { (void)t; (void)r; }
void gfx_init_texture_rgba(Texture *t, int w, int h, SDL_Color c) { (void)c; t->handle = 1; t->w = w; t->h = h; }
void gfx_init_texture_with_cg(Texture *t, struct cg *cg) { (void)cg; t->handle = 1; }
void gfx_delete_texture(Texture *t) { memset(t, 0, sizeof(*t)); }
SDL_Color gfx_get_pixel(Texture *t, int x, int y) { (void)t; (void)x; (void)y; return (SDL_Color){0}; }
void gfx_copy(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h) { (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h; }
void gfx_copy_bright(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h, int r) { (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h;(void)r; }
void gfx_copy_amap(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h) { (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h; }
void gfx_copy_sprite(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h, SDL_Color c) { (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h;(void)c; }
void gfx_blend(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h, int a) { (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h;(void)a; }
void gfx_blend_amap(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h) { (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h; }
void gfx_blend_amap_alpha(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h, int a) { (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h;(void)a; }
void gfx_fill(Texture *d, int x, int y, int w, int h, int r, int g, int b) { (void)d;(void)x;(void)y;(void)w;(void)h;(void)r;(void)g;(void)b; }
void gfx_fill_alpha_color(Texture *d, int x, int y, int w, int h, int r, int g, int b, int a) { (void)d;(void)x;(void)y;(void)w;(void)h;(void)r;(void)g;(void)b;(void)a; }
void gfx_fill_amap(Texture *d, int x, int y, int w, int h, int a) {
    g_fill_amap_count++;
    g_last_fill_dst = d;
    g_last_fill_x = x;
    g_last_fill_y = y;
    g_last_fill_w = w;
    g_last_fill_h = h;
    g_last_fill_a = a;
    g_last_fill_seq = ++g_op_seq;
}
void gfx_copy_stretch(Texture *d, int dx, int dy, int dw, int dh, Texture *s, int sx, int sy, int sw, int sh) { (void)d;(void)dx;(void)dy;(void)dw;(void)dh;(void)s;(void)sx;(void)sy;(void)sw;(void)sh; }
void gfx_copy_stretch_blend_amap(Texture *d, int dx, int dy, int dw, int dh, Texture *s, int sx, int sy, int sw, int sh) { (void)d;(void)dx;(void)dy;(void)dw;(void)dh;(void)s;(void)sx;(void)sy;(void)sw;(void)sh; }
void gfx_copy_stretch_amap(Texture *d, int dx, int dy, int dw, int dh, Texture *s, int sx, int sy, int sw, int sh) {
    (void)d; (void)dy; (void)dh; (void)s; (void)sy; (void)sh;
    g_last_dx = dx;
    g_last_sx = sx;
    g_last_sw = sw;
    g_last_dw = dw;
    g_last_copy_seq = ++g_op_seq;
}
void gfx_copy_reverse_LR(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h) { (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h; }
void gfx_copy_reverse_UD(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h) { (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h; }
void gfx_copy_reverse_amap_LR(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h) { (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h; }
void gfx_draw_text_to_pmap(Texture *d, int x, int y, char *m) { (void)d;(void)x;(void)y;(void)m; }
void gfx_draw_text_to_amap(Texture *d, int x, int y, char *m) { (void)d;(void)x;(void)y;(void)m; }
bool gfx_set_font_size(unsigned int s) { g_font_size = (int)s; return true; }
int gfx_get_font_size(void) { return g_font_size; }
bool gfx_set_font_face(enum font_face f) { (void)f; return true; }
bool gfx_set_font_weight(int w) { (void)w; return true; }
int gfx_get_font_weight(void) { return FW_NORMAL; }
bool gfx_set_font_underline(bool u) { (void)u; return true; }
bool gfx_get_font_underline(void) { return false; }
bool gfx_set_font_strikeout(bool s) { (void)s; return true; }
bool gfx_get_font_strikeout(void) { return false; }
bool gfx_set_font_space(int s) { g_font_space = s; return true; }
int gfx_get_font_space(void) { return g_font_space; }
bool gfx_set_font_color(SDL_Color c) { (void)c; return true; }
SDL_Color gfx_get_font_color(void) { return (SDL_Color){255, 255, 255, 255}; }
int gfx_get_modifier_font_scale(void) { return 100; }
int gfx_get_letter_spacing_pct(void) { return 100; }
int gfx_get_line_spacing_pct(void) { return 100; }
float gfx_scale_line_pitch(float p) { return p; }
int gfx_overflow_guard_enabled(void) { return 1; }
struct cg *asset_cg_load(int n) { (void)n; return NULL; }
void cg_free(struct cg *cg) { (void)cg; }
void effect_update_texture(int t, Texture *d, Texture *o, Texture *n, float r) { (void)t;(void)d;(void)o;(void)n;(void)r; }
void handle_events(void) {}
int vm_time(void) { return 0; }
void vm_sleep(int ms) { (void)ms; }

#include "hll/hll.h"
#undef HLL_LIBRARY
#define HLL_LIBRARY(name, ...) static int __attribute__((unused)) _dummy_lib_##name = 0

#include "hll/Gpx2Plus.c"

static struct string *mkstr(const char *s) {
    size_t n = strlen(s);
    struct string *st = xmalloc(sizeof(struct string) + n + 1);
    st->size = (int)n;
    st->ref = 1;
    memcpy(st->text, s, n + 1);
    return st;
}

int main(void) {
    Gpx2Plus_Init(NULL, NULL);
    int dst = Gpx2Plus_Create(400, 100, 32);
    int src = Gpx2Plus_Create(400, 100, 32);
    game_daibanchou_en = true;

    // 1. Building icon header: passes true 1x ASCII width (14 chars * 6px = 84px).
    // Must NOT be halved to 42px (which truncated "Nurse's Office" to "Nurse's").
    Gpx2Plus_SetFontSize(12);
    Gpx2Plus_SetFontSpace(0);
    Gpx2Plus_FillAMap(src, 0, 0, 400, 100, 0);
    struct string *s_nurse = mkstr("Nurse's Office");
    Gpx2Plus_DrawTextToAMap(src, 0, 0, s_nurse);
    Gpx2Plus_CopyStretchReduceAMap(dst, 0, 0, 56, 12, src, 0, 0, 84, 12);
    assert(g_last_sw == 84);
    free(s_nurse);

    // 2. DrawMenuItem long name: passes 2x full-width estimate (20 chars * 18px = 360px)
    // while actual rendered ASCII width is 20 * 9 = 180px (> dWidth = 140px).
    // Must clamp trailing blank space to 180px so text reduces cleanly without half-width squish.
    Gpx2Plus_SetFontSize(18);
    Gpx2Plus_FillAMap(src, 0, 0, 400, 100, 0);
    struct string *s_long = mkstr("Student Council Room");
    Gpx2Plus_DrawTextToAMap(src, 0, 0, s_long);
    Gpx2Plus_CopyStretchReduceAMap(dst, 0, 0, 140, 18, src, 0, 0, 360, 18);
    assert(g_last_sw == 180);
    free(s_long);

    // 3. DrawMenuItem medium name: actual rendered width 108px < dWidth 140px < sWidth 216px.
    // Must copy only the painted 108px at 1:1 and clear trailing [108..140) AMap to 0 so
    // unpainted alpha=255 pixels never become a solid black bar (Issue #482).
    Gpx2Plus_FillAMap(src, 0, 0, 400, 100, 0);
    struct string *s_med = mkstr("1F Classroom");
    Gpx2Plus_DrawTextToAMap(src, 0, 0, s_med);
    g_fill_amap_count = 0;
    Gpx2Plus_CopyStretchReduceAMap(dst, 10, 20, 140, 18, src, 0, 0, 216, 18);
    assert(g_last_sw == 108);
    assert(g_last_dx == 10);
    assert(g_last_dw == 108);
    assert(g_fill_amap_count == 1);
    assert(g_last_fill_x == 118 && g_last_fill_y == 20);
    assert(g_last_fill_w == 32 && g_last_fill_h == 18 && g_last_fill_a == 0);
    assert(g_last_copy_seq < g_last_fill_seq);
    free(s_med);

    // 3b. Fresh surface without FillAMap(0) (even after Fill sets RGB color):
    // first DrawTextToAMap clears uninitialized alpha=255 AMap to 0 in Daibanchou EN,
    // while a second DrawTextToAMap (e.g. drop shadow) preserves the first draw.
    int fresh = Gpx2Plus_Create(200, 24, 32);
    Gpx2Plus_Fill(fresh, 0, 0, 200, 24, 0, 0, 0);
    struct string *s_occult = mkstr("Occult Club"); // 11 * 9 = 99
    g_fill_amap_count = 0;
    Gpx2Plus_DrawTextToAMap(fresh, 1, 1, s_occult);
    assert(g_fill_amap_count == 1);
    assert(g_last_fill_x == 0 && g_last_fill_y == 0 && g_last_fill_w == 200 && g_last_fill_h == 24 && g_last_fill_a == 0);
    g_fill_amap_count = 0;
    Gpx2Plus_DrawTextToAMap(fresh, 0, 0, s_occult);
    assert(g_fill_amap_count == 0);
    // Vertical 2:1 reduce (sHeight=36 -> dHeight=18) scales copy_dw proportionally: round(100 * 18 / 36) = 50.
    Gpx2Plus_CopyStretchReduceAMap(dst, 5, 6, 140, 18, fresh, 0, 0, 200, 36);
    assert(g_last_sw == 100);
    assert(g_last_dw == 50);
    assert(g_fill_amap_count == 1);
    assert(g_last_fill_x == 55 && g_last_fill_y == 6 && g_last_fill_w == 90 && g_last_fill_h == 18 && g_last_fill_a == 0);
    Gpx2Plus_Free(fresh);
    free(s_occult);

    // 4. Non-text AMap blit (after FillAMap clears text flag): sWidth must stay untouched.
    Gpx2Plus_FillAMap(src, 0, 0, 400, 100, 255);
    g_fill_amap_count = 0;
    Gpx2Plus_CopyStretchReduceAMap(dst, 0, 0, 100, 18, src, 0, 0, 240, 18);
    assert(g_last_sw == 240);
    assert(g_last_dw == 100);
    assert(g_fill_amap_count == 0);

    // 5. Non-Daibanchou game: never clamp or auto-clear fresh AMap even when AMap contains text.
    game_daibanchou_en = false;
    int other_fresh = Gpx2Plus_Create(200, 24, 32);
    struct string *s_other = mkstr("Occult Club");
    g_fill_amap_count = 0;
    Gpx2Plus_DrawTextToAMap(other_fresh, 0, 0, s_other);
    assert(g_fill_amap_count == 0);
    Gpx2Plus_CopyStretchReduceAMap(dst, 0, 0, 140, 18, other_fresh, 0, 0, 198, 18);
    assert(g_last_sw == 198);
    assert(g_last_dw == 140);
    assert(g_fill_amap_count == 0);
    Gpx2Plus_Free(other_fresh);
    free(s_other);

    // 6. Drop-shadow / multi-draw on same surface tracks max extent & self-copy reads before clear.
    game_daibanchou_en = true;
    Gpx2Plus_FillAMap(src, 0, 0, 400, 100, 0);
    struct string *s_club = mkstr("Occult Club"); // 11 * 9 = 99
    Gpx2Plus_DrawTextToAMap(src, 1, 1, s_club);   // max_x = 100
    Gpx2Plus_DrawTextToAMap(src, 0, 0, s_club);   // max_x stays 100
    g_fill_amap_count = 0;
    Gpx2Plus_CopyStretchReduceAMap(src, 0, 0, 140, 18, src, 0, 0, 198, 18);
    assert(g_last_sw == 100);
    assert(g_last_dw == 100);
    assert(g_fill_amap_count == 1);
    assert(g_last_fill_x == 100 && g_last_fill_w == 40 && g_last_fill_a == 0);
    assert(g_last_copy_seq < g_last_fill_seq);
    // After self-copy into src, src's text extent is cleared.
    g_fill_amap_count = 0;
    Gpx2Plus_CopyStretchReduceAMap(dst, 0, 0, 60, 18, src, 0, 0, 180, 18);
    assert(g_last_sw == 180);
    assert(g_last_dw == 60);
    assert(g_fill_amap_count == 0);
    free(s_club);

    // 7. Odd font size (19px): half-width advance is 9.5px (not floored to 9px),
    //    so 20 ASCII chars measure 190px instead of truncating to 180px.
    Gpx2Plus_SetFontSize(19);
    Gpx2Plus_SetFontSpace(0);
    Gpx2Plus_FillAMap(src, 0, 0, 400, 100, 0);
    struct string *s_odd = mkstr("Student Council Room"); // 20 * 9.5 = 190
    Gpx2Plus_DrawTextToAMap(src, 0, 0, s_odd);
    g_fill_amap_count = 0;
    Gpx2Plus_CopyStretchReduceAMap(dst, 0, 0, 140, 19, src, 0, 0, 380, 19);
    assert(g_last_sw == 190);
    assert(g_last_dw == 140);
    assert(g_fill_amap_count == 0);
    free(s_odd);

    Gpx2Plus_ModuleFini();
    printf("PASS\n");
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmpdir:
            src = pathlib.Path(tmpdir) / "test_gpx2plus.c"
            exe = pathlib.Path(tmpdir) / "test_gpx2plus"
            src.write_text(harness, encoding="utf-8")
            sdl_cflags = subprocess.check_output(["pkg-config", "--cflags", "sdl2"], text=True).split()
            cmd = [
                os.environ.get("CC", "cc"),
                "-std=gnu11", "-O2", "-Wall", "-Wextra",
                "-Wno-unused-function", "-Wno-unused-parameter",
                f"-I{INC_DIR}", f"-I{SRC_DIR}", f"-I{LIBSYS4_INC}",
                *sdl_cflags,
                str(src), "-lm", "-o", str(exe),
            ]
            subprocess.check_call(cmd)
            out = subprocess.check_output([str(exe)], text=True)
            self.assertIn("PASS", out)


if __name__ == "__main__":
    unittest.main()
