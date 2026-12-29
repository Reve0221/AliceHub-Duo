#!/usr/bin/env bash
set -euo pipefail

# Build a hardened libvitaGL.a from pinned Rinnegatamante/vitaGL for AliceHub xsystem4.self.
#
# VitaSDK's prebuilt vitaGL package compiles with only `make NO_DEBUG=1`:
# - HAVE_GC_ON_FINISH, SINGLE_THREADED_GC, DEPTH_STENCIL_HACK, and HAVE_SHADER_CACHE are OFF
# - SKIP_ERROR_HANDLING (NO_DEBUG=1) strips glLinkProgram compile-failure NULL checks
# - mark_as_dirty() / mark_rt_as_dirty() have no bounds checks and overflow BSS into gc_mutex
# - glBufferSubData / glTexSubImage2D COW allocations lack OOM NULL checks
#
# This script builds the exact ABI-compatible commit shipped by VitaSDK with safety
# patches and the right flags for System 4's heavy offscreen-FBO & glyph-atlas workloads.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

VITAGL_COMMIT="0346b5fb3c2dbaef4cc8ab55073a4bf8dbdd2c9c"
VITAGL_SHORT="0346b5f"
VITAGL_REPO="https://github.com/Rinnegatamante/vitaGL.git"
VITAGL_TARBALL_URL="https://github.com/Rinnegatamante/vitaGL/archive/${VITAGL_COMMIT}.tar.gz"

BUILD_DIR="${VITA_BUILD_DIR:-${REPO_ROOT}/build-vita}"
PREFIX="${VITA_VITAGL_PREFIX:-${BUILD_DIR}/vitagl-prefix}"
WORK_DIR="${BUILD_DIR}/vitagl-src"
JOBS="${VITA_JOBS:-$(nproc 2>/dev/null || echo 4)}"

if [[ -z "${VITASDK:-}" || ! -x "${VITASDK}/bin/arm-vita-eabi-gcc" ]]; then
  echo "ERROR: VITASDK is not configured. Run inside vitasdk/vitasdk Docker container or export VITASDK." >&2
  exit 1
fi

export PATH="${VITASDK}/bin:${PATH}"

SCRIPT_HASH="$(python3 -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest()[:16])' "${BASH_SOURCE[0]}")"
STAMP_VAL="vitagl-${VITAGL_COMMIT}-${SCRIPT_HASH}"
STAMP_FILE="${PREFIX}/.vitagl-stamp"

if [[ -f "${STAMP_FILE}" && -f "${PREFIX}/lib/libvitaGL.a" && -f "${PREFIX}/include/vitaGL.h" ]]; then
  if [[ "$(cat "${STAMP_FILE}")" == "${STAMP_VAL}" ]]; then
    echo "[vitaGL] Using cached hardened libvitaGL.a (${STAMP_VAL}) in ${PREFIX}"
    exit 0
  fi
fi

echo "[vitaGL] Building hardened libvitaGL.a (${VITAGL_SHORT}) into ${PREFIX}"
rm -rf "${WORK_DIR}"
mkdir -p "${WORK_DIR}" "${PREFIX}/lib" "${PREFIX}/include"

if command -v git >/dev/null 2>&1; then
  if git -C "${WORK_DIR}" init -q \
     && git -C "${WORK_DIR}" fetch --depth 1 "${VITAGL_REPO}" "${VITAGL_COMMIT}" \
     && git -C "${WORK_DIR}" checkout -q --detach FETCH_HEAD; then
    echo "[vitaGL] Checked out verified commit ${VITAGL_COMMIT}"
  else
    echo "[vitaGL] git fetch failed, falling back to archive download" >&2
    rm -rf "${WORK_DIR}" && mkdir -p "${WORK_DIR}"
    curl -fsSL --retry 4 --retry-delay 2 "${VITAGL_TARBALL_URL}" | tar -xz --strip-components=1 -C "${WORK_DIR}"
  fi
else
  curl -fsSL --retry 4 --retry-delay 2 "${VITAGL_TARBALL_URL}" | tar -xz --strip-components=1 -C "${WORK_DIR}"
fi

python3 - "${WORK_DIR}" <<'PY'
import sys
from pathlib import Path

root = Path(sys.argv[1])


def patch_file(rel: str, replacements: list[tuple[str, str]]) -> None:
    p = root / rel
    text = p.read_text(encoding="utf-8")
    for idx, (old, new) in enumerate(replacements):
        if old not in text:
            raise SystemExit(f"ERROR: patch #{idx} target not found in {rel}:\n{old[:200]}")
        if text.count(old) != 1:
            raise SystemExit(f"ERROR: patch #{idx} matched {text.count(old)} times in {rel}")
        text = text.replace(old, new, 1)
    p.write_text(text, encoding="utf-8")


