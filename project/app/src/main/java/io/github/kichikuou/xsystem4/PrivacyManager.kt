package io.github.kichikuou.xsystem4

import android.app.Activity
import android.app.Application
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.SystemClock
import android.view.Window
import android.view.WindowManager
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.io.RandomAccessFile
import java.lang.ref.WeakReference
import java.nio.channels.FileLock
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest
import java.security.SecureRandom

internal data class PrivacyState(
    val secure: Boolean = false,
    val enabled: Boolean = false,
    val salt: String = "",
    val hash: String = "",
    val needsUnlock: Boolean = true,
    val failures: Int = 0,
    val cooldownUntil: Long = 0L
) {
    val hasPattern get() = salt.isNotEmpty() && hash.isNotEmpty()
    val lockEnabled get() = enabled && hasPattern
}

/** 所有进程在同一独立锁文件上串行读改写，替换数据文件不会改变锁的 inode。 */
internal class PrivacyStore(val context: Context) {
    private val dir = context.filesDir
    private val file = File(dir, "privacy.json")

    fun read(): PrivacyState = update { it }

    fun update(change: (PrivacyState) -> PrivacyState): PrivacyState = synchronized(monitor) {
        RandomAccessFile(File(dir, "privacy.lock"), "rw").use { guard ->
            guard.channel.lock().use {
                val migrate = Files.notExists(file.toPath())
                val old = if (migrate) migratePreferences() else decode(JSONObject(file.readText()))
                val next = change(old)
                if (migrate || next != old) {
                    write(next)
                    if (migrate) legacy().edit().clear().commit()
                }
                next
            }
        }
    }

    private fun legacy() = context.getSharedPreferences("alicehub_privacy", Context.MODE_PRIVATE)

    private fun migratePreferences(): PrivacyState = legacy().let {
        PrivacyState(
            secure = it.getBoolean("secure_screen", false),
            enabled = it.getBoolean("app_lock_enabled", false),
            salt = it.getString("pattern_salt", null).orEmpty(),
            hash = it.getString("pattern_hash", null).orEmpty()
        )
    }

    private fun decode(json: JSONObject) = PrivacyState(
        secure = json.getBoolean("secure_screen"),
        enabled = json.getBoolean("app_lock_enabled"),
        salt = json.getString("pattern_salt"),
        hash = json.getString("pattern_hash"),
        needsUnlock = json.getBoolean("needs_unlock"),
        failures = json.getInt("failed_attempts"),
        cooldownUntil = json.getLong("cooldown_until")
    )

    private fun write(state: PrivacyState) {
        val json = JSONObject()
            .put("secure_screen", state.secure)
            .put("app_lock_enabled", state.enabled)
            .put("pattern_salt", state.salt)
            .put("pattern_hash", state.hash)
            .put("needs_unlock", state.needsUnlock)
            .put("failed_attempts", state.failures)
            .put("cooldown_until", state.cooldownUntil)
        val tmp = File(dir, "privacy.json.tmp")
        FileOutputStream(tmp).use {
            it.write(json.toString().toByteArray(Charsets.UTF_8))
            it.fd.sync()
        }
        Files.move(tmp.toPath(), file.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
    }

    private companion object {
        val monitor = Any()
    }
}

/**
 * 每个有可见 Activity 的进程持有一把共享锁，进程死亡时由系统自动释放。
 * 首个进程启动和最后一个进程停止时才可取得独占锁。必须在 PrivacyStore.update 内切换。
 */
private class ForegroundLock(dir: File) {
    private val handle = RandomAccessFile(File(dir, "privacy.foreground"), "rw")
    private lateinit var shared: FileLock

    private fun isAlone(): Boolean = handle.channel.tryLock(0, 1, false)?.use { true } ?: false

    fun enter(): Boolean {
        val first = isAlone()
        shared = handle.channel.lock(0, 1, true)
        return first
    }

    fun leave(): Boolean = handle.use {
        shared.release()
        isAlone()
    }

    fun close() = handle.close()
}

/**
 * Persistent preferences and cryptographic helpers for mobile privacy settings:
 * - Secure Screen (FLAG_SECURE: blank Recents preview + block screenshots/screen recording)
 * - 3x3 Pattern App Lock (salted SHA-256 pattern digest)
 */
object PrivacyPreferences {
    const val MIN_PATTERN_LENGTH = 4
    const val MAX_FAILED_ATTEMPTS = 5
    const val COOLDOWN_DURATION_MS = 30_000L

    fun isSecureScreenEnabled(context: Context): Boolean = PrivacyStore(context).read().secure

    fun setSecureScreenEnabled(context: Context, enabled: Boolean) {
        PrivacyStore(context).update { it.copy(secure = enabled) }
        PrivacySessionController.refreshSecureScreenOnLiveActivities(context)
    }

