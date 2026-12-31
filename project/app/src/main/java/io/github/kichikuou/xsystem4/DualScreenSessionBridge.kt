package io.github.kichikuou.xsystem4

import android.app.ActivityManager
import android.app.ActivityOptions
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.display.DisplayManager
import android.os.BatteryManager
import android.os.Build
import android.os.Debug
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import android.view.Display
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import org.libsdl.app.SDLActivity
import java.io.File
import java.lang.ref.WeakReference
import java.util.Locale
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * 下屏性能监控瞬时快照。
 */
data class DualScreenTelemetrySnapshot(
    val fps: Double,
    val frameMs: Double,
    val usingNativeFps: Boolean,
    val engineLabel: String,
    val gameSpeedPct: Int,
    val nativeHeapMb: Double,
    val jvmHeapMb: Double,
    val sysAvailRamMb: Long,
    val sysTotalRamMb: Long,
    val batteryPct: Int,
    val batteryCharging: Boolean,
    val batteryTempC: Float,
    val batteryCurrentMa: Int?,
    val cpuMaxMhz: Int,
    val cpuAvgMhz: Int,
    val cpuCoresOnline: Int,
    val primaryResolution: String,
    val secondaryDisplaySummary: String,
    val isPreviewMode: Boolean
)

/**
 * 进程内 (:game) 零延迟双屏会话桥接器：
 * - 连接上屏游戏 (XSystem4Activity) 与下屏伴侣控制台 (DualScreenCompanionActivity / DualScreenPresentation)
 * - 统一调度触控板鼠标/滚轮、键盘按键、文本输入、修改器、倍速、AI翻译、截图与硬件性能采样
 */
object DualScreenSessionBridge {
    private const val TAG = "DualScreenBridge"

    private val mainHandler = Handler(Looper.getMainLooper())

    @Volatile
    private var gameActivityRef: WeakReference<XSystem4Activity>? = null

    @Volatile
    private var companionCloser: (() -> Unit)? = null

    @Volatile
    private var companionStateListener: (() -> Unit)? = null

    @Volatile
    private var activeSecondaryDisplayId: Int = Display.INVALID_DISPLAY

    @Volatile
    var userDismissedInCurrentSession: Boolean = false
        private set

    @Volatile
    var cursorNormX: Float = 0.5f
        private set

    @Volatile
    var cursorNormY: Float = 0.5f
        private set

    @Volatile
    var cursorVisible: Boolean = true
        private set

    private val mouseStateLock = Any()
    private var pressedMouseButtonsMask: Int = 0
    private val pendingMouseReleases = mutableMapOf<Int, Runnable>()
    private val keyStateLock = Any()
    private val pendingKeyReleases = mutableMapOf<Int, Runnable>()
    @Volatile
    private var legacyCtrlKeyLatched: Boolean = false

    private val telemetryExecutor = Executors.newSingleThreadExecutor { r ->
        Thread(r, "DualScreenTelemetry").apply { isDaemon = true }
    }
    private val telemetrySampling = AtomicBoolean(false)
    @Volatile
    private var lastHeavySampleElapsedMs: Long = 0L
    @Volatile
    private var cachedAvailRamMb: Long = 0L
    @Volatile
    private var cachedTotalRamMb: Long = 0L
    @Volatile
    private var cachedCpuMaxMhz: Int = 0
    @Volatile
    private var cachedCpuAvgMhz: Int = 0
    @Volatile
    private var cachedCpuCores: Int = Runtime.getRuntime().availableProcessors().coerceAtLeast(1)
    @Volatile
    private var cachedBatteryPct: Int = -1
    @Volatile
    private var cachedBatteryCharging: Boolean = false
    @Volatile
    private var cachedBatteryTempC: Float = 0f
    @Volatile
    private var cachedBatteryCurrentMa: Int? = null

    /**
     * 计算 SDL2 Android_OnMouse 所需的最新按钮位掩码（与 SDL_androidmouse.c 保持严格一致）：
     * - ACTION_DOWN: changes = state & ~last_state
     * - ACTION_UP:   changes = last_state & ~state
     * 返回 Pair(hasStateChange, newMask)。
     */
    fun computeNextMouseButtonMask(currentMask: Int, buttonMask: Int, down: Boolean): Pair<Boolean, Int> {
        val nextMask = if (down) {
            currentMask or buttonMask
        } else {
            currentMask and buttonMask.inv()
        }
        return (nextMask != currentMask) to nextMask
    }

    @Volatile
    var lastGameTitle: String = "AliceHub"
        private set

    @Volatile
    var lastGameKey: String? = null
        private set

    @Volatile
    var lastEngineLabel: String = "Sys4"
        private set

