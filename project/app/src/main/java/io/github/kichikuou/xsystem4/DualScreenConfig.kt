package io.github.kichikuou.xsystem4

import android.content.Context
import android.os.Process
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.io.RandomAccessFile
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.util.concurrent.atomic.AtomicLong

/**
 * 攻略书签数据项。
 */
data class DualScreenBookmark(
    val title: String,
    val url: String
) {
    fun toJson(): JSONObject = JSONObject()
        .put("title", title)
        .put("url", url)

    companion object {
        fun fromJson(obj: JSONObject?): DualScreenBookmark? {
            if (obj == null) return null
            val url = obj.optString("url", "").trim()
            if (url.isEmpty()) return null
            val title = obj.optString("title", "").trim().ifEmpty { url }
            return DualScreenBookmark(title = title, url = url)
        }
    }
}

/**
 * 双屏掌机伴侣控制台配置（支持主进程与 :game 进程安全共享）。
 */
data class DualScreenSettings(
    val enabled: Boolean = true,
    val displayMode: String = DualScreenConfig.MODE_PRESENTATION,
    val autoHideFloatingButton: Boolean = true,
    val touchpadMode: String = DualScreenConfig.TOUCHPAD_RELATIVE,
    val touchpadSensitivityPct: Int = DualScreenConfig.DEFAULT_SENSITIVITY_PCT,
    val hapticFeedback: Boolean = true,
    val defaultTab: String = DualScreenConfig.TAB_TOUCHPAD,
    val guideSearchEngine: String = DualScreenConfig.SEARCH_BING,
    val rememberGuideUrlPerGame: Boolean = true,
    val bindAudioToGameDisplay: Boolean = true,
    val preferGameOnSecondaryDisplay: Boolean = false
) {
    fun toJson(): JSONObject = JSONObject()
        .put("enabled", enabled)
        .put("displayMode", displayMode)
        .put("autoHideFloatingButton", autoHideFloatingButton)
        .put("touchpadMode", touchpadMode)
        .put("touchpadSensitivityPct", DualScreenConfig.clampSensitivity(touchpadSensitivityPct))
        .put("hapticFeedback", hapticFeedback)
        .put("defaultTab", defaultTab)
        .put("guideSearchEngine", guideSearchEngine)
        .put("rememberGuideUrlPerGame", rememberGuideUrlPerGame)
        .put("bindAudioToGameDisplay", bindAudioToGameDisplay)
        .put("preferGameOnSecondaryDisplay", preferGameOnSecondaryDisplay)

    companion object {
        fun fromJson(obj: JSONObject?): DualScreenSettings {
            if (obj == null) return DualScreenSettings()
            val mode = when (obj.optString("displayMode", DualScreenConfig.MODE_PRESENTATION)) {
                DualScreenConfig.MODE_AUTO_ACTIVITY -> DualScreenConfig.MODE_AUTO_ACTIVITY
                else -> DualScreenConfig.MODE_PRESENTATION
            }
            val tpMode = when (obj.optString("touchpadMode", DualScreenConfig.TOUCHPAD_RELATIVE)) {
                DualScreenConfig.TOUCHPAD_ABSOLUTE -> DualScreenConfig.TOUCHPAD_ABSOLUTE
                else -> DualScreenConfig.TOUCHPAD_RELATIVE
            }
            val tab = when (obj.optString("defaultTab", DualScreenConfig.TAB_TOUCHPAD)) {
                DualScreenConfig.TAB_KEYBOARD -> DualScreenConfig.TAB_KEYBOARD
                DualScreenConfig.TAB_PERFORMANCE -> DualScreenConfig.TAB_PERFORMANCE
                DualScreenConfig.TAB_MODIFIER -> DualScreenConfig.TAB_MODIFIER
                DualScreenConfig.TAB_GUIDE -> DualScreenConfig.TAB_GUIDE
                DualScreenConfig.TAB_SETTINGS -> DualScreenConfig.TAB_SETTINGS
                else -> DualScreenConfig.TAB_TOUCHPAD
            }
            val engine = when (obj.optString("guideSearchEngine", DualScreenConfig.SEARCH_BING)) {
                DualScreenConfig.SEARCH_GOOGLE -> DualScreenConfig.SEARCH_GOOGLE
                DualScreenConfig.SEARCH_MOEGIRL -> DualScreenConfig.SEARCH_MOEGIRL
                DualScreenConfig.SEARCH_ALICESOFT_WIKI -> DualScreenConfig.SEARCH_ALICESOFT_WIKI
                DualScreenConfig.SEARCH_2DFAN -> DualScreenConfig.SEARCH_2DFAN
                else -> DualScreenConfig.SEARCH_BING
            }
            return DualScreenSettings(
                enabled = obj.optBoolean("enabled", true),
                displayMode = mode,
                autoHideFloatingButton = obj.optBoolean("autoHideFloatingButton", true),
                touchpadMode = tpMode,
                touchpadSensitivityPct = DualScreenConfig.clampSensitivity(
                    obj.optInt("touchpadSensitivityPct", DualScreenConfig.DEFAULT_SENSITIVITY_PCT)
                ),
                hapticFeedback = obj.optBoolean("hapticFeedback", true),
                defaultTab = tab,
                guideSearchEngine = engine,
                rememberGuideUrlPerGame = obj.optBoolean("rememberGuideUrlPerGame", true),
                bindAudioToGameDisplay = obj.optBoolean("bindAudioToGameDisplay", true),
                preferGameOnSecondaryDisplay = obj.optBoolean("preferGameOnSecondaryDisplay", false)
            )
        }
    }
}

