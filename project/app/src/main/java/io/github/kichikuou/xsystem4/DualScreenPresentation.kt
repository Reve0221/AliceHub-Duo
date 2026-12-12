package io.github.kichikuou.xsystem4

import android.app.Presentation
import android.content.Context
import android.os.Bundle
import android.view.Display
import android.view.WindowManager

/**
 * Presentation 模式的下屏伴侣窗口实现：
 * - 作为设置中的可选后端，以及当某些 ROM 限制 setLaunchDisplayId 时的自动降级方案
 * - 与 DualScreenCompanionActivity 复用同一套 DroidDeck 风格控制台视图
 */
internal class DualScreenPresentation(
    outerContext: Context,
    display: Display
) : Presentation(outerContext, display) {

    private var consoleView: DualScreenConsoleView? = null
    private val closer: () -> Unit = {
        try {
            if (isShowing) dismiss()
        } catch (_: Throwable) {
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window?.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setWindowInputFocusable(false)

        val console = DualScreenConsoleView(
            context = context,
            isPreviewMode = false,
            onInputFocusRequested = { needFocus -> setWindowInputFocusable(needFocus) },
            onCloseRequested = { DualScreenSessionBridge.dismissByUser() }
        )
        consoleView = console
        setContentView(console)
    }

    override fun onStart() {
        super.onStart()
        DualScreenSessionBridge.registerCompanionCloser(display.displayId, closer)
        consoleView?.startMonitoring()
    }

    override fun onStop() {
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
            } else {
                w.addFlags(WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE)
            }
        } catch (_: Throwable) {
        }
    }
}
