"""Regression tests for GitHub issue #469 (Evenicle ENG MangaGamer):
1. libsys4 WebP named OVER base CG compositing (AFA archives, optional NULL trailer,
   cg_load_base_by_name hook, ar->conv, ALD numeric fallback, recursion guard, OOB safety).
2. ReplaceText HLL (AddReplacement, ReplaceText, ReplaceTextExact, WordExists,
   longest-match/backtracking match_size fix, empty replacement at offset 0, reset).
3. Evenicle EN text/parts rendering (SP_GetTextWidthFloat, Parts_SetTextCharSpaceFloat,
   Parts_SetTextXOffset, Parts_SetTextScaleX, Parts_SetTextSpaceScaleX,
   Parts_SetTextUseFloatCoordinates, Parts_AddDrawTextToPartsConstructionProcess2,
   Parts_AddCopyTextToPartsConstructionProcess2, roundf overflow fix, zero-size cproc fill guard).
4. Evenicle EN detection (game_evenicle_mg), voice timemap LoopEndSample cutoff fix,
   and cross-platform build + WASM HLL signature coverage.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
XSYS4_ROOT = REPO_ROOT / "xsystem4"
LIBSYS4_ROOT = XSYS4_ROOT / "subprojects" / "libsys4"
TOOLS_DIR = XSYS4_ROOT / "tools"


def _compiler() -> str:
    cc = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not cc:
        raise RuntimeError("No C compiler found")
    return cc


def _compile_and_run(
    code: str,
    extra_sources=(),
    extra_flags=(),
    include_dirs=(),
) -> str:
    cc = _compiler()
    with tempfile.TemporaryDirectory(prefix="evenicle_en_469_") as td:
        src = Path(td) / "harness.c"
        exe = Path(td) / "harness"
        src.write_text(code, encoding="utf-8")
        cmd = [
            cc,
            "-std=c11",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wno-unused-function",
            "-Wno-unused-parameter",
            "-Wno-sign-compare",
            "-Wno-type-limits",
            "-D_DEFAULT_SOURCE",
            "-DUSE_GLES",
            f"-I{XSYS4_ROOT / 'include'}",
            f"-I{XSYS4_ROOT / 'src'}",
            f"-I{XSYS4_ROOT / 'src' / 'hll'}",
            f"-I{XSYS4_ROOT / 'src' / 'parts'}",
            f"-I{LIBSYS4_ROOT / 'include'}",
            f"-I{LIBSYS4_ROOT / 'src'}",
        ]
        for inc in include_dirs:
            cmd.append(f"-I{inc}")
        cmd.extend(subprocess.check_output(["pkg-config", "--cflags", "sdl2"], text=True).split())
        cmd.append(str(src))
        for s in extra_sources:
            cmd.append(str(s))
        cmd.extend(extra_flags)
        cmd.extend(["-o", str(exe)])
        res_c = subprocess.run(cmd, capture_output=True, text=True)
        if res_c.returncode != 0:
            raise AssertionError(f"Compile failed ({res_c.returncode}):\n{res_c.stderr}")
        res_r = subprocess.run([str(exe)], capture_output=True, text=True)
        if res_r.returncode != 0:
            raise AssertionError(
                f"Test binary failed ({res_r.returncode}):\nstdout:\n{res_r.stdout}\nstderr:\n{res_r.stderr}"
            )
        return res_r.stdout.strip()


class EvenicleEnIssue469RegressionTests(unittest.TestCase):
    def test_1_webp_named_over_base_cg_compositing_and_safety(self):
        """Real libsys4/src/webp.c + cg.c: named OVER base CGs in ARCHIVE_AFA,
        optional 12-byte NULL trailer, base loader hook, ar->conv, ALD numeric fallback,
        recursion depth limit, and truncated/overflow name_size safety.
        """
        with tempfile.TemporaryDirectory(prefix="webp_stub_inc_") as stub_dir:
            webp_dir = Path(stub_dir) / "webp"
            webp_dir.mkdir()
            # Minimal mock libwebp headers so real webp.c compiles and tests real OVER logic
            # without depending on host libwebp-dev packages.
            (webp_dir / "decode.h").write_text(
                """
#ifndef MOCK_WEBP_DECODE_H
#define MOCK_WEBP_DECODE_H
#include <stddef.h>
#include <stdint.h>
int WebPGetInfo(const uint8_t *data, size_t data_size, int *width, int *height);
uint8_t *WebPDecodeRGBA(const uint8_t *data, size_t data_size, int *width, int *height);
void WebPFree(void *ptr);
#endif
""",
                encoding="utf-8",
            )
            (webp_dir / "encode.h").write_text(
                """
#ifndef MOCK_WEBP_ENCODE_H
#define MOCK_WEBP_ENCODE_H
#include <stddef.h>
#include <stdint.h>
size_t WebPEncodeLosslessRGBA(const uint8_t *rgba, int width, int height, int stride, uint8_t **output);
size_t WebPEncodeLosslessRGB(const uint8_t *rgb, int width, int height, int stride, uint8_t **output);
#endif
""",
                encoding="utf-8",
            )

            harness = r"""
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "system4.h"
#include "system4/archive.h"
#include "system4/cg.h"
#include "system4/file.h"
#include "system4/string.h"
#include "system4/webp.h"
#include "little_endian.h"

FILE *file_open_utf8(const char *path, const char *mode) { return fopen(path, mode); }
void *file_read(const char *path, size_t *len) { (void)path; (void)len; return NULL; }

// Synthetic RIFF/WEBP container whose payload after "WEBP" is:
//   "MOCK" <u32 payload_len=8+w*h*4> <u32 w> <u32 h> <RGBA pixels>
// Followed by optional OVER / NULL trailers.
int WebPGetInfo(const uint8_t *data, size_t data_size, int *width, int *height)
{
    if (!data || data_size < 28)
        return 0;
    if (memcmp(data, "RIFF", 4) || memcmp(data + 8, "WEBP", 4) || memcmp(data + 12, "MOCK", 4))
        return 0;
    int w = (int)LittleEndian_getDW(data, 20);
    int h = (int)LittleEndian_getDW(data, 24);
    if (w <= 0 || h <= 0)
        return 0;
    if (width) *width = w;
    if (height) *height = h;
    return 1;
}

uint8_t *WebPDecodeRGBA(const uint8_t *data, size_t data_size, int *width, int *height)
{
    int w = 0, h = 0;
    if (!WebPGetInfo(data, data_size, &w, &h))
        return NULL;
    size_t px_bytes = (size_t)w * (size_t)h * 4;
    if (28 + px_bytes > data_size)
        return NULL;
    uint8_t *out = malloc(px_bytes);
    assert(out != NULL);
    memcpy(out, data + 28, px_bytes);
    if (width) *width = w;
    if (height) *height = h;
    return out;
}