    fun hasPattern(context: Context): Boolean = PrivacyStore(context).read().hasPattern

    fun isAppLockEnabled(context: Context): Boolean = PrivacyStore(context).read().lockEnabled

    fun savePatternAndEnable(context: Context, pattern: List<Int>): Boolean {
        val normalized = normalizePattern(pattern)
        if (normalized.size < MIN_PATTERN_LENGTH) return false
        val salt = generateSaltHex()
        val digest = hashPattern(normalized, salt)
        PrivacyStore(context).update {
            it.copy(enabled = true, salt = salt, hash = digest, needsUnlock = true)
        }
        return true
    }

    fun verifyPattern(context: Context, pattern: List<Int>): Boolean {
        val state = PrivacyStore(context).read()
        if (!state.hasPattern) return false
        val normalized = normalizePattern(pattern)
        if (normalized.size < MIN_PATTERN_LENGTH) return false
        val actual = hashPattern(normalized, state.salt)
        return constantTimeEquals(state.hash, actual)
    }

    fun disableAppLock(context: Context) {
        PrivacyStore(context).update { PrivacyState(secure = it.secure) }
    }

    fun applySecureScreen(activity: Activity) {
        if (activity is AppLockActivity) {
            setWindowSecure(activity.window, true)
        } else {
            setWindowSecure(activity.window, isSecureScreenEnabled(activity))
        }
    }

    fun applySecureScreen(context: Context, window: Window?) {
        setWindowSecure(window, isSecureScreenEnabled(context))
    }

    fun setWindowSecure(window: Window?, secure: Boolean) {
        if (window == null) return
        if (secure) {
            window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        } else {
            window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
        }
    }

    fun formatSummary(context: Context): String {
        val secure = isSecureScreenEnabled(context)
        val lock = isAppLockEnabled(context)
        return when {
            secure && lock -> context.getString(
                R.string.privacy_summary_both,
                context.getString(R.string.privacy_secure_screen_title),
                context.getString(R.string.privacy_app_lock_title)
            )
            secure -> context.getString(R.string.privacy_secure_screen_title)
            lock -> context.getString(R.string.privacy_app_lock_title)
            else -> context.getString(R.string.privacy_status_off)
        }
    }

    /**
     * Returns the intermediate dot index between [from] and [to] on a 3x3 grid (0..8)
     * if they span straight across an unselected middle dot, or null otherwise.
     */
    fun intermediateDot(from: Int, to: Int): Int? {
        if (from !in 0..8 || to !in 0..8 || from == to) return null
        val r1 = from / 3
        val c1 = from % 3
        val r2 = to / 3
        val c2 = to % 3
        val dr = r2 - r1
        val dc = c2 - c1
        if (dr % 2 == 0 && dc % 2 == 0) {
            val midR = (r1 + r2) / 2
            val midC = (c1 + c2) / 2
            val mid = midR * 3 + midC
            if (mid != from && mid != to) return mid
        }
        return null
    }

    fun normalizePattern(dots: List<Int>): List<Int> {
        val out = ArrayList<Int>(dots.size)
        for (dot in dots) {
            if (dot !in 0..8 || out.contains(dot)) continue
            if (out.isNotEmpty()) {
                val mid = intermediateDot(out.last(), dot)
                if (mid != null && !out.contains(mid)) {
                    out.add(mid)
                }
            }
            out.add(dot)
        }
        return out
    }

    internal fun hashPattern(dots: List<Int>, saltHex: String): String {
        val payload = "$saltHex:${dots.joinToString("-")}"
        val md = MessageDigest.getInstance("SHA-256")
        val bytes = md.digest(payload.toByteArray(Charsets.UTF_8))
        return bytesToHex(bytes)
    }

    private fun generateSaltHex(): String {
        val bytes = ByteArray(16)
        SecureRandom().nextBytes(bytes)
        return bytesToHex(bytes)
    }

    private fun bytesToHex(bytes: ByteArray): String {
        val hex = CharArray(bytes.size * 2)
        val digits = "0123456789abcdef"
        for (i in bytes.indices) {
            val v = bytes[i].toInt() and 0xFF
            hex[i * 2] = digits[v ushr 4]
            hex[i * 2 + 1] = digits[v and 0x0F]
        }
        return String(hex)
    }

    private fun constantTimeEquals(a: String, b: String): Boolean {
        if (a.length != b.length) return false
        var diff = 0
        for (i in a.indices) {
            diff = diff or (a[i].code xor b[i].code)
        }
        return diff == 0
    }
}

/**
 * Tracks application foreground/background transitions and live Activity windows
 * to enforce FLAG_SECURE and trigger 3x3 pattern App Lock on cold launch and resume from background.
 */
object PrivacySessionController {
    private val liveActivities = ArrayList<WeakReference<Activity>>()
    private lateinit var store: PrivacyStore
    private var startedCount = 0
    private var foreground: ForegroundLock? = null

