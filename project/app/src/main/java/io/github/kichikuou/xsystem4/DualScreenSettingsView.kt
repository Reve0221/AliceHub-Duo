package io.github.kichikuou.xsystem4

import android.content.Context
import android.graphics.Typeface
import android.util.TypedValue
import android.view.Gravity
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.Switch
import android.widget.TextView
import android.widget.Toast

/**
 * DroidDeck 风格下屏内置「设置」面板：
 * - 无需退出游戏即可在下屏实时调节触控板模式/灵敏度、虚拟光标、震动反馈、
 *   上屏悬浮球自动隐藏、副屏承载后端、启动默认页签与攻略搜索引擎
 * - 展示当前系统探测到的所有物理/副屏信息
 */
internal class DualScreenSettingsView(
    context: Context,
    private val accentColor: Int,
    private val isPreviewMode: Boolean,
    private val onSettingsChanged: () -> Unit,
    private val onCloseRequested: () -> Unit,
    private val onQuitGameRequested: () -> Unit
) : ScrollView(context) {

    private var cfg: DualScreenSettings = DualScreenConfig.load(context)
    private val displayStatusText: TextView
    private val swapBtn: TextView
    private val modeBadge: TextView
    private val sensLabel: TextView
    private val sensSeek: SeekBar
    private val cursorSwitch: Switch
    private val hapticSwitch: Switch
    private val autoHideFloatSwitch: Switch
    private val bindAudioSwitch: Switch
    private val preferBottomGameSwitch: Switch
    private val backendBadge: TextView
    private val defaultTabBadge: TextView
    private val searchEngineBadge: TextView
    private val rememberGuideSwitch: Switch

    private var syncingUi = false

    private fun tr(zh: String, ja: String, en: String): String =
        DualScreenDeckPalette.tr(context, zh, ja, en)

    init {
        isFillViewport = true
        overScrollMode = OVER_SCROLL_IF_CONTENT_SCROLLS

        val pad = DualScreenDeckPalette.dp(context, 8f)
        val gap = DualScreenDeckPalette.dp(context, 8f)

        val root = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad)
        }

        // 1. 双屏硬件状态卡
        val hwCard = DualScreenDeckPalette.makeCard(context, paddingDp = 10f)
        hwCard.addView(
            DualScreenDeckPalette.makeSectionHeader(
                context,
                tr("双屏硬件状态", "ディスプレイ状態", "DISPLAY HARDWARE"),
                accentColor
            )
        )
        displayStatusText = TextView(context).apply {
            setTextColor(DualScreenDeckPalette.TEXT_SECONDARY)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 11f)
            typeface = Typeface.MONOSPACE
            setLineSpacing(DualScreenDeckPalette.dpF(context, 2f), 1.05f)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                topMargin = DualScreenDeckPalette.dp(context, 5f)
            }
        }
        hwCard.addView(displayStatusText)
        swapBtn = DualScreenDeckPalette.makePillButton(
            context,
            label = tr("⇅ 立即切换上下屏（不中断游戏）", "⇅ 上下画面を入れ替え", "⇅ Swap Top / Bottom Screen"),
            accent = accentColor,
            active = true,
            textSizeDp = 12f,
            padHDp = 10f,
            padVDp = 8f
        ).apply {
            setOnClickListener {
                if (isPreviewMode || !DualScreenSessionBridge.isGameSessionLive()) {
                    Toast.makeText(
                        context,
                        tr("启动游戏后即可实时切换上下屏", "ゲーム起動後に切替できます", "Start a game to swap screens live"),
                        Toast.LENGTH_SHORT
                    ).show()
                } else {
                    DualScreenSessionBridge.swapScreens()
                }
            }
        }
        hwCard.addView(swapBtn, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply {
            topMargin = DualScreenDeckPalette.dp(context, 8f)
        })
        root.addView(hwCard, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = gap })

        // 2. 触控板与光标设置卡
        val tpCard = DualScreenDeckPalette.makeCard(context, paddingDp = 10f)
        tpCard.addView(
            DualScreenDeckPalette.makeSectionHeader(
                context,
                tr("触控板与指针", "タッチパッド・カーソル", "TOUCHPAD & CURSOR"),
                accentColor
            )
        )
        modeBadge = addChoiceRow(tpCard, tr("触控板移动方式", "タッチパッド方式", "Touchpad Mode")) {
            val next = if (cfg.touchpadMode == DualScreenConfig.TOUCHPAD_RELATIVE) {
                DualScreenConfig.TOUCHPAD_ABSOLUTE
            } else {
                DualScreenConfig.TOUCHPAD_RELATIVE
            }
            saveAndNotify { it.copy(touchpadMode = next) }
        }

        sensLabel = TextView(context).apply {
            setTextColor(DualScreenDeckPalette.TEXT_PRIMARY)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 12.5f)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                topMargin = DualScreenDeckPalette.dp(context, 8f)
                bottomMargin = DualScreenDeckPalette.dp(context, 2f)
            }
        }
        sensSeek = SeekBar(context).apply {
            max = (DualScreenConfig.MAX_SENSITIVITY_PCT - DualScreenConfig.MIN_SENSITIVITY_PCT) / 10
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(seekBar: SeekBar?, progress: Int, fromUser: Boolean) {
                    val pct = DualScreenConfig.MIN_SENSITIVITY_PCT + progress * 10
                    sensLabel.text = tr(
                        "触控板灵敏度：$pct%",
                        "タッチパッド感度：$pct%",
                        "Touchpad Sensitivity: $pct%"
                    )
                    if (fromUser && !syncingUi) {
                        saveAndNotify { it.copy(touchpadSensitivityPct = pct) }
                    }
                }

                override fun onStartTrackingTouch(seekBar: SeekBar?) {}
                override fun onStopTrackingTouch(seekBar: SeekBar?) {}
            })
        }
        tpCard.addView(sensLabel)
        tpCard.addView(sensSeek)

        cursorSwitch = addSwitchRow(tpCard, tr("在上屏显示虚拟鼠标光标", "上画面に仮想カーソルを表示", "Show Top Virtual Cursor")) { checked ->
            if (!syncingUi) {
                DualScreenSessionBridge.setCursorVisible(checked)
                onSettingsChanged()
            }
        }
        hapticSwitch = addSwitchRow(tpCard, tr("触控板与键盘震动反馈", "触覚フィードバック", "Haptic Feedback")) { checked ->
            if (!syncingUi) {
                saveAndNotify { it.copy(hapticFeedback = checked) }
            }
        }
        root.addView(tpCard, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = gap })

        // 3. 下屏显示与控制台行为卡
        val behaviorCard = DualScreenDeckPalette.makeCard(context, paddingDp = 10f)
        behaviorCard.addView(
            DualScreenDeckPalette.makeSectionHeader(
                context,
                tr("控制台行为", "コンソール設定", "CONSOLE BEHAVIOR"),
                accentColor
            )
        )
        autoHideFloatSwitch = addSwitchRow(
            behaviorCard,
            tr("双屏时自动隐藏上屏悬浮球", "サブ画面時に浮遊ボタンを隠す", "Auto-Hide Top Floating Button")
        ) { checked ->
            if (!syncingUi) {
                saveAndNotify { it.copy(autoHideFloatingButton = checked) }
                DualScreenSessionBridge.setFloatingButtonVisible(!checked)
            }
        }
        bindAudioSwitch = addSwitchRow(
            behaviorCard,
            tr("游戏音频绑定主画面所在地（RP Duo 推荐）", "音声をゲーム主画面へ固定（推奨）", "Bind Game Audio to Main Display")
        ) { checked ->
            if (!syncingUi) {
                saveAndNotify {
                    it.copy(
                        bindAudioToGameDisplay = checked,
                        displayMode = if (checked) DualScreenConfig.MODE_PRESENTATION else it.displayMode
                    )
                }
                DualScreenSessionBridge.refreshCompanionBackend()
            }
        }
        preferBottomGameSwitch = addSwitchRow(
            behaviorCard,
            tr("启动游戏时默认使用下屏为主画面", "起動時に下画面をゲーム主画面にする", "Launch Games on Bottom Screen")
        ) { checked ->
            if (!syncingUi) {
                saveAndNotify { it.copy(preferGameOnSecondaryDisplay = checked) }
            }
        }
        backendBadge = addChoiceRow(behaviorCard, tr("副屏承载方式", "サブ画面方式", "Display Backend")) {
            val next = if (cfg.displayMode == DualScreenConfig.MODE_PRESENTATION) {
                DualScreenConfig.MODE_AUTO_ACTIVITY
            } else {
                DualScreenConfig.MODE_PRESENTATION
            }
            saveAndNotify {
                it.copy(
                    displayMode = next,
                    bindAudioToGameDisplay = if (next == DualScreenConfig.MODE_AUTO_ACTIVITY) false else it.bindAudioToGameDisplay
                )
            }
            DualScreenSessionBridge.refreshCompanionBackend()
        }
        val tabs = listOf(
            DualScreenConfig.TAB_TOUCHPAD,
            DualScreenConfig.TAB_KEYBOARD,
            DualScreenConfig.TAB_PERFORMANCE,
            DualScreenConfig.TAB_MODIFIER,
            DualScreenConfig.TAB_GUIDE,
            DualScreenConfig.TAB_SETTINGS
        )
        defaultTabBadge = addChoiceRow(behaviorCard, tr("启动游戏默认页签", "起動時の初期タブ", "Default Launch Tab")) {
            val idx = tabs.indexOf(cfg.defaultTab).coerceAtLeast(0)
            val next = tabs[(idx + 1) % tabs.size]
            saveAndNotify { it.copy(defaultTab = next) }
        }
        root.addView(behaviorCard, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = gap })

        // 4. 攻略浏览器设置卡
        val guideCard = DualScreenDeckPalette.makeCard(context, paddingDp = 10f)
        guideCard.addView(
            DualScreenDeckPalette.makeSectionHeader(
                context,
                tr("攻略查询设置", "攻略ブラウザ設定", "GUIDE BROWSER"),
                accentColor
            )
        )
        val engines = listOf(
            DualScreenConfig.SEARCH_BING,
            DualScreenConfig.SEARCH_GOOGLE,
            DualScreenConfig.SEARCH_MOEGIRL,
            DualScreenConfig.SEARCH_ALICESOFT_WIKI,
            DualScreenConfig.SEARCH_2DFAN
        )
        searchEngineBadge = addChoiceRow(guideCard, tr("默认攻略搜索引擎", "デフォルト検索エンジン", "Default Search Engine")) {
            val idx = engines.indexOf(cfg.guideSearchEngine).coerceAtLeast(0)
            val next = engines[(idx + 1) % engines.size]
            saveAndNotify { it.copy(guideSearchEngine = next) }
        }
        rememberGuideSwitch = addSwitchRow(
            guideCard,
            tr("按游戏记住上次阅读的攻略页", "ゲームごとに前回の攻略URLを記憶", "Remember Last Guide Page")
        ) { checked ->
            if (!syncingUi) {
                saveAndNotify { it.copy(rememberGuideUrlPerGame = checked) }
            }
        }
        root.addView(guideCard, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = gap })

        // 5. 底部快捷操作行
        val actionsRow = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        val resetBtn = DualScreenDeckPalette.makePillButton(
            context,
            label = tr("恢复默认双屏设置", "設定をリセット", "Reset Defaults"),
            accent = accentColor,
            active = false,
            textSizeDp = 11.5f,
            padHDp = 10f,
            padVDp = 9f
        ).apply {
            setOnClickListener {
                cfg = DualScreenConfig.save(context, DualScreenSettings())
                DualScreenSessionBridge.setCursorVisible(true)
                refreshUi()
                onSettingsChanged()
                Toast.makeText(
                    context,
                    tr("已恢复默认双屏设置", "デフォルト設定に戻しました", "Dual-screen settings reset"),
                    Toast.LENGTH_SHORT
                ).show()
            }
        }
        val closeBtn = DualScreenDeckPalette.makePillButton(
            context,
            label = tr("关闭下屏界面", "下画面を閉じる", "Hide Bottom"),
            accent = accentColor,
            active = false,
            textSizeDp = 11.5f,
            padHDp = 8f,
            padVDp = 9f
        ).apply {
            setOnClickListener { onCloseRequested() }
        }
        val quitGameBtn = DualScreenDeckPalette.makePillButton(
            context,
            label = tr("退出游戏", "ゲーム終了", "Exit Game"),
            accent = DualScreenDeckPalette.STATUS_DANGER,
            active = true,
            textSizeDp = 11.5f,
            padHDp = 8f,
            padVDp = 9f
        ).apply {
            setOnClickListener { onQuitGameRequested() }
        }
        actionsRow.addView(resetBtn, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
            marginEnd = gap
        })
        actionsRow.addView(closeBtn, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
            marginEnd = gap
        })
        actionsRow.addView(quitGameBtn, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        root.addView(actionsRow)

        addView(root)
        refreshUi()
    }

    private fun addSwitchRow(parent: LinearLayout, title: String, onToggle: (Boolean) -> Unit): Switch {
        val row = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, DualScreenDeckPalette.dp(context, 6f), 0, DualScreenDeckPalette.dp(context, 6f))
        }
        val label = TextView(context).apply {
            text = title
            setTextColor(DualScreenDeckPalette.TEXT_PRIMARY)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 12.5f)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                marginEnd = DualScreenDeckPalette.dp(context, 8f)
            }
        }
        val sw = Switch(context).apply {
            setOnCheckedChangeListener { _, checked -> onToggle(checked) }
        }
        UiKit.tintSwitch(sw, accentColor)
        row.addView(label)
        row.addView(sw)
        parent.addView(row)
        return sw
    }

    private fun addChoiceRow(parent: LinearLayout, title: String, onClick: () -> Unit): TextView {
        val row = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, DualScreenDeckPalette.dp(context, 7f), 0, DualScreenDeckPalette.dp(context, 7f))
        }
        val label = TextView(context).apply {
            text = title
            setTextColor(DualScreenDeckPalette.TEXT_PRIMARY)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 12.5f)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                marginEnd = DualScreenDeckPalette.dp(context, 8f)
            }
        }
        val badge = DualScreenDeckPalette.makePillButton(
            context,
            label = "",
            accent = accentColor,
            active = true,
            textSizeDp = 11f,
            padHDp = 9f,
            padVDp = 5f
        )
        row.setOnClickListener { onClick() }
        badge.setOnClickListener { onClick() }
        row.addView(label)
        row.addView(badge)
        parent.addView(row)
        return badge
    }

    private fun saveAndNotify(transform: (DualScreenSettings) -> DualScreenSettings) {
        cfg = DualScreenConfig.update(context, transform)
        refreshUi()
        onSettingsChanged()
    }

    fun refreshUi() {
        syncingUi = true
        cfg = DualScreenConfig.load(context)

        val displays = DualScreenDisplayDetector.listDisplays(context)
        val modeTag = if (isPreviewMode) {
            tr("单屏预览模式", "シングル画面プレビュー", "Single-Screen Preview")
        } else if (cfg.displayMode == DualScreenConfig.MODE_PRESENTATION) {
            "Presentation"
        } else {
            tr("独立副屏 Activity", "独立サブ画面 Activity", "Secondary Activity")
        }
        val gameDispId = DualScreenSessionBridge.currentGameDisplayId()
        val gamePosLabel = if (gameDispId == android.view.Display.DEFAULT_DISPLAY) {
            tr("上屏 (#$gameDispId)", "上画面 (#$gameDispId)", "Top (#$gameDispId)")
        } else {
            tr("下屏 (#$gameDispId)", "下画面 (#$gameDispId)", "Bottom (#$gameDispId)")
        }
        swapBtn.text = if (gameDispId != android.view.Display.DEFAULT_DISPLAY) {
            tr("⇅ 立即切回上屏（恢复默认主屏）", "⇅ 上画面へ戻す（デフォルト）", "⇅ Swap Back to Top Screen")
        } else {
            tr("⇅ 立即切到下屏（上下屏互换）", "⇅ 下画面へ移動（上下入替）", "⇅ Swap Game to Bottom Screen")
        }
        val audioTag = if (cfg.bindAudioToGameDisplay) {
            tr("音频已绑定主画面", "音声=主画面固定", "Audio -> Game Display")
        } else {
            tr("音频自由路由", "音声=標準", "Audio: Standard")
        }
        displayStatusText.text = buildString {
            append(tr("主画面：", "ゲーム画面：", "Game: "))
            append(gamePosLabel)
            append("  ·  ")
            append(modeTag)
            append("\n")
            append(audioTag)
            if (displays.isNotEmpty()) {
                for (d in displays) {
                    append("\n • ")
                    append(d.shortSummary())
                }
            }
        }

        modeBadge.text = if (cfg.touchpadMode == DualScreenConfig.TOUCHPAD_ABSOLUTE) {
            tr("绝对坐标映射", "絶対座標", "Absolute")
        } else {
            tr("相对触控板", "相対トラックパッド", "Relative")
        }
        sensLabel.text = tr(
            "触控板灵敏度：${cfg.touchpadSensitivityPct}%",
            "タッチパッド感度：${cfg.touchpadSensitivityPct}%",
            "Touchpad Sensitivity: ${cfg.touchpadSensitivityPct}%"
        )
        sensSeek.progress = ((cfg.touchpadSensitivityPct - DualScreenConfig.MIN_SENSITIVITY_PCT) / 10)
            .coerceIn(0, sensSeek.max)

        cursorSwitch.isChecked = DualScreenSessionBridge.cursorVisible
        hapticSwitch.isChecked = cfg.hapticFeedback
        autoHideFloatSwitch.isChecked = cfg.autoHideFloatingButton
        bindAudioSwitch.isChecked = cfg.bindAudioToGameDisplay
        preferBottomGameSwitch.isChecked = cfg.preferGameOnSecondaryDisplay

        backendBadge.text = if (cfg.bindAudioToGameDisplay || cfg.displayMode == DualScreenConfig.MODE_PRESENTATION) {
            tr("Presentation（音频绑主屏）", "Presentation（音声固定）", "Presentation (Audio Bound)")
        } else {
            tr("独立副屏 Activity", "独立サブ画面 Activity", "Secondary Activity")
        }
        defaultTabBadge.text = when (cfg.defaultTab) {
            DualScreenConfig.TAB_KEYBOARD -> tr("键盘", "キーボード", "Keyboard")
            DualScreenConfig.TAB_PERFORMANCE -> tr("性能面板", "性能パネル", "Performance")
            DualScreenConfig.TAB_MODIFIER -> tr("修改器", "改造", "Modifier")
            DualScreenConfig.TAB_GUIDE -> tr("攻略查询", "攻略", "Guide")
            DualScreenConfig.TAB_SETTINGS -> tr("设置", "設定", "Settings")
            else -> tr("触控板", "タッチパッド", "Touchpad")
        }
        searchEngineBadge.text = when (cfg.guideSearchEngine) {
            DualScreenConfig.SEARCH_GOOGLE -> "Google"
            DualScreenConfig.SEARCH_MOEGIRL -> tr("萌娘百科", "萌娘百科", "Moegirl")
            DualScreenConfig.SEARCH_ALICESOFT_WIKI -> "AliceSoft Wiki"
            DualScreenConfig.SEARCH_2DFAN -> "2DFan"
            else -> "Bing"
        }
        rememberGuideSwitch.isChecked = cfg.rememberGuideUrlPerGame
        syncingUi = false
    }
}
