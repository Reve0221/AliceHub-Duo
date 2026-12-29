/* Native AIN v12 message windows, GPL-2.0-or-later. */
#include <ctype.h>
#include <limits.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "system4.h"
#include "system4/ain.h"
#include "system4/string.h"
#include "system4/utfsjis.h"
#include "parts.h"
#include "parts_message_window.h"
#include "vm.h"
#include "vm/heap.h"
#include "vm/page.h"
#include "xsystem4.h"
#include "parts_internal.h"

static void set_string(struct string **out, struct string *value)
{
	struct string *copy = string_dup(value);
	free_string(*out);
	*out = copy;
}

void parts_message_window_free(struct parts *parts)
{
	struct parts_message_window *w = parts->message_box;
	if (!w) return;
	parts_state_reset(&w->label, PARTS_UNINITIALIZED);
	parts_state_reset(&w->key_wait, PARTS_UNINITIALIZED);
	free_string(w->cg_name);
	free_string(w->flat_name);
	free_string(w->text);
	free_string(w->function);
	free_string(w->key_cg_name);
	free_string(w->key_flat_name);
	free(w);
	parts->message_box = NULL;
}

void parts_message_window_create(struct parts *parts)
{
	if (parts->message_box) return;
	parts_panel_free(parts);
	parts_scrollbar_free(parts);
	parts_widget_free(parts);
	for (int i = 0; i < PARTS_NR_STATES; i++)
		parts_state_reset(&parts->states[i], PARTS_UNINITIALIZED);
	struct parts_message_window *w = parts->message_box = xcalloc(1, sizeof(*w));
	w->inactive_color[0] = w->inactive_color[1] = w->inactive_color[2] = 255;
	w->enable_word_wrap = true;
	w->text_origin = 1;
	w->text_speed = 23;
	w->text_area = (Rectangle){10, 15, 0, 0};
	w->speed_rate = 1.;
	w->message = -1;
	w->cg_name = string_ref(&EMPTY_STRING);
	w->flat_name = string_ref(&EMPTY_STRING);
	w->text = string_ref(&EMPTY_STRING);
	w->function = string_ref(&EMPTY_STRING);
	w->key_cg_name = string_ref(&EMPTY_STRING);
	w->key_flat_name = string_ref(&EMPTY_STRING);
	parts_state_reset(&w->label, PARTS_TEXT);
	w->label.text.ts.size = 26;
	w->label.text.line_space = 3;
	parts->component_type = 10;
	parts->state = PARTS_STATE_DEFAULT;
	parts_component_dirty(parts);
}

static struct parts_message_window *window(int no)
{
	struct parts *parts = parts_get(no);
	parts_message_window_create(parts);
	return parts->message_box;
}

static void rebuild_background(struct parts *parts)
{
	struct parts_message_window *w = parts->message_box;
	struct parts_state *state = &parts->states[0];
	bool flat = w->flat_name->size != 0;
	parts_state_reset(state, flat ? PARTS_FLAT : PARTS_CG);
	if (flat) parts_flat_load(parts, &state->flat, w->flat_name);
	else if (w->cg_name->size) parts_cg_set(parts, &state->cg, w->cg_name);
	parts_component_dirty(parts);
	parts_dirty(parts);
}

static void rebuild_key_wait(struct parts *parts)
{
	struct parts_message_window *w = parts->message_box;
	if (w->key_flat_name->size) {
		parts_state_reset(&w->key_wait, PARTS_FLAT);
		parts_flat_load(parts, &w->key_wait.flat, w->key_flat_name);
	} else if (w->key_cg_name->size && w->key_count > 0) {
		parts_state_reset(&w->key_wait, PARTS_ANIMATION);
		parts_animation_set_cg(parts, &w->key_wait.anim, w->key_cg_name,
				w->key_start, w->key_count, max(1, w->key_time));
	} else {
		parts_state_reset(&w->key_wait, PARTS_CG);
		if (w->key_cg_name->size) parts_cg_set(parts, &w->key_wait.cg, w->key_cg_name);
	}
	parts_dirty(parts);
}

