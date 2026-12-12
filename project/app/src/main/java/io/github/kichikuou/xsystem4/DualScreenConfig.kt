package io.github.kichikuou.xsystem4

import android.content.Context
import android.os.Process
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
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
    private const val GUIDE_STATE_FILE_NAME = "dual_screen_guide_state.json"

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
    private var cachedLastModified: Long = -1L
    @Volatile
    private var cachedLength: Long = -1L
    @Volatile
    private var cachedSettings: DualScreenSettings? = null

    fun clampSensitivity(pct: Int): Int = pct.coerceIn(MIN_SENSITIVITY_PCT, MAX_SENSITIVITY_PCT)

    private fun configFile(context: Context): File = File(context.filesDir, CONFIG_FILE_NAME)

    private fun guideStateFile(context: Context): File = File(context.filesDir, GUIDE_STATE_FILE_NAME)

    fun load(context: Context): DualScreenSettings {
        val file = configFile(context.applicationContext)
        synchronized(ioLock) {
            if (!file.isFile) {
                cachedFilePath = file.path
                cachedLastModified = -1L
                cachedLength = -1L
                cachedSettings = DualScreenSettings()
                return cachedSettings!!
            }
            val lm = file.lastModified()
            val len = file.length()
            val existing = cachedSettings
            if (existing != null && cachedFilePath == file.path && cachedLastModified == lm && cachedLength == len) {
                return existing
            }
            val loaded = try {
                val raw = file.readText(Charsets.UTF_8)
                if (raw.isBlank()) DualScreenSettings() else DualScreenSettings.fromJson(JSONObject(raw))
            } catch (_: Throwable) {
                DualScreenSettings()
            }
            cachedFilePath = file.path
            cachedLastModified = lm
            cachedLength = len
            cachedSettings = loaded
            return loaded
        }
    }

    fun save(context: Context, settings: DualScreenSettings): DualScreenSettings {
        val sanitized = settings.copy(
            touchpadSensitivityPct = clampSensitivity(settings.touchpadSensitivityPct)
        )
        val file = configFile(context.applicationContext)
        synchronized(ioLock) {
            writeAtomic(file, sanitized.toJson().toString())
            cachedFilePath = file.path
            cachedLastModified = file.lastModified()
            cachedLength = file.length()
            cachedSettings = sanitized
        }
        return sanitized
    }

    fun update(context: Context, transform: (DualScreenSettings) -> DualScreenSettings): DualScreenSettings {
        val current = load(context)
        return save(context, transform(current))
    }

    fun getLastGuideUrl(context: Context, gameKey: String?): String? {
        val key = normalizeGuideKey(gameKey)
        synchronized(ioLock) {
            val root = readGuideStateLocked(context.applicationContext)
            val lastMap = root.optJSONObject("lastUrls") ?: return null
            val url = lastMap.optString(key, "").trim()
            return url.ifEmpty { null }
        }
    }

    fun setLastGuideUrl(context: Context, gameKey: String?, url: String?) {
        val clean = url?.trim().orEmpty()
        if (clean.isEmpty()) return
        val key = normalizeGuideKey(gameKey)
        synchronized(ioLock) {
            val file = guideStateFile(context.applicationContext)
            val root = readGuideStateLocked(context.applicationContext)
            val lastMap = root.optJSONObject("lastUrls") ?: JSONObject().also { root.put("lastUrls", it) }
            lastMap.put(key, clean)
            writeAtomic(file, root.toString())
        }
    }

    fun getBookmarks(context: Context, gameKey: String?): List<DualScreenBookmark> {
        val key = normalizeGuideKey(gameKey)
        synchronized(ioLock) {
            val root = readGuideStateLocked(context.applicationContext)
            val map = root.optJSONObject("bookmarks") ?: return emptyList()
            val arr = map.optJSONArray(key) ?: return emptyList()
            val out = ArrayList<DualScreenBookmark>(arr.length())
            for (i in 0 until arr.length()) {
                val item = DualScreenBookmark.fromJson(arr.optJSONObject(i))
                if (item != null) out.add(item)
            }
            return out
        }
    }

    fun addBookmark(context: Context, gameKey: String?, title: String, url: String): List<DualScreenBookmark> {
        val cleanUrl = url.trim()
        if (cleanUrl.isEmpty()) return getBookmarks(context, gameKey)
        val cleanTitle = title.trim().ifEmpty { cleanUrl }.take(48)
        val key = normalizeGuideKey(gameKey)
        synchronized(ioLock) {
            val file = guideStateFile(context.applicationContext)
            val root = readGuideStateLocked(context.applicationContext)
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
            return trimmed
        }
    }

    fun removeBookmark(context: Context, gameKey: String?, url: String): List<DualScreenBookmark> {
        val cleanUrl = url.trim()
        val key = normalizeGuideKey(gameKey)
        synchronized(ioLock) {
            val file = guideStateFile(context.applicationContext)
            val root = readGuideStateLocked(context.applicationContext)
            val map = root.optJSONObject("bookmarks") ?: return emptyList()
            val arr = map.optJSONArray(key) ?: return emptyList()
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
            return kept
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
        if (lower.startsWith("http://") || lower.startsWith("https://") || lower.startsWith("file://")) {
            return input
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
            tmp.writeText(payload, Charsets.UTF_8)
            if (!tmp.renameTo(file)) {
                file.writeText(payload, Charsets.UTF_8)
            }
        } finally {
            if (tmp.exists()) {
                tmp.delete()
            }
        }
    }
}