    @Volatile
    var lastAccentColor: Int = DualScreenDeckPalette.DEFAULT_ACCENT
        private set

    @Volatile
    var lastManualUrl: String? = null
        private set

    private var lastFrameCount: Long = -1L
    private var lastFrameSampleNs: Long = 0L
    private var lastMeasuredFps: Double = 0.0
    private var lastMeasuredFrameMs: Double = 0.0
    private var usingNativeFrameCounter: Boolean = false

    fun attachGameActivity(activity: XSystem4Activity) {
        val isNewSession = gameActivityRef?.get() !== activity
        gameActivityRef = WeakReference(activity)
        lastGameTitle = activity.resolveGameDisplayTitle()
        lastGameKey = activity.currentUiScaleGameKey() ?: activity.currentGameRoot()
        lastEngineLabel = activity.currentEngineLabel()
        lastAccentColor = DualScreenDeckPalette.resolveAccent(activity.currentGameAccentColor())
        lastManualUrl = activity.findLocalManualUrl()
        if (isNewSession) {
            userDismissedInCurrentSession = false
            lastFrameCount = -1L
            lastFrameSampleNs = 0L
            lastMeasuredFps = 0.0
            lastMeasuredFrameMs = 0.0
            usingNativeFrameCounter = false
            synchronized(mouseStateLock) {
                pressedMouseButtonsMask = 0
            }
            legacyCtrlKeyLatched = false
        }
        notifyCompanionStateChanged()
    }

    fun detachGameActivity(activity: XSystem4Activity) {
        val current = gameActivityRef?.get()
        if (current == null || current === activity) {
            releaseAllMouseButtons()
            if (legacyCtrlKeyLatched) {
                legacyCtrlKeyLatched = false
                try {
                    SDLActivity.onNativeKeyUp(KeyEvent.KEYCODE_CTRL_LEFT)
                } catch (_: Throwable) {
                }
            }
            gameActivityRef = null
            activeSecondaryDisplayId = Display.INVALID_DISPLAY
            userDismissedInCurrentSession = false
            closeCompanionUi()
        }
    }

    fun currentGameActivity(): XSystem4Activity? {
        val act = gameActivityRef?.get() ?: return null
        return if (act.isFinishing || act.isDestroyed) null else act
    }

    fun isGameSessionLive(): Boolean = currentGameActivity() != null

    fun registerCompanionCloser(displayId: Int, closer: () -> Unit) {
        activeSecondaryDisplayId = displayId
        companionCloser = closer
        currentGameActivity()?.onDualScreenCompanionStateChanged(active = true)
    }

    fun unregisterCompanionCloser(closer: () -> Unit) {
        if (companionCloser === closer) {
            companionCloser = null
            activeSecondaryDisplayId = Display.INVALID_DISPLAY
            releaseAllMouseButtons()
            currentGameActivity()?.updateDualScreenCursor(cursorNormX, cursorNormY, false)
            currentGameActivity()?.onDualScreenCompanionStateChanged(active = false)
        }
    }

    fun setCompanionStateListener(listener: (() -> Unit)?) {
        companionStateListener = listener
    }

    fun notifyCompanionStateChanged() {
        mainHandler.post {
            try {
                companionStateListener?.invoke()
            } catch (_: Throwable) {
            }
        }
    }

    fun closeCompanionUi() {
        val closer = companionCloser
        companionCloser = null
        activeSecondaryDisplayId = Display.INVALID_DISPLAY
        releaseAllMouseButtons()
        currentGameActivity()?.updateDualScreenCursor(cursorNormX, cursorNormY, false)
        if (closer != null) {
            if (Looper.myLooper() == Looper.getMainLooper()) {
                try {
                    closer.invoke()
                } catch (_: Throwable) {
                }
            } else {
                mainHandler.post {
                    try {
                        closer.invoke()
                    } catch (_: Throwable) {
                    }
                }
            }
        }
        currentGameActivity()?.onDualScreenCompanionStateChanged(active = false)
    }

    fun dismissByUser() {
        userDismissedInCurrentSession = true
        closeCompanionUi()
    }

    fun reopenCompanionByUser() {
        userDismissedInCurrentSession = false
        currentGameActivity()?.reopenDualScreenFromUser()
    }

    fun requestQuitGame() {
        releaseAllMouseButtons()
        if (legacyCtrlKeyLatched) {
            legacyCtrlKeyLatched = false
            try {
                SDLActivity.onNativeKeyUp(KeyEvent.KEYCODE_CTRL_LEFT)
            } catch (_: Throwable) {
            }
        }
        userDismissedInCurrentSession = true
        closeCompanionUi()
        currentGameActivity()?.quitGameFromDualScreen()
    }