# 1. Bounds-safe mark_as_dirty() / mark_rt_as_dirty() in source/utils/mem_utils.h + source/gxm.c
#    Prevents BSS overflow of frame_rt_purge_list / frame_purge_list into gc_mutex / indices.
patch_file(
    "source/utils/mem_utils.h",
    [
        (
            """// Macro to mark a pointer or a rendertarget as dirty for garbage collection
#ifdef DEBUG_GC
#define mark_as_dirty(x) \\
\tif (frame_elem_purge_idx >= FRAME_PURGE_LIST_SIZE) { \\
\t\tvgl_log("%s:%d Garbage collector overflow. Consider increasing FRAME_PURGE_LIST_SIZE.\\n", __FILE__, __LINE__); \\
\t} \\
\tframe_purge_list[frame_purge_idx][frame_elem_purge_idx++] = x
#else
#define mark_as_dirty(x) frame_purge_list[frame_purge_idx][frame_elem_purge_idx++] = x
#endif
#ifdef HAVE_SHARED_RENDERTARGETS
typedef struct {
\tSceGxmRenderTarget *rt;
\tint w;
\tint h;
\tint ref_count;
\tint max_refs;
#ifdef HAVE_ACCURATE_MSAA
\tSceGxmMultisampleMode msaa_mode;
#endif
#ifdef RECYCLE_RENDERTARGETS
\tuint32_t last_frame;
#endif
} render_target;
void __mark_rt_as_dirty(render_target *rt);
#ifdef DEBUG_GC
#define _mark_rt_as_dirty(x) \\
\tif (frame_rt_purge_idx >= FRAME_PURGE_RENDERTARGETS_LIST_SIZE) { \\
\t\tvgl_log("%s:%d Garbage collector overflow. Consider increasing FRAME_PURGE_RENDERTARGETS_LIST_SIZE.\\n", __FILE__, __LINE__); \\
\t} \\
\tframe_rt_purge_list[frame_purge_idx][frame_rt_purge_idx++] = x
#else
#define _mark_rt_as_dirty(x) frame_rt_purge_list[frame_purge_idx][frame_rt_purge_idx++] = x
#endif
#define mark_rt_as_dirty(x) __mark_rt_as_dirty((render_target *)x)
#else
#ifdef DEBUG_GC
#define mark_rt_as_dirty(x) \\
\tif (frame_rt_purge_idx >= FRAME_PURGE_RENDERTARGETS_LIST_SIZE) { \\
\t\tvgl_log("%s:%d Garbage collector overflow. Consider increasing FRAME_PURGE_RENDERTARGETS_LIST_SIZE.\\n", __FILE__, __LINE__); \\
\t} \\
\tframe_rt_purge_list[frame_purge_idx][frame_rt_purge_idx++] = x
#else
#define mark_rt_as_dirty(x) frame_rt_purge_list[frame_purge_idx][frame_rt_purge_idx++] = x
#endif
#endif""",
            """// Bounds-checked helpers to mark a pointer or rendertarget as dirty for garbage collection
void vgl_mark_as_dirty_safe(void *x);
void vgl_mark_rt_as_dirty_safe(void *x);
#define mark_as_dirty(x) vgl_mark_as_dirty_safe(x)
#ifdef HAVE_SHARED_RENDERTARGETS
typedef struct {
\tSceGxmRenderTarget *rt;
\tint w;
\tint h;
\tint ref_count;
\tint max_refs;
#ifdef HAVE_ACCURATE_MSAA
\tSceGxmMultisampleMode msaa_mode;
#endif
#ifdef RECYCLE_RENDERTARGETS
\tuint32_t last_frame;
#endif
} render_target;
void __mark_rt_as_dirty(render_target *rt);
#define _mark_rt_as_dirty(x) vgl_mark_rt_as_dirty_safe(x)
#define mark_rt_as_dirty(x) __mark_rt_as_dirty((render_target *)x)
#else
#define mark_rt_as_dirty(x) vgl_mark_rt_as_dirty_safe(x)
#endif""",
        ),
    ],
)