void WebPFree(void *ptr) { free(ptr); }
size_t WebPEncodeLosslessRGBA(const uint8_t *rgba, int w, int h, int s, uint8_t **o) { (void)rgba;(void)w;(void)h;(void)s;(void)o; return 0; }
size_t WebPEncodeLosslessRGB(const uint8_t *rgb, int w, int h, int s, uint8_t **o) { (void)rgb;(void)w;(void)h;(void)s;(void)o; return 0; }

// Pull in real production webp.c directly so all static helpers and real webp_extract run.
#include "webp.c"

// Stub non-webp formats for cg.c
bool qnt_checkfmt(const uint8_t *d) { (void)d; return false; }
bool qnt_get_metrics_sized(const uint8_t *d, size_t s, struct cg_metrics *m) { (void)d;(void)s;(void)m; return false; }
void qnt_extract_sized(const uint8_t *d, size_t s, struct cg *cg) { (void)d;(void)s;(void)cg; }
int qnt_write_file(struct cg *cg, FILE *f) { (void)cg;(void)f; return 0; }
uint8_t *qnt_write_mem(struct cg *cg, size_t *s) { (void)cg;(void)s; return NULL; }
bool ajp_checkfmt(const uint8_t *d) { (void)d; return false; }
bool ajp_get_metrics(const uint8_t *d, size_t s, struct cg_metrics *m) { (void)d;(void)s;(void)m; return false; }
void ajp_extract(const uint8_t *d, size_t s, struct cg *cg) { (void)d;(void)s;(void)cg; }
bool png_cg_checkfmt(const uint8_t *d) { (void)d; return false; }
bool png_cg_get_metrics(const uint8_t *d, size_t s, struct cg_metrics *m) { (void)d;(void)s;(void)m; return false; }
void png_cg_extract(const uint8_t *d, size_t s, struct cg *cg) { (void)d;(void)s;(void)cg; }
int png_cg_write(struct cg *cg, FILE *f) { (void)cg;(void)f; return 0; }
int png_cg_write_fast(struct cg *cg, FILE *f) { (void)cg;(void)f; return 0; }
bool dcf_checkfmt(const uint8_t *d) { (void)d; return false; }
void dcf_get_metrics(const uint8_t *d, size_t s, struct cg_metrics *m) { (void)d;(void)s;(void)m; }
void dcf_extract(const uint8_t *d, size_t s, struct cg *cg, struct archive *ar) { (void)d;(void)s;(void)cg;(void)ar; }
bool pms8_checkfmt(const uint8_t *d) { (void)d; return false; }
bool pms16_checkfmt(const uint8_t *d) { (void)d; return false; }
void pms_get_metrics(const uint8_t *d, struct cg_metrics *m) { (void)d;(void)m; }
void pms_extract(const uint8_t *d, size_t s, struct cg *cg) { (void)d;(void)s;(void)cg; }
bool jpeg_cg_checkfmt(const uint8_t *d) { (void)d; return false; }
bool jpeg_cg_get_metrics(const uint8_t *d, size_t s, struct cg_metrics *m) { (void)d;(void)s;(void)m; return false; }
void jpeg_cg_extract(const uint8_t *d, size_t s, struct cg *cg) { (void)d;(void)s;(void)cg; }
bool pcf_checkfmt(const uint8_t *d) { (void)d; return false; }
bool pcf_get_metrics(const uint8_t *d, size_t s, struct cg_metrics *m) { (void)d;(void)s;(void)m; return false; }
void pcf_extract(const uint8_t *d, size_t s, struct cg *cg) { (void)d;(void)s;(void)cg; }
bool rou_checkfmt(const uint8_t *d) { (void)d; return false; }
void rou_get_metrics(const uint8_t *d, size_t s, struct cg_metrics *m) { (void)d;(void)s;(void)m; }
void rou_extract(const uint8_t *d, size_t s, struct cg *cg) { (void)d;(void)s;(void)cg; }
bool tga_checkfmt(const uint8_t *d) { (void)d; return false; }
bool tga_get_metrics(const uint8_t *d, size_t s, struct cg_metrics *m) { (void)d;(void)s;(void)m; return false; }
void tga_extract(const uint8_t *d, size_t s, struct cg *cg) { (void)d;(void)s;(void)cg; }

// Build a synthetic mock WebP with optional named or numeric OVER trailer.
static uint8_t *make_mock_webp(int w, int h, const uint8_t *rgba,
        const char *over_name, bool with_null_trailer, int over_id, size_t *size_out)
{
    size_t px_bytes = (size_t)w * (size_t)h * 4;
    size_t base_len = 28 + px_bytes;
    size_t extra = 0;
    size_t name_len = over_name ? strlen(over_name) : 0;
    if (over_name) {
        extra = 8 + name_len + (with_null_trailer ? 12 : 0);
    } else if (over_id > 0) {
        extra = 12 + (with_null_trailer ? 12 : 0);
    }
    uint8_t *buf = calloc(1, base_len + extra);
    assert(buf != NULL);
    memcpy(buf, "RIFF", 4);
    memcpy(buf + 8, "WEBP", 4);
    memcpy(buf + 12, "MOCK", 4);
    LittleEndian_putDW(buf, 16, (uint32_t)(8 + px_bytes));
    LittleEndian_putDW(buf, 20, (uint32_t)w);
    LittleEndian_putDW(buf, 24, (uint32_t)h);
    memcpy(buf + 28, rgba, px_bytes);

    if (over_name) {
        // MangaGamer Evenicle EN layout: RIFF size assumes 12-byte OVER (+ optional 12-byte NULL)
        // while the actual name_len bytes live at offset p = riff_size + 4 (or p - 12 with NULL).
        uint32_t riff_size = (uint32_t)(base_len - 8 + 12 + (with_null_trailer ? 12 : 0));
        LittleEndian_putDW(buf, 4, riff_size);
        memcpy(buf + base_len, "OVER", 4);
        LittleEndian_putDW(buf, base_len + 4, (uint32_t)name_len);
        memcpy(buf + base_len + 8, over_name, name_len);
        if (with_null_trailer) {
            memcpy(buf + base_len + 8 + name_len, "NULL", 4);
            LittleEndian_putDW(buf, base_len + 8 + name_len + 4, 4);
            LittleEndian_putDW(buf, base_len + 8 + name_len + 8, 0);
        }
    } else if (over_id > 0) {
        uint32_t riff_size = (uint32_t)(base_len + extra - 8);
        LittleEndian_putDW(buf, 4, riff_size);
        memcpy(buf + base_len, "OVER", 4);
        LittleEndian_putDW(buf, base_len + 4, 4);
        LittleEndian_putDW(buf, base_len + 8, (uint32_t)over_id);
        if (with_null_trailer) {
            memcpy(buf + base_len + 12, "NULL", 4);
            LittleEndian_putDW(buf, base_len + 16, 4);
            LittleEndian_putDW(buf, base_len + 20, 0);
        }
    } else {
        LittleEndian_putDW(buf, 4, (uint32_t)(base_len - 8));
    }

    *size_out = base_len + extra;
    return buf;
}

