package io.github.kichikuou.xsystem4;

import android.content.Context;
import android.content.Intent;
import android.view.Display;
import android.view.MotionEvent;

import kotlin.Pair;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.ConscryptMode;

import java.util.Arrays;
import java.util.Collections;
import java.util.List;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
@ConscryptMode(ConscryptMode.Mode.OFF)
public class DualScreenSupportTest {

    @Test
    public void displayDetectorPicksRetroidPocketDuoBottomScreen() {
        DisplayDescriptor top = new DisplayDescriptor(
                Display.DEFAULT_DISPLAY,
                "Built-in Screen",
                1920,
                1080,
                120f,
                Display.FLAG_SECURE,
                Display.STATE_ON,
                true
        );
        DisplayDescriptor rpDuoBottom = new DisplayDescriptor(
                2,
                "Secondary AMOLED",
                1240,
                1080,
                120f,
                0,
                Display.STATE_ON,
                true
        );
        DisplayDescriptor scrcpyVirtual = new DisplayDescriptor(
                5,
                "scrcpy VirtualDisplay",
                1920,
                1080,
                60f,
                Display.FLAG_PRIVATE,
                Display.STATE_ON,
                true
        );

        DisplayDescriptor picked = DualScreenDisplayDetector.INSTANCE.pickBestSecondaryDisplay(
                Arrays.asList(top, scrcpyVirtual, rpDuoBottom),
                Display.DEFAULT_DISPLAY,
                Collections.<Integer>emptySet()
        );
        assertNotNull(picked);
        assertEquals(2, picked.getDisplayId());
    }

    @Test
    public void displayDetectorSupportsScreenSwapWhenGameRunsOnBottomDisplay() {
        DisplayDescriptor top = new DisplayDescriptor(
                Display.DEFAULT_DISPLAY,
                "Built-in Top",
                1920,
                1080,
                120f,
                0,
                Display.STATE_ON,
                true
        );
        DisplayDescriptor bottom = new DisplayDescriptor(
                2,
                "Built-in Bottom",
                1240,
                1080,
                120f,
                Display.FLAG_PRESENTATION,
                Display.STATE_ON,
                true
        );

        DisplayDescriptor picked = DualScreenDisplayDetector.INSTANCE.pickBestSecondaryDisplay(
                Arrays.asList(top, bottom),
                2,
                Collections.singleton(2)
        );
        assertNotNull(picked);
        assertEquals(Display.DEFAULT_DISPLAY, picked.getDisplayId());
    }

    @Test
    public void displayDetectorIgnoresOffAndPrivateVirtualDisplays() {
        DisplayDescriptor top = new DisplayDescriptor(0, "Built-in", 1920, 1080, 60f, 0, Display.STATE_ON, true);
        DisplayDescriptor offSub = new DisplayDescriptor(2, "Sub", 1240, 1080, 60f, Display.FLAG_PRESENTATION, Display.STATE_OFF, true);
        DisplayDescriptor priv = new DisplayDescriptor(3, "Overlay", 1280, 720, 60f, Display.FLAG_PRIVATE, Display.STATE_ON, true);

        DisplayDescriptor picked = DualScreenDisplayDetector.INSTANCE.pickBestSecondaryDisplay(
                Arrays.asList(top, offSub, priv),
                0,
                Collections.singleton(2)
        );
        assertNull(picked);
    }

