package io.github.kichikuou.xsystem4

import android.app.Activity
import android.content.Context
import android.graphics.Point
import android.hardware.display.DisplayManager
import android.os.Build
import android.view.Display

/**
 * 物理/可用显示器摘要信息，用于双屏探测、设置页展示与单元测试。
 */
data class DisplayDescriptor(
    val displayId: Int,
    val name: String,
    val width: Int,
    val height: Int,
    val refreshRate: Float,
    val flags: Int,
    val state: Int,
    val isValid: Boolean
) {
    val isPresentation: Boolean
        get() = (flags and Display.FLAG_PRESENTATION) != 0

    val isPrivate: Boolean
        get() = (flags and Display.FLAG_PRIVATE) != 0

    val isDefault: Boolean
        get() = displayId == Display.DEFAULT_DISPLAY

    fun shortSummary(): String {
        val hz = if (refreshRate > 1f) "${refreshRate.toInt()}Hz" else ""
        val role = if (isDefault) "Main" else "Sub"
        return "#$displayId ($role) ${width}x${height}${if (hz.isNotEmpty()) " $hz" else ""}"
    }
}

/**
 * 面向 Retroid Pocket Duo / Duo Lite Plus、Retroid Dual Screen Add-on、AYN Thor
 * 及 USB-C 副屏的显示器探测工具。
 */
object DualScreenDisplayDetector {

    private val virtualDisplayKeywords = listOf(
        "virtual",
        "scrcpy",
        "screenrecord",
        "projection",
        "overlay",
        "recorder",
        "miracast_virtual"
    )

    fun getCurrentDisplayId(activity: Activity): Int {
        return try {
            if (Build.VERSION.SDK_INT >= 30) {
                activity.display?.displayId ?: Display.DEFAULT_DISPLAY
            } else {
                @Suppress("DEPRECATION")
                activity.windowManager?.defaultDisplay?.displayId ?: Display.DEFAULT_DISPLAY
            }
        } catch (_: Throwable) {
            Display.DEFAULT_DISPLAY
        }
    }

    fun listDisplays(context: Context): List<DisplayDescriptor> {
        val dm = context.getSystemService(Context.DISPLAY_SERVICE) as? DisplayManager ?: return emptyList()
        val raw = try {
            dm.displays ?: emptyArray()
        } catch (_: Throwable) {
            emptyArray()
        }
        return raw.map { toDescriptor(it) }
    }

    fun findSecondaryDisplay(
        context: Context,
        excludeDisplayId: Int = Display.DEFAULT_DISPLAY
    ): Display? {
        val dm = context.getSystemService(Context.DISPLAY_SERVICE) as? DisplayManager ?: return null
        val allDisplays = try {
            dm.displays ?: emptyArray()
        } catch (_: Throwable) {
            emptyArray()
        }
        if (allDisplays.isEmpty()) return null

        val presentationIds = try {
            dm.getDisplays(DisplayManager.DISPLAY_CATEGORY_PRESENTATION)
                ?.map { it.displayId }
                ?.toSet()
                ?: emptySet()
        } catch (_: Throwable) {
            emptySet()
        }

        val descriptors = allDisplays.map { toDescriptor(it) }
        val chosen = pickBestSecondaryDisplay(
            displays = descriptors,
            excludeDisplayId = excludeDisplayId,
            presentationCategoryIds = presentationIds
        ) ?: return null

        return allDisplays.firstOrNull { it.displayId == chosen.displayId }
    }

    fun findDisplayById(context: Context, displayId: Int): Display? {
        val dm = context.getSystemService(Context.DISPLAY_SERVICE) as? DisplayManager ?: return null
        return try {
            dm.getDisplay(displayId)
        } catch (_: Throwable) {
            null
        }
    }

