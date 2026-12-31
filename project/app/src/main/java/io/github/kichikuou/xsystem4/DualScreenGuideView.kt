package io.github.kichikuou.xsystem4

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Typeface
import android.text.InputType
import android.util.TypedValue
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast

/**
 * DroidDeck 风格下屏内置攻略浏览器：
 * - 支持自动按当前游戏标题一键检索 Bing / Google / 萌娘百科 / AliceSoft Wiki / 2DFan
 * - 支持一键打开当前游戏目录自带的本地 Manual 说明书
 * - 支持按游戏自动记忆上次浏览页面 + 收藏/管理本游戏专属攻略书签
 * - 支持网页字体缩放与安全焦点控制（点击地址栏时临时申请焦点，回车后自动释放焦点还给上屏手柄）
 */
internal class DualScreenGuideView(
    context: Context,
    private val accentColor: Int,
    private val onInputFocusRequested: (Boolean) -> Unit
) : LinearLayout(context) {

    private val addressEdit: EditText
    private val bookmarkBtn: TextView
    private val zoomLabel: TextView
    private val progressBar: ProgressBar
    private val quickBarContainer: LinearLayout
    private lateinit var webView: WebView

    private var textZoomPct: Int = 95
    private var initializedUrl = false
    private var currentTitle: String = ""
    private var currentUrl: String = ""

    init {
        orientation = VERTICAL
        setBackgroundColor(DualScreenDeckPalette.BG_OLED)

        val padH = DualScreenDeckPalette.dp(context, 6f)
        val padV = DualScreenDeckPalette.dp(context, 5f)

        // 1. 顶部地址与导航工具栏
        val navBar = LinearLayout(context).apply {
            orientation = HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(DualScreenDeckPalette.SURFACE_TOPBAR)
            setPadding(padH, padV, padH, padV)
        }

        val btnBack = makeSmallNavBtn("◀") { if (::webView.isInitialized && webView.canGoBack()) webView.goBack() }
        val btnForward = makeSmallNavBtn("▶") { if (::webView.isInitialized && webView.canGoForward()) webView.goForward() }
        val btnReload = makeSmallNavBtn("↻") { if (::webView.isInitialized) webView.reload() }

        addressEdit = EditText(context).apply {
            hint = DualScreenDeckPalette.tr(
                context,
                "搜索攻略关键词或输入网址…",
                "攻略検索またはURLを入力…",
                "Search walkthrough or enter URL…"
            )
            setTextColor(DualScreenDeckPalette.TEXT_PRIMARY)
            setHintTextColor(DualScreenDeckPalette.TEXT_MUTED)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 11.5f)
            isSingleLine = true
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            imeOptions = EditorInfo.IME_ACTION_GO
            val hp = DualScreenDeckPalette.dp(context, 8f)
            val vp = DualScreenDeckPalette.dp(context, 5f)
            setPadding(hp, vp, hp, vp)
            background = DualScreenDeckPalette.roundedBox(
                context,
                DualScreenDeckPalette.SURFACE_CARD,
                DualScreenDeckPalette.BORDER_SUBTLE,
                radiusDp = 7f
            )
            setOnTouchListener { v, ev ->
                if (ev.actionMasked == MotionEvent.ACTION_DOWN) {
                    onInputFocusRequested(true)
                    v.requestFocus()
                }
                false
            }
            setOnFocusChangeListener { _, hasFocus ->
                if (!hasFocus) onInputFocusRequested(false)
            }
            setOnEditorActionListener { _, actionId, _ ->
                if (actionId == EditorInfo.IME_ACTION_GO || actionId == EditorInfo.IME_ACTION_SEARCH) {
                    navigateFromAddressBar()
                    true
                } else {
                    false
                }
            }
        }

        val btnGo = DualScreenDeckPalette.makePillButton(
            context,
            label = DualScreenDeckPalette.tr(context, "前往", "開く", "Go"),
            accent = accentColor,
            active = true,
            textSizeDp = 11f,
            padHDp = 9f,
            padVDp = 5f
        ).apply {
            setOnClickListener { navigateFromAddressBar() }
        }

        bookmarkBtn = makeSmallNavBtn("☆") { toggleCurrentBookmark() }
        val btnZoomOut = makeSmallNavBtn("A-") { adjustZoom(-10) }
        zoomLabel = TextView(context).apply {
            text = "$textZoomPct%"
            setTextColor(DualScreenDeckPalette.TEXT_MUTED)
            setTextSize(TypedValue.COMPLEX_UNIT_DIP, 10f)
            typeface = Typeface.MONOSPACE
            gravity = Gravity.CENTER
            setPadding(DualScreenDeckPalette.dp(context, 3f), 0, DualScreenDeckPalette.dp(context, 3f), 0)
        }
        val btnZoomIn = makeSmallNavBtn("A+") { adjustZoom(+10) }

        val navGap = DualScreenDeckPalette.dp(context, 4f)
        navBar.addView(btnBack, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply { marginEnd = navGap })
        navBar.addView(btnForward, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply { marginEnd = navGap })
        navBar.addView(btnReload, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply { marginEnd = navGap })
        navBar.addView(addressEdit, LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = navGap })
        navBar.addView(btnGo, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply { marginEnd = navGap })
        navBar.addView(bookmarkBtn, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply { marginEnd = navGap })
        navBar.addView(btnZoomOut, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT))
        navBar.addView(zoomLabel, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT))
        navBar.addView(btnZoomIn, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT))
        addView(navBar, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT))

        // 2. 快捷攻略站点与本游戏书签芯片条
        val quickScroll = HorizontalScrollView(context).apply {
            isHorizontalScrollBarEnabled = false
            setBackgroundColor(DualScreenDeckPalette.SURFACE_RAIL)
            setPadding(padH, DualScreenDeckPalette.dp(context, 3f), padH, DualScreenDeckPalette.dp(context, 4f))
        }
        quickBarContainer = LinearLayout(context).apply {
            orientation = HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        quickScroll.addView(quickBarContainer)
        addView(quickScroll, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT))

        // 3. 加载进度条
        progressBar = ProgressBar(context, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 100
            visibility = View.GONE
        }
        addView(progressBar, LayoutParams(LayoutParams.MATCH_PARENT, DualScreenDeckPalette.dp(context, 2.5f)))

        // 4. WebView 内容主体
        webView = createGuideWebView()
        addView(webView, LayoutParams(LayoutParams.MATCH_PARENT, 0, 1f))

        rebuildQuickChips()
    }

    private fun makeSmallNavBtn(symbol: String, onClick: () -> Unit): TextView =
        DualScreenDeckPalette.makePillButton(
            context,
            label = symbol,
            accent = accentColor,
            active = false,
            textSizeDp = 11.5f,
            padHDp = 7f,
            padVDp = 4f
        ).apply {
            setOnClickListener { onClick() }
        }

    private fun isAllowedLocalManualUrl(url: String?): Boolean {
        if (url.isNullOrBlank()) return false
        val manualUrl = DualScreenSessionBridge.lastManualUrl ?: return false
        return try {
            val targetFile = java.io.File(android.net.Uri.parse(url).path ?: return false).canonicalFile
            val manualDir = java.io.File(android.net.Uri.parse(manualUrl).path ?: return false).parentFile?.canonicalFile
                ?: return false
            val targetPath = targetFile.path
            val dirPath = manualDir.path
            targetPath == dirPath || targetPath.startsWith(dirPath + java.io.File.separator)
        } catch (_: Throwable) {
            false
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun createGuideWebView(): WebView {
        return WebView(context).apply {
            setBackgroundColor(DualScreenDeckPalette.BG_OLED)
            isFocusable = true
            isFocusableInTouchMode = true
            settings.apply {
                javaScriptEnabled = true
                domStorageEnabled = true
                builtInZoomControls = true
                displayZoomControls = false
                useWideViewPort = true
                loadWithOverviewMode = true
                textZoom = textZoomPct
                allowFileAccess = false
                allowContentAccess = false
                @Suppress("DEPRECATION")
                allowFileAccessFromFileURLs = false
                @Suppress("DEPRECATION")
                allowUniversalAccessFromFileURLs = false
                mediaPlaybackRequiresUserGesture = true
                mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            }
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                    val uri = request?.url ?: return true
                    val scheme = uri.scheme?.lowercase(java.util.Locale.ROOT) ?: return true
                    if (scheme == "http" || scheme == "https") {
                        view?.settings?.allowFileAccess = false
                        return false
                    }
                    if (scheme == "file") {
                        val currentOriginIsFile = currentUrl.lowercase(java.util.Locale.ROOT).startsWith("file://")
                        val allowed = currentOriginIsFile && isAllowedLocalManualUrl(uri.toString())
                        if (allowed) {
                            view?.settings?.allowFileAccess = true
                            return false
                        }
                        return true
                    }
                    return true
                }

                override fun onPageFinished(view: WebView?, url: String?) {
                    super.onPageFinished(view, url)
                    val loaded = url.orEmpty()
                    if (loaded.isNotEmpty()) {
                        currentUrl = loaded
                        addressEdit.setText(loaded)
                        updateBookmarkIcon()
                        val cfg = DualScreenConfig.load(context)
                        if (cfg.rememberGuideUrlPerGame && !loaded.startsWith("about:")) {
                            DualScreenConfig.setLastGuideUrl(context, DualScreenSessionBridge.lastGameKey, loaded)
                        }
                    }
                }
            }
            webChromeClient = object : WebChromeClient() {
                override fun onProgressChanged(view: WebView?, newProgress: Int) {
                    if (newProgress in 1..99) {
                        progressBar.visibility = View.VISIBLE
                        progressBar.progress = newProgress
                    } else {
                        progressBar.visibility = View.GONE
                    }
                }

                override fun onReceivedTitle(view: WebView?, title: String?) {
                    currentTitle = title.orEmpty()
                }
            }
        }
    }

    fun ensureInitialPageLoaded() {
        if (initializedUrl) return
        initializedUrl = true
        val cfg = DualScreenConfig.load(context)
        val gameKey = DualScreenSessionBridge.lastGameKey
        val remembered = if (cfg.rememberGuideUrlPerGame) {
            DualScreenConfig.getLastGuideUrl(context, gameKey)
        } else {
            null
        }
        val initialUrl = remembered ?: buildDefaultSearchUrl(cfg.guideSearchEngine)
        loadGuideUrl(initialUrl)
    }

    private fun buildDefaultSearchUrl(engine: String): String {
        val title = DualScreenSessionBridge.lastGameTitle.ifBlank { "AliceSoft" }
        val suffix = DualScreenDeckPalette.tr(context, "攻略", "攻略", "walkthrough")
        val query = when (engine) {
            DualScreenConfig.SEARCH_ALICESOFT_WIKI,
            DualScreenConfig.SEARCH_MOEGIRL,
            DualScreenConfig.SEARCH_2DFAN -> title
            else -> "$title $suffix"
        }
        return DualScreenConfig.buildGuideSearchUrl(engine, query)
    }

    private fun navigateFromAddressBar() {
        val raw = addressEdit.text?.toString().orEmpty()
        val cfg = DualScreenConfig.load(context)
        val target = DualScreenConfig.resolveAddressBarInput(raw, cfg.guideSearchEngine)
        clearAddressFocus()
        loadGuideUrl(target)
    }

    fun clearAddressFocus() {
        addressEdit.clearFocus()
        try {
            val imm = context.getSystemService(Context.INPUT_METHOD_SERVICE) as? InputMethodManager
            imm?.hideSoftInputFromWindow(addressEdit.windowToken, 0)
        } catch (_: Throwable) {
        }
        onInputFocusRequested(false)
    }

    fun loadGuideUrl(url: String) {
        val lower = url.lowercase(java.util.Locale.ROOT)
        val allowLocal = lower.startsWith("file://") && isAllowedLocalManualUrl(url)
        val safeUrl = when {
            lower.startsWith("http://") || lower.startsWith("https://") -> url
            allowLocal -> url
            else -> buildDefaultSearchUrl(DualScreenConfig.load(context).guideSearchEngine)
        }
        webView.settings.allowFileAccess = allowLocal
        currentUrl = safeUrl
        addressEdit.setText(safeUrl)
        webView.loadUrl(safeUrl)
        updateBookmarkIcon()
    }

    private fun adjustZoom(delta: Int) {
        textZoomPct = (textZoomPct + delta).coerceIn(60, 160)
        zoomLabel.text = "$textZoomPct%"
        webView.settings.textZoom = textZoomPct
    }

    private fun toggleCurrentBookmark() {
        val url = currentUrl.ifBlank { webView.url.orEmpty() }.trim()
        if (url.isEmpty() || url.startsWith("about:")) return
        val gameKey = DualScreenSessionBridge.lastGameKey
        val existing = DualScreenConfig.getBookmarks(context, gameKey)
        val alreadySaved = existing.any { it.url.equals(url, ignoreCase = true) }
        if (alreadySaved) {
            DualScreenConfig.removeBookmark(context, gameKey, url)
            Toast.makeText(
                context,
                DualScreenDeckPalette.tr(context, "已移除攻略书签", "ブックマークを削除しました", "Bookmark removed"),
                Toast.LENGTH_SHORT
            ).show()
        } else {
            val label = currentTitle.ifBlank { DualScreenSessionBridge.lastGameTitle }.take(28)
            DualScreenConfig.addBookmark(context, gameKey, label, url)
            Toast.makeText(
                context,
                DualScreenDeckPalette.tr(context, "已收藏为本游戏攻略书签", "ブックマークに追加しました", "Bookmark saved"),
                Toast.LENGTH_SHORT
            ).show()
        }
        updateBookmarkIcon()
        rebuildQuickChips()
    }

    private fun updateBookmarkIcon() {
        val url = currentUrl.ifBlank { webView.url.orEmpty() }
        val saved = DualScreenConfig.getBookmarks(context, DualScreenSessionBridge.lastGameKey)
            .any { it.url.equals(url, ignoreCase = true) }
        bookmarkBtn.text = if (saved) "★" else "☆"
        DualScreenDeckPalette.stylePill(bookmarkBtn, accentColor, saved)
    }

    fun rebuildQuickChips() {
        quickBarContainer.removeAllViews()
        val gap = DualScreenDeckPalette.dp(context, 5f)
        val manualUrl = DualScreenSessionBridge.lastManualUrl
        if (!manualUrl.isNullOrBlank()) {
            addQuickChip(
                DualScreenDeckPalette.tr(context, "📖 游戏说明", "📖 マニュアル", "📖 Manual"),
                highlight = true
            ) { loadGuideUrl(manualUrl) }
        }

        val presets = listOf(
            DualScreenDeckPalette.tr(context, "Bing攻略", "Bing攻略", "Bing") to DualScreenConfig.SEARCH_BING,
            DualScreenDeckPalette.tr(context, "Google", "Google", "Google") to DualScreenConfig.SEARCH_GOOGLE,
            DualScreenDeckPalette.tr(context, "萌娘百科", "萌娘百科", "Moegirl") to DualScreenConfig.SEARCH_MOEGIRL,
            "AliceSoft Wiki" to DualScreenConfig.SEARCH_ALICESOFT_WIKI,
            "2DFan" to DualScreenConfig.SEARCH_2DFAN
        )
        for ((label, engine) in presets) {
            addQuickChip(label, highlight = false) {
                loadGuideUrl(buildDefaultSearchUrl(engine))
            }
        }

        val bookmarks = DualScreenConfig.getBookmarks(context, DualScreenSessionBridge.lastGameKey)
        for (bm in bookmarks) {
            addQuickChip("★ ${bm.title.take(14)}", highlight = true) {
                loadGuideUrl(bm.url)
            }
        }

        for (i in 0 until quickBarContainer.childCount) {
            val lp = quickBarContainer.getChildAt(i).layoutParams as? LayoutParams ?: continue
            lp.marginEnd = if (i < quickBarContainer.childCount - 1) gap else 0
            quickBarContainer.getChildAt(i).layoutParams = lp
        }
    }

    private fun addQuickChip(label: String, highlight: Boolean, onClick: () -> Unit) {
        val chip = DualScreenDeckPalette.makePillButton(
            context,
            label = label,
            accent = accentColor,
            active = highlight,
            textSizeDp = 10.5f,
            padHDp = 8f,
            padVDp = 4f
        ).apply {
            setOnClickListener { onClick() }
        }
        quickBarContainer.addView(chip, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT))
    }

    fun handleBackPressed(): Boolean {
        if (webView.canGoBack()) {
            webView.goBack()
            return true
        }
        return false
    }

    fun destroyView() {
        try {
            clearAddressFocus()
            (webView.parent as? ViewGroup)?.removeView(webView)
            webView.stopLoading()
            webView.onPause()
            webView.loadUrl("about:blank")
            webView.webChromeClient = null
            webView.destroy()
        } catch (_: Throwable) {
        }
    }
}
