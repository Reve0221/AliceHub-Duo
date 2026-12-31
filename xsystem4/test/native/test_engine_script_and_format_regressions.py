#!/usr/bin/env python3
"""Script VM, HLL, FLAT/3D and file format regressions found by comparing with the upstream engine
and by fuzzing the parsers."""

import unittest
from pathlib import Path

from native_harness import LINK_STUBS
from test_haharanman_regressions import LIBSYS4_CORE, LIBSYS4_DIR, ROOT, compile_and_run, extract_function

VM_SOURCES = [
    ROOT / "src" / "vm.c",
    ROOT / "src" / "vm_v12.c",
    ROOT / "src" / "page.c",
    ROOT / "src" / "heap.c",
    *LIBSYS4_CORE,
]
VM_FLAGS = [*LINK_STUBS, "-w", "-D_DEFAULT_SOURCE", "-lz", "-lm", "-lpthread"]

VM_PRELUDE = r'''
#define VM_PRIVATE
#include <assert.h>
#include <setjmp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "system4.h"
#include "system4/ain.h"
#include "system4/instructions.h"
#include "system4/string.h"
#include "vm.h"
#include "vm/heap.h"
#include "vm/page.h"
#include "vm/v12.h"
#include "xsystem4.h"

const char *__asan_default_options(void) { return "detect_leaks=0"; }  // the VM keeps its state
struct config config;
static int seeded;
void init_libraries(void) {}
void modifier_on_ain_init(void) {}
void modifier_before_method(void) {}
static int returns, first_return = -1;
void modifier_after_method_return(void)
{
	if (!returns++)
		first_return = call_stack[call_stack_ptr - 1].fno;
}
void math_seed_for_new_session(void) { seeded++; }
void quicksave_cancel_pending(void) {}
void screenshot_cancel_pending(void) {}
bool input_is_force_quit_requested(void) { return false; }
const char *display_sjis0(const char *s) { return s; }
const char *display_sjis1(const char *s) { return s; }
void log_message(const char *log, const char *fmt, ...) {}
void vm_get_last_hll_call(const char **l, const char **f) { *l = NULL; *f = NULL; }

static uint8_t code[1024];
static uint32_t code_len;
static void op(int o) { code[code_len++] = o; code[code_len++] = o >> 8; }
static void arg(int32_t v) { memcpy(code + code_len, &v, 4); code_len += 4; }
static void op1(int o, int32_t a) { op(o); arg(a); }
static struct ain_function functions[4];
static struct ain program;
static int32_t begin_function(int fno, const char *name)
{
	functions[fno].name = (char *)name;
	functions[fno].return_type.data = AIN_INT;
	op1(FUNC, fno);
	return functions[fno].address = code_len;
}
static void new_program(int version, int minor)
{
	memset(functions, 0, sizeof(functions));
	program = (struct ain) {
		.version = version, .minor_version = minor, .alloc = -1, .msgf = -1,
		.code = code, .code_size = sizeof(code), .functions = functions, .nr_functions = 4,
	};
	code_len = 0;
	initialize_instructions(version);
	for (int i = 0; i < 4; i++)
		functions[i].struct_type = functions[i].enum_type = -1;
}
static int run(void)
{
	program.code_size = code_len;
	return vm_execute_ain(&program);
}
'''