/**
 * 跨进程安全的双屏配置与攻略书签持久化管理器。
 * 每次读取都会校验磁盘文件的 lastModified 与长度，确保主进程修改后 :game 进程立即感知。
 */
object DualScreenConfig {
    private const val CONFIG_FILE_NAME = "dual_screen_config.json"
    private const val CONFIG_LOCK_FILE_NAME = "dual_screen_config.lock"
    private const val GUIDE_STATE_FILE_NAME = "dual_screen_guide_state.json"
    private const val GUIDE_LOCK_FILE_NAME = "dual_screen_guide_state.lock"

    const val MODE_AUTO_ACTIVITY = "auto_activity"
    const val MODE_PRESENTATION = "presentation"

    const val TOUCHPAD_RELATIVE = "relative"
    const val TOUCHPAD_ABSOLUTE = "absolute"

    const val TAB_TOUCHPAD = "touchpad"
    const val TAB_KEYBOARD = "keyboard"
    const val TAB_PERFORMANCE = "perf"
    const val TAB_MODIFIER = "modifier"
    const val TAB_GUIDE = "guide"
    const val TAB_SETTINGS = "settings"

    const val SEARCH_BING = "bing"
    const val SEARCH_GOOGLE = "google"
    const val SEARCH_MOEGIRL = "moegirl"
    const val SEARCH_ALICESOFT_WIKI = "alicesoft_wiki"
    const val SEARCH_2DFAN = "2dfan"

    const val MIN_SENSITIVITY_PCT = 40
    const val MAX_SENSITIVITY_PCT = 250
    const val DEFAULT_SENSITIVITY_PCT = 120
    private const val MAX_BOOKMARKS_PER_GAME = 24

    private val ioLock = Any()
    private val tmpSeq = AtomicLong(0L)

    @Volatile
    private var cachedFilePath: String? = null
    @Volatile
    private var cachedLastModifiedNs: Long = -1L
    @Volatile
    private var cachedLength: Long = -1L
    @Volatile
    private var cachedRawContent: String? = null
    @Volatile
    private var cachedSettings: DualScreenSettings? = null

    fun clampSensitivity(pct: Int): Int = pct.coerceIn(MIN_SENSITIVITY_PCT, MAX_SENSITIVITY_PCT)

    fun withDisplayMode(settings: DualScreenSettings, mode: String): DualScreenSettings {
        val normalized = if (mode == MODE_AUTO_ACTIVITY) MODE_AUTO_ACTIVITY else MODE_PRESENTATION
        return settings.copy(
            displayMode = normalized,
            bindAudioToGameDisplay = if (normalized == MODE_AUTO_ACTIVITY) false else settings.bindAudioToGameDisplay
        )
    }