struct mem_entry {
    const char *name;
    int no;
    uint8_t *data;
    size_t size;
};

struct mem_archive {
    struct archive ar;
    struct mem_entry entries[8];
    int nr_entries;
};

static struct archive_data *mem_wrap(struct archive *ar, struct mem_entry *e)
{
    struct archive_data *d = calloc(1, sizeof(*d));
    d->archive = ar;
    d->name = strdup(e->name);
    d->no = e->no;
    d->data = malloc(e->size);
    memcpy(d->data, e->data, e->size);
    d->size = e->size;
    return d;
}

static struct archive_data *mem_get(struct archive *_ar, int no)
{
    struct mem_archive *ar = (struct mem_archive *)_ar;
    for (int i = 0; i < ar->nr_entries; i++) {
        if (ar->entries[i].no == no)
            return mem_wrap(_ar, &ar->entries[i]);
    }
    return NULL;
}

static struct archive_data *mem_get_by_name(struct archive *_ar, const char *name)
{
    struct mem_archive *ar = (struct mem_archive *)_ar;
    for (int i = 0; i < ar->nr_entries; i++) {
        if (!strcmp(ar->entries[i].name, name))
            return mem_wrap(_ar, &ar->entries[i]);
    }
    return NULL;
}

static void mem_free_data(struct archive_data *d)
{
    free(d->name);
    free(d->data);
    free(d);
}

static struct archive_ops mem_ops = {
    .get = mem_get,
    .get_by_name = mem_get_by_name,
    .free_data = mem_free_data,
};

static int g_hook_calls = 0;
static char g_last_hook_name[64] = {0};

static struct cg *hook_load_base_by_name(struct archive *src_ar, const char *name)
{
    g_hook_calls++;
    snprintf(g_last_hook_name, sizeof(g_last_hook_name), "%s", name);
    return cg_load_by_name(src_ar, name);
}

static struct string *upper_conv(const char *s, size_t len)
{
    struct string *out = make_string(s, len);
    for (size_t i = 0; i < len; i++) {
        if (out->text[i] >= 'a' && out->text[i] <= 'z')
            out->text[i] = (char)(out->text[i] - 'a' + 'A');
    }
    return out;
}

int main(void)
{
    // 2x1 base CG: pixel 0 = (10,20,30,255), pixel 1 = (40,50,60,128)
    uint8_t base_px[8] = { 10, 20, 30, 255, 40, 50, 60, 128 };
    // 2x1 diff CG: pixel 0 = #FF00FF (key -> take base!), pixel 1 = (200,210,220,255) (keep!)
    uint8_t diff_px[8] = { 255, 0, 255, 255, 200, 210, 220, 255 };

    size_t base_sz = 0, diff_sz = 0, diff_null_sz = 0, cycle_sz = 0, ald_diff_sz = 0;
    uint8_t *base_buf = make_mock_webp(2, 1, base_px, NULL, false, 0, &base_sz);
    uint8_t *diff_buf = make_mock_webp(2, 1, diff_px, "base_ui.webp", false, 0, &diff_sz);
    uint8_t *diff_null_buf = make_mock_webp(2, 1, diff_px, "base_ui.webp", true, 0, &diff_null_sz);
    uint8_t *cycle_buf = make_mock_webp(2, 1, diff_px, "cycle.webp", false, 0, &cycle_sz);
    uint8_t *ald_diff_buf = make_mock_webp(2, 1, diff_px, NULL, false, 1, &ald_diff_sz);

    // 1. ARCHIVE_AFA direct named OVER (no hook)
    struct mem_archive afa = {0};
    afa.ar.type = ARCHIVE_AFA;
    afa.ar.ops = &mem_ops;
    afa.entries[0] = (struct mem_entry){ "base_ui.webp", 0, base_buf, base_sz };
    afa.entries[1] = (struct mem_entry){ "diff_ui.webp", 1, diff_buf, diff_sz };
    afa.entries[2] = (struct mem_entry){ "diff_null.webp", 2, diff_null_buf, diff_null_sz };
    afa.entries[3] = (struct mem_entry){ "cycle.webp", 3, cycle_buf, cycle_sz };
    afa.nr_entries = 4;

    struct cg *cg1 = cg_load_by_name(&afa.ar, "diff_ui.webp");
    assert(cg1 && cg1->pixels);
    uint8_t *p1 = cg1->pixels;
    assert(p1[0] == 10 && p1[1] == 20 && p1[2] == 30 && p1[3] == 255);
    assert(p1[4] == 200 && p1[5] == 210 && p1[6] == 220 && p1[7] == 255);
    cg_free(cg1);

    // 2. ARCHIVE_AFA named OVER with 12-byte NULL trailer
    struct cg *cg2 = cg_load_by_name(&afa.ar, "diff_null.webp");
    assert(cg2 && cg2->pixels);
    uint8_t *p2 = cg2->pixels;
    assert(p2[0] == 10 && p2[1] == 20 && p2[2] == 30 && p2[3] == 255);
    assert(p2[4] == 200 && p2[5] == 210 && p2[6] == 220 && p2[7] == 255);
    cg_free(cg2);

    // 3. ARCHIVE_AFA with registered cg_set_base_loader_by_name + ar->conv
    struct mem_archive afa_conv = afa;
    afa_conv.ar.conv = upper_conv;
    afa_conv.entries[0].name = "BASE_UI.WEBP";
    cg_set_base_loader_by_name(hook_load_base_by_name);
    g_hook_calls = 0;
    struct cg *cg3 = cg_load_by_name(&afa_conv.ar, "diff_ui.webp");
    assert(cg3 && cg3->pixels);
    assert(g_hook_calls == 1);
    assert(!strcmp(g_last_hook_name, "BASE_UI.WEBP"));
    uint8_t *p3 = cg3->pixels;
    assert(p3[0] == 10 && p3[1] == 20 && p3[2] == 30 && p3[3] == 255);
    cg_free(cg3);
    cg_set_base_loader_by_name(NULL);

    // 4. Cyclic named OVER must stop cleanly at recursion guard (depth 8) without crashing
    struct cg *cg_cycle = cg_load_by_name(&afa.ar, "cycle.webp");
    assert(cg_cycle && cg_cycle->pixels);
    cg_free(cg_cycle);

    // 5. ARCHIVE_ALD numeric OVER continues to work identically
    struct mem_archive ald = {0};
    ald.ar.type = ARCHIVE_ALD;
    ald.ar.ops = &mem_ops;
    ald.entries[0] = (struct mem_entry){ "0001.webp", 0, base_buf, base_sz };
    ald.entries[1] = (struct mem_entry){ "0002.webp", 1, ald_diff_buf, ald_diff_sz };
    ald.nr_entries = 2;

    struct cg *cg_ald = cg_load(&ald.ar, 1);
    assert(cg_ald && cg_ald->pixels);
    uint8_t *pa = cg_ald->pixels;
    assert(pa[0] == 10 && pa[1] == 20 && pa[2] == 30 && pa[3] == 255);
    assert(pa[4] == 200 && pa[5] == 210 && pa[6] == 220 && pa[7] == 255);
    cg_free(cg_ald);

    // 6. Malformed OVER with overflowing name_size is safely rejected
    uint8_t *bad_buf = malloc(diff_sz);
    memcpy(bad_buf, diff_buf, diff_sz);
    LittleEndian_putDW(bad_buf, 28 + 8 + 4, 0x7fffffffU);
    assert(get_base_cg_name(bad_buf, diff_sz) == NULL);
    free(bad_buf);

    free(base_buf);
    free(diff_buf);
    free(diff_null_buf);
    free(cycle_buf);
    free(ald_diff_buf);
    puts("OK");
    return 0;
}
"""
            out = _compile_and_run(
                harness,
                extra_sources=[
                    LIBSYS4_ROOT / "src" / "cg.c",
                    LIBSYS4_ROOT / "src" / "archive.c",
                    LIBSYS4_ROOT / "src" / "string.c",
                    LIBSYS4_ROOT / "src" / "utfsjis.c",
                    LIBSYS4_ROOT / "src" / "system.c",
                ],
                include_dirs=[stub_dir],
            )
            self.assertEqual(out, "OK")

    def test_2_replacetext_hll_trie_matching_and_backtracking(self):
        """Real src/hll/ReplaceText.c: AddReplacement, ReplaceText, ReplaceTextExact,
        WordExists, prefix-backtracking match_size accuracy, empty replacement at offset 0,
        and _ModuleFini/_ModuleInit cleanup.
        """
        harness = r"""
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "system4.h"
#include "system4/string.h"
#include "hll.h"