class ScriptVmTests(unittest.TestCase):
    def test_games_with_a_return_hook_reach_it(self):
        out = compile_and_run(VM_PRELUDE + r'''
static int returns_of_callee(void)
{
	new_program(6, 0);
	begin_function(1, "SceneBattle@calcResult");
	op1(PUSH, 7); op(RETURN); op1(ENDFUNC, 1);
	begin_function(0, "main");
	op1(CALLFUNC, 1); op(RETURN);
	returns = 0;
	assert(run() == 7);
	return returns;
}

int main(void)
{
	assert(returns_of_callee() == 0);

	// The hook has to run while the frame of the returning function is still there.
	bool *games[] = { &game_rance01, &game_rance02, &game_rance03, &game_rance8, &game_rance9, &game_daiteikoku };
	for (int i = 0; i < 6; i++) {
		*games[i] = true;
		first_return = -1;
		assert(returns_of_callee() >= 1 && first_return == 1);
		*games[i] = false;
	}
	puts("OK");
	return 0;
}
''', VM_SOURCES, VM_FLAGS)
        self.assertIn("OK", out)

    def test_getpart_jump_global_reference_and_seed(self):
        out = compile_and_run(VM_PRELUDE + r'''
static jmp_buf jumped;
static int stack_at_hll;
void hll_call(int libno, int fno) { stack_at_hll = stack_ptr; longjmp(jumped, 1); }

static int getpart_length(const char *vm_name, int version, int minor)
{
	struct string *strings[1] = { make_string("hello", 5) };
	new_program(version, minor);
	program.strings = strings;
	program.nr_strings = 1;
	begin_function(0, "main");
	op1(S_PUSH, 0); op1(PUSH, 0); op1(PUSH, -1); op(S_GETPART); op(S_LENGTH2); op(RETURN);
	config.vm_name = (char *)vm_name;
	int length = run();
	free_string(strings[0]);
	return length;
}

int main(void)
{
	// Copying to the end of the string for a negative length came with Sys43VM.
	assert(getpart_length("Sys42VM", 6, 0) == 0);
	assert(getpart_length("Sys43VM", 6, 0) == 5);
	assert(getpart_length(NULL, 4, 0) == 0);
	assert(getpart_length(NULL, 6, 0) == 0);
	assert(getpart_length(NULL, 6, 1) == 5);
	config.vm_name = NULL;

	// The original seeds the random number generator at startup since AIN v6.
	seeded = 0;
	getpart_length(NULL, 5, 0);
	assert(seeded == 0);
	getpart_length(NULL, 6, 0);
	assert(seeded == 1);

	// The initial value of a global `ref int` is the index of another global.
	struct ain_variable globals[3] = {
		{ .name = "value", .type = { .data = AIN_INT, .struc = -1 } },
		{ .name = "ref",   .type = { .data = AIN_REF_INT, .struc = -1 } },
		{ .name = "<void>", .type = { .data = AIN_VOID, .struc = -1 } },
	};
	struct ain_initval initvals[2] = {
		{ .global_index = 0, .data_type = AIN_INT, .int_value = 42 },
		{ .global_index = 1, .data_type = AIN_REF_INT, .int_value = 0 },
	};
	new_program(6, 0);
	program.globals = globals;
	program.nr_globals = 3;
	program.global_initvals = initvals;
	program.nr_initvals = 2;
	begin_function(0, "main");
	op(PUSHGLOBALPAGE); op1(PUSH, 1); op(REFREF); op(REF); op(RETURN);
	assert(run() == 42);

	// A jump to a scenario label abandons the frames together with the values
	// that they pushed.
	struct string *strings[1] = { make_string("label", 5) };
	struct ain_scenario_label labels[1] = { { .name = "label" } };
	new_program(6, 0);
	program.strings = strings;
	program.nr_strings = 1;
	program.scenario_labels = labels;
	program.nr_scenario_labels = 1;
	begin_function(0, "main");
	op1(PUSH, 1); op1(PUSH, 2); op1(PUSH, 3); op1(S_PUSH, 0); op(CALLONJUMP); op(SJUMP);
	labels[0].address = code_len;
	op(CALLHLL); arg(0); arg(0);
	if (!setjmp(jumped)) {
		run();
		assert(!"unreachable");
	}
	assert(stack_at_hll == 0);
	puts("OK");
}
''', VM_SOURCES, VM_FLAGS, use_asan=True)
        self.assertEqual(out.strip(), "OK")

    def test_v12_push_back_destructors_and_characters(self):
        out = compile_and_run(VM_PRELUDE + r'''
bool v12_hll_call(int library, int function, int type_parameter);
static int destroyed;
void hll_call(int libno, int fno) { assert(libno == 3); destroyed++; }

static const char *text(int slot) { return heap_get_string(slot)->text; }

int main(void)
{
	struct ain_type ref_array = { .data = AIN_REF_ARRAY, .struc = -1 }, any = { .data = AIN_HLL_PARAM, .struc = -1 };
	struct ain_type integer = { .data = AIN_INT, .struc = -1 }, ref_int = { .data = AIN_REF_INT, .struc = -1 };
	struct ain_type string = { .data = AIN_STRING, .struc = -1 }, ref_string = { .data = AIN_REF_STRING, .struc = -1 };
	struct ain_hll_argument push_args[2] = { { .type = ref_array }, { .type = any } };
	struct ain_hll_argument insert_args[3] = { { .type = ref_array }, { .type = integer }, { .type = any } };
	struct ain_hll_argument char_args[1] = { { .type = ref_int } };
	struct ain_hll_argument pad_args[3] = { { .type = ref_string }, { .type = integer }, { .type = integer } };
	struct ain_hll_function array_functions[2] = {
		{ .name = "PushBack", .return_type = { .data = AIN_VOID }, .nr_arguments = 2, .arguments = push_args },
		{ .name = "Insert", .return_type = { .data = AIN_VOID }, .nr_arguments = 3, .arguments = insert_args },
	};
	struct ain_hll_function int_functions[1] = { { .name = "ToCharacter", .return_type = string, .nr_arguments = 1, .arguments = char_args } };
	struct ain_hll_function string_functions[2] = {
		{ .name = "PadLeft", .return_type = string, .nr_arguments = 3, .arguments = pad_args },
		{ .name = "PadRight", .return_type = string, .nr_arguments = 3, .arguments = pad_args },
	};
	struct ain_hll_function count_function = { .name = "Count", .return_type = { .data = AIN_VOID } };
	struct ain_library libraries[4] = {
		{ .name = "Array", .nr_functions = 2, .functions = array_functions },
		{ .name = "Int", .nr_functions = 1, .functions = int_functions },
		{ .name = "String", .nr_functions = 2, .functions = string_functions },
		{ .name = "Test", .nr_functions = 1, .functions = &count_function },
	};
	struct ain_variable member = { .name = "id", .type = integer };
	struct ain_struct structure = { .name = "s", .constructor = -1, .destructor = 1, .nr_members = 1, .members = &member };

	new_program(12, 0);
	program.libraries = libraries;
	program.nr_libraries = 4;
	program.structures = &structure;
	program.nr_structures = 1;
	begin_function(0, "main"); op1(PUSH, 0); op(RETURN);
	begin_function(1, "s@1"); op(CALLHLL); arg(3); arg(0); arg(-1); op(RETURN);
	functions[1].return_type.data = AIN_VOID;
	run();

	// Only the temporary argument is destroyed. The new element must not start as
	// an object that was never constructed.
	struct ain_type element = { .data = AIN_STRUCT, .struc = 0 };
	int array = heap_alloc_page(v12_array_new(&element, 0, false));
	for (int i = 0; i < 3; i++) {
		int object = alloc_struct(0);
		heap_get_page(object)->values[0].i = 10 + i;
		stack_push(array);
		if (i == 2)
			stack_push(0);
		stack_push(object);
		destroyed = 0;
		assert(v12_hll_call(0, i == 2, AIN_STRUCT));
		assert(destroyed == 1);
	}
	const int expected[3] = { 12, 10, 11 };
	assert(heap_get_page(array)->nr_vars == 3);
	for (int i = 0; i < 3; i++)
		assert(heap_get_page(heap_get_page(array)->values[i].i)->values[0].i == expected[i]);
	destroyed = 0;
	heap_unref(array);
	assert(destroyed == 3);

	// The lead byte of a character is its low byte, as in s[i] and PushBack.
	struct ain_type scalar = { .data = AIN_INT, .struc = -1 };
	int numbers = heap_alloc_page(v12_array_new(&scalar, 1, false));
	const struct { int c; const char *s; } characters[] = { { 0xa082, "\x82\xa0" }, { 'A', "A" }, { 0xb1, "\xb1" }, { 0, "" } };
	for (int i = 0; i < 4; i++) {
		heap_get_page(numbers)->values[0].i = characters[i].c;
		stack_push(numbers); stack_push(0);
		assert(v12_hll_call(1, 0, -1));
		assert(!strcmp(text(stack_pop().i), characters[i].s));
	}
	int s = heap_alloc_string(make_string("ab", 2));
	const struct { int fn, c; const char *s; } pads[] = {
		{ 0, 0x4081, "\x81\x40\x81\x40" "ab" }, { 1, 0x4081, "ab" "\x81\x40\x81\x40" }, { 0, '0', "0000ab" }, { 1, 0, "ab    " },
	};
	for (int i = 0; i < 4; i++) {
		stack_push(s); stack_push(6); stack_push(pads[i].c);
		assert(v12_hll_call(2, pads[i].fn, -1));
		assert(!strcmp(text(stack_pop().i), pads[i].s));
	}
	puts("OK");
}
''', VM_SOURCES, VM_FLAGS, use_asan=True)
        self.assertEqual(out.strip(), "OK")