    @Test
    public void configPersistsAndClampsSensitivityAndGuideState() {
        Context ctx = RuntimeEnvironment.getApplication();
        DualScreenSettings saved = DualScreenConfig.INSTANCE.save(
                ctx,
                new DualScreenSettings(
                        true,
                        DualScreenConfig.MODE_PRESENTATION,
                        false,
                        DualScreenConfig.TOUCHPAD_ABSOLUTE,
                        999,
                        false,
                        DualScreenConfig.TAB_GUIDE,
                        DualScreenConfig.SEARCH_MOEGIRL,
                        true,
                        true,
                        true
                )
        );
        assertEquals(DualScreenConfig.MAX_SENSITIVITY_PCT, saved.getTouchpadSensitivityPct());

        DualScreenSettings reloaded = DualScreenConfig.INSTANCE.load(ctx);
        assertEquals(DualScreenConfig.MODE_PRESENTATION, reloaded.getDisplayMode());
        assertFalse(reloaded.getAutoHideFloatingButton());
        assertEquals(DualScreenConfig.TOUCHPAD_ABSOLUTE, reloaded.getTouchpadMode());
        assertEquals(DualScreenConfig.MAX_SENSITIVITY_PCT, reloaded.getTouchpadSensitivityPct());
        assertEquals(DualScreenConfig.TAB_GUIDE, reloaded.getDefaultTab());
        assertEquals(DualScreenConfig.SEARCH_MOEGIRL, reloaded.getGuideSearchEngine());
        assertTrue(reloaded.getBindAudioToGameDisplay());
        assertTrue(reloaded.getPreferGameOnSecondaryDisplay());

        DualScreenConfig.INSTANCE.setLastGuideUrl(ctx, "Rance10", "https://alicesoft.fandom.com/wiki/Rance_X");
        assertEquals(
                "https://alicesoft.fandom.com/wiki/Rance_X",
                DualScreenConfig.INSTANCE.getLastGuideUrl(ctx, "Rance10")
        );

        List<DualScreenBookmark> bms = DualScreenConfig.INSTANCE.addBookmark(ctx, "Rance10", "兰斯10攻略", "https://example.com/r10");
        assertEquals(1, bms.size());
        List<DualScreenBookmark> deduped = DualScreenConfig.INSTANCE.addBookmark(ctx, "Rance10", "兰斯10攻略2", "https://example.com/r10");
        assertEquals(1, deduped.size());
        assertEquals("兰斯10攻略2", deduped.get(0).getTitle());
        List<DualScreenBookmark> afterRemove = DualScreenConfig.INSTANCE.removeBookmark(ctx, "Rance10", "https://example.com/r10");
        assertTrue(afterRemove.isEmpty());
    }

    @Test
    public void addressBarResolvesUrlsAndKeywords() {
        assertEquals(
                "https://alice.000.moe",
                DualScreenConfig.INSTANCE.resolveAddressBarInput("alice.000.moe", DualScreenConfig.SEARCH_BING)
        );
        assertEquals(
                "https://example.com/guide",
                DualScreenConfig.INSTANCE.resolveAddressBarInput("https://example.com/guide", DualScreenConfig.SEARCH_BING)
        );
        String searchUrl = DualScreenConfig.INSTANCE.resolveAddressBarInput("战国兰斯 攻略", DualScreenConfig.SEARCH_BING);
        assertTrue(searchUrl.startsWith("https://www.bing.com/search?q="));
    }

    @Test
    public void companionActivityLaunchesInPreviewModeWithoutCrashing() {
        Context ctx = RuntimeEnvironment.getApplication();
        DualScreenConfig.INSTANCE.save(
                ctx,
                new DualScreenSettings(
                        true,
                        DualScreenConfig.MODE_AUTO_ACTIVITY,
                        true,
                        DualScreenConfig.TOUCHPAD_RELATIVE,
                        DualScreenConfig.DEFAULT_SENSITIVITY_PCT,
                        true,
                        DualScreenConfig.TAB_TOUCHPAD,
                        DualScreenConfig.SEARCH_BING,
                        true,
                        true,
                        false
                )
        );
        Intent intent = new Intent(ctx, DualScreenCompanionActivity.class);
        intent.putExtra(DualScreenCompanionActivity.EXTRA_PREVIEW_MODE, true);
        ActivityController<DualScreenCompanionActivity> controller =
                Robolectric.buildActivity(DualScreenCompanionActivity.class, intent)
                        .create()
                        .resume();
        assertNotNull(controller.get());
        controller.pause().destroy();
    }

