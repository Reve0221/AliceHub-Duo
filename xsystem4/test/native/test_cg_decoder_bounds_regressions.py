#!/usr/bin/env python3
"""Malformed ROU / PCF images and AAR archives must be rejected without touching memory
outside their buffers.

Compiles the real libsys4 decoders with AddressSanitizer and feeds them small files.

Run: PYTHONPATH=xsystem4/test/native python3 -B -m unittest test_cg_decoder_bounds_regressions -v
"""
from __future__ import annotations

from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

LIBSYS4 = Path(__file__).resolve().parents[2] / "subprojects/libsys4"

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "system4.h"
#include "system4/aar.h"
#include "system4/archive.h"
#include "system4/cg.h"
#include "system4/file.h"
#include "system4/pcf.h"
#include "system4/rou.h"

/* The part inside a PCF: a WxH image whose pixels are 1, 2, 3... */
struct cg *cg_load_buffer(uint8_t *buf, size_t size)
{
	if (size < 12)
		return NULL;
	struct cg *cg = xcalloc(1, sizeof(struct cg));
	memcpy(&cg->metrics.w, buf + 4, 4);
	memcpy(&cg->metrics.h, buf + 8, 4);
	uint32_t *px = xcalloc((size_t)cg->metrics.w * cg->metrics.h, 4);
	for (int i = 0; i < cg->metrics.w * cg->metrics.h; i++)
		px[i] = i + 1;
	cg->pixels = px;
	return cg;
}

void cg_free(struct cg *cg)
{
	free(cg->pixels);
	free(cg);
}