struct message_font_frame {
	struct text_style style;
	int line_space;
};

#if defined(__GNUC__) && defined(__ELF__)
extern bool text_inject_is_enabled(void) __attribute__((weak));
#endif

static bool message_window_no_area_wrap(const struct parts_message_window *w)
{
	// Windows System 4.3 CGUIMessageWindowView (used by Evenicle 2 Rance JP/CN/fan-ENG)
	// uses text_area only for origin alignment, never for automatic wrapping or horizontal
	// clipping. All dialogue lines carry explicit '\n' breaks, and fan-ENG lines up to ~706px
	// exceed text_area.w (660) while still fitting inside the ADV box. Preserve automatic
	// wrapping when explicitly toggled, during AI translation injection, or when overflow-guarded
	// font/letter-spacing enlargement is active.
	if (!w || !game_evenicle2_rance || w->wrap_explicitly_set)
		return false;
#if ALICEHUB_HAS_TEXT_TRANSLATE
#if defined(__GNUC__) && defined(__ELF__)
	bool (*volatile inject_fn)(void) = text_inject_is_enabled;
	if (inject_fn && inject_fn())
		return false;
#else
	if (text_inject_is_enabled())
		return false;
#endif
#endif
	if (gfx_overflow_guard_enabled() &&
			(parts_get_modifier_font_scale() > 100 || gfx_get_letter_spacing_pct() > 100))
		return false;
	return true;
}

