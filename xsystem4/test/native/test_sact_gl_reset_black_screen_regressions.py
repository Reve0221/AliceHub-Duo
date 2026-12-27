import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
XSYS4 = ROOT / "xsystem4"


def extract_c_function(rel_path: str, signature_prefix: str) -> str:
    src = (XSYS4 / rel_path).read_text(encoding="utf-8").replace("\r\n", "\n")
    pattern = re.compile(r"^" + re.escape(signature_prefix) + r"\b", re.MULTILINE)
    m = pattern.search(src)
    if not m:
        raise AssertionError(f"Could not find {signature_prefix!r} in {rel_path}")
    start = m.start()
    brace = src.find("{", m.end())
    if brace < 0:
        raise AssertionError(f"No body for {signature_prefix!r} in {rel_path}")
    depth = 0
    in_str = False
    in_chr = False
    in_line_comment = False
    in_block_comment = False
    i = brace
    while i < len(src):
        ch = src[i]
        nxt = src[i + 1] if i + 1 < len(src) else ""
        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
        elif in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 1
        elif in_str:
            if ch == "\\":
                i += 1
            elif ch == '"':
                in_str = False
        elif in_chr:
            if ch == "\\":
                i += 1
            elif ch == "'":
                in_chr = False
        else:
            if ch == "/" and nxt == "/":
                in_line_comment = True
                i += 1
            elif ch == "/" and nxt == "*":
                in_block_comment = True
                i += 1
            elif ch == '"':
                in_str = True
            elif ch == "'":
                in_chr = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return src[start : i + 1]
        i += 1
    raise AssertionError(f"Unclosed brace for {signature_prefix!r} in {rel_path}")


def pkg_config_flags(pkgs):
    if not pkgs or not shutil.which("pkg-config"):
        return []
    res = subprocess.run(
        ["pkg-config", "--cflags", *pkgs],
        capture_output=True,
        text=True,
        check=False,
    )
    return res.stdout.split() if res.returncode == 0 else []


def compile_and_run(source: str, extra_flags=None, extra_sources=None, extra_ldflags=None) -> str:
    flags = list(extra_flags or [])
    sources = list(extra_sources or [])
    ldflags = list(extra_ldflags or [])
    with tempfile.TemporaryDirectory() as tmp:
        c_file = Path(tmp) / "test.c"
        exe = Path(tmp) / "test"
        c_file.write_text(source, encoding="utf-8")
        cmd = [
            os.environ.get("CC", "cc"),
            "-std=gnu11",
            "-O1",
            "-g",
            "-Wall",
            "-Wextra",
            "-Wno-unused-function",
            "-Wno-unused-parameter",
            "-Werror",
            *flags,
            str(c_file),
            *sources,
            "-o",
            str(exe),
            *ldflags,
        ]
        res_c = subprocess.run(cmd, capture_output=True, text=True)
        if res_c.returncode != 0:
            raise AssertionError(
                f"Compile failed ({res_c.returncode}):\nCMD: {' '.join(cmd)}\nSTDERR:\n{res_c.stderr}"
            )
        res_r = subprocess.run([str(exe)], capture_output=True, text=True)
        if res_r.returncode != 0:
            raise AssertionError(
                f"Run failed ({res_r.returncode}):\nSTDOUT:\n{res_r.stdout}\nSTDERR:\n{res_r.stderr}"
            )
        return res_r.stdout.strip()


