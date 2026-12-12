package io.github.kichikuou.xsystem4

import android.content.Intent
import android.view.Display
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.robolectric.annotation.ConscryptMode

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
@ConscryptMode(ConscryptMode.Mode.OFF)
class DualScreenSupportTest {

    @Test
    fun displayDetectorPicksRetroidPocketDuoBottomScreen() {
        val top = DisplayDescriptor(
            displayId = Display.DEFAULT_DISPLAY,
            name = "Built-in Screen",
            width = 1920,
            height = 1080,
            refreshRate = 120f,
            flags = Display.FLAG_SECURE,
            state = Display.STATE_ON,
            isValid = true
        )
        val rpDuoBottom = DisplayDescriptor(
            displayId = 2,
            name = "Secondary AMOLED",
            width = 1240,
            height = 1080,
            refreshRate = 120f,
            flags = 0, // 部分掌机 ROM 内置副屏未标记 FLAG_PRESENTATION
            state = Display.STATE_ON,
            isValid = true
        )
        val scrcpyVirtual = DisplayDescriptor(
            displayId = 5,
            name = "scrcpy VirtualDisplay",
            width = 1920,
            height = 1080,
            refreshRate = 60f,
            flags = Display.FLAG_PRIVATE,
            state = Display.STATE_ON,
            isValid = true
        )

        val picked = DualScreenDisplayDetector.pickBestSecondaryDisplay(
            displays = listOf(top, scrcpyVirtual, rpDuoBottom),
            excludeDisplayId = Display.DEFAULT_DISPLAY,
            presentationCategoryIds = emptySet()
        )
        assertNotNull(picked)
        assertEquals(2, picked!!.displayId)
    }

    @Test
    fun displayDetectorSupportsScreenSwapWhenGameRunsOnBottomDisplay() {
        val top = DisplayDescriptor(
            displayId = Display.DEFAULT_DISPLAY,
            name = "Built-in Top",
            width = 1920,
            height = 1080,
            refreshRate = 120f,
            flags = 0,
            state = Display.STATE_ON,
            isValid = true
        )
        val bottom = DisplayDescriptor(
            displayId = 2,
            name = "Built-in Bottom",
            width = 1240,
            height = 1080,
            refreshRate = 120f,
            flags = Display.FLAG_PRESENTATION,
            state = Display.STATE_ON,
            isValid = true
        )

        val picked = DualScreenDisplayDetector.pickBestSecondaryDisplay(
            displays = listOf(top, bottom),
            excludeDisplayId = 2,
            presentationCategoryIds = setOf(2)
        )
        assertNotNull(picked)
        assertEquals(Display.DEFAULT_DISPLAY, picked!!.displayId)
    }

    @Test
    fun displayDetectorIgnoresOffAndPrivateVirtualDisplays() {
        val top = DisplayDescriptor(0, "Built-in", 1920, 1080, 60f, 0, Display.STATE_ON, true)
        val offSub = DisplayDescriptor(2, "Sub", 1240, 1080, 60f, Display.FLAG_PRESENTATION, Display.STATE_OFF, true)
        val priv = DisplayDescriptor(3, "Overlay", 1280, 720, 60f, Display.FLAG_PRIVATE, Display.STATE_ON, true)

        val picked = DualScreenDisplayDetector.pickBestSecondaryDisplay(
            displays = listOf(top, offSub, priv),
            excludeDisplayId = 0,
            presentationCategoryIds = setOf(2)
        )
        assertNull(picked)
    }

    @Test
    fun configPersistsAndClampsSensitivityAndGuideState() {
        val ctx = RuntimeEnvironment.getApplication()
        val saved = DualScreenConfig.save(
            ctx,
            DualScreenSettings(
                enabled = true,
                displayMode = DualScreenConfig.MODE_PRESENTATION,
                autoHideFloatingButton = false,
                touchpadMode = DualScreenConfig.TOUCHPAD_ABSOLUTE,
                touchpadSensitivityPct = 999,
                hapticFeedback = false,
                defaultTab = DualScreenConfig.TAB_GUIDE,
                guideSearchEngine = DualScreenConfig.SEARCH_MOEGIRL,
                rememberGuideUrlPerGame = true
            )
        )
        assertEquals(DualScreenConfig.MAX_SENSITIVITY_PCT, saved.touchpadSensitivityPct)

        val reloaded = DualScreenConfig.load(ctx)
        assertEquals(DualScreenConfig.MODE_PRESENTATION, reloaded.displayMode)
        assertFalse(reloaded.autoHideFloatingButton)
        assertEquals(DualScreenConfig.TOUCHPAD_ABSOLUTE, reloaded.touchpadMode)
        assertEquals(DualScreenConfig.MAX_SENSITIVITY_PCT, reloaded.touchpadSensitivityPct)
        assertEquals(DualScreenConfig.TAB_GUIDE, reloaded.defaultTab)
        assertEquals(DualScreenConfig.SEARCH_MOEGIRL, reloaded.guideSearchEngine)

        DualScreenConfig.setLastGuideUrl(ctx, "Rance10", "https://alicesoft.fandom.com/wiki/Rance_X")
        assertEquals(
            "https://alicesoft.fandom.com/wiki/Rance_X",
            DualScreenConfig.getLastGuideUrl(ctx, "Rance10")
        )

        val bms = DualScreenConfig.addBookmark(ctx, "Rance10", "兰斯10攻略", "https://example.com/r10")
        assertEquals(1, bms.size)
        val deduped = DualScreenConfig.addBookmark(ctx, "Rance10", "兰斯10攻略2", "https://example.com/r10")
        assertEquals(1, deduped.size)
        assertEquals("兰斯10攻略2", deduped[0].title)
        val afterRemove = DualScreenConfig.removeBookmark(ctx, "Rance10", "https://example.com/r10")
        assertTrue(afterRemove.isEmpty())
    }

    @Test
    fun addressBarResolvesUrlsAndKeywords() {
        assertEquals(
            "https://alice.000.moe",
            DualScreenConfig.resolveAddressBarInput("alice.000.moe", DualScreenConfig.SEARCH_BING)
        )
        assertEquals(
            "https://example.com/guide",
            DualScreenConfig.resolveAddressBarInput("https://example.com/guide", DualScreenConfig.SEARCH_BING)
        )
        val searchUrl = DualScreenConfig.resolveAddressBarInput("战国兰斯 攻略", DualScreenConfig.SEARCH_BING)
        assertTrue(searchUrl.startsWith("https://www.bing.com/search?q="))
    }

    @Test
    fun companionActivityLaunchesInPreviewModeWithoutCrashing() {
        val ctx = RuntimeEnvironment.getApplication()
        DualScreenConfig.save(ctx, DualScreenSettings(defaultTab = DualScreenConfig.TAB_TOUCHPAD))
        val intent = Intent(ctx, DualScreenCompanionActivity::class.java).apply {
            putExtra(DualScreenCompanionActivity.EXTRA_PREVIEW_MODE, true)
        }
        val controller = Robolectric.buildActivity(DualScreenCompanionActivity::class.java, intent)
            .create()
            .resume()
        val activity = controller.get()
        assertNotNull(activity)
        controller.pause().destroy()
    }
}
