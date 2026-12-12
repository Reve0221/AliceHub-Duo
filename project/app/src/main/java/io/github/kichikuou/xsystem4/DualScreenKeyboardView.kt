package io.github.kichikuou.xsystem4

import android.content.Context
import android.graphics.Typeface
import android.text.InputType
import android.util.TypedValue
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView

/**
 * DroidDeck 风格下屏紧凑虚拟键盘：
 * - 顶部直传文本输入条（支持中日文输入法输入角色名后直接发送到游戏，不抢占游戏常规手柄焦点）
 * - 支持数字行 <-> F1-F12 功能键一键切换
 * - 支持 Ctrl / Shift / Alt 粘滞锁存高亮
 * - 完整 QWERTY + 方向键 + Esc / Tab / Space / Enter / Backspace / Del / PgUp / PgDn
 */
internal class DualScreenKeyboardView(
    context: Context,
    private val accentColor: Int,
    private val onInputFocusRequested: (Boolean) -> Unit
) : LinearLayout(context) {

    private data class KeyDef(
        val label: String,
        val shiftLabel: String = label,
        val keyCode: Int,
        val weight: Float = 1f,
        val isStickyMod: Boolean = false,
        val isAccent: Boolean = false,
        val customAction: (() -> Unit)? = null
    )

    private var fnLayerActive = false
    private var shiftLatched = false
    private var ctrlLatched = false
    private var altLatched = false

    private val dynamicRowViews = mutableListOf<LinearLayout>()
    private val keyboardContainer: LinearLayout
    private val directInputEdit: EditText

    init {
        orientation = VERTICAL
        val pad = DualScreenDeckPalette.dp(context, 6f)
        setPadding(pad, pad, pad, pad)

        // 顶部栏：文本直传输入框 + 发送 + Fn 切换
        val topBar = LinearLayout(context).apply {
            orientation = HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = DualScreenDeckPalette.dp(context, 5f)
            }
        }

        directInputEdit = EditText(context).apply {
            hint = DualScreenDeckPalette.tr(
                context,
                "点此用系统输入法输入文字（如角色改名）并发送至游戏…",
                "文字入力してゲームへ送信…",
                "Type text (IME) to send to game…"
            )
            setTextColor(DualScreenDeckPalette.TEXT_PRIMARY)
            setHintTextColor(DualScreenDeckPalette.TEXT_MUTED)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 12f)
            isSingleLine = true
            inputType = InputType.TYPE_CLASS_TEXT
            imeOptions = EditorInfo.IME_ACTION_SEND
            val hp = DualScreenDeckPalette.dp(context, 10f)
            val vp = DualScreenDeckPalette.dp(context, 6f)
            setPadding(hp, vp, hp, vp)
            background = DualScreenDeckPalette.roundedBox(
                context,
                DualScreenDeckPalette.SURFACE_CARD,
                DualScreenDeckPalette.BORDER_SUBTLE,
                radiusDp = 8f
            )
            setOnTouchListener { v, event ->
                if (event.actionMasked == MotionEvent.ACTION_DOWN) {
                    onInputFocusRequested(true)
                    v.requestFocus()
                }
                false
            }
            setOnFocusChangeListener { _, hasFocus ->
                if (!hasFocus) {
                    onInputFocusRequested(false)
                }
            }
            setOnEditorActionListener { _, actionId, _ ->
                if (actionId == EditorInfo.IME_ACTION_SEND) {
                    sendDirectInputText()
                    true
                } else {
                    false
                }
            }
        }

        val sendBtn = DualScreenDeckPalette.makePillButton(
            context,
            label = DualScreenDeckPalette.tr(context, "发送", "送信", "Send"),
            accent = accentColor,
            active = true,
            textSizeDp = 11.5f,
            padHDp = 12f,
            padVDp = 6f
        ).apply {
            setOnClickListener {
                triggerHaptic(this)
                sendDirectInputText()
            }
        }

        topBar.addView(directInputEdit, LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f).apply {
            marginEnd = DualScreenDeckPalette.dp(context, 6f)
        })
        topBar.addView(sendBtn, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT))
        addView(topBar)

        keyboardContainer = LinearLayout(context).apply {
            orientation = VERTICAL
            layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, 0, 1f)
        }
        addView(keyboardContainer)

        rebuildKeyboardRows()
    }

    private fun sendDirectInputText() {
        val text = directInputEdit.text?.toString().orEmpty()
        if (text.isNotEmpty()) {
            DualScreenSessionBridge.commitTextToGame(text)
            directInputEdit.setText("")
        }
        clearDirectInputFocus()
    }

    fun clearDirectInputFocus() {
        directInputEdit.clearFocus()
        try {
            val imm = context.getSystemService(Context.INPUT_METHOD_SERVICE) as? InputMethodManager
            imm?.hideSoftInputFromWindow(directInputEdit.windowToken, 0)
        } catch (_: Throwable) {
        }
        onInputFocusRequested(false)
    }

    fun releaseLatchedModifiers() {
        if (shiftLatched) {
            shiftLatched = false
            DualScreenSessionBridge.sendKey(KeyEvent.KEYCODE_SHIFT_LEFT, false)
        }
        if (ctrlLatched) {
            ctrlLatched = false
            DualScreenSessionBridge.sendKey(KeyEvent.KEYCODE_CTRL_LEFT, false)
        }
        if (altLatched) {
            altLatched = false
            DualScreenSessionBridge.sendKey(KeyEvent.KEYCODE_ALT_LEFT, false)
        }
        rebuildKeyboardRows()
    }

    private fun triggerHaptic(view: View) {
        if (!DualScreenConfig.load(context).hapticFeedback) return
        try {
            view.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP)
        } catch (_: Throwable) {
        }
    }

    private fun rebuildKeyboardRows() {
        keyboardContainer.removeAllViews()
        dynamicRowViews.clear()

        val row1 = if (!fnLayerActive) {
            listOf(
                KeyDef("Esc", keyCode = KeyEvent.KEYCODE_ESCAPE, weight = 1.15f, isAccent = true),
                KeyDef("1", "!", KeyEvent.KEYCODE_1),
                KeyDef("2", "@", KeyEvent.KEYCODE_2),
                KeyDef("3", "#", KeyEvent.KEYCODE_3),
                KeyDef("4", "$", KeyEvent.KEYCODE_4),
                KeyDef("5", "%", KeyEvent.KEYCODE_5),
                KeyDef("6", "^", KeyEvent.KEYCODE_6),
                KeyDef("7", "&", KeyEvent.KEYCODE_7),
                KeyDef("8", "*", KeyEvent.KEYCODE_8),
                KeyDef("9", "(", KeyEvent.KEYCODE_9),
                KeyDef("0", ")", KeyEvent.KEYCODE_0),
                KeyDef("⌫", keyCode = KeyEvent.KEYCODE_DEL, weight = 1.35f)
            )
        } else {
            listOf(
                KeyDef("Esc", keyCode = KeyEvent.KEYCODE_ESCAPE, weight = 1.05f, isAccent = true),
                KeyDef("F1", keyCode = KeyEvent.KEYCODE_F1),
                KeyDef("F2", keyCode = KeyEvent.KEYCODE_F2),
                KeyDef("F3", keyCode = KeyEvent.KEYCODE_F3),
                KeyDef("F4", keyCode = KeyEvent.KEYCODE_F4),
                KeyDef("F5", keyCode = KeyEvent.KEYCODE_F5),
                KeyDef("F6", keyCode = KeyEvent.KEYCODE_F6),
                KeyDef("F7", keyCode = KeyEvent.KEYCODE_F7),
                KeyDef("F8", keyCode = KeyEvent.KEYCODE_F8),
                KeyDef("F9", keyCode = KeyEvent.KEYCODE_F9),
                KeyDef("F10", keyCode = KeyEvent.KEYCODE_F10),
                KeyDef("F11", keyCode = KeyEvent.KEYCODE_F11),
                KeyDef("F12", keyCode = KeyEvent.KEYCODE_F12)
            )
        }

        val row2 = listOf(
            KeyDef("Tab", keyCode = KeyEvent.KEYCODE_TAB, weight = 1.15f),
            KeyDef("q", "Q", KeyEvent.KEYCODE_Q),
            KeyDef("w", "W", KeyEvent.KEYCODE_W),
            KeyDef("e", "E", KeyEvent.KEYCODE_E),
            KeyDef("r", "R", KeyEvent.KEYCODE_R),
            KeyDef("t", "T", KeyEvent.KEYCODE_T),
            KeyDef("y", "Y", KeyEvent.KEYCODE_Y),
            KeyDef("u", "U", KeyEvent.KEYCODE_U),
            KeyDef("i", "I", KeyEvent.KEYCODE_I),
            KeyDef("o", "O", KeyEvent.KEYCODE_O),
            KeyDef("p", "P", KeyEvent.KEYCODE_P),
            KeyDef("Del", keyCode = KeyEvent.KEYCODE_FORWARD_DEL, weight = 1.15f)
        )

        val row3 = listOf(
            KeyDef("Fn", keyCode = KeyEvent.KEYCODE_UNKNOWN, weight = 1.25f, customAction = {
                fnLayerActive = !fnLayerActive
                rebuildKeyboardRows()
            }),
            KeyDef("a", "A", KeyEvent.KEYCODE_A),
            KeyDef("s", "S", KeyEvent.KEYCODE_S),
            KeyDef("d", "D", KeyEvent.KEYCODE_D),
            KeyDef("f", "F", KeyEvent.KEYCODE_F),
            KeyDef("g", "G", KeyEvent.KEYCODE_G),
            KeyDef("h", "H", KeyEvent.KEYCODE_H),
            KeyDef("j", "J", KeyEvent.KEYCODE_J),
            KeyDef("k", "K", KeyEvent.KEYCODE_K),
            KeyDef("l", "L", KeyEvent.KEYCODE_L),
            KeyDef("Enter", keyCode = KeyEvent.KEYCODE_ENTER, weight = 1.65f, isAccent = true)
        )

        val row4 = listOf(
            KeyDef("Shift", keyCode = KeyEvent.KEYCODE_SHIFT_LEFT, weight = 1.35f, isStickyMod = true),
            KeyDef("z", "Z", KeyEvent.KEYCODE_Z),
            KeyDef("x", "X", KeyEvent.KEYCODE_X),
            KeyDef("c", "C", KeyEvent.KEYCODE_C),
            KeyDef("v", "V", KeyEvent.KEYCODE_V),
            KeyDef("b", "B", KeyEvent.KEYCODE_B),
            KeyDef("n", "N", KeyEvent.KEYCODE_N),
            KeyDef("m", "M", KeyEvent.KEYCODE_M),
            KeyDef("PgUp", keyCode = KeyEvent.KEYCODE_PAGE_UP, weight = 1.05f),
            KeyDef("↑", keyCode = KeyEvent.KEYCODE_DPAD_UP, weight = 1.05f),
            KeyDef("PgDn", keyCode = KeyEvent.KEYCODE_PAGE_DOWN, weight = 1.05f)
        )

        val row5 = listOf(
            KeyDef("Ctrl", keyCode = KeyEvent.KEYCODE_CTRL_LEFT, weight = 1.3f, isStickyMod = true),
            KeyDef("Alt", keyCode = KeyEvent.KEYCODE_ALT_LEFT, weight = 1.15f, isStickyMod = true),
            KeyDef("Space", keyCode = KeyEvent.KEYCODE_SPACE, weight = 4.1f),
            KeyDef("←", keyCode = KeyEvent.KEYCODE_DPAD_LEFT, weight = 1.1f),
            KeyDef("↓", keyCode = KeyEvent.KEYCODE_DPAD_DOWN, weight = 1.1f),
            KeyDef("→", keyCode = KeyEvent.KEYCODE_DPAD_RIGHT, weight = 1.1f)
        )

        val rows = listOf(row1, row2, row3, row4, row5)
        val rowGap = DualScreenDeckPalette.dp(context, 4f)
        for ((idx, defs) in rows.withIndex()) {
            val rowLayout = LinearLayout(context).apply {
                orientation = HORIZONTAL
                layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, 0, 1f).apply {
                    if (idx < rows.size - 1) bottomMargin = rowGap
                }
            }
            for ((kIdx, def) in defs.withIndex()) {
                val keyView = createKeyButton(def)
                rowLayout.addView(keyView, LayoutParams(0, LayoutParams.MATCH_PARENT, def.weight).apply {
                    if (kIdx < defs.size - 1) marginEnd = rowGap
                })
            }
            dynamicRowViews.add(rowLayout)
            keyboardContainer.addView(rowLayout)
        }
    }

    private fun isKeyLatched(def: KeyDef): Boolean = when (def.keyCode) {
        KeyEvent.KEYCODE_SHIFT_LEFT -> shiftLatched
        KeyEvent.KEYCODE_CTRL_LEFT -> ctrlLatched
        KeyEvent.KEYCODE_ALT_LEFT -> altLatched
        KeyEvent.KEYCODE_UNKNOWN -> fnLayerActive && def.label == "Fn"
        else -> false
    }

    private fun styleKey(view: TextView, def: KeyDef, pressed: Boolean) {
        val latched = isKeyLatched(def)
        val fill = when {
            pressed -> DualScreenDeckPalette.withAlpha(accentColor, 0x62)
            latched -> DualScreenDeckPalette.withAlpha(accentColor, 0x42)
            def.isAccent -> DualScreenDeckPalette.SURFACE_KEY_ALT
            else -> DualScreenDeckPalette.SURFACE_KEY
        }
        val stroke = when {
            pressed || latched -> accentColor
            def.isAccent -> DualScreenDeckPalette.BORDER_STRONG
            else -> DualScreenDeckPalette.BORDER_SUBTLE
        }
        view.setTextColor(
            if (pressed || latched || def.isAccent) DualScreenDeckPalette.TEXT_PRIMARY
            else DualScreenDeckPalette.TEXT_PRIMARY
        )
        view.background = DualScreenDeckPalette.roundedBox(
            context,
            fillColor = fill,
            strokeColor = stroke,
            radiusDp = 7f,
            strokeDp = if (pressed || latched) 1.3f else 1f
        )
    }

    private fun createKeyButton(def: KeyDef): TextView {
        val tv = TextView(context).apply {
            text = if (shiftLatched) def.shiftLabel else def.label
            gravity = Gravity.CENTER
            isSingleLine = true
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, if (def.label.length > 2) 11f else 13f)
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
        }
        styleKey(tv, def, pressed = false)

        if (def.customAction != null) {
            tv.setOnClickListener {
                triggerHaptic(it)
                def.customAction.invoke()
            }
            return tv
        }

        if (def.isStickyMod) {
            tv.setOnClickListener {
                triggerHaptic(it)
                when (def.keyCode) {
                    KeyEvent.KEYCODE_SHIFT_LEFT -> {
                        shiftLatched = !shiftLatched
                        DualScreenSessionBridge.sendKey(KeyEvent.KEYCODE_SHIFT_LEFT, shiftLatched)
                        rebuildKeyboardRows()
                    }
                    KeyEvent.KEYCODE_CTRL_LEFT -> {
                        ctrlLatched = !ctrlLatched
                        DualScreenSessionBridge.sendKey(KeyEvent.KEYCODE_CTRL_LEFT, ctrlLatched)
                        styleKey(tv, def, pressed = false)
                    }
                    KeyEvent.KEYCODE_ALT_LEFT -> {
                        altLatched = !altLatched
                        DualScreenSessionBridge.sendKey(KeyEvent.KEYCODE_ALT_LEFT, altLatched)
                        styleKey(tv, def, pressed = false)
                    }
                }
            }
            return tv
        }

        tv.setOnTouchListener { v, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    styleKey(tv, def, pressed = true)
                    triggerHaptic(v)
                    DualScreenSessionBridge.sendKey(def.keyCode, true)
                    true
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    styleKey(tv, def, pressed = false)
                    DualScreenSessionBridge.sendKey(def.keyCode, false)
                    true
                }
                else -> true
            }
        }
        return tv
    }
}