    /**
     * Android WindowManagerService 禁止在 DEFAULT_DISPLAY (#0) 或未标记 FLAG_PRESENTATION 的屏幕上
     * 创建 Presentation 窗口（会抛出 WindowManager$InvalidDisplayException）。
     * 当游戏切到下屏 (#2)、伴侣控制台需要放到上屏 (#0) 时，必须自动改用独立 Companion Activity。
     */
    fun supportsPresentation(display: Display): Boolean {
        return canHostPresentation(toDescriptor(display))
    }

    fun canHostPresentation(desc: DisplayDescriptor): Boolean {
        return !desc.isDefault && desc.isValid && desc.state != Display.STATE_OFF && desc.isPresentation
    }

    /**
     * 纯函数副屏选择策略（便于单元测试）：
     * 1. 排除当前游戏所在屏幕（支持用户在 RP Duo 上执行 Screen Swap 后自动跟随到空闲屏）
     * 2. 排除无效、关闭、纯私有虚拟录屏等不可交互屏幕
     * 3. 优先选择系统标记为 PRESENTATION 类别的非默认屏幕（覆盖大多数外接副屏与双屏掌机）
     * 4. 其次选择其余有效物理副屏（覆盖 RP Duo 等定制 ROM 上未设置 FLAG_PRESENTATION 的内置 displayId=2 下屏）
     * 5. 若游戏运行在副屏上，则允许选择主屏 (DEFAULT_DISPLAY) 作为伴侣屏幕
     */
    fun pickBestSecondaryDisplay(
        displays: List<DisplayDescriptor>,
        excludeDisplayId: Int,
        presentationCategoryIds: Set<Int> = emptySet()
    ): DisplayDescriptor? {
        val candidates = displays.filter { desc ->
            desc.displayId != excludeDisplayId &&
                desc.isValid &&
                desc.state != Display.STATE_OFF &&
                desc.width > 0 &&
                desc.height > 0 &&
                !isLikelyNonInteractiveVirtual(desc, presentationCategoryIds)
        }
        if (candidates.isEmpty()) return null

        val preferredPresentation = candidates.firstOrNull { desc ->
            !desc.isDefault && (desc.isPresentation || presentationCategoryIds.contains(desc.displayId))
        }
        if (preferredPresentation != null) return preferredPresentation

        val otherNonDefault = candidates.firstOrNull { !it.isDefault }
        if (otherNonDefault != null) return otherNonDefault

        // 当用户把游戏放到了副屏 (excludeDisplayId != 0) 时，允许伴侣面板显示在主屏上
        return candidates.firstOrNull()
    }

    internal fun isLikelyNonInteractiveVirtual(
        desc: DisplayDescriptor,
        presentationCategoryIds: Set<Int>
    ): Boolean {
        val isMarkedPresentation = desc.isPresentation || presentationCategoryIds.contains(desc.displayId)
        if (desc.isPrivate && !isMarkedPresentation) return true
        if (!isMarkedPresentation) {
            val lowerName = desc.name.lowercase(java.util.Locale.ROOT)
            if (virtualDisplayKeywords.any { lowerName.contains(it) }) {
                return true
            }
        }
        return false
    }

    private fun toDescriptor(display: Display): DisplayDescriptor {
        val pt = Point()
        try {
            @Suppress("DEPRECATION")
            display.getRealSize(pt)
        } catch (_: Throwable) {
            try {
                @Suppress("DEPRECATION")
                display.getSize(pt)
            } catch (_: Throwable) {
            }
        }
        val mode = try {
            display.mode
        } catch (_: Throwable) {
            null
        }
        val width = if (pt.x > 0) pt.x else (mode?.physicalWidth ?: 0)
        val height = if (pt.y > 0) pt.y else (mode?.physicalHeight ?: 0)
        val hz = try {
            display.refreshRate
        } catch (_: Throwable) {
            60f
        }
        return DisplayDescriptor(
            displayId = display.displayId,
            name = display.name ?: "Display ${display.displayId}",
            width = width,
            height = height,
            refreshRate = hz,
            flags = display.flags,
            state = display.state,
            isValid = display.isValid
        )
    }
}