    @Test
    public void mouseButtonMaskTransitionsMatchSdlAndroidMouseContract() {
        int mask = 0;
        Pair<Boolean, Integer> pressLeft = DualScreenSessionBridge.INSTANCE.computeNextMouseButtonMask(
                mask, MotionEvent.BUTTON_PRIMARY, true);
        assertTrue(pressLeft.getFirst());
        mask = pressLeft.getSecond();
        assertEquals(MotionEvent.BUTTON_PRIMARY, mask);

        // 重复按下同一键不应重复触发
        Pair<Boolean, Integer> dupLeft = DualScreenSessionBridge.INSTANCE.computeNextMouseButtonMask(
                mask, MotionEvent.BUTTON_PRIMARY, true);
        assertFalse(dupLeft.getFirst());

        // 按住左键同时按下右键
        Pair<Boolean, Integer> pressRight = DualScreenSessionBridge.INSTANCE.computeNextMouseButtonMask(
                mask, MotionEvent.BUTTON_SECONDARY, true);
        assertTrue(pressRight.getFirst());
        mask = pressRight.getSecond();
        assertEquals(MotionEvent.BUTTON_PRIMARY | MotionEvent.BUTTON_SECONDARY, mask);

        // 松开左键后仅剩右键 bit
        Pair<Boolean, Integer> releaseLeft = DualScreenSessionBridge.INSTANCE.computeNextMouseButtonMask(
                mask, MotionEvent.BUTTON_PRIMARY, false);
        assertTrue(releaseLeft.getFirst());
        mask = releaseLeft.getSecond();
        assertEquals(MotionEvent.BUTTON_SECONDARY, mask);

        // 松开右键后位掩码清零，SDL_androidmouse 计算 last_state & ~0 才能正确触发释放
        Pair<Boolean, Integer> releaseRight = DualScreenSessionBridge.INSTANCE.computeNextMouseButtonMask(
                mask, MotionEvent.BUTTON_SECONDARY, false);
        assertTrue(releaseRight.getFirst());
        assertEquals(Integer.valueOf(0), releaseRight.getSecond());
    }

    @Test
    public void companionActivitySupportsSettingsTabAsDefault() {
        Context ctx = RuntimeEnvironment.getApplication();
        DualScreenConfig.INSTANCE.save(
                ctx,
                new DualScreenSettings(
                        true,
                        DualScreenConfig.MODE_AUTO_ACTIVITY,
                        true,
                        DualScreenConfig.TOUCHPAD_RELATIVE,
                        DualScreenConfig.DEFAULT_SENSITIVITY_PCT,
                        true,
                        DualScreenConfig.TAB_SETTINGS,
                        DualScreenConfig.SEARCH_BING,
                        true,
                        true,
                        false
                )
        );
        assertEquals(DualScreenConfig.TAB_SETTINGS, DualScreenConfig.INSTANCE.load(ctx).getDefaultTab());
        Intent intent = new Intent(ctx, DualScreenCompanionActivity.class);
        intent.putExtra(DualScreenCompanionActivity.EXTRA_PREVIEW_MODE, true);
        ActivityController<DualScreenCompanionActivity> controller =
                Robolectric.buildActivity(DualScreenCompanionActivity.class, intent)
                        .create()
                        .resume();
        assertNotNull(controller.get());
        controller.pause().destroy();
    }

    @Test
    public void dismissByUserPreventsAutoReopenUntilExplicitReopen() {
        DualScreenSessionBridge.INSTANCE.reopenCompanionByUser();
        assertFalse(DualScreenSessionBridge.INSTANCE.getUserDismissedInCurrentSession());

        DualScreenSessionBridge.INSTANCE.dismissByUser();
        assertTrue(DualScreenSessionBridge.INSTANCE.getUserDismissedInCurrentSession());

        DualScreenSessionBridge.INSTANCE.reopenCompanionByUser();
        assertFalse(DualScreenSessionBridge.INSTANCE.getUserDismissedInCurrentSession());
    }

    @Test
    public void presentationCapabilityRejectsDefaultDisplayAndAcceptsSecondaryPresentation() {
        DisplayDescriptor mainTop = new DisplayDescriptor(
                Display.DEFAULT_DISPLAY, "内置屏幕", 1920, 1080, 60f, 0, Display.STATE_ON, true
        );
        DisplayDescriptor rpDuoBottom = new DisplayDescriptor(
                2, "内置屏幕#2", 1280, 960, 60f, Display.FLAG_PRESENTATION, Display.STATE_ON, true
        );
        DisplayDescriptor rpDuoBottomNoFlag = new DisplayDescriptor(
                2, "内置屏幕#2", 1280, 960, 60f, 0, Display.STATE_ON, true
        );
        assertFalse(DualScreenDisplayDetector.INSTANCE.canHostPresentation(mainTop));
        assertTrue(DualScreenDisplayDetector.INSTANCE.canHostPresentation(rpDuoBottom));
        assertFalse(DualScreenDisplayDetector.INSTANCE.canHostPresentation(rpDuoBottomNoFlag));
    }