class FlatAndPartsTests(unittest.TestCase):
    def test_emitter_birth_count_and_inherit_modes(self):
        functions = extract_function("src/parts/flat.c", "emitter_get_birth_count") + \
            "\n#define EMITTER_INHERIT_AT_BIRTH 2\n" + \
            extract_function("src/parts/render.c", "emitter_particle_key")
        out = compile_and_run(r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "system4/flat.h"
''' + functions + r'''
int main(void)
{
	// One particle on the first frame, also for a count of 0.
	for (int count = 0; count <= 1; count++) {
		assert(emitter_get_birth_count(0, count, 60, 10) == 1);
		for (int frame = 1; frame <= 50; frame++)
			assert(emitter_get_birth_count(frame, count, 60, 10) == 0);
	}
	int total = 0;
	for (int frame = 0; frame <= 50; frame++)
		total += emitter_get_birth_count(frame, 7, 60, 10);
	assert(total == 7);

	const struct flat_key_data_graphic birth = {
		.pos_x = 1, .scale_x = 1, .angle_z = 1, .alpha = 10, .add_r = 1, .mul_r = 1, .draw_filter = 1, .reverse_lr = true };
	const struct flat_key_data_graphic now = {
		.pos_x = 2, .scale_x = 2, .angle_z = 2, .alpha = 20, .add_r = 2, .mul_r = 2, .draw_filter = 2, .reverse_tb = true };
	struct flat_key_data_graphic buf;
	struct flat_emitter em = { .inherit_alpha = 2, .inherit_scale = 1, .inherit_rotation = 2, .inherit_reverse_lr = 2 };
	const struct flat_key_data_graphic *key = emitter_particle_key(&em, &birth, &now, &buf);
	assert(key->alpha == 10 && key->angle_z == 1 && key->reverse_lr);
	assert(key->scale_x == 2 && key->add_r == 2 && key->pos_x == 2 && key->reverse_tb);
	em.parent_key_mode = 1;  // all properties are current
	assert(emitter_particle_key(&em, &birth, &now, &buf) == &now);
	em.parent_key_mode = 2;  // all properties are from the birth frame
	key = emitter_particle_key(&em, &birth, &now, &buf);
	assert(key->alpha == 10 && key->scale_x == 1 && key->mul_r == 1 && key->draw_filter == 1);
	em.parent_key_mode = 0;
	assert(emitter_particle_key(&em, NULL, &now, &buf) == &now);
	puts("OK");
}
''', [], ["-lm"])
        self.assertEqual(out.strip(), "OK")

    def test_hit_box_follows_the_scale(self):
        out = compile_and_run(r'''
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "system4.h"
#include "system4/string.h"
#include "parts/parts_internal.h"
bool parts_v2 = false;
static int hit_x, hit_y;
bool parts_common_check_alpha(struct parts_state *s, int x, int y) { hit_x = x; hit_y = y; return true; }
''' + "\n".join(extract_function("src/parts/input.c", name) for name in (
            "parts_hittest_alpha_state", "parts_apply_sprite_deform_pixel", "parts_hittest")) + r'''
static bool hit(struct parts *p, int x, int y) { return parts_hittest(p, 0, (Point){ x, y }); }
int main(void)
{
	static struct parts parent, p;
	parent.global.pos.x = 1000;
	p.parent = &parent;
	p.local.pos.x = 100;
	p.local.pos.y = 50;
	p.global.scale.x = p.global.scale.y = 1.0f;
	p.states[0].type = PARTS_CG;
	// Centered on its position: 40 x 20 pixels.
	p.states[0].common.origin_offset.x = -20;
	p.states[0].common.origin_offset.y = -10;
	p.states[0].common.hitbox = (Rectangle){ 80, 40, 40, 20 };
	assert(hit(&p, 1080, 40) && hit(&p, 1119, 59) && !hit(&p, 1120, 50) && !hit(&p, 1079, 50));

	p.global.scale.x = p.global.scale.y = 0.5f;
	assert(hit(&p, 1090, 45) && hit(&p, 1109, 54) && !hit(&p, 1089, 50) && !hit(&p, 1110, 50) && !hit(&p, 1100, 44));
	p.pixel_decide = true;
	assert(hit(&p, 1100, 50) && hit_x == 20 && hit_y == 10);

	p.global.scale.x = 2.0f;
	assert(hit(&p, 1060, 50) && hit_x == 0 && hit(&p, 1139, 50) && hit_x == 39 && !hit(&p, 1140, 50));
	p.global.scale.x = 0.0f;
	assert(!hit(&p, 1100, 50));
	puts("OK");
}
''', [], [*LINK_STUBS, "-w", "-lm"])
        self.assertEqual(out.strip(), "OK")


class FormatTests(unittest.TestCase):
    def test_disassembler_and_acx_bounds(self):
        out = compile_and_run(r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "system4.h"
#include "system4/ain.h"
#include "system4/dasm.h"
#include "system4/instructions.h"
#include "''' + str(LIBSYS4_DIR / "src" / "acx.c") + r'''"

static struct string *conv(const char *s, size_t n) { return make_string(s, n); }

int main(void)
{
	// A FUNC instruction whose argument is cut off by the end of the section.
	for (size_t size = 1; size <= 14; size++) {
		uint8_t *code = malloc(size);
		for (size_t i = 0; i < size; i++)
			code[i] = i % 6 == 0 ? (FUNC & 0xff) : i % 6 == 1 ? (FUNC >> 8) : 0;
		struct ain ain = { .version = 4, .code = code, .code_size = size };
		struct dasm *dasm = dasm_open(&ain);
		int instructions = 0;
		for (; !dasm_eof(dasm); dasm_next(dasm)) {
			assert(dasm_opcode(dasm) == FUNC && dasm_arg(dasm, 0) == 0);
			instructions++;
		}
		assert(instructions == size / 6);
		dasm_close(dasm);
		free(code);
	}

	// More rows than the data can hold.
	int32_t columns[4] = { 1, ACX_INT, 2, 0 };
	uint8_t acx[20];
	memcpy(acx, columns, 12);
	memset(acx + 12, 7, 8);
	struct acx *a = acx_read(acx, sizeof(acx), conv);
	assert(a && a->nr_lines == 2 && a->lines[1].i == 0x07070707);
	acx_free(a);
	int32_t rows = INT32_MAX;
	memcpy(acx + 8, &rows, 4);
	assert(!acx_read(acx, sizeof(acx), conv));
	puts("OK");
}
''', [LIBSYS4_DIR / "src" / "dasm.c", *LIBSYS4_CORE], [*LINK_STUBS, "-w", "-lz", "-lm"], use_asan=True)
        self.assertEqual(out.strip(), "OK")

    def test_3d_parsers_and_blend_materials(self):
        materials = "\n".join(extract_function("src/3d/model.c", name) for name in (
            "resolve_mesh_material", "material_map_get", "mesh_is_drawn", "mesh_nr_material_groups",
            "material_map_init"))
        materials = materials.replace("static int material_map_get", '''
struct material_map {
	struct material_pair { struct pol_material_group *base, *blend; } *pairs;
	int nr_pairs;
};
static int material_map_get''')
        out = compile_and_run(r'''
#include <assert.h>
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "system4.h"
#include "system4/utfsjis.h"
#include "3d/3d_internal.h"
#undef WARNING
#define WARNING(...) ((void)0)
''' + extract_function("src/3d/particle.c", "parse_error") + "\n"
            + extract_function("src/3d/particle.c", "parse_quoted_string") + "\n" + materials + r'''
const char *__asan_default_options(void) { return "detect_leaks=0"; }  // errors abandon the result
static jmp_buf failed;
static void on_error(const char *message) { longjmp(failed, 1); }

static uint8_t buf[4096];
static size_t len;
static void i32(int32_t v) { memcpy(buf + len, &v, 4); len += 4; }
static void f32(float v) { memcpy(buf + len, &v, 4); len += 4; }
static void str(const char *s) { strcpy((char *)buf + len, s); len += strlen(s) + 1; }

// Parses an exact copy, so that AddressSanitizer sees reads past the end.
#define PARSE(call) ({ \
	uint8_t *data = malloc(len); memcpy(data, buf, len); \
	void *result = setjmp(failed) ? NULL : (void *)(call); \
	free(data); result; })

static struct pol_material_group group(int nr_children, struct pol_material_group *children)
{
	return (struct pol_material_group) { .nr_children = nr_children, .children = children };
}

int main(void)
{
	sys_silent = true;
	sys_error_handler = on_error;

	// Unterminated strings.
	len = 0; str("POL"); i32(1); i32(1); memset(buf + len, 'a', 8); len += 8;
	assert(!PARSE(pol_parse(data, len)));
	len = 0; str("MOT"); i32(0); i32(1); i32(1); memset(buf + len, 'a', 8); len += 8;
	assert(!PARSE(mot_parse(data, len, "x")));
	// A negative count made the allocation smaller than the header.
	len = 0; str("AMT"); i32(1); i32(-1); f32(0); f32(0);
	assert(!PARSE(amt_parse(data, len)));

	// Vertex and UV indices that are out of range.
	len = 0; str("POL"); i32(1);
	i32(1); str("material"); i32(0); i32(0);
	i32(1); i32(0); str("mesh"); i32(0);
	i32(1); f32(1); f32(2); f32(3); i32(0);  // vertices
	i32(1); f32(0.5f); f32(0.5f);            // uvs
	i32(0); i32(0);                          // light uvs, colors
	i32(1); i32(0); i32(9); i32(-1); i32(0); i32(70000); i32(1);
	i32(5); i32(6); i32(7);
	for (int i = 0; i < 9; i++) f32(1);
	i32(0); i32(1); i32(0);
	i32(0);                                  // bones
	struct pol *pol = PARSE(pol_parse(data, len));
	assert(pol && pol->nr_meshes == 1 && pol->meshes[0]->nr_triangles == 1);
	for (int i = 0; i < 3; i++) {
		assert(pol->meshes[0]->triangles[0].vert_index[i] == 0);
		assert(pol->meshes[0]->triangles[0].uv_index[i] == 0);
		assert(pol->meshes[0]->triangles[0].color_index[i] == 0);
	}
	pol_free(pol);

	// A missing quoted string at the end of the text.
	char *text = calloc(1, 1), *at = text;
	assert(!parse_quoted_string(&at));
	free(text);

	// The materials of a mesh with blend UVs and weights are a pair, which comes
	// from the top-level material if the sub-material is a leaf.
	vec2 uv; float weight;
	struct pol_material_group leaves[4] = {0}, pair = group(2, leaves + 2);
	struct pol_material_group subs[2] = { leaves[0], pair }, tops[2] = { group(2, subs), group(0, NULL) };
	struct pol_mesh plain = { .name = "a", .material = 0 };
	struct pol_mesh blended = { .name = "b", .material = 0, .blend_uvs = &uv, .blend_weights = &weight };
	struct pol_mesh weights_only = { .name = "c", .material = 0, .blend_weights = &weight };
	struct pol_mesh single = { .name = "d", .material = 1, .blend_uvs = &uv, .blend_weights = &weight };
	struct pol_mesh collision = { .name = "collision", .material = 1 };
	struct pol_mesh *meshes[] = { &plain, NULL, &blended, &weights_only, &single, &collision };
	struct pol p = { .nr_materials = 2, .materials = tops, .nr_meshes = 6, .meshes = meshes };
	struct pol_material_group *base, *blend;
	resolve_mesh_material(&p, &plain, 0, &base, &blend);
	assert(base == &subs[0] && !blend);
	resolve_mesh_material(&p, &plain, 1, &base, &blend);
	assert(base == &leaves[2] && !blend);
	resolve_mesh_material(&p, &blended, 0, &base, &blend);
	assert(base == &subs[0] && blend == &subs[1]);
	resolve_mesh_material(&p, &blended, 1, &base, &blend);
	assert(base == &leaves[2] && blend == &leaves[3]);
	resolve_mesh_material(&p, &weights_only, 1, &base, &blend);
	assert(base == &leaves[2] && !blend);
	resolve_mesh_material(&p, &single, 0, &base, &blend);
	assert(base == &tops[1] && !blend);

	// Looking up a mesh again, as a GL reset does, finds the same material.
	struct material_map map;
	material_map_init(&map, &p);
	assert(map.nr_pairs == 5);
	assert(material_map_get(&map, &p, &plain, 1) == material_map_get(&map, &p, &weights_only, 1));
	assert(material_map_get(&map, &p, &blended, 1) != material_map_get(&map, &p, &plain, 1));
	assert(map.nr_pairs == 5);
	free(map.pairs);
	puts("OK");
}
''', [ROOT / "src" / "3d" / "parser.c", ROOT / "src" / "3d" / "mpr.c", *LIBSYS4_CORE],
            [*LINK_STUBS, "-w", "-D_GNU_SOURCE", "-DUSE_GLES", "-lz", "-lm"], use_asan=True)
        self.assertEqual(out.strip(), "OK")

    def test_3de_random_seed_and_draw_order(self):
        # The seed of the text format was parsed and dropped.
        source = (ROOT / "src" / "3d" / "s3de.c").read_text(encoding="utf-8")
        self.assertIn('MATCH("乱数の種 = %u", &current->random_seed)', source)
        # SealEngine draws .3de effects after all other transparent objects.
        renderer = (ROOT / "src" / "3d" / "renderer.c").read_text(encoding="utf-8")
        start = renderer.index("// Render transparent instances, from farthest to nearest.")
        loop = renderer[start:renderer.index("particle_batch_flush", start)]
        self.assertIn("!!inst->s3de_effect != (pass == 1)", loop)


if __name__ == "__main__":
    unittest.main()
