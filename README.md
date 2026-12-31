<div align="center">
  <img src="project/app/src/main/res/mipmap-xxxhdpi/ic_launcher.png" width="96" height="96" alt="AliceHub-Duo Icon" />
  <h1>AliceHub-Duo</h1>
  <p><strong>专注 Android 与双屏掌机（Retroid Pocket Duo / Duo Lite Plus）的 AliceSoft System 1–4 原生运行环境</strong></p>
</div>

---

**AliceHub-Duo** 是基于 [TomorrowX6/AliceHub](https://github.com/TomorrowX6/AliceHub) 精简并深度定制的 **Android 专用分支**，移除了 iOS / macOS / Switch / Linux 等非安卓开发内容，并针对 **Retroid Pocket Duo / Duo Lite Plus** 等双屏 Android 掌机加入了参考 **DroidDeck** 风格的原生下屏伴侣控制台。

> **AI 编程声明（AI-Assisted Development Notice）**
> 本分支（AliceHub-Duo）的双屏掌机伴侣控制台、非 Android 平台精简、构建/CI 适配及上游合并维护等定制内容，均深度借助 AI 编程工具辅助完成（AI-Assisted Coding）。尽管每次改动都会经过编译、单元测试与人工核验，但受限于双屏 Android 硬件碎片化及 AI 生成代码的潜在边界问题，仍可能存在未覆盖的兼容性缺陷。
> - 使用前建议定期备份本地与云端游戏存档；
> - 如遇本分支定制功能（尤其是双屏控制台、切屏、签名包名等）相关问题，请在本仓库提交 Issue，**切勿向上游 `TomorrowX6/AliceHub` 或各底层引擎仓库反馈本分支引入的问题**。

> 应用不包含任何游戏本体，请自行准备合法取得的游戏文件。

## 核心特性

- **三引擎原生运行**：内置 `system3-sdl2`（System 1–3）、`xsystem35`（System 3.5–3.9）与 `xsystem4`（System 4.x），自动匹配引擎。
- **双屏掌机伴侣控制台（DroidDeck 风格 OLED 暗色下屏）**：
  - **智能双屏适配**：自动通过 `DisplayManager` 探测可用副屏（如 RP Duo `displayId=2` 及 USB-C 副屏），支持**独立副屏 Activity (`setLaunchDisplayId`)** 与 **`Presentation` 双模式**，默认保持不抢占上屏游戏焦点，并将意外落入下屏的手柄事件无缝回传上屏。
  - **下屏触控板**：支持相对/绝对双模式切换、单指移动光标、单指轻点左键、双击按住拖拽、双指轻点右键、双指滑动滚轮，附带物理感左右键/滚轮/Ctrl 快进快捷键与灵敏度调节，三引擎通用。
  - **下屏键盘**：专为视觉小说与 RPG 优化的紧凑全键盘 + 功能快捷键（Esc / Tab / Enter / Space / Ctrl 锁 / Shift 锁 / Alt / F1–F12 / 方向键），支持顶部文本直传输入框（中文/日文输入法直传游戏）。
  - **下屏性能面板**：实时 FPS 与帧耗时折线图、原生/JVM/系统内存、CPU 频率估算、电池电量/温度/功耗监控，以及游戏倍速滑块（0.5x–5.0x）、上屏 HUD/悬浮球开关、AI 翻译开关与一键截图。
  - **下屏修改器**：直连当前运行的局内引擎，免弹窗遮挡上屏画面；支持锁定开关网格、快捷数值与作弊码、倍速调节，并保留完整经典修改器入口。
  - **下屏攻略查询**：内置轻量化 WebView 攻略浏览器，支持按当前游戏名一键检索主流攻略站点（Bing / Google / 萌娘百科 / AliceSoft Wiki / 2DFan 等）、一键打开本地游戏 `Manual` 说明书、按游戏记住上次阅读页面与收藏攻略书签。
  - **单屏预览模式**：可在普通 Android 手机上通过「设置 → 双屏掌机设置」预览并调试下屏界面。

## 从源码构建（Android APK）

需要 JDK 17、Android SDK（API 34+）、NDK、CMake 3.22+ 与 Ninja：

```bash
export ANDROID_SDK_ROOT=/path/to/android-sdk
export ANDROID_NDK_HOME="$ANDROID_SDK_ROOT/ndk/YOUR_NDK_VERSION"
./build-shared-libs.sh
(cd project && ./gradlew testDebugUnitTest assembleRelease)
# 输出：project/app/build/outputs/apk/release/app-release.apk
```

也可直接通过仓库内置的 GitHub Actions（`.github/workflows/build.yml`）自动构建 `arm64-v8a` APK 并运行单元测试。

## 致谢与许可

- [TomorrowX6/AliceHub](https://github.com/TomorrowX6/AliceHub) — 上游跨平台 AliceHub 项目
- [nunuhara/xsystem4](https://github.com/nunuhara/xsystem4) & [nunuhara/libsys4](https://github.com/nunuhara/libsys4) — System 4.x 引擎与格式解析库
- [kichikuou/system3-sdl2](https://github.com/kichikuou/system3-sdl2) — System 1–3 运行引擎
- [kichikuou/xsystem35-sdl2](https://github.com/kichikuou/xsystem35-sdl2) — System 3.x 引擎
- [Droid-Deck/DroidDeck](https://github.com/Droid-Deck/DroidDeck) — 双屏掌机下屏交互与控制台设计灵感

基于 [GNU GPL-2.0](xsystem4/COPYING) 协议开源。