    fun swapScreens(): Boolean {
        val act = currentGameActivity() ?: return false
        return act.swapScreensFromDualScreen()
    }

    fun currentGameDisplayId(): Int {
        val act = currentGameActivity() ?: return Display.DEFAULT_DISPLAY
        return DualScreenDisplayDetector.getCurrentDisplayId(act)
    }

    fun currentCompanionDisplayId(): Int = activeSecondaryDisplayId

    fun isGameOnSecondaryDisplay(): Boolean = currentGameDisplayId() != Display.DEFAULT_DISPLAY

    fun refreshCompanionBackend() {
        currentGameActivity()?.refreshDualScreenHostFromSettings()
    }

    fun isCompanionActive(): Boolean = companionCloser != null

    // ==================== 触控板鼠标事件注入 ====================

    private fun resolveSurfaceDimensions(): Pair<Float, Float> {
        val act = currentGameActivity() ?: return 1280f to 720f
        val (w, h) = act.currentGameSurfaceSize()
        return w.coerceAtLeast(1).toFloat() to h.coerceAtLeast(1).toFloat()
    }

    fun moveCursorRelative(dxNorm: Float, dyNorm: Float, sensitivityPct: Int) {
        val gain = (DualScreenConfig.clampSensitivity(sensitivityPct) / 100f)
        // 轻微速度加速曲线，保证微调精准、快速横跨屏幕省力
        val mag = kotlin.math.hypot(dxNorm.toDouble(), dyNorm.toDouble()).toFloat()
        val accel = (1.0f + (mag * 6.0f).coerceAtMost(0.95f)) * gain
        cursorNormX = (cursorNormX + dxNorm * accel).coerceIn(0f, 1f)
        cursorNormY = (cursorNormY + dyNorm * accel).coerceIn(0f, 1f)
        dispatchNativeMouseMotion()
    }

    fun moveCursorAbsolute(xNorm: Float, yNorm: Float) {
        cursorNormX = xNorm.coerceIn(0f, 1f)
        cursorNormY = yNorm.coerceIn(0f, 1f)
        dispatchNativeMouseMotion()
    }

    fun setCursorVisible(visible: Boolean) {
        cursorVisible = visible
        currentGameActivity()?.updateDualScreenCursor(cursorNormX, cursorNormY, cursorVisible)
    }

    private fun dispatchNativeMouseMotion() {
        val act = currentGameActivity() ?: return
        val (sw, sh) = resolveSurfaceDimensions()
        val px = cursorNormX * (sw - 1f)
        val py = cursorNormY * (sh - 1f)
        try {
            SDLActivity.onNativeMouse(0, MotionEvent.ACTION_HOVER_MOVE, px, py, false)
        } catch (_: Throwable) {
        }
        act.updateDualScreenCursor(cursorNormX, cursorNormY, cursorVisible)
    }

    fun sendMouseButton(button: Int, down: Boolean) {
        val canceledRunnable = synchronized(mouseStateLock) {
            pendingMouseReleases.remove(button)
        }
        if (canceledRunnable != null) {
            mainHandler.removeCallbacks(canceledRunnable)
        }
        val act = currentGameActivity() ?: return
        val (changed, nextMask) = synchronized(mouseStateLock) {
            val res = computeNextMouseButtonMask(pressedMouseButtonsMask, button, down)
            if (res.first) {
                pressedMouseButtonsMask = res.second
            }
            res
        }
        if (!changed) return

        val (sw, sh) = resolveSurfaceDimensions()
        val px = cursorNormX * (sw - 1f)
        val py = cursorNormY * (sh - 1f)
        val action = if (down) MotionEvent.ACTION_DOWN else MotionEvent.ACTION_UP
        try {
            // SDL2 Android_OnMouse 在 ACTION_DOWN / ACTION_UP 内部会先调用 SDL_SendMouseMotion 再发送按钮状态
            SDLActivity.onNativeMouse(nextMask, action, px, py, false)
        } catch (_: Throwable) {
        }
        act.updateDualScreenCursor(cursorNormX, cursorNormY, cursorVisible)
    }

    fun releaseAllMouseButtons() {
        val pendingList = mutableListOf<Runnable>()
        val prevMask = synchronized(mouseStateLock) {
            pendingList.addAll(pendingMouseReleases.values)
            pendingMouseReleases.clear()
            val old = pressedMouseButtonsMask
            pressedMouseButtonsMask = 0
            old
        }
        for (r in pendingList) {
            mainHandler.removeCallbacks(r)
        }
        if (prevMask == 0 || !isGameSessionLive()) return
        val (sw, sh) = resolveSurfaceDimensions()
        val px = cursorNormX * (sw - 1f)
        val py = cursorNormY * (sh - 1f)
        val bits = intArrayOf(
            MotionEvent.BUTTON_PRIMARY,
            MotionEvent.BUTTON_SECONDARY,
            MotionEvent.BUTTON_TERTIARY
        )
        var runningMask = prevMask
        for (bit in bits) {
            if ((runningMask and bit) != 0) {
                runningMask = runningMask and bit.inv()
                try {
                    SDLActivity.onNativeMouse(runningMask, MotionEvent.ACTION_UP, px, py, false)
                } catch (_: Throwable) {
                }
            }
        }
    }