void parts_message_window_rebuild_text(struct parts *parts)
{
	struct parts_message_window *w = parts->message_box;
	bool no_area_wrap = message_window_no_area_wrap(w);
	w->no_area_clip = no_area_wrap;
	struct text_style base = w->label.text.ts;
	struct text_style ruby_base = w->label.text.ruby_ts;
	int ruby_char_space = w->label.text.ruby_char_space;
	int line_space = w->label.text.line_space;
	parts_state_reset(&w->label, PARTS_TEXT);
	struct parts_text *t = &w->label.text;
	t->ts = base;
	t->ts.font_size = NULL;
	t->ruby_ts = ruby_base;
	t->ruby_ts.font_size = NULL;
	if (w->use_read_color) {
		t->ts.color = w->read_color;
		t->ruby_ts.color = w->read_color;
	}
	t->ruby_char_space = ruby_char_space;
	t->line_space = line_space;
	struct message_font_frame fonts_inline[8];
	struct message_font_frame *fonts = fonts_inline;
	double times_inline[8];
	double *times = times_inline, time = floor(max(0, w->text_speed) * w->speed_rate);
	int pos_inline[8];
	int *pos_stack = pos_inline;
	int nr_fonts = 0, cap_fonts = 8;
	int nr_times = 0, cap_times = 8;
	int nr_pos = 0, cap_pos = 8, cur_pos = 0;
	double cursor = 0;
	w->finish_time = 0;
	const char *src = w->text->text;
	char *display_text = parts_prepare_display_text(src);
	bool just_wrapped = false;
	while (*src) {
		if (src[0] == '$' && src[1] == '{') {
			const char *end = parts_find_tag_end(src + 2);
			if (end) {
				size_t tag_len = (size_t)(end - (src + 2));
				char tag_buf[128];
				char *tag = tag_len < sizeof(tag_buf) ? tag_buf : xmalloc(tag_len + 1);
				memcpy(tag, src + 2, tag_len);
				tag[tag_len] = 0;
				bool handled = true;
				if (!strncmp(tag, "font ", 5)) {
					if (nr_fonts >= cap_fonts) {
						cap_fonts *= 2;
						if (fonts == fonts_inline) {
							fonts = xmalloc((size_t)cap_fonts * sizeof(*fonts));
							memcpy(fonts, fonts_inline, (size_t)nr_fonts * sizeof(*fonts));
						} else {
							fonts = xrealloc(fonts, (size_t)cap_fonts * sizeof(*fonts));
						}
					}
					fonts[nr_fonts++] = (struct message_font_frame){t->ts, t->line_space};
					parts_parse_font_tag(t, tag + 5);
				} else if (!strcmp(tag, "/font")) {
					if (nr_fonts) {
						t->ts = fonts[--nr_fonts].style;
						t->ts.font_size = NULL;
						t->line_space = fonts[nr_fonts].line_space;
					}
				} else if (!strncmp(tag, "time ", 5)) {
					if (nr_times >= cap_times) {
						cap_times *= 2;
						if (times == times_inline) {
							times = xmalloc((size_t)cap_times * sizeof(*times));
							memcpy(times, times_inline, (size_t)nr_times * sizeof(*times));
						} else {
							times = xrealloc(times, (size_t)cap_times * sizeof(*times));
						}
					}
					times[nr_times++] = time;
					double value = strtod(tag + 5, NULL);
					time = isfinite(value) ? floor(min(INT_MAX, max(0., value)) * w->speed_rate) : 0;
				} else if (!strcmp(tag, "/time")) {
					if (nr_times) time = times[--nr_times];
				} else if (!strncmp(tag, "pos ", 4)) {
					int p = parts_parse_pos_tag(tag + 4);
					if (p > 0) {
						if (nr_pos >= cap_pos) {
							cap_pos *= 2;
							if (pos_stack == pos_inline) {
								pos_stack = xmalloc((size_t)cap_pos * sizeof(*pos_stack));
								memcpy(pos_stack, pos_inline, (size_t)nr_pos * sizeof(*pos_stack));
							} else {
								pos_stack = xrealloc(pos_stack, (size_t)cap_pos * sizeof(*pos_stack));
							}
						}
						pos_stack[nr_pos++] = cur_pos;
						cur_pos = p;
						if (t->nr_lines && t->lines[t->nr_lines - 1].nr_chars == 0)
							t->lines[t->nr_lines - 1].align = cur_pos;
					} else {
						handled = false;
					}
				} else if (!strcmp(tag, "/pos")) {
					cur_pos = nr_pos > 0 ? pos_stack[--nr_pos] : 0;
					if (t->nr_lines && t->lines[t->nr_lines - 1].nr_chars == 0)
						t->lines[t->nr_lines - 1].align = cur_pos;
				} else if (!strncmp(tag, "ruby ", 5) || !strcmp(tag, "/ruby")) {
					// Consumed cleanly so ruby tags never leak verbatim.
				} else handled = false;
				if (tag != tag_buf)
					free(tag);
				if (handled) { src = end + 1; continue; }
			}
		}
		if (*src == '\r') { src++; continue; }
		if (*src == '\n') {
			if (just_wrapped && t->nr_lines && t->lines[t->nr_lines - 1].nr_chars == 0) {
				// Absorb explicit newline immediately after a trailing-space auto-wrap
				// so pre-wrapped lines ending in " \n" do not produce phantom blank lines.
				src++;
				t->lines[t->nr_lines - 1].align = cur_pos;
				just_wrapped = false;
				continue;
			}
			src = parts_text_append_char(t, src);
			if (t->nr_lines)
				t->lines[t->nr_lines - 1].align = cur_pos;
			just_wrapped = false;
			continue;
		}
		if (just_wrapped && t->nr_lines && t->lines[t->nr_lines - 1].nr_chars == 0 &&
				(*src == ' ' || *src == '\t')) {
			src++;
			continue;
		}
		const char *disp_src = display_text ? (display_text + (src - w->text->text)) : src;
		src = parts_text_append_display_char_raw(t, src, disp_src);
		struct parts_text_line *line = &t->lines[t->nr_lines - 1];
		line->line_space = t->line_space;
		if (cur_pos > 0 && line->nr_chars == 1)
			line->align = cur_pos;
		struct parts_text_char *ch = &line->chars[line->nr_chars - 1];
		ch->fade_start = cursor;
		ch->fade_time = time > 0 ? 200. : 0;
		w->finish_time = max(w->finish_time, cursor + ch->fade_time);
		cursor += time;
		// A zero area dimension means unbounded, as in the game's PACTs.
		just_wrapped = (w->text_area.w > 0)
			&& !no_area_wrap
			&& parts_text_wrap_last_char(t, w->text_area.w, w->enable_word_wrap, cur_pos);
	}
	free(display_text);
	if (fonts != fonts_inline)
		free(fonts);
	if (times != times_inline)
		free(times);
	if (pos_stack != pos_inline)
		free(pos_stack);
	t->ts = base;
	t->ts.font_size = NULL;
	t->ruby_ts = ruby_base;
	t->ruby_ts.font_size = NULL;
	t->line_space = line_space;
	parts_text_update_dims(parts, t);
	if ((gfx_overflow_guard_enabled() && (parts_get_modifier_font_scale() > 100 || gfx_get_letter_spacing_pct() > 100)) && w->text_area.h > 0 && t->nr_lines > 1) {
		int avail_h = w->text_area.h;
		int bg_h = parts->states[0].common.h - w->text_area.y - 4;
		if (bg_h > avail_h)
			avail_h = bg_h;
		if (t->common.h > avail_h) {
			int sum_h = 0;
			for (unsigned i = 0; i < t->nr_lines; i++)
				sum_h += t->lines[i].height;
			int gaps = (int)t->nr_lines - 1;
			int target_space = (avail_h - sum_h) / gaps;
			int min_space = min(0, line_space);
			if (target_space < min_space)
				target_space = min_space;
			for (unsigned i = 0; i + 1 < t->nr_lines; i++) {
				if (t->lines[i].line_space > target_space)
					t->lines[i].line_space = target_space;
			}
			parts_text_update_dims(parts, t);
		}
	}
	parts_dirty(parts);
}