    @Test
    public void addressBarRejectsDangerousFileAndJavascriptSchemes() {
        String fileAttempt = DualScreenConfig.INSTANCE.resolveAddressBarInput(
                "file:///data/data/io.github.alicehub.duo/files/dual_screen_config.json",
                DualScreenConfig.SEARCH_BING
        );
        assertTrue(fileAttempt.startsWith("https://www.bing.com/search?q="));

        String jsAttempt = DualScreenConfig.INSTANCE.resolveAddressBarInput(
                "javascript:alert(1)",
                DualScreenConfig.SEARCH_BING
        );
        assertTrue(jsAttempt.startsWith("https://www.bing.com/search?q="));
    }

    @Test
    public void displayModeAndBindAudioTransitionsStayConsistent() {
        DualScreenSettings initial = new DualScreenSettings();
        assertEquals(DualScreenConfig.MODE_PRESENTATION, initial.getDisplayMode());
        assertTrue(initial.getBindAudioToGameDisplay());

        DualScreenSettings activityMode = DualScreenConfig.INSTANCE.withDisplayMode(
                initial, DualScreenConfig.MODE_AUTO_ACTIVITY
        );
        assertEquals(DualScreenConfig.MODE_AUTO_ACTIVITY, activityMode.getDisplayMode());
        assertFalse(activityMode.getBindAudioToGameDisplay());

        DualScreenSettings rebound = DualScreenConfig.INSTANCE.withBindAudio(activityMode, true);
        assertTrue(rebound.getBindAudioToGameDisplay());
        assertEquals(DualScreenConfig.MODE_PRESENTATION, rebound.getDisplayMode());
    }

    @Test
    public void rapidSameLengthSensitivityUpdatesNeverServeStaleCache() {
        Context ctx = RuntimeEnvironment.getApplication();
        DualScreenConfig.INSTANCE.save(ctx, new DualScreenSettings(
                true, DualScreenConfig.MODE_PRESENTATION, true,
                DualScreenConfig.TOUCHPAD_RELATIVE, 120, true,
                DualScreenConfig.TAB_TOUCHPAD, DualScreenConfig.SEARCH_BING, true, true, false
        ));
        assertEquals(120, DualScreenConfig.INSTANCE.load(ctx).getTouchpadSensitivityPct());

        DualScreenConfig.INSTANCE.save(ctx, new DualScreenSettings(
                true, DualScreenConfig.MODE_PRESENTATION, true,
                DualScreenConfig.TOUCHPAD_RELATIVE, 150, true,
                DualScreenConfig.TAB_TOUCHPAD, DualScreenConfig.SEARCH_BING, true, true, false
        ));
        assertEquals(150, DualScreenConfig.INSTANCE.load(ctx).getTouchpadSensitivityPct());
    }

    @Test
    public void newMouseButtonPressCancelsPendingDelayedClickRelease() {
        DualScreenSessionBridge.INSTANCE.sendMouseClick(MotionEvent.BUTTON_PRIMARY, 60L);
        assertTrue(DualScreenSessionBridge.INSTANCE.hasPendingMouseReleaseForTest(MotionEvent.BUTTON_PRIMARY));

        // 模拟 35ms 后第二次按下进入拖动：必须立刻取消前一次点击的延迟抬起任务
        DualScreenSessionBridge.INSTANCE.sendMouseButton(MotionEvent.BUTTON_PRIMARY, true);
        assertFalse(DualScreenSessionBridge.INSTANCE.hasPendingMouseReleaseForTest(MotionEvent.BUTTON_PRIMARY));

        DualScreenSessionBridge.INSTANCE.releaseAllMouseButtons();
        assertFalse(DualScreenSessionBridge.INSTANCE.hasPendingMouseReleaseForTest(MotionEvent.BUTTON_PRIMARY));
    }
}