    fun sendMouseClick(button: Int, holdMs: Long = 60L) {
        sendMouseButton(button, true)
        val releaseRunnable = object : Runnable {
            override fun run() {
                val shouldRelease = synchronized(mouseStateLock) {
                    if (pendingMouseReleases[button] === this) {
                        pendingMouseReleases.remove(button)
                        true
                    } else {
                        false
                    }
                }
                if (shouldRelease) {
                    sendMouseButton(button, false)
                }
            }
        }
        val prev = synchronized(mouseStateLock) {
            pendingMouseReleases.put(button, releaseRunnable)
        }
        if (prev != null) {
            mainHandler.removeCallbacks(prev)
        }
        mainHandler.postDelayed(releaseRunnable, holdMs)
    }

    fun hasPendingMouseReleaseForTest(button: Int): Boolean = synchronized(mouseStateLock) {
        pendingMouseReleases.containsKey(button)
    }

    fun sendMouseWheel(deltaY: Float) {
        if (!isGameSessionLive()) return
        try {
            SDLActivity.onNativeMouse(0, MotionEvent.ACTION_SCROLL, 0f, deltaY, false)
        } catch (_: Throwable) {
        }
    }

    // ==================== 键盘 & 文本注入 ====================

    fun sendKey(keyCode: Int, down: Boolean) {
        val canceled = synchronized(keyStateLock) {
            pendingKeyReleases.remove(keyCode)
        }
        if (canceled != null) {
            mainHandler.removeCallbacks(canceled)
        }
        if (!isGameSessionLive()) return
        try {
            if (down) {
                SDLActivity.onNativeKeyDown(keyCode)
            } else {
                SDLActivity.onNativeKeyUp(keyCode)
            }
        } catch (_: Throwable) {
        }
    }

    fun sendKeyTap(keyCode: Int, holdMs: Long = 36L) {
        sendKey(keyCode, true)
        val releaseRunnable = object : Runnable {
            override fun run() {
                val shouldRelease = synchronized(keyStateLock) {
                    if (pendingKeyReleases[keyCode] === this) {
                        pendingKeyReleases.remove(keyCode)
                        true
                    } else {
                        false
                    }
                }
                if (shouldRelease) {
                    sendKey(keyCode, false)
                }
            }
        }
        val prev = synchronized(keyStateLock) {
            pendingKeyReleases.put(keyCode, releaseRunnable)
        }
        if (prev != null) {
            mainHandler.removeCallbacks(prev)
        }
        mainHandler.postDelayed(releaseRunnable, holdMs)
    }

    fun commitTextToGame(text: String) {
        if (text.isEmpty()) return
        currentGameActivity()?.commitTextFromDualScreen(text)
    }

    // ==================== 手柄输入回传上屏 ====================

    fun forwardGamepadKeyEvent(event: KeyEvent): Boolean {
        val act = currentGameActivity() ?: return false
        return try {
            act.dispatchKeyEvent(event)
        } catch (_: Throwable) {
            false
        }
    }

    fun forwardGamepadMotionEvent(event: MotionEvent): Boolean {
        val act = currentGameActivity() ?: return false
        return try {
            act.dispatchGenericMotionEvent(event)
        } catch (_: Throwable) {
            false
        }
    }

    // ==================== 游戏状态控制代理 ====================

    fun isCtrlSkipLatched(): Boolean {
        val act = currentGameActivity() ?: return legacyCtrlKeyLatched
        return if (act.isLegacySystem3GameCached()) {
            legacyCtrlKeyLatched
        } else {
            act.isCtrlSkipLatchedNow()
        }
    }

    fun toggleCtrlSkip(): Boolean {
        val act = currentGameActivity() ?: return false
        val next = if (act.isLegacySystem3GameCached()) {
            val toggled = !legacyCtrlKeyLatched
            legacyCtrlKeyLatched = toggled
            sendKey(KeyEvent.KEYCODE_CTRL_LEFT, toggled)
            toggled
        } else {
            val toggled = !act.isCtrlSkipLatchedNow()
            act.setCtrlSkipLatched(toggled)
            toggled
        }
        notifyCompanionStateChanged()
        return next
    }

