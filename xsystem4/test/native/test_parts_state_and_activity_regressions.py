#!/usr/bin/env python3
"""Host C regression tests for PartsEngine state preservation (#483 Part B)
and PACT activity committed_matrix deferral (#487).

Covers:
1. Issue #483 Part B (Beat Angel Escalayer Reboot ENG):
   - parts_update_mouse() preserves script-driven PE_SetInputState() states
     (e.g. battle skill indicator LEDs set to PARTS_STATE_CLICKED while
     parts_began_click == false) when parts hide via alpha=0, show=false, or
     become inactive due to a controller switch.
   - Hovered, click-down, or dragged parts STILL reset to PARTS_STATE_DEFAULT
     when hidden or switched to an inactive controller (preserving Dohna Dohna #198).
2. Issue #487 (Beat Valkyrie Ixseal ENG):
   - Both EXTF .pact (PE_ReadActivityFile) and zlib-compressed binary PACT
     (load_binary_pact -> parse_binary_pact_stream_impl) reset newly loaded
     activity parts' committed_matrix back to Identity after the internal
     layout PE_UpdateComponent(0) pass and mark parts_current->pending_v2_update.
   - Immediately after PE_ReadActivityFile (before script PartsEngine.UpdateMatrix()),
     C_FULL_LENGTH@Create queries PE_GetPartsUpperLeftPosX/Y() and gets (-640, -740),
     placing all 3 battle enemies on screen at (640/150/1130, 740) rather than Y=1480.
   - On the very next PE_UpdateComponent(0), even completely untouched activity parts
     receive their true hierarchical committed_matrix and pending_v2_update clears.
"""

import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

LIBSYS4_SRCS = [
    ROOT / "subprojects/libsys4/src/buffer.c",
    ROOT / "subprojects/libsys4/src/ex.c",
    ROOT / "subprojects/libsys4/src/file.c",
    ROOT / "subprojects/libsys4/src/hashtable.c",
    ROOT / "subprojects/libsys4/src/string.c",
    ROOT / "subprojects/libsys4/src/system.c",
    ROOT / "subprojects/libsys4/src/utfsjis.c",
    ROOT / "subprojects/libsys4/src/zlib.c",
]


def _ex_encode_tables() -> bytes:
    inv = [0] * 256
    for i in range(256):
        t = i
        bc = bin(i).count("1")
        if bc % 2 == 0:
            t = ((t << (8 - bc)) | (t >> bc)) & 0xFF
        else:
            t = ((t >> (8 - bc)) | (t << bc)) & 0xFF
        inv[t] = i
    return bytes(inv)


_EX_ENC = _ex_encode_tables()


def _sjis(text: str) -> bytes:
    return text.encode("cp932")


def _ex_pstr(b: bytes) -> bytes:
    return struct.pack("<i", len(b)) + b


def _ex_leaf(name: bytes, val_type: int, payload: bytes) -> bytes:
    body = _ex_pstr(name) + payload
    return (
        _ex_pstr(name)
        + struct.pack("<II", 1, val_type)
        + struct.pack("<I", len(body))
        + body
        + struct.pack("<I", 0)
    )


def _ex_tree(name: bytes, children: list[bytes]) -> bytes:
    out = bytearray(_ex_pstr(name) + struct.pack("<II", 0, len(children)))
    for c in children:
        out.extend(c)
    return bytes(out)


def _ex_list(items: list[tuple[int, bytes]]) -> bytes:
    out = bytearray(struct.pack("<I", len(items)))
    for val_type, payload in items:
        out.extend(struct.pack("<II", val_type, len(payload)))
        out.extend(payload)
    return bytes(out)


def _ex_block(name: bytes, val_type: int, payload: bytes) -> bytes:
    body = _ex_pstr(name) + payload
    return struct.pack("<II", val_type, len(body)) + body


