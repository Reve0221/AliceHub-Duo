/* Copyright (C) 2026 Nunuhara Cabbage <nunuhara@haniwa.technology>
 *
 * This program is free software; you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation; either version 2 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program; if not, see <http://gnu.org/licenses/>.
 */

uniform sampler2D tex;   // the new scene
uniform sampler2D old;   // the old scene
uniform vec2 resolution; // the screen resolution
uniform float progress;  // effect progress (0..1)

in vec2 tex_coord;
out vec4 frag_color;

#define NR_BANDS 14
#define BAND_SIZE 15
#define EFFECT_SIZE float(NR_BANDS * BAND_SIZE)

// 1.0 if a blind moving along an axis of the given length has opened at position p.
float blind(float p, float len) {
        float d = p - ((len + EFFECT_SIZE) * progress - EFFECT_SIZE);
        return step(d / float(BAND_SIZE), mod(d, float(BAND_SIZE)));
}

void main() {
        vec2 p = tex_coord * resolution;
        float opened = max(blind(p.x, resolution.x), blind(p.y, resolution.y));
        vec3 col = mix(texture(old, tex_coord).rgb, texture(tex, tex_coord).rgb, opened);
        frag_color = vec4(col, 1.0);
}