    fun captureScreenshot() {
        currentGameActivity()?.triggerScreenshotFromDualScreen()
    }

    fun isAiTranslateEnabled(): Boolean {
        val act = currentGameActivity() ?: return false
        return act.currentAiTranslateEffectiveConfig().enabled
    }

    fun toggleAiTranslate(): Boolean {
        val act = currentGameActivity() ?: return false
        val updated = act.toggleAiTranslateEnabled()
        notifyCompanionStateChanged()
        return updated.enabled
    }

    fun getGameSpeedPercent(context: Context): Int {
        val key = currentGameActivity()?.currentUiScaleGameKey() ?: lastGameKey
        return GameModifierBridge.getGameSpeedPercent(context, key)
    }

    fun setGameSpeedPercent(context: Context, pct: Int): Int {
        val clamped = GameModifierBridge.clampGameSpeed(pct)
        val act = currentGameActivity()
        val key = act?.currentUiScaleGameKey() ?: lastGameKey
        GameModifierBridge.setGameSpeedPercent(context, key, clamped)
        act?.refreshSpeedBadgeFromDualScreen(clamped)
        notifyCompanionStateChanged()
        return clamped
    }

    fun isLegacySystem3(): Boolean = currentGameActivity()?.isLegacySystem3GameCached() == true

    fun isFloatingButtonVisible(): Boolean = currentGameActivity()?.isFloatingModifierButtonVisible() == true

    fun setFloatingButtonVisible(visible: Boolean) {
        currentGameActivity()?.setFloatingModifierButtonVisible(visible)
        notifyCompanionStateChanged()
    }

    fun openClassicModifierMenu() {
        currentGameActivity()?.openClassicModifierMenuFromDualScreen()
    }

    fun isPerfHudVisible(): Boolean {
        val act = currentGameActivity() ?: return false
        return DeveloperConfig.load(act).showPerfHud
    }

    fun togglePrimaryPerfHud(context: Context): Boolean {
        val current = DeveloperConfig.load(context)
        val nextShow = !current.showPerfHud
        DeveloperConfig.save(context, current.copy(showPerfHud = nextShow))
        currentGameActivity()?.refreshDeveloperHudFromDualScreen()
        notifyCompanionStateChanged()
        return nextShow
    }

    // ==================== 硬件与渲染性能遥测采样 ====================

    fun sampleTelemetryAsync(
        context: Context,
        isPreviewMode: Boolean,
        includeHeavyMetrics: Boolean,
        onResult: (DualScreenTelemetrySnapshot) -> Unit
    ) {
        if (!telemetrySampling.compareAndSet(false, true)) return
        val appCtx = context.applicationContext
        telemetryExecutor.execute {
            try {
                val snap = sampleTelemetry(appCtx, isPreviewMode, includeHeavyMetrics)
                mainHandler.post { onResult(snap) }
            } catch (_: Throwable) {
            } finally {
                telemetrySampling.set(false)
            }
        }
    }