def build_extf(blocks: list[bytes]) -> bytes:
    raw = b"".join(blocks)
    comp = zlib.compress(raw)
    enc = bytes(_EX_ENC[b] for b in comp)
    return (
        b"HEAD\x00\x00\x00\x00"
        b"EXTF\x00\x00\x00\x00"
        + struct.pack("<I", len(blocks))
        + b"DATA"
        + struct.pack("<II", len(comp), len(raw))
        + enc
    )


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
    run_args: list[str] | None = None,
    sanitize: bool = False,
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
            "-std=gnu11",
            "-O1" if sanitize else "-O2",
            "-g",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wno-unused-parameter",
            "-Wno-unused-function",
            "-Wno-sign-compare",
            "-Wno-type-limits",
            "-Wno-unused-but-set-variable",
            "-Wno-missing-field-initializers",
            "-D_DEFAULT_SOURCE",
            "-DUSE_GLES",
            f"-I{ROOT / 'include'}",
            f"-I{ROOT / 'src'}",
            f"-I{ROOT / 'src' / 'hll'}",
            f"-I{ROOT / 'src' / 'parts'}",
            f"-I{ROOT / 'subprojects' / 'libsys4' / 'include'}",
            *pkg_flags("sdl2", "--cflags"),
            *(["-fsanitize=address,undefined"] if sanitize else []),
            str(src_path),
            *[str(p) for p in extra_sources],
            *(extra_flags or []),
            "-o",
            str(bin_path),
        ]
        res_c = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if res_c.returncode != 0:
            raise AssertionError(f"Compile failed ({res_c.returncode}):\n{res_c.stderr}")
        env = os.environ.copy()
        if sanitize:
            env["ASAN_OPTIONS"] = "halt_on_error=1:abort_on_error=1:detect_leaks=0"
            env["UBSAN_OPTIONS"] = "halt_on_error=1:abort_on_error=1"
        res_r = subprocess.run(
            [str(bin_path), *(run_args or [])],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        if res_r.returncode != 0:
            raise AssertionError(
                f"Run failed ({res_r.returncode}):\nstdout:\n{res_r.stdout}\nstderr:\n{res_r.stderr}"
            )
        return res_r.stdout


class PartsStateAndActivityRegressionTests(unittest.TestCase):
    def test_issue483b_script_state_preserved_when_hidden_or_controller_inactive(self):
        fn_update_mouse = extract_function("src/parts/input.c", "parts_update_mouse")
        harness = (
            r"""
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef struct { int x, y; } Point;
typedef struct { float x, y; } SDL_FPoint;
struct ain { int version; };
static struct ain g_ain = { .version = 6 };
static struct ain *ain = &g_ain;

enum { VK_LBUTTON = 1 };
enum {
    PARTS_STATE_DEFAULT = 0,
    PARTS_STATE_HOVERED = 1,
    PARTS_STATE_CLICKED = 2,
};
enum {
    PARTS_MSG_MOUSE_ENTER = 1,
    PARTS_MSG_MOUSE_ON = 2,
    PARTS_MSG_MOUSE_LEAVE = 3,
    PARTS_MSG_MOUSE_MOVE = 4,
    PARTS_MSG_MOUSE_CLICK = 5,
    PARTS_MSG_MOUSE_WHEEL = 6,
    PARTS_MSG_KEY_TRIGGER = 7,
    PARTS_MSG_KEY_DOWN = 8,
    PARTS_MSG_KEY_PRESS = 9,
    PARTS_MSG_KEY_UP = 10,
};

struct parts_widget { bool enabled; bool checked; };
struct parts_scrollbar { int pressed; };
struct parts {
    int no;
    int controller_no;
    int delegate_index;
    int linked_from;
    int component_type;
    bool enable_input;
    bool show;
    int alpha;
    bool is_hovered;
    int hover_time;
    bool clickable;
    bool pass_cursor;
    bool wheelable;
    int state;
    struct { SDL_FPoint pos; } local;
    struct parts_widget *widget;
    struct parts_scrollbar *scrollbar;
};

static struct { int active; } ctrl_stack = { .active = 1 };
static bool parts_v2 = true;
static bool parts_began_click = false;
static bool game_dohnadohna = false;
static bool game_rance10 = false;
static bool prev_clicking = false;
static int click_down_parts = 0;
static int click_down_repeat_ms = 0;
static bool click_down_repeating = false;
static int clicked_parts = 0;
static bool click_fired_this_frame = false;
static bool parts_hold_active = false;
static Point parts_prev_pos = {0, 0};
static struct parts *drag_parts = NULL;
static bool is_dragging = false;
static SDL_FPoint drag_initial_pos = {0, 0};
static Point drag_start_cursor = {0, 0};
static int g_leave_msgs = 0;

static bool parts_is_visible(struct parts *p) { return p->show && p->alpha > 0; }
static struct parts *parts_try_get(int no) { (void)no; return NULL; }
static void parts_dirty(struct parts *p) { (void)p; }
static void parts_engine_dirty(void) {}
static bool parts_needs_mouse_hittest(struct parts *p) { (void)p; return true; }
static bool parts_hittest(struct parts *p, int st, Point pos) { (void)p; (void)st; (void)pos; return false; }
static void parts_play_sound(struct parts *p, int st) { (void)p; (void)st; }
static void PE_SetFocus(int no) { (void)no; }
static void parts_widget_check(struct parts *p, bool v) { if (p->widget) p->widget->checked = v; }
static void parts_scrollbar_input(struct parts *p, Point pos, bool hov, bool clk, bool edge, int dt, int wh) {
    (void)p; (void)pos; (void)hov; (void)clk; (void)edge; (void)dt; (void)wh;
}
static void parts_msg_push(struct parts *p, int type, const char *fmt, ...) {
    (void)p; (void)fmt;
    if (type == PARTS_MSG_MOUSE_LEAVE)
        g_leave_msgs++;
}
static void parts_set_state(struct parts *p, int st) { p->state = st; }
static void parts_input_reset_part(struct parts *p) {
    if (click_down_parts == p->no)
        click_down_parts = 0;
    if (drag_parts == p) {
        drag_parts = NULL;
        is_dragging = false;
    }
}
"""
            + fn_update_mouse
            + r"""
int main(void) {
    bool hover_consumed = false, click_consumed = false;

    // 1. EscalayerReboot battle skill cost LED: script sets PARTS_STATE_CLICKED (state 3 -> enum 2)
    //    without PE_BeginInput (parts_began_click == false), then CloseSwitch fades alpha to 0.
    struct parts led = {
        .no = 101,
        .controller_no = 1,
        .delegate_index = -1,
        .linked_from = -1,
        .enable_input = true,
        .show = true,
        .alpha = 0, // faded out by CloseSwitch(300)
        .is_hovered = false,
        .state = PARTS_STATE_CLICKED,
    };
    parts_update_mouse(&led, (Point){10, 10}, false, 16, 0, 0, &hover_consumed, &click_consumed);
    assert(led.state == PARTS_STATE_CLICKED);

    // 2. Close() hides LED via Show(false) -> script-driven state must survive.
    led.alpha = 255;
    led.show = false;
    parts_update_mouse(&led, (Point){10, 10}, false, 16, 0, 0, &hover_consumed, &click_consumed);
    assert(led.state == PARTS_STATE_CLICKED);

    // 3. Inactive controller (modal/overlay pushed) -> unhovered script-driven state must survive.
    led.show = true;
    ctrl_stack.active = 2;
    parts_update_mouse(&led, (Point){10, 10}, false, 16, 0, 0, &hover_consumed, &click_consumed);
    assert(led.state == PARTS_STATE_CLICKED);
    ctrl_stack.active = 1;

    // 4. Dohna Dohna #198 preserved: hovered button hidden or controller-deactivated MUST reset to DEFAULT.
    parts_began_click = true;
    struct parts hovered_btn = {
        .no = 202,
        .controller_no = 1,
        .delegate_index = -1,
        .linked_from = -1,
        .enable_input = true,
        .show = false,
        .alpha = 255,
        .is_hovered = true,
        .hover_time = 120,
        .state = PARTS_STATE_HOVERED,
    };
    g_leave_msgs = 0;
    parts_update_mouse(&hovered_btn, (Point){50, 50}, false, 16, 0, 0, &hover_consumed, &click_consumed);
    assert(hovered_btn.state == PARTS_STATE_DEFAULT);
    assert(!hovered_btn.is_hovered && hovered_btn.hover_time == 0);
    assert(g_leave_msgs == 1);

    // 5. Click-down button whose cursor moved off (is_hovered == false) then controller switches
    //    MUST reset state to DEFAULT and clear click_down_parts.
    struct parts pressed_btn = {
        .no = 303,
        .controller_no = 1,
        .delegate_index = -1,
        .linked_from = -1,
        .enable_input = true,
        .show = true,
        .alpha = 255,
        .is_hovered = false,
        .state = PARTS_STATE_CLICKED,
    };
    click_down_parts = pressed_btn.no;
    ctrl_stack.active = 2;
    parts_update_mouse(&pressed_btn, (Point){5, 5}, true, 16, 0, 0, &hover_consumed, &click_consumed);
    assert(pressed_btn.state == PARTS_STATE_DEFAULT);
    assert(click_down_parts == 0);

    // 6. Dragged part hidden while unhovered MUST reset state to DEFAULT and clear drag_parts.
    struct parts dragged = {
        .no = 404,
        .controller_no = 2,
        .delegate_index = -1,
        .linked_from = -1,
        .enable_input = true,
        .show = false,
        .alpha = 255,
        .is_hovered = false,
        .state = PARTS_STATE_CLICKED,
    };
    drag_parts = &dragged;
    is_dragging = true;
    parts_update_mouse(&dragged, (Point){5, 5}, true, 16, 0, 0, &hover_consumed, &click_consumed);
    assert(dragged.state == PARTS_STATE_DEFAULT);
    assert(drag_parts == NULL && !is_dragging);

    puts("ISSUE_483B_OK");
    return 0;
}
"""
        )
        for sanitize in (False, True):
            out = compile_and_run(harness, [], sanitize=sanitize)
            self.assertEqual(out.strip(), "ISSUE_483B_OK")

    def test_issue487_pact_load_defers_committed_matrix_until_update_matrix(self):
        # Build a genuine EXTF .pact modeling Ixseal's "戦闘/戦闘／敵立ち絵" activity:
        #   ルートパーツ (0, 0)
        #     -> 矩形：立ち絵 (pos=(640, 740), origin=8, form size 1280x740 -> hitbox (-640,-740))
        #        -> ＣＧ：立ち絵 (pos=(0, 0), origin=8)
        #   背景ラベル (pos=(100, 200), origin=1) -- untouched sibling to verify pending_v2_update
        def extf_part(name: str, x: float, y: float, origin: int, kind: str,
                      size: tuple[int, int] | None = None,
                      children: list[bytes] | None = None) -> bytes:
            pos_list = _ex_list([
                (2, struct.pack("<f", x)),
                (2, struct.pack("<f", y)),
                (1, struct.pack("<i", 1)),
            ])
            info_items = [_ex_leaf(_sjis("パーツタイプ"), 3, _ex_pstr(_sjis(kind)))]
            if size is not None:
                info_items.append(_ex_leaf(
                    _sjis("サイズ"),
                    5,
                    _ex_list([
                        (1, struct.pack("<i", size[0])),
                        (1, struct.pack("<i", size[1])),
                    ]),
                ))
            fields = [
                _ex_leaf(_sjis("座標"), 5, pos_list),
                _ex_leaf(_sjis("原点座標モード"), 1, struct.pack("<i", origin)),
                _ex_tree(_sjis("種類別情報"), info_items),
            ]
            if children:
                fields.append(_ex_tree(_sjis("子パーツリスト"), children))
            return _ex_tree(_sjis(name), fields)

        cg_part = extf_part("CG_STAND", 0.0, 0.0, 8, "フォーム", size=(200, 400))
        rect_part = extf_part("RECT_STAND", 640.0, 740.0, 8, "フォーム", size=(1280, 740), children=[cg_part])
        root_part = extf_part("ROOT_PART", 0.0, 0.0, 1, "フォームグループ", children=[rect_part])
        untouched_part = extf_part("UNTOUCHED_BG", 100.0, 200.0, 1, "フォーム", size=(64, 32))

        extf_bytes = build_extf([
            _ex_block(_sjis("アクティビティ"), 6, _ex_tree(_sjis("アクティビティ"), [root_part, untouched_part])),
        ])

        harness = r"""
#include <assert.h>
#include <math.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>

#include "system4.h"
#include "system4/ain.h"
#include "system4/archive.h"
#include "system4/cg.h"
#include "system4/ex.h"
#include "system4/file.h"
#include "system4/hashtable.h"
#include "system4/string.h"
#include "system4/utfsjis.h"

#include "xsystem4.h"
#include "asset_manager.h"
#include "audio.h"
#include "gfx/gfx.h"
#include "hll.h"
#include "movie.h"
#include "parts/parts_internal.h"
#include "reign.h"
#include "sact.h"
#include "scene.h"
#include "sprite.h"
#include "vm.h"
#include "vm/heap.h"
#include "vm/page.h"

struct config config = { .view_width = 1280, .view_height = 720 };
static struct ain g_ain = { .version = 11 };
struct ain *ain = &g_ain;
bool scene_is_dirty = false;
bool game_rance03_mg = false;
bool game_evenicle = false;
bool game_evenicle_rance = false;
bool game_evenicle_gaiden = false;
bool game_evenicle_rance_cn = false;
bool game_evenicle2 = false;
bool game_rance10 = false;
bool game_dohnadohna = false;
bool game_dohna_cn = false;
bool game_haruka = false;
bool game_escalayer_reboot = false;
bool game_escalayer_reboot_cn = false;
bool game_galzoo = false;
bool game_tsumamigui3 = false;
bool game_ixseal = true;
struct vm_pointer *heap = NULL;
static char g_tmp_dir[1024];

void _vm_error(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    fprintf(stderr, "\n");
    va_end(ap);
    abort();
}

char *gamedir_path_icase(const char *rel) {
    if (!rel || !*rel)
        return NULL;
    char *full = path_join(g_tmp_dir, rel);
    if (file_exists(full))
        return full;
    free(full);
    return NULL;
}

const char *parts_utf8_to_cjk_literal_enc(const char *s, bool gbk) {
    static char bufs[16][128];
    static int next = 0;
    if (!s) return "";
    char *enc = utf2cjk(s, strlen(s), gbk);
    char *slot = bufs[next++ & 15];
    snprintf(slot, 128, "%s", enc);
    free(enc);
    return slot;
}
const char *parts_utf8_to_cjk_literal(const char *s) {
    return parts_utf8_to_cjk_literal_enc(s, sys4_text_is_gbk);
}

/* Minimal stubs for unused subsystems referenced by parts.c / activity.c */
struct archive *asset_get_archive(enum asset_type t) { (void)t; return NULL; }
struct archive_data *asset_data_load_by_name(enum asset_type t, const char *n, int *no) {
    (void)t; (void)n; (void)no; return NULL;
}
struct cg *asset_cg_load(int no) { (void)no; return NULL; }
struct cg *asset_cg_load_by_name(const char *n, int *no) { (void)n; (void)no; return NULL; }
bool asset_cg_exists(int no) { (void)no; return false; }
bool asset_cg_exists_by_name(const char *n) { (void)n; return false; }
void cg_free(struct cg *cg) { (void)cg; }
void scene_register_sprite(struct sprite *sp) { (void)sp; }
void scene_unregister_sprite(struct sprite *sp) { (void)sp; }
int sact_init(int n, enum sprite_engine_type e) { (void)n; (void)e; return 1; }
void sact_ModuleFini(void) {}
bool sact_is_sprite_valid(int sp) { (void)sp; return false; }
Texture *sact_get_sprite_texture(int sp) { (void)sp; return NULL; }
int sact_SP_Delete(int sp) { (void)sp; return 1; }
int sact_SP_GetUnuseNum(int min) { return min; }
struct sact_sprite *sact_create_sprite(int sp, int w, int h, int r, int g, int b, int a) {
    (void)sp;(void)w;(void)h;(void)r;(void)g;(void)b;(void)a; return NULL;
}
Texture *sprite_get_texture(struct sact_sprite *sp) { (void)sp; return NULL; }
void gfx_register_reset_callback(gfx_reset_callback cb, void *u) { (void)cb; (void)u; }
void gfx_unregister_reset_callback(gfx_reset_callback cb, void *u) { (void)cb; (void)u; }
bool gfx_remap_texture(Texture *t) { (void)t; return false; }
void gfx_init_texture_blank(Texture *t, int w, int h) { memset(t, 0, sizeof(*t)); t->handle = 1; t->w = w; t->h = h; }
void gfx_init_texture_rgb(Texture *t, int w, int h, SDL_Color c) { (void)c; gfx_init_texture_blank(t, w, h); }
void gfx_init_texture_rgba(Texture *t, int w, int h, SDL_Color c) { (void)c; gfx_init_texture_blank(t, w, h); }
void gfx_init_texture_with_cg(Texture *t, struct cg *cg) { (void)cg; gfx_init_texture_blank(t, 1, 1); }
void gfx_init_texture_amap(Texture *t, int w, int h, uint8_t *amap, SDL_Color c) { (void)amap;(void)c; gfx_init_texture_blank(t, w, h); }
void gfx_delete_texture(Texture *t) { if (t) t->handle = 0; }
void gfx_copy(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h) {
    (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h;
}
void gfx_copy_amap(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h) {
    (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h;
}
void gfx_copy_stretch(Texture *d, int dx, int dy, int dw, int dh, Texture *s, int sx, int sy, int sw, int sh) {
    (void)d;(void)dx;(void)dy;(void)dw;(void)dh;(void)s;(void)sx;(void)sy;(void)sw;(void)sh;
}
void gfx_copy_stretch_amap(Texture *d, int dx, int dy, int dw, int dh, Texture *s, int sx, int sy, int sw, int sh) {
    (void)d;(void)dx;(void)dy;(void)dw;(void)dh;(void)s;(void)sx;(void)sy;(void)sw;(void)sh;
}
void gfx_fill(Texture *d, int x, int y, int w, int h, int r, int g, int b) {
    (void)d;(void)x;(void)y;(void)w;(void)h;(void)r;(void)g;(void)b;
}
void gfx_fill_amap(Texture *d, int x, int y, int w, int h, int a) { (void)d;(void)x;(void)y;(void)w;(void)h;(void)a; }
void gfx_fill_with_alpha(Texture *d, int x, int y, int w, int h, int r, int g, int b, int a) {
    (void)d;(void)x;(void)y;(void)w;(void)h;(void)r;(void)g;(void)b;(void)a;
}
void gfx_fill_rectangle_alpha_blend(Texture *d, int x, int y, int w, int h, int r, int g, int b, int a) {
    (void)d;(void)x;(void)y;(void)w;(void)h;(void)r;(void)g;(void)b;(void)a;
}
void gfx_draw_line(Texture *d, int x0, int y0, int x1, int y1, int r, int g, int b) {
    (void)d;(void)x0;(void)y0;(void)x1;(void)y1;(void)r;(void)g;(void)b;
}
void gfx_copy_with_alpha_map(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h) {
    (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h;
}
void gfx_copy_reverse_LR(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h) {
    (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h;
}
void gfx_copy_reverse_amap_LR(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h) {
    (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h;
}
SDL_Color gfx_get_pixel(Texture *t, int x, int y) { (void)t;(void)x;(void)y; return (SDL_Color){0}; }
float gfx_size_char(struct text_style *ts, const char *ch) { (void)ts; (void)ch; return 8.0f; }
void gfx_set_draw_clip(const Rectangle *clip) { (void)clip; }
int audio_se_play(int ch, int no, int loop) { (void)ch;(void)no;(void)loop; return 0; }
bool audio_se_is_playing(int ch) { (void)ch; return false; }
void audio_se_stop(int ch) { (void)ch; }
void movie_free(struct movie_context *mc) { (void)mc; }
struct movie_context *movie_load(const char *fn) { (void)fn; return NULL; }
bool movie_play(struct movie_context *mc) { (void)mc; return false; }
bool movie_is_end(struct movie_context *mc) { (void)mc; return true; }
bool movie_draw(struct movie_context *mc, struct sact_sprite *sp) { (void)mc;(void)sp; return false; }
int movie_get_position(struct movie_context *mc) { (void)mc; return 0; }
bool movie_set_volume(struct movie_context *mc, int v) { (void)mc;(void)v; return false; }
void reign_delete_plugin(int p) { (void)p; }
bool reign_render_plugin(int p, int sp) { (void)p;(void)sp; return false; }
int ReignEngine_create_plugin(enum RE_plugin_version v) { (void)v; return -1; }
int ReignEngine_create_plugin_at(int h, enum RE_plugin_version v) { (void)h;(void)v; return -1; }
bool ReignEngine_BindPlugin(int h, int sp) { (void)h;(void)sp; return false; }
bool ReignEngine_ReleasePlugin(int h) { (void)h; return true; }
int mainex_v12_register(struct ex *e) { ex_free(e); return 2; }
int mainex_v12_register_at(int i, struct ex *e) { ex_free(e); return i; }
void mainex_v12_unregister_activity(int i) { (void)i; }
int ain_get_struct(struct ain *a, char *name) { (void)a;(void)name; return -1; }
struct page *alloc_page(enum page_type type, int type_index, int nr_vars) {
    struct page *p = xcalloc(1, sizeof(struct page) + sizeof(union vm_value) * (size_t)(nr_vars > 0 ? nr_vars : 1));
    p->type = type; p->index = type_index; p->nr_vars = nr_vars; return p;
}
void free_page(struct page *p) { free(p); }
void delete_page_vars(struct page *p) { (void)p; }
struct page *alloc_array(int rank, union vm_value *dims, enum ain_data_type dt, int st, bool init) {
    (void)st;(void)init;
    struct page *p = alloc_page(ARRAY_PAGE, dt, dims[0].i);
    p->a_type = dt; p->array.rank = rank; return p;
}
int heap_alloc_page(struct page *p) { (void)p; return 0; }
struct page *heap_get_page(int s) { (void)s; return NULL; }
int heap_alloc_string(struct string *s) { (void)s; return 0; }
struct string *heap_get_string(int s) { (void)s; return &EMPTY_STRING; }
int heap_alloc_slot(enum vm_pointer_type t) { (void)t; return 0; }
void vm_time_sleep(int ms) { (void)ms; }
bool modifier_is_ui_scale_active(void) { return false; }
int modifier_get_ui_scale_pct(void) { return 100; }
int modifier_get_game_font_scale_pct(void) { return 100; }
struct string *string_format(struct string *fmt, union vm_value arg, enum string_format_type type) {
    (void)arg;(void)type; return string_dup(fmt);
}

/* Sub-module stubs for parts.c + activity.c */
void parts_render_init(void) {}
void parts_render_end_session(void) {}
void parts_render(struct parts *p) { (void)p; }
void parts_render_to_texture(struct parts *p, Texture *t) { (void)p;(void)t; }
void parts_input_init(void) {}
void parts_input_on_part_released(struct parts *p) { (void)p; }
void parts_motion_end_session(void) {}
void parts_motion_free(struct parts *p) { (void)p; }
void parts_update_motion(int t) { (void)t; }
void parts_scrollbar_end_session(void) {}
void parts_scrollbar_free(struct parts *p) { (void)p; }
void parts_scrollbar_update_links(void) {}
int parts_scrollbar_range(struct parts_scrollbar *s) { (void)s; return 1; }
void parts_scrollbar_create(struct parts *p, bool h) { (void)p;(void)h; }
void parts_scrollbar_rebuild(struct parts *p) { (void)p; }
void parts_sliderbar_create(struct parts *p, bool h) { (void)p;(void)h; }
void parts_panel_free(struct parts *p) { (void)p; }
void parts_widget_free(struct parts *p) { (void)p; }
void parts_widget_create(struct parts *p) { (void)p; }
void parts_widget_create_deferred(struct parts *p, int t) { (void)p;(void)t; }
void parts_widget_end_batch(struct parts *p) { (void)p; }
void parts_widget_rebuild_label(struct parts *p) { (void)p; }
void parts_widget_restore_plain_skin(struct parts *p, struct parts_state *s, int i, bool c) {
    (void)p;(void)s;(void)i;(void)c;
}
void parts_text_end_session(void) {}
void parts_text_free(struct parts_text *t) { (void)t; }
void parts_text_rerender_all(struct parts *p, struct parts_text *t) { (void)p;(void)t; }
struct text_style parts_get_effective_text_style(const struct text_style *src) { return *src; }
void parts_message_window_end_session(void) {}
void parts_message_window_free(struct parts *p) { (void)p; }
void parts_message_window_create(struct parts *p) { (void)p; }
void parts_message_window_rebuild_text(struct parts *p) { (void)p; }
bool parts_message_window_update(struct parts *p, int t) { (void)p;(void)t; return false; }
void parts_flash_free(struct parts_flash *f) { (void)f; }
bool parts_flash_load(struct parts *p, struct parts_flash *f, struct string *n) { (void)p;(void)f;(void)n; return false; }
bool parts_flash_update(struct parts_flash *f, int t) { (void)f;(void)t; return false; }
void parts_flat_free(struct parts_flat *f) { (void)f; }
bool parts_flat_set(struct parts *p, struct parts_flat *f, struct string *n) { (void)p;(void)f;(void)n; return false; }
bool parts_flat_update(struct parts_flat *f, int t) { (void)f;(void)t; return false; }
bool parts_cp_add_v14(int no, const struct parts_cp_v14 *src, int st) { (void)no;(void)src;(void)st; return true; }
void parts_cp_set_last_fill_full_size(int no, int st, bool f) { (void)no;(void)st;(void)f; }
void parts_cp_free(struct parts_cp_op *op) { (void)op; }
void parts_cp_build(struct parts *p, struct parts_construction_process *cp) { (void)p;(void)cp; }
void parts_numeral_free(struct parts_numeral *n) { (void)n; }
void parts_hgauge_update(struct parts *p, struct parts_gauge *g) { (void)p;(void)g; }
void parts_vgauge_update(struct parts *p, struct parts_gauge *g) { (void)p;(void)g; }
void parts_set_text_box_text(struct parts *p, struct string *s) { (void)p;(void)s; }
void parts_list_box_create(struct parts *p) { (void)p; }
void parts_combo_box_create(struct parts *p) { (void)p; }
void parts_radio_button_box_create(struct parts *p) { (void)p; }
void parts_panel_create(struct parts *p) { (void)p; }
bool parts_construction_process_load(struct parts *p, struct parts_construction_process *cp, int st) {
    (void)p;(void)cp;(void)st; return true;
}
void parts_construction_process_free(struct parts_construction_process *cp) { (void)cp; }
bool parts_set_cg(struct parts *p, struct parts_cg *cg, struct string *n) { (void)p;(void)cg;(void)n; return true; }
bool parts_set_cg_by_no(struct parts *p, struct parts_cg *cg, int no) { (void)p;(void)cg;(void)no; return true; }
void parts_cg_free(struct parts_cg *cg) { (void)cg; }
void parts_set_hgauge_cg(struct parts *p, struct parts_gauge *g, struct string *n) { (void)p;(void)g;(void)n; }
void parts_set_vgauge_cg(struct parts *p, struct parts_gauge *g, struct string *n) { (void)p;(void)g;(void)n; }
void parts_set_numeral_cg(struct parts *p, struct parts_numeral *n, struct string *s, int a, int b, int c, int d) {
    (void)p;(void)n;(void)s;(void)a;(void)b;(void)c;(void)d;
}
void PE_Parts_SetSoundName(int a, struct string *b, int c) { (void)a;(void)b;(void)c; }

void gfx_begin_draw_target(Texture *t) { (void)t; }
void gfx_end_draw_target(void) {}
float gfx_render_textf(Texture *dst, float x, int y, char *msg, struct text_style *ts, bool blend) {
    (void)dst;(void)x;(void)y;(void)msg;(void)ts;(void)blend; return 0.0f;
}
const char *display_sjis0(const char *sjis) { return sjis ? sjis : ""; }
uint64_t asset_cg_archive_gen(void) { return 0; }
bool asset_exists_by_name(enum asset_type type, const char *name, int *id_out) {
    (void)type;(void)name;(void)id_out; return false;
}
struct archive_data *asset_get_by_name(enum asset_type type, const char *name, int *id_out) {
    (void)type;(void)name;(void)id_out; return NULL;
}
struct page *array_pushback(struct page *dst, union vm_value v, enum ain_data_type dt, int st) {
    (void)v;(void)dt;(void)st; return dst;
}
void scene_set_sprite_z2(struct sprite *sp, int z, int z2) { if (sp) { sp->z = z; sp->z2 = z2; } }
bool scene_sprite_check_z_order(struct sprite *sp, int z, int z2) { (void)sp;(void)z;(void)z2; return false; }
uint64_t parts_render_gen = 1;
float parts_message_window_mul_color_rate = 1.0f;
float parts_message_window_alpha_rate = 1.0f;
void parts_dirty(struct parts *p) { (void)p; }
void parts_engine_dirty(void) {}
struct parts_state *parts_display_state(struct parts *p) { return &p->states[p->state]; }
void parts_do_layout(struct parts *p) { (void)p; }
void parts_update_layout_tree(struct parts *p) { (void)p; }
void parts_widget_get_size(struct parts *p, int *w, int *h) { (void)p; if (w) *w = 0; if (h) *h = 0; }
void parts_checkbox_create(struct parts *p) { (void)p; }
void parts_clear_motion(struct parts *p) { (void)p; }
void parts_input_reset(void) {}
void parts_input_reset_part(struct parts *p) { (void)p; }
void parts_debug_init(void) {}
void parts_sprite_render(struct sprite *sp) { (void)sp; }
cJSON *parts_sprite_to_json(struct sprite *sp, bool verbose) { (void)sp;(void)verbose; return NULL; }
void parts_state_discard_texture_backups(struct parts_state *s) { (void)s; }
void parts_state_resume_textures(struct parts *p, struct parts_state *s) { (void)p;(void)s; }
bool parts_clear_construction_process(struct parts_construction_process *c) { (void)c; return true; }
void parts_cproc_cache_clear(void) {}
void parts_flat_cache_clear(void) {}
bool parts_flat_is_origin_centered(const struct parts_flat *f) { (void)f; return false; }
bool parts_uses_mixed_display_text(void) { return false; }
char *parts_prepare_display_text(const char *t) { return t ? strdup(t) : NULL; }
bool parts_text_set_display_override(struct parts *p, struct parts_text *t, const char *d) { (void)p;(void)t;(void)d; return false; }
bool parts_cproc_set_single_char_display(struct parts *p, struct parts_construction_process *c, const char *d) { (void)p;(void)c;(void)d; return false; }
void parts_register_mixed_display_ops(const struct parts_mixed_display_ops *ops) { (void)ops; }
void PE_ClearBackScene(void) {}
void PE_ReleaseMessage(void) {}
void PE_SetPanelSize(int a, int b, int c) { (void)a;(void)b;(void)c; }
void PE_SetPanelColor(int a, int b, int c, int d, int e) { (void)a;(void)b;(void)c;(void)d;(void)e; }
void PE_SetPanelAlphaGradationTop(int a, int b) { (void)a;(void)b; }
void PE_SetPanelAlphaGradationBottom(int a, int b) { (void)a;(void)b; }
void PE_SetPanelAlphaGradationLeft(int a, int b) { (void)a;(void)b; }
void PE_SetPanelAlphaGradationRight(int a, int b) { (void)a;(void)b; }
void PE_AddRadioButtonBoxChild(int a, int b) { (void)a;(void)b; }
void PE_ClearRadioButtonBoxChild(int a) { (void)a; }
void PE_SetMessageWindowTextSpeed(int a, int b) { (void)a;(void)b; }
void PE_SetEnableMessageWindowTextWrapping(int a, bool b) { (void)a;(void)b; }
bool PE_AddCreateToPartsConstructionProcess(int a, int b, int c, int d) { (void)a;(void)b;(void)c;(void)d; return true; }
bool PE_AddCreatePixelOnlyToPartsConstructionProcess(int a, int b, int c, int d) { (void)a;(void)b;(void)c;(void)d; return true; }
bool PE_AddCreateCGToProcess(int a, struct string *b, int c) { (void)a;(void)b;(void)c; return true; }
bool PE_AddFillToPartsConstructionProcess(int a, int b, int c, int d, int e, int f, int g, int h, int i) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i; return true; }
bool PE_AddFillAlphaColorToPartsConstructionProcess(int a, int b, int c, int d, int e, int f, int g, int h, int i, int j) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j; return true; }
bool PE_AddFillAMapToPartsConstructionProcess(int a, int b, int c, int d, int e, int f, int g) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g; return true; }
bool PE_AddFillWithAlphaToPartsConstructionProcess(int a, int b, int c, int d, int e, int f, int g, int h, int i, int j) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j; return true; }
bool PE_AddFillGradationHorizonToPartsConstructionProcess(int a, int b, int c, int d, int e, int f, int g, int h, int i, int j, int k, int l) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;(void)l; return true; }
bool PE_AddDrawRectToPartsConstructionProcess(int a, int b, int c, int d, int e, int f, int g, int h, int i) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i; return true; }
bool PE_AddDrawLineToPartsConstructionProcess(int a, int b, int c, int d, int e, int f, int g, int h, int i, int j) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j; return true; }
bool PE_AddCutCGAlphaBlendToPartsConstructionProcess(int a, struct string *b, int c, int d, int e, int f, int g, int h, int i, int j, int k, bool l, int m) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;(void)l;(void)m; return true; }
bool PE_AddCutCGOnlyAlphaToPartsConstructionProcess(int a, struct string *b, int c, int d, int e, int f, int g, int h, int i, int j, int k, bool l, int m) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;(void)l;(void)m; return true; }
bool PE_AddMulAMapGradationHorizonToPartsConstructionProcess(int a, int b, int c, int d, int e, int f, int g, int h) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h; return true; }
bool PE_AddMulAMapGradationVerticalToPartsConstructionProcess(int a, int b, int c, int d, int e, int f, int g, int h) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h; return true; }
bool PE_AddCGBlendToPartsConstructionProcess(int a, struct string *b, int c, int d, int e) { (void)a;(void)b;(void)c;(void)d;(void)e; return true; }
bool PE_AddDrawCutCGToPartsConstructionProcess(int a, struct string *b, int c, int d, int e, int f, int g, int h, int i, int j, int k, int l) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;(void)l; return true; }
bool PE_AddCopyCutCGToPartsConstructionProcess(int a, struct string *b, int c, int d, int e, int f, int g, int h, int i, int j, int k, int l) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;(void)l; return true; }
bool PE_AddGrayFilterToPartsConstructionProcess(int a, int b, int c, int d, int e, bool f, int g) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g; return true; }
bool PE_AddAddFilterToPartsConstructionProcess(int a, int b, int c, int d, int e, int f, int g, int h, bool i, int j) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j; return true; }
bool PE_AddMulFilterToPartsConstructionProcess(int a, int b, int c, int d, int e, int f, int g, int h, bool i, int j) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j; return true; }
bool PE_AddHBlurFilterToPartsConstructionProcess(int a, int b, int c, int d, int e, int f, bool g, int h) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h; return true; }
bool PE_AddVBlurFilterToPartsConstructionProcess(int a, int b, int c, int d, int e, int f, bool g, int h) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h; return true; }
bool PE_AddCopyTextToPartsConstructionProcess(int a, int b, int c, struct string *d, int e, int f, int g, int h, int i, float j, int k, int l, int m, float n, int o, int p, int q) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;(void)l;(void)m;(void)n;(void)o;(void)p;(void)q; return true; }
bool PE_AddDrawTextToPartsConstructionProcess(int a, int b, int c, struct string *d, int e, int f, int g, int h, int i, float j, int k, int l, int m, float n, int o, int p, int q) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;(void)l;(void)m;(void)n;(void)o;(void)p;(void)q; return true; }
bool PE_AddAlphaBlendTextToPartsConstructionProcess(int a, int b, int c, struct string *d, int e, int f, int g, int h, int i, float j, int k, int l, int m, float n, int o, int p, int q) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;(void)l;(void)m;(void)n;(void)o;(void)p;(void)q; return true; }
bool PE_AddOnlyAlphaTextToPartsConstructionProcess(int a, int b, int c, struct string *d, int e, int f, int g, int h, int i, float j, int k, int l, int m, float n, int o, int p, int q) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;(void)l;(void)m;(void)n;(void)o;(void)p;(void)q; return true; }
bool PE_BuildPartsConstructionProcess(int a, int b) { (void)a;(void)b; return true; }
bool PE_SetPartsConstructionSurfaceArea(int a, int b, int c, int d, int e, int f) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f; return true; }
bool PE_SetPartsTextSurfaceArea(int a, int b, int c, int d, int e, int f) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f; return true; }
bool PE_SetPartsFontType(int a, int b, int c) { (void)a;(void)b;(void)c; return true; }
bool PE_SetPartsFontSize(int a, int b, int c) { (void)a;(void)b;(void)c; return true; }
bool PE_SetPartsFontColor(int a, int b, int c, int d, int e) { (void)a;(void)b;(void)c;(void)d;(void)e; return true; }
bool PE_SetPartsFontBoldWeight(int a, float b, int c) { (void)a;(void)b;(void)c; return true; }
bool PE_SetPartsFontEdgeColor(int a, int b, int c, int d, int e) { (void)a;(void)b;(void)c;(void)d;(void)e; return true; }
bool PE_SetPartsFontEdgeWeight(int a, float b, int c) { (void)a;(void)b;(void)c; return true; }
bool PE_SetPartsFlat(int a, struct string *b, int c) { (void)a;(void)b;(void)c; return true; }
bool PE_SetPartsFlatSurfaceArea(int a, int b, int c, int d, int e, int f) { (void)a;(void)b;(void)c;(void)d;(void)e;(void)f; return true; }
bool PE_GoFramePartsFlat(int a, int b, int c) { (void)a;(void)b;(void)c; return true; }
void PE_SetFlatFPSRate(int a, float b, int c) { (void)a;(void)b;(void)c; }
void PE_ChangeFlatCG(int a, struct string *b, struct string *c, int d) { (void)a;(void)b;(void)c;(void)d; }
void PE_ChangeFlatSound(int a, struct string *b, struct string *c, int d) { (void)a;(void)b;(void)c;(void)d; }

#include "parts/parts.c"
#include "parts/activity.c"

/* Stubs for activity.c setters that live in widget/text/message_window/scrollbar CUs */
void PE_SetButtonSize(int a, int b, int c) { (void)a;(void)b;(void)c; }
void PE_SetButtonEnable(int a, bool b) { (void)a;(void)b; }
void PE_SetButtonColor(int a, int b, int c, int d) { (void)a;(void)b;(void)c;(void)d; }
void PE_SetButtonFontProperty(int a, int b, int c, int d, int e, int f, float g, int h, int i, int j, float k) {
    (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;
}
void PE_SetButtonText(int a, struct string *b) { (void)a;(void)b; }
void PE_SetButtonTextOriginPosMode(int a, int b) { (void)a;(void)b; }
void PE_SetButtonCharSpace(int a, int b) { (void)a;(void)b; }
void PE_SetButtonLineSpace(int a, int b) { (void)a;(void)b; }
void PE_SetButtonCGName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetButtonFlatName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetCheckBoxButtonMode(int a, bool b) { (void)a;(void)b; }
void PE_SetCheckBoxCGName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetCheckBoxCharSpace(int a, int b) { (void)a;(void)b; }
void PE_SetCheckBoxColor(int a, int b, int c, int d) { (void)a;(void)b;(void)c;(void)d; }
void PE_SetCheckBoxEnable(int a, bool b) { (void)a;(void)b; }
void PE_SetCheckBoxFlatName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetCheckBoxFontProperty(int a, int b, int c, int d, int e, int f, float g, int h, int i, int j, float k) {
    (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;
}
void PE_SetCheckBoxLineSpace(int a, int b) { (void)a;(void)b; }
void PE_SetCheckBoxOverrideCheckedCGName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetCheckBoxOverrideCheckedFlatName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetCheckBoxOverrideCGName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetCheckBoxOverrideFlatName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetCheckBoxSize(int a, int b, int c) { (void)a;(void)b;(void)c; }
void PE_SetCheckBoxText(int a, struct string *b) { (void)a;(void)b; }
void PE_SetCheckBoxTextOriginPosMode(int a, int b) { (void)a;(void)b; }
void PE_SetComponentCheckBoxShowLinkNumber(int a, int b) { (void)a;(void)b; }
void PE_SetComponentMargin(int a, int b, int c, int d, int e) { (void)a;(void)b;(void)c;(void)d;(void)e; }
void PE_SetDrag(int a, bool b) { (void)a;(void)b; }
void PE_SetKeyWaitCGName(int a, struct string *b, int c, int d, int e) { (void)a;(void)b;(void)c;(void)d;(void)e; }
void PE_SetKeyWaitFlatName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetKeyWaitPos(int a, int b, int c, int d) { (void)a;(void)b;(void)c;(void)d; }
void PE_SetLayoutBoxAlign(int a, int b) { (void)a;(void)b; }
void PE_SetLayoutBoxLayoutType(int a, int b) { (void)a;(void)b; }
void PE_set_layoutbox_padding(int a, int b, int c, int d, int e) { (void)a;(void)b;(void)c;(void)d;(void)e; }
void PE_SetLayoutBoxReturnF(int a, bool b, float c) { (void)a;(void)b;(void)c; }
void PE_SetLayoutBoxReturnSizeForRate(int a, bool b) { (void)a;(void)b; }
void PE_SetMessageWindowActive(int a, bool b) { (void)a;(void)b; }
void PE_SetMessageWindowCGName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetMessageWindowFlatName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetMessageWindowInactiveMultipleColor(int a, int b, int c, int d) { (void)a;(void)b;(void)c;(void)d; }
void PE_SetMessageWindowRubyCharSpace(int a, int b) { (void)a;(void)b; }
void PE_SetMessageWindowRubyFont(int a, int b, int c, int d, int e, int f, float g, int h, int i, int j, float k) {
    (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;
}
void PE_SetMessageWindowRubyLineSpace(int a, int b) { (void)a;(void)b; }
void PE_SetMessageWindowText(int a, struct string *b, int c, struct string *d, int e, int f) {
    (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;
}
void PE_SetMessageWindowTextArea(int a, int b, int c, int d, int e) { (void)a;(void)b;(void)c;(void)d;(void)e; }
void PE_SetMessageWindowTextFont(int a, int b, int c, int d, int e, int f, float g, int h, int i, int j, float k) {
    (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;
}
void PE_SetMessageWindowTextOriginPosMode(int a, int b) { (void)a;(void)b; }
void PE_SetMessageWindowTextSpace(int a, int b, int c) { (void)a;(void)b;(void)c; }
void PE_SetTextBoxText(int a, struct string *b) { (void)a;(void)b; }
void PE_SetVScrollbarSize(int a, int b, int c) { (void)a;(void)b;(void)c; }
void PE_SetHScrollbarSize(int a, int b, int c) { (void)a;(void)b;(void)c; }
void PE_SetVScrollbarTotalSize(int a, int b) { (void)a;(void)b; }
void PE_SetHScrollbarTotalSize(int a, int b) { (void)a;(void)b; }
void PE_SetVScrollbarViewSize(int a, int b) { (void)a;(void)b; }
void PE_SetHScrollbarViewSize(int a, int b) { (void)a;(void)b; }
void PE_SetVScrollbarUpHeight(int a, int b) { (void)a;(void)b; }
void PE_SetVScrollbarDownHeight(int a, int b) { (void)a;(void)b; }
void PE_SetHScrollbarLeftWidth(int a, int b) { (void)a;(void)b; }
void PE_SetHScrollbarRightWidth(int a, int b) { (void)a;(void)b; }
void PE_SetVScrollbarMoveSizeByButton(int a, int b) { (void)a;(void)b; }
void PE_SetHScrollbarMoveSizeByButton(int a, int b) { (void)a;(void)b; }
void PE_SetVScrollbarCGName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetHScrollbarCGName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetVScrollbarFlatName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetHScrollbarFlatName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetVScrollbarScrollPos(int a, int b) { (void)a;(void)b; }
void PE_SetHScrollbarScrollPos(int a, int b) { (void)a;(void)b; }
void PE_SetListBoxLineHeight(int a, int b) { (void)a;(void)b; }
void PE_SetListBoxWidth(int a, int b) { (void)a;(void)b; }
void PE_SetListBoxHeight(int a, int b) { (void)a;(void)b; }
void PE_SetListBoxFontProperty(int a, int b, int c, int d, int e, int f, float g, int h, int i, int j, float k) {
    (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;
}
void PE_SetListBoxCGName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetListBoxFlatName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetListBoxOnCursorSoundName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetListBoxClickSoundName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetComboBoxWidth(int a, int b) { (void)a;(void)b; }
void PE_SetComboBoxHeight(int a, int b) { (void)a;(void)b; }
void PE_SetComboBoxTextMargin(int a, int b, int c) { (void)a;(void)b;(void)c; }
void PE_SetComboBoxFontProperty(int a, int b, int c, int d, int e, int f, float g, int h, int i, int j, float k) {
    (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;
}
void PE_SetComboBoxCGName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetComboBoxFlatName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetTextBoxSize(int a, int b, int c) { (void)a;(void)b;(void)c; }
void PE_SetTextBoxFontProperty(int a, int b, int c, int d, int e, int f, float g, int h, int i, int j, float k) {
    (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;
}
void PE_SetTextBoxMaxTextLength(int a, int b) { (void)a;(void)b; }
void PE_SetTextBoxBGColor(int a, int b, int c, int d) { (void)a;(void)b;(void)c;(void)d; }
void PE_SetTextBoxFrameColor(int a, int b, int c, int d) { (void)a;(void)b;(void)c;(void)d; }
void PE_SetTextBoxSelectColor(int a, int b, int c, int d) { (void)a;(void)b;(void)c;(void)d; }
void PE_SetTextBoxCGName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetTextBoxFlatName(int a, struct string *b) { (void)a;(void)b; }
void PE_SetTextBoxReadOnly(int a, bool b) { (void)a;(void)b; }
void PE_SetTextBoxCharSpace(int a, int b) { (void)a;(void)b; }
void PE_SetTextBoxLineSpace(int a, int b) { (void)a;(void)b; }
void PE_SetRadioButtonBoxAddCheckBox(int a, int b) { (void)a;(void)b; }
void PE_SetPassCursor(int a, bool b) { (void)a;(void)b; }
void PE_SetWheelable(int a, bool b) { (void)a;(void)b; }
void PE_SetClickable(int a, bool b) { (void)a;(void)b; }
void PE_SetOnCursorShowLinkPartsNumber(int a, int b) { (void)a;(void)b; }
bool PE_SetText(int a, struct string *b, int c) { (void)a;(void)b;(void)c; return true; }
bool PE_SetTextCharSpace(int a, int b, int c) { (void)a;(void)b;(void)c; return true; }
bool PE_SetTextLineSpace(int a, int b, int c) { (void)a;(void)b;(void)c; return true; }
void PE_SetTextStyle(int a, int b, int c, int d, int e, int f, int g, float h, int i, int j, int k, float l, int m) {
    (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;(void)l;(void)m;
}
void PE_SetRubyTextStyle(int a, int b, int c, int d, int e, int f, int g, float h, int i, int j, int k, float l, int m) {
    (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;(void)l;(void)m;
}
void PE_SetTextOneCharTime(int a, int b, int c) { (void)a;(void)b;(void)c; }
void PE_SetTextEnableTag(int a, bool b, int c) { (void)a;(void)b;(void)c; }

static bool approx(float a, float b) { return fabsf(a - b) < 0.05f; }

static void write_binary_pact(const char *path) {
    uint8_t ubuf[1024];
    size_t bp = 0;
#define PUT_I32(v) do { int32_t _x = (v); memcpy(ubuf + bp, &_x, 4); bp += 4; } while (0)
#define PUT_F32(v) do { float _f = (v); memcpy(ubuf + bp, &_f, 4); bp += 4; } while (0)
#define PUT_B(v)   do { ubuf[bp++] = (v) ? 1 : 0; } while (0)
#define PUT_STR(s) do { size_t _n = strlen(s) + 1; memcpy(ubuf + bp, (s), _n); bp += _n; } while (0)
    PUT_I32(1); PUT_I32(0); PUT_I32(1);  /* version=1, flag=0, nr_parts=1 */
    PUT_STR("BIN_RECT");
    PUT_I32(0);                          /* nr_children = 0 */
    for (int k = 0; k < 6; k++) PUT_B(0);
    PUT_I32(1); PUT_B(1); PUT_B(0);      /* st0, editor_show=1, clickable=0 */
    PUT_F32(640.0f); PUT_F32(740.0f);    /* pos = (640, 740) */
    PUT_I32(1); PUT_I32(8);              /* z=1, origin=8 */
    PUT_B(1); PUT_B(0);                  /* show=1, msgw=0 */
    PUT_I32(255);                        /* alpha */
    PUT_I32(0); PUT_I32(0); PUT_I32(0);  /* add rgb */
    PUT_I32(255); PUT_I32(255); PUT_I32(255); /* mul rgb */
    PUT_I32(0);                          /* draw_filter */
    PUT_F32(1.0f); PUT_F32(1.0f);        /* scale */
    PUT_F32(0.0f); PUT_F32(0.0f); PUT_F32(0.0f); /* rot */
    for (int i = 0; i < 11; i++) PUT_I32(0);
    PUT_B(0); PUT_I32(0); PUT_I32(0);
    PUT_I32(0);                          /* nv1 */
    PUT_I32(0); PUT_I32(0);
    for (int i = 0; i < 2 + 9; i++) { PUT_I32(0); PUT_I32(0); }
    PUT_I32(0); PUT_I32(0);
    for (int i = 0; i < 5 + 1 + 4 + 1; i++) { PUT_I32(0); PUT_I32(0); }
    PUT_I32(0); PUT_I32(0);              /* nv2, nv3 */
    for (int i = 0; i < 4; i++) PUT_B(0);
    for (int s = 0; s < 4; s++) PUT_I32(0);
    for (int i = 0; i < 4; i++) PUT_I32(0);
    PUT_I32(10); PUT_B(0); PUT_I32(0);        /* ck=10 (State Part), pix=0, nst=0 */
    PUT_I32(0); PUT_I32(0); PUT_I32(0); PUT_I32(0); /* n_close, n_intent, n_fmap, n_endkey */
#undef PUT_I32
#undef PUT_F32
#undef PUT_B
#undef PUT_STR

    uLongf clen = compressBound((uLong)bp);
    uint8_t *cbuf = xmalloc(4 + clen);
    uint32_t usize = (uint32_t)bp;
    memcpy(cbuf, &usize, 4);
    assert(compress2(cbuf + 4, &clen, ubuf, (uLong)bp, Z_DEFAULT_COMPRESSION) == Z_OK);
    FILE *fp = fopen(path, "wb");
    assert(fp);
    assert(fwrite(cbuf, 1, 4 + clen, fp) == 4 + clen);
    fclose(fp);
    free(cbuf);
}

int main(int argc, char **argv) {
    assert(argc == 2);
    snprintf(g_tmp_dir, sizeof(g_tmp_dir), "%s", argv[1]);
    parts_v2 = true;
    parts_hierarchical_matrix = true;
    PE_Init();

    // Part A: EXTF .pact loaded via real PE_ReadActivityFile for all 3 Ixseal enemy slots.
    const float slot_xs[3] = { 640.0f, 150.0f, 1130.0f };
    struct string *file_extf = cstr_to_string("enemy.pact");
    struct string *s_root = cstr_to_string("ROOT_PART");
    struct string *s_rect = cstr_to_string("RECT_STAND");
    struct string *s_cg = cstr_to_string("CG_STAND");
    struct string *s_bg = cstr_to_string("UNTOUCHED_BG");

    for (int i = 0; i < 3; i++) {
        char act_buf[32];
        snprintf(act_buf, sizeof(act_buf), "ENEMY_%d", i);
        struct string *act = cstr_to_string(act_buf);

        int slot_no = PE_GetFreeNumber();
        PE_SetPos(slot_no, slot_xs[i], 720.0f);

        // 1. C_ENEMY_BASE@LoadActivity: PE_ReadActivityFile + reparent root at (-640, -720)
        assert(PE_ReadActivityFile(act, file_extf, false));
        assert(parts_current->pending_v2_update == true);
        int root_no = PE_GetActivityPartsNumber(act, s_root);
        int rect_no = PE_GetActivityPartsNumber(act, s_rect);
        int cg_no   = PE_GetActivityPartsNumber(act, s_cg);
        int bg_no   = PE_GetActivityPartsNumber(act, s_bg);
        assert(root_no > 0 && rect_no > 0 && cg_no > 0 && bg_no > 0);
        PE_SetParentPartsNumber(root_no, slot_no);
        PE_SetPos(root_no, -640.0f, -720.0f);

        // 2. IMMEDIATELY (no PE_UpdateComponent in between), C_FULL_LENGTH@Create runs:
        PE_SetPos(rect_no, 640.0f, 740.0f);
        PE_SetPartsOriginPosMode(rect_no, 8);
        int ulx = PE_GetPartsUpperLeftPosX(rect_no, 1);
        int uly = PE_GetPartsUpperLeftPosY(rect_no, 1);
        assert(ulx == -640 && uly == -740);
        PE_SetPos(cg_no, (float)(ulx + 640), (float)(uly + 740));
        PE_SetPartsOriginPosMode(cg_no, 8);

        // 3. Script calls PartsEngine.UpdateMatrix() -> PE_UpdateComponent(0):
        PE_UpdateComponent(0);
        assert(parts_current->pending_v2_update == false);

        struct parts *cg = parts_try_get(cg_no);
        assert(cg != NULL);
        mat4 wm;
        parts_world_matrix(cg, wm);
        assert(approx(wm[3][0], slot_xs[i]) && approx(wm[3][1], 740.0f));
        assert(PE_GetPartsUpperLeftPosX(rect_no, 1) == (int)slot_xs[i] - 640);
        assert(PE_GetPartsUpperLeftPosY(rect_no, 1) == 0);

        // Untouched sibling part ALSO got its real committed_matrix committed!
        struct parts *bg = parts_try_get(bg_no);
        assert(bg != NULL);
        assert(approx(bg->committed_matrix[3][0], 100.0f));
        assert(approx(bg->committed_matrix[3][1], 200.0f));

        PE_ReleaseActivity(act, NULL);
        PE_ReleaseParts(slot_no);
        free_string(act);
    }

    // Part B: Untouched EXTF activity (zero script mutations after PE_ReadActivityFile)
    // still commits its true matrix on the next PE_UpdateComponent(0) via pending_v2_update.
    {
        struct string *act = cstr_to_string("UNTOUCHED_ACT");
        assert(PE_ReadActivityFile(act, file_extf, false));
        assert(parts_current->pending_v2_update == true);
        int bg_no = PE_GetActivityPartsNumber(act, s_bg);
        struct parts *bg = parts_try_get(bg_no);
        assert(bg && approx(bg->committed_matrix[3][0], 0.0f) && approx(bg->committed_matrix[3][1], 0.0f));

        // No dirty list entries at all; pending_v2_update alone must drive the commit.
        PE_UpdateComponent(0);
        assert(parts_current->pending_v2_update == false);
        assert(approx(bg->committed_matrix[3][0], 100.0f) && approx(bg->committed_matrix[3][1], 200.0f));
        PE_ReleaseActivity(act, NULL);
        free_string(act);
    }

    // Part C: Binary compressed PACT loaded via real PE_ReadActivityFile
    // (exercises load_binary_pact -> parse_binary_pact_stream_impl).
    {
        char *bin_path = path_join(g_tmp_dir, "enemy_bin.pact");
        write_binary_pact(bin_path);
        free(bin_path);

        struct string *act = cstr_to_string("BIN_ACT");
        struct string *file_bin = cstr_to_string("enemy_bin.pact");
        struct string *s_bin_rect = cstr_to_string("BIN_RECT");
        assert(PE_ReadActivityFile(act, file_bin, false));
        assert(parts_current->pending_v2_update == true);
        int bin_no = PE_GetActivityPartsNumber(act, s_bin_rect);
        assert(bin_no > 0);
        struct parts *bp = parts_try_get(bin_no);
        assert(bp != NULL);
        parts_set_dims(bp, &bp->states[0].common, 1280, 740);
        assert(PE_GetPartsUpperLeftPosX(bin_no, 1) == -640);
        assert(PE_GetPartsUpperLeftPosY(bin_no, 1) == -740);

        PE_UpdateComponent(0);
        assert(parts_current->pending_v2_update == false);
        assert(PE_GetPartsUpperLeftPosX(bin_no, 1) == 0);
        assert(PE_GetPartsUpperLeftPosY(bin_no, 1) == 0);

        PE_ReleaseActivity(act, NULL);
        free_string(s_bin_rect);
        free_string(file_bin);
        free_string(act);
    }

    free_string(s_bg);
    free_string(s_cg);
    free_string(s_rect);
    free_string(s_root);
    free_string(file_extf);
    parts_end_session();
    puts("ISSUE_487_OK");
    return 0;
}
"""
        gc = "-Wl,-dead_strip" if sys.platform == "darwin" else "-Wl,--gc-sections"
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "enemy.pact").write_bytes(extf_bytes)
            for sanitize in (False, True):
                out = compile_and_run(
                    harness,
                    LIBSYS4_SRCS,
                    ["-ffunction-sections", "-fdata-sections", gc, *pkg_flags("sdl2", "--libs"), "-lm", "-lz"],
                    run_args=[td],
                    sanitize=sanitize,
                )
                self.assertEqual(out.strip(), "ISSUE_487_OK")


if __name__ == "__main__":
    unittest.main()
