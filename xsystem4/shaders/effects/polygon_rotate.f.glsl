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
uniform float param;     // 0: around the vertical axis, 1: horizontal axis; +2: clockwise

in vec2 tex_coord;
out vec4 frag_color;

const float PI = 3.14159265;
const float DISTANCE = 2.0;

void main() {
        bool horizontal = mod(param, 2.0) > 0.5;
        vec2 p = horizontal ? tex_coord.yx : tex_coord;

        // The old scene turns away until it is seen from the side, then the new one turns in.
        bool first_half = progress < 0.5;
        float angle = (first_half ? progress : progress - 1.0) * PI;
        if (param > 1.5)
                angle = -angle;

        // edges of the turned rectangle: 1 / depth and position on the screen
        float inv_z0 = 1.0 / (DISTANCE - 0.5 * sin(angle));
        float inv_z1 = 1.0 / (DISTANCE + 0.5 * sin(angle));
        float x0 = 0.5 - 0.5 * cos(angle) * inv_z0 * DISTANCE;
        float x1 = 0.5 + 0.5 * cos(angle) * inv_z1 * DISTANCE;

        vec3 col = vec3(0.0);
        if (x1 > x0 && p.x >= x0 && p.x <= x1) {
                float ratio = (p.x - x0) / (x1 - x0);
                float inv_z = mix(inv_z0, inv_z1, ratio);
                vec2 uv = vec2(ratio * inv_z1 / inv_z, (p.y - 0.5) / (inv_z * DISTANCE) + 0.5);
                if (uv.y >= 0.0 && uv.y <= 1.0) {
                        if (horizontal)
                                uv = uv.yx;
                        col = first_half ? texture(old, uv).rgb : texture(tex, uv).rgb;
                }
        }
        frag_color = vec4(col, 1.0);
}