int main(int argc, char **argv)
{
	if (!strcmp(argv[1], "aar")) {
		int error = 0;
		struct aar_archive *ar = aar_open(argv[2], 0, &error);
		if (!ar)
			return 1;
		struct archive_data *data = archive_get(&ar->ar, 0);
		puts(data ? "loaded" : "missing");
		if (data)
			archive_free_data(data);
		archive_free(&ar->ar);
		return 0;
	}
	size_t size;
	uint8_t *data = file_read(argv[2], &size);
	/* file_read() pads its buffer; use an exact one so that ASan sees overreads. */
	uint8_t *exact = malloc(size);
	memcpy(exact, data, size);
	free(data);
	struct cg cg = {0};
	if (!strcmp(argv[1], "rou"))
		rou_extract(exact, size, &cg);
	else
		pcf_extract(exact, size, &cg);
	free(exact);
	if (!cg.pixels) {
		puts("rejected");
		return 0;
	}
	for (int y = 0; y < cg.metrics.h; y++) {
		for (int x = 0; x < cg.metrics.w; x++)
			printf("%s%x", x ? " " : "", ((uint32_t *)cg.pixels)[y * cg.metrics.w + x]);
		putchar('\n');
	}
	free(cg.pixels);
	return 0;
}
"""


def rou(width: int, height: int, pixels: bytes, alpha: bytes, *, pixels_size: int | None = None,
        alpha_size: int | None = None) -> bytes:
    header = bytearray(0x44)
    header[:4] = b"ROU\0"
    struct.pack_into("<I", header, 8, len(header))
    struct.pack_into("<III", header, 0x14, width, height, 24)
    struct.pack_into("<II", header, 0x24, len(pixels) if pixels_size is None else pixels_size,
                     len(alpha) if alpha_size is None else alpha_size)
    return bytes(header) + pixels + alpha


def pcf(canvas: tuple[int, int], pos: tuple[int, int], part: tuple[int, int]) -> bytes:
    body = struct.pack("<iiiii", 1, *canvas, 32, 0)
    out = b"pcf " + struct.pack("<i", len(body)) + body
    out += b"ptdl" + struct.pack("<iiiii", 16, *pos, 0, 0)
    return out + b"pcgd" + struct.pack("<i", 12) + b"QNT\0" + struct.pack("<ii", *part)


class CgDecoderBoundsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls._tmp.name)
        cls.binary = cls.dir / "harness"
        (cls.dir / "harness.c").write_text(HARNESS, encoding="utf-8")
        sources = ["aar", "archive", "buffer", "file", "hashtable", "pcf", "rou", "string", "system", "utfsjis", "zlib"]
        build = subprocess.run(
            ["cc", "-std=gnu11", "-g", "-D_DEFAULT_SOURCE", "-fsanitize=address,undefined",
             "-fno-sanitize-recover=undefined", f"-I{LIBSYS4 / 'include'}", f"-I{LIBSYS4 / 'src'}",
             str(cls.dir / "harness.c"), *(str(LIBSYS4 / f"src/{name}.c") for name in sources),
             "-lz", "-lm", "-lpthread", "-o", str(cls.binary)],
            capture_output=True, text=True,
        )
        if build.returncode:
            raise AssertionError(f"Compile failed:\n{build.stderr}")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def decode(self, kind: str, data: bytes) -> list[str]:
        path = self.dir / "input"
        path.write_bytes(data)
        run = subprocess.run([str(self.binary), kind, str(path)], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr[-3000:])
        return run.stdout.splitlines()

    def test_rou_decodes_pixels_and_alpha(self) -> None:
        self.assertEqual(self.decode("rou", rou(2, 1, bytes([1, 2, 3, 4, 5, 6]), bytes([7, 8]))), ["7010203 8040506"])

    def test_rou_rejects_truncated_header(self) -> None:
        whole = rou(2, 1, bytes(6), bytes(2))
        for size in (4, 0x18, 0x2b, 0x43):
            with self.subTest(size=size):
                self.assertEqual(self.decode("rou", whole[:size]), ["rejected"])

    def test_rou_rejects_sizes_that_only_match_after_wrapping(self) -> None:
        # 65536 * 65537 == 65536 (mod 2^32), and so is the size of the mask.
        self.assertEqual(self.decode("rou", rou(65536, 65537, b"", bytes(65536))), ["rejected"])
        # header + pixels + alpha == file size (mod 2^32).
        self.assertEqual(self.decode("rou", rou(2, 1, bytes(6), b"", pixels_size=6, alpha_size=0)), ["ff000000 ff000000"])
        self.assertEqual(self.decode("rou", rou(2, 1, bytes(6), b"", pixels_size=0x80000003, alpha_size=0x80000003)),
                         ["rejected"])

    def test_pcf_places_the_part_on_the_canvas(self) -> None:
        self.assertEqual(self.decode("pcf", pcf((3, 3), (1, 1), (2, 2))), ["0 0 0", "0 1 2", "0 3 4"])

    def test_pcf_clips_parts_that_leave_the_canvas(self) -> None:
        self.assertEqual(self.decode("pcf", pcf((3, 2), (2, 1), (2, 2))), ["0 0 0", "0 0 1"])
        self.assertEqual(self.decode("pcf", pcf((3, 2), (-1, -1), (2, 2))), ["4 0 0", "0 0 0"])
        for pos in ((3, 0), (0, 2), (-2, 0), (2**31 - 1, 2**31 - 1), (-(2**31), -(2**31))):
            with self.subTest(pos=pos):
                self.assertEqual(self.decode("pcf", pcf((3, 2), pos, (2, 2))), ["0 0 0", "0 0 0"])

    def test_pcf_rejects_invalid_canvas(self) -> None:
        for canvas in ((0, 4), (-1, 4), (65536, 65536), (2**31 - 1, 2)):
            with self.subTest(canvas=canvas):
                self.assertEqual(self.decode("pcf", pcf(canvas, (0, 0), (2, 2))), ["rejected"])

    def test_aar_v0_symlink_without_target_is_missing(self) -> None:
        # The offset of the first entry doubles as the end of the index.
        entry = struct.pack("<IIi", 30, 0, -1) + b"a.txt\0"
        self.assertEqual(self.decode("aar", b"AAR\0" + struct.pack("<II", 0, 1) + entry), ["missing"])


if __name__ == "__main__":
    unittest.main()
