package io.github.kichikuou.xsystem4

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Typeface
import android.os.SystemClock
import android.util.TypedValue
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import android.widget.LinearLayout
import android.widget.TextView
import kotlin.math.abs
import kotlin.math.hypot

/**
 * DroidDeck 风格下屏触控板面板：
 * - 左侧大面积高精度触控区：
 *   * 单指拖动：移动上屏光标（支持相对触控板 / 绝对映射一键切换）
 *   * 单指轻点：鼠标左键单击
 *   * 双击并按住拖动：左键拖拽（适合 RPG 物品栏/滚动条拖拽）
 *   * 双指轻点：鼠标右键单击（ADV 呼出菜单/取消）
 *   * 双指上下滑动：平滑鼠标滚轮（回看对话历史）
 * - 右侧掌机快捷物理键条：左键（支持按住拖拽）、右键、滚轮↑/↓、模式切换、灵敏度调节、光标显示开关。
 */
internal class DualScreenTouchpadView(
    context: Context,
    private val accentColor: Int
) : LinearLayout(context) {

    private var settings: DualScreenSettings = DualScreenConfig.load(context)
    private val padSurface: TouchpadSurfaceView
    private val modeChip: TextView
    private val sensitivityChip: TextView
    private val cursorChip: TextView
    private val statusLabel: TextView
    private val leftBtn: TextView
    private val rightBtn: TextView
    private val ctrlFastBtn: TextView
    private val escBtn: TextView

    init {
        orientation = HORIZONTAL
        val pad = DualScreenDeckPalette.dp(context, 8f)
        setPadding(pad, pad, pad, pad)

        // 左侧：主触控板区域（含底部状态提示条）
        val leftColumn = LinearLayout(context).apply {
            orientation = VERTICAL
            layoutParams = LayoutParams(0, LayoutParams.MATCH_PARENT, 1f).apply {
                marginEnd = DualScreenDeckPalette.dp(context, 8f)
            }
        }

        // 顶部快捷参数芯片栏
        val headerRow = LinearLayout(context).apply {
            orientation = HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = DualScreenDeckPalette.dp(context, 6f)
            }
        }

        modeChip = DualScreenDeckPalette.makePillButton(
            context,
            label = modeLabel(),
            accent = accentColor,
            active = true,
            textSizeDp = 11f,
            padHDp = 9f,
            padVDp = 4f
        ).apply {
            setOnClickListener {
                val nextMode = if (settings.touchpadMode == DualScreenConfig.TOUCHPAD_RELATIVE) {
                    DualScreenConfig.TOUCHPAD_ABSOLUTE
                } else {
                    DualScreenConfig.TOUCHPAD_RELATIVE
                }
                settings = DualScreenConfig.update(context) { it.copy(touchpadMode = nextMode) }
                refreshUi()
                triggerHaptic(this)
            }
        }

        sensitivityChip = DualScreenDeckPalette.makePillButton(
            context,
            label = "${settings.touchpadSensitivityPct}%",
            accent = accentColor,
            active = false,
            textSizeDp = 11f,
            padHDp = 9f,
            padVDp = 4f
        ).apply {
            setOnClickListener {
                // 在常用灵敏度档位间快速循环：80% -> 100% -> 120% -> 150% -> 200%
                val presets = intArrayOf(80, 100, 120, 150, 200)
                val next = presets.firstOrNull { it > settings.touchpadSensitivityPct } ?: presets[0]
                settings = DualScreenConfig.update(context) { it.copy(touchpadSensitivityPct = next) }
                refreshUi()
                triggerHaptic(this)
            }
        }

        cursorChip = DualScreenDeckPalette.makePillButton(
            context,
            label = cursorLabel(),
            accent = accentColor,
            active = DualScreenSessionBridge.cursorVisible,
            textSizeDp = 11f,
            padHDp = 9f,
            padVDp = 4f
        ).apply {
            setOnClickListener {
                DualScreenSessionBridge.setCursorVisible(!DualScreenSessionBridge.cursorVisible)
                refreshUi()
                triggerHaptic(this)
            }
        }

        statusLabel = TextView(context).apply {
            setTextColor(DualScreenDeckPalette.TEXT_MUTED)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 10.5f)
            typeface = Typeface.MONOSPACE
            gravity = Gravity.END or Gravity.CENTER_VERTICAL
            isSingleLine = true
            layoutParams = LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f)
        }

        headerRow.addView(modeChip, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply {
            marginEnd = DualScreenDeckPalette.dp(context, 6f)
        })
        headerRow.addView(sensitivityChip, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply {
            marginEnd = DualScreenDeckPalette.dp(context, 6f)
        })
        headerRow.addView(cursorChip, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply {
            marginEnd = DualScreenDeckPalette.dp(context, 6f)
        })
        headerRow.addView(statusLabel)
        leftColumn.addView(headerRow)

        padSurface = TouchpadSurfaceView(context, accentColor).apply {
            layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, 0, 1f)
        }
        leftColumn.addView(padSurface)
        addView(leftColumn)

        // 右侧：鼠标物理按键、滚轮、Ctrl 加速快进与 Esc 快捷按键区
        val rightColumn = LinearLayout(context).apply {
            orientation = VERTICAL
            layoutParams = LayoutParams(DualScreenDeckPalette.dp(context, 118f), LayoutParams.MATCH_PARENT)
        }

        leftBtn = buildMouseActionButton(
            DualScreenDeckPalette.tr(context, "左键  LMB", "左クリック", "Left  LMB"),
            MotionEvent.BUTTON_PRIMARY,
            weight = 1.35f
        )
        rightBtn = buildMouseActionButton(
            DualScreenDeckPalette.tr(context, "右键  RMB", "右クリック", "Right  RMB"),
            MotionEvent.BUTTON_SECONDARY,
            weight = 1.10f
        )

        val wheelRow = LinearLayout(context).apply {
            orientation = HORIZONTAL
        }
        val wheelUpBtn = buildWheelButton(
            DualScreenDeckPalette.tr(context, "滚轮↑", "上↑", "Whl↑"),
            delta = 1.0f
        )
        val wheelDownBtn = buildWheelButton(
            DualScreenDeckPalette.tr(context, "滚轮↓", "下↓", "Whl↓"),
            delta = -1.0f
        )
        val subGap = DualScreenDeckPalette.dp(context, 5f)
        wheelRow.addView(wheelUpBtn, LayoutParams(0, LayoutParams.MATCH_PARENT, 1f).apply { marginEnd = subGap })
        wheelRow.addView(wheelDownBtn, LayoutParams(0, LayoutParams.MATCH_PARENT, 1f))

        val shortcutRow = LinearLayout(context).apply {
            orientation = HORIZONTAL
        }
        ctrlFastBtn = TextView(context).apply {
            text = DualScreenDeckPalette.tr(context, "Ctrl\n加速", "Ctrl\n早送り", "Ctrl\nSkip")
            gravity = Gravity.CENTER
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 11f)
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            setOnClickListener {
                triggerHaptic(it)
                DualScreenSessionBridge.toggleCtrlSkip()
                refreshCtrlFastStyle()
            }
        }
        escBtn = buildHoldKeyButton(
            label = "Esc",
            keyCode = KeyEvent.KEYCODE_ESCAPE
        )
        shortcutRow.addView(ctrlFastBtn, LayoutParams(0, LayoutParams.MATCH_PARENT, 1f).apply { marginEnd = subGap })
        shortcutRow.addView(escBtn, LayoutParams(0, LayoutParams.MATCH_PARENT, 1f))

        val gap = DualScreenDeckPalette.dp(context, 6f)
        rightColumn.addView(leftBtn, LayoutParams(LayoutParams.MATCH_PARENT, 0, 1.35f).apply { bottomMargin = gap })
        rightColumn.addView(rightBtn, LayoutParams(LayoutParams.MATCH_PARENT, 0, 1.10f).apply { bottomMargin = gap })
        rightColumn.addView(wheelRow, LayoutParams(LayoutParams.MATCH_PARENT, 0, 0.80f).apply { bottomMargin = gap })
        rightColumn.addView(shortcutRow, LayoutParams(LayoutParams.MATCH_PARENT, 0, 0.95f))
        addView(rightColumn)

        refreshUi()
    }

    private fun buildHoldKeyButton(label: String, keyCode: Int): TextView {
        val btn = TextView(context).apply {
            text = label
            gravity = Gravity.CENTER
            setTextColor(DualScreenDeckPalette.TEXT_PRIMARY)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 12f)
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            background = DualScreenDeckPalette.roundedBox(
                context,
                DualScreenDeckPalette.SURFACE_KEY_ALT,
                DualScreenDeckPalette.BORDER_STRONG,
                radiusDp = 10f
            )
        }
        btn.setOnTouchListener { v, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    v.background = DualScreenDeckPalette.roundedBox(
                        context,
                        DualScreenDeckPalette.withAlpha(accentColor, 0x52),
                        accentColor,
                        radiusDp = 10f,
                        strokeDp = 1.4f
                    )
                    triggerHaptic(v)
                    DualScreenSessionBridge.sendKey(keyCode, true)
                    true
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    v.background = DualScreenDeckPalette.roundedBox(
                        context,
                        DualScreenDeckPalette.SURFACE_KEY_ALT,
                        DualScreenDeckPalette.BORDER_STRONG,
                        radiusDp = 10f
                    )
                    DualScreenSessionBridge.sendKey(keyCode, false)
                    true
                }
                else -> true
            }
        }
        return btn
    }

    private fun refreshCtrlFastStyle() {
        val active = DualScreenSessionBridge.isCtrlSkipLatched()
        ctrlFastBtn.setTextColor(
            if (active) DualScreenDeckPalette.TEXT_PRIMARY else DualScreenDeckPalette.TEXT_SECONDARY
        )
        ctrlFastBtn.background = if (active) {
            DualScreenDeckPalette.roundedBox(
                context,
                DualScreenDeckPalette.withAlpha(accentColor, 0x50),
                accentColor,
                radiusDp = 10f,
                strokeDp = 1.5f
            )
        } else {
            DualScreenDeckPalette.roundedBox(
                context,
                DualScreenDeckPalette.SURFACE_KEY_ALT,
                DualScreenDeckPalette.BORDER_SUBTLE,
                radiusDp = 10f
            )
        }
    }

    private fun buildMouseActionButton(label: String, buttonMask: Int, weight: Float): TextView {
        val btn = TextView(context).apply {
            text = label
            gravity = Gravity.CENTER
            setTextColor(DualScreenDeckPalette.TEXT_PRIMARY)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 12f)
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            background = DualScreenDeckPalette.roundedBox(
                context,
                DualScreenDeckPalette.SURFACE_KEY,
                DualScreenDeckPalette.BORDER_SUBTLE,
                radiusDp = 12f
            )
            tag = weight
        }
        btn.setOnTouchListener { v, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    v.background = DualScreenDeckPalette.roundedBox(
                        context,
                        DualScreenDeckPalette.withAlpha(accentColor, 0x4A),
                        accentColor,
                        radiusDp = 12f,
                        strokeDp = 1.4f
                    )
                    triggerHaptic(v)
                    DualScreenSessionBridge.sendMouseButton(buttonMask, true)
                    true
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    v.background = DualScreenDeckPalette.roundedBox(
                        context,
                        DualScreenDeckPalette.SURFACE_KEY,
                        DualScreenDeckPalette.BORDER_SUBTLE,
                        radiusDp = 12f
                    )
                    DualScreenSessionBridge.sendMouseButton(buttonMask, false)
                    true
                }
                else -> true
            }
        }
        return btn
    }

    private fun buildWheelButton(label: String, delta: Float): TextView {
        val btn = TextView(context).apply {
            text = label
            gravity = Gravity.CENTER
            setTextColor(DualScreenDeckPalette.TEXT_SECONDARY)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 11.5f)
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            background = DualScreenDeckPalette.roundedBox(
                context,
                DualScreenDeckPalette.SURFACE_CARD_ELEVATED,
                DualScreenDeckPalette.BORDER_SUBTLE,
                radiusDp = 10f
            )
        }
        btn.setOnTouchListener { v, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    v.background = DualScreenDeckPalette.roundedBox(
                        context,
                        DualScreenDeckPalette.SURFACE_KEY_PRESSED,
                        accentColor,
                        radiusDp = 10f
                    )
                    triggerHaptic(v)
                    DualScreenSessionBridge.sendMouseWheel(delta)
                    true
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    v.background = DualScreenDeckPalette.roundedBox(
                        context,
                        DualScreenDeckPalette.SURFACE_CARD_ELEVATED,
                        DualScreenDeckPalette.BORDER_SUBTLE,
                        radiusDp = 10f
                    )
                    true
                }
                else -> true
            }
        }
        return btn
    }

    private fun modeLabel(): String = if (settings.touchpadMode == DualScreenConfig.TOUCHPAD_ABSOLUTE) {
        DualScreenDeckPalette.tr(context, "绝对映射", "絶対座標", "Absolute")
    } else {
        DualScreenDeckPalette.tr(context, "相对触控板", "相対トラックパッド", "Trackpad")
    }

    private fun cursorLabel(): String = if (DualScreenSessionBridge.cursorVisible) {
        DualScreenDeckPalette.tr(context, "光标:开", "カーソル:ON", "Cursor:ON")
    } else {
        DualScreenDeckPalette.tr(context, "光标:关", "カーソル:OFF", "Cursor:OFF")
    }

    private fun triggerHaptic(view: View) {
        if (!settings.hapticFeedback) return
        try {
            view.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP)
        } catch (_: Throwable) {
        }
    }

    fun refreshUi() {
        settings = DualScreenConfig.load(context)
        modeChip.text = modeLabel()
        DualScreenDeckPalette.stylePill(modeChip, accentColor, true)
        sensitivityChip.text = DualScreenDeckPalette.tr(
            context,
            "灵敏度 ${settings.touchpadSensitivityPct}%",
            "感度 ${settings.touchpadSensitivityPct}%",
            "Sens ${settings.touchpadSensitivityPct}%"
        )
        sensitivityChip.visibility =
            if (settings.touchpadMode == DualScreenConfig.TOUCHPAD_RELATIVE) View.VISIBLE else View.GONE
        cursorChip.text = cursorLabel()
        DualScreenDeckPalette.stylePill(cursorChip, accentColor, DualScreenSessionBridge.cursorVisible)
        refreshCtrlFastStyle()
        updateCoordsLabel()
        padSurface.invalidate()
    }

    private fun updateCoordsLabel() {
        val xPct = (DualScreenSessionBridge.cursorNormX * 100f).toInt()
        val yPct = (DualScreenSessionBridge.cursorNormY * 100f).toInt()
        statusLabel.text = "X:$xPct%  Y:$yPct%"
    }

    private inner class TouchpadSurfaceView(
        context: Context,
        private val accent: Int
    ) : View(context) {

        private val density = context.resources.displayMetrics.density
        private val tapSlopPx = 12f * density
        private val scrollStepPx = 22f * density

        private val bgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = DualScreenDeckPalette.SURFACE_CARD
            style = Paint.Style.FILL
        }
        private val borderPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = DualScreenDeckPalette.BORDER_SUBTLE
            style = Paint.Style.STROKE
            strokeWidth = maxOf(1f, density)
        }
        private val dotPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = 0x2694A3B8
            style = Paint.Style.FILL
        }
        private val cursorPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = DualScreenDeckPalette.withAlpha(accent, 0xCC)
            style = Paint.Style.STROKE
            strokeWidth = 1.6f * density
        }
        private val touchHaloPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = DualScreenDeckPalette.withAlpha(accent, 0x3A)
            style = Paint.Style.FILL
        }
        private val hintPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = 0x6694A3B8
            textSize = 11f * density
            textAlign = Paint.Align.CENTER
        }

        private var activePointerId = MotionEvent.INVALID_POINTER_ID
        private var downX = 0f
        private var downY = 0f
        private var lastX = 0f
        private var lastY = 0f
        private var downTimeMs = 0L
        private var movedBeyondSlop = false
        private var maxPointerCount = 0
        private var twoFingerLastY = 0f
        private var twoFingerScrollAccum = 0f
        private var twoFingerScrolled = false

        // 双击按住拖拽状态
        private var lastSingleTapUpMs = 0L
        private var draggingLeftButton = false

        private var touchVisualX = -1f
        private var touchVisualY = -1f

        override fun onDraw(canvas: Canvas) {
            super.onDraw(canvas)
            val r = 14f * density
            canvas.drawRoundRect(0f, 0f, width.toFloat(), height.toFloat(), r, r, bgPaint)
            canvas.drawRoundRect(0.5f, 0.5f, width - 0.5f, height - 0.5f, r, r, borderPaint)

            // 精致点阵纹理
            val spacing = 22f * density
            var y = spacing
            while (y < height - spacing * 0.5f) {
                var x = spacing
                while (x < width - spacing * 0.5f) {
                    canvas.drawCircle(x, y, 1.15f * density, dotPaint)
                    x += spacing
                }
                y += spacing
            }

            // 实时虚拟光标映射位置微标
            val cx = DualScreenSessionBridge.cursorNormX * width
            val cy = DualScreenSessionBridge.cursorNormY * height
            val cross = 7f * density
            canvas.drawCircle(cx, cy, 4.5f * density, cursorPaint)
            canvas.drawLine(cx - cross, cy, cx + cross, cy, cursorPaint)
            canvas.drawLine(cx, cy - cross, cx, cy + cross, cursorPaint)

            if (touchVisualX >= 0f && touchVisualY >= 0f) {
                val haloR = if (draggingLeftButton) 34f * density else 24f * density
                canvas.drawCircle(touchVisualX, touchVisualY, haloR, touchHaloPaint)
            }

            val hint = DualScreenDeckPalette.tr(
                context,
                "单指移动/轻点左键 · 双击拖动 · 双指轻点右键/滑动滚轮",
                "1本指:移動/左クリック · ダブルタップドラッグ · 2本指:右/ホイール",
                "1-Finger: Move/LMB · Double-tap Drag · 2-Finger: RMB / Scroll"
            )
            canvas.drawText(hint, width * 0.5f, height - 10f * density, hintPaint)
        }

        override fun onTouchEvent(event: MotionEvent): Boolean {
            val w = width.coerceAtLeast(1).toFloat()
            val h = height.coerceAtLeast(1).toFloat()
            val action = event.actionMasked

            when (action) {
                MotionEvent.ACTION_DOWN -> {
                    activePointerId = event.getPointerId(0)
                    downX = event.x
                    downY = event.y
                    lastX = downX
                    lastY = downY
                    touchVisualX = downX
                    touchVisualY = downY
                    downTimeMs = SystemClock.uptimeMillis()
                    movedBeyondSlop = false
                    maxPointerCount = 1
                    twoFingerScrolled = false
                    twoFingerScrollAccum = 0f

                    if (settings.touchpadMode == DualScreenConfig.TOUCHPAD_ABSOLUTE) {
                        DualScreenSessionBridge.moveCursorAbsolute(downX / w, downY / h)
                    }

                    // 双击快速按住：进入左键拖拽模式
                    if (downTimeMs - lastSingleTapUpMs <= 240L) {
                        draggingLeftButton = true
                        DualScreenSessionBridge.sendMouseButton(MotionEvent.BUTTON_PRIMARY, true)
                        triggerHaptic(this)
                    }
                    updateCoordsLabel()
                    invalidate()
                }

                MotionEvent.ACTION_POINTER_DOWN -> {
                    maxPointerCount = maxOf(maxPointerCount, event.pointerCount)
                    if (draggingLeftButton) {
                        draggingLeftButton = false
                        DualScreenSessionBridge.sendMouseButton(MotionEvent.BUTTON_PRIMARY, false)
                    }
                    if (event.pointerCount == 2) {
                        twoFingerLastY = (event.getY(0) + event.getY(1)) * 0.5f
                        twoFingerScrollAccum = 0f
                    }
                }

                MotionEvent.ACTION_MOVE -> {
                    if (event.pointerCount >= 2) {
                        val avgY = (event.getY(0) + event.getY(1)) * 0.5f
                        val dy = avgY - twoFingerLastY
                        twoFingerLastY = avgY
                        twoFingerScrollAccum += dy
                        while (abs(twoFingerScrollAccum) >= scrollStepPx) {
                            val step = if (twoFingerScrollAccum > 0f) 1f else -1f
                            DualScreenSessionBridge.sendMouseWheel(step)
                            twoFingerScrollAccum -= step * scrollStepPx
                            twoFingerScrolled = true
                        }
                        touchVisualX = (event.getX(0) + event.getX(1)) * 0.5f
                        touchVisualY = avgY
                        invalidate()
                        return true
                    }

                    val idx = event.findPointerIndex(activePointerId)
                    if (idx >= 0) {
                        val x = event.getX(idx)
                        val y = event.getY(idx)
                        val totalDist = hypot((x - downX).toDouble(), (y - downY).toDouble()).toFloat()
                        if (totalDist > tapSlopPx) {
                            movedBeyondSlop = true
                        }
                        if (settings.touchpadMode == DualScreenConfig.TOUCHPAD_ABSOLUTE) {
                            DualScreenSessionBridge.moveCursorAbsolute(x / w, y / h)
                        } else {
                            val dxNorm = (x - lastX) / w
                            val dyNorm = (y - lastY) / h
                            if (dxNorm != 0f || dyNorm != 0f) {
                                DualScreenSessionBridge.moveCursorRelative(
                                    dxNorm,
                                    dyNorm,
                                    settings.touchpadSensitivityPct
                                )
                            }
                        }
                        lastX = x
                        lastY = y
                        touchVisualX = x
                        touchVisualY = y
                        updateCoordsLabel()
                        invalidate()
                    }
                }

                MotionEvent.ACTION_POINTER_UP -> {
                    val upIdx = event.actionIndex
                    val upId = event.getPointerId(upIdx)
                    if (upId == activePointerId) {
                        val nextIdx = if (upIdx == 0) 1 else 0
                        if (nextIdx < event.pointerCount) {
                            activePointerId = event.getPointerId(nextIdx)
                            lastX = event.getX(nextIdx)
                            lastY = event.getY(nextIdx)
                        }
                    }
                }

                MotionEvent.ACTION_UP -> {
                    val elapsed = SystemClock.uptimeMillis() - downTimeMs
                    if (draggingLeftButton) {
                        draggingLeftButton = false
                        DualScreenSessionBridge.sendMouseButton(MotionEvent.BUTTON_PRIMARY, false)
                    } else if (maxPointerCount >= 2 && !twoFingerScrolled && elapsed <= 280L) {
                        // 双指轻点：右键
                        triggerHaptic(this)
                        DualScreenSessionBridge.sendMouseClick(MotionEvent.BUTTON_SECONDARY)
                    } else if (maxPointerCount == 1 && !movedBeyondSlop && elapsed <= 240L) {
                        // 单指轻点：左键
                        triggerHaptic(this)
                        DualScreenSessionBridge.sendMouseClick(MotionEvent.BUTTON_PRIMARY)
                        lastSingleTapUpMs = SystemClock.uptimeMillis()
                    }
                    resetGesture()
                }

                MotionEvent.ACTION_CANCEL -> {
                    if (draggingLeftButton) {
                        draggingLeftButton = false
                        DualScreenSessionBridge.sendMouseButton(MotionEvent.BUTTON_PRIMARY, false)
                    }
                    resetGesture()
                }
            }
            return true
        }

        private fun resetGesture() {
            activePointerId = MotionEvent.INVALID_POINTER_ID
            maxPointerCount = 0
            twoFingerScrolled = false
            twoFingerScrollAccum = 0f
            touchVisualX = -1f
            touchVisualY = -1f
            invalidate()
        }
    }
}