bool parts_message_window_update(struct parts *parts, int passed_time)
{
	struct parts_message_window *w = parts->message_box;
	bool dirty = false;
	if (!w->fixed) {
		w->elapsed += min(max(0, passed_time), INT_MAX - w->elapsed);
		w->fixed = w->elapsed >= w->finish_time;
		dirty = true;
	}
	if (w->key_show) dirty |= parts_state_update(&w->key_wait, passed_time);
	return dirty;
}

void PE_SetMessageWindowActive(int no, bool active)
{
	window(no)->active = active;
	parts_dirty(parts_get(no));
}

void PE_SetMessageWindowInactiveMultipleColor(int no, int r, int g, int b)
{
	struct parts_message_window *w = window(no);
	w->inactive_color[0] = r; w->inactive_color[1] = g; w->inactive_color[2] = b;
	parts_dirty(parts_get(no));
}
int PE_GetMessageWindowInactiveMultipleColorR(int no) { return window(no)->inactive_color[0]; }
int PE_GetMessageWindowInactiveMultipleColorG(int no) { return window(no)->inactive_color[1]; }
int PE_GetMessageWindowInactiveMultipleColorB(int no) { return window(no)->inactive_color[2]; }

void PE_SetMessageWindowCGName(int no, struct string *name)
{
	set_string(&window(no)->cg_name, name);
	rebuild_background(parts_get(no));
}
struct string *PE_GetMessageWindowCGName(int no) { return string_ref(window(no)->cg_name); }
void PE_SetMessageWindowFlatName(int no, struct string *name)
{
	set_string(&window(no)->flat_name, name);
	rebuild_background(parts_get(no));
}
struct string *PE_GetMessageWindowFlatName(int no) { return string_ref(window(no)->flat_name); }
void PE_SetMessageWindowFlatShowWaitFrameNumber(int no, int frame) { window(no)->flat_wait_frame = frame; }
int PE_GetMessageWindowFlatShowWaitFrameNumber(int no) { return window(no)->flat_wait_frame; }
bool PE_IsOverMessageWindowFlatShowWaitFrame(int no)
{
	struct parts_message_window *w = window(no);
	struct parts_state *s = &parts_get(no)->states[0];
	return s->type != PARTS_FLAT || !s->flat.flat
		|| PE_GetPartsFlatCurrentFrameNumber(no, 1) >= w->flat_wait_frame;
}
bool PE_BackMessageWindowFlatBeginFrame(int no)
{
	window(no);
	return parts_get(no)->states[0].type != PARTS_FLAT || PE_BackPartsFlatBeginFrame(no, 1);
}
bool PE_StepMessageWindowFlatFinalFrame(int no)
{
	window(no);
	return parts_get(no)->states[0].type == PARTS_FLAT && PE_StepPartsFlatFinalFrame(no, 1);
}