patch_file(
    "source/gxm.c",
    [
        (
            """void drain_garbage_collector(void) {
#ifndef HAVE_SINGLE_THREADED_GC
\tsceKernelWaitSema(gc_mutex[1], FRAME_PURGE_MAX_PENDING, NULL);
#endif
\tfor (int i = 0; i < FRAME_PURGE_SLOTS; i++) {
\t\tgarbage_collect(i);
\t}

\tframe_elem_purge_idx = 0;
\tframe_rt_purge_idx = 0;
#ifndef HAVE_SINGLE_THREADED_GC
\tsceKernelSignalSema(gc_mutex[1], FRAME_PURGE_MAX_PENDING);
#endif
}""",
            """void drain_garbage_collector(void) {
#ifndef HAVE_SINGLE_THREADED_GC
\tsceKernelWaitSema(gc_mutex[1], FRAME_PURGE_MAX_PENDING, NULL);
#endif
\tfor (int i = 0; i < FRAME_PURGE_SLOTS; i++) {
\t\tgarbage_collect(i);
\t}

\tframe_elem_purge_idx = 0;
\tframe_rt_purge_idx = 0;
#ifndef HAVE_SINGLE_THREADED_GC
\tsceKernelSignalSema(gc_mutex[1], FRAME_PURGE_MAX_PENDING);
#endif
}

void vgl_mark_as_dirty_safe(void *x) {
\tif (!x) {
\t\treturn;
\t}
\tif (frame_elem_purge_idx >= FRAME_PURGE_LIST_SIZE) {
\t\tif (is_gxm_state_safe) {
\t\t\tglFinish();
\t\t} else {
\t\t\tsceGxmFinish(gxm_context);
\t\t\tdrain_garbage_collector();
\t\t}
\t}
\tif (frame_elem_purge_idx < FRAME_PURGE_LIST_SIZE) {
\t\tframe_purge_list[frame_purge_idx][frame_elem_purge_idx++] = x;
\t} else {
\t\tvgl_free(x);
\t}
}

void vgl_mark_rt_as_dirty_safe(void *x) {
\tif (!x) {
\t\treturn;
\t}
\tif (frame_rt_purge_idx >= FRAME_PURGE_RENDERTARGETS_LIST_SIZE) {
\t\tif (is_gxm_state_safe) {
\t\t\tglFinish();
\t\t} else {
\t\t\tsceGxmFinish(gxm_context);
\t\t\tdrain_garbage_collector();
\t\t}
\t}
\tif (frame_rt_purge_idx < FRAME_PURGE_RENDERTARGETS_LIST_SIZE) {
\t\tframe_rt_purge_list[frame_purge_idx][frame_rt_purge_idx++] = x;
\t} else {
\t\tsceGxmDestroyRenderTarget(x);
\t}
}""",
        ),
        (
            """\t\t\t// If a rendertarget is not bound to the in use framebuffer, we get one for it
\t\t\tif (!active_write_fb->target) {
#ifdef HAVE_SHARED_RENDERTARGETS
\t\t\t\tactive_write_fb->target = (SceGxmRenderTarget *)get_free_render_target(active_write_fb->width, active_write_fb->height, VGL_FRAMEBUFFER_MSAA(active_write_fb));
#else
\t\t\t\tint r = setup_render_target(&active_write_fb->target, active_write_fb->width, active_write_fb->height, gxm_fbo_rt_size, VGL_FRAMEBUFFER_MSAA(active_write_fb));
#ifdef LOG_ERRORS
\t\t\t\tif (r) {
\t\t\t\t\tvgl_log("%s:%d Failed to create a rendertarget of size %dx%d for framebuffer 0x%08X (%s).\\n", __FILE__, __LINE__, active_write_fb->width, active_write_fb->height, active_write_fb, get_gxm_error_literal(r));
\t\t\t\t}
#endif
#endif
\t\t\t}""",
            """\t\t\t// If a rendertarget is not bound to the in use framebuffer, we get one for it
\t\t\tif (!active_write_fb->target) {
#ifdef HAVE_SHARED_RENDERTARGETS
\t\t\t\tactive_write_fb->target = (SceGxmRenderTarget *)get_free_render_target(active_write_fb->width, active_write_fb->height, VGL_FRAMEBUFFER_MSAA(active_write_fb));
#else
\t\t\t\tint r = setup_render_target(&active_write_fb->target, active_write_fb->width, active_write_fb->height, gxm_fbo_rt_size, VGL_FRAMEBUFFER_MSAA(active_write_fb));
\t\t\t\tif (r) {
\t\t\t\t\tsceGxmFinish(gxm_context);
\t\t\t\t\tdrain_garbage_collector();
\t\t\t\t\tr = setup_render_target(&active_write_fb->target, active_write_fb->width, active_write_fb->height, gxm_fbo_rt_size, VGL_FRAMEBUFFER_MSAA(active_write_fb));
\t\t\t\t}
#ifdef LOG_ERRORS
\t\t\t\tif (r) {
\t\t\t\t\tvgl_log("%s:%d Failed to create a rendertarget of size %dx%d for framebuffer 0x%08X (%s).\\n", __FILE__, __LINE__, active_write_fb->width, active_write_fb->height, active_write_fb, get_gxm_error_literal(r));
\t\t\t\t}
#endif
#endif
\t\t\t}""",
        ),
    ],
)