    fun withBindAudio(settings: DualScreenSettings, bindAudio: Boolean): DualScreenSettings {
        return settings.copy(
            bindAudioToGameDisplay = bindAudio,
            displayMode = if (bindAudio) MODE_PRESENTATION else settings.displayMode
        )
    }

    private fun configFile(context: Context): File = File(context.filesDir, CONFIG_FILE_NAME)

    private fun configLockFile(context: Context): File = File(context.filesDir, CONFIG_LOCK_FILE_NAME)

    private fun guideStateFile(context: Context): File = File(context.filesDir, GUIDE_STATE_FILE_NAME)

    private fun guideLockFile(context: Context): File = File(context.filesDir, GUIDE_LOCK_FILE_NAME)

    private fun readModifiedKey(file: File): Long {
        return try {
            Files.getLastModifiedTime(file.toPath()).toInstant().let { inst ->
                inst.epochSecond * 1_000_000_000L + inst.nano.toLong()
            }
        } catch (_: Throwable) {
            file.lastModified()
        }
    }

    private inline fun <T> withCrossProcessLock(lockFile: File, block: () -> T): T {
        synchronized(ioLock) {
            lockFile.parentFile?.mkdirs()
            var raf: RandomAccessFile? = null
            var fileLock: java.nio.channels.FileLock? = null
            try {
                raf = RandomAccessFile(lockFile, "rw")
                fileLock = try {
                    raf.channel.lock()
                } catch (_: Throwable) {
                    null
                }
                return block()
            } finally {
                try {
                    fileLock?.release()
                } catch (_: Throwable) {
                }
                try {
                    raf?.close()
                } catch (_: Throwable) {
                }
            }
        }
    }

    private fun loadLocked(file: File): DualScreenSettings {
        if (!file.isFile) {
            cachedFilePath = file.path
            cachedLastModifiedNs = -1L
            cachedLength = -1L
            cachedRawContent = null
            cachedSettings = DualScreenSettings()
            return cachedSettings!!
        }
        val lm = readModifiedKey(file)
        val len = file.length()
        val raw = try {
            file.readText(Charsets.UTF_8)
        } catch (_: Throwable) {
            null
        }
        val existing = cachedSettings
        if (existing != null &&
            cachedFilePath == file.path &&
            cachedLastModifiedNs == lm &&
            cachedLength == len &&
            cachedRawContent == raw
        ) {
            return existing
        }
        val loaded = try {
            if (raw.isNullOrBlank()) DualScreenSettings() else DualScreenSettings.fromJson(JSONObject(raw))
        } catch (_: Throwable) {
            DualScreenSettings()
        }
        cachedFilePath = file.path
        cachedLastModifiedNs = lm
        cachedLength = len
        cachedRawContent = raw
        cachedSettings = loaded
        return loaded
    }

    fun load(context: Context): DualScreenSettings {
        val appCtx = context.applicationContext
        val file = configFile(appCtx)
        return withCrossProcessLock(configLockFile(appCtx)) {
            loadLocked(file)
        }
    }

    fun save(context: Context, settings: DualScreenSettings): DualScreenSettings {
        val appCtx = context.applicationContext
        val sanitized = settings.copy(
            touchpadSensitivityPct = clampSensitivity(settings.touchpadSensitivityPct)
        )
        val file = configFile(appCtx)
        return withCrossProcessLock(configLockFile(appCtx)) {
            val payload = sanitized.toJson().toString()
            writeAtomic(file, payload)
            cachedFilePath = file.path
            cachedLastModifiedNs = readModifiedKey(file)
            cachedLength = file.length()
            cachedRawContent = payload
            cachedSettings = sanitized
            sanitized
        }
    }

