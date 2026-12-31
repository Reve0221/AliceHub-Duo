#!/usr/bin/env python3
"""Renders the screen transitions with a real GLES 3.0 context and checks the pixels.

Every pixel of the two scenes encodes where it comes from: red and green hold its
coordinates, blue is 0 in the old scene and 255 in the new one.
"""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

if __package__:
    from .native_harness import LINK_STUBS
    from .test_flat_and_blur_perf_regressions import CC, ROOT, find_gles_env, run_gles_binary
else:
    from native_harness import LINK_STUBS
    from test_flat_and_blur_perf_regressions import CC, ROOT, find_gles_env, run_gles_binary

W, H = 320, 240

HARNESS = r"""
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

#include "system4.h"
#include "system4/cg.h"
#include "asset_manager.h"
#include "effect.h"
#include "gfx/gfx.h"
#include "xsystem4.h"

struct config config = { .game_name = "effects", .view_width = 320, .view_height = 240, .text_x_scale = 1.0f };

// The alpha map: CG 1 shows the left side first, the others are missing.
struct cg *asset_cg_load(int no)
{
	if (no != 1)
		return NULL;
	struct cg *cg = xcalloc(1, sizeof(struct cg));
	cg->metrics.w = 320;
	cg->metrics.h = 240;
	cg->metrics.has_pixel = cg->metrics.has_alpha = true;
	uint8_t *p = cg->pixels = xcalloc(320 * 240, 4);
	for (int i = 0; i < 320 * 240; i++)
		p[i * 4 + 3] = (i % 320) * 255 / 319;
	return cg;
}

void cg_free(struct cg *cg)
{
	free(cg->pixels);
	free(cg);
}

void icon_init(void) {}
void icon_fini(void) {}

static void make_scene(Texture *t, int blue)
{
	uint8_t *p = xmalloc(320 * 240 * 4);
	for (int y = 0; y < 240; y++) {
		for (int x = 0; x < 320; x++) {
			uint8_t *q = p + (y * 320 + x) * 4;
			q[0] = x * 255 / 319; q[1] = y * 255 / 239; q[2] = blue; q[3] = 255;
		}
	}
	gfx_init_texture_with_pixels(t, 320, 240, p);
	free(p);
}

static void draw(FILE *out, int type, float progress, Texture *dst, Texture *old, Texture *new)
{
	gfx_fill(dst, 0, 0, 320, 240, 255, 0, 255);
	effect_update_texture(type, dst, old, new, progress);
	uint8_t *p = gfx_get_pixels(dst);
	assert(p);
	fwrite(p, 4, 320 * 240, out);
	free(p);
}

int main(void)
{
	gfx_init();
	gfx_draw_init();
	Texture dst = {0}, old, new;
	make_scene(&dst, 0);
	make_scene(&old, 0);
	make_scene(&new, 255);
	FILE *out = fopen("frames", "wb");

	assert(!effect_set_mask(2));
	draw(out, EFFECT_AMAP_CROSSFADE, 0.5f, &dst, &old, &new);
	assert(effect_set_mask(1));
	for (int type = 1; type < NR_EFFECTS; type++) {
		static const float progress[] = { 0.0f, 0.25f, 0.5f, 0.75f, 1.0f };
		for (int i = 0; i < 5; i++)
			draw(out, type, progress[i], &dst, &old, &new);
	}
	fclose(out);
	assert(glGetError() == GL_NO_ERROR);
	return 0;
}
"""


class EffectTransitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        includes = find_gles_env()
        if not includes:
            raise unittest.SkipTest("SDL2, cglm or GLES3 headers unavailable")
        lib = ROOT / "subprojects/libsys4"
        header = (ROOT / "include/effect.h").read_text(encoding="utf-8")
        cls.types = {name: int(no) for name, no in re.findall(r"EFFECT_(\w+)\s*= (\d+)", header)}
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            src = directory / "effects.c"
            src.write_text(HARNESS, encoding="utf-8")
            exe = directory / "effects"
            subprocess.run([
                CC, "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror",
                "-Wno-unused-parameter", "-Wno-sign-compare", "-Wno-type-limits",
                "-DUSE_GLES", f'-DXSYS4_DATA_DIR="{ROOT}"',
                *(f"-I{path}" for path in includes),
                f"-I{ROOT / 'include'}", f"-I{ROOT / 'src'}", f"-I{lib / 'include'}",
                str(src), str(ROOT / "src/effect.c"), str(ROOT / "src/video.c"),
                str(ROOT / "src/draw.c"), str(ROOT / "src/shader_cache.c"),
                *(str(lib / "src" / f"{name}.c") for name in (
                    "system", "string", "file", "utfsjis", "hashtable", "mt19937int")),
                *LINK_STUBS,
                "-l:libSDL2-2.0.so.0", "-l:libGLESv2.so.2", "-lz", "-lm",
                "-o", str(exe),
            ], check=True)
            try:
                result = run_gles_binary(exe, directory)
            except subprocess.CalledProcessError as error:
                raise AssertionError(f"{error.stdout}\n{error.stderr}") from None
            cls.log = result.stderr
            cls.frames = (directory / "frames").read_bytes()

    def frame(self, index):
        size = W * H * 4
        data = self.frames[index * size:(index + 1) * size]
        self.assertEqual(len(data), size)
        return lambda x, y: tuple(data[(y * W + x) * 4:(y * W + x) * 4 + 3])

    def effect(self, name, progress):
        return self.frame(1 + (self.types[name] - 1) * 5 + int(progress * 4))

    def assert_pixel(self, frame, x, y, source, scene, tolerance=4, msg=None):
        """The pixel at x, y shows the given place of a scene (0: old, 1: new)."""
        expected = (source[0] * 255 / (W - 1), source[1] * 255 / (H - 1), scene * 255)
        pixel = frame(x, y)
        self.assertTrue(all(abs(a - b) <= tolerance for a, b in zip(pixel, expected)),
                        f"{msg or ''} pixel ({x}, {y}) is {pixel}, expected {expected}")

    POINTS = [(3, 3), (W - 4, 4), (5, H - 5), (W // 2, H // 2), (77, 150), (250, 60), (W - 3, H - 3)]

    def test_starts_with_the_old_scene_and_ends_with_the_new_one(self):
        for name in ("CROSSFADE", "AMAP_CROSSFADE", "AMAP_CROSSFADE2", "BLIND_DOWN_LR",
                     "PENTAGRAM_IN_OUT", "PENTAGRAM_OUT_IN", "HEXAGRAM_IN_OUT", "HEXAGRAM_OUT_IN",
                     "VERTICAL_BAR_BLUR", "ROTATE_IN", "ROTATE_OUT_CW", "ROTATE_IN_CW",
                     "POLYGON_ROTATE_Y", "POLYGON_ROTATE_Y_CW", "POLYGON_ROTATE_X_CW", "POLYGON_ROTATE_X",
                     "HORIZONTAL_ZIGZAG", "LINEAR_BLUR_HD", "VERTICAL_BAR_BLUR_HD",
                     "CROSSFADE_LR", "CROSSFADE_RL"):
            for x, y in self.POINTS:
                # The largest star does not reach the corners.
                if name.endswith(("_IN_OUT", "_OUT_IN")) and (x - W / 2) ** 2 + (y - H / 2) ** 2 > 180 ** 2:
                    continue
                # The first pixels of an alpha map are partly visible from the start.
                if x >= 20 or not name.startswith("AMAP"):
                    self.assert_pixel(self.effect(name, 0), x, y, (x, y), 0, msg=f"{name} at 0:")
                self.assert_pixel(self.effect(name, 1), x, y, (x, y), 1, msg=f"{name} at 1:")

    def test_alpha_map(self):
        for name in ("AMAP_CROSSFADE", "AMAP_CROSSFADE2"):
            for progress in (0.25, 0.5, 0.75):
                frame = self.effect(name, progress)
                edge = int(W * progress)
                self.assert_pixel(frame, edge - 10, 100, (edge - 10, 100), 1)
                self.assert_pixel(frame, edge + 30, 100, (edge + 30, 100), 0)
        # Without a mask it is a plain crossfade.
        self.assertAlmostEqual(self.frame(0)(40, 40)[2], 128, delta=2)
        self.assertAlmostEqual(self.frame(0)(280, 200)[2], 128, delta=2)

    def test_blinds_open_from_the_left_and_the_top(self):
        frame = self.effect("BLIND_DOWN_LR", 0.75)
        self.assert_pixel(frame, 2, H - 2, (2, H - 2), 1)
        self.assert_pixel(frame, W - 2, 2, (W - 2, 2), 1)
        early = self.effect("BLIND_DOWN_LR", 0.25)
        self.assert_pixel(early, W - 2, H - 2, (W - 2, H - 2), 0)

    def test_stars(self):
        for star in ("PENTAGRAM", "HEXAGRAM"):
            grows, shrinks = self.effect(f"{star}_IN_OUT", 0.25), self.effect(f"{star}_OUT_IN", 0.75)
            self.assert_pixel(grows, W // 2, H // 2, (W // 2, H // 2), 1, msg=star)
            self.assert_pixel(shrinks, W // 2, H // 2, (W // 2, H // 2), 0, msg=star)
            for x, y in ((4, 4), (W - 5, 4), (4, H - 5), (W - 5, H - 5)):
                self.assert_pixel(grows, x, y, (x, y), 0, msg=star)
                self.assert_pixel(shrinks, x, y, (x, y), 1, msg=star)
        # Quarter turns: a pentagram of radius 80 at 45 degrees has a point at the lower right.
        frame = self.effect("PENTAGRAM_IN_OUT", 0.25)
        self.assert_pixel(frame, W // 2 + 70, H // 2 + 70, (W // 2 + 70, H // 2 + 70), 1)
        self.assert_pixel(frame, W // 2 - 70, H // 2 - 70, (W // 2 - 70, H // 2 - 70), 0)

    def test_rotation(self):
        cx, cy = W // 2, H // 2
        # After a quarter turn, what was to the right of the centre is below it, or above it.
        self.assert_pixel(self.effect("ROTATE_IN_CW", 0.25), cx, cy + 20, (cx + 80, cy), 1)
        self.assert_pixel(self.effect("ROTATE_IN", 0.25), cx, cy - 20, (cx + 80, cy), 1)
        self.assert_pixel(self.effect("ROTATE_OUT_CW", 0.25), cx, cy + 30, (cx + 40, cy), 0)
        # The other scene is behind.
        self.assert_pixel(self.effect("ROTATE_IN_CW", 0.25), 5, 5, (5, 5), 0)
        self.assert_pixel(self.effect("ROTATE_OUT_CW", 0.75), 5, 5, (5, 5), 1)

    def test_polygon_rotation(self):
        cx, cy = W // 2, H // 2
        black = (0, 0, 0)
        for name, near, far in (("POLYGON_ROTATE_Y", (60, 4), (W - 60, 4)),
                                ("POLYGON_ROTATE_Y_CW", (W - 60, 4), (60, 4)),
                                ("POLYGON_ROTATE_X", (4, 45), (4, H - 45)),
                                ("POLYGON_ROTATE_X_CW", (4, H - 45), (4, 45))):
            for progress, scene in ((0.25, 0), (0.75, 1)):
                frame = self.effect(name, progress)
                # The near edge fills the screen, the far one does not.
                points = (near, far) if scene == 0 else (far, near)
                self.assertNotEqual(frame(*points[0]), black, name)
                self.assertEqual(frame(*points[1]), black, name)
                self.assert_pixel(frame, cx, cy, (cx, cy), scene, tolerance=70, msg=name)
                self.assertEqual(frame(cx, cy)[2], scene * 255)

    def test_directions(self):
        for name, first, last in (("CROSSFADE_LR", 5, W - 5), ("CROSSFADE_RL", W - 5, 5)):
            frame = self.effect(name, 0.5)
            self.assertGreater(frame(first, 100)[2], 200, name)
            self.assertLess(frame(last, 100)[2], 55, name)
        # A blur along one axis keeps the other one.
        for name, kept in (("LINEAR_BLUR", 1), ("LINEAR_BLUR_HD", 1),
                           ("VERTICAL_BAR_BLUR", 0), ("VERTICAL_BAR_BLUR_HD", 0)):
            a, b = self.effect(name, 0.5)(20, 15), self.effect(name, 0.5)(W - 20, H - 15)
            self.assertGreater(abs(a[kept] - b[kept]), 200, name)
            self.assertLess(abs(a[1 - kept] - b[1 - kept]), 190, name)
        frame = self.effect("HORIZONTAL_ZIGZAG", 0.25)
        self.assertTrue(all(abs(frame(160, y)[1] - y * 255 / (H - 1)) <= 3 for y in range(0, H, 7)))
        self.assertGreater(len({frame(160, y)[0] for y in range(0, H, 7)}), 10)

    def test_zoom_blend_blur_shows_the_new_scene(self):
        for progress in (0, 0.25, 0.5, 0.75, 1):
            frame = self.effect("ZOOM_BLEND_BLUR", progress)
            self.assertGreaterEqual(frame(100, 100)[2], 250)
        wide = self.effect("ZOOM_BLEND_BLUR", 0)
        close = self.effect("ZOOM_BLEND_BLUR", 0.5)
        self.assertGreater(wide(W - 5, 100)[0] - wide(5, 100)[0], 220)
        self.assertLess(close(W - 5, 100)[0] - close(5, 100)[0], 60)


class System35StarTests(unittest.TestCase):
    """The star of xsystem35 is a hole in the upper texture that shows the lower one."""

    def test_shrinking_star_shows_the_old_scene(self):
        source = (ROOT.parent / "xsystem35/src/effect.c").read_text(encoding="utf-8")
        draw = re.search(r"^static void polygon_mask_draw\(struct effect \*eff, float progress\) \{.*?^\}",
                         source, re.M | re.S).group(0)
        code = r"""
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#define M_PIf 3.14159265f
#define max(a, b) ((a) > (b) ? (a) : (b))
enum effect_type { EFFECT_PENTAGRAM_IN_OUT, EFFECT_PENTAGRAM_OUT_IN, EFFECT_HEXAGRAM_IN_OUT, EFFECT_HEXAGRAM_OUT_IN,
	EFFECT_WINDMILL, EFFECT_WINDMILL_180, EFFECT_WINDMILL_360 };
enum { SDL_BLENDMODE_BLEND };
typedef struct { int x, y, w, h; } SDL_Rect;
typedef struct { int id; } EffectTexture;
typedef int SDL_Texture;
struct effect { enum effect_type type; SDL_Rect dst_rect; EffectTexture *tx_old, *tx_new; };
struct polygon_mask_effect { struct effect f; SDL_Texture *tx_tmp; };
static int gfx_renderer, target, upper, lower;
static float radius;
static void SDL_SetRenderTarget(int r, SDL_Texture *t) { (void)r; target = t != NULL; }
static void SDL_SetTextureBlendMode(SDL_Texture *t, int m) { (void)t; (void)m; }
static void sdl_RenderTexture(int r, SDL_Texture *t, SDL_Rect *s, SDL_Rect *d) { (void)r; (void)t; (void)s; (void)d; }
static void render_effect_texture(EffectTexture *t, SDL_Rect *s, SDL_Rect *d) { (void)s; (void)d; *(target ? &upper : &lower) = t->id; }
static void draw_pentagram(int x, int y, float r, float a) { (void)x; (void)y; (void)a; radius = r; }
static void draw_hexagram(int x, int y, float r, float a) { draw_pentagram(x, y, r, a); }
static void draw_windmill_90(int w, int h, float a) { draw_pentagram(w, h, 0, a); }
static void draw_windmill_180(int w, int h, float a) { draw_pentagram(w, h, 0, a); }
static void draw_windmill_360(int w, int h, float a) { draw_pentagram(w, h, 0, a); }
""" + draw + r"""
int main(void)
{
	EffectTexture old = { 1 }, new = { 2 };
	SDL_Texture tmp;
	struct polygon_mask_effect e = { { 0, { 0, 0, 640, 480 }, &old, &new }, &tmp };
	for (int type = EFFECT_PENTAGRAM_IN_OUT; type <= EFFECT_HEXAGRAM_OUT_IN; type++) {
		bool shrink = type & 1;
		e.f.type = type;
		polygon_mask_draw(&e.f, 0.25f);
		assert(radius == (shrink ? 480 : 160));
		assert(upper == (shrink ? 2 : 1) && lower == (shrink ? 1 : 2));
	}
	return 0;
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            src, exe = Path(tmp) / "star.c", Path(tmp) / "star"
            src.write_text(code, encoding="utf-8")
            subprocess.run([CC, "-std=gnu11", "-Wall", "-Werror", str(src), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    unittest.main()