class SactGlResetBlackScreenRegressionTests(unittest.TestCase):
    def test_two_pass_backup_priority_and_demote_on_write_real_c(self):
        fn_set_prio = extract_c_function("src/video.c", "void gfx_texture_set_backup_priority")
        fn_demote = extract_c_function("src/video.c", "static void demote_reloadable_texture_on_write")
        fn_prepare = extract_c_function("src/video.c", "void gfx_prepare_context_backup")
        code = (
            r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define __ANDROID__ 1
#define ANDROID_CONTEXT_BACKUP_BUDGET_NS 300000000LL
#define ANDROID_CONTEXT_BACKUP_PASS2_BUDGET_NS 150000000LL

typedef unsigned int GLuint;
typedef unsigned int GLenum;
typedef int GLint;

enum {
	GL_READ_FRAMEBUFFER_BINDING = 1,
	GL_ACTIVE_TEXTURE,
	GL_TEXTURE0,
	GL_TEXTURE_BINDING_2D,
	GL_PACK_ALIGNMENT,
	GL_READ_FRAMEBUFFER,
	GL_COLOR_ATTACHMENT0,
	GL_TEXTURE_2D,
	GL_RGBA,
	GL_RGB,
};

enum gfx_texture_backup_priority {
	GFX_TEX_BACKUP_REQUIRED = 0,
	GFX_TEX_BACKUP_RELOADABLE = 1,
	GFX_TEX_BACKUP_CACHE = 2,
};

typedef struct texture {
	GLuint handle;
	int w, h;
	bool opaque;
	uint32_t ctx_gen;
} Texture;

struct tracked_tex_entry {
	GLuint handle;
	int w, h;
	GLenum internal_format;
	bool skip_backup;
	bool rgb_only;
	bool has_remap_alias;
	uint8_t backup_priority;
	uint8_t state;
};

struct backup_tex_entry {
	GLuint old_handle;
	int w, h;
	GLenum internal_format;
	GLint min_filter, mag_filter, wrap_s, wrap_t;
	bool rgb_only;
	uint8_t backup_priority;
	uint8_t *pixels;
};

typedef void *SDL_GLContext;
static int dummy_win = 1;
static int dummy_ctx = 1;
static struct { void *window; struct { SDL_GLContext context; } gl; } sdl = {
	.window = &dummy_win,
	.gl = { .context = &dummy_ctx },
};
static bool gfx_initialized = true;
static bool gfx_probe_gl_reset = false;
static GLuint offscreen_read_fbo = 77;
static GLuint offscreen_read_tex = 0;
static Texture main_surface = { .handle = 1, .w = 640, .h = 480, .opaque = true, .ctx_gen = 1 };

static struct tracked_tex_entry live_tex_table[64];
static size_t live_tex_cap = 64;
static struct backup_tex_entry *backup_tex_list = NULL;
static size_t backup_tex_count = 0;
static size_t backup_tex_cap = 0;
static struct backup_tex_entry backup_main_surface = {0};
static bool has_backup_main_surface = false;

static int64_t g_now_ns = 0;
static int64_t g_snap_cost_ns = 0;
static int g_clock_calls = 0;

static int64_t android_monotonic_ns(void) { g_clock_calls++; return g_now_ns; }
static SDL_GLContext ensure_current_gl_context(bool allow_recreate) { (void)allow_recreate; return sdl.gl.context; }
static bool glIsFramebuffer(GLuint fb) { return fb != 0; }
static void gfx_end_draw_target(void) {}
static void glFlush(void) {}
static void glGetIntegerv(GLenum p, GLint *v) { (void)p; *v = 0; }
static void glActiveTexture(GLenum t) { (void)t; }
static void glPixelStorei(GLenum p, GLint v) { (void)p; (void)v; }
static void glBindFramebuffer(GLenum t, GLuint fb) { (void)t; (void)fb; }
static void glFramebufferTexture2D(GLenum t, GLenum a, GLenum tt, GLuint h, GLint l) { (void)t;(void)a;(void)tt;(void)h;(void)l; }
static void glBindTexture(GLenum t, GLuint h) { (void)t;(void)h; }
static GLenum gfx_rgb_texture_format(void) { return GL_RGBA; }
static bool gfx_remap_texture(Texture *t) { return t && t->handle != 0; }

static struct tracked_tex_entry *find_live_texture(GLuint handle) {
	for (size_t i = 0; i < live_tex_cap; i++) {
		if (live_tex_table[i].state == 1 && live_tex_table[i].handle == handle)
			return &live_tex_table[i];
	}
	return NULL;
}

static void gfx_release_context_backup(void) {
	for (size_t i = 0; i < backup_tex_count; i++)
		free(backup_tex_list[i].pixels);
	free(backup_tex_list);
	backup_tex_list = NULL;
	backup_tex_count = 0;
	backup_tex_cap = 0;
	free(backup_main_surface.pixels);
	memset(&backup_main_surface, 0, sizeof(backup_main_surface));
	has_backup_main_surface = false;
}

static bool snapshot_texture_pixels(GLuint handle, int w, int h, GLenum fmt, bool rgb_only,
		size_t *budget_remaining, struct backup_tex_entry *out) {
	g_now_ns += g_snap_cost_ns;
	size_t bytes = (size_t)w * (size_t)h * 4u;
	if (budget_remaining) {
		if (bytes > *budget_remaining)
			return false;
		*budget_remaining -= bytes;
	}
	*out = (struct backup_tex_entry){
		.old_handle = handle,
		.w = w,
		.h = h,
		.internal_format = fmt,
		.rgb_only = rgb_only,
		.pixels = calloc(1, 16),
	};
	return true;
}

"""
            + fn_demote
            + "\n"
            + fn_set_prio
            + "\n"
            + fn_prepare
            + r"""

static bool was_backed_up(GLuint handle) {
	for (size_t i = 0; i < backup_tex_count; i++) {
		if (backup_tex_list[i].old_handle == handle)
			return true;
	}
	return false;
}

int main(void) {
	/* Place reloadable CGs and glyph cache BEFORE irreplaceable thumbnails in live_tex_table!
	 * This simulates the hash-table ordering bug in Rance 6 CScreenJump where F1/F2/F5
	 * thumbnails sat after reloadable CGs and were dropped when the 200ms timer hit. */
	live_tex_table[0] = (struct tracked_tex_entry){ .handle = 10, .w = 640, .h = 480, .internal_format = GL_RGBA, .state = 1 };
	live_tex_table[1] = (struct tracked_tex_entry){ .handle = 11, .w = 640, .h = 480, .internal_format = GL_RGBA, .state = 1 };
	live_tex_table[2] = (struct tracked_tex_entry){ .handle = 12, .w = 1024, .h = 1024, .internal_format = GL_RGBA, .state = 1 };
	live_tex_table[3] = (struct tracked_tex_entry){ .handle = 13, .w = 640, .h = 480, .internal_format = GL_RGBA, .state = 1 };
	/* Irreplaceable CSpriteScreen thumbnails sitting at the tail of the hash table */
	live_tex_table[40] = (struct tracked_tex_entry){ .handle = 20, .w = 200, .h = 146, .internal_format = GL_RGBA, .rgb_only = true, .state = 1 };
	live_tex_table[41] = (struct tracked_tex_entry){ .handle = 21, .w = 200, .h = 146, .internal_format = GL_RGBA, .rgb_only = true, .state = 1 };
	live_tex_table[42] = (struct tracked_tex_entry){ .handle = 22, .w = 200, .h = 146, .internal_format = GL_RGBA, .rgb_only = true, .state = 1 };

	Texture t10 = { .handle = 10 }, t11 = { .handle = 11 }, t12 = { .handle = 12 }, t13 = { .handle = 13 };
	gfx_texture_set_backup_priority(&t10, GFX_TEX_BACKUP_RELOADABLE);
	gfx_texture_set_backup_priority(&t11, GFX_TEX_BACKUP_RELOADABLE);
	gfx_texture_set_backup_priority(&t12, GFX_TEX_BACKUP_CACHE);
	gfx_texture_set_backup_priority(&t13, GFX_TEX_BACKUP_RELOADABLE);

	/* DrawGraph mutating reloadable CG t13 MUST promote it to REQUIRED;
	 * glyph rasterizing into cache atlas t12 MUST keep it CACHE. */
	demote_reloadable_texture_on_write(13);
	demote_reloadable_texture_on_write(12);
	assert(find_live_texture(13)->backup_priority == GFX_TEX_BACKUP_REQUIRED);
	assert(find_live_texture(12)->backup_priority == GFX_TEX_BACKUP_CACHE);

	/* Cost 50ms per snapshot: 4 required textures = 200ms (< 300ms Pass 0 cap, >= 150ms Pass 1 cap).
	 * All 4 required textures MUST be backed up, and reloadable/cache textures skipped cleanly!
	 * Also verify android_monotonic_ns() is only queried for matching live entries and exits
	 * immediately via goto backup_done on Pass 1 cutoff (no Pass 2 scan). */
	g_now_ns = 1000000000LL;
	g_snap_cost_ns = 50000000LL;
	g_clock_calls = 0;
	gfx_prepare_context_backup();

	assert(has_backup_main_surface);
	assert(was_backed_up(20));
	assert(was_backed_up(21));
	assert(was_backed_up(22));
	assert(was_backed_up(13)); /* draw-modified CG */
	assert(!was_backed_up(10)); /* unmodified reloadable CG */
	assert(!was_backed_up(11)); /* unmodified reloadable CG */
	assert(!was_backed_up(12)); /* rebuildable glyph cache */
	assert(g_clock_calls == 6); /* 1 start + 4 pass0 + 1 pass1 cutoff */

	/* When snapshots are fast (5ms each), Pass 1 ALSO backs up reloadable & cache textures
	 * and preserves their backup_priority tags for subsequent resets! */
	g_now_ns = 2000000000LL;
	g_snap_cost_ns = 5000000LL;
	gfx_prepare_context_backup();
	assert(backup_tex_count == 7);
	for (size_t i = 0; i < backup_tex_count; i++) {
		if (backup_tex_list[i].old_handle == 10 || backup_tex_list[i].old_handle == 11)
			assert(backup_tex_list[i].backup_priority == GFX_TEX_BACKUP_RELOADABLE);
		else if (backup_tex_list[i].old_handle == 12)
			assert(backup_tex_list[i].backup_priority == GFX_TEX_BACKUP_CACHE);
		else
			assert(backup_tex_list[i].backup_priority == GFX_TEX_BACKUP_REQUIRED);
	}

	gfx_release_context_backup();
	puts("OK");
	return 0;
}
"""
        )
        self.assertEqual(compile_and_run(code), "OK")

    def test_sact_gl_reset_recovery_mainsurface_and_effect_guard_real_c(self):
        fn_sact_reset = extract_c_function("src/hll/SACT2.c", "static void sact_on_gl_reset")
        fn_sact_effect = extract_c_function("src/hll/SACT2.c", "int sact_Effect")
        fn_reload_cg = extract_c_function("src/sprite.c", "bool sprite_reload_cg")
        fn_init_tex = extract_c_function("src/sprite.c", "static void sprite_init_texture")
        fn_get_tex = extract_c_function("src/sprite.c", "struct texture *sprite_get_texture")
        fn_set_cg = extract_c_function("src/sprite.c", "void sprite_set_cg")
        fn_set_cg_by_name = extract_c_function("src/sprite.c", "int sprite_set_cg_by_name")
        fn_set_cg_from_file = extract_c_function("src/sprite.c", "int sprite_set_cg_from_file")
        fn_clear_cg = extract_c_function("src/sprite.c", "static void sprite_clear_cg_source")
        fn_init_color = extract_c_function("src/sprite.c", "void sprite_init_color")

        sdl_flags = pkg_config_flags(["sdl2", "cglm"])
        inc_flags = [
            f"-I{XSYS4 / 'include'}",
            f"-I{XSYS4 / 'src'}",
            f"-I{XSYS4 / 'subprojects/libsys4/include'}",
            "-DUSE_GLES",
            *sdl_flags,
        ]
        code = (
            r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "system4.h"
#include "system4/cg.h"
#include "gfx/gfx.h"
#include "scene.h"
#include "sprite.h"
#include "effect.h"
#include "xsystem4.h"

struct config config = { .view_width = 640, .view_height = 480 };
struct ain *ain = NULL;
bool scene_is_dirty = false;

static Texture g_main_surface = { .handle = 100, .w = 640, .h = 480, .opaque = true, .ctx_gen = 2 };
static struct sact_sprite **sprites = NULL;
static int nr_sprites = 0;

static int g_reload_1x_calls = 0;
static int g_reload_2x_calls = 0;
static int g_reload_file_calls = 0;
static int g_text_replay_calls = 0;
static int g_priority_reloadable_calls = 0;
static int g_plugin_calls = 0;
static int g_scene_render_calls = 0;
static int g_swap_calls = 0;
static uint32_t g_vm_time = 0;
static bool g_reset_during_effect = false;

static struct cg g_dummy_cg = { .type = ALCG_QNT, .metrics = { .w = 200, .h = 146, .has_pixel = true } };

Texture *gfx_main_surface(void) { return &g_main_surface; }
bool gfx_remap_texture(Texture *t) {
	if (!t || !t->handle) return false;
	if (t->handle == 555) { t->handle = 556; t->ctx_gen = 2; return true; }
	t->handle = 0;
	t->ctx_gen = 0;
	return false;
}
void gfx_delete_texture(Texture *t) { if (t) memset(t, 0, sizeof(*t)); }
void gfx_init_texture_with_cg(Texture *t, struct cg *cg) {
	g_reload_1x_calls++;
	t->handle = 700 + (GLuint)g_reload_1x_calls;
	t->w = cg->metrics.w;
	t->h = cg->metrics.h;
	t->ctx_gen = 2;
}
void gfx_texture_set_backup_priority(Texture *t, enum gfx_texture_backup_priority p) {
	if (t && t->handle && p == GFX_TEX_BACKUP_RELOADABLE)
		g_priority_reloadable_calls++;
}
const struct cg *sprite_cg_cache_load_by_id(int cg_no, bool *owned_out) {
	if (owned_out) *owned_out = false;
	return cg_no > 0 ? &g_dummy_cg : NULL;
}
struct cg *cg_load_file(const char *path) {
	if (path && strcmp(path, "/saves/ScreenA.qnt") == 0) {
		g_reload_file_calls++;
		struct cg *c = calloc(1, sizeof(*c));
		*c = g_dummy_cg;
		return c;
	}
	return NULL;
}
void cg_free(struct cg *cg) {
	if (cg && cg != &g_dummy_cg)
		free(cg);
}
static void sprite_upload_cg_2x(struct sact_sprite *sp, struct cg *cg) {
	g_reload_2x_calls++;
	sp->texture.handle = 800;
	sp->texture.w = cg->metrics.w * 2;
	sp->texture.h = cg->metrics.h * 2;
	sp->texture.ctx_gen = 2;
}
void sprite_text_refresh_font_scale(struct sact_sprite *sp) {
	g_text_replay_calls++;
	sp->text.texture.handle = 900 + (GLuint)g_text_replay_calls;
	sp->text.texture.w = sp->rect.w;
	sp->text.texture.h = sp->rect.h;
	sp->text.texture.ctx_gen = 2;
}
void gfx_init_texture_rgba(Texture *t, int w, int h, SDL_Color c) { (void)c; t->handle = 1234; t->w = w; t->h = h; t->ctx_gen = 2; }
void gfx_init_texture_rgb(Texture *t, int w, int h, SDL_Color c) { (void)c; t->handle = 1235; t->w = w; t->h = h; t->ctx_gen = 2; }
void gfx_invalidate_texture_alpha(Texture *t) { (void)t; }
const struct cg *sprite_cg_cache_load_by_name(const char *name, int *id_out, bool *owned_out) {
	if (owned_out) *owned_out = false;
	if (name && strcmp(name, "cg_named") == 0) {
		if (id_out) *id_out = 4321;
		return &g_dummy_cg;
	}
	return NULL;
}
char *_xstrdup(const char *s, const char *func) { (void)func; return strdup(s); }
static void sprite_render(struct sprite *sp) { (void)sp; }
static struct cJSON *_sprite_to_json(struct sprite *sp, bool v) { (void)sp;(void)v; return NULL; }
void scene_register_sprite(struct sprite *sp) { (void)sp; }
void scene_unregister_sprite(struct sprite *sp) { (void)sp; }
void sprite_call_plugins(void) { g_plugin_calls++; }
void scene_render(void) { g_scene_render_calls++; }
int effect_init(enum effect type) { (void)type; return 1; }
int effect_update(float rate) {
	(void)rate;
	if (g_reset_during_effect) {
		/* Simulate GL context reset happening mid-fade! */
		scene_is_dirty = true;
		g_reset_during_effect = false;
	}
	return 1;
}
int effect_fini(void) { return 1; }
void gfx_clear_frame_presented(void) {}
void gfx_swap(void) { g_swap_calls++; }
void gfx_mark_frame_presented(void) {}
int vm_time(void) { return (int)g_vm_time; }
bool vm_reset_requested(void) { return false; }
void vm_sleep(int ms) { g_vm_time += (uint32_t)ms; }

"""
            + fn_clear_cg
            + "\n"
            + fn_reload_cg
            + "\n"
            + fn_init_tex
            + "\n"
            + fn_get_tex
            + "\n"
            + fn_set_cg
            + "\n"
            + fn_set_cg_by_name
            + "\n"
            + fn_set_cg_from_file
            + "\n"
            + fn_init_color
            + "\n"
            + fn_sact_reset
            + "\n"
            + fn_sact_effect
            + r"""

int main(void) {
	nr_sprites = 8;
	struct sact_sprite **raw = calloc(nr_sprites + 1, sizeof(*raw));
	sprites = raw + 1;

	/* sprites[-1]: main surface proxy with intentionally stale texture copy + text ops */
	sprites[-1] = calloc(1, sizeof(struct sact_sprite));
	sprites[-1]->no = -1;
	sprites[-1]->rect = (Rectangle){ 0, 0, 640, 480 };
	sprites[-1]->texture = (Texture){ .handle = 42, .w = 640, .h = 480, .ctx_gen = 1 };
	sprites[-1]->text.texture = (Texture){ .handle = 43, .w = 640, .h = 480, .ctx_gen = 1 };
	sprites[-1]->text.nr_ops = 1;

	/* sprite_get_texture(sprites[-1]) MUST always return live gfx_main_surface(), never stale copy */
	assert(sprite_get_texture(sprites[-1]) == &g_main_surface);
	assert(sprite_get_texture(sprites[-1])->handle == 100);

	/* sp0: visible 1x CG lost on reset -> reload 1x + replay text ops */
	sprites[0] = calloc(1, sizeof(struct sact_sprite));
	sprites[0]->no = 0;
	sprites[0]->sp.in_scene = true;
	sprites[0]->cg_no = 2921;
	sprites[0]->rect = (Rectangle){ 0, 0, 200, 146 };
	sprites[0]->texture = (Texture){ .handle = 10, .w = 200, .h = 146, .ctx_gen = 1 };
	sprites[0]->text.texture = (Texture){ .handle = 11, .w = 200, .h = 146, .ctx_gen = 1 };
	sprites[0]->text.nr_ops = 2;

	/* sp1: visible 2x CG lost on reset -> reload 2x AND preserve cg_no/cg_is_2x */
	sprites[1] = calloc(1, sizeof(struct sact_sprite));
	sprites[1]->no = 1;
	sprites[1]->sp.in_scene = true;
	sprites[1]->cg_no = 2922;
	sprites[1]->cg_is_2x = true;
	sprites[1]->texture = (Texture){ .handle = 12, .w = 400, .h = 292, .ctx_gen = 1 };

	/* sp2: visible SP_SetCGFromFile lost on reset -> reload from file path */
	sprites[2] = calloc(1, sizeof(struct sact_sprite));
	sprites[2]->no = 2;
	sprites[2]->sp.in_scene = true;
	sprites[2]->cg_file_path = strdup("/saves/ScreenA.qnt");
	sprites[2]->texture = (Texture){ .handle = 13, .w = 200, .h = 146, .ctx_gen = 1 };

	/* sp3: backed-up pixel-only sprite -> remaps cleanly, no spurious CG reload */
	sprites[3] = calloc(1, sizeof(struct sact_sprite));
	sprites[3]->no = 3;
	sprites[3]->sp.in_scene = true;
	sprites[3]->cg_no = 9999;
	sprite_init_color(sprites[3], 200, 146, 0, 0, 0, -1);
	assert(sprites[3]->cg_no == 0);
	assert(!sprites[3]->cg_is_2x);
	assert(sprites[3]->cg_file_path == NULL);
	sprites[3]->texture = (Texture){ .handle = 555, .w = 200, .h = 146, .ctx_gen = 1 };

	/* sp4: offscreen (!in_scene) CG sprite -> skipped during sact_on_gl_reset,
	 * then lazily reloaded on demand via sprite_init_texture() (also covers Stoat MultiSprite!). */
	sprites[4] = calloc(1, sizeof(struct sact_sprite));
	sprites[4]->no = 4;
	sprites[4]->sp.in_scene = false;
	sprites[4]->cg_no = 3001;
	sprites[4]->rect = (Rectangle){ 0, 0, 200, 146 };
	sprites[4]->texture = (Texture){ .handle = 14, .w = 200, .h = 146, .ctx_gen = 1 };

	/* sp5: sprite with queued SP_TextHome/SP_TextSetPos ops (nr_ops > 0) but NEVER drew text
	 * (text.texture.handle == 0) -> MUST NOT spuriously allocate text texture on GL reset! */
	sprites[5] = calloc(1, sizeof(struct sact_sprite));
	sprites[5]->no = 5;
	sprites[5]->rect = (Rectangle){ 0, 0, 640, 480 };
	sprites[5]->text.nr_ops = 2;
	sprites[5]->text.texture.handle = 0;

	sact_on_gl_reset(NULL);

	assert(sprites[-1]->texture.handle == 100);
	assert(sprites[-1]->text.texture.handle >= 900);
	assert(g_reload_1x_calls == 2); /* sp0 (1x) + sp2 (file); sp4 deferred */
	assert(g_reload_2x_calls == 1); /* sp1 (2x) */
	assert(g_reload_file_calls == 1);
	assert(g_text_replay_calls == 2); /* sprites[-1] + sp0 ONLY (not sp5!) */
	assert(g_priority_reloadable_calls == 3); /* sp0, sp1, sp2 */
	assert(sprites[0]->texture.handle != 0 && sprites[0]->text.texture.handle >= 900);
	assert(sprites[1]->texture.handle == 800 && sprites[1]->texture.w == 400);
	assert(sprites[1]->cg_no == 2922 && sprites[1]->cg_is_2x);
	assert(sprites[2]->texture.handle != 0);
	assert(sprites[3]->texture.handle == 556);
	assert(sprites[4]->texture.handle == 0); /* deferred offscreen reload */
	assert(sprites[5]->text.texture.handle == 0); /* no spurious allocation */

	/* On-demand reload via sprite_get_texture() -> sprite_init_texture() -> sprite_reload_cg() */
	Texture *t4 = sprite_get_texture(sprites[4]);
	assert(t4->handle != 0 && t4->handle != 1234 && t4->handle != 1235);
	assert(g_reload_1x_calls == 3);
	assert(g_priority_reloadable_calls == 4);

	/* Direct sprite_set_cg() (ChrLoader/MapLoader) MUST clear stale cg_no/cg_file_path,
	 * while sprite_set_cg_by_name() and sprite_set_cg_from_file() preserve their source! */
	assert(sprite_set_cg_by_name(sprites[4], "cg_named") == 1);
	assert(sprites[4]->cg_no == 4321 && sprites[4]->cg_file_path == NULL);
	assert(sprite_set_cg_from_file(sprites[4], "/saves/ScreenA.qnt") == 1);
	assert(sprites[4]->cg_no == 0 && sprites[4]->cg_file_path && strcmp(sprites[4]->cg_file_path, "/saves/ScreenA.qnt") == 0);
	sprite_set_cg(sprites[4], &g_dummy_cg);
	assert(sprites[4]->cg_no == 0 && !sprites[4]->cg_is_2x && sprites[4]->cg_file_path == NULL);

	/* sact_Effect: if GL reset dirties the scene mid-fade, scene MUST be re-rendered
	 * after effect_fini() so main_surface is populated before CScreenJump@Save reads it! */
	g_scene_render_calls = 0;
	g_plugin_calls = 0;
	g_vm_time = 0;
	g_reset_during_effect = true;
	assert(sact_Effect(EFFECT_CROSSFADE, 32, 0) == 1);
	assert(g_scene_render_calls == 2); /* initial + post-effect_fini recovery render */
	assert(g_plugin_calls == 1);
	assert(!scene_is_dirty);

	free(sprites[2]->cg_file_path);
	for (int i = -1; i <= 5; i++) free(sprites[i]);
	free(raw);
	puts("OK");
	return 0;
}
"""
        )
        self.assertEqual(compile_and_run(code, extra_flags=inc_flags), "OK")

    def test_scene_post_reset_redraw_and_wp_cg_reload_real_c(self):
        sdl_flags = pkg_config_flags(["sdl2", "cglm"])
        inc_flags = [
            f"-I{XSYS4 / 'include'}",
            f"-I{XSYS4 / 'src'}",
            f"-I{XSYS4 / 'subprojects/libsys4/include'}",
            "-DUSE_GLES",
            *sdl_flags,
        ]
        code = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "system4.h"