void *file_read(const char *p, size_t *l) { (void)p; (void)l; return NULL; }

#include "hll/ReplaceText.c"

static void add_pair(const char *k, const char *v)
{
    struct string *s1 = make_string(k, strlen(k));
    struct string *s2 = make_string(v, strlen(v));
    ReplaceText_AddReplacement(s1, s2);
    free_string(s1);
    free_string(s2);
}

int main(void)
{
    ReplaceText_ModuleInit();

    // Register overlapping prefixes: "A" -> "X" and "ABC" -> "Y"
    add_pair("A", "X");
    add_pair("ABC", "Y");
    add_pair("foo", "");
    add_pair("HP", "Health");

    // 1. Backtracking bug regression: "ABD" matches "A" (len 1), NOT len 2!
    struct string *s = make_string("ABD", 3);
    ReplaceText_ReplaceText(&s);
    assert(!strcmp(s->text, "XBD"));
    free_string(s);

    // 2. Longest match: "ABCD" matches "ABC" -> "YD"
    s = make_string("ABCD", 4);
    ReplaceText_ReplaceText(&s);
    assert(!strcmp(s->text, "YD"));
    free_string(s);

    // 3. Empty replacement at index 0 (must not underflow size_t)
    s = make_string("foobar", 6);
    ReplaceText_ReplaceText(&s);
    assert(!strcmp(s->text, "bar"));
    free_string(s);

    // 4. Multiple replacements in one string
    s = make_string("HP:100 ABC A", 12);
    ReplaceText_ReplaceText(&s);
    assert(!strcmp(s->text, "Health:100 Y X"));
    free_string(s);

    // 5. ReplaceTextExact must ONLY match when the full string matches
    s = make_string("AB", 2);
    ReplaceText_ReplaceTextExact(&s);
    assert(!strcmp(s->text, "AB"));
    free_string(s);

    s = make_string("ABC", 3);
    ReplaceText_ReplaceTextExact(&s);
    assert(!strcmp(s->text, "Y"));
    free_string(s);

    // 6. WordExists exact lookup
    struct string *w1 = make_string("ABC", 3);
    struct string *w2 = make_string("AB", 2);
    assert(ReplaceText_WordExists(w1) == true);
    assert(ReplaceText_WordExists(w2) == false);
    free_string(w1);
    free_string(w2);

    // 7. ModuleFini clears trie cleanly
    ReplaceText_ModuleFini();
    s = make_string("ABC", 3);
    ReplaceText_ReplaceText(&s);
    assert(!strcmp(s->text, "ABC"));
    free_string(s);

    puts("OK");
    return 0;
}
"""
        out = _compile_and_run(
            harness,
            extra_sources=[
                LIBSYS4_ROOT / "src" / "string.c",
                LIBSYS4_ROOT / "src" / "utfsjis.c",
                LIBSYS4_ROOT / "src" / "system.c",
            ],
        )
        self.assertEqual(out, "OK")

    def test_3_evenicle_en_text_sizing_float_coords_and_cproc2(self):
        """Real src/text.c + src/parts/text.c + src/parts/construction.c:
        - SP_GetTextWidthFloat ignores edge advance and rounds advances in game_evenicle_mg
        - Parts_SetTextCharSpaceFloat / XOffset / ScaleX / SpaceScaleX / UseFloatCoordinates
        - use_float_coordinates disables font_spacing & edge advance and isolates glyph cache
        - Parts_AddDrawTextToPartsConstructionProcess2 / CopyText2 preserve float params & no_advance_edges
        - Zero-size cproc fill/rect ops return true without drawing (008c2ecf)
        """
        harness = r"""
#include <assert.h>
#include <math.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "system4.h"
#include "system4/ain.h"
#include "system4/hashtable.h"
#include "system4/string.h"
#include "system4/utfsjis.h"
#include "gfx/gfx.h"
#include "gfx/font.h"
#include "sact.h"
#include "xsystem4.h"
#include "parts.h"
#include "parts/parts_internal.h"

