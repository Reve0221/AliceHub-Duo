package io.github.kichikuou.xsystem4

import android.content.Context
import android.graphics.Typeface
import android.os.SystemClock
import android.text.InputType
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.inputmethod.InputMethodManager
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import android.widget.Toast
import org.json.JSONObject

/**
 * 下屏实时修改器面板：
 * - 无需在上屏弹出遮挡画面的对话框，直接在下屏实时切换各项锁定、执行快捷作弊与刷新游戏实时状态
 * - 自动适配 GenericModifierRegistry 中的全部游戏，以及 Rance 10 / Dohna Dohna / Evenicle /
 *   战国兰斯 / Rance 01-03 / 08 / 09 / Escalayer 等内置专精修改器
 * - 保留「打开完整高级修改器」入口（用于单角色细调、存档全局解锁等复杂子页面）
 */
internal class DualScreenModifierView(
    context: Context,
    private val accentColor: Int,
    private val isPreviewMode: Boolean,
    private val onInputFocusRequested: (Boolean) -> Unit
) : ScrollView(context) {

    private data class LockItem(val bit: Int, val label: String)

    private data class ResolvedModifierProfile(
        val displayName: String,
        val locks: List<LockItem>,
        val readMask: () -> Int,
        val writeMask: (Int) -> Unit,
        val genericSpec: GenericModifierSpec? = null
    )

    private val contentRoot: LinearLayout
    private val headerTitle: TextView
    private val summaryText: TextView
    private val locksContainer: LinearLayout
    private val cheatsCard: LinearLayout
    private val cheatsContainer: LinearLayout
    private val cheatCodeInput: EditText
    private val cheatCodeCard: LinearLayout

    private val isZh: Boolean
        get() = AppSettings.resolveLocale(context).language.startsWith("zh")
    private val isJa: Boolean
        get() = AppSettings.resolveLocale(context).language.startsWith("ja")

    private fun tr(zh: String, ja: String, en: String): String = when {
        isZh -> zh
        isJa -> ja
        else -> en
    }

    init {
        isFillViewport = true
        overScrollMode = OVER_SCROLL_IF_CONTENT_SCROLLS

        val pad = DualScreenDeckPalette.dp(context, 8f)
        val gap = DualScreenDeckPalette.dp(context, 8f)

        contentRoot = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad)
        }

        // 顶部状态与快捷入口卡片
        val headerCard = DualScreenDeckPalette.makeCard(context, paddingDp = 10f)
        val topRow = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        headerTitle = TextView(context).apply {
            text = tr("实时修改器", "リアルタイム改造", "Live Modifier")
            setTextColor(DualScreenDeckPalette.TEXT_PRIMARY)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 13.5f)
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        val refreshBtn = DualScreenDeckPalette.makePillButton(
            context,
            label = tr("刷新", "更新", "Refresh"),
            accent = accentColor,
            active = false,
            textSizeDp = 11f,
            padHDp = 9f,
            padVDp = 5f
        ).apply {
            setOnClickListener { refreshModifierPanel() }
        }
        val fullMenuBtn = DualScreenDeckPalette.makePillButton(
            context,
            label = tr("完整菜单", "詳細メニュー", "Full Menu"),
            accent = accentColor,
            active = true,
            textSizeDp = 11f,
            padHDp = 9f,
            padVDp = 5f
        ).apply {
            setOnClickListener {
                if (isPreviewMode || !DualScreenSessionBridge.isGameSessionLive()) {
                    Toast.makeText(
                        context,
                        tr("启动游戏后可同步实时修改器", "ゲーム起動後に利用できます", "Available while a game is running"),
                        Toast.LENGTH_SHORT
                    ).show()
                } else {
                    DualScreenSessionBridge.openClassicModifierMenu()
                }
            }
        }
        topRow.addView(headerTitle)
        topRow.addView(refreshBtn, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.WRAP_CONTENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { marginEnd = DualScreenDeckPalette.dp(context, 6f) })
        topRow.addView(fullMenuBtn)
        headerCard.addView(topRow)

        summaryText = TextView(context).apply {
            setTextColor(DualScreenDeckPalette.TEXT_SECONDARY)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 11.5f)
            typeface = Typeface.MONOSPACE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                topMargin = DualScreenDeckPalette.dp(context, 5f)
            }
        }
        headerCard.addView(summaryText)
        contentRoot.addView(headerCard, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = gap })

        // 锁定项开关卡片
        val locksCard = DualScreenDeckPalette.makeCard(context, paddingDp = 10f)
        locksCard.addView(
            DualScreenDeckPalette.makeSectionHeader(
                context,
                tr("内存锁定开关", "常時ロック", "LIVE LOCKS"),
                accentColor
            )
        )
        locksContainer = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                topMargin = DualScreenDeckPalette.dp(context, 6f)
            }
        }
        locksCard.addView(locksContainer)
        contentRoot.addView(locksCard, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = gap })

        // 快捷一键修改区（GenericModifierSpec.cheats 等）
        cheatsCard = DualScreenDeckPalette.makeCard(context, paddingDp = 10f)
        cheatsCard.addView(
            DualScreenDeckPalette.makeSectionHeader(
                context,
                tr("快捷功能与数值修改", "クイック改造", "QUICK ACTIONS"),
                accentColor
            )
        )
        cheatsContainer = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                topMargin = DualScreenDeckPalette.dp(context, 6f)
            }
        }
        cheatsCard.addView(cheatsContainer)
        contentRoot.addView(cheatsCard, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = gap })

        // 通用作弊码执行卡片
        cheatCodeCard = DualScreenDeckPalette.makeCard(context, paddingDp = 10f)
        cheatCodeCard.addView(
            DualScreenDeckPalette.makeSectionHeader(
                context,
                tr("自定义指令 / 作弊码", "カスタムコマンド", "CUSTOM ACTION / CHEAT CODE"),
                accentColor
            )
        )
        val cmdRow = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                topMargin = DualScreenDeckPalette.dp(context, 6f)
            }
        }
        cheatCodeInput = EditText(context).apply {
            hint = tr("输入作弊码或 JSON 指令…", "チートコード / JSON を入力…", "Cheat code or JSON action…")
            setTextColor(DualScreenDeckPalette.TEXT_PRIMARY)
            setHintTextColor(DualScreenDeckPalette.TEXT_MUTED)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 12f)
            isSingleLine = true
            inputType = InputType.TYPE_CLASS_TEXT
            val hp = DualScreenDeckPalette.dp(context, 10f)
            val vp = DualScreenDeckPalette.dp(context, 6f)
            setPadding(hp, vp, hp, vp)
            background = DualScreenDeckPalette.roundedBox(
                context,
                DualScreenDeckPalette.SURFACE_KEY,
                DualScreenDeckPalette.BORDER_SUBTLE,
                radiusDp = 8f
            )
            setOnTouchListener { v, ev ->
                if (ev.actionMasked == android.view.MotionEvent.ACTION_DOWN) {
                    onInputFocusRequested(true)
                    v.requestFocus()
                }
                false
            }
            setOnFocusChangeListener { _, hasFocus ->
                if (!hasFocus) onInputFocusRequested(false)
            }
        }
        val runCmdBtn = DualScreenDeckPalette.makePillButton(
            context,
            label = tr("执行", "実行", "Run"),
            accent = accentColor,
            active = true,
            textSizeDp = 11.5f,
            padHDp = 12f,
            padVDp = 6f
        ).apply {
            setOnClickListener {
                val raw = cheatCodeInput.text?.toString()?.trim().orEmpty()
                if (raw.isEmpty()) return@setOnClickListener
                cheatCodeInput.clearFocus()
                onInputFocusRequested(false)
                executeCustomAction(raw)
            }
        }
        cmdRow.addView(cheatCodeInput, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
            marginEnd = DualScreenDeckPalette.dp(context, 6f)
        })
        cmdRow.addView(runCmdBtn)
        cheatCodeCard.addView(cmdRow)
        contentRoot.addView(cheatCodeCard)

        addView(contentRoot)
        refreshModifierPanel()
    }

    private var currentGenericSpec: GenericModifierSpec? = null
    private var armedHighRiskCheatId: String? = null
    private var armedHighRiskUntilMs: Long = 0L

    fun clearCustomInputFocus() {
        cheatCodeInput.clearFocus()
        try {
            val imm = context.getSystemService(Context.INPUT_METHOD_SERVICE) as? InputMethodManager
            imm?.hideSoftInputFromWindow(cheatCodeInput.windowToken, 0)
        } catch (_: Throwable) {
        }
        onInputFocusRequested(false)
    }

    private fun readLiveJson(): JSONObject {
        if (isPreviewMode || !DualScreenSessionBridge.isGameSessionLive()) return JSONObject()
        return try {
            JSONObject(GameModifierBridge.nativeGetLiveStateJson())
        } catch (_: Throwable) {
            JSONObject()
        }
    }

    private fun executeCustomAction(raw: String) {
        if (isPreviewMode || !DualScreenSessionBridge.isGameSessionLive()) {
            Toast.makeText(
                context,
                tr("预览模式不写入游戏内存", "プレビューモードでは実行されません", "Disabled in preview mode"),
                Toast.LENGTH_SHORT
            ).show()
            return
        }
        try {
            val usesString = currentGenericSpec?.usesStringActions == true ||
                (DualScreenSessionBridge.currentGameActivity()?.let {
                    !it.isLegacySystem3GameCached() && it.isSystem3xGame()
                } == true)
            val payload = when {
                raw.startsWith("{") -> raw
                usesString -> raw
                else -> JSONObject().put("cheat", raw).toString()
            }
            GameModifierBridge.nativeApplyLiveAction(payload)
            Toast.makeText(context, tr("已发送修改指令", "適用しました", "Action applied"), Toast.LENGTH_SHORT).show()
            refreshModifierPanel()
        } catch (t: Throwable) {
            Toast.makeText(context, t.message ?: "Error", Toast.LENGTH_SHORT).show()
        }
    }

    fun refreshModifierPanel() {
        val liveJson = readLiveJson()
        val profile = resolveProfile(liveJson)
        currentGenericSpec = profile?.genericSpec
        armedHighRiskCheatId = null
        armedHighRiskUntilMs = 0L

        if (profile == null) {
            headerTitle.text = if (isPreviewMode) {
                tr("修改器预览（连接游戏后自动匹配）", "改造プレビュー（ゲーム起動で自動認識）", "Modifier Preview")
            } else {
                tr("未匹配内置修改器", "対応する改造プロファイルなし", "No Built-in Modifier Matched")
            }
            summaryText.text = if (isPreviewMode) {
                tr(
                    "进入任意支持修改器的 AliceSoft 游戏后，这里会自动展示内存锁定开关、快捷资源与一键功能。",
                    "対応ゲームを起動すると、ロック項目やクイック機能が自動的に表示されます。",
                    "Supported AliceSoft games automatically populate live locks & quick actions here."
                )
            } else {
                tr(
                    "当前游戏暂无专属下屏锁定表，可点击右上角「完整菜单」或下方使用通用功能。",
                    "専用リストはありません。右上の詳細メニューをご利用ください。",
                    "No dedicated lock profile for this title. Use Full Menu if available."
                )
            }
            locksContainer.removeAllViews()
            cheatsContainer.removeAllViews()
            cheatsCard.visibility = View.GONE
            return
        }

        headerTitle.text = profile.displayName
        val summaryParts = mutableListOf<String>()
        val spec = profile.genericSpec
        if (spec != null && spec.summaryFields.isNotEmpty() && liveJson.length() > 0) {
            for ((fieldKey, label) in spec.summaryFields) {
                if (liveJson.has(fieldKey)) {
                    summaryParts.add("${label.resolve(isZh, isJa)}: ${liveJson.opt(fieldKey)}")
                }
            }
        }
        if (summaryParts.isEmpty()) {
            val activeCount = Integer.bitCount(profile.readMask())
            summaryText.text = tr(
                "已启用 $activeCount / ${profile.locks.size} 项锁定 · 点击开关实时生效",
                "$activeCount / ${profile.locks.size} 件ロック中 · タップで即時反映",
                "$activeCount / ${profile.locks.size} locks active · toggles apply live"
            )
        } else {
            summaryText.text = summaryParts.joinToString("   ")
        }

        // 渲染两列 Switch 网格
        locksContainer.removeAllViews()
        val currentMask = profile.readMask()
        val gap = DualScreenDeckPalette.dp(context, 6f)
        var i = 0
        while (i < profile.locks.size) {
            val row = LinearLayout(context).apply {
                orientation = LinearLayout.HORIZONTAL
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT
                ).apply {
                    if (i + 2 < profile.locks.size) bottomMargin = gap
                }
            }
            val itemA = profile.locks[i]
            row.addView(
                buildLockTile(itemA, (currentMask and itemA.bit) != 0, profile),
                LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    marginEnd = gap
                }
            )
            if (i + 1 < profile.locks.size) {
                val itemB = profile.locks[i + 1]
                row.addView(
                    buildLockTile(itemB, (currentMask and itemB.bit) != 0, profile),
                    LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                )
            } else {
                row.addView(View(context), LinearLayout.LayoutParams(0, 1, 1f))
            }
            locksContainer.addView(row)
            i += 2
        }

        // 渲染快捷修改按钮（GenericModifierSpec.cheats）
        cheatsContainer.removeAllViews()
        val cheats = spec?.cheats.orEmpty()
        if (cheats.isEmpty()) {
            cheatsCard.visibility = View.GONE
        } else {
            cheatsCard.visibility = View.VISIBLE
            var cIdx = 0
            while (cIdx < cheats.size) {
                val row = LinearLayout(context).apply {
                    orientation = LinearLayout.HORIZONTAL
                    layoutParams = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT,
                        LinearLayout.LayoutParams.WRAP_CONTENT
                    ).apply {
                        if (cIdx + 2 < cheats.size) bottomMargin = gap
                    }
                }
                row.addView(
                    buildCheatButton(cheats[cIdx], spec!!),
                    LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                        marginEnd = gap
                    }
                )
                if (cIdx + 1 < cheats.size) {
                    row.addView(
                        buildCheatButton(cheats[cIdx + 1], spec),
                        LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                    )
                } else {
                    row.addView(View(context), LinearLayout.LayoutParams(0, 1, 1f))
                }
                cheatsContainer.addView(row)
                cIdx += 2
            }
        }
    }

    private fun buildLockTile(
        item: LockItem,
        checked: Boolean,
        profile: ResolvedModifierProfile
    ): LinearLayout {
        val tile = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            val hp = DualScreenDeckPalette.dp(context, 9f)
            val vp = DualScreenDeckPalette.dp(context, 7f)
            setPadding(hp, vp, hp, vp)
            background = DualScreenDeckPalette.roundedBox(
                context,
                fillColor = if (checked) DualScreenDeckPalette.withAlpha(accentColor, 0x26) else DualScreenDeckPalette.SURFACE_KEY,
                strokeColor = if (checked) accentColor else DualScreenDeckPalette.BORDER_SUBTLE,
                radiusDp = 9f
            )
        }
        val label = TextView(context).apply {
            text = item.label
            setTextColor(DualScreenDeckPalette.TEXT_PRIMARY)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 11.5f)
            maxLines = 2
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                marginEnd = DualScreenDeckPalette.dp(context, 6f)
            }
        }
        val sw = Switch(context).apply {
            isChecked = checked
            isClickable = false
            isFocusable = false
        }
        UiKit.tintSwitch(sw, accentColor)
        tile.addView(label)
        tile.addView(sw)

        tile.setOnClickListener {
            val next = !sw.isChecked
            sw.isChecked = next
            val mask = profile.readMask()
            val updatedMask = if (next) (mask or item.bit) else (mask and item.bit.inv())
            if (!isPreviewMode) {
                profile.writeMask(updatedMask)
            }
            tile.background = DualScreenDeckPalette.roundedBox(
                context,
                fillColor = if (next) DualScreenDeckPalette.withAlpha(accentColor, 0x26) else DualScreenDeckPalette.SURFACE_KEY,
                strokeColor = if (next) accentColor else DualScreenDeckPalette.BORDER_SUBTLE,
                radiusDp = 9f
            )
        }
        return tile
    }

    private fun buildCheatButton(cheat: ModCheatSpec, spec: GenericModifierSpec): TextView {
        val labelText = cheat.label.resolve(isZh, isJa)
        val btn = DualScreenDeckPalette.makePillButton(
            context,
            label = if (cheat.highRisk) "⚠ $labelText" else labelText,
            accent = if (cheat.highRisk) DualScreenDeckPalette.STATUS_WARN else accentColor,
            active = false,
            textSizeDp = 11f,
            padHDp = 8f,
            padVDp = 8f
        )
        btn.setOnClickListener {
            val exec = {
                if (!isPreviewMode && DualScreenSessionBridge.isGameSessionLive()) {
                    try {
                        val payload = if (spec.usesStringActions) {
                            cheat.s35Action.orEmpty()
                        } else {
                            cheat.toJsonString()
                        }
                        if (payload.isNotEmpty()) {
                            GameModifierBridge.nativeApplyLiveAction(payload)
                            Toast.makeText(context, labelText, Toast.LENGTH_SHORT).show()
                            refreshModifierPanel()
                        }
                    } catch (_: Throwable) {
                    }
                } else {
                    Toast.makeText(context, tr("预览模式：$labelText", "プレビュー：$labelText", "Preview: $labelText"), Toast.LENGTH_SHORT).show()
                }
            }
            if (cheat.highRisk) {
                val cheatKey = "${spec.id}:${cheat.s35Action ?: cheat.toJsonString()}:$labelText"
                val now = SystemClock.elapsedRealtime()
                if (armedHighRiskCheatId == cheatKey && now < armedHighRiskUntilMs) {
                    armedHighRiskCheatId = null
                    armedHighRiskUntilMs = 0L
                    btn.text = "⚠ $labelText"
                    DualScreenDeckPalette.stylePill(btn, DualScreenDeckPalette.STATUS_WARN, false)
                    exec()
                } else {
                    armedHighRiskCheatId = cheatKey
                    armedHighRiskUntilMs = now + 4000L
                    btn.text = tr("⚠ 再点确认：$labelText", "⚠ 再タップで実行：$labelText", "⚠ Tap again: $labelText")
                    DualScreenDeckPalette.stylePill(btn, DualScreenDeckPalette.STATUS_DANGER, true)
                    Toast.makeText(
                        context,
                        tr(
                            "高危操作：4 秒内再次点击按钮确认执行（不可直接撤销）",
                            "高リスク操作：4秒以内にもう一度押すと実行します",
                            "High-risk action: tap again within 4s to confirm"
                        ),
                        Toast.LENGTH_SHORT
                    ).show()
                }
            } else {
                exec()
            }
        }
        return btn
    }

    private fun resolveProfile(liveJson: JSONObject): ResolvedModifierProfile? {
        if (isPreviewMode) {
            return ResolvedModifierProfile(
                displayName = tr("示例修改器（Rance / 通用预览）", "サンプル改造（プレビュー）", "Sample Modifier (Preview)"),
                locks = listOf(
                    LockItem(1 shl 0, tr("全员满 HP", "全員HP最大", "Party Full HP")),
                    LockItem(1 shl 1, tr("无限行动点 AP", "AP無限", "Infinite AP")),
                    LockItem(1 shl 2, tr("一击必杀", "一撃必殺", "One-Hit Kill")),
                    LockItem(1 shl 3, tr("无限金钱/资源", "所持金無限", "Infinite Gold")),
                    LockItem(1 shl 4, tr("掉率 100%", "ドロップ100%", "100% Drop Rate")),
                    LockItem(1 shl 5, tr("禁止遇敌", "エンカウント無効", "No Encounters"))
                ),
                readMask = { 0 },
                writeMask = {}
            )
        }

        val xsAct = DualScreenSessionBridge.currentGameActivity() ?: return null
        val isLegacySys3 = xsAct.isLegacySystem3GameCached()
        val isSys35 = !isLegacySys3 && xsAct.isSystem3xGame()

        val rawSpec = GenericModifierRegistry.find(liveJson.optString("game"))
            ?: xsAct.currentGenericModifierGameId()?.let { GenericModifierRegistry.find(it) }
        val genericSpec = when {
            isLegacySys3 -> rawSpec?.takeIf { it.isSystem3 }
            isSys35 -> rawSpec?.takeIf { it.isSystem35 }
            else -> rawSpec
        }
        if (genericSpec != null) {
            return ResolvedModifierProfile(
                displayName = genericSpec.name.resolve(isZh, isJa),
                locks = genericSpec.locks.map { LockItem(it.bit, it.label.resolve(isZh, isJa)) },
                readMask = { GameModifierBridge.getSavedGenericLockMask(context, genericSpec.id) },
                writeMask = { mask ->
                    GameModifierBridge.setSavedGenericLockMask(
                        context,
                        genericSpec.id,
                        mask,
                        isSystem35 = genericSpec.usesStringActions
                    )
                },
                genericSpec = genericSpec
            )
        }

        if (xsAct.isRance10Game()) {
            return ResolvedModifierProfile(
                displayName = tr("兰斯 10 修改器", "ランス10 改造", "Rance 10 Modifier"),
                locks = listOf(
                    LockItem(GameModifierBridge.LOCK_PARTY_MAX_HP, tr("全员满血", "味方HP最大", "Party Max HP")),
                    LockItem(GameModifierBridge.LOCK_INFINITE_AP, tr("无限 AP", "AP無限", "Infinite AP")),
                    LockItem(GameModifierBridge.LOCK_ONE_HIT_KILL, tr("一击必杀", "一撃必殺", "One-Hit Kill")),
                    LockItem(GameModifierBridge.LOCK_ENEMY_ZERO_ATK, tr("敌方 0 攻击", "敵攻撃力0", "Enemy 0 ATK")),
                    LockItem(GameModifierBridge.LOCK_INFINITE_SKILL_USE, tr("技能无限次数", "スキル無限", "Infinite Skills")),
                    LockItem(GameModifierBridge.LOCK_MAX_RESOURCES, tr("资源拉满", "資源最大", "Max Resources")),
                    LockItem(GameModifierBridge.LOCK_TREASURE_100, tr("宝箱 100%", "宝箱100%", "100% Treasure")),
                    LockItem(GameModifierBridge.LOCK_BATTLE_COMBO, tr("满连击", "最大コンボ", "Max Combo"))
                ),
                readMask = { GameModifierBridge.getSavedLockMask(context) },
                writeMask = { GameModifierBridge.setSavedLockMask(context, it) }
            )
        }

        if (xsAct.isDohnaDohnaGame()) {
            return ResolvedModifierProfile(
                displayName = tr("多娜多娜 修改器", "ドーナドーナ 改造", "Dohna Dohna Modifier"),
                locks = listOf(
                    LockItem(GameModifierBridge.LOCK_DD_ALLY_MAX_HP, tr("我方满 HP", "味方HP最大", "Max HP")),
                    LockItem(GameModifierBridge.LOCK_DD_ALLY_MAX_MP, tr("我方满 MP", "味方MP最大", "Max MP")),
                    LockItem(GameModifierBridge.LOCK_DD_ALLY_MAX_VP, tr("我方满 VP", "味方VP最大", "Max VP")),
                    LockItem(GameModifierBridge.LOCK_DD_ONE_HIT_KILL, tr("一击必杀", "一撃必殺", "One-Hit Kill")),
                    LockItem(GameModifierBridge.LOCK_DD_INFINITE_MONEY, tr("无限金钱", "資金無限", "Infinite Money")),
                    LockItem(GameModifierBridge.LOCK_DD_INFINITE_TP, tr("无限 TP", "TP無限", "Infinite TP")),
                    LockItem(GameModifierBridge.LOCK_DD_WORKER_BEST_COND, tr("最佳状态", "絶好調固定", "Best Condition")),
                    LockItem(GameModifierBridge.LOCK_DD_WORK_FREEZE_TIMER, tr("冻结工作计时", "タイマー停止", "Freeze Timer"))
                ),
                readMask = { GameModifierBridge.getSavedDohnaLockMask(context) },
                writeMask = { GameModifierBridge.setSavedDohnaLockMask(context, it) }
            )
        }

        if (xsAct.isEvenicleFamilyGame()) {
            return ResolvedModifierProfile(
                displayName = tr("夏娃年代记 修改器", "イブニクル 改造", "Evenicle Modifier"),
                locks = listOf(
                    LockItem(GameModifierBridge.LOCK_EV_NO_ENCOUNT, tr("不遇敌", "エンカウント無効", "No Encounters")),
                    LockItem(GameModifierBridge.LOCK_EV_ALLY_FULL_HP, tr("我方满血", "味方HP最大", "Party Full HP")),
                    LockItem(GameModifierBridge.LOCK_EV_INF_SKILL_P, tr("无限技能点", "スキルP無限", "Infinite Skill P")),
                    LockItem(GameModifierBridge.LOCK_EV_INF_BP, tr("无限 BP", "BP無限", "Infinite BP")),
                    LockItem(GameModifierBridge.LOCK_EV_ONE_HIT_KILL, tr("一击必杀", "一撃必殺", "One-Hit Kill")),
                    LockItem(GameModifierBridge.LOCK_EV_INFINITE_MONEY, tr("无限金钱", "所持金無限", "Infinite Gold"))
                ),
                readMask = { GameModifierBridge.getSavedEvenicleLockMask(context) },
                writeMask = { GameModifierBridge.setSavedEvenicleLockMask(context, it) }
            )
        }

        if (xsAct.isSengokuRanceGame()) {
            return ResolvedModifierProfile(
                displayName = tr("战国兰斯 修改器", "戦国ランス 改造", "Sengoku Rance Modifier"),
                locks = listOf(
                    LockItem(GameModifierBridge.LOCK_SR_INF_GOLD, tr("无限国库金", "国庫金無限", "Infinite Gold")),
                    LockItem(GameModifierBridge.LOCK_SR_INF_AP, tr("无限行动回", "行動回数無限", "Infinite Actions")),
                    LockItem(GameModifierBridge.LOCK_SR_MAX_SAT, tr("满满意度", "満足度最大", "Max Satisfaction")),
                    LockItem(GameModifierBridge.LOCK_SR_ALLY_FULL_HP, tr("我方满兵力", "兵数最大", "Max Troops")),
                    LockItem(GameModifierBridge.LOCK_SR_ONE_HIT_KILL, tr("敌军秒杀", "敵一撃撃破", "One-Hit Kill")),
                    LockItem(GameModifierBridge.LOCK_SR_UNLIM_ACTION, tr("武将无限行动", "武将無限行動", "Unlimited Turns"))
                ),
                readMask = { GameModifierBridge.getSavedSrLockMask(context) },
                writeMask = { GameModifierBridge.setSavedSrLockMask(context, it) }
            )
        }

        if (xsAct.isRance01Game()) {
            return ResolvedModifierProfile(
                displayName = tr("兰斯 01 修改器", "ランス01 改造", "Rance 01 Modifier"),
                locks = listOf(
                    LockItem(GameModifierBridge.LOCK_R01_FULL_HP, tr("满 HP", "HP最大", "Full HP")),
                    LockItem(GameModifierBridge.LOCK_R01_ONE_HIT_KILL, tr("一击必杀", "一撃必殺", "One-Hit Kill")),
                    LockItem(GameModifierBridge.LOCK_R01_INF_GOLD, tr("无限金钱", "所持金無限", "Infinite Gold")),
                    LockItem(GameModifierBridge.LOCK_R01_DROP_100, tr("100% 掉落", "ドロップ100%", "100% Drop")),
                    LockItem(GameModifierBridge.LOCK_R01_NO_DEBUFF, tr("免疫异常", "状態異常無効", "No Debuffs"))
                ),
                readMask = { GameModifierBridge.getSavedR01LockMask(context) },
                writeMask = { GameModifierBridge.setSavedR01LockMask(context, it) }
            )
        }

        if (xsAct.isRance02Game()) {
            return ResolvedModifierProfile(
                displayName = tr("兰斯 02 修改器", "ランス02 改造", "Rance 02 Modifier"),
                locks = listOf(
                    LockItem(GameModifierBridge.LOCK_R02_ALLY_FULL_HP_SP, tr("满 HP/SP", "HP・SP最大", "Full HP & SP")),
                    LockItem(GameModifierBridge.LOCK_R02_ONE_HIT_KILL, tr("一击必杀", "一撃必殺", "One-Hit Kill")),
                    LockItem(GameModifierBridge.LOCK_R02_INF_GOLD, tr("无限金钱", "所持金無限", "Infinite Gold")),
                    LockItem(GameModifierBridge.LOCK_R02_INF_ITEMS, tr("无限道具", "アイテム無限", "Infinite Items")),
                    LockItem(GameModifierBridge.LOCK_R02_NO_ENCOUNT, tr("不遇敌", "エンカウント無効", "No Encounters"))
                ),
                readMask = { GameModifierBridge.getSavedR02LockMask(context) },
                writeMask = { GameModifierBridge.setSavedR02LockMask(context, it) }
            )
        }

        if (xsAct.isRance03Game()) {
            return ResolvedModifierProfile(
                displayName = tr("兰斯 03 修改器", "ランス03 改造", "Rance 03 Modifier"),
                locks = listOf(
                    LockItem(GameModifierBridge.LOCK_R03_HP, tr("全员满 HP", "全員HP最大", "Full HP")),
                    LockItem(GameModifierBridge.LOCK_R03_NO_CD, tr("技能无冷却", "CDなし", "No Cooldown")),
                    LockItem(GameModifierBridge.LOCK_R03_INF_ITEMS, tr("无限道具", "アイテム無限", "Infinite Items")),
                    LockItem(GameModifierBridge.LOCK_R03_DROP_100, tr("100% 掉落", "ドロップ100%", "100% Drop")),
                    LockItem(GameModifierBridge.LOCK_R03_ONE_HIT_KILL, tr("一击必杀", "一撃必殺", "One-Hit Kill"))
                ),
                readMask = { GameModifierBridge.getSavedR03LockMask(context) },
                writeMask = { GameModifierBridge.setSavedR03LockMask(context, it) }
            )
        }

        if (xsAct.isRance08Game()) {
            return ResolvedModifierProfile(
                displayName = tr("兰斯 8 修改器", "ランス・クエスト 改造", "Rance Quest Modifier"),
                locks = listOf(
                    LockItem(GameModifierBridge.LOCK_R08_ALLY_FULL_HP, tr("全员满血", "味方HP最大", "Party Full HP")),
                    LockItem(GameModifierBridge.LOCK_R08_ONE_HIT_KILL, tr("一击必杀", "一撃必殺", "One-Hit Kill")),
                    LockItem(GameModifierBridge.LOCK_R08_INF_SKILLS, tr("无限技能", "スキル無限", "Infinite Skills")),
                    LockItem(GameModifierBridge.LOCK_R08_MAGNUM_MAX, tr("满 Magnum", "マグナム最大", "Max Magnum")),
                    LockItem(GameModifierBridge.LOCK_R08_INF_GOLD, tr("无限金钱", "所持金無限", "Infinite Gold")),
                    LockItem(GameModifierBridge.LOCK_R08_NO_ENCOUNT, tr("不遇敌", "エンカウント無効", "No Encounters"))
                ),
                readMask = { GameModifierBridge.getSavedR08LockMask(context) },
                writeMask = { GameModifierBridge.setSavedR08LockMask(context, it) }
            )
        }

        if (xsAct.isRance09Game()) {
            return ResolvedModifierProfile(
                displayName = tr("兰斯 9 修改器", "ランス09 改造", "Rance 09 Modifier"),
                locks = listOf(
                    LockItem(GameModifierBridge.LOCK_R09_ALLY_GOD, tr("我方无敌", "味方無敵", "God Mode")),
                    LockItem(GameModifierBridge.LOCK_R09_ONE_HIT_KILL, tr("一击必杀", "一撃必殺", "One-Hit Kill")),
                    LockItem(GameModifierBridge.LOCK_R09_INF_ACTION, tr("无限行动", "無限行動", "Infinite Actions")),
                    LockItem(GameModifierBridge.LOCK_R09_DROP_100, tr("100% 掉落", "ドロップ100%", "100% Drop")),
                    LockItem(GameModifierBridge.LOCK_R09_INF_RESOURCES, tr("无限资源", "資源無限", "Infinite Resources"))
                ),
                readMask = { GameModifierBridge.getSavedR09LockMask(context) },
                writeMask = { GameModifierBridge.setSavedR09LockMask(context, it) }
            )
        }

        if (xsAct.isEscalayerGame()) {
            return ResolvedModifierProfile(
                displayName = tr("超昂天使 修改器", "超昂天使 改造", "Escalayer Modifier"),
                locks = listOf(
                    LockItem(GameModifierBridge.LOCK_ESC_HP_FULL, tr("满 HP", "HP最大", "Full HP")),
                    LockItem(GameModifierBridge.LOCK_ESC_LIBIDO_MAX, tr("满精力", "リビドー最大", "Max Libido")),
                    LockItem(GameModifierBridge.LOCK_ESC_ONEHIT, tr("一击必杀", "一撃必殺", "One-Hit Kill")),
                    LockItem(GameModifierBridge.LOCK_ESC_LOVE_MAX, tr("满好感", "好感度最大", "Max Affection"))
                ),
                readMask = { GameModifierBridge.getSavedEscLockMask(context) },
                writeMask = { GameModifierBridge.setSavedEscLockMask(context, it) }
            )
        }

        return null
    }
}