#include "system4/cg.h"
#include "system4/buffer.h"
#include "gfx/gfx.h"
#include "scene.h"
#include "sprite.h"
#include "xsystem4.h"

struct config config = { .view_width = 640, .view_height = 480 };
static gfx_reset_callback g_reset_cb = NULL;
static void *g_reset_user = NULL;
static gfx_post_reset_redraw_fn g_post_redraw = NULL;
static int g_clear_calls = 0;
static int g_render_tex_calls = 0;
static int g_sp_render_calls = 0;
static int g_plugin_calls = 0;
static int g_plugin_before_render = 0;
static int g_wp_reload_calls = 0;
static int g_priority_reloadable = 0;

static struct cg g_wp_cg = { .type = ALCG_QNT, .metrics = { .w = 640, .h = 480, .has_pixel = true } };

void gfx_register_reset_callback(gfx_reset_callback cb, void *u) { g_reset_cb = cb; g_reset_user = u; }
void gfx_register_post_reset_redraw(gfx_post_reset_redraw_fn fn) { g_post_redraw = fn; }
void gfx_texture_set_backup_priority(Texture *t, enum gfx_texture_backup_priority p) {
	if (t && t->handle && p == GFX_TEX_BACKUP_RELOADABLE) g_priority_reloadable++;
}
void gfx_delete_texture(Texture *t) { if (t) memset(t, 0, sizeof(*t)); }
bool gfx_remap_texture(Texture *t) {
	if (!t || !t->handle) return false;
	if (t->ctx_gen == 1) { t->handle = 0; t->ctx_gen = 0; return false; }
	return true;
}
void gfx_init_texture_with_cg(Texture *t, struct cg *cg) {
	t->handle = 500; t->w = cg->metrics.w; t->h = cg->metrics.h; t->ctx_gen = 2;
}
void gfx_init_texture_rgb(Texture *t, int w, int h, SDL_Color c) { (void)c; t->handle = 501; t->w = w; t->h = h; t->ctx_gen = 2; }
void gfx_init_texture_with_pixels(Texture *t, int w, int h, void *p) { (void)p; t->handle = 502; t->w = w; t->h = h; t->ctx_gen = 2; }
void gfx_copy(Texture *d, int dx, int dy, Texture *s, int sx, int sy, int w, int h) { (void)d;(void)dx;(void)dy;(void)s;(void)sx;(void)sy;(void)w;(void)h; }
void gfx_clear(void) { g_clear_calls++; }
void gfx_set_clear_color(int r, int g, int b, int a) { (void)r;(void)g;(void)b;(void)a; }
void gfx_render_texture(Texture *t, Rectangle *r) { (void)r; if (t && t->handle) g_render_tex_calls++; }
void *gfx_get_pixels(Texture *t) { (void)t; return NULL; }
const struct cg *sprite_cg_cache_load_by_id(int cg_no, bool *owned) {
	if (owned) *owned = false;
	if (cg_no == 77) { g_wp_reload_calls++; return &g_wp_cg; }
	return NULL;
}
void cg_free(struct cg *cg) { (void)cg; }
void sprite_call_plugins(void) { g_plugin_calls++; }
void *file_read(const char *p, size_t *len) { (void)p; if (len) *len = 0; return NULL; }
void parts_sprite_render(struct sprite *sp) { (void)sp; }
void parts_background_render(struct sprite *sp) { (void)sp; }
bool parts_sprite_is_fullscreen_opaque(struct sprite *sp) { (void)sp; return false; }
void parts_render_pass_begin(void) {}
void parts_render_pass_end(void) {}
struct cJSON *scene_sprite_to_json(struct sprite *sp, bool v) { (void)sp;(void)v; return NULL; }