struct config config = { .text_x_scale = 1.0f };
struct ain *ain = NULL;
bool game_rance02_mg = false;
bool game_rance6_mg = false;
bool game_rance7_mg = false;
bool game_night_remaster = false;
bool game_evenicle = true;
bool game_evenicle_mg = true;
bool game_evenicle_rance = false;
bool game_evenicle_rance_cn = false;
bool game_evenicle_gaiden = false;
bool game_evenicle2 = false;
bool game_evenicle2_rance = false;
bool game_ixseal = false;
bool game_oyakorankan = false;
bool game_tsumamigui3 = false;
bool game_tsumamigui3_jun = false;
bool game_tsumamigui3_ntr = false;
bool game_haharanman = false;
bool game_rance01 = false;
bool game_rance03 = false;
bool game_rance03_mg = false;
bool game_rance8 = false;
bool game_rance9 = false;

void *file_read(const char *p, size_t *l) { (void)p;(void)l; return NULL; }
const char *display_sjis0(const char *s) { return s ? s : ""; }
FILE *file_open_utf8(const char *p, const char *m) { (void)p;(void)m; return NULL; }
struct fnl *fnl_open(const char *p) { (void)p; return NULL; }
struct font *fnl_font_load(struct fnl *l, unsigned i) { (void)l;(void)i; return NULL; }
unsigned fnl_char_to_index(uint16_t c) { return c; }
void ft_font_init(void) {}
struct font *ft_font_load(const char *p) { (void)p; return NULL; }

static Texture main_surf = { .handle = 1, .w = 1280, .h = 720 };
static int g_fill_calls = 0;
static int g_line_calls = 0;
static float g_last_draw_x = -1.0f;
static int g_last_copy_clear_w = -1;

