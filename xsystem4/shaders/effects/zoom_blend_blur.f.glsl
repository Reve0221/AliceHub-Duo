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

#define NR_TRAILS 6
#define TRAIL_INTERVAL 0.02

void main() {
        // Average the current frame with those just before it.
        vec3 sum = vec3(0.0);
        for (int i = 0; i < NR_TRAILS; i++) {
                float moment = progress - float(i) * TRAIL_INTERVAL;
                // visible part of the new scene (1..0.1..1)
                float scale = moment < 0.0 ? 1.0 : 0.1 + 0.9 * abs(1.0 - 2.0 * moment);
                sum += texture(tex, (tex_coord - 0.5) * scale + 0.5).rgb;
        }
        frag_color = vec4(sum / float(NR_TRAILS), 1.0);
}