    fun update(context: Context, transform: (DualScreenSettings) -> DualScreenSettings): DualScreenSettings {
        val appCtx = context.applicationContext
        val file = configFile(appCtx)
        return withCrossProcessLock(configLockFile(appCtx)) {
            val current = loadLocked(file)
            val next = transform(current)
            val sanitized = next.copy(
                touchpadSensitivityPct = clampSensitivity(next.touchpadSensitivityPct)
            )
            val payload = sanitized.toJson().toString()
            writeAtomic(file, payload)
            cachedFilePath = file.path
            cachedLastModifiedNs = readModifiedKey(file)
            cachedLength = file.length()
            cachedRawContent = payload
            cachedSettings = sanitized
            sanitized
        }
    }

    fun getLastGuideUrl(context: Context, gameKey: String?): String? {
        val appCtx = context.applicationContext
        val key = normalizeGuideKey(gameKey)
        return withCrossProcessLock(guideLockFile(appCtx)) {
            val root = readGuideStateLocked(appCtx)
            val lastMap = root.optJSONObject("lastUrls") ?: return@withCrossProcessLock null
            val url = lastMap.optString(key, "").trim()
            url.ifEmpty { null }
        }
    }

    fun setLastGuideUrl(context: Context, gameKey: String?, url: String?) {
        val clean = url?.trim().orEmpty()
        if (clean.isEmpty()) return
        val appCtx = context.applicationContext
        val key = normalizeGuideKey(gameKey)
        withCrossProcessLock(guideLockFile(appCtx)) {
            val file = guideStateFile(appCtx)
            val root = readGuideStateLocked(appCtx)
            val lastMap = root.optJSONObject("lastUrls") ?: JSONObject().also { root.put("lastUrls", it) }
            lastMap.put(key, clean)
            writeAtomic(file, root.toString())
        }
    }

    fun getBookmarks(context: Context, gameKey: String?): List<DualScreenBookmark> {
        val appCtx = context.applicationContext
        val key = normalizeGuideKey(gameKey)
        return withCrossProcessLock(guideLockFile(appCtx)) {
            val root = readGuideStateLocked(appCtx)
            val map = root.optJSONObject("bookmarks") ?: return@withCrossProcessLock emptyList()
            val arr = map.optJSONArray(key) ?: return@withCrossProcessLock emptyList()
            val out = ArrayList<DualScreenBookmark>(arr.length())
            for (i in 0 until arr.length()) {
                val item = DualScreenBookmark.fromJson(arr.optJSONObject(i))
                if (item != null) out.add(item)
            }
            out
        }
    }

    fun addBookmark(context: Context, gameKey: String?, title: String, url: String): List<DualScreenBookmark> {
        val cleanUrl = url.trim()
        if (cleanUrl.isEmpty()) return getBookmarks(context, gameKey)
        val cleanTitle = title.trim().ifEmpty { cleanUrl }.take(48)
        val appCtx = context.applicationContext
        val key = normalizeGuideKey(gameKey)
        return withCrossProcessLock(guideLockFile(appCtx)) {
            val file = guideStateFile(appCtx)
            val root = readGuideStateLocked(appCtx)
            val map = root.optJSONObject("bookmarks") ?: JSONObject().also { root.put("bookmarks", it) }
            val existing = ArrayList<DualScreenBookmark>()
            val arr = map.optJSONArray(key)
            if (arr != null) {
                for (i in 0 until arr.length()) {
                    val item = DualScreenBookmark.fromJson(arr.optJSONObject(i))
                    if (item != null && !item.url.equals(cleanUrl, ignoreCase = true)) {
                        existing.add(item)
                    }
                }
            }
            existing.add(0, DualScreenBookmark(cleanTitle, cleanUrl))
            val trimmed = existing.take(MAX_BOOKMARKS_PER_GAME)
            val newArr = JSONArray()
            for (bm in trimmed) newArr.put(bm.toJson())
            map.put(key, newArr)
            writeAtomic(file, root.toString())
            trimmed
        }
    }