void PE_SetKeyWaitCGName(int no, struct string *name, int start, int count, int time)
{
	struct parts_message_window *w = window(no);
	set_string(&w->key_cg_name, name);
	w->key_start = start; w->key_count = count; w->key_time = time;
	rebuild_key_wait(parts_get(no));
}
void PE_GetKeyWaitCGName(int no, struct string **name, int *start, int *count, int *time)
{
	struct parts_message_window *w = window(no);
	set_string(name, w->key_cg_name);
	*start = w->key_start; *count = w->key_count; *time = w->key_time;
}
void PE_SetKeyWaitFlatName(int no, struct string *name)
{
	set_string(&window(no)->key_flat_name, name);
	rebuild_key_wait(parts_get(no));
}
struct string *PE_GetKeyWaitFlatName(int no) { return string_ref(window(no)->key_flat_name); }
void PE_SetKeyWaitPos(int no, int x, int y, int z)
{
	struct parts_message_window *w = window(no);
	w->key_x = x; w->key_y = y; w->key_z = z;
	parts_dirty(parts_get(no));
}
int PE_GetKeyWaitPosX(int no) { return window(no)->key_x; }
int PE_GetKeyWaitPosY(int no) { return window(no)->key_y; }
int PE_GetKeyWaitPosZ(int no) { return window(no)->key_z; }
void PE_SetKeyWaitShow(int no, bool show)
{
	window(no)->key_show = show;
	parts_dirty(parts_get(no));
}
bool PE_IsKeyWaitShow(int no) { return window(no)->key_show; }

static uint8_t clamp_color_channel(int value)
{
	if (value < 0) return 0;
	if (value > 255) return 255;
	return (uint8_t)value;
}

static bool querying_read_color = false;

void parts_message_window_end_session(void)
{
	querying_read_color = false;
}

static bool message_window_resolve_read_color(struct parts_message_window *w, SDL_Color *out_color)
{
	if (querying_read_color || !ain)
		return false;
	bool is_read = (w->message >= 0 && msgskip_get_flag(w->message))
		|| (w->function && w->function->size > 0
			&& msgskip_get_adv_flag(w->function->text, w->version, w->step));
	if (!is_read)
		return false;
	int fn = ain_get_function(ain, "message::detail::GetReadMessageTextColor");
	if (fn < 0 || ain->functions[fn].nr_args != 6
			|| ain->functions[fn].return_type.data != AIN_VOID
			|| ain->functions[fn].vars[0].type.data != AIN_REF_INT
			|| ain->functions[fn].vars[2].type.data != AIN_REF_INT
			|| ain->functions[fn].vars[4].type.data != AIN_REF_INT)
		return false;

	SDL_Color base = w->label.text.ts.color;
	struct page *rgb = alloc_page(ARRAY_PAGE, AIN_ARRAY_INT, 3);
	rgb->array.rank = 1;
	rgb->values[0].i = base.r;
	rgb->values[1].i = base.g;
	rgb->values[2].i = base.b;
	int slot = heap_alloc_page(rgb);

	stack_push(slot);
	stack_push(0);
	stack_push(slot);
	stack_push(1);
	stack_push(slot);
	stack_push(2);

	querying_read_color = true;
	vm_call(fn, -1);
	querying_read_color = false;

	struct page *res = heap_get_page(slot);
	uint8_t r = res ? clamp_color_channel(res->values[0].i) : base.r;
	uint8_t g = res ? clamp_color_channel(res->values[1].i) : base.g;
	uint8_t b = res ? clamp_color_channel(res->values[2].i) : base.b;
	heap_unref(slot);

	if (r == base.r && g == base.g && b == base.b)
		return false;
	*out_color = (SDL_Color){ r, g, b, base.a };
	return true;
}