# 2. OOM-safe COW allocation in glNamedBufferSubData (source/buffers.c)
patch_file(
    "source/buffers.c",
    [
        (
            """#ifdef LOG_ERRORS
\t\tif (!ptr) {
\t\t\tvgl_log("%s:%d glBufferSubData failed to alloc a buffer of %ld bytes. Buffer content won't be updated.\\n", __FILE__, __LINE__, gpu_buf->size);
\t\t\treturn;
\t\t}
#endif

\t\t// Copying up previous data combined to modified data
\t\tif (offset > 0) {
\t\t\tvgl_memcpy(ptr, gpu_buf->ptr, offset);
\t\t}
\t\tvgl_memcpy(ptr + offset, data, size);
\t\tif (gpu_buf->size - size - offset > 0) {
\t\t\tvgl_memcpy(ptr + offset + size, (uint8_t *)gpu_buf->ptr + offset + size, gpu_buf->size - size - offset);
\t\t}

\t\t// Marking previous content for deletion
#if defined(HAVE_SCRATCH_MEMORY) && !defined(DISABLE_CIRCULAR_POOL)
\t\tif (!gpu_buf->scratch)
#endif
\t\t\tmark_as_dirty(gpu_buf->ptr);

\t\tgpu_buf->ptr = ptr;
\t\tgpu_buf->last_frame = OBJ_NOT_USED;""",
            """\t\tif (!ptr) {
\t\t\tglFinish();
#if defined(HAVE_SCRATCH_MEMORY) && !defined(DISABLE_CIRCULAR_POOL)
\t\t\tptr = gpu_buf->scratch ? vgl_reserve_data_pool(gpu_buf->size) : gpu_buf->alloc_func(gpu_buf->size);
#else
\t\t\tptr = gpu_buf->alloc_func(gpu_buf->size);
#endif
\t\t}
\t\tif (!ptr) {
\t\t\t// GPU is idle after glFinish(); update the existing buffer in-place safely.
\t\t\tvgl_memcpy((uint8_t *)gpu_buf->ptr + offset, data, size);
\t\t\tgpu_buf->last_frame = OBJ_NOT_USED;
\t\t\treturn;
\t\t}

\t\t// Copying up previous data combined to modified data
\t\tif (offset > 0) {
\t\t\tvgl_memcpy(ptr, gpu_buf->ptr, offset);
\t\t}
\t\tvgl_memcpy(ptr + offset, data, size);
\t\tif (gpu_buf->size - size - offset > 0) {
\t\t\tvgl_memcpy(ptr + offset + size, (uint8_t *)gpu_buf->ptr + offset + size, gpu_buf->size - size - offset);
\t\t}

\t\t// Marking previous content for deletion
#if defined(HAVE_SCRATCH_MEMORY) && !defined(DISABLE_CIRCULAR_POOL)
\t\tif (!gpu_buf->scratch)
#endif
\t\t\tmark_as_dirty(gpu_buf->ptr);

\t\tgpu_buf->ptr = ptr;
\t\tgpu_buf->last_frame = OBJ_NOT_USED;""",
        ),
    ],
)

# 3. OOM-safe COW + zero-COW partial GL_LUMINANCE glyph-atlas sub-rect upload (source/textures.c)
patch_file(
    "source/textures.c",
    [
        (
            """#ifndef TEXTURES_SPEEDHACK
\t// Copying the texture in a new mem location and dirtying old one
\tif (tex->last_frame != OBJ_NOT_USED && (vgl_framecount - tex->last_frame <= FRAME_PURGE_FREQ)) {
\t\tuint32_t size;
\t\tif (tex->mip_count > 1) {
\t\t\tpo2_w = nearest_po2(orig_w);
\t\t\tpo2_h = nearest_po2(orig_h);
\t\t\tuint32_t w = po2_w;
\t\t\tuint32_t h = po2_h;
\t\t\tsize = 0;
\t\t\tfor (int j = 0; j < tex->mip_count; j++) {
\t\t\t\tjumps[j] = MAX(w, 8) * h * bpp;
\t\t\t\tw /= 2;
\t\t\t\th /= 2;
\t\t\t\tsize += jumps[j];
\t\t\t}
\t\t} else {
\t\t\tsize = orig_h * VGL_ALIGN(orig_w, 8) * bpp;
\t\t}
\t\tvoid *texture_data = gpu_alloc_mapped_for_gpu(size);
\t\tvgl_fast_memcpy(texture_data, tex->data, size);
\t\tgpu_free_texture_data(tex);
\t\tsceGxmTextureSetData(&tex->gxm_tex, texture_data);
\t\ttex->data = texture_data;
\t\ttex->last_frame = OBJ_NOT_USED;
#ifdef HAVE_TEX_CACHE
\t\tmark_as_cacheable(tex)
#endif
\t}
#endif""",
            """#ifndef TEXTURES_SPEEDHACK
\t// Partial GL_LUMINANCE sub-rect uploads populate disjoint shelf tiles in xsystem4's
\t// glyph atlas and never overwrite texels sampled by in-flight draws; skipping whole-page
\t// COW prevents 100+ MiB/frame copy storms when rendering CJK text.
\tGLboolean skip_cow = (format == GL_LUMINANCE && (width < orig_w || height < orig_h)) ? GL_TRUE : GL_FALSE;
\t// Copying the texture in a new mem location and dirtying old one
\tif (!skip_cow && tex->last_frame != OBJ_NOT_USED && (vgl_framecount - tex->last_frame <= FRAME_PURGE_FREQ)) {
\t\tuint32_t size;
\t\tif (tex->mip_count > 1) {
\t\t\tpo2_w = nearest_po2(orig_w);
\t\t\tpo2_h = nearest_po2(orig_h);
\t\t\tuint32_t w = po2_w;
\t\t\tuint32_t h = po2_h;
\t\t\tsize = 0;
\t\t\tfor (int j = 0; j < tex->mip_count; j++) {
\t\t\t\tjumps[j] = MAX(w, 8) * h * bpp;
\t\t\t\tw /= 2;
\t\t\t\th /= 2;
\t\t\t\tsize += jumps[j];
\t\t\t}
\t\t} else {
\t\t\tsize = orig_h * VGL_ALIGN(orig_w, 8) * bpp;
\t\t}
\t\tvoid *texture_data = gpu_alloc_mapped_for_gpu(size);
\t\tif (!texture_data) {
\t\t\tglFinish();
\t\t\ttexture_data = gpu_alloc_mapped_for_gpu(size);
\t\t}
\t\tif (texture_data) {
\t\t\tvgl_fast_memcpy(texture_data, tex->data, size);
\t\t\tgpu_free_texture_data(tex);
\t\t\tsceGxmTextureSetData(&tex->gxm_tex, texture_data);
\t\t\ttex->data = texture_data;
\t\t\ttex->last_frame = OBJ_NOT_USED;
#ifdef HAVE_TEX_CACHE
\t\t\tmark_as_cacheable(tex)
#endif
\t\t} else {
\t\t\t// GPU is idle after glFinish(); update tex->data in-place safely.
\t\t\ttex->last_frame = OBJ_NOT_USED;
\t\t}
\t}
#endif""",
        ),
    ],
)