    fun sampleTelemetry(
        context: Context,
        isPreviewMode: Boolean,
        includeHeavyMetrics: Boolean = true
    ): DualScreenTelemetrySnapshot {
        val act = currentGameActivity()
        val nativeCount = if (act != null) DeveloperDebugHud.readNativeRenderedFrameCount() else -1L
        val nowNs = System.nanoTime()
        if (nativeCount >= 0L) {
            if (!usingNativeFrameCounter) {
                usingNativeFrameCounter = true
                lastFrameCount = nativeCount
                lastFrameSampleNs = nowNs
                lastMeasuredFps = 0.0
                lastMeasuredFrameMs = 0.0
            } else {
                val elapsedNs = nowNs - lastFrameSampleNs
                if (elapsedNs >= 250_000_000L) {
                    val delta = (nativeCount - lastFrameCount).coerceAtLeast(0L)
                    lastMeasuredFps = delta * 1_000_000_000.0 / elapsedNs.toDouble()
                    lastMeasuredFrameMs = if (delta > 0L) (elapsedNs / 1_000_000.0) / delta.toDouble() else 0.0
                    lastFrameCount = nativeCount
                    lastFrameSampleNs = nowNs
                }
            }
        } else if (isPreviewMode) {
            // 预览模式给出平滑演示值，便于单屏直观查看折线图
            val phase = (SystemClock.uptimeMillis() % 6000L) / 6000.0 * Math.PI * 2.0
            lastMeasuredFps = 59.4 + kotlin.math.sin(phase) * 0.6
            lastMeasuredFrameMs = 1000.0 / lastMeasuredFps
            usingNativeFrameCounter = false
        }

        val nowMs = SystemClock.elapsedRealtime()
        val shouldRefreshHeavy = (nowMs - lastHeavySampleElapsedMs) >= if (includeHeavyMetrics) 1500L else 3000L
        if (shouldRefreshHeavy) {
            lastHeavySampleElapsedMs = nowMs
            try {
                val intent = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
                if (intent != null) {
                    val level = intent.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
                    val scale = intent.getIntExtra(BatteryManager.EXTRA_SCALE, 100).coerceAtLeast(1)
                    if (level >= 0) cachedBatteryPct = (level * 100) / scale
                    val status = intent.getIntExtra(BatteryManager.EXTRA_STATUS, -1)
                    cachedBatteryCharging = status == BatteryManager.BATTERY_STATUS_CHARGING ||
                        status == BatteryManager.BATTERY_STATUS_FULL
                    val rawTemp = intent.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, 0)
                    if (rawTemp > 0) cachedBatteryTempC = rawTemp / 10f
                }
                val bm = context.getSystemService(Context.BATTERY_SERVICE) as? BatteryManager
                val uA = bm?.getIntProperty(BatteryManager.BATTERY_PROPERTY_CURRENT_NOW) ?: Int.MIN_VALUE
                if (uA != Int.MIN_VALUE && uA != 0) {
                    cachedBatteryCurrentMa = if (kotlin.math.abs(uA) > 10_000) uA / 1000 else uA
                }
            } catch (_: Throwable) {
            }

            if (includeHeavyMetrics) {
                try {
                    val am = context.getSystemService(Context.ACTIVITY_SERVICE) as? ActivityManager
                    if (am != null) {
                        val mi = ActivityManager.MemoryInfo()
                        am.getMemoryInfo(mi)
                        cachedAvailRamMb = mi.availMem / (1024L * 1024L)
                        cachedTotalRamMb = mi.totalMem / (1024L * 1024L)
                    }
                } catch (_: Throwable) {
                }
                val (cpuMax, cpuAvg, cpuCores) = readCpuFrequenciesMhz()
                cachedCpuMaxMhz = cpuMax
                cachedCpuAvgMhz = cpuAvg
                cachedCpuCores = cpuCores
            }
        }

        val nativeMb = if (includeHeavyMetrics) Debug.getNativeHeapAllocatedSize() / (1024.0 * 1024.0) else 0.0
        val rt = Runtime.getRuntime()
        val jvmMb = if (includeHeavyMetrics) (rt.totalMemory() - rt.freeMemory()) / (1024.0 * 1024.0) else 0.0

        val (sw, sh) = resolveSurfaceDimensions()
        val primaryRes = if (act != null) "${sw.toInt()}×${sh.toInt()}" else "Preview"
        val secondaryDesc = if (includeHeavyMetrics) {
            DualScreenDisplayDetector.listDisplays(context)
                .firstOrNull { it.displayId == activeSecondaryDisplayId }
                ?.shortSummary()
                ?: if (isPreviewMode) "Single-Screen Preview" else "Display #$activeSecondaryDisplayId"
        } else {
            "Display #$activeSecondaryDisplayId"
        }

        return DualScreenTelemetrySnapshot(
            fps = lastMeasuredFps,
            frameMs = lastMeasuredFrameMs,
            usingNativeFps = usingNativeFrameCounter,
            engineLabel = act?.currentEngineLabel() ?: lastEngineLabel,
            gameSpeedPct = getGameSpeedPercent(context),
            nativeHeapMb = nativeMb,
            jvmHeapMb = jvmMb,
            sysAvailRamMb = cachedAvailRamMb,
            sysTotalRamMb = cachedTotalRamMb,
            batteryPct = cachedBatteryPct,
            batteryCharging = cachedBatteryCharging,
            batteryTempC = cachedBatteryTempC,
            batteryCurrentMa = cachedBatteryCurrentMa,
            cpuMaxMhz = cachedCpuMaxMhz,
            cpuAvgMhz = cachedCpuAvgMhz,
            cpuCoresOnline = cachedCpuCores,
            primaryResolution = primaryRes,
            secondaryDisplaySummary = secondaryDesc,
            isPreviewMode = isPreviewMode
        )
    }

    private fun readCpuFrequenciesMhz(): Triple<Int, Int, Int> {
        var maxKhz = 0
        var sumKhz = 0L
        var count = 0
        val cores = Runtime.getRuntime().availableProcessors().coerceAtLeast(1)
        for (cpu in 0 until cores) {
            val file = File("/sys/devices/system/cpu/cpu$cpu/cpufreq/scaling_cur_freq")
            if (!file.canRead()) continue
            val khz = try {
                file.readText().trim().toIntOrNull() ?: 0
            } catch (_: Throwable) {
                0
            }
            if (khz > 0) {
                if (khz > maxKhz) maxKhz = khz
                sumKhz += khz
                count++
            }
        }
        return if (count > 0) {
            Triple(maxKhz / 1000, (sumKhz / count / 1000L).toInt(), cores)
        } else {
            Triple(0, 0, cores)
        }
    }
}

