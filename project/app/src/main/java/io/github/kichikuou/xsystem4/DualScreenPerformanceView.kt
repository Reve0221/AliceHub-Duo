package io.github.kichikuou.xsystem4

import android.content.Context
import android.graphics.Canvas
import android.graphics.DashPathEffect
import android.graphics.Paint
import android.graphics.Path
import android.graphics.Typeface
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.TextView
import java.util.Locale

/**
 * DroidDeck 风格下屏实时性能监控与掌机快捷调校面板：
 * - 实时 FPS & 帧耗时折线图（近 60 个采样点）
 * - 引擎/分辨率、电池/温度/电流、Native/JVM/系统内存、CPU 频率 2x2 遥测卡片
 * - 游戏倍速滑块（0.5x - 5.0x）与快捷档位
 * - 一键开关：上屏悬浮球显隐、上屏 HUD、AI 翻译、Ctrl 快进锁、截图
 */
internal class DualScreenPerformanceView(
    context: Context,
    private val accentColor: Int,
    private val isPreviewMode: Boolean
) : ScrollView(context) {

    private val fpsHeadline: TextView
    private val frameMsLabel: TextView
    private val sparkline: FpsSparklineView

    private val engineValue: TextView
    private val batteryValue: TextView
    private val memoryValue: TextView
    private val cpuValue: TextView

    private val speedValueLabel: TextView
    private val speedSeekBar: SeekBar
    private val speedPresetButtons = mutableListOf<Pair<Int, TextView>>()

    private val btnFloatingToggle: TextView
    private val btnHudToggle: TextView
    private val btnAiToggle: TextView
    private val btnCtrlToggle: TextView
    private val btnScreenshot: TextView

    private var updatingSeekBar = false

    init {
        isFillViewport = true
        overScrollMode = OVER_SCROLL_IF_CONTENT_SCROLLS

        val content = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            val pad = DualScreenDeckPalette.dp(context, 8f)
            setPadding(pad, pad, pad, pad)
        }
        val gap = DualScreenDeckPalette.dp(context, 8f)

        // 1. 顶部实时 FPS 折线图卡片
        val chartCard = DualScreenDeckPalette.makeCard(context, paddingDp = 10f)
        val chartHeader = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        fpsHeadline = TextView(context).apply {
            text = "--.- FPS"
            setTextColor(DualScreenDeckPalette.STATUS_GOOD)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 18f)
            typeface = Typeface.MONOSPACE
            paint.isFakeBoldText = true
        }
        frameMsLabel = TextView(context).apply {
            text = "-- ms"
            setTextColor(DualScreenDeckPalette.TEXT_SECONDARY)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 12f)
            typeface = Typeface.MONOSPACE
            gravity = Gravity.END
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        chartHeader.addView(fpsHeadline)
        chartHeader.addView(frameMsLabel)
        chartCard.addView(chartHeader)

        sparkline = FpsSparklineView(context, accentColor).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                DualScreenDeckPalette.dp(context, 62f)
            ).apply {
                topMargin = DualScreenDeckPalette.dp(context, 6f)
            }
        }
        chartCard.addView(sparkline)
        content.addView(chartCard, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = gap })

        // 2. 2x2 硬件与进程遥测网格
        val gridRow1 = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        val (engineCard, engineTv) = buildMetricTile(
            DualScreenDeckPalette.tr(context, "引擎与显示", "エンジン・表示", "Engine & Display")
        )
        val (batteryCard, batteryTv) = buildMetricTile(
            DualScreenDeckPalette.tr(context, "电池与温控", "バッテリー・温度", "Battery & Thermal")
        )
        engineValue = engineTv
        batteryValue = batteryTv
        gridRow1.addView(engineCard, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
            marginEnd = gap
        })
        gridRow1.addView(batteryCard, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        content.addView(gridRow1, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = gap })

        val gridRow2 = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        val (memCard, memTv) = buildMetricTile(
            DualScreenDeckPalette.tr(context, "内存占用", "メモリ使用量", "Memory")
        )
        val (cpuCard, cpuTv) = buildMetricTile(
            DualScreenDeckPalette.tr(context, "处理器频率", "CPU 周波数", "CPU Clock")
        )
        memoryValue = memTv
        cpuValue = cpuTv
        gridRow2.addView(memCard, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
            marginEnd = gap
        })
        gridRow2.addView(cpuCard, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        content.addView(gridRow2, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = gap })

        // 3. 游戏倍速控制卡片
        val speedCard = DualScreenDeckPalette.makeCard(context, paddingDp = 10f)
        val speedTop = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        speedTop.addView(
            DualScreenDeckPalette.makeSectionHeader(
                context,
                DualScreenDeckPalette.tr(context, "游戏倍速", "ゲーム速度", "GAME SPEED"),
                accentColor
            )
        )
        speedValueLabel = TextView(context).apply {
            setTextColor(DualScreenDeckPalette.TEXT_PRIMARY)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 13f)
            typeface = Typeface.MONOSPACE
            gravity = Gravity.END
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        speedTop.addView(speedValueLabel)
        speedCard.addView(speedTop)

        speedSeekBar = SeekBar(context).apply {
            max = (GameModifierBridge.MAX_GAME_SPEED_PCT - GameModifierBridge.MIN_GAME_SPEED_PCT) / 10
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(seekBar: SeekBar?, progress: Int, fromUser: Boolean) {
                    if (!fromUser || updatingSeekBar) return
                    val pct = GameModifierBridge.MIN_GAME_SPEED_PCT + progress * 10
                    applyGameSpeed(pct)
                }

                override fun onStartTrackingTouch(seekBar: SeekBar?) {}
                override fun onStopTrackingTouch(seekBar: SeekBar?) {}
            })
        }
        speedCard.addView(speedSeekBar, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply {
            topMargin = DualScreenDeckPalette.dp(context, 4f)
            bottomMargin = DualScreenDeckPalette.dp(context, 6f)
        })

        val presetRow = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        val presets = listOf(50 to "0.5x", 100 to "1.0x", 150 to "1.5x", 200 to "2.0x", 300 to "3.0x")
        for ((idx, pair) in presets.withIndex()) {
            val (pct, label) = pair
            val chip = DualScreenDeckPalette.makePillButton(
                context,
                label = label,
                accent = accentColor,
                active = false,
                textSizeDp = 11f,
                padHDp = 6f,
                padVDp = 5f
            ).apply {
                setOnClickListener { applyGameSpeed(pct) }
            }
            speedPresetButtons.add(pct to chip)
            presetRow.addView(chip, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                if (idx < presets.size - 1) marginEnd = DualScreenDeckPalette.dp(context, 5f)
            })
        }
        speedCard.addView(presetRow)
        if (DualScreenSessionBridge.isLegacySystem3()) {
            speedCard.visibility = View.GONE
        }
        content.addView(speedCard, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = gap })

        // 4. 掌机快捷控制开关卡片
        val toggleCard = DualScreenDeckPalette.makeCard(context, paddingDp = 10f)
        toggleCard.addView(
            DualScreenDeckPalette.makeSectionHeader(
                context,
                DualScreenDeckPalette.tr(context, "掌机快捷控制", "クイック操作", "QUICK TOGGLES"),
                accentColor
            )
        )

        val rowA = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                topMargin = DualScreenDeckPalette.dp(context, 8f)
                bottomMargin = DualScreenDeckPalette.dp(context, 6f)
            }
        }
        btnFloatingToggle = DualScreenDeckPalette.makePillButton(
            context, "", accentColor, active = false, textSizeDp = 11.5f, padHDp = 8f, padVDp = 8f
        ).apply {
            setOnClickListener {
                DualScreenSessionBridge.setFloatingButtonVisible(!DualScreenSessionBridge.isFloatingButtonVisible())
                refreshControlStates()
            }
        }
        btnHudToggle = DualScreenDeckPalette.makePillButton(
            context, "", accentColor, active = false, textSizeDp = 11.5f, padHDp = 8f, padVDp = 8f
        ).apply {
            setOnClickListener {
                DualScreenSessionBridge.togglePrimaryPerfHud(context)
                refreshControlStates()
            }
        }
        btnAiToggle = DualScreenDeckPalette.makePillButton(
            context, "", accentColor, active = false, textSizeDp = 11.5f, padHDp = 8f, padVDp = 8f
        ).apply {
            setOnClickListener {
                DualScreenSessionBridge.toggleAiTranslate()
                refreshControlStates()
            }
        }
        rowA.addView(btnFloatingToggle, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
            marginEnd = DualScreenDeckPalette.dp(context, 6f)
        })
        rowA.addView(btnHudToggle, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
            marginEnd = DualScreenDeckPalette.dp(context, 6f)
        })
        rowA.addView(btnAiToggle, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        toggleCard.addView(rowA)

        val rowB = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        btnCtrlToggle = DualScreenDeckPalette.makePillButton(
            context, "", accentColor, active = false, textSizeDp = 11.5f, padHDp = 8f, padVDp = 8f
        ).apply {
            setOnClickListener {
                DualScreenSessionBridge.toggleCtrlSkip()
                refreshControlStates()
            }
        }
        btnScreenshot = DualScreenDeckPalette.makePillButton(
            context,
            DualScreenDeckPalette.tr(context, "截屏保存", "スクショ保存", "Screenshot"),
            accentColor,
            active = false,
            textSizeDp = 11.5f,
            padHDp = 8f,
            padVDp = 8f
        ).apply {
            setOnClickListener {
                DualScreenSessionBridge.captureScreenshot()
            }
        }
        rowB.addView(btnCtrlToggle, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
            marginEnd = DualScreenDeckPalette.dp(context, 6f)
        })
        rowB.addView(btnScreenshot, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        toggleCard.addView(rowB)
        content.addView(toggleCard)

        addView(content)
        refreshControlStates()
    }

    private fun buildMetricTile(title: String): Pair<LinearLayout, TextView> {
        val card = DualScreenDeckPalette.makeCard(context, paddingDp = 9f, radiusDp = 10f)
        val header = TextView(context).apply {
            text = title
            setTextColor(DualScreenDeckPalette.TEXT_MUTED)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 10.5f)
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
        }
        val body = TextView(context).apply {
            text = "--"
            setTextColor(DualScreenDeckPalette.TEXT_PRIMARY)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 11.5f)
            typeface = Typeface.MONOSPACE
            setLineSpacing(DualScreenDeckPalette.dpF(context, 2f), 1.05f)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                topMargin = DualScreenDeckPalette.dp(context, 4f)
            }
        }
        card.addView(header)
        card.addView(body)
        return card to body
    }

    private fun applyGameSpeed(pct: Int) {
        val applied = DualScreenSessionBridge.setGameSpeedPercent(context, pct)
        updateSpeedUi(applied)
    }

    private fun updateSpeedUi(pct: Int) {
        speedValueLabel.text = String.format(Locale.US, "%.1fx (%d%%)", pct / 100.0, pct)
        updatingSeekBar = true
        speedSeekBar.progress = ((pct - GameModifierBridge.MIN_GAME_SPEED_PCT) / 10).coerceIn(0, speedSeekBar.max)
        updatingSeekBar = false
        for ((presetPct, tv) in speedPresetButtons) {
            DualScreenDeckPalette.stylePill(tv, accentColor, presetPct == pct)
        }
    }

    fun refreshControlStates() {
        val floatingVisible = DualScreenSessionBridge.isFloatingButtonVisible()
        btnFloatingToggle.text = DualScreenDeckPalette.tr(
            context,
            if (floatingVisible) "上屏悬浮球:开" else "上屏悬浮球:隐",
            if (floatingVisible) "浮遊ボタン:表示" else "浮遊ボタン:非表示",
            if (floatingVisible) "Float Btn:ON" else "Float Btn:OFF"
        )
        DualScreenDeckPalette.stylePill(btnFloatingToggle, accentColor, floatingVisible)

        val hudOn = DualScreenSessionBridge.isPerfHudVisible()
        btnHudToggle.text = DualScreenDeckPalette.tr(
            context,
            if (hudOn) "上屏HUD:开" else "上屏HUD:关",
            if (hudOn) "上画面HUD:ON" else "上画面HUD:OFF",
            if (hudOn) "Top HUD:ON" else "Top HUD:OFF"
        )
        DualScreenDeckPalette.stylePill(btnHudToggle, accentColor, hudOn)

        val aiOn = DualScreenSessionBridge.isAiTranslateEnabled()
        btnAiToggle.text = DualScreenDeckPalette.tr(
            context,
            if (aiOn) "AI翻译:开" else "AI翻译:关",
            if (aiOn) "AI翻訳:ON" else "AI翻訳:OFF",
            if (aiOn) "AI Trans:ON" else "AI Trans:OFF"
        )
        DualScreenDeckPalette.stylePill(btnAiToggle, accentColor, aiOn)

        val ctrlOn = DualScreenSessionBridge.isCtrlSkipLatched()
        btnCtrlToggle.text = DualScreenDeckPalette.tr(
            context,
            if (ctrlOn) "Ctrl快进:锁" else "Ctrl快进:关",
            if (ctrlOn) "Ctrl早送り:ON" else "Ctrl早送り:OFF",
            if (ctrlOn) "Ctrl Skip:ON" else "Ctrl Skip:OFF"
        )
        DualScreenDeckPalette.stylePill(btnCtrlToggle, accentColor, ctrlOn)

        updateSpeedUi(DualScreenSessionBridge.getGameSpeedPercent(context))
    }

    fun updateTelemetry(snap: DualScreenTelemetrySnapshot) {
        val fpsColor = when {
            snap.fps >= 50.0 -> DualScreenDeckPalette.STATUS_GOOD
            snap.fps >= 30.0 -> DualScreenDeckPalette.STATUS_WARN
            snap.fps > 0.1 -> DualScreenDeckPalette.STATUS_DANGER
            else -> DualScreenDeckPalette.TEXT_SECONDARY
        }
        fpsHeadline.setTextColor(fpsColor)
        fpsHeadline.text = if (snap.fps > 0.05) {
            String.format(Locale.US, "%.1f FPS", snap.fps)
        } else {
            "IDLE"
        }
        frameMsLabel.text = if (snap.frameMs > 0.05) {
            String.format(Locale.US, "%.1f ms/f · %s", snap.frameMs, snap.engineLabel)
        } else {
            snap.engineLabel
        }
        sparkline.pushSample(snap.fps.toFloat())

        engineValue.text = "${snap.engineLabel} · ${snap.primaryResolution}\n${snap.secondaryDisplaySummary}"

        val batStr = if (snap.batteryPct >= 0) "${snap.batteryPct}%" else "--"
        val chgStr = if (snap.batteryCharging) "⚡" else ""
        val tempStr = if (snap.batteryTempC > 0f) String.format(Locale.US, "%.1f°C", snap.batteryTempC) else "--°C"
        val curStr = snap.batteryCurrentMa?.let { "${it}mA" } ?: ""
        batteryValue.text = "$batStr$chgStr  $tempStr\n${if (curStr.isNotEmpty()) curStr else "Thermal OK"}"

        val sysStr = if (snap.sysTotalRamMb > 0L) {
            val usedGb = (snap.sysTotalRamMb - snap.sysAvailRamMb) / 1024.0
            val totalGb = snap.sysTotalRamMb / 1024.0
            String.format(Locale.US, "Sys %.1f/%.1fG", usedGb, totalGb)
        } else {
            "Sys --"
        }
        memoryValue.text = String.format(
            Locale.US,
            "Nat %.0fM · JVM %.0fM\n%s",
            snap.nativeHeapMb,
            snap.jvmHeapMb,
            sysStr
        )

        cpuValue.text = if (snap.cpuMaxMhz > 0) {
            "Max ${snap.cpuMaxMhz} MHz\nAvg ${snap.cpuAvgMhz} MHz (${snap.cpuCoresOnline}C)"
        } else {
            "${snap.cpuCoresOnline} Cores Online\nFreq: restricted"
        }

        if (!isPreviewMode) {
            updateSpeedUi(snap.gameSpeedPct)
        }
    }

    private class FpsSparklineView(
        context: Context,
        private val accent: Int
    ) : View(context) {
        private val maxSamples = 60
        private val samples = FloatArray(maxSamples)
        private var count = 0
        private var head = 0
        private val density = context.resources.displayMetrics.density

        private val gridPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = 0x3364748B
            style = Paint.Style.STROKE
            strokeWidth = maxOf(1f, density * 0.8f)
            pathEffect = DashPathEffect(floatArrayOf(4f * density, 4f * density), 0f)
        }
        private val linePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = accent
            style = Paint.Style.STROKE
            strokeWidth = 2f * density
            strokeJoin = Paint.Join.ROUND
            strokeCap = Paint.Cap.ROUND
        }
        private val fillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = DualScreenDeckPalette.withAlpha(accent, 0x2E)
            style = Paint.Style.FILL
        }
        private val labelPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = 0x8894A3B8.toInt()
            textSize = 9.5f * density
        }
        private val linePath = Path()
        private val fillPath = Path()

        fun pushSample(fps: Float) {
            samples[head] = fps.coerceIn(0f, 120f)
            head = (head + 1) % maxSamples
            if (count < maxSamples) count++
            invalidate()
        }

        override fun onDraw(canvas: Canvas) {
            super.onDraw(canvas)
            val w = width.toFloat()
            val h = height.toFloat()
            if (w <= 4f || h <= 4f) return

            val topPad = 4f * density
            val bottomPad = 4f * density
            val drawH = (h - topPad - bottomPad).coerceAtLeast(1f)
            val maxScale = 65f

            // 60 FPS 与 30 FPS 参考线
            val y60 = topPad + drawH * (1f - 60f / maxScale)
            val y30 = topPad + drawH * (1f - 30f / maxScale)
            canvas.drawLine(0f, y60, w, y60, gridPaint)
            canvas.drawLine(0f, y30, w, y30, gridPaint)
            canvas.drawText("60", 2f * density, y60 + 9f * density, labelPaint)
            canvas.drawText("30", 2f * density, y30 + 9f * density, labelPaint)

            if (count < 2) return

            linePath.reset()
            fillPath.reset()
            val stepX = w / (maxSamples - 1).toFloat()
            val startOffset = maxSamples - count

            for (i in 0 until count) {
                val idx = (head - count + i + maxSamples) % maxSamples
                val v = samples[idx].coerceIn(0f, maxScale)
                val x = (startOffset + i) * stepX
                val y = topPad + drawH * (1f - v / maxScale)
                if (i == 0) {
                    linePath.moveTo(x, y)
                    fillPath.moveTo(x, h - bottomPad)
                    fillPath.lineTo(x, y)
                } else {
                    linePath.lineTo(x, y)
                    fillPath.lineTo(x, y)
                }
            }
            val lastX = (startOffset + count - 1) * stepX
            fillPath.lineTo(lastX, h - bottomPad)
            fillPath.close()

            canvas.drawPath(fillPath, fillPaint)
            canvas.drawPath(linePath, linePaint)
        }
    }
}