# 4. Crash-proof HAVE_SHADER_CACHE directory creation, disable sentinel ("-"), and corrupt-file guards
patch_file(
    "source/vgl.c",
    [
        (
            """#ifdef HAVE_SHADER_CACHE
\tif (!shader_cache_root[0]) {
\t\tsprintf(shader_cache_root, "ux0:data/shader_cache/%s", titleid);
\t}
\tsceIoMkdir(shader_cache_root, 0777);
\tsprintf(vgl_shader_cache_path, "%s/v%d", shader_cache_root, SHADER_CACHE_MAGIC);
\tif (!sceIoMkdir(vgl_shader_cache_path, 0777)) {
\t\tint fname_len = sprintf(fname, "%s/v", vgl_shader_cache_path);
\t\tsceIoMkdir(fname, 0777);
\t\tfname[fname_len - 1] = 'f';
\t\tsceIoMkdir(fname, 0777);
\t}
#endif""",
            """#ifdef HAVE_SHADER_CACHE
\tif (shader_cache_root[0] == '-' && shader_cache_root[1] == '\\0') {
\t\tvgl_shader_cache_path[0] = '\\0';
\t} else {
\t\tif (!shader_cache_root[0]) {
\t\t\tsprintf(shader_cache_root, "ux0:data/shader_cache/%s", titleid);
\t\t}
\t\tsceIoMkdir(shader_cache_root, 0777);
\t\tsprintf(vgl_shader_cache_path, "%s/v%d", shader_cache_root, SHADER_CACHE_MAGIC);
\t\tsceIoMkdir(vgl_shader_cache_path, 0777);
\t\tint fname_len = sprintf(fname, "%s/v", vgl_shader_cache_path);
\t\tsceIoMkdir(fname, 0777);
\t\tfname[fname_len - 1] = 'f';
\t\tsceIoMkdir(fname, 0777);
\t}
#endif""",
        ),
    ],
)

