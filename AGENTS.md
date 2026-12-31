# AGENTS.md

Guidance for coding agents working in **AliceHub-Duo** (`Reve0221/AliceHub-Duo`), an Android-only fork of AliceHub for AliceSoft System 1–4 games with dedicated **dual-screen Android handheld support** (targeting **Retroid Pocket Duo / Duo Lite Plus** and compatible dual-screen Android devices).

> **AI-Assisted Development Notice / AI 编程声明**: Dual-screen customizations, Android-only repository trimming, CI/build adjustments, and upstream merges in AliceHub-Duo are actively developed with AI coding assistance. All AI-authored changes must be verified against Android multi-process lifecycle safety, dual-screen focus/input isolation, unit tests, and release builds before shipping, and fork-specific issues must not be directed to upstream `TomorrowX6/AliceHub`.

## Repository Layout

- `project/` — Android app (`arm64-v8a`, Kotlin/Java, Gradle, `minSdk 26`, `targetSdk 34`).
- `archive_jni/` — Native `libarchive` JNI bridge for archive extraction.
- `sync_jni/` — Native cloud-sync JNI bridge (`libsmb2`, `libnfs`, `libssh2`, `mbedtls`) for SMB/NFS/SFTP save sync.
- `xsystem4/` — System 4.x engine (C, SDL2 + OpenGL ES); `xsystem4/subprojects/libsys4/` holds format parsers (`.ain`, `.afa`, `.ex`, `.acx`, `.flat`, savefiles).
- `xsystem35/` — System 3.5–3.9 engine (`xsystem35-sdl2`, C + SDL2).
- `cmake/system3/` — System 1–3 (`system3-sdl2`) Android build integration; `cmake/android/`, `cmake/sync/`, `cmake/sdl_upscaler.*`, `cmake/sdl_png_save.h` hold shared Android/native helpers.
- `data/` — Shared catalog metadata (`official_store_links.json`).
- `build-shared-libs.sh`, `CMakeLists.txt`, `collect-licenses.sh` — Android NDK + CMake native `.so` build & license staging.
- `docs/` — Android test data (`game-sort-vndb-snapshot.json`) and design notes.

## Build & Test Commands

- **Native libraries**: `./build-shared-libs.sh` (requires `ANDROID_NDK_HOME`, CMake 3.22+, Ninja)
- **Android APK**: `(cd project && ./gradlew assembleRelease)`
- **Android Unit Tests**: `(cd project && ./gradlew testDebugUnitTest)`

## Android & Dual-Screen Rules

- **Multi-process state**: Game activities (`XSystem4Activity`, `DualScreenCompanionActivity`) run in `android:process=":game"`. Cross-process settings (`AppSettings`, `DualScreenConfig`, themes, palettes, language, fonts, gamepad profiles) must persist to disk and validate file `lastModified` stamps rather than relying on process-local static caches alone.
- **Activity & dialog lifecycle**: Guard all post-IO UI updates and dialog `.show()` calls with `!isFinishing && !isDestroyed`, and dismiss dialogs/presentations cleanly when the host activity is destroyed.
- **Dual-screen focus & input safety**: Keep physical gamepad/keyboard focus routed to the game screen (`XSystem4Activity`). On secondary displays (e.g. Retroid Pocket Duo `displayId=2`), default the companion console window to non-focusable (`FLAG_NOT_FOCUSABLE`) and temporarily enable focus only while typing in search/URL/custom-input fields, forwarding any stray controller key/motion events back to `XSystem4Activity`.
- **Safe installs & MOD overlays**: Keep live `targetDir` mutation non-cancellable once started, preserve `fd.sync()` for save durability, and keep SHA-256 verification off the UI thread.
- **Linked game keys**: Always compute per-installation keys via `GameFontSettings.gameKey(context, dir)` / `LinkedGameStorage.resolveSaveDirBaseName(...)`.