#include "scene.c"

static void mock_sp_render(struct sprite *sp) { (void)sp; if (g_plugin_calls > 0) g_plugin_before_render++; g_sp_render_calls++; }

int main(void) {
	assert(scene_set_wp(77) == 1);
	assert(g_reset_cb != NULL);
	assert(g_post_redraw != NULL);
	assert(g_priority_reloadable == 1);
	wp.ctx_gen = 1; /* simulate pre-reset handle */

	struct sprite sp = { .has_pixel = true, .render = mock_sp_render };
	scene_register_sprite(&sp);

	/* Simulate GL reset without backup: scene_on_gl_reset reloads wp CG,
	 * then gfx_recover_gl_if_needed invokes g_post_redraw() which renders wp + sp! */
	g_reset_cb(g_reset_user);
	assert(g_wp_reload_calls == 2);
	assert(wp.handle == 500 && wp.ctx_gen == 2);
	assert(g_priority_reloadable == 2);
	assert(scene_is_dirty);

	g_post_redraw();
	assert(g_plugin_calls == 1);
	assert(g_plugin_before_render == 1);
	assert(g_clear_calls == 1);
	assert(g_render_tex_calls == 1);
	assert(g_sp_render_calls == 1);
	assert(!scene_is_dirty);

	/* Empty scene: post_reset_redraw must NOT clear non-scene (vmGraph) main_surface! */
	scene_unregister_sprite(&sp);
	scene_set_wp(0);
	g_clear_calls = 0;
	g_post_redraw();
	assert(g_clear_calls == 0);

	puts("OK");
	return 0;
}
"""
        extra_sources = [
            str(XSYS4 / "subprojects/libsys4/src/system.c"),
            str(XSYS4 / "subprojects/libsys4/src/string.c"),
            str(XSYS4 / "subprojects/libsys4/src/utfsjis.c"),
            str(XSYS4 / "subprojects/libsys4/src/buffer.c"),
            str(XSYS4 / "src/cJSON.c"),
        ]
        self.assertEqual(
            compile_and_run(
                code,
                extra_flags=inc_flags,
                extra_sources=extra_sources,
                extra_ldflags=["-lm"],
            ),
            "OK",
        )

    def test_gfx_recover_gl_invokes_post_reset_redraw_only_without_main_backup_real_c(self):
        fn_recover = extract_c_function("src/video.c", "bool gfx_recover_gl_if_needed")
        code = (
            r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef unsigned int GLuint;
typedef unsigned int GLenum;
typedef int GLint;
typedef int GLsizei;
typedef float GLfloat;
typedef unsigned char GLboolean;
typedef void *SDL_GLContext;

enum {
	GL_NO_ERROR = 0,
	GL_FRAMEBUFFER = 1,
	GL_TRUE = 1,
	GL_FALSE = 0,
	GL_COLOR_BUFFER_BIT = 0x4000,
	GL_RGBA = 0x1908,
	GL_RGB = 0x1907,
};

enum gfx_texture_backup_priority {
	GFX_TEX_BACKUP_REQUIRED = 0,
	GFX_TEX_BACKUP_RELOADABLE = 1,
	GFX_TEX_BACKUP_CACHE = 2,
};

typedef struct texture {
	GLuint handle;
	int w, h;
	bool opaque;
	uint32_t ctx_gen;
} Texture;

struct tracked_tex_entry {
	GLuint handle;
	int w, h;
	GLenum internal_format;
	bool skip_backup;
	bool rgb_only;
	bool has_remap_alias;
	uint8_t backup_priority;
	uint8_t state;
};

struct backup_tex_entry {
	GLuint old_handle;
	int w, h;
	GLenum internal_format;
	GLint min_filter, mag_filter, wrap_s, wrap_t;
	bool rgb_only;
	uint8_t backup_priority;
	uint8_t *pixels;
};

struct remap_tex_entry {
	uint32_t orig_gen;
	GLuint orig_handle;
	uint32_t cur_gen;
	GLuint cur_handle;
	uint8_t state;
};

typedef void (*gfx_reset_callback)(void *user);
typedef void (*gfx_post_reset_redraw_fn)(void);
struct reset_cb_entry { gfx_reset_callback cb; void *user; };

static int dummy_win = 1, dummy_ctx = 1;
static struct {
	void *window;
	int w, h;
	struct { SDL_GLContext context; GLuint vao, vbo, quad_vbo, rect_ibo, line_ibo; } gl;
} sdl = { .window = &dummy_win, .w = 640, .h = 480, .gl = { .context = &dummy_ctx } };
static struct { int view_width, view_height; } config = { 640, 480 };
static struct { GLuint program; } default_shader = {0};
static struct { GLuint program; } upscaler = {0};

static bool gfx_initialized = true;
static bool gfx_recovering = false;
static bool gfx_force_gl_reset = true;
static bool gfx_probe_gl_reset = false;
static uint32_t gfx_ctx_gen = 1;
static GLuint job_rect_vao, job_line_vao, job_quad_vao;
static GLuint offscreen_draw_fbo, offscreen_read_fbo, offscreen_draw_tex, offscreen_read_tex;
static GLuint pinned_draw_tex;
static bool pinned_draw_bound;
static int pinned_draw_depth;
static GLuint main_surface_fb = 5;
static Texture main_surface = { .handle = 1, .w = 640, .h = 480, .ctx_gen = 1 };
static Texture *view = &main_surface;
static bool frame_presented_for_update_view = false;
static bool last_swap_succeeded = false;

static struct backup_tex_entry backup_main_surface = {0};
static bool has_backup_main_surface = false;
static struct backup_tex_entry *backup_tex_list = NULL;
static size_t backup_tex_count = 0;
static struct tracked_tex_entry tracked_slot = {0};
static struct remap_tex_entry remap_table[4];
static size_t remap_cap = 4;
static struct reset_cb_entry reset_callbacks[2];
static size_t nr_reset_callbacks = 0;
static gfx_post_reset_redraw_fn post_reset_redraw_cb = NULL;

static int g_reset_cb_calls = 0;
static int g_redraw_calls = 0;
static int g_redraw_saw_reset_cb_done = 0;
static int g_upload_main_calls = 0;
static GLuint g_next_tex = 10;

static SDL_GLContext ensure_current_gl_context(bool allow) { (void)allow; return sdl.gl.context; }
static bool gfx_needs_gl_reset(void) { return gfx_force_gl_reset; }
static GLenum glGetError(void) { return GL_NO_ERROR; }
static void clear_live_textures(void) { memset(&tracked_slot, 0, sizeof(tracked_slot)); }
static void gl_initialize(void) {}
static void main_surface_init(int w, int h) {
	main_surface_fb = 9;
	main_surface.handle = ++g_next_tex;
	main_surface.w = w; main_surface.h = h;
	main_surface.ctx_gen = gfx_ctx_gen;
}
static GLenum upload_backup_entry(const struct backup_tex_entry *b, GLuint handle) {
	if (handle == main_surface.handle) g_upload_main_calls++;
	return b->internal_format;
}
static void glBindFramebuffer(GLenum t, GLuint fb) { (void)t; (void)fb; }
static void glColorMask(GLboolean r, GLboolean g, GLboolean b, GLboolean a) { (void)r;(void)g;(void)b;(void)a; }
static void glClearColor(GLfloat r, GLfloat g, GLfloat b, GLfloat a) { (void)r;(void)g;(void)b;(void)a; }
static void glClear(GLenum m) { (void)m; }
static void glViewport(GLint x, GLint y, GLsizei w, GLsizei h) { (void)x;(void)y;(void)w;(void)h; }
static void apply_draw_target_color_mask(GLuint h) { (void)h; }
static void glGenTextures(GLsizei n, GLuint *out) { (void)n; *out = ++g_next_tex; }
static void track_live_texture(GLuint h, int w, int hh, GLenum fmt, bool skip, bool rgb_only) {
	tracked_slot = (struct tracked_tex_entry){ .handle = h, .w = w, .h = hh, .internal_format = fmt, .skip_backup = skip, .rgb_only = rgb_only, .state = 1 };
}
static struct tracked_tex_entry *find_live_texture(GLuint h) { return tracked_slot.handle == h ? &tracked_slot : NULL; }
static void build_alpha_mask_from_bytes(struct tracked_tex_entry *e, const uint8_t *p, size_t s, bool *a) { (void)e;(void)p;(void)s;(void)a; }
static void remap_insert(uint32_t og, GLuint oh, uint32_t cg, GLuint ch) { (void)og;(void)oh;(void)cg;(void)ch; }
static struct remap_tex_entry *remap_find(uint32_t g, GLuint h) { (void)g;(void)h; return NULL; }
static bool gfx_remap_texture(Texture *t) { (void)t; return true; }
static void gfx_release_context_backup(void) { has_backup_main_surface = false; backup_tex_list = NULL; backup_tex_count = 0; }
static void gfx_update_screen_scale(void) {}

static void mock_reset_cb(void *u) { (void)u; g_reset_cb_calls++; }
static void mock_post_redraw(void) {
	g_redraw_calls++;
	if (g_reset_cb_calls > 0) g_redraw_saw_reset_cb_done++;
}

"""
            + fn_recover
            + r"""

int main(void) {
	reset_callbacks[0] = (struct reset_cb_entry){ .cb = mock_reset_cb, .user = NULL };
	nr_reset_callbacks = 1;
	post_reset_redraw_cb = mock_post_redraw;

	/* Case 1: GL recovery WITHOUT main_surface backup -> MUST invoke post_reset_redraw_cb AFTER reset callbacks! */
	has_backup_main_surface = false;
	gfx_force_gl_reset = true;
	assert(gfx_recover_gl_if_needed());
	assert(g_reset_cb_calls == 1);
	assert(g_redraw_calls == 1);
	assert(g_redraw_saw_reset_cb_done == 1);
	assert(g_upload_main_calls == 0);

	/* Case 2: GL recovery WITH main_surface backup + reloadable auxiliary entry ->
	 * restores backed-up main_surface (NO redundant redraw) and preserves auxiliary backup_priority! */
	uint8_t dummy_px[4] = { 1, 2, 3, 255 };
	backup_main_surface = (struct backup_tex_entry){ .w = 640, .h = 480, .internal_format = GL_RGBA, .pixels = dummy_px };
	has_backup_main_surface = true;
	struct backup_tex_entry aux = {
		.old_handle = 50, .w = 16, .h = 16, .internal_format = GL_RGBA,
		.backup_priority = GFX_TEX_BACKUP_RELOADABLE, .pixels = dummy_px,
	};
	backup_tex_list = &aux;
	backup_tex_count = 1;
	gfx_force_gl_reset = true;
	assert(gfx_recover_gl_if_needed());
	assert(g_reset_cb_calls == 2);
	assert(g_upload_main_calls == 1);
	assert(g_redraw_calls == 1); /* unchanged: did not clobber backed-up main_surface */
	assert(tracked_slot.backup_priority == GFX_TEX_BACKUP_RELOADABLE);

	puts("OK");
	return 0;
}
"""
        )
        self.assertEqual(compile_and_run(code), "OK")


if __name__ == "__main__":
    unittest.main()