/**
 * 挂载于 XSystem4Activity 的双屏生命周期控制器：
 * - 监听 DisplayManager 副屏连接/断开事件（热插拔支持 RP Dual Screen Add-on & RP Duo）
 * - 按配置自动通过 ActivityOptions.setLaunchDisplayId 或 Presentation 在副屏拉起伴侣控制台
 */
internal class DualScreenHostController(private val activity: XSystem4Activity) {
    private val displayManager = activity.getSystemService(Context.DISPLAY_SERVICE) as? DisplayManager
    private val mainHandler = Handler(Looper.getMainLooper())
    private var presentation: DualScreenPresentation? = null
    private var launchedActivityDisplayId: Int = Display.INVALID_DISPLAY
    private var lastActivityLaunchElapsedMs: Long = 0L
    private var registeredListener = false
    private var resumed = false
    private var swapInProgress = false

    private val displayListener = object : DisplayManager.DisplayListener {
        override fun onDisplayAdded(displayId: Int) {
            mainHandler.postDelayed({ syncSecondaryScreen() }, 180L)
        }

        override fun onDisplayRemoved(displayId: Int) {
            mainHandler.post {
                if (presentation?.display?.displayId == displayId || launchedActivityDisplayId == displayId) {
                    dismissSecondaryScreen()
                }
                syncSecondaryScreen()
            }
        }

        override fun onDisplayChanged(displayId: Int) {
            mainHandler.post {
                if (!swapInProgress) {
                    syncSecondaryScreen()
                }
            }
        }
    }

    fun onActivityCreate() {
        DualScreenSessionBridge.attachGameActivity(activity)
        registerDisplayListener()
    }

    fun onActivityResume() {
        resumed = true
        DualScreenSessionBridge.attachGameActivity(activity)
        registerDisplayListener()
        val delayMs = if (swapInProgress) 280L else 160L
        mainHandler.postDelayed({
            swapInProgress = false
            syncSecondaryScreen()
            activity.rebindGameAudioToCurrentDisplay()
        }, delayMs)
    }

    fun onActivityPause() {
        resumed = false
        mainHandler.removeCallbacksAndMessages(null)
        // 当玩家切到多任务或退出桌面时关闭副屏承载（含 Presentation 与非预览伴侣 Activity），避免残留占用副屏
        if (!swapInProgress) {
            dismissSecondaryScreen()
        } else {
            dismissPresentationOnly()
        }
    }

    fun onActivityDestroy() {
        resumed = false
        swapInProgress = false
        mainHandler.removeCallbacksAndMessages(null)
        unregisterDisplayListener()
        dismissSecondaryScreen()
        DualScreenSessionBridge.detachGameActivity(activity)
    }

    fun forceReopenSecondaryScreen() {
        syncSecondaryScreen()
    }

    fun prepareForScreenSwap() {
        swapInProgress = true
        mainHandler.removeCallbacksAndMessages(null)
        dismissSecondaryScreen()
        // 防御超时：若 ROM 静默忽略了 setLaunchDisplayId，1.5 秒后自动解除 swapInProgress 避免伴侣屏永久卡死
        mainHandler.postDelayed({
            if (swapInProgress) {
                swapInProgress = false
                syncSecondaryScreen()
                DualScreenSessionBridge.notifyCompanionStateChanged()
            }
        }, 1500L)
    }

    fun onScreenSwapArrived() {
        swapInProgress = false
        mainHandler.removeCallbacksAndMessages(null)
        activity.rebindGameAudioToCurrentDisplay()
        mainHandler.postDelayed({
            activity.rebindGameAudioToCurrentDisplay()
            syncSecondaryScreen()
            DualScreenSessionBridge.notifyCompanionStateChanged()
        }, 260L)
    }

