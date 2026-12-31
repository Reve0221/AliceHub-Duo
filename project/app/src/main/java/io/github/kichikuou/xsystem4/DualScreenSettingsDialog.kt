package io.github.kichikuou.xsystem4

import android.app.Activity
import android.app.AlertDialog
import android.app.Dialog
import android.content.Intent
import android.graphics.Typeface
import android.util.TypedValue
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.Switch
import android.widget.TextView

/**
 * 「设置 → 双屏掌机设置」交互配置对话框：
 * - 实时展示当前系统探测到的所有物理/副屏（如 Retroid Pocket Duo #0 + #2）
 * - 支持一键开关双屏伴侣控制台、切换 Activity / Presentation 后端、配置触控板模式与灵敏度、
 *   默认下屏页签、自动隐藏上屏悬浮球、默认攻略搜索引擎
 * - 提供「在当前屏幕预览下屏界面」按钮，便于单屏手机与实机快速体验和调试
 */
internal object DualScreenSettingsDialog {

    fun show(
        activity: Activity,
        onConfigChanged: () -> Unit,
        onTrackDialog: (Dialog) -> Unit
    ) {
        if (activity.isFinishing || activity.isDestroyed) return

        val ctx = AppSettings.wrapDialogContext(activity)
        val accent = UiKit.primaryColor(activity)
        val density = activity.resources.displayMetrics.density
        fun dp(v: Int): Int = (v * density).toInt()
        fun tr(zh: String, ja: String, en: String): String = GamepadBridge.tr(activity, zh, ja, en)

        var cfg = DualScreenConfig.load(activity)

        val scroll = ScrollView(ctx)
        val root = LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(14), dp(20), dp(10))
        }

        // 1. 当前屏幕硬件探测状态摘要
        val displays = DualScreenDisplayDetector.listDisplays(activity)
        val secondary = DualScreenDisplayDetector.findSecondaryDisplay(
            activity,
            excludeDisplayId = DualScreenDisplayDetector.getCurrentDisplayId(activity)
        )
        val statusText = buildString {
            if (secondary != null) {
                append(tr("已检测到可用副屏（支持 RP Duo / 双屏掌机）", "サブディスプレイを検出しました", "Secondary display detected"))
            } else {
                append(tr("当前为单屏状态（连接副屏或在双屏掌机上将自动激活）", "現在シングル画面です（サブ画面接続時に自動起動）", "Single display active (auto-activates on dual-screen handhelds)"))
            }
            if (displays.isNotEmpty()) {
                append("\n")
                append(displays.joinToString("\n") { " • ${it.shortSummary()}" })
            }
        }
        val statusBox = TextView(ctx).apply {
            text = statusText
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 12f)
            typeface = Typeface.MONOSPACE
            setPadding(dp(12), dp(10), dp(12), dp(10))
            background = DualScreenDeckPalette.roundedBox(
                ctx,
                fillColor = DualScreenDeckPalette.withAlpha(accent, 0x1A),
                strokeColor = DualScreenDeckPalette.withAlpha(accent, 0x66),
                radiusDp = 10f
            )
        }
        root.addView(statusBox, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = dp(12) })

        fun addSwitchRow(title: String, initial: Boolean, onToggle: (Boolean) -> Unit): Switch {
            val row = LinearLayout(ctx).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(0, dp(6), 0, dp(6))
            }
            val label = TextView(ctx).apply {
                text = title
                setTextSize(TypedValue.COMPLEX_UNIT_DIP, 14f)
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            }
            val sw = Switch(ctx).apply {
                isChecked = initial
                setOnCheckedChangeListener { _, checked -> onToggle(checked) }
            }
            UiKit.tintSwitch(sw, accent)
            row.addView(label)
            row.addView(sw)
            root.addView(row)
            return sw
        }

        fun addChoiceRow(title: String, currentLabel: () -> String, onClick: (TextView) -> Unit): TextView {
            val row = LinearLayout(ctx).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(0, dp(8), 0, dp(8))
            }
            val label = TextView(ctx).apply {
                text = title
                setTextSize(TypedValue.COMPLEX_UNIT_DIP, 14f)
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            }
            val valBtn = TextView(ctx).apply {
                text = currentLabel()
                setTextSize(TypedValue.COMPLEX_UNIT_DIP, 12.5f)
                setTextColor(accent)
                typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
                setPadding(dp(10), dp(5), dp(10), dp(5))
                background = DualScreenDeckPalette.roundedBox(
                    ctx,
                    fillColor = DualScreenDeckPalette.withAlpha(accent, 0x1F),
                    strokeColor = DualScreenDeckPalette.withAlpha(accent, 0x70),
                    radiusDp = 8f
                )
            }
            row.setOnClickListener { onClick(valBtn) }
            row.addView(label)
            row.addView(valBtn)
            root.addView(row)
            return valBtn
        }

        addSwitchRow(
            tr("启用双屏下屏控制台", "デュアル画面コンソールを有効化", "Enable Dual-Screen Console"),
            cfg.enabled
        ) { checked ->
            cfg = DualScreenConfig.save(activity, cfg.copy(enabled = checked))
            onConfigChanged()
        }

        var bindAudioSwitch: Switch? = null
        var displayModeBadge: TextView? = null
        var syncingControls = false

        fun displayModeLabel(m: String): String = when (m) {
            DualScreenConfig.MODE_AUTO_ACTIVITY -> tr("独立副屏窗口", "独立サブ画面", "Secondary Activity")
            else -> tr("Presentation（音频绑主屏）", "Presentation（音声固定）", "Presentation (Audio Bound)")
        }

        bindAudioSwitch = addSwitchRow(
            tr("游戏音频绑定主画面所在地（RP Duo 推荐）", "音声をゲーム主画面へ固定（推奨）", "Bind Game Audio to Main Display"),
            cfg.bindAudioToGameDisplay
        ) { checked ->
            if (syncingControls) return@addSwitchRow
            cfg = DualScreenConfig.save(activity, DualScreenConfig.withBindAudio(cfg, checked))
            syncingControls = true
            displayModeBadge?.text = displayModeLabel(cfg.displayMode)
            syncingControls = false
            onConfigChanged()
        }

        addSwitchRow(
            tr("默认将游戏启动在下屏（上下屏互换）", "下画面でゲームを起動（上下切替）", "Launch Games on Bottom Screen"),
            cfg.preferGameOnSecondaryDisplay
        ) { checked ->
            cfg = DualScreenConfig.save(activity, cfg.copy(preferGameOnSecondaryDisplay = checked))
            onConfigChanged()
        }

        addSwitchRow(
            tr("双屏激活时自动隐藏上屏悬浮球", "サブ画面起動時に浮遊ボタンを自動非表示", "Auto-Hide Top Floating Button"),
            cfg.autoHideFloatingButton
        ) { checked ->
            cfg = DualScreenConfig.save(activity, cfg.copy(autoHideFloatingButton = checked))
            onConfigChanged()
        }

        addSwitchRow(
            tr("触控板与键盘震动反馈", "タッチパッド・キーボード触覚フィードバック", "Haptic Feedback"),
            cfg.hapticFeedback
        ) { checked ->
            cfg = DualScreenConfig.save(activity, cfg.copy(hapticFeedback = checked))
            onConfigChanged()
        }

        addSwitchRow(
            tr("按游戏记住上次攻略页面", "ゲームごとに前回の攻略ページを記憶", "Remember Guide URL Per Game"),
            cfg.rememberGuideUrlPerGame
        ) { checked ->
            cfg = DualScreenConfig.save(activity, cfg.copy(rememberGuideUrlPerGame = checked))
            onConfigChanged()
        }

        displayModeBadge = addChoiceRow(
            tr("副屏承载方式", "サブ画面モード", "Display Backend"),
            { displayModeLabel(cfg.displayMode) }
        ) { badge ->
            val next = if (cfg.displayMode == DualScreenConfig.MODE_AUTO_ACTIVITY) {
                DualScreenConfig.MODE_PRESENTATION
            } else {
                DualScreenConfig.MODE_AUTO_ACTIVITY
            }
            cfg = DualScreenConfig.save(activity, DualScreenConfig.withDisplayMode(cfg, next))
            syncingControls = true
            badge.text = displayModeLabel(cfg.displayMode)
            bindAudioSwitch?.isChecked = cfg.bindAudioToGameDisplay
            syncingControls = false
            onConfigChanged()
        }

        fun tpModeLabel(m: String): String = when (m) {
            DualScreenConfig.TOUCHPAD_ABSOLUTE -> tr("绝对坐标映射", "絶対座標", "Absolute")
            else -> tr("相对触控板", "相対トラックパッド", "Relative Trackpad")
        }

        addChoiceRow(
            tr("默认触控板模式", "タッチパッド方式", "Touchpad Mode"),
            { tpModeLabel(cfg.touchpadMode) }
        ) { badge ->
            val next = if (cfg.touchpadMode == DualScreenConfig.TOUCHPAD_RELATIVE) {
                DualScreenConfig.TOUCHPAD_ABSOLUTE
            } else {
                DualScreenConfig.TOUCHPAD_RELATIVE
            }
            cfg = DualScreenConfig.save(activity, cfg.copy(touchpadMode = next))
            badge.text = tpModeLabel(next)
            onConfigChanged()
        }

        fun tabLabel(t: String): String = when (t) {
            DualScreenConfig.TAB_KEYBOARD -> tr("键盘", "キーボード", "Keyboard")
            DualScreenConfig.TAB_PERFORMANCE -> tr("性能面板", "性能パネル", "Performance")
            DualScreenConfig.TAB_MODIFIER -> tr("修改器", "改造", "Modifier")
            DualScreenConfig.TAB_GUIDE -> tr("攻略查询", "攻略", "Guide")
            DualScreenConfig.TAB_SETTINGS -> tr("设置", "設定", "Settings")
            else -> tr("触控板", "タッチパッド", "Touchpad")
        }

        val tabs = listOf(
            DualScreenConfig.TAB_TOUCHPAD,
            DualScreenConfig.TAB_KEYBOARD,
            DualScreenConfig.TAB_PERFORMANCE,
            DualScreenConfig.TAB_MODIFIER,
            DualScreenConfig.TAB_GUIDE,
            DualScreenConfig.TAB_SETTINGS
        )
        addChoiceRow(
            tr("启动游戏默认下屏页签", "起動時の初期タブ", "Default Bottom Tab"),
            { tabLabel(cfg.defaultTab) }
        ) { badge ->
            val idx = tabs.indexOf(cfg.defaultTab).coerceAtLeast(0)
            val next = tabs[(idx + 1) % tabs.size]
            cfg = DualScreenConfig.save(activity, cfg.copy(defaultTab = next))
            badge.text = tabLabel(next)
            onConfigChanged()
        }

        fun engineLabel(e: String): String = when (e) {
            DualScreenConfig.SEARCH_GOOGLE -> "Google"
            DualScreenConfig.SEARCH_MOEGIRL -> tr("萌娘百科", "萌娘百科", "Moegirl")
            DualScreenConfig.SEARCH_ALICESOFT_WIKI -> "AliceSoft Wiki"
            DualScreenConfig.SEARCH_2DFAN -> "2DFan"
            else -> "Bing"
        }

        val engines = listOf(
            DualScreenConfig.SEARCH_BING,
            DualScreenConfig.SEARCH_GOOGLE,
            DualScreenConfig.SEARCH_MOEGIRL,
            DualScreenConfig.SEARCH_ALICESOFT_WIKI,
            DualScreenConfig.SEARCH_2DFAN
        )
        addChoiceRow(
            tr("默认攻略搜索引擎", "デフォルト攻略検索", "Guide Search Engine"),
            { engineLabel(cfg.guideSearchEngine) }
        ) { badge ->
            val idx = engines.indexOf(cfg.guideSearchEngine).coerceAtLeast(0)
            val next = engines[(idx + 1) % engines.size]
            cfg = DualScreenConfig.save(activity, cfg.copy(guideSearchEngine = next))
            badge.text = engineLabel(next)
            onConfigChanged()
        }

        // 触控板灵敏度滑块
        val sensHeader = TextView(ctx).apply {
            text = tr(
                "触控板灵敏度：${cfg.touchpadSensitivityPct}%",
                "タッチパッド感度：${cfg.touchpadSensitivityPct}%",
                "Touchpad Sensitivity: ${cfg.touchpadSensitivityPct}%"
            )
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 13.5f)
            setPadding(0, dp(8), 0, dp(2))
        }
        val sensSeek = SeekBar(ctx).apply {
            max = (DualScreenConfig.MAX_SENSITIVITY_PCT - DualScreenConfig.MIN_SENSITIVITY_PCT) / 10
            progress = ((cfg.touchpadSensitivityPct - DualScreenConfig.MIN_SENSITIVITY_PCT) / 10).coerceIn(0, max)
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(seekBar: SeekBar?, progress: Int, fromUser: Boolean) {
                    val pct = DualScreenConfig.MIN_SENSITIVITY_PCT + progress * 10
                    sensHeader.text = tr(
                        "触控板灵敏度：$pct%",
                        "タッチパッド感度：$pct%",
                        "Touchpad Sensitivity: $pct%"
                    )
                    if (fromUser) {
                        cfg = DualScreenConfig.save(activity, cfg.copy(touchpadSensitivityPct = pct))
                        onConfigChanged()
                    }
                }

                override fun onStartTrackingTouch(seekBar: SeekBar?) {}
                override fun onStopTrackingTouch(seekBar: SeekBar?) {}
            })
        }
        root.addView(sensHeader)
        root.addView(sensSeek, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = dp(12) })

        // 单屏预览按钮
        val previewBtn = Button(ctx).apply {
            text = tr("在当前屏幕预览下屏界面", "下画面UIをプレビュー", "Preview Bottom Screen UI")
            setOnClickListener {
                val intent = Intent(activity, DualScreenCompanionActivity::class.java).apply {
                    putExtra(DualScreenCompanionActivity.EXTRA_PREVIEW_MODE, true)
                }
                activity.startActivity(intent)
            }
        }
        root.addView(previewBtn, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ))

        scroll.addView(root)

        val dlg = AlertDialog.Builder(ctx)
            .setTitle(tr("双屏掌机设置（RP Duo 等）", "デュアル画面設定", "Dual-Screen Settings"))
            .setView(scroll)
            .setPositiveButton(android.R.string.ok, null)
            .create()
        onTrackDialog(dlg)
        dlg.show()
        UiKit.tintAlertDialog(dlg, accent)
    }

    fun summaryLabel(activity: Activity): String {
        val cfg = DualScreenConfig.load(activity)
        if (!cfg.enabled) {
            return GamepadBridge.tr(activity, "已关闭", "オフ", "Off")
        }
        val secondary = DualScreenDisplayDetector.findSecondaryDisplay(
            activity,
            excludeDisplayId = DualScreenDisplayDetector.getCurrentDisplayId(activity)
        )
        return if (secondary != null) {
            GamepadBridge.tr(
                activity,
                "已就绪 (#${secondary.displayId})",
                "接続済 (#${secondary.displayId})",
                "Ready (#${secondary.displayId})"
            )
        } else {
            GamepadBridge.tr(activity, "已开启（等待副屏）", "オン（待機中）", "On (Waiting)")
        }
    }
}
