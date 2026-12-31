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
uniform float param;     // 0: the old scene leaves, 1: the new scene arrives; +2: clockwise

in vec2 tex_coord;
out vec4 frag_color;

const float PI = 3.14159265;

void main() {
        bool arrive = mod(param, 2.0) > 0.5;
        float angle = 2.0 * PI * (param > 1.5 ? progress : -progress);
        float scale = max(arrive ? progress : 1.0 - progress, 0.0001);

        vec2 d = (tex_coord - 0.5) * resolution;
        float c = cos(angle), sn = sin(angle);
        d = vec2(c * d.x + sn * d.y, c * d.y - sn * d.x) / scale;
        vec2 uv = d / resolution + 0.5;

        vec3 old_col = texture(old, tex_coord).rgb;
        vec3 new_col = texture(tex, tex_coord).rgb;
        vec3 col = arrive ? old_col : new_col;
        if (uv.x >= 0.0 && uv.x < 1.0 && uv.y >= 0.0 && uv.y < 1.0)
                col = arrive ? texture(tex, uv).rgb : texture(old, uv).rgb;
        frag_color = vec4(col, 1.0);
}