    fun syncSecondaryScreen() {
        if (!resumed || swapInProgress || activity.isFinishing || activity.isDestroyed) return
        if (DualScreenSessionBridge.userDismissedInCurrentSession) {
            dismissSecondaryScreen()
            return
        }
        val cfg = DualScreenConfig.load(activity)
        if (!cfg.enabled) {
            dismissSecondaryScreen()
            return
        }

        val hostDisplayId = DualScreenDisplayDetector.getCurrentDisplayId(activity)
        val secondary = DualScreenDisplayDetector.findSecondaryDisplay(activity, excludeDisplayId = hostDisplayId)
        if (secondary == null) {
            dismissSecondaryScreen()
            return
        }

        // 当开启「游戏音频绑定主画面」时，在支持 Presentation 的副屏上优先使用 Presentation，
        // 避免副屏创建独立同包名 Activity 导致 RP Duo 双屏音量助手把游戏音频错误划归到副屏音量；
        // 若当前需要把伴侣控制台放到 DEFAULT_DISPLAY (#0，如切屏后游戏在下屏 #2)，
        // Android 禁止在 #0 上使用 Presentation（会抛 InvalidDisplayException），此时自动切到非抢焦点 Companion Activity。
        val canUsePresentation = DualScreenDisplayDetector.supportsPresentation(secondary)
        val wantPresentation = cfg.bindAudioToGameDisplay || cfg.displayMode == DualScreenConfig.MODE_PRESENTATION
        if (wantPresentation && canUsePresentation) {
            closeCompanionActivityIfAny()
            if (!showPresentation(secondary)) {
                launchCompanionActivityWithAudioRebind(secondary)
            }
        } else {
            dismissPresentationOnly()
            if (!launchCompanionActivityWithAudioRebind(secondary) && canUsePresentation) {
                // 若受限 ROM 无法通过 setLaunchDisplayId 启动独立 Activity，自动降级为 Presentation
                showPresentation(secondary)
            }
        }
    }

    private fun launchCompanionActivityWithAudioRebind(secondary: Display): Boolean {
        val ok = launchCompanionActivity(secondary)
        if (ok) {
            // 延迟确保主画面重新保持音频与窗口焦点（即使伴侣面板运行在 #0 上）
            mainHandler.postDelayed({
                activity.rebindGameAudioToCurrentDisplay()
            }, 180L)
            mainHandler.postDelayed({
                activity.rebindGameAudioToCurrentDisplay()
            }, 460L)
        }
        return ok
    }

    private fun launchCompanionActivity(secondary: Display): Boolean {
        val now = SystemClock.elapsedRealtime()
        if (launchedActivityDisplayId == secondary.displayId &&
            (DualScreenSessionBridge.isCompanionActive() || (now - lastActivityLaunchElapsedMs) < 1200L)
        ) {
            return true
        }
        if (launchedActivityDisplayId != Display.INVALID_DISPLAY && launchedActivityDisplayId != secondary.displayId) {
            closeCompanionActivityIfAny()
        }
        return try {
            val intent = Intent(activity, DualScreenCompanionActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_MULTIPLE_TASK)
                putExtra(DualScreenCompanionActivity.EXTRA_TARGET_DISPLAY_ID, secondary.displayId)
                putExtra(DualScreenCompanionActivity.EXTRA_PREVIEW_MODE, false)
            }
            val opts = ActivityOptions.makeBasic()
                .setLaunchDisplayId(secondary.displayId)
                .toBundle()
            activity.startActivity(intent, opts)
            launchedActivityDisplayId = secondary.displayId
            lastActivityLaunchElapsedMs = now
            true
        } catch (t: Throwable) {
            Log.w("DualScreenHost", "setLaunchDisplayId failed on display ${secondary.displayId}", t)
            launchedActivityDisplayId = Display.INVALID_DISPLAY
            false
        }
    }

    private fun showPresentation(secondary: Display): Boolean {
        val current = presentation
        if (current != null && current.isShowing && current.display.displayId == secondary.displayId) {
            return true
        }
        dismissPresentationOnly()
        return try {
            val p = DualScreenPresentation(activity, secondary)
            p.show()
            presentation = p
            true
        } catch (t: Throwable) {
            Log.w("DualScreenHost", "Presentation show failed on display ${secondary.displayId}", t)
            presentation = null
            false
        }
    }

    private fun dismissPresentationOnly() {
        val p = presentation
        presentation = null
        if (p != null) {
            try {
                if (p.isShowing) p.dismiss()
            } catch (_: Throwable) {
            }
        }
    }

    private fun closeCompanionActivityIfAny() {
        if (launchedActivityDisplayId != Display.INVALID_DISPLAY) {
            launchedActivityDisplayId = Display.INVALID_DISPLAY
            lastActivityLaunchElapsedMs = 0L
            DualScreenSessionBridge.closeCompanionUi()
        }
    }

    private fun dismissSecondaryScreen() {
        dismissPresentationOnly()
        closeCompanionActivityIfAny()
    }

    private fun registerDisplayListener() {
        if (registeredListener || displayManager == null) return
        try {
            displayManager.registerDisplayListener(displayListener, mainHandler)
            registeredListener = true
        } catch (_: Throwable) {
        }
    }

    private fun unregisterDisplayListener() {
        if (!registeredListener || displayManager == null) return
        try {
            displayManager.unregisterDisplayListener(displayListener)
        } catch (_: Throwable) {
        }
        registeredListener = false
    }
}
