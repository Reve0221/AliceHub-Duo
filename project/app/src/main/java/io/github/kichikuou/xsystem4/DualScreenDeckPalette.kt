package io.github.kichikuou.xsystem4

import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.widget.LinearLayout
import android.widget.TextView

/**
 * 参考 DroidDeck / Steam Deck 的 OLED 暗色掌机控制台配色与基础组件工厂。
 * 针对 Retroid Pocket Duo 4.5 英寸 AMOLED 下屏优化：纯暗底色省电、高对比、触控目标清晰。
 */
internal object DualScreenDeckPalette {
    const val BG_OLED = 0xFF090C12.toInt()
    const val SURFACE_RAIL = 0xFF0E131C.toInt()
    const val SURFACE_TOPBAR = 0xFF0C1018.toInt()
    const val SURFACE_CARD = 0xFF141B26.toInt()
    const val SURFACE_CARD_ELEVATED = 0xFF1A2332.toInt()
    const val SURFACE_KEY = 0xFF1C2535.toInt()
    const val SURFACE_KEY_ALT = 0xFF233046.toInt()
    const val SURFACE_KEY_PRESSED = 0xFF334766.toInt()

    const val BORDER_SUBTLE = 0xFF253247.toInt()
    const val BORDER_STRONG = 0xFF384B68.toInt()

    const val TEXT_PRIMARY = 0xFFF1F5F9.toInt()
    const val TEXT_SECONDARY = 0xFF94A3B8.toInt()
    const val TEXT_MUTED = 0xFF64748B.toInt()

    const val STATUS_GOOD = 0xFF22C55E.toInt()
    const val STATUS_WARN = 0xFFF59E0B.toInt()
    const val STATUS_DANGER = 0xFFEF4444.toInt()
    const val DEFAULT_ACCENT = 0xFF38BDF8.toInt()

    fun resolveAccent(rawColor: Int): Int {
        if (rawColor == 0) return DEFAULT_ACCENT
        val hsv = FloatArray(3)
        Color.colorToHSV(rawColor, hsv)
        // 保证在深黑 OLED 面板上具备充足亮度与清晰度
        if (hsv[2] < 0.68f) hsv[2] = 0.78f
        if (hsv[1] > 0.88f) hsv[1] = 0.80f
        return Color.HSVToColor(0xFF, hsv)
    }

    fun withAlpha(color: Int, alpha: Int): Int =
        (alpha.coerceIn(0, 255) shl 24) or (color and 0x00FFFFFF)

    fun dp(context: Context, value: Float): Int =
        (value * context.resources.displayMetrics.density).toInt()

    fun dpF(context: Context, value: Float): Float =
        value * context.resources.displayMetrics.density

    fun roundedBox(
        context: Context,
        fillColor: Int,
        strokeColor: Int = BORDER_SUBTLE,
        radiusDp: Float = 10f,
        strokeDp: Float = 1f
    ): GradientDrawable = GradientDrawable().apply {
        shape = GradientDrawable.RECTANGLE
        cornerRadius = dpF(context, radiusDp)
        setColor(fillColor)
        if (strokeDp > 0f && strokeColor != Color.TRANSPARENT) {
            setStroke(dp(context, strokeDp).coerceAtLeast(1), strokeColor)
        }
    }

    fun makeCard(context: Context, paddingDp: Float = 10f, radiusDp: Float = 12f): LinearLayout =
        LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            val pad = dp(context, paddingDp)
            setPadding(pad, pad, pad, pad)
            background = roundedBox(context, SURFACE_CARD, BORDER_SUBTLE, radiusDp)
        }

    fun makeSectionHeader(context: Context, title: String, accent: Int): TextView =
        TextView(context).apply {
            text = title
            setTextColor(accent)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 11.5f)
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            letterSpacing = 0.06f
        }

    fun makePillButton(
        context: Context,
        label: String,
        accent: Int,
        active: Boolean = false,
        textSizeDp: Float = 11.5f,
        padHDp: Float = 10f,
        padVDp: Float = 6f
    ): TextView = TextView(context).apply {
        text = label
        gravity = Gravity.CENTER
        setTextSize(TypedValue.COMPLEX_UNIT_DIP, textSizeDp)
        typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
        isSingleLine = true
        setPadding(dp(context, padHDp), dp(context, padVDp), dp(context, padHDp), dp(context, padVDp))
        stylePill(this, accent, active)
    }

    fun stylePill(view: TextView, accent: Int, active: Boolean) {
        val ctx = view.context
        if (active) {
            view.setTextColor(TEXT_PRIMARY)
            view.background = roundedBox(
                ctx,
                fillColor = withAlpha(accent, 0x42),
                strokeColor = accent,
                radiusDp = 8f,
                strokeDp = 1.2f
            )
        } else {
            view.setTextColor(TEXT_SECONDARY)
            view.background = roundedBox(
                ctx,
                fillColor = SURFACE_KEY,
                strokeColor = BORDER_SUBTLE,
                radiusDp = 8f,
                strokeDp = 1f
            )
        }
    }

    fun tr(context: Context, zh: String, ja: String, en: String): String =
        GamepadBridge.tr(context, zh, ja, en)
}