patch_file(
    "source/custom_shaders.c",
    [
        (
            """void unserialize_shader(void *in, size_t sz, shader *s, GLboolean load_bindings) {
\tuint8_t *buf = (uint8_t *)in;
\tuint32_t matrix_uniforms_num;
\tvgl_fast_memcpy(&matrix_uniforms_num, buf, sizeof(uint32_t));
\tbuf += sizeof(uint32_t) * (matrix_uniforms_num + 1);
\tif (load_bindings) {
\t\tvgl_fast_memcpy(&s->semantics, buf, sizeof(binds_map));
\t\tbuf += sizeof(binds_map);
\t}
#ifdef HAVE_GLSL_TEXTURE_SIZE
\ts->sized_samplers_num = *buf;
\tbuf++;
\tif (s->sized_samplers_num) {
\t\tvgl_fast_memcpy(s->sized_samplers, buf, sizeof(glsl_samplers_info) * s->sized_samplers_num);
\t\tbuf += sizeof(glsl_samplers_info) * s->sized_samplers_num;
\t}
#endif
\tuint8_t blocks_num = *buf++;
\tfor (int i = 0; i < blocks_num; i++) {
\t\tblock_uniform *b = (block_uniform *)vglMalloc(sizeof(block_uniform));
\t\tb->idx = *buf++;
\t\tsize_t len = strlen((const char *)buf) + 1;
\t\tvgl_fast_memcpy(b->name, buf, len);
\t\tbuf += len;
\t\tlen = strlen((const char *)buf) + 1;
\t\tvgl_fast_memcpy(b->block_name, buf, len);
\t\tbuf += len;
\t\tb->chain = s->unif_blk;
\t\ts->unif_blk = b;
\t}
\ts->size = sz - ((uintptr_t)buf - (uintptr_t)in);
\ts->prog = (SceGxmProgram *)vglMalloc(s->size);
\tvgl_fast_memcpy((SceGxmProgram *)s->prog, buf, s->size);
\tsceGxmShaderPatcherRegisterProgram(gxm_shader_patcher, s->prog, &s->id);
\ts->unif_buf_size = sceGxmProgramGetDefaultUniformBufferSize(s->prog);""",
            """void unserialize_shader(void *in, size_t sz, shader *s, GLboolean load_bindings) {
\tif (!in || sz < sizeof(uint32_t) + 1) {
\t\treturn;
\t}
\tuint8_t *buf = (uint8_t *)in;
\tuint8_t *end = (uint8_t *)in + sz;
\tuint32_t matrix_uniforms_num;
\tvgl_fast_memcpy(&matrix_uniforms_num, buf, sizeof(uint32_t));
\tif (matrix_uniforms_num > 4096 || (size_t)(end - buf) < sizeof(uint32_t) * ((size_t)matrix_uniforms_num + 1)) {
\t\treturn;
\t}
\tbuf += sizeof(uint32_t) * (matrix_uniforms_num + 1);
\tif (load_bindings) {
\t\tif ((size_t)(end - buf) < sizeof(binds_map)) {
\t\t\treturn;
\t\t}
\t\tvgl_fast_memcpy(&s->semantics, buf, sizeof(binds_map));
\t\tbuf += sizeof(binds_map);
\t}
#ifdef HAVE_GLSL_TEXTURE_SIZE
\tif (buf >= end) {
\t\treturn;
\t}
\ts->sized_samplers_num = *buf;
\tbuf++;
\tif (s->sized_samplers_num) {
\t\tsize_t ss_bytes = sizeof(glsl_samplers_info) * s->sized_samplers_num;
\t\tif ((size_t)(end - buf) < ss_bytes) {
\t\t\treturn;
\t\t}
\t\tvgl_fast_memcpy(s->sized_samplers, buf, ss_bytes);
\t\tbuf += ss_bytes;
\t}
#endif
\tif (buf >= end) {
\t\treturn;
\t}
\tuint8_t blocks_num = *buf++;
\tfor (int i = 0; i < blocks_num; i++) {
\t\tif (buf >= end) {
\t\t\treturn;
\t\t}
\t\tblock_uniform *b = (block_uniform *)vglMalloc(sizeof(block_uniform));
\t\tif (!b) {
\t\t\treturn;
\t\t}
\t\tb->idx = *buf++;
\t\tsize_t len = strnlen((const char *)buf, (size_t)(end - buf)) + 1;
\t\tif (len > sizeof(b->name) || (size_t)(end - buf) < len) {
\t\t\tvgl_free(b);
\t\t\treturn;
\t\t}
\t\tvgl_fast_memcpy(b->name, buf, len);
\t\tbuf += len;
\t\tlen = strnlen((const char *)buf, (size_t)(end - buf)) + 1;
\t\tif (len > sizeof(b->block_name) || (size_t)(end - buf) < len) {
\t\t\tvgl_free(b);
\t\t\treturn;
\t\t}
\t\tvgl_fast_memcpy(b->block_name, buf, len);
\t\tbuf += len;
\t\tb->chain = s->unif_blk;
\t\ts->unif_blk = b;
\t}
\tif (buf >= end) {
\t\treturn;
\t}
\ts->size = (size_t)(end - buf);
\ts->prog = (SceGxmProgram *)vglMalloc(s->size);
\tif (!s->prog) {
\t\treturn;
\t}
\tvgl_fast_memcpy((SceGxmProgram *)s->prog, buf, s->size);
\tif (sceGxmShaderPatcherRegisterProgram(gxm_shader_patcher, s->prog, &s->id) != 0) {
\t\tvgl_free((void *)s->prog);
\t\ts->prog = NULL;
\t\ts->size = 0;
\t\treturn;
\t}
\ts->unif_buf_size = sceGxmProgramGetDefaultUniformBufferSize(s->prog);""",
        ),
        (
            """#ifdef HAVE_SHADER_CACHE
\tif (!s->prog) {
\t\treturn;
\t}
\tcache_fname[fname_len - 21] = 0;
\tsceIoMkdir(cache_fname, 0777);
\tcache_fname[fname_len - 21] = '/';
\tSceUID f = sceIoOpen(cache_fname, SCE_O_CREAT | SCE_O_WRONLY | SCE_O_TRUNC, 0777);
\tsize_t sz;
\tvoid *buf = serialize_shader(NULL, &sz, s, save_bindings);
\tsceIoWrite(f, buf, sz);
\tsceIoClose(f);
\tvgl_free(buf);
#endif""",
            """#ifdef HAVE_SHADER_CACHE
\tif (!s->prog || !vgl_shader_cache_path[0] || !cache_fname || fname_len <= 21) {
\t\treturn;
\t}
\tcache_fname[fname_len - 21] = 0;
\tsceIoMkdir(cache_fname, 0777);
\tcache_fname[fname_len - 21] = '/';
\tSceUID f = sceIoOpen(cache_fname, SCE_O_CREAT | SCE_O_WRONLY | SCE_O_TRUNC, 0777);
\tif (f >= 0) {
\t\tsize_t sz = 0;
\t\tvoid *buf = serialize_shader(NULL, &sz, s, save_bindings);
\t\tif (buf && sz > 0) {
\t\t\tsceIoWrite(f, buf, sz);
\t\t}
\t\tsceIoClose(f);
\t\tvgl_free(buf);
\t}
#endif""",
        ),
        (
            """#ifdef HAVE_SHADER_CACHE
\t\tchar frag_fname[256], vert_fname[256];
\t\tint fname_len;
\t\tchar *fname;
\t\tif (!p->vshader->prog) {
\t\t\tuint64_t hash = XXH3_64bits(p->vshader->source, p->vshader->size);
\t\t\tuint8_t subdir_hash = hash >> 56;
\t\t\tfname_len = sprintf(vert_fname, "%s/v/%02X/%016llX.gxp", vgl_shader_cache_path, subdir_hash, hash);
\t\t\tSceUID f = sceIoOpen(vert_fname, SCE_O_RDONLY, 0777);
\t\t\tif (f >= 0) {
\t\t\t\tsize_t sz = sceIoLseek(f, 0, SCE_SEEK_END);
\t\t\t\tsceIoLseek(f, 0, SCE_SEEK_SET);
\t\t\t\tvoid *buf = vglMalloc(sz);
\t\t\t\tsceIoRead(f, buf, sz);
\t\t\t\tsceIoClose(f);
\t\t\t\tunserialize_shader(buf, sz, p->vshader, GL_TRUE);
\t\t\t\tvgl_free(buf);
\t\t\t}
\t\t}
\t\tif (!p->fshader->prog) {
\t\t\tuint64_t hash = XXH3_64bits(p->fshader->source, p->fshader->size);
\t\t\tuint8_t subdir_hash = hash >> 56;
\t\t\tfname_len = sprintf(frag_fname, "%s/f/%02X/%016llX.gxp", vgl_shader_cache_path, subdir_hash, hash);
\t\t\tSceUID f = sceIoOpen(frag_fname, SCE_O_RDONLY, 0777);
\t\t\tif (f >= 0) {
\t\t\t\tsize_t sz = sceIoLseek(f, 0, SCE_SEEK_END);
\t\t\t\tsceIoLseek(f, 0, SCE_SEEK_SET);
\t\t\t\tvoid *buf = vglMalloc(sz);
\t\t\t\tsceIoRead(f, buf, sz);
\t\t\t\tsceIoClose(f);
\t\t\t\tunserialize_shader(buf, sz, p->fshader, GL_TRUE);
\t\t\t\tvgl_free(buf);
\t\t\t}
\t\t}
#endif""",
            """#ifdef HAVE_SHADER_CACHE
\t\tchar frag_fname[256] = {0}, vert_fname[256] = {0};
\t\tint fname_len = 0;
\t\tchar *fname = NULL;
\t\tif (vgl_shader_cache_path[0]) {
\t\t\tif (!p->vshader->prog) {
\t\t\t\tuint64_t hash = XXH3_64bits(p->vshader->source, p->vshader->size);
\t\t\t\tuint8_t subdir_hash = hash >> 56;
\t\t\t\tfname_len = sprintf(vert_fname, "%s/v/%02X/%016llX.gxp", vgl_shader_cache_path, subdir_hash, hash);
\t\t\t\tSceUID f = sceIoOpen(vert_fname, SCE_O_RDONLY, 0777);
\t\t\t\tif (f >= 0) {
\t\t\t\t\tSceOff raw_sz = sceIoLseek(f, 0, SCE_SEEK_END);
\t\t\t\t\tsceIoLseek(f, 0, SCE_SEEK_SET);
\t\t\t\t\tif (raw_sz > (SceOff)(sizeof(uint32_t) + sizeof(binds_map))) {
\t\t\t\t\t\tsize_t sz = (size_t)raw_sz;
\t\t\t\t\t\tvoid *buf = vglMalloc(sz);
\t\t\t\t\t\tif (buf && sceIoRead(f, buf, sz) == (int)sz) {
\t\t\t\t\t\t\tunserialize_shader(buf, sz, p->vshader, GL_TRUE);
\t\t\t\t\t\t}
\t\t\t\t\t\tvgl_free(buf);
\t\t\t\t\t}
\t\t\t\t\tsceIoClose(f);
\t\t\t\t}
\t\t\t}
\t\t\tif (!p->fshader->prog) {
\t\t\t\tuint64_t hash = XXH3_64bits(p->fshader->source, p->fshader->size);
\t\t\t\tuint8_t subdir_hash = hash >> 56;
\t\t\t\tfname_len = sprintf(frag_fname, "%s/f/%02X/%016llX.gxp", vgl_shader_cache_path, subdir_hash, hash);
\t\t\t\tSceUID f = sceIoOpen(frag_fname, SCE_O_RDONLY, 0777);
\t\t\t\tif (f >= 0) {
\t\t\t\t\tSceOff raw_sz = sceIoLseek(f, 0, SCE_SEEK_END);
\t\t\t\t\tsceIoLseek(f, 0, SCE_SEEK_SET);
\t\t\t\t\tif (raw_sz > (SceOff)(sizeof(uint32_t) + sizeof(binds_map))) {
\t\t\t\t\t\tsize_t sz = (size_t)raw_sz;
\t\t\t\t\t\tvoid *buf = vglMalloc(sz);
\t\t\t\t\t\tif (buf && sceIoRead(f, buf, sz) == (int)sz) {
\t\t\t\t\t\t\tunserialize_shader(buf, sz, p->fshader, GL_TRUE);
\t\t\t\t\t\t}
\t\t\t\t\t\tvgl_free(buf);
\t\t\t\t\t}
\t\t\t\t\tsceIoClose(f);
\t\t\t\t}
\t\t\t}
\t\t}
#endif""",
        ),
    ],
)

