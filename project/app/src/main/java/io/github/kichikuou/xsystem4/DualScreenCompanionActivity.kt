package io.github.kichikuou.xsystem4

import android.app.Activity
import android.content.Intent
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
 * 独立副屏伴侣控制台 Activity（运行在 :game 进程与独立 taskAffinity）：
 * - 通过 ActivityOptions.setLaunchDisplayId(displayId) 直接运行在 Retroid Pocket Duo 下屏 (displayId=2)
 *   或其他副屏上，原生支持多指触控、WebView 攻略浏览与缩放。
 * - 默认开启 FLAG_NOT_FOCUSABLE 以避免抢占上屏游戏焦点；仅在用户点击文本/地址输入框时动态开放焦点，
 *   输入结束立即恢复。
 * - 任何意外落入下屏的实体手柄按键与摇杆事件都会无损转发回上屏 XSystem4Activity。
 * - 同时支持单屏调试预览模式 (EXTRA_PREVIEW_MODE = true)。
 */
class DualScreenCompanionActivity : Activity() {
    companion object {
        const val EXTRA_TARGET_DISPLAY_ID = "TARGET_DISPLAY_ID"
        const val EXTRA_PREVIEW_MODE = "PREVIEW_MODE"
    }

    private var consoleView: DualScreenConsoleView? = null
    private var isPreviewMode: Boolean = false
    private var targetDisplayId: Int = Display.INVALID_DISPLAY
    private var closerCallback: (() -> Unit)? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        isPreviewMode = intent?.getBooleanExtra(EXTRA_PREVIEW_MODE, false) == true
        targetDisplayId = intent?.getIntExtra(
            EXTRA_TARGET_DISPLAY_ID,
            DualScreenDisplayDetector.getCurrentDisplayId(this)
        ) ?: Display.INVALID_DISPLAY

        PrivacyPreferences.applySecureScreen(this)
        GameScreenOn.applyFromSettings(this, window)
        if (!isPreviewMode) {
            setWindowInputFocusable(false)
        }

        mountConsole()
    }

    private fun mountConsole() {
        closerCallback?.let { DualScreenSessionBridge.unregisterCompanionCloser(it) }
        closerCallback = null
        consoleView?.releaseResources()
        consoleView = null

        val console = DualScreenConsoleView(
            context = this,
            isPreviewMode = isPreviewMode,
            onInputFocusRequested = { needFocus ->
                if (!isPreviewMode) {
                    setWindowInputFocusable(needFocus)
                }
            },
            onCloseRequested = {
                if (isPreviewMode) {
                    finish()
                } else {
                    DualScreenSessionBridge.dismissByUser()
                }
            }
        )
        consoleView = console
        setContentView(console)
        applyImmersiveFullscreen()

        if (!isPreviewMode) {
            val closer: () -> Unit = {
                if (!isFinishing && !isDestroyed) {
                    finish()
                }
            }
            closerCallback = closer
            DualScreenSessionBridge.registerCompanionCloser(targetDisplayId, closer)
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        val nextPreview = intent.getBooleanExtra(EXTRA_PREVIEW_MODE, false)
        val nextDisplayId = intent.getIntExtra(
            EXTRA_TARGET_DISPLAY_ID,
            DualScreenDisplayDetector.getCurrentDisplayId(this)
        )
        if (nextPreview != isPreviewMode || nextDisplayId != targetDisplayId) {
            isPreviewMode = nextPreview
            targetDisplayId = nextDisplayId
            setWindowInputFocusable(isPreviewMode)
            mountConsole()
            consoleView?.startMonitoring()
        }
    }

    override fun onResume() {
        super.onResume()
        PrivacyPreferences.applySecureScreen(this)
        GameScreenOn.applyFromSettings(this, window)
        applyImmersiveFullscreen()
        consoleView?.startMonitoring()
    }

    override fun onPause() {
        if (!isPreviewMode) {
            setWindowInputFocusable(false)
        }
        consoleView?.clearAllInputFocus()
        consoleView?.stopMonitoring()
        super.onPause()
    }

    override fun onDestroy() {
        if (!isPreviewMode) {
            setWindowInputFocusable(false)
        }
        closerCallback?.let { DualScreenSessionBridge.unregisterCompanionCloser(it) }
        closerCallback = null
        consoleView?.releaseResources()
        consoleView = null
        super.onDestroy()
    }

    private fun setWindowInputFocusable(focusable: Boolean) {
        try {
            if (focusable) {
                window.clearFlags(WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE)
                window.clearFlags(WindowManager.LayoutParams.FLAG_ALT_FOCUSABLE_IM)
            } else {
                window.addFlags(WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE)
            }
        } catch (_: Throwable) {
        }
    }

    private fun applyImmersiveFullscreen() {
        try {
            if (Build.VERSION.SDK_INT >= 30) {
                window.setDecorFitsSystemWindows(false)
                window.insetsController?.let { controller ->
                    controller.hide(WindowInsets.Type.statusBars() or WindowInsets.Type.navigationBars())
                    controller.systemBarsBehavior =
                        WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
                }
            } else {
                @Suppress("DEPRECATION")
                window.decorView.systemUiVisibility = (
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
        if (!isPreviewMode && (GamepadBridge.isGamepadKeyEvent(event) || isGamepadMotionSource(event.source))) {
            if (DualScreenSessionBridge.forwardGamepadKeyEvent(event)) {
                return true
            }
        }
        return super.dispatchKeyEvent(event)
    }

    override fun dispatchGenericMotionEvent(ev: MotionEvent): Boolean {
        if (!isPreviewMode && isGamepadMotionSource(ev.source)) {
            if (DualScreenSessionBridge.forwardGamepadMotionEvent(ev)) {
                return true
            }
        }
        return super.dispatchGenericMotionEvent(ev)
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (consoleView?.handleBackPressed() == true) {
            return
        }
        if (isPreviewMode) {
            @Suppress("DEPRECATION")
            super.onBackPressed()
        }
    }
}