    fun install(app: Application) {
        if (::store.isInitialized && store.context === app) return
        clearActivities()
        store = PrivacyStore(app)
        app.registerActivityLifecycleCallbacks(object : Application.ActivityLifecycleCallbacks {
            override fun onActivityCreated(activity: Activity, savedInstanceState: Bundle?) {
                trackActivity(activity)
                PrivacyPreferences.applySecureScreen(activity)
            }

            override fun onActivityStarted(activity: Activity) {
                startedCount++
                if (foreground == null) {
                    store.update { state ->
                        val lock = ForegroundLock(activity.filesDir)
                        val first = lock.enter()
                        foreground = lock
                        if (first && state.lockEnabled) state.copy(needsUnlock = true) else state
                    }
                }
            }

            override fun onActivityResumed(activity: Activity) {
                PrivacyPreferences.applySecureScreen(activity)
                if (shouldLaunchLockScreen(activity)) {
                    val intent = Intent(activity, AppLockActivity::class.java).apply {
                        addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)
                    }
                    activity.startActivity(intent)
                    @Suppress("DEPRECATION")
                    activity.overridePendingTransition(0, 0)
                }
            }

            override fun onActivityPaused(activity: Activity) {}

            override fun onActivityStopped(activity: Activity) {
                startedCount = (startedCount - 1).coerceAtLeast(0)
                if (startedCount == 0 && !activity.isChangingConfigurations) {
                    store.update { state ->
                        val last = foreground?.leave() == true
                        foreground = null
                        if (last && state.lockEnabled) state.copy(needsUnlock = true) else state
                    }
                }
            }

            override fun onActivitySaveInstanceState(activity: Activity, outState: Bundle) {}

            override fun onActivityDestroyed(activity: Activity) {
                untrackActivity(activity)
            }
        })
    }

    fun shouldLaunchLockScreen(activity: Activity): Boolean {
        if (activity is AppLockActivity || activity is System4RenderActivity) return false
        return isLocked(activity)
    }

    fun markUnlocked() {
        store.update { it.copy(needsUnlock = false, failures = 0, cooldownUntil = 0L) }
    }

    fun markLocked() {
        store.update { it.copy(needsUnlock = true) }
    }

    fun isLocked(context: Context): Boolean =
        PrivacyStore(context).read().let { it.lockEnabled && it.needsUnlock }

    fun remainingCooldownSeconds(): Int = remainingSeconds(store.read())

    private fun remainingSeconds(state: PrivacyState): Int {
        val remaining = state.cooldownUntil - SystemClock.elapsedRealtime()
        // 重启后 elapsedRealtime 从零开始，旧时间戳不能产生超长冷却。
        if (remaining !in 1L..PrivacyPreferences.COOLDOWN_DURATION_MS) return 0
        return ((remaining + 999L) / 1000L).toInt()
    }

    fun recordFailedAttempt(): Int {
        val result = store.update { state ->
            when {
                remainingSeconds(state) > 0 -> state
                state.failures + 1 >= PrivacyPreferences.MAX_FAILED_ATTEMPTS -> state.copy(
                    failures = 0,
                    cooldownUntil = SystemClock.elapsedRealtime() + PrivacyPreferences.COOLDOWN_DURATION_MS
                )
                else -> state.copy(failures = state.failures + 1, cooldownUntil = 0L)
            }
        }
        return remainingSeconds(result)
    }

    fun refreshSecureScreenOnLiveActivities(context: Context) {
        val secure = PrivacyPreferences.isSecureScreenEnabled(context)
        val iterator = liveActivities.iterator()
        while (iterator.hasNext()) {
            val act = iterator.next().get()
            if (act == null || act.isDestroyed) {
                iterator.remove()
                continue
            }
            if (act is AppLockActivity) {
                PrivacyPreferences.setWindowSecure(act.window, true)
            } else {
                PrivacyPreferences.setWindowSecure(act.window, secure)
            }
        }
    }

    private fun trackActivity(activity: Activity) {
        liveActivities.removeAll { it.get() == null || it.get() === activity }
        liveActivities.add(WeakReference(activity))
    }

    private fun untrackActivity(activity: Activity) {
        liveActivities.removeAll { it.get() == null || it.get() === activity }
    }

    private fun clearActivities() {
        liveActivities.clear()
        startedCount = 0
        foreground?.close()
        foreground = null
    }

    fun resetForTesting() {
        clearActivities()
        store.update { it.copy(needsUnlock = true, failures = 0, cooldownUntil = 0L) }
    }
}

class AliceHubApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        NativeSyncClient.knownHostsFile = File(filesDir, "sync_known_hosts")
        PrivacySessionController.install(this)
    }
}
