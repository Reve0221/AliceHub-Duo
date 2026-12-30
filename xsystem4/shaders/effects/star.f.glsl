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
uniform float param;     // 0: pentagram, 1: hexagram; +2: shrinks around the old scene

in vec2 tex_coord;
out vec4 frag_color;

const float PI = 3.14159265;

// Number of the n edges, spread evenly from the given angle, that have p on their inner side.
int inner_sides(vec2 p, int n, float first, float apothem) {
        int count = 0;
        for (int i = 0; i < n; i++) {
                float a = first + float(i) * 2.0 * PI / float(n);
                if (dot(p, vec2(cos(a), sin(a))) <= apothem)
                        count++;
        }
        return count;
}

void main() {
        bool shrink = param > 1.5;
        bool hexagram = mod(param, 2.0) > 0.5;
        float radius = max(resolution.x, resolution.y) * (shrink ? 1.0 - progress : progress);
        vec2 d = (tex_coord - 0.5) * resolution;
        float c = cos(PI * progress), sn = sin(PI * progress);
        d = vec2(c * d.x + sn * d.y, c * d.y - sn * d.x);

        bool inside;
        if (hexagram)
                // two triangles
                inside = inner_sides(d, 3, PI / 2.0, 0.5 * radius) == 3
                        || inner_sides(d, 3, -PI / 2.0, 0.5 * radius) == 3;
        else
                // every point of the star is beyond at most one of its five lines
                inside = inner_sides(d, 5, 0.0, 0.4635 * radius) >= 4;

        vec3 col = inside != shrink ? texture(tex, tex_coord).rgb : texture(old, tex_coord).rgb;
        frag_color = vec4(col, 1.0);
}
