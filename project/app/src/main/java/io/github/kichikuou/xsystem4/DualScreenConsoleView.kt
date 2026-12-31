package io.github.kichikuou.xsystem4

import android.app.AlertDialog
import android.content.Context
import android.graphics.Typeface
import android.os.Handler
import android.os.Looper
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import java.util.Locale

/**
 * 参考 DroidDeck 的双屏下屏统一控制台视图：
 * - 顶部精简状态条：游戏标题 + 引擎徽章 + 实时 FPS/倍速/电量芯片 + Ctrl快进/截图/关闭按钮
 * - 左侧紧凑掌机导航轨（针对 Retroid Pocket Duo 4.5 寸横屏下屏优化宽高比）：
 *   1. 触控板 (Touchpad)
 *   2. 键盘 (Keyboard)
 *   3. 性能 (Performance)
 *   4. 修改器 (Modifier)
 *   5. 攻略 (Guide)
 * - 右侧懒加载多面板容器（切换页签保持状态，例如攻略网页不重新加载）
 */
internal class DualScreenConsoleView(
    context: Context,
    private val isPreviewMode: Boolean,
    private val onInputFocusRequested: (Boolean) -> Unit,
    private val onCloseRequested: () -> Unit
) : LinearLayout(context) {

    private val mainHandler = Handler(Looper.getMainLooper())
    private val accentColor: Int = DualScreenSessionBridge.lastAccentColor

    private val titleLabel: TextView
    private val engineBadge: TextView
    private val liveStatusChip: TextView
    private val topCtrlBtn: TextView
    private val topSwapBtn: TextView
    private val topExitGameBtn: TextView
    private val contentHost: FrameLayout

    private val navItems = linkedMapOf<String, LinearLayout>()
    private var currentTab: String = DualScreenConfig.load(context).defaultTab
    private var quitArmedUntilMs: Long = 0L
    private val disarmQuitRunnable = Runnable { disarmQuitConfirmation() }

    private var touchpadView: DualScreenTouchpadView? = null
    private var keyboardView: DualScreenKeyboardView? = null
    private var performanceView: DualScreenPerformanceView? = null
    private var modifierView: DualScreenModifierView? = null
    private var guideView: DualScreenGuideView? = null
    private var settingsView: DualScreenSettingsView? = null

    private var tickerRunning = false

    private val telemetryTicker = object : Runnable {
        override fun run() {
            if (!tickerRunning) return
            val fullMetrics = currentTab == DualScreenConfig.TAB_PERFORMANCE
            DualScreenSessionBridge.sampleTelemetryAsync(context, isPreviewMode, fullMetrics) { snap ->
                if (!tickerRunning) return@sampleTelemetryAsync
                updateTopTelemetry(snap)
                if (currentTab == DualScreenConfig.TAB_PERFORMANCE) {
                    performanceView?.updateTelemetry(snap)
                }
            }
            val nextDelayMs = if (fullMetrics) 600L else 1500L
            mainHandler.postDelayed(this, nextDelayMs)
        }
    }

    init {
        orientation = VERTICAL
        setBackgroundColor(DualScreenDeckPalette.BG_OLED)

        // ==================== 1. 顶部 DroidDeck 状态条 ====================
        val topBar = LinearLayout(context).apply {
            orientation = HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(DualScreenDeckPalette.SURFACE_TOPBAR)
            val hp = DualScreenDeckPalette.dp(context, 10f)
            val vp = DualScreenDeckPalette.dp(context, 6f)
            setPadding(hp, vp, hp, vp)
        }

        engineBadge = TextView(context).apply {
            text = DualScreenSessionBridge.lastEngineLabel
            setTextColor(accentColor)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 10.5f)
            typeface = Typeface.MONOSPACE
            paint.isFakeBoldText = true
            setPadding(
                DualScreenDeckPalette.dp(context, 7f),
                DualScreenDeckPalette.dp(context, 2.5f),
                DualScreenDeckPalette.dp(context, 7f),
                DualScreenDeckPalette.dp(context, 2.5f)
            )
            background = DualScreenDeckPalette.roundedBox(
                context,
                fillColor = DualScreenDeckPalette.withAlpha(accentColor, 0x26),
                strokeColor = accentColor,
                radiusDp = 6f
            )
        }

        titleLabel = TextView(context).apply {
            text = if (isPreviewMode) {
                DualScreenDeckPalette.tr(
                    context,
                    "AliceHub-Duo 下屏预览",
                    "AliceHub-Duo プレビュー",
                    "AliceHub-Duo Preview"
                )
            } else {
                DualScreenSessionBridge.lastGameTitle
            }
            setTextColor(DualScreenDeckPalette.TEXT_PRIMARY)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 12.5f)
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            isSingleLine = true
            ellipsize = android.text.TextUtils.TruncateAt.END
            layoutParams = LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f).apply {
                marginStart = DualScreenDeckPalette.dp(context, 8f)
                marginEnd = DualScreenDeckPalette.dp(context, 8f)
            }
        }

        liveStatusChip = TextView(context).apply {
            text = "-- FPS · --%"
            setTextColor(DualScreenDeckPalette.TEXT_SECONDARY)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 11f)
            typeface = Typeface.MONOSPACE
            isSingleLine = true
            setPadding(
                DualScreenDeckPalette.dp(context, 8f),
                DualScreenDeckPalette.dp(context, 3f),
                DualScreenDeckPalette.dp(context, 8f),
                DualScreenDeckPalette.dp(context, 3f)
            )
            background = DualScreenDeckPalette.roundedBox(
                context,
                DualScreenDeckPalette.SURFACE_CARD,
                DualScreenDeckPalette.BORDER_SUBTLE,
                radiusDp = 7f
            )
        }

        topCtrlBtn = DualScreenDeckPalette.makePillButton(
            context,
            label = "Ctrl",
            accent = accentColor,
            active = DualScreenSessionBridge.isCtrlSkipLatched(),
            textSizeDp = 10.5f,
            padHDp = 9f,
            padVDp = 4f
        ).apply {
            setOnClickListener {
                DualScreenSessionBridge.toggleCtrlSkip()
                refreshTopQuickControls()
            }
        }

        val topShotBtn = DualScreenDeckPalette.makePillButton(
            context,
            label = "📷",
            accent = accentColor,
            active = false,
            textSizeDp = 11f,
            padHDp = 7f,
            padVDp = 3.5f
        ).apply {
            setOnClickListener { DualScreenSessionBridge.captureScreenshot() }
        }

        val onBottomNow = !isPreviewMode && DualScreenSessionBridge.isGameOnSecondaryDisplay()
        topSwapBtn = DualScreenDeckPalette.makePillButton(
            context,
            label = if (onBottomNow) {
                DualScreenDeckPalette.tr(context, "⇅切回上屏", "⇅上画面へ", "⇅To Top")
            } else {
                DualScreenDeckPalette.tr(context, "⇅切下屏", "⇅下画面へ", "⇅Swap")
            },
            accent = accentColor,
            active = onBottomNow,
            textSizeDp = 10.5f,
            padHDp = 7f,
            padVDp = 4f
        ).apply {
            setOnClickListener {
                if (isPreviewMode || !DualScreenSessionBridge.isGameSessionLive()) {
                    android.widget.Toast.makeText(
                        context,
                        DualScreenDeckPalette.tr(context, "运行游戏时可一键切换上下屏", "ゲーム実行中に切替できます", "Available while a game is running"),
                        android.widget.Toast.LENGTH_SHORT
                    ).show()
                } else {
                    DualScreenSessionBridge.swapScreens()
                }
            }
        }

        topExitGameBtn = DualScreenDeckPalette.makePillButton(
            context,
            label = DualScreenDeckPalette.tr(context, "退出", "終了", "Exit"),
            accent = DualScreenDeckPalette.STATUS_DANGER,
            active = false,
            textSizeDp = 10.5f,
            padHDp = 7f,
            padVDp = 4f
        ).apply {
            setOnClickListener { confirmAndQuitGame() }
        }

        val topCloseBtn = DualScreenDeckPalette.makePillButton(
            context,
            label = "✕",
            accent = DualScreenDeckPalette.TEXT_SECONDARY,
            active = false,
            textSizeDp = 11f,
            padHDp = 7f,
            padVDp = 3.5f
        ).apply {
            setOnClickListener { onCloseRequested() }
        }

        val topGap = DualScreenDeckPalette.dp(context, 4.5f)
        topBar.addView(engineBadge)
        topBar.addView(titleLabel)
        topBar.addView(liveStatusChip, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply {
            marginEnd = topGap
        })
        topBar.addView(topCtrlBtn, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply {
            marginEnd = topGap
        })
        topBar.addView(topShotBtn, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply {
            marginEnd = topGap
        })
        topBar.addView(topSwapBtn, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply {
            marginEnd = topGap
        })
        topBar.addView(topExitGameBtn, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply {
            marginEnd = topGap
        })
        topBar.addView(topCloseBtn)
        addView(topBar, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT))

        // 顶部细分割线
        addView(
            View(context).apply { setBackgroundColor(DualScreenDeckPalette.BORDER_SUBTLE) },
            LayoutParams(LayoutParams.MATCH_PARENT, DualScreenDeckPalette.dp(context, 1f).coerceAtLeast(1))
        )

        // ==================== 2. 主体：左侧导航轨 + 右侧面板区 ====================
        val bodyRow = LinearLayout(context).apply {
            orientation = HORIZONTAL
            layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, 0, 1f)
        }

        val navRail = LinearLayout(context).apply {
            orientation = VERTICAL
            setBackgroundColor(DualScreenDeckPalette.SURFACE_RAIL)
            val p = DualScreenDeckPalette.dp(context, 5f)
            setPadding(p, p, p, p)
            layoutParams = LayoutParams(DualScreenDeckPalette.dp(context, 74f), LayoutParams.MATCH_PARENT)
        }

        val tabSpecs = listOf(
            Triple(DualScreenConfig.TAB_TOUCHPAD, "🖱", DualScreenDeckPalette.tr(context, "触控板", "タッチ", "Pad")),
            Triple(DualScreenConfig.TAB_KEYBOARD, "⌨", DualScreenDeckPalette.tr(context, "键盘", "キー", "Keys")),
            Triple(DualScreenConfig.TAB_PERFORMANCE, "📊", DualScreenDeckPalette.tr(context, "性能", "性能", "Perf")),
            Triple(DualScreenConfig.TAB_MODIFIER, "🛠", DualScreenDeckPalette.tr(context, "修改器", "改造", "Mod")),
            Triple(DualScreenConfig.TAB_GUIDE, "🌐", DualScreenDeckPalette.tr(context, "攻略", "攻略", "Guide")),
            Triple(DualScreenConfig.TAB_SETTINGS, "⚙", DualScreenDeckPalette.tr(context, "设置", "設定", "Set"))
        )
        val navGap = DualScreenDeckPalette.dp(context, 4f)
        for ((idx, spec) in tabSpecs.withIndex()) {
            val (tabId, icon, label) = spec
            val item = buildNavItem(tabId, icon, label)
            navItems[tabId] = item
            navRail.addView(item, LayoutParams(LayoutParams.MATCH_PARENT, 0, 1f).apply {
                if (idx < tabSpecs.size - 1) bottomMargin = navGap
            })
        }

        bodyRow.addView(navRail)
        bodyRow.addView(
            View(context).apply { setBackgroundColor(DualScreenDeckPalette.BORDER_SUBTLE) },
            LayoutParams(DualScreenDeckPalette.dp(context, 1f).coerceAtLeast(1), LayoutParams.MATCH_PARENT)
        )

        contentHost = FrameLayout(context).apply {
            layoutParams = LayoutParams(0, LayoutParams.MATCH_PARENT, 1f)
            setBackgroundColor(DualScreenDeckPalette.BG_OLED)
        }
        bodyRow.addView(contentHost)
        addView(bodyRow)

        selectTab(currentTab)
    }

    private fun buildNavItem(tabId: String, iconText: String, titleText: String): LinearLayout {
        val box = LinearLayout(context).apply {
            orientation = VERTICAL
            gravity = Gravity.CENTER
            val p = DualScreenDeckPalette.dp(context, 4f)
            setPadding(p, p, p, p)
        }
        val icon = TextView(context).apply {
            text = iconText
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 15.5f)
            gravity = Gravity.CENTER
        }
        val label = TextView(context).apply {
            text = titleText
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 10f)
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            gravity = Gravity.CENTER
            isSingleLine = true
            layoutParams = LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply {
                topMargin = DualScreenDeckPalette.dp(context, 1.5f)
            }
        }
        box.addView(icon)
        box.addView(label)
        box.setOnClickListener { selectTab(tabId) }
        return box
    }

    fun clearAllInputFocus() {
        keyboardView?.clearDirectInputFocus()
        guideView?.clearAddressFocus()
        modifierView?.clearCustomInputFocus()
        onInputFocusRequested(false)
    }

    fun selectTab(tabId: String) {
        if (currentTab == DualScreenConfig.TAB_KEYBOARD && tabId != DualScreenConfig.TAB_KEYBOARD) {
            keyboardView?.clearDirectInputFocus()
        }
        if (currentTab == DualScreenConfig.TAB_GUIDE && tabId != DualScreenConfig.TAB_GUIDE) {
            guideView?.clearAddressFocus()
        }
        if (currentTab == DualScreenConfig.TAB_MODIFIER && tabId != DualScreenConfig.TAB_MODIFIER) {
            modifierView?.clearCustomInputFocus()
        }
        currentTab = tabId

        for ((id, item) in navItems) {
            val active = id == tabId
            item.background = if (active) {
                DualScreenDeckPalette.roundedBox(
                    context,
                    fillColor = DualScreenDeckPalette.withAlpha(accentColor, 0x36),
                    strokeColor = accentColor,
                    radiusDp = 10f,
                    strokeDp = 1.2f
                )
            } else {
                DualScreenDeckPalette.roundedBox(
                    context,
                    fillColor = DualScreenDeckPalette.SURFACE_CARD,
                    strokeColor = DualScreenDeckPalette.BORDER_SUBTLE,
                    radiusDp = 10f,
                    strokeDp = 0.8f
                )
            }
            val labelTv = item.getChildAt(1) as? TextView
            labelTv?.setTextColor(if (active) DualScreenDeckPalette.TEXT_PRIMARY else DualScreenDeckPalette.TEXT_SECONDARY)
        }

        val targetView: View = when (tabId) {
            DualScreenConfig.TAB_KEYBOARD -> keyboardView ?: DualScreenKeyboardView(
                context, accentColor, onInputFocusRequested
            ).also {
                keyboardView = it
                contentHost.addView(it, FrameLayout.LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT))
            }
            DualScreenConfig.TAB_PERFORMANCE -> (performanceView ?: DualScreenPerformanceView(
                context, accentColor, isPreviewMode
            ).also {
                performanceView = it
                contentHost.addView(it, FrameLayout.LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT))
            }).also {
                it.refreshControlStates()
            }
            DualScreenConfig.TAB_MODIFIER -> (modifierView ?: DualScreenModifierView(
                context, accentColor, isPreviewMode, onInputFocusRequested
            ).also {
                modifierView = it
                contentHost.addView(it, FrameLayout.LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT))
            }).also {
                it.refreshModifierPanel()
            }
            DualScreenConfig.TAB_GUIDE -> (guideView ?: DualScreenGuideView(
                context, accentColor, onInputFocusRequested
            ).also {
                guideView = it
                contentHost.addView(it, FrameLayout.LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT))
            }).also {
                it.ensureInitialPageLoaded()
            }
            DualScreenConfig.TAB_SETTINGS -> (settingsView ?: DualScreenSettingsView(
                context,
                accentColor,
                isPreviewMode,
                onSettingsChanged = {
                    touchpadView?.refreshUi()
                    performanceView?.refreshControlStates()
                    guideView?.rebuildQuickChips()
                },
                onCloseRequested = onCloseRequested,
                onQuitGameRequested = { confirmAndQuitGame() }
            ).also {
                settingsView = it
                contentHost.addView(it, FrameLayout.LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT))
            }).also {
                it.refreshUi()
            }
            else -> (touchpadView ?: DualScreenTouchpadView(context, accentColor).also {
                touchpadView = it
                contentHost.addView(it, FrameLayout.LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT))
            }).also {
                it.refreshUi()
            }
        }

        for (i in 0 until contentHost.childCount) {
            val child = contentHost.getChildAt(i)
            child.visibility = if (child === targetView) View.VISIBLE else View.GONE
        }
    }

    fun startMonitoring() {
        if (tickerRunning) return
        tickerRunning = true
        DualScreenSessionBridge.setCompanionStateListener {
            refreshTopQuickControls()
            touchpadView?.refreshUi()
            performanceView?.refreshControlStates()
            settingsView?.refreshUi()
        }
        mainHandler.removeCallbacks(telemetryTicker)
        mainHandler.post(telemetryTicker)
    }

    fun stopMonitoring() {
        tickerRunning = false
        mainHandler.removeCallbacks(telemetryTicker)
        DualScreenSessionBridge.setCompanionStateListener(null)
    }

    private fun refreshTopQuickControls() {
        DualScreenDeckPalette.stylePill(topCtrlBtn, accentColor, DualScreenSessionBridge.isCtrlSkipLatched())
        val onBottomNow = !isPreviewMode && DualScreenSessionBridge.isGameOnSecondaryDisplay()
        topSwapBtn.text = if (onBottomNow) {
            DualScreenDeckPalette.tr(context, "⇅切回上屏", "⇅上画面へ", "⇅To Top")
        } else {
            DualScreenDeckPalette.tr(context, "⇅切下屏", "⇅下画面へ", "⇅Swap")
        }
        DualScreenDeckPalette.stylePill(topSwapBtn, accentColor, onBottomNow)
        engineBadge.text = DualScreenSessionBridge.lastEngineLabel
        if (!isPreviewMode) {
            titleLabel.text = DualScreenSessionBridge.lastGameTitle
        }
    }

    private fun updateTopTelemetry(snap: DualScreenTelemetrySnapshot) {
        val fpsPart = if (snap.fps > 0.05) String.format(Locale.US, "%.0f FPS", snap.fps) else "IDLE"
        val speedPart = if (snap.gameSpeedPct != 100) {
            String.format(Locale.US, " · %.1fx", snap.gameSpeedPct / 100.0)
        } else {
            ""
        }
        val batPart = if (snap.batteryPct >= 0) " · ${snap.batteryPct}%" else ""
        val tempPart = if (snap.batteryTempC > 0f) String.format(Locale.US, " %.0f°C", snap.batteryTempC) else ""
        liveStatusChip.text = "$fpsPart$speedPart$batPart$tempPart"
    }

    private fun disarmQuitConfirmation() {
        quitArmedUntilMs = 0L
        mainHandler.removeCallbacks(disarmQuitRunnable)
        topExitGameBtn.text = DualScreenDeckPalette.tr(context, "退出", "終了", "Exit")
        DualScreenDeckPalette.stylePill(topExitGameBtn, DualScreenDeckPalette.STATUS_DANGER, false)
    }

    private fun confirmAndQuitGame() {
        if (isPreviewMode || !DualScreenSessionBridge.isGameSessionLive()) {
            onCloseRequested()
            return
        }
        val now = android.os.SystemClock.elapsedRealtime()
        if (now < quitArmedUntilMs) {
            disarmQuitConfirmation()
            DualScreenSessionBridge.requestQuitGame()
            return
        }
        // 使用内嵌 4 秒二次确认，避免 Presentation 窗口弹窗 BadTokenException 导致误退游戏
        quitArmedUntilMs = now + 4000L
        topExitGameBtn.text = DualScreenDeckPalette.tr(context, "再按退出", "再押で終了", "Confirm?")
        DualScreenDeckPalette.stylePill(topExitGameBtn, DualScreenDeckPalette.STATUS_DANGER, true)
        mainHandler.removeCallbacks(disarmQuitRunnable)
        mainHandler.postDelayed(disarmQuitRunnable, 4000L)
        android.widget.Toast.makeText(
            context,
            DualScreenDeckPalette.tr(
                context,
                "再次点击「再按退出」确认退出游戏（请确认已保存）",
                "もう一度押すとゲームを終了します",
                "Tap again within 4s to exit the game"
            ),
            android.widget.Toast.LENGTH_SHORT
        ).show()
    }

    fun handleBackPressed(): Boolean {
        if (currentTab == DualScreenConfig.TAB_GUIDE && guideView?.handleBackPressed() == true) {
            return true
        }
        return false
    }

    fun releaseResources() {
        stopMonitoring()
        disarmQuitConfirmation()
        clearAllInputFocus()
        DualScreenSessionBridge.releaseAllMouseButtons()
        keyboardView?.releaseLatchedModifiers()
        guideView?.destroyView()
        guideView = null
    }
}
