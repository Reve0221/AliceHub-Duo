#!/usr/bin/env python3
"""Host C regression tests for GitHub Issue #483 (Beat Angel Escalayer Reboot).

Covers:
1. libsys4 FLAT LIBL parser skips FLAT_LIB_MEMORY, unknown library types (e.g.
   sound library type 3), and partially-parsed FLAT_LIB_TIMELINE libraries (e.g.
   nested timelines hitting FLAT_TIMELINE_SOUND) using lib->size + 4-byte align
   instead of aborting read_libl() and discarding all subsequent libraries.
2. PartsEngine FLAT forward/backward seek (PE_GoFramePartsFlat / PE_JumpFlatLabel)
   and PE_StepPartsFlatFinalFrame: intermediate STOP/JUMP keys never trap a seek,
   fresh-load suppress_advance has no off-by-one, needs_advance is cleared cleanly,
   and active child FLAT_LIB_TIMELINEs stay synchronized across forward seeks.
3. PE_SetFlatEnableLayer / PE_IsFlatEnableLayer persist disabled layer names across
   unallocated nested FLAT_LIB_TIMELINE children, frame range re-entry, and
   PE_BackPartsFlatBeginFrame resets.
4. get_alpha_clipper_info() in src/parts/render.c rejects clippers with no backing
   texture or zero dimensions (avoiding texture-0 clipping and singular matrix
   inversions) while still handling scaled-to-zero real texture clippers safely.
5. PE_CheckBoxChecked() updates disabled CheckBox indicators programmatically while
   interactive parts_widget_check() remains blocked when !w->enabled.
"""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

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
            "-std=c11",
            "-O1" if sanitize else "-O2",
            "-g",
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
        res_r = subprocess.run([str(bin_path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        if res_r.returncode != 0:
            raise AssertionError(
                f"Run failed ({res_r.returncode}):\nstdout:\n{res_r.stdout}\nstderr:\n{res_r.stderr}"
            )
        return res_r.stdout


LIBSYS4_FLAT_SRCS = [
    ROOT / "subprojects/libsys4/src/buffer.c",
    ROOT / "subprojects/libsys4/src/file.c",
    ROOT / "subprojects/libsys4/src/hashtable.c",
    ROOT / "subprojects/libsys4/src/string.c",
    ROOT / "subprojects/libsys4/src/system.c",
    ROOT / "subprojects/libsys4/src/utfsjis.c",
    ROOT / "subprojects/libsys4/src/zlib.c",
    ROOT / "subprojects/libsys4/src/flat.c",
]


class EscalayerIssue483RegressionTests(unittest.TestCase):
    def test_1_flat_libl_skips_memory_unknown_and_partial_timeline_libraries(self):
        harness = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "system4.h"
#include "system4/buffer.h"
#include "system4/flat.h"
#include "system4/string.h"

static void put_pad4(struct buffer *b) {
    while (b->index & 3)
        buffer_write_int8(b, 0);
}

static void put_flat_str(struct buffer *b, const char *s) {
    uint32_t len = (uint32_t)strlen(s);
    buffer_write_int32(b, (int32_t)len);
    if (len)
        buffer_write_bytes(b, (const uint8_t *)s, len);
    put_pad4(b);
}

static void put_section(struct buffer *dst, const char tag[4], const struct buffer *body) {
    buffer_write_bytes(dst, (const uint8_t *)tag, 4);
    buffer_write_int32(dst, (int32_t)body->index);
    buffer_write_bytes(dst, body->buf, body->index);
}

static void put_lib_entry(struct buffer *libl, const char *name, int32_t type,
        const uint8_t *payload, size_t payload_len) {
    put_flat_str(libl, name);
    buffer_write_int32(libl, type);
    buffer_write_int32(libl, (int32_t)payload_len);
    if (payload_len)
        buffer_write_bytes(libl, payload, payload_len);
    put_pad4(libl);
}

static void put_graphic_key_v3(struct buffer *b, float x, float y) {
    // version 3: uncompressed MTLC, int32 pos_x/pos_y, 88 bytes total
    buffer_write_int32(b, (int32_t)x);
    buffer_write_int32(b, (int32_t)y);
    buffer_write_float(b, 1.0f); // scale_x
    buffer_write_float(b, 1.0f); // scale_y
    buffer_write_float(b, 0.0f); // angle_x
    buffer_write_float(b, 0.0f); // angle_y
    buffer_write_float(b, 0.0f); // angle_z
    buffer_write_int32(b, 0); buffer_write_int32(b, 0); buffer_write_int32(b, 0); // add rgb
    buffer_write_int32(b, 255); buffer_write_int32(b, 255); buffer_write_int32(b, 255); // mul rgb
    buffer_write_int32(b, 255); // alpha
    buffer_write_int32(b, 0); buffer_write_int32(b, 0);
    buffer_write_int32(b, 0); buffer_write_int32(b, 0); // area
    buffer_write_int32(b, 0); // draw_filter
    buffer_write_int32(b, 0); buffer_write_int32(b, 0); // origin
    buffer_write_int32(b, 0); buffer_write_int32(b, 0); // reverse tb/lr
}

int main(void) {
    sys_silent = true;

    // FLAT header v1 (32 bytes, version = 3 so MTLC/timeline payloads are uncompressed)
    struct buffer hdr = {0};
    buffer_write_int32(&hdr, 30);   // fps
    buffer_write_int32(&hdr, 1280); // game_view_width
    buffer_write_int32(&hdr, 720);  // game_view_height
    buffer_write_float(&hdr, 1.0f); // camera_length
    buffer_write_float(&hdr, 1.0f); // meter
    buffer_write_int32(&hdr, 1280); // width
    buffer_write_int32(&hdr, 720);  // height
    buffer_write_int32(&hdr, 3);    // version = 3

    // Root MTLC: 1 graphic timeline referencing cg_after
    struct buffer mtlc = {0};
    buffer_write_int32(&mtlc, 1);
    put_flat_str(&mtlc, "root_text_layer");
    put_flat_str(&mtlc, "cg_after");
    buffer_write_int32(&mtlc, FLAT_TIMELINE_GRAPHIC);
    buffer_write_int32(&mtlc, 0);
    buffer_write_int32(&mtlc, 1);
    put_graphic_key_v3(&mtlc, 100, 200);

    // LIBL: 6 entries with MEMORY, unknown type 3 (sound), and nested TIMELINE hitting SOUND
    struct buffer libl = {0};
    buffer_write_int32(&libl, 6);

    // 0: cg_before
    struct buffer cg0 = {0};
    buffer_write_int32(&cg0, 0); // generate_mipmap
    buffer_write_bytes(&cg0, (const uint8_t *)"BEFORE", 6);
    put_lib_entry(&libl, "cg_before", FLAT_LIB_CG, cg0.buf, cg0.index);

    // 1: FLAT_LIB_MEMORY (7 bytes, non-4-aligned to verify align(4))
    const uint8_t mem_bytes[7] = { 1, 2, 3, 4, 5, 6, 7 };
    put_lib_entry(&libl, "mem_stub", FLAT_LIB_MEMORY, mem_bytes, sizeof(mem_bytes));

    // 2: Unknown library type 3 (sound library, 5 bytes, non-4-aligned)
    const uint8_t snd_bytes[5] = { 0xde, 0xad, 0xbe, 0xef, 0x42 };
    put_lib_entry(&libl, "sound_stub", 3, snd_bytes, sizeof(snd_bytes));

    // 3: Nested FLAT_LIB_TIMELINE containing 1 valid graphic timeline + 1 FLAT_TIMELINE_SOUND
    struct buffer nested = {0};
    buffer_write_int32(&nested, 2);
    put_flat_str(&nested, "nested_gfx");
    put_flat_str(&nested, "cg_before");
    buffer_write_int32(&nested, FLAT_TIMELINE_GRAPHIC);
    buffer_write_int32(&nested, 0);
    buffer_write_int32(&nested, 1);
    put_graphic_key_v3(&nested, 10, 20);
    put_flat_str(&nested, "nested_snd");
    put_flat_str(&nested, "sound_stub");
    buffer_write_int32(&nested, FLAT_TIMELINE_SOUND);
    buffer_write_int32(&nested, 0);
    buffer_write_int32(&nested, 1);
    buffer_write_int32(&nested, 0); // dummy sound payload
    put_lib_entry(&libl, "nested_tl_with_sound", FLAT_LIB_TIMELINE, nested.buf, nested.index);

    // 4: cg_after (animated text CG AFTER unsupported entries!)
    struct buffer cg1 = {0};
    buffer_write_int32(&cg1, 1); // generate_mipmap = true
    buffer_write_bytes(&cg1, (const uint8_t *)"AFTER_ANIM_TEXT", 15);
    put_lib_entry(&libl, "cg_after", FLAT_LIB_CG, cg1.buf, cg1.index);

    // 5: tl_after (valid timeline library AFTER unsupported entries!)
    struct buffer tl_after = {0};
    buffer_write_int32(&tl_after, 1);
    put_flat_str(&tl_after, "after_layer");
    put_flat_str(&tl_after, "cg_after");
    buffer_write_int32(&tl_after, FLAT_TIMELINE_GRAPHIC);
    buffer_write_int32(&tl_after, 2);
    buffer_write_int32(&tl_after, 1);
    put_graphic_key_v3(&tl_after, 33, 44);
    put_lib_entry(&libl, "tl_after", FLAT_LIB_TIMELINE, tl_after.buf, tl_after.index);

    struct buffer file = {0};
    put_section(&file, "FLAT", &hdr);
    put_section(&file, "MTLC", &mtlc);
    put_section(&file, "LIBL", &libl);

    int err = -1;
    struct flat *fl = flat_open(file.buf, file.index, &err);
    assert(fl != NULL);
    assert(fl->nr_libraries == 6);
    assert(!strcmp(fl->libraries[0].name->text, "cg_before"));
    assert(fl->libraries[0].type == FLAT_LIB_CG && fl->libraries[0].cg.size == 6);
    assert(!memcmp(fl->libraries[0].cg.data, "BEFORE", 6));

    assert(!strcmp(fl->libraries[1].name->text, "mem_stub"));
    assert(fl->libraries[1].type == FLAT_LIB_MEMORY);
    assert(!strcmp(fl->libraries[2].name->text, "sound_stub"));
    assert((int)fl->libraries[2].type == 3);

    assert(!strcmp(fl->libraries[3].name->text, "nested_tl_with_sound"));
    assert(fl->libraries[3].type == FLAT_LIB_TIMELINE);
    assert(fl->libraries[3].timeline.nr_timelines == 1);
    assert(!strcmp(fl->libraries[3].timeline.timelines[0].name->text, "nested_gfx"));

    assert(!strcmp(fl->libraries[4].name->text, "cg_after"));
    assert(fl->libraries[4].type == FLAT_LIB_CG && fl->libraries[4].cg.generate_mipmap);
    assert(fl->libraries[4].cg.size == 15);
    assert(!memcmp(fl->libraries[4].cg.data, "AFTER_ANIM_TEXT", 15));

    assert(!strcmp(fl->libraries[5].name->text, "tl_after"));
    assert(fl->libraries[5].type == FLAT_LIB_TIMELINE && fl->libraries[5].timeline.nr_timelines == 1);
    assert(!strcmp(fl->libraries[5].timeline.timelines[0].name->text, "after_layer"));

    flat_free(fl);
    free(hdr.buf); free(mtlc.buf); free(libl.buf);
    free(cg0.buf); free(nested.buf); free(cg1.buf); free(tl_after.buf); free(file.buf);
    puts("OK");
    return 0;
}
"""
        out = compile_and_run(harness, LIBSYS4_FLAT_SRCS, ["-lz", "-lm"], sanitize=True)
        self.assertEqual(out.strip(), "OK")

    def test_1b_flat_libl_recovers_stale_section_sizes_from_patched_assets(self):
        # Issue #483 follow-up: MangaGamer's EN patcher replaces PNGs inside LIBL
        # (updating each entry's raw_lib_size) without updating the 4-byte LIBL
        # section header size. Verify all 5 cases under ASan+UBSan:
        #   A. Enlarged LIBL (header smaller than actual) without TALT
        #   B. Enlarged LIBL followed by TALT
        #   C. Shrunken LIBL (header larger than EOF) without TALT
        #   D. Shrunken LIBL followed by TALT (both header > EOF and header <= EOF)
        #   E. Genuinely truncated/corrupt LIBL (header > EOF) safely rejected with NULL
        harness = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "system4.h"
#include "system4/buffer.h"
#include "system4/flat.h"
#include "system4/string.h"

static void put_pad4(struct buffer *b) {
    while (b->index & 3)
        buffer_write_int8(b, 0);
}

static void put_flat_str(struct buffer *b, const char *s) {
    uint32_t len = (uint32_t)strlen(s);
    buffer_write_int32(b, (int32_t)len);
    if (len)
        buffer_write_bytes(b, (const uint8_t *)s, len);
    put_pad4(b);
}

static void put_section_with_size(struct buffer *dst, const char tag[4],
        const struct buffer *body, int32_t declared_size) {
    buffer_write_bytes(dst, (const uint8_t *)tag, 4);
    buffer_write_int32(dst, declared_size);
    buffer_write_bytes(dst, body->buf, body->index);
}

static void put_lib_cg(struct buffer *libl, const char *name, const char *payload) {
    put_flat_str(libl, name);
    buffer_write_int32(libl, FLAT_LIB_CG);
    size_t plen = 4 + strlen(payload);
    buffer_write_int32(libl, (int32_t)plen);
    buffer_write_int32(libl, 0); // generate_mipmap
    buffer_write_bytes(libl, (const uint8_t *)payload, strlen(payload));
    put_pad4(libl);
}

static struct buffer build_hdr(void) {
    struct buffer hdr = {0};
    buffer_write_int32(&hdr, 30);
    buffer_write_int32(&hdr, 1280);
    buffer_write_int32(&hdr, 720);
    buffer_write_float(&hdr, 1.0f);
    buffer_write_float(&hdr, 1.0f);
    buffer_write_int32(&hdr, 1280);
    buffer_write_int32(&hdr, 720);
    buffer_write_int32(&hdr, 3);
    return hdr;
}

static struct buffer build_empty_mtlc(void) {
    struct buffer mtlc = {0};
    buffer_write_int32(&mtlc, 0);
    return mtlc;
}

static struct buffer build_sample_libl(void) {
    struct buffer libl = {0};
    buffer_write_int32(&libl, 3);
    put_lib_cg(&libl, "bg.png", "PNG_BG_DATA");
    put_lib_cg(&libl, "title_en.png", "PAT_LONGER_ENGLISH_ANIMATED_TEXT_PNG_PAYLOAD_1234567890");
    put_lib_cg(&libl, "victory_en.png", "VICTORY_TEXT_PNG");
    return libl;
}

static struct buffer build_sample_talt(void) {
    struct buffer talt = {0};
    buffer_write_int32(&talt, 1); // nr_talt_entries
    const char *img = "TALT_PNG_0";
    buffer_write_int32(&talt, (int32_t)strlen(img));
    buffer_write_bytes(&talt, (const uint8_t *)img, strlen(img));
    put_pad4(&talt);
    buffer_write_int32(&talt, 0); // nr_meta
    return talt;
}

static void assert_sample_libs(const struct flat *fl) {
    assert(fl != NULL);
    assert(fl->nr_libraries == 3);
    assert(!strcmp(fl->libraries[0].name->text, "bg.png"));
    assert(!strcmp(fl->libraries[1].name->text, "title_en.png"));
    assert(!strcmp(fl->libraries[2].name->text, "victory_en.png"));
    assert(fl->libraries[2].cg.size == strlen("VICTORY_TEXT_PNG"));
    assert(!memcmp(fl->libraries[2].cg.data, "VICTORY_TEXT_PNG", fl->libraries[2].cg.size));
}

int main(void) {
    sys_silent = true;
    struct buffer hdr = build_hdr();
    struct buffer mtlc = build_empty_mtlc();
    struct buffer libl = build_sample_libl();
    struct buffer talt = build_sample_talt();
    int err = 0;

    // A. Enlarged LIBL (stale header 40 bytes smaller than actual) without TALT
    {
        struct buffer f = {0};
        put_section_with_size(&f, "FLAT", &hdr, (int32_t)hdr.index);
        put_section_with_size(&f, "MTLC", &mtlc, (int32_t)mtlc.index);
        put_section_with_size(&f, "LIBL", &libl, (int32_t)(libl.index - 40));
        struct flat *fl = flat_open(f.buf, f.index, &err);
        assert_sample_libs(fl);
        assert(fl->libl.size == libl.index);
        assert(!fl->talt.present);
        flat_free(fl);
        free(f.buf);
    }

    // B. Enlarged LIBL followed by TALT
    {
        struct buffer f = {0};
        put_section_with_size(&f, "FLAT", &hdr, (int32_t)hdr.index);
        put_section_with_size(&f, "MTLC", &mtlc, (int32_t)mtlc.index);
        put_section_with_size(&f, "LIBL", &libl, (int32_t)(libl.index - 40));
        put_section_with_size(&f, "TALT", &talt, (int32_t)talt.index);
        struct flat *fl = flat_open(f.buf, f.index, &err);
        assert_sample_libs(fl);
        assert(fl->libl.size == libl.index);
        assert(fl->talt.present && fl->nr_talt_entries == 1);
        assert(fl->talt_entries[0].size == strlen("TALT_PNG_0"));
        assert(!memcmp(fl->data + fl->talt_entries[0].off, "TALT_PNG_0", fl->talt_entries[0].size));
        flat_free(fl);
        free(f.buf);
    }

    // C. Shrunken LIBL (stale header exceeds EOF by 500 bytes) without TALT
    {
        struct buffer f = {0};
        put_section_with_size(&f, "FLAT", &hdr, (int32_t)hdr.index);
        put_section_with_size(&f, "MTLC", &mtlc, (int32_t)mtlc.index);
        put_section_with_size(&f, "LIBL", &libl, (int32_t)(libl.index + 500));
        struct flat *fl = flat_open(f.buf, f.index, &err);
        assert_sample_libs(fl);
        assert(fl->libl.size == libl.index);
        assert(!fl->talt.present);
        flat_free(fl);
        free(f.buf);
    }

    // D1. Shrunken LIBL followed by TALT (stale header exceeds EOF)
    {
        struct buffer f = {0};
        put_section_with_size(&f, "FLAT", &hdr, (int32_t)hdr.index);
        put_section_with_size(&f, "MTLC", &mtlc, (int32_t)mtlc.index);
        put_section_with_size(&f, "LIBL", &libl, (int32_t)(libl.index + talt.index + 200));
        put_section_with_size(&f, "TALT", &talt, (int32_t)talt.index);
        struct flat *fl = flat_open(f.buf, f.index, &err);
        assert_sample_libs(fl);
        assert(fl->libl.size == libl.index);
        assert(fl->talt.present && fl->nr_talt_entries == 1);
        flat_free(fl);
        free(f.buf);
    }

    // D2. Shrunken LIBL followed by TALT (stale header overshoots into TALT but <= EOF)
    {
        struct buffer f = {0};
        put_section_with_size(&f, "FLAT", &hdr, (int32_t)hdr.index);
        put_section_with_size(&f, "MTLC", &mtlc, (int32_t)mtlc.index);
        put_section_with_size(&f, "LIBL", &libl, (int32_t)(libl.index + 12));
        put_section_with_size(&f, "TALT", &talt, (int32_t)talt.index);
        struct flat *fl = flat_open(f.buf, f.index, &err);
        assert_sample_libs(fl);
        assert(fl->libl.size == libl.index);
        assert(fl->talt.present && fl->nr_talt_entries == 1);
        flat_free(fl);
        free(f.buf);
    }

    // E. Genuinely truncated LIBL (header > EOF AND entries cut off mid-payload) returns NULL
    {
        struct buffer f = {0};
        put_section_with_size(&f, "FLAT", &hdr, (int32_t)hdr.index);
        put_section_with_size(&f, "MTLC", &mtlc, (int32_t)mtlc.index);
        put_section_with_size(&f, "LIBL", &libl, (int32_t)(libl.index + 100));
        err = 0;
        struct flat *fl = flat_open(f.buf, f.index - 20, &err);
        assert(fl == NULL);
        assert(err == FLAT_BAD_SECTION);
        free(f.buf);
    }

    free(hdr.buf); free(mtlc.buf); free(libl.buf); free(talt.buf);
    puts("OK");
    return 0;
}
"""
        out = compile_and_run(harness, LIBSYS4_FLAT_SRCS, ["-lz", "-lm"], sanitize=True)
        self.assertEqual(out.strip(), "OK")

    def test_2_flat_seek_bypass_stop_jump_and_persist_enable_layer(self):
        harness = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "parts.h"
#include "parts_internal.h"
#include "system4/string.h"
#include "xsystem4.h"

bool game_ixseal = false;
static struct parts part;

struct parts *parts_get(int no) { (void)no; return &part; }
struct parts *parts_try_get(int no) { (void)no; return &part; }
struct parts_flat *parts_get_flat(struct parts *parts, int state) {
    parts->states[state].type = PARTS_FLAT;
    return &parts->states[state].flat;
}
void parts_dirty(struct parts *parts) { (void)parts; }

int main(void) {
    struct string *s_off = make_string("OFF", 3);
    struct string *s_win = make_string("WIN", 3);
    struct string *s_on = make_string("ON", 2);
    struct string *s_child_lib = make_string("child_tl", 8);
    struct string *s_child_layer = make_string("SKILL_LED_OFF", 13);
    struct string *s_root_layer = make_string("ROOT_HIDE", 9);

    // Child library: 1 graphic timeline named "SKILL_LED_OFF" (frames 0..29)
    struct flat_key_data_graphic child_keys[30];
    memset(child_keys, 0, sizeof(child_keys));
    struct flat_timeline child_tl = {
        .name = s_child_layer,
        .library_name = make_string("dummy_cg", 8),
        .type = FLAT_TIMELINE_GRAPHIC,
        .begin_frame = 0,
        .frame_count = 30,
        .graphic = { .count = 30, .keys = child_keys },
    };
    struct flat_library libs[1] = {{
        .name = s_child_lib,
        .type = FLAT_LIB_TIMELINE,
        .timeline = { .timelines = &child_tl, .nr_timelines = 1 },
    }};

    // Root script timeline:
    //   frame 0: label "OFF", STOP
    //   frame 5: JUMP 0 (idle loop)
    //   frame 10: label "WIN" (plays animated text 10..15)
    //   frame 15: label "ON", STOP
    //   frame 18: JUMP 17 (target-frame JUMP must not double-advance children)
    //   frame 19: JUMP 0 (target-frame backward JUMP destroys child cleanly)
    struct flat_script_key skeys[6] = {
        { .frame_index = 0, .is_stop = true, .text = s_off },
        { .frame_index = 5, .has_jump = true, .jump_frame = 0 },
        { .frame_index = 10, .text = s_win },
        { .frame_index = 15, .is_stop = true, .text = s_on },
        { .frame_index = 18, .has_jump = true, .jump_frame = 17 },
        { .frame_index = 19, .has_jump = true, .jump_frame = 0 },
    };
    struct flat_key_data_graphic root_child_keys[16];
    memset(root_child_keys, 0, sizeof(root_child_keys));
    struct flat_timeline root_tls[3] = {
        {
            .name = make_string("script", 6),
            .type = FLAT_TIMELINE_SCRIPT,
            .begin_frame = 0,
            .frame_count = 21,
            .script = { .keys = skeys, .count = 6 },
        },
        {
            // Active on frames 5..20 so we test child creation, sync, destruction, re-entry.
            .name = make_string("child_holder", 12),
            .library_name = s_child_lib,
            .type = FLAT_TIMELINE_GRAPHIC,
            .begin_frame = 5,
            .frame_count = 16,
            .graphic = { .count = 16, .keys = root_child_keys },
        },
        {
            .name = s_root_layer,
            .library_name = make_string("missing", 7),
            .type = FLAT_TIMELINE_GRAPHIC,
            .begin_frame = 0,
            .frame_count = 21,
            .graphic = { .count = 0, .keys = NULL },
        },
    };

    struct flat asset = {
        .hdr = { .fps = 25 },
        .nr_timelines = 3,
        .timelines = root_tls,
        .nr_libraries = 1,
        .libraries = libs,
    };

    part.states[0].type = PARTS_FLAT;
    struct parts_flat *f = &part.states[0].flat;
    f->flat = &asset;
    f->end_frame = 20;
    f->fps_rate = 1.0f;
    f->needs_advance = true;
    f->root_state = parts_flat_layer_state_new(3);

    // 1. Disable nested child layer & root layer BEFORE first update (child is NULL!).
    PE_SetFlatEnableLayer(0, s_child_layer, false, 1);
    PE_SetFlatEnableLayer(0, s_root_layer, false, 1);
    assert(PE_IsFlatEnableLayer(0, s_child_layer, 1) == false);
    assert(PE_IsFlatEnableLayer(0, s_root_layer, 1) == false);

    // 2. Immediate forward JumpFlatLabel("ON" -> frame 15) on fresh FLAT:
    //    must NOT be trapped by frame 0 STOP or frame 5 JUMP 0, and NO off-by-one!
    PE_JumpFlatLabel(0, s_on, 1);
    assert(PE_GetPartsFlatCurrentFrameNumber(0, 1) == 15);
    assert(parts_flat_update(f, 0) == true);
    assert(f->root_state->current_frame == 15);
    assert(f->root_state->stopped == true);
    assert(f->needs_advance == false);
    // Child started at frame 5 -> local frame at 15 is 10 -> child must be at frame 10
    // AND must have inherited disabled_timelines[0] == true!
    assert(f->root_state->children[1] != NULL);
    assert(f->root_state->children[1]->current_frame == 10);
    assert(f->root_state->children[1]->disabled_timelines[0] == true);
    assert(PE_IsFlatEnableLayer(0, s_child_layer, 1) == false);

    // 3. Backward seek to frame 0 ("OFF"): destroys child (frame 0 < begin_frame 5),
    //    stops at frame 0.
    PE_JumpFlatLabel(0, s_off, 1);
    parts_flat_update(f, 0);
    assert(f->root_state->current_frame == 0);
    assert(f->root_state->stopped == true);
    assert(f->root_state->children[1] == NULL);
    assert(PE_IsFlatEnableLayer(0, s_child_layer, 1) == false);

    // 4. Forward JumpFlatLabel("WIN" -> frame 10): bypasses frame 0 STOP & frame 5 JUMP 0,
    //    lands on frame 10 unstopped, recreates child with disabled layer STILL persisted,
    //    and advances 10 -> 11 -> ... -> 15 where it stops!
    PE_JumpFlatLabel(0, s_win, 1);
    parts_flat_update(f, 0);
    assert(f->root_state->current_frame == 10);
    assert(f->root_state->stopped == false);
    assert(f->root_state->children[1] != NULL);
    assert(f->root_state->children[1]->current_frame == 5);
    assert(f->root_state->children[1]->disabled_timelines[0] == true);
    for (int step = 1; step <= 5; step++) {
        parts_flat_update(f, 40);
        assert(f->root_state->current_frame == 10 + step);
    }
    assert(f->root_state->stopped == true);

    // 5. Numerical seek to frame 8 (no script key at 8; earlier key is frame 5 JUMP 0):
    //    backward from 15 -> 8 must NOT retroactively fire frame 5 JUMP 0!
    PE_GoFramePartsFlat(0, 8, 1);
    parts_flat_update(f, 0);
    assert(f->root_state->current_frame == 8);
    assert(f->root_state->stopped == false);

    // 6. PE_SetPartsFlatAndStop semantics: stopped flat + GoFramePartsFlat(12) lands on 12
    //    and stays on 12 on subsequent updates (needs_advance cleared).
    f->stopped = true;
    PE_GoFramePartsFlat(0, 12, 1);
    parts_flat_update(f, 0);
    assert(f->root_state->current_frame == 12);
    assert(f->needs_advance == false);
    assert(parts_flat_update(f, 100) == false);
    assert(f->root_state->current_frame == 12);
    f->stopped = false;

    // 7. PE_StepPartsFlatFinalFrame must land at end_frame (20) and NOT jump back to 0!
    PE_StepPartsFlatFinalFrame(0, 1);
    parts_flat_update(f, 0);
    assert(f->root_state->current_frame == 20);

    // 7b. Seeking directly to a frame carrying a JUMP key (frame 18 -> JUMP 17)
    //     must advance active children ONCE for the final tick, never twice!
    PE_JumpFlatLabel(0, s_off, 1);
    parts_flat_update(f, 0);
    assert(f->root_state->current_frame == 0 && f->root_state->children[1] == NULL);
    PE_GoFramePartsFlat(0, 18, 1);
    parts_flat_update(f, 0);
    assert(f->root_state->current_frame == 17);
    assert(f->root_state->children[1] != NULL);
    // Child active on frames 5..20: stepped through intermediate 5..17 (child 0..12)
    // plus exactly ONE final advance after JUMP 17 -> child frame 13 (NOT 14!).
    assert(f->root_state->children[1]->current_frame == 13);

    // 7c. Seeking directly to frame 19 (JUMP 0) destroys child cleanly & stops at 0.
    PE_JumpFlatLabel(0, s_off, 1);
    parts_flat_update(f, 0);
    PE_GoFramePartsFlat(0, 19, 1);
    parts_flat_update(f, 0);
    assert(f->root_state->current_frame == 0);
    assert(f->root_state->stopped == true);
    assert(f->root_state->children[1] == NULL);

    // 8. PE_BackPartsFlatBeginFrame preserves root disabled_layers!
    assert(PE_BackPartsFlatBeginFrame(0, 1));
    assert(f->root_state->disabled_timelines[2] == true);
    assert(PE_IsFlatEnableLayer(0, s_root_layer, 1) == false);

    // Re-enabling updates both persisted list and live state.
    PE_SetFlatEnableLayer(0, s_child_layer, true, 1);
    PE_SetFlatEnableLayer(0, s_root_layer, true, 1);
    assert(PE_IsFlatEnableLayer(0, s_child_layer, 1) == true);
    assert(PE_IsFlatEnableLayer(0, s_root_layer, 1) == true);
    assert(f->root_state->disabled_timelines[2] == false);

    parts_flat_layer_state_free(f->root_state);
    free(f->disabled_layers);
    free_string(s_off); free_string(s_win); free_string(s_on);
    free_string(s_child_lib); free_string(s_child_layer); free_string(s_root_layer);
    free_string(child_tl.library_name);
    free_string(root_tls[0].name);
    free_string(root_tls[1].name);
    free_string(root_tls[2].library_name);
    puts("OK");
    return 0;
}
"""
        out = compile_and_run(
            harness,
            [
                ROOT / "src/parts/flat.c",
                ROOT / "subprojects/libsys4/src/string.c",
                ROOT / "subprojects/libsys4/src/system.c",
            ],
            ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-lm"],
            sanitize=True,
        )
        self.assertEqual(out.strip(), "OK")

    def test_3_alpha_clipper_rejects_textureless_or_zero_dim_clipper(self):
        fn_aabb = extract_function("src/parts/render.c", "quad_screen_aabb")
        fn_clip = extract_function("src/parts/render.c", "get_alpha_clipper_info")
        harness = f"""
#include <assert.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <cglm/cglm.h>

#include "parts/parts_internal.h"

static struct parts_context ctx = {{0}};
struct parts_context *parts_current = &ctx;
uint64_t parts_render_gen = 1;
static struct parts g_clipper = {{0}};
static float g_scale_x = 1.0f, g_scale_y = 1.0f;

struct parts *parts_try_get(int no) {{ return no == 7 ? &g_clipper : NULL; }}
static void flush_flat_batch(void) {{}}
static void flush_quad_batch(void) {{}}
bool parts_build_construction_process(struct parts *p, struct parts_construction_process *c) {{
    (void)p; c->needs_build = false; return true;
}}
bool gfx_remap_texture(Texture *t) {{ return t && t->handle != 0; }}
void parts_world_matrix(struct parts *p, mat4 out) {{
    (void)p;
    glm_mat4_identity(out);
    glm_translate(out, (vec3){{ 100.0f, 50.0f, 0.0f }});
    glm_scale(out, (vec3){{ g_scale_x, g_scale_y, 1.0f }});
}}

{fn_aabb}
{fn_clip}

int main(void) {{
    GLuint tex = 999;
    vec4 *inv = NULL;
    float x0 = 0, x1 = 0, y0 = 0, y1 = 0;

    // 1. PARTS_FLAT clipper (non-zero w/h, texture.handle == 0) must return false!
    g_clipper.states[0].type = PARTS_FLAT;
    g_clipper.states[0].common.w = 1280;
    g_clipper.states[0].common.h = 720;
    g_clipper.states[0].common.texture.handle = 0;
    assert(get_alpha_clipper_info(7, &tex, &inv, &x0, &x1, &y0, &y1) == false);

    // 2. PARTS_UNINITIALIZED clipper (0x0, handle == 0) must return false (no NaN inv!).
    g_clipper.states[0].type = PARTS_UNINITIALIZED;
    g_clipper.states[0].common.w = 0;
    g_clipper.states[0].common.h = 0;
    assert(get_alpha_clipper_info(7, &tex, &inv, &x0, &x1, &y0, &y1) == false);

    // 3. Valid PARTS_CG clipper (handle == 42, 200x100) transitions cleanly even on same gen!
    g_clipper.states[0].type = PARTS_CG;
    g_clipper.states[0].common.w = 200;
    g_clipper.states[0].common.h = 100;
    g_clipper.states[0].common.texture.handle = 42;
    assert(get_alpha_clipper_info(7, &tex, &inv, &x0, &x1, &y0, &y1) == true);
    assert(tex == 42);
    assert(fabsf(x0 - 100.0f) < 1e-4f && fabsf(x1 - 300.0f) < 1e-4f);
    assert(fabsf(y0 - 50.0f) < 1e-4f && fabsf(y1 - 150.0f) < 1e-4f);
    assert(isfinite(inv[0][0]) && fabsf(inv[0][0] - (1.0f / 200.0f)) < 1e-5f);

    // 4. Real mask texture scaled to (0, 0) (wipe-in) still clips to empty AABB without NaN!
    parts_render_gen++;
    g_scale_x = 0.0f; g_scale_y = 0.0f;
    assert(get_alpha_clipper_info(7, &tex, &inv, &x0, &x1, &y0, &y1) == true);
    assert(x0 == x1 && y0 == y1);
    assert(isfinite(inv[0][0]) && isfinite(inv[3][0]));

    puts("OK");
    return 0;
}}
"""
        out = compile_and_run(harness, [], ["-lm"], sanitize=True)
        self.assertEqual(out.strip(), "OK")

    def test_4_disabled_checkbox_programmatic_check_vs_user_click(self):
        fn_set = extract_function("src/parts/widgets.c", "parts_widget_set_checked")
        fn_chk = extract_function("src/parts/widgets.c", "parts_widget_check")
        fn_pe_chk = extract_function("src/parts/widgets.c", "PE_CheckBoxChecked")
        fn_pe_is = extract_function("src/parts/widgets.c", "PE_IsCheckBoxChecked")
        harness = f"""
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

#include "parts/parts_internal.h"

static struct parts g_cb = {{0}};
static struct parts_widget g_w = {{0}};
static int g_msg_count = 0;
static int g_dirty_count = 0;
static int g_uc_notify_count = 0;

struct parts *parts_get(int no) {{ (void)no; return &g_cb; }}
struct parts *parts_try_get(int no) {{ (void)no; return &g_cb; }}
static struct parts_widget *checkbox(int no) {{ (void)no; return &g_w; }}
static struct parts *find_radio_button_box_parent(int child_no) {{ (void)child_no; return NULL; }}
struct parts_state *parts_display_state(struct parts *parts) {{
    if (parts->component_type == 1 && parts->widget && parts->widget->checked)
        return parts->widget->enabled ? &parts->widget->checked_states[parts->state] : &parts->widget->checked_disabled;
    return parts->widget && !parts->widget->enabled ? &parts->widget->disabled : &parts->states[parts->state];
}}
static void notify_uc_parent_display_state_changed(struct parts *p, Point o, Rectangle r) {{
    (void)p; (void)o; (void)r; g_uc_notify_count++;
}}
void parts_msg_push(struct parts *p, int t, const char *fmt, ...) {{
    (void)p; (void)t; (void)fmt; g_msg_count++;
}}
void parts_dirty(struct parts *p) {{ (void)p; g_dirty_count++; }}

{fn_set}
{fn_chk}
{fn_pe_chk}
{fn_pe_is}

int main(void) {{
    g_cb.no = 10;
    g_cb.component_type = 1;
    g_cb.widget = &g_w;
    g_w.enabled = false;
    g_w.checked = false;

    // 1. Disabled CheckBox blocks interactive user clicks (parts_widget_check).
    parts_widget_check(&g_cb, true);
    assert(g_w.checked == false);
    assert(g_msg_count == 0 && g_dirty_count == 0);
    assert(parts_display_state(&g_cb) == &g_w.disabled);

    // 2. Programmatic PE_CheckBoxChecked(10, true) lights up disabled indicator LED!
    PE_CheckBoxChecked(10, true);
    assert(PE_IsCheckBoxChecked(10) == true);
    assert(g_msg_count == 1 && g_dirty_count == 1 && g_uc_notify_count == 1);
    assert(parts_display_state(&g_cb) == &g_w.checked_disabled);

    // 3. Programmatic PE_CheckBoxChecked(10, false) turns disabled indicator LED back off!
    PE_CheckBoxChecked(10, false);
    assert(PE_IsCheckBoxChecked(10) == false);
    assert(g_msg_count == 2 && g_dirty_count == 2 && g_uc_notify_count == 2);
    assert(parts_display_state(&g_cb) == &g_w.disabled);

    // 4. Enabled CheckBox responds normally to interactive parts_widget_check.
    g_w.enabled = true;
    parts_widget_check(&g_cb, true);
    assert(PE_IsCheckBoxChecked(10) == true);
    assert(parts_display_state(&g_cb) == &g_w.checked_states[0]);

    puts("OK");
    return 0;
}}
"""
        out = compile_and_run(harness, [], [], sanitize=True)
        self.assertEqual(out.strip(), "OK")

    def test_5_flat_disabled_layers_save_load_roundtrip(self):
        save_src = (ROOT / "src/parts/save.c").read_text(encoding="utf-8")
        native_src = (ROOT / "src/parts/save_native.inc").read_text(encoding="utf-8")
        rsm_src = (ROOT / "src/savedata_pc_rsm.inc").read_text(encoding="utf-8")
        self.assertIn("#define CURRENT_SAVE_VERSION 43", save_src)
        self.assertIn("&& state->flat.nr_disabled_layers == 0;", native_src)
        self.assertIn("if (r.err || version < 12 || version > 43)", rsm_src)
        self.assertIn("if (r.err || version < 32 || version > 43 || total_size != a->nr_slots)", rsm_src)
        self.assertIn("if (r->err || nr_disabled < 0 || nr_disabled > 4096 || nr_disabled != 0)", rsm_src)

        extracted = "\n\n".join(
            extract_function("src/parts/save.c", fn)
            for fn in (
                "save_flat_key_graphic",
                "load_flat_key_graphic",
                "save_flat_layer_state",
                "load_flat_layer_state",
                "apply_flat_disabled_layers",
                "save_parts_flat",
                "load_parts_flat",
            )
        )
        harness = f"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <cglm/cglm.h>

#include "parts.h"
#include "parts_internal.h"
#include "system4/string.h"
#include "vm/page.h"
#include "iarray.h"
#include "xsystem4.h"

bool game_ixseal = false;
bool sys4_text_is_gbk = false;
static struct parts g_src_part;
static struct parts g_dst_part;
static struct parts *g_active_part = &g_src_part;
static struct flat g_asset;

struct parts *parts_get(int no) {{ (void)no; return g_active_part; }}
struct parts *parts_try_get(int no) {{ (void)no; return g_active_part; }}
struct parts_flat *parts_get_flat(struct parts *parts, int state) {{
    parts->states[state].type = PARTS_FLAT;
    return &parts->states[state].flat;
}}
void parts_dirty(struct parts *parts) {{ (void)parts; }}

// Stub parts_flat_load so load_parts_flat attaches our synthetic FLAT asset cleanly
// without colliding with flat.c's real parts_flat_load symbol.
static bool test_parts_flat_load(struct parts *parts, struct parts_flat *f, struct string *filename) {{
    (void)parts;
    if (f->disabled_layers) {{
        for (size_t i = 0; i < f->nr_disabled_layers; i++)
            if (f->disabled_layers[i]) free_string(f->disabled_layers[i]);
        free(f->disabled_layers);
    }}
    if (f->root_state) parts_flat_layer_state_free(f->root_state);
    if (f->name) free_string(f->name);
    memset(f, 0, sizeof(*f));
    if (!filename) return false;
    f->name = string_dup(filename);
    f->flat = &g_asset;
    f->end_frame = 20;
    f->fps_rate = 1.0f;
    f->root_state = parts_flat_layer_state_new(g_asset.nr_timelines);
    return true;
}}

#define parts_flat_load test_parts_flat_load
{extracted}
#undef parts_flat_load

int main(void) {{
    struct string *s_name = make_string("skill_led.flat", 14);
    struct string *s_child_lib = make_string("child_tl", 8);
    struct string *s_child_layer = make_string("SKILL_LED_OFF", 13);
    struct string *s_root_layer = make_string("ROOT_HIDE", 9);

    struct flat_key_data_graphic child_keys[20];
    memset(child_keys, 0, sizeof(child_keys));
    struct flat_timeline child_tl = {{
        .name = s_child_layer,
        .library_name = make_string("dummy_cg", 8),
        .type = FLAT_TIMELINE_GRAPHIC,
        .begin_frame = 0,
        .frame_count = 20,
        .graphic = {{ .count = 20, .keys = child_keys }},
    }};
    struct flat_library libs[1] = {{{{
        .name = s_child_lib,
        .type = FLAT_LIB_TIMELINE,
        .timeline = {{ .timelines = &child_tl, .nr_timelines = 1 }},
    }}}};
    struct flat_key_data_graphic root_child_keys[16];
    memset(root_child_keys, 0, sizeof(root_child_keys));
    struct flat_timeline root_tls[2] = {{
        {{
            .name = make_string("child_holder", 12),
            .library_name = s_child_lib,
            .type = FLAT_TIMELINE_GRAPHIC,
            .begin_frame = 5,
            .frame_count = 16,
            .graphic = {{ .count = 16, .keys = root_child_keys }},
        }},
        {{
            .name = s_root_layer,
            .library_name = make_string("missing", 7),
            .type = FLAT_TIMELINE_GRAPHIC,
            .begin_frame = 0,
            .frame_count = 21,
            .graphic = {{ .count = 0, .keys = NULL }},
        }},
    }};
    g_asset = (struct flat){{
        .hdr = {{ .fps = 25 }},
        .nr_timelines = 2,
        .timelines = root_tls,
        .nr_libraries = 1,
        .libraries = libs,
    }};

    // 1. Disable an unallocated nested child layer + root layer on src_part (at frame 0, child is NULL).
    g_active_part = &g_src_part;
    g_src_part.states[0].type = PARTS_FLAT;
    struct parts_flat *src = &g_src_part.states[0].flat;
    assert(test_parts_flat_load(&g_src_part, src, s_name));
    PE_SetFlatEnableLayer(0, s_child_layer, false, 1);
    PE_SetFlatEnableLayer(0, s_root_layer, false, 1);
    assert(src->root_state->children[0] == NULL);
    assert(src->nr_disabled_layers == 2);

    // 2. Serialize via v43 save_parts_flat and deserialize into fresh g_dst_part.
    struct iarray_writer w;
    iarray_init_writer(&w, "FLAT");
    save_parts_flat(&w, src);

    struct page *page = calloc(1, sizeof(*page) + w.size * sizeof(union vm_value));
    page->nr_vars = w.size;
    for (size_t i = 0; i < w.size; i++) page->values[i].i = w.data[i];
    struct iarray_reader r;
    iarray_init_reader(&r, page, "FLAT");
    g_active_part = &g_dst_part;
    g_dst_part.states[0].type = PARTS_FLAT;
    struct parts_flat *dst = &g_dst_part.states[0].flat;
    load_parts_flat(&r, &g_dst_part, dst, 43);
    assert(!r.error);
    assert(dst->nr_disabled_layers == 2);
    assert(dst->root_state->disabled_timelines[1] == true);
    assert(PE_IsFlatEnableLayer(0, s_child_layer, 1) == false);
    assert(PE_IsFlatEnableLayer(0, s_root_layer, 1) == false);

    // 3. After load, seeking forward allocates children[0] for the first time — disabled_layers MUST apply!
    PE_GoFramePartsFlat(0, 10, 1);
    parts_flat_update(dst, 0);
    assert(dst->root_state->children[0] != NULL);
    assert(dst->root_state->children[0]->disabled_timelines[0] == true);
    assert(PE_IsFlatEnableLayer(0, s_child_layer, 1) == false);

    // 4. v42 backwards compatibility: loads cleanly with nr_disabled_layers == 0.
    struct parts g_v42_part = {{0}};
    g_v42_part.states[0].type = PARTS_FLAT;
    struct iarray_reader r42;
    iarray_init_reader(&r42, page, "FLAT");
    load_parts_flat(&r42, &g_v42_part, &g_v42_part.states[0].flat, 42);
    assert(!r42.error);
    assert(g_v42_part.states[0].flat.nr_disabled_layers == 0);

    // 5. Out-of-range nr_disabled (> 4096) flags reader error cleanly without OOM/crash.
    struct iarray_writer bad_w;
    iarray_init_writer(&bad_w, "FLAT");
    save_parts_flat(&bad_w, &g_v42_part.states[0].flat);
    // Overwrite final nr_disabled slot (0) with 99999.
    bad_w.data[bad_w.size - 1] = 99999;
    struct page *bad_page = calloc(1, sizeof(*bad_page) + bad_w.size * sizeof(union vm_value));
    bad_page->nr_vars = bad_w.size;
    for (size_t i = 0; i < bad_w.size; i++) bad_page->values[i].i = bad_w.data[i];
    struct iarray_reader r_bad;
    iarray_init_reader(&r_bad, bad_page, "FLAT");
    struct parts g_bad_part = {{0}};
    g_bad_part.states[0].type = PARTS_FLAT;
    load_parts_flat(&r_bad, &g_bad_part, &g_bad_part.states[0].flat, 43);
    assert(r_bad.error != 0);

    // Cleanup
    test_parts_flat_load(&g_src_part, src, NULL);
    test_parts_flat_load(&g_dst_part, dst, NULL);
    test_parts_flat_load(&g_v42_part, &g_v42_part.states[0].flat, NULL);
    test_parts_flat_load(&g_bad_part, &g_bad_part.states[0].flat, NULL);
    free(page);
    free(bad_page);
    free(w.data);
    free(bad_w.data);
    free_string(s_name);
    free_string(s_child_lib);
    free_string(s_child_layer);
    free_string(s_root_layer);
    free_string(child_tl.library_name);
    free_string(root_tls[0].name);
    free_string(root_tls[1].library_name);
    puts("OK");
    return 0;
}}
"""
        out = compile_and_run(
            harness,
            [
                ROOT / "src/parts/flat.c",
                ROOT / "src/hll/iarray.c",
                ROOT / "subprojects/libsys4/src/string.c",
                ROOT / "subprojects/libsys4/src/system.c",
            ],
            ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-lm"],
            sanitize=True,
        )
        self.assertEqual(out.strip(), "OK")


if __name__ == "__main__":
    unittest.main()