# Also guard the non-POSTPONED glCompileShader cache read path
p_cs = root / "source/custom_shaders.c"
cs_text = p_cs.read_text(encoding="utf-8")
old_compile_cache = """#ifdef HAVE_SHADER_CACHE
\tchar fname[256];
\tuint64_t hash = XXH3_64bits(s->source, s->size);
\tuint8_t subdir_hash = hash >> 56;
\tint fname_len = sprintf(fname, "%s/%s/%02X/%016llX.gxp", vgl_shader_cache_path, s->type == GL_VERTEX_SHADER ? "v" : "f", subdir_hash, hash);
\tSceUID f = sceIoOpen(fname, SCE_O_RDONLY, 0777);
\tif (f >= 0) {
\t\tvgl_free(s->source);
\t\ts->source = NULL;
\t\tsize_t sz = sceIoLseek(f, 0, SCE_SEEK_END);
\t\tsceIoLseek(f, 0, SCE_SEEK_SET);
\t\tvoid *buf = vglMalloc(sz);
\t\tsceIoRead(f, buf, sz);
\t\tsceIoClose(f);
\t\tunserialize_shader(buf, sz, s, GL_FALSE);
\t\tvgl_free(buf);
\t\treturn;
\t}
#endif"""
new_compile_cache = """#ifdef HAVE_SHADER_CACHE
\tchar fname[256] = {0};
\tint fname_len = 0;
\tif (vgl_shader_cache_path[0]) {
\t\tuint64_t hash = XXH3_64bits(s->source, s->size);
\t\tuint8_t subdir_hash = hash >> 56;
\t\tfname_len = sprintf(fname, "%s/%s/%02X/%016llX.gxp", vgl_shader_cache_path, s->type == GL_VERTEX_SHADER ? "v" : "f", subdir_hash, hash);
\t\tSceUID f = sceIoOpen(fname, SCE_O_RDONLY, 0777);
\t\tif (f >= 0) {
\t\t\tSceOff raw_sz = sceIoLseek(f, 0, SCE_SEEK_END);
\t\t\tsceIoLseek(f, 0, SCE_SEEK_SET);
\t\t\tif (raw_sz > (SceOff)sizeof(uint32_t)) {
\t\t\t\tsize_t sz = (size_t)raw_sz;
\t\t\t\tvoid *buf = vglMalloc(sz);
\t\t\t\tif (buf && sceIoRead(f, buf, sz) == (int)sz) {
\t\t\t\t\tunserialize_shader(buf, sz, s, GL_FALSE);
\t\t\t\t}
\t\t\t\tvgl_free(buf);
\t\t\t}
\t\t\tsceIoClose(f);
\t\t\tif (s->prog) {
\t\t\t\tvgl_free(s->source);
\t\t\t\ts->source = NULL;
\t\t\t\treturn;
\t\t\t}
\t\t}
\t}
#endif"""
if cs_text.count(old_compile_cache) != 1:
    raise SystemExit("ERROR: glCompileShader cache block not found uniquely in source/custom_shaders.c")
p_cs.write_text(cs_text.replace(old_compile_cache, new_compile_cache, 1), encoding="utf-8")

print("[vitaGL] Applied all safety patches cleanly")
PY

make -C "${WORK_DIR}" -j"${JOBS}" \
  HAVE_GC_ON_FINISH=1 \
  SINGLE_THREADED_GC=1 \
  DEPTH_STENCIL_HACK=1 \
  HAVE_SHADER_CACHE=1 \
  NO_SPLASHSCREEN=1

cp -f "${WORK_DIR}/libvitaGL.a" "${PREFIX}/lib/libvitaGL.a"
cp -f "${WORK_DIR}/source/vitaGL.h" "${PREFIX}/include/vitaGL.h"
printf '%s\n' "${STAMP_VAL}" > "${STAMP_FILE}"
rm -rf "${WORK_DIR}"

echo "[vitaGL] Installed hardened ${PREFIX}/lib/libvitaGL.a ($(du -h "${PREFIX}/lib/libvitaGL.a" | cut -f1))"