    fun removeBookmark(context: Context, gameKey: String?, url: String): List<DualScreenBookmark> {
        val cleanUrl = url.trim()
        val appCtx = context.applicationContext
        val key = normalizeGuideKey(gameKey)
        return withCrossProcessLock(guideLockFile(appCtx)) {
            val file = guideStateFile(appCtx)
            val root = readGuideStateLocked(appCtx)
            val map = root.optJSONObject("bookmarks") ?: return@withCrossProcessLock emptyList()
            val arr = map.optJSONArray(key) ?: return@withCrossProcessLock emptyList()
            val kept = ArrayList<DualScreenBookmark>()
            for (i in 0 until arr.length()) {
                val item = DualScreenBookmark.fromJson(arr.optJSONObject(i))
                if (item != null && !item.url.equals(cleanUrl, ignoreCase = true)) {
                    kept.add(item)
                }
            }
            val newArr = JSONArray()
            for (bm in kept) newArr.put(bm.toJson())
            map.put(key, newArr)
            writeAtomic(file, root.toString())
            kept
        }
    }

    fun buildGuideSearchUrl(engine: String, query: String): String {
        val trimmed = query.trim()
        val encoded = java.net.URLEncoder.encode(trimmed, "UTF-8")
        return when (engine) {
            SEARCH_GOOGLE -> "https://www.google.com/search?q=$encoded"
            SEARCH_MOEGIRL -> "https://zh.moegirl.org.cn/index.php?search=$encoded"
            SEARCH_ALICESOFT_WIKI -> "https://alicesoft.fandom.com/wiki/Special:Search?query=$encoded"
            SEARCH_2DFAN -> "https://2dfan.com/subjects/search?keyword=$encoded"
            else -> "https://www.bing.com/search?q=$encoded"
        }
    }

    fun resolveAddressBarInput(rawInput: String, defaultEngine: String): String {
        val input = rawInput.trim()
        if (input.isEmpty()) return buildGuideSearchUrl(defaultEngine, "AliceSoft 攻略")
        val lower = input.lowercase(java.util.Locale.ROOT)
        // 地址栏仅直接放行 http(s)，拒绝 file:// / javascript: / data: 等危险协议
        if (lower.startsWith("http://") || lower.startsWith("https://")) {
            return input
        }
        if (lower.contains("://") || lower.startsWith("javascript:") || lower.startsWith("data:") || lower.startsWith("file:")) {
            return buildGuideSearchUrl(defaultEngine, input)
        }
        val looksLikeDomain = !input.contains(' ') &&
            input.contains('.') &&
            !input.startsWith('.') &&
            !input.endsWith('.')
        return if (looksLikeDomain) {
            "https://$input"
        } else {
            buildGuideSearchUrl(defaultEngine, input)
        }
    }

    private fun normalizeGuideKey(gameKey: String?): String =
        GamepadBridge.normalizeGameProfileKey(gameKey) ?: "_global"

    private fun readGuideStateLocked(appContext: Context): JSONObject {
        val file = guideStateFile(appContext)
        if (!file.isFile) return JSONObject()
        return try {
            val raw = file.readText(Charsets.UTF_8)
            if (raw.isBlank()) JSONObject() else JSONObject(raw)
        } catch (_: Throwable) {
            JSONObject()
        }
    }

    private fun writeAtomic(file: File, payload: String) {
        file.parentFile?.mkdirs()
        val tmp = File(file.parentFile, "${file.name}.${Process.myPid()}.${tmpSeq.incrementAndGet()}.tmp")
        try {
            FileOutputStream(tmp).use { fos ->
                fos.write(payload.toByteArray(Charsets.UTF_8))
                fos.flush()
                try {
                    fos.fd.sync()
                } catch (_: Throwable) {
                }
            }
            try {
                Files.move(
                    tmp.toPath(),
                    file.toPath(),
                    StandardCopyOption.ATOMIC_MOVE,
                    StandardCopyOption.REPLACE_EXISTING
                )
            } catch (_: Throwable) {
                try {
                    Files.move(tmp.toPath(), file.toPath(), StandardCopyOption.REPLACE_EXISTING)
                } catch (_: Throwable) {
                    tmp.renameTo(file)
                }
            }
        } finally {
            if (tmp.exists()) {
                tmp.delete()
            }
        }
    }
}