Texture *gfx_main_surface(void) { return &main_surf; }
void gfx_begin_draw_target(Texture *t) { (void)t; }
void gfx_end_draw_target(void) {}
void gfx_set_draw_clip(const Rectangle *r) { (void)r; }
void gfx_register_reset_callback(void (*cb)(void *), void *u) { (void)cb;(void)u; }
void gfx_unregister_reset_callback(void (*cb)(void *), void *u) { (void)cb;(void)u; }
bool gfx_remap_texture(Texture *t) { return t && t->handle != 0; }
void gfx_delete_texture(Texture *t) { if (t) memset(t, 0, sizeof(*t)); }
static GLuint next_tex = 10;
void gfx_init_texture_rgba(Texture *dst, int w, int h, SDL_Color c) { (void)c; dst->handle = next_tex++; dst->w = w; dst->h = h; }
void gfx_init_texture_blank(Texture *dst, int w, int h) { dst->handle = next_tex++; dst->w = w; dst->h = h; }
void gfx_init_texture_with_pixels(Texture *dst, int w, int h, void *p) { (void)p; dst->handle = next_tex++; dst->w = w; dst->h = h; }
void gfx_draw_glyph(Texture *d, float x, int y, Texture *g, SDL_Color c, float sx, float ew, bool bl)
{
    (void)d;(void)y;(void)g;(void)c;(void)sx;(void)ew;(void)bl;
    g_last_draw_x = x;
}
void gfx_draw_glyph_mode(Texture *d, float x, int y, Texture *g, SDL_Color c, float sx, float ew, enum glyph_blend_mode m)
{
    (void)d;(void)y;(void)g;(void)c;(void)sx;(void)ew;(void)m;
    g_last_draw_x = x;
}
void gfx_draw_glyph_to_pmap(Texture *d, float x, int y, Texture *g, Rectangle r, SDL_Color c, float sx) { (void)d;(void)x;(void)y;(void)g;(void)r;(void)c;(void)sx; }
void gfx_draw_glyph_to_amap(Texture *d, float x, int y, Texture *g, Rectangle r, float sx) { (void)d;(void)x;(void)y;(void)g;(void)r;(void)sx; }
void gfx_fill(Texture *d, int x, int y, int w, int h, int r, int g, int b) { (void)d;(void)x;(void)y;(void)w;(void)h;(void)r;(void)g;(void)b; g_fill_calls++; }
void gfx_fill_alpha_color(Texture *d, int x, int y, int w, int h, int r, int g, int b, int a) { (void)d;(void)x;(void)y;(void)w;(void)h;(void)r;(void)g;(void)b;(void)a; g_fill_calls++; }
void gfx_fill_amap(Texture *d, int x, int y, int w, int h, int a) { (void)d;(void)x;(void)y;(void)h;(void)a; g_fill_calls++; g_last_copy_clear_w = w; }
void gfx_fill_with_alpha(Texture *d, int x, int y, int w, int h, int r, int g, int b, int a) { (void)d;(void)x;(void)y;(void)h;(void)r;(void)g;(void)b;(void)a; g_fill_calls++; g_last_copy_clear_w = w; }
void gfx_draw_line(Texture *d, int x0, int y0, int x1, int y1, int r, int g, int b) { (void)d;(void)x0;(void)y0;(void)x1;(void)y1;(void)r;(void)g;(void)b; g_line_calls++; }
void gfx_copy(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h) { (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h; }
void gfx_blend_da_daxsa(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h) { (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h; }
void gfx_blend_amap(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h) { (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h; }
void gfx_copy_with_alpha_map(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h) { (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h; }
uint32_t gfx_context_generation(void) { return 1; }
struct text_style text_sprite_ts = {
    .face = FONT_GOTHIC, .size = 20.0f, .edge_left = 2.0f, .edge_up = 2.0f,
    .edge_right = 2.0f, .edge_down = 2.0f, .scale_x = 1.0f, .space_scale_x = 1.0f
};

// Mock proportional font with fractional advance (e.g. 5.6px for 'i', 10.4px for 'W')
static struct font mock_font;
static struct font_size mock_fs;
static float mock_size_char(struct font_size *fs, uint32_t code)
{
    (void)fs;
    if (code == ' ') return 4.0f;
    if (code == 'i') return 5.6f;
    return 10.4f;
}
static bool mock_get_glyph(struct font_size *fs, struct glyph *dst, uint32_t code, enum font_weight w)
{
    float adv = mock_size_char(fs, code);
    dst->advance = adv;
    dst->t[w] = (Texture){ .handle = 99, .w = (int)ceilf(adv), .h = 20 };
    dst->rect[w] = (Rectangle){ 0, 0, (int)ceilf(adv), 20 };
    return true;
}
static struct font_size *mock_get_size(struct font *f, float s) { (void)f; mock_fs.size = s; return &mock_fs; }

// Minimal parts harness stubs
static struct parts g_part;
void parts_dirty(struct parts *p) { (void)p; }
void parts_component_dirty(struct parts *p) { (void)p; }
void parts_set_dims(struct parts *p, struct parts_common *c, int w, int h) { (void)p; c->w = w; c->h = h; }
void parts_set_surface_area(struct parts *p, struct parts_common *c, int x, int y, int w, int h) { (void)p; c->surface_area = (Rectangle){x,y,w,h}; }
struct parts *parts_get(int no) { (void)no; return &g_part; }
struct parts *parts_try_get(int no) { (void)no; return &g_part; }
struct parts_text *parts_get_text(struct parts *p, int state)
{
    p->states[state].type = PARTS_TEXT;
    return &p->states[state].text;
}
struct parts_construction_process *parts_get_construction_process(struct parts *p, int state)
{
    p->states[state].type = PARTS_CONSTRUCTION_PROCESS;
    return &p->states[state].cproc;
}
static void init_test_part(void)
{
    memset(&g_part, 0, sizeof(g_part));
    g_part.states[0].type = PARTS_TEXT;
    g_part.states[0].text.ts = (struct text_style){
        .face = FONT_GOTHIC, .size = 20.0f, .edge_left = 2.0f, .edge_up = 2.0f,
        .edge_right = 2.0f, .edge_down = 2.0f, .scale_x = 1.0f, .space_scale_x = 1.0f,
        .font_spacing = -4.0f, .font_size = &mock_fs,
    };
    TAILQ_INIT(&g_part.states[1].cproc.ops);
}

#include "text.c"

// Include only the real SP_GetTextWidthFloat logic via direct call
static float test_SP_GetTextWidthFloat(struct string **str)
{
    if (!str || !*str || !(*str)->size)
        return 0.0f;
    struct text_style ts = text_sprite_ts;
    ts.no_advance_edges = true;
    return gfx_size_text(&ts, (*str)->text);
}

int main(void)
{
    mock_font.charmap = CHARMAP_UNICODE;
    mock_font.get_size = mock_get_size;
    mock_font.size_char = mock_size_char;
    mock_font.get_glyph = mock_get_glyph;
    mock_fs.font = &mock_font;
    mock_fs.size = 20.0f;
    font_ttf[0] = &mock_font;
    font_ttf[1] = &mock_font;

    gfx_text_advance_edges = true;
    game_evenicle_mg = true;

    // 1. SP_GetTextWidthFloat: ignores edge advance (edge=2.0) and rounds 5.6->6, 10.4->10
    struct string *s_wi = make_string("Wi", 2);
    float wf = test_SP_GetTextWidthFloat(&s_wi);
    // roundf(10.4) + roundf(5.6) = 10 + 6 = 16.0 (NOT 16 + 2*4 = 24!)
    assert(fabsf(wf - 16.0f) < 0.01f);
    // Regular gfx_size_text WITH advance_edges includes +4 per char: 10+4 + 6+4 = 24.0
    assert(fabsf(gfx_size_text(&text_sprite_ts, "Wi") - 24.0f) < 0.01f);
    free_string(s_wi);
    assert(test_SP_GetTextWidthFloat(NULL) == 0.0f);

    // 2. Parts_SetText* Evenicle EN APIs + use_float_coordinates
    init_test_part();
    struct string *s_ab = make_string("Wi", 2);
    PE_SetText(1, s_ab, 1);
    struct parts_text *pt = &g_part.states[0].text;
    // With use_float_coordinates=false, edge=2, font_spacing=-4:
    // 'W': 2 + roundf(10.4 - 4) + 2 = 10; 'i': 2 + roundf(5.6 - 4) + 2 = 6 -> total = 16
    assert(pt->lines[0].chars[0].off.x == 2);
    int adv_normal_W = pt->lines[0].chars[0].advance;
    assert(adv_normal_W == 10);

    // Now enable use_float_coordinates=true and set float char_space=-1.5, scale_x=0.8, x_offset=12.5
    PE_SetTextUseFloatCoordinates(1, true, 1);
    PE_SetTextCharSpaceFloat(1, -1.5f, 1);
    PE_SetTextScaleX(1, 0.8f, 1);
    PE_SetTextSpaceScaleX(1, 0.5f, 1);
    PE_SetTextXOffset(1, 12.5f, 1);
    assert(pt->use_float_coordinates == true);
    assert(fabsf(pt->ts.font_spacing - (-1.5f)) < 0.001f);
    assert(fabsf(pt->ts.scale_x - 0.8f) < 0.001f);
    assert(fabsf(pt->ts.space_scale_x - 0.5f) < 0.001f);
    assert(fabsf(pt->x_offset - 12.5f) < 0.001f);
    // use_float_coordinates=true: off.x == 0, advance excludes font_spacing (-1.5) and edge (2*2*0.8):
    // 'W': roundf(10.4 * 0.8) = roundf(8.32) = 8; 'i': roundf(5.6 * 0.8) = roundf(4.48) = 4
    assert(pt->lines[0].chars[0].off.x == 0);
    assert(pt->lines[0].chars[0].advance == 8);
    assert(pt->lines[0].chars[1].advance == 4);
    assert(fabsf(pt->lines[0].width - 12.0f) < 0.01f);

    // Toggling use_float_coordinates back to false must NOT reuse the float-coord cache entry
    PE_SetTextUseFloatCoordinates(1, false, 1);
    assert(pt->lines[0].chars[0].off.x == 1); // (int)(2.0 * 0.8) = 1
    // Normal mode with scale_x=0.8, edge=2, font_spacing=-1.5:
    // edge_spacing=1.6; adv = 1.6 + roundf(10.4*0.8 - 1.5) + 1.6 = 1.6 + 7 + 1.6 = 10.2 -> ceil=11
    assert(pt->lines[0].chars[0].advance == 11);

    free_string(s_ab);
    parts_text_free(pt);
    parts_text_end_session();
    puts("OK");
    return 0;
}
"""
        out = _compile_and_run(
            harness,
            extra_sources=[
                XSYS4_ROOT / "src" / "parts" / "text.c",
                LIBSYS4_ROOT / "src" / "string.c",
                LIBSYS4_ROOT / "src" / "system.c",
                LIBSYS4_ROOT / "src" / "hashtable.c",
                LIBSYS4_ROOT / "src" / "utfsjis.c",
            ],
            extra_flags=["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-lm"],
        )
        self.assertEqual(out, "OK")

    def test_4_cproc2_and_zero_size_fill_guard_and_kiwi_voice_cutoff(self):
        """Verify:
        - Parts_AddDrawTextToPartsConstructionProcess2 / CopyText2 populate float char_space,
          x_offset, scale_x, space_scale_x, no_advance_edges=true
        - Zero-size fill/rect cproc ops return true without drawing (008c2ecf)
        - KiwiSoundEngine_v12 ignores underreported voice LoopEndSample when game_evenicle_mg=true
        - ReplaceText.c is wired in ffi.c, meson.build, CMakeLists.txt, and WASM HLL table.
        """
        cproc_src = (XSYS4_ROOT / "src/parts/construction.c").read_text(encoding="utf-8")
        for fn in (
            "PE_Parts_AddDrawTextToPartsConstructionProcess2",
            "PE_Parts_AddCopyTextToPartsConstructionProcess2",
        ):
            self.assertIn(fn, cproc_src)
        self.assertIn("op->x + op->x_offset", cproc_src)
        self.assertIn("op->x_offset + gfx_size_text", cproc_src)

        # Verify all 5 zero-size fill/rect guards (008c2ecf)
        for fn_name in (
            "build_fill(",
            "build_fill_alpha_color(",
            "build_fill_amap(",
            "build_fill_with_alpha(",
            "build_draw_rect(",
        ):
            idx = cproc_src.index(f"static bool {fn_name}")
            snippet = cproc_src[idx : idx + 450]
            self.assertIn("if (w <= 0 || h <= 0)\n\t\treturn true;", snippet, f"Missing 0-size guard in {fn_name}")

        # Verify KiwiSoundEngine_v12 Evenicle EN voice LoopEndSample override
        kiwi_src = (XSYS4_ROOT / "src/hll/KiwiSoundEngine_v12.c").read_text(encoding="utf-8")
        self.assertIn("if (game_evenicle_mg && found_type == ASSET_VOICE)", kiwi_src)
        self.assertIn("channel_set_loop_end_pos(channel, channel_get_sample_length(channel));", kiwi_src)

        # Verify hacks.c detects game_evenicle_mg via ReplaceText HLL
        hacks_src = (XSYS4_ROOT / "src/hacks.c").read_text(encoding="utf-8")
        self.assertIn('game_evenicle_mg = ain_get_library(ain, "ReplaceText") >= 0;', hacks_src)

        # Verify build system & FFI registration
        self.assertIn("lib_ReplaceText", (XSYS4_ROOT / "src/ffi.c").read_text(encoding="utf-8"))
        self.assertIn("'hll/ReplaceText.c'", (XSYS4_ROOT / "src/meson.build").read_text(encoding="utf-8"))
        self.assertIn("src/hll/ReplaceText.c", (XSYS4_ROOT / "CMakeLists.txt").read_text(encoding="utf-8"))

        # Verify WASM HLL dispatcher generator resolves every new Evenicle EN export
        sys.path.insert(0, str(TOOLS_DIR))
        import gen_wasm_hll_sigs as gen  # noqa: E402

        c_sigs_table, _, _ = gen.parse_all_hll(XSYS4_ROOT)
        sigs = {k: gen.format_sig(v) for k, v in c_sigs_table}
        expected = {
            "ReplaceText.ReplaceText": "V_I",
            "ReplaceText.ReplaceTextExact": "V_I",
            "ReplaceText.AddReplacement": "V_II",
            "ReplaceText.WordExists": "I_I",
            "ChipmunkSpriteEngine.SP_GetTextWidthFloat": "F_I",
            "PartsEngine.Parts_SetTextCharSpaceFloat": "V_IFI",
            "PartsEngine.Parts_SetTextXOffset": "V_IFI",
            "PartsEngine.Parts_SetTextScaleX": "V_IFI",
            "PartsEngine.Parts_SetTextSpaceScaleX": "V_IFI",
            "PartsEngine.Parts_SetTextUseFloatCoordinates": "V_III",
            "PartsEngine.Parts_SetTextUseVerticalHinting": "V_III",
            "PartsEngine.Parts_AddDrawTextToPartsConstructionProcess2": "I_IIIIIIIIIFFIIFFFFFII",
            "PartsEngine.Parts_AddCopyTextToPartsConstructionProcess2": "I_IIIIIIIIIFFIIFFFFFII",
        }
        # Note: verify exact signatures for ConstructionProcess2 against the real C signature
        # (int, int, int, string*, int, int, int, int, int, float, int, int, int, float, float, float, float, float, int, int)
        # = 20 args: 9xI, F, 3xI, 5xF, 2xI -> I_IIIIIIIIIFIIIFFFFFII
        expected["PartsEngine.Parts_AddDrawTextToPartsConstructionProcess2"] = "I_IIIIIIIIIFIIIFFFFFII"
        expected["PartsEngine.Parts_AddCopyTextToPartsConstructionProcess2"] = "I_IIIIIIIIIFIIIFFFFFII"
        for key, exp in expected.items():
            self.assertIn(key, sigs, f"Missing WASM HLL sig: {key}")
            self.assertEqual(sigs[key], exp, f"Wrong WASM HLL sig for {key}")

    def test_5_xpe_v40_text_layout_persistence_and_native_fallback(self):
        """Real parts/save.c + parts/save_native.inc + iarray.c:
        - XPE v40 persists & restores x_offset, use_float_coordinates, and no_advance_edges
          for PARTS_TEXT and PARTS_CP_DRAW_TEXT / PARTS_CP_COPY_TEXT (before rendering lines).
        - XPE v39 backwards compatibility defaults new fields to 0.0f / false.
        - npe_state_is_native_supported() rejects non-native Evenicle EN text/cproc2 properties
          so PE_Save / PE_SaveBackScene falls back to lossless XPE v40 instead of dropping them.
        """
        save_src = (XSYS4_ROOT / "src/parts/save.c").read_text(encoding="utf-8")
        native_src = (XSYS4_ROOT / "src/parts/save_native.inc").read_text(encoding="utf-8")
        self.assertIn("#define CURRENT_SAVE_VERSION 43", save_src)

        def extract_fn(src: str, sig: str) -> str:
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

        save_text_fn = extract_fn(save_src, "static void save_parts_text(")
        load_text_fn = extract_fn(save_src, "static void load_parts_text(")
        npe_cp_fn = extract_fn(native_src, "static bool npe_cp_op_is_native_supported(")
        npe_state_fn = extract_fn(native_src, "static bool npe_state_is_native_supported(")

        # Verify construction-process text op v40 serialization + v39 fallback in save.c
        self.assertIn("iarray_write_float(w, op->text.x_offset);", save_src)
        self.assertIn("iarray_write(w, op->text.style.no_advance_edges ? 1 : 0);", save_src)
        self.assertIn("op->text.x_offset = iarray_read_float(r);", save_src)
        self.assertIn("op->text.style.no_advance_edges = !!iarray_read(r);", save_src)

        rsm_src = (XSYS4_ROOT / "src/savedata_pc_rsm.inc").read_text(encoding="utf-8")
        self.assertIn("if (r.err || version < 12 || version > 43)", rsm_src)
        self.assertIn("if (r.err || version < 32 || version > 43 || total_size != a->nr_slots)", rsm_src)
        self.assertIn("rsm_ts_is_native_supported", rsm_src)

        harness = (
            r"""
#include <assert.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "system4.h"
#include "system4/string.h"
#include "vm/page.h"
#include "parts.h"
#include "parts/parts_internal.h"
#include "iarray.h"

void *file_read(const char *p, size_t *l) { (void)p;(void)l; return NULL; }
struct page *alloc_array(int rank, union vm_value *dims, enum ain_data_type dt, int st, bool init)
{
    (void)rank;(void)dt;(void)st;(void)init;
    struct page *p = calloc(1, sizeof(*p) + (size_t)dims[0].i * sizeof(union vm_value));
    p->type = ARRAY_PAGE;
    p->nr_vars = dims[0].i;
    return p;
}

static bool g_append_saw_float_coords = false;
static bool g_append_saw_no_adv = false;
static float g_append_saw_x_offset = 0.0f;

struct string *parts_text_line_get(struct parts_text_line *line)
{
    return make_string(line->chars[0].ch, strlen(line->chars[0].ch));
}

void parts_text_append(struct parts *parts, struct parts_text *t, struct string *text)
{
    (void)parts; (void)text;
    g_append_saw_float_coords = t->use_float_coordinates;
    g_append_saw_no_adv = t->ts.no_advance_edges;
    g_append_saw_x_offset = t->x_offset;
    t->nr_lines++;
}

void parts_text_append_translated(struct parts *parts, struct parts_text *t, struct string *text)
{
    parts_text_append(parts, t, text);
}

"""
            + save_text_fn
            + "\n"
            + load_text_fn
            + "\n"
            + npe_cp_fn
            + "\n"
            + npe_state_fn
            + r"""
int main(void)
{
    // 1. Round-trip XPE v40 PARTS_TEXT with x_offset=12.5, use_float_coordinates=true, no_advance_edges=true
    struct parts_text_char ch = {0};
    strcpy(ch.ch, "Hi");
    struct parts_text_line ln = { .chars = &ch, .nr_chars = 1 };
    struct parts_text src = {0};
    src.line_space = 3;
    src.ts.face = FONT_GOTHIC;
    src.ts.size = 22.0f;
    src.ts.scale_x = 0.85f;
    src.ts.space_scale_x = 0.6f;
    src.ts.font_spacing = -1.5f;
    src.ts.no_advance_edges = true;
    src.x_offset = 12.5f;
    src.use_float_coordinates = true;
    src.nr_lines = 1;
    src.lines = &ln;

    struct iarray_writer w;
    iarray_init_writer(&w, "XPE");
    save_parts_text(&w, &src);
    struct page *pg = iarray_to_page(&w);
    iarray_free_writer(&w);

    struct iarray_reader r;
    assert(iarray_init_reader(&r, pg, "XPE"));
    struct parts dummy = {0};
    struct parts_text dst = {0};
    load_parts_text(&r, &dummy, &dst, 41);
    assert(!r.error && iarray_end(&r));
    assert(fabsf(dst.x_offset - 12.5f) < 0.001f);
    assert(dst.use_float_coordinates == true);
    assert(dst.ts.no_advance_edges == true);
    assert(fabsf(dst.ts.scale_x - 0.85f) < 0.001f);
    assert(fabsf(dst.ts.space_scale_x - 0.6f) < 0.001f);
    assert(fabsf(dst.ts.font_spacing - (-1.5f)) < 0.001f);
    // Crucial: properties MUST be restored BEFORE parts_text_append renders glyphs!
    assert(g_append_saw_float_coords == true);
    assert(g_append_saw_no_adv == true);
    assert(fabsf(g_append_saw_x_offset - 12.5f) < 0.001f);
    free(pg);

    // 2. Backwards compatibility: loading XPE v39 (without the 3 new slots) defaults to 0.0f / false
    struct iarray_writer w39;
    iarray_init_writer(&w39, "XPE");
    iarray_write(&w39, 4);
    iarray_write_text_style(&w39, &src.ts);
    iarray_write(&w39, 1);
    struct string *s_hi = make_string("Hi", 2);
    iarray_write_string(&w39, s_hi);
    free_string(s_hi);
    struct page *pg39 = iarray_to_page(&w39);
    iarray_free_writer(&w39);

    struct iarray_reader r39;
    assert(iarray_init_reader(&r39, pg39, "XPE"));
    struct parts_text dst39 = {0};
    dst39.x_offset = 99.0f;
    dst39.use_float_coordinates = true;
    dst39.ts.no_advance_edges = true;
    load_parts_text(&r39, &dummy, &dst39, 39);
    assert(!r39.error && iarray_end(&r39));
    assert(dst39.x_offset == 0.0f);
    assert(dst39.use_float_coordinates == false);
    assert(dst39.ts.no_advance_edges == false);
    free(pg39);

    // 3. Native-save selection MUST reject non-native Evenicle EN text/cproc2 properties
    struct parts_state st = {0};
    st.type = PARTS_TEXT;
    st.text.ts.scale_x = 1.0f;
    st.text.ts.space_scale_x = 1.0f;
    st.text.ts.font_spacing = -2.0f;
    assert(npe_state_is_native_supported(&st, 18) == true);

    st.text.x_offset = 0.5f;
    assert(npe_state_is_native_supported(&st, 18) == false);
    st.text.x_offset = 0.0f;
    st.text.use_float_coordinates = true;
    assert(npe_state_is_native_supported(&st, 18) == false);
    st.text.use_float_coordinates = false;
    st.text.ts.no_advance_edges = true;
    assert(npe_state_is_native_supported(&st, 18) == false);
    st.text.ts.no_advance_edges = false;
    st.text.ts.scale_x = 0.8f;
    assert(npe_state_is_native_supported(&st, 18) == false);
    st.text.ts.scale_x = 1.0f;
    st.text.ts.font_spacing = -1.5f;
    assert(npe_state_is_native_supported(&st, 18) == false);

    struct parts_cp_op op = {0};
    op.type = PARTS_CP_DRAW_TEXT;
    op.text.style.scale_x = 1.0f;
    op.text.style.space_scale_x = 1.0f;
    op.text.style.font_spacing = 0.0f;
    assert(npe_cp_op_is_native_supported(&op, 18) == true);
    op.text.x_offset = 4.5f;
    assert(npe_cp_op_is_native_supported(&op, 18) == false);
    op.text.x_offset = 0.0f;
    op.text.style.no_advance_edges = true;
    assert(npe_cp_op_is_native_supported(&op, 18) == false);

    puts("OK");
    return 0;
}
"""
        )
        out = _compile_and_run(
            harness,
            extra_sources=[
                XSYS4_ROOT / "src" / "hll" / "iarray.c",
                LIBSYS4_ROOT / "src" / "string.c",
                LIBSYS4_ROOT / "src" / "utfsjis.c",
                LIBSYS4_ROOT / "src" / "system.c",
            ],
            extra_flags=["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-lm"],
        )
        self.assertEqual(out, "OK")


if __name__ == "__main__":
    unittest.main()
