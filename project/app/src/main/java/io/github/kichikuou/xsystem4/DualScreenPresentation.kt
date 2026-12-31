package io.github.kichikuou.xsystem4

import android.app.Presentation
import android.content.Context
import android.os.Build
import android.os.Bundle
import android.view.Display
import android.view.InputDevice
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager

/**
 * Presentation 模式的伴侣控制台窗口（RP Duo 音频绑定主画面首选载体）：
 * - 不在副屏创建同包名独立 ActivityRecord，确保系统 AudioService 与 Retroid 双屏音量助手
 *   始终将游戏音频严格绑定到主画面 (XSystem4Activity) 所在的物理屏幕；
 * - 支持多指触控（保留可触摸，仅默认设置 FLAG_NOT_FOCUSABLE 避免抢走主画面手柄与音频焦点）；
 * - 点击文本/地址输入框时动态开放临时焦点，输入完毕立即归还焦点给主画面；
 * - 任何误落入副屏的物理手柄事件都会无损转发回主画面 XSystem4Activity。
 */
internal class DualScreenPresentation(
    outerContext: Context,
    display: Display
) : Presentation(outerContext, display, android.R.style.Theme_Black_NoTitleBar_Fullscreen) {

    private var consoleView: DualScreenConsoleView? = null
    private val closer: () -> Unit = {
        try {
            if (isShowing) dismiss()
        } catch (_: Throwable) {
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window?.let { w ->
            PrivacyPreferences.applySecureScreen(context, w)
            GameScreenOn.applyFromSettings(context, w)
        }
        setWindowInputFocusable(false)

        val console = DualScreenConsoleView(
            context = context,
            isPreviewMode = false,
            onInputFocusRequested = { needFocus -> setWindowInputFocusable(needFocus) },
            onCloseRequested = { DualScreenSessionBridge.dismissByUser() }
        )
        consoleView = console
        setContentView(console)
        applyImmersiveFullscreen()
    }

    override fun onStart() {
        super.onStart()
        window?.let { w ->
            PrivacyPreferences.applySecureScreen(context, w)
            GameScreenOn.applyFromSettings(context, w)
        }
        applyImmersiveFullscreen()
        DualScreenSessionBridge.registerCompanionCloser(display.displayId, closer)
        consoleView?.startMonitoring()
    }

    override fun onStop() {
        setWindowInputFocusable(false)
        consoleView?.releaseResources()
        consoleView = null
        DualScreenSessionBridge.unregisterCompanionCloser(closer)
        super.onStop()
    }

    private fun setWindowInputFocusable(focusable: Boolean) {
        val w = window ?: return
        try {
            if (focusable) {
                w.clearFlags(WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE)
                w.clearFlags(WindowManager.LayoutParams.FLAG_ALT_FOCUSABLE_IM)
            } else {
                w.addFlags(WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE)
            }
        } catch (_: Throwable) {
        }
    }

    private fun applyImmersiveFullscreen() {
        val w = window ?: return
        try {
            if (Build.VERSION.SDK_INT >= 30) {
                w.setDecorFitsSystemWindows(false)
                w.insetsController?.let { controller ->
                    controller.hide(WindowInsets.Type.statusBars() or WindowInsets.Type.navigationBars())
                    controller.systemBarsBehavior =
                        WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
                }
            } else {
                @Suppress("DEPRECATION")
                w.decorView.systemUiVisibility = (
                    View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                        or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                        or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                        or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        or View.SYSTEM_UI_FLAG_FULLSCREEN
                        or View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                    )
            }
        } catch (_: Throwable) {
        }
    }

    private fun isGamepadMotionSource(source: Int): Boolean =
        (source and InputDevice.SOURCE_GAMEPAD) == InputDevice.SOURCE_GAMEPAD ||
            (source and InputDevice.SOURCE_JOYSTICK) == InputDevice.SOURCE_JOYSTICK ||
            (source and InputDevice.SOURCE_DPAD) == InputDevice.SOURCE_DPAD

    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        if (GamepadBridge.isGamepadKeyEvent(event) || isGamepadMotionSource(event.source)) {
            if (DualScreenSessionBridge.forwardGamepadKeyEvent(event)) {
                return true
            }
        }
        return super.dispatchKeyEvent(event)
    }

    override fun dispatchGenericMotionEvent(ev: MotionEvent): Boolean {
        if (isGamepadMotionSource(ev.source)) {
            if (DualScreenSessionBridge.forwardGamepadMotionEvent(ev)) {
                return true
            }
        }
        return super.dispatchGenericMotionEvent(ev)
    }
}