void PE_SetMessageWindowText(int no, struct string *text, int message,
		struct string *function, int version, int step)
{
	struct parts_message_window *w = window(no);
	w->message = message; w->version = version; w->step = step;
	set_string(&w->function, function);
	SDL_Color next_read_color = w->label.text.ts.color;
	bool next_use_read_color = message_window_resolve_read_color(w, &next_read_color);
	w = window(no);
	bool read_color_changed = (next_use_read_color != w->use_read_color)
		|| (next_use_read_color && (next_read_color.r != w->read_color.r
			|| next_read_color.g != w->read_color.g
			|| next_read_color.b != w->read_color.b
			|| next_read_color.a != w->read_color.a));
	w->use_read_color = next_use_read_color;
	w->read_color = next_read_color;
	// Reassigning identical text preserves an already completed fade.
	if (!strcmp(w->text->text, text->text)) {
		if (read_color_changed)
			parts_message_window_rebuild_text(parts_get(no));
		return;
	}
	set_string(&w->text, text);
	w->elapsed = 0;
	w->fixed = false;
	w->speed_rate = 1.;
	int fn = ain_get_function(ain, "message::detail::GetMessageSpeedRate");
	if (fn >= 0 && ain->functions[fn].nr_args == 0 && ain->functions[fn].return_type.data == AIN_FLOAT) {
		vm_call(fn, -1);
		float rate = stack_pop().f;
		w = window(no);
		if (isfinite(rate)) w->speed_rate = min(1000.f, max(0.f, rate));
	}
	parts_message_window_rebuild_text(parts_get(no));
}
struct string *PE_GetMessageWindowText(int no) { return string_ref(window(no)->text); }
void PE_FixMessageWindowText(int no)
{
	window(no)->fixed = true;
	parts_dirty(parts_get(no));
}
bool PE_IsFixedMessageWindowText(int no) { return window(no)->fixed; }
void PE_SetMessageWindowTextArea(int no, int x, int y, int width, int height)
{
	window(no)->text_area = (Rectangle){x, y, width, height};
	parts_message_window_rebuild_text(parts_get(no));
}
void PE_GetMessageWindowTextArea(int no, int *x, int *y, int *width, int *height)
{
	Rectangle a = window(no)->text_area;
	*x = a.x; *y = a.y; *width = a.w; *height = a.h;
}
void PE_SetMessageWindowTextOriginPosMode(int no, int mode)
{
	window(no)->text_origin = mode;
	parts_dirty(parts_get(no));
}
int PE_GetMessageWindowTextOriginPosMode(int no) { return window(no)->text_origin; }
void PE_SetMessageWindowTextFont(int no, int face, int size, int r, int g, int b,
		float bold, int edge_r, int edge_g, int edge_b, float edge)
{
	struct text_style *ts = &window(no)->label.text.ts;
	ts->face = face; ts->size = size;
	ts->color = (SDL_Color){r, g, b, 255};
	ts->bold_width = bold; ts->weight = bold * 1000;
	ts->edge_color = (SDL_Color){edge_r, edge_g, edge_b, 255};
	text_style_set_edge_width(ts, edge);
	parts_message_window_rebuild_text(parts_get(no));
}
void PE_GetMessageWindowTextFont(int no, int *face, int *size, int *r, int *g, int *b,
		float *bold, int *edge_r, int *edge_g, int *edge_b, float *edge)
{
	struct text_style *ts = &window(no)->label.text.ts;
	*face = ts->face; *size = ts->size;
	*r = ts->color.r; *g = ts->color.g; *b = ts->color.b;
	*bold = ts->bold_width; *edge = ts->edge_left;
	*edge_r = ts->edge_color.r; *edge_g = ts->edge_color.g; *edge_b = ts->edge_color.b;
}
void PE_SetMessageWindowTextSpeed(int no, int speed)
{
	window(no)->text_speed = speed;
	parts_message_window_rebuild_text(parts_get(no));
}
int PE_GetMessageWindowTextSpeed(int no) { return window(no)->text_speed; }
void PE_SetMessageWindowTextSpace(int no, int letter, int line)
{
	struct parts_message_window *w = window(no);
	w->label.text.ts.font_spacing = letter;
	w->label.text.line_space = line;
	parts_message_window_rebuild_text(parts_get(no));
}
void PE_GetMessageWindowTextSpace(int no, int *letter, int *line)
{
	struct parts_message_window *w = window(no);
	*letter = w->label.text.ts.font_spacing; *line = w->label.text.line_space;
}
void PE_SetMessageWindowRubyFont(int no, int face, int size, int r, int g, int b,
		float bold, int edge_r, int edge_g, int edge_b, float edge)
{
	struct text_style *ts = &window(no)->label.text.ruby_ts;
	ts->face = face; ts->size = size;
	ts->color = (SDL_Color){r, g, b, 255};
	ts->bold_width = bold; ts->weight = bold * 1000;
	ts->edge_color = (SDL_Color){edge_r, edge_g, edge_b, 255};
	text_style_set_edge_width(ts, edge);
	ts->font_size = NULL;
	parts_message_window_rebuild_text(parts_get(no));
}
void PE_GetMessageWindowRubyFont(int no, int *face, int *size, int *r, int *g, int *b,
		float *bold, int *edge_r, int *edge_g, int *edge_b, float *edge)
{
	struct text_style *ts = &window(no)->label.text.ruby_ts;
	*face = ts->face; *size = ts->size;
	*r = ts->color.r; *g = ts->color.g; *b = ts->color.b;
	*bold = ts->bold_width; *edge = ts->edge_left;
	*edge_r = ts->edge_color.r; *edge_g = ts->edge_color.g; *edge_b = ts->edge_color.b;
}
void PE_SetMessageWindowRubyCharSpace(int no, int space)
{
	window(no)->label.text.ruby_char_space = space;
	parts_message_window_rebuild_text(parts_get(no));
}
int PE_GetMessageWindowRubyCharSpace(int no) { return window(no)->label.text.ruby_char_space; }
void PE_SetMessageWindowRubyLineSpace(int no, int space)
{
	window(no)->ruby_line_space = space;
	parts_message_window_rebuild_text(parts_get(no));
}
int PE_GetMessageWindowRubyLineSpace(int no) { return window(no)->ruby_line_space; }
void PE_SetEnableMessageWindowTextWrapping(int no, bool enable)
{
	struct parts_message_window *w = window(no);
	bool changed = (!w->wrap_explicitly_set) || (w->enable_word_wrap != enable);
	w->wrap_explicitly_set = true;
	w->enable_word_wrap = enable;
	if (changed)
		parts_message_window_rebuild_text(parts_get(no));
}
bool PE_IsEnableMessageWindowTextWrapping(int no) { return window(no)->enable_word_wrap; }
