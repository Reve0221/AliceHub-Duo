package io.github.kichikuou.xsystem4;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.view.View;
import android.view.WindowManager;
import android.widget.Switch;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.ConscryptMode;
import org.robolectric.shadows.ShadowAlertDialog;
import org.robolectric.shadows.ShadowLooper;

import java.io.File;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 33)
@ConscryptMode(ConscryptMode.Mode.OFF)
public class PrivacySettingsTest {

    private Context context;

    @Before
    public void setUp() {
        context = RuntimeEnvironment.getApplication();
        PrivacyPreferences.INSTANCE.disableAppLock(context);
        PrivacyPreferences.INSTANCE.setSecureScreenEnabled(context, false);
        PrivacySessionController.INSTANCE.resetForTesting();
    }

    @After
    public void tearDown() {
        PrivacyPreferences.INSTANCE.disableAppLock(context);
        PrivacyPreferences.INSTANCE.setSecureScreenEnabled(context, false);
        PrivacySessionController.INSTANCE.resetForTesting();
    }

    @Test
    public void patternIntermediateDotExpansionAndSaltedSha256Verification() {
        assertEquals(Integer.valueOf(1), PrivacyPreferences.INSTANCE.intermediateDot(0, 2));
        assertEquals(Integer.valueOf(4), PrivacyPreferences.INSTANCE.intermediateDot(0, 8));
        assertEquals(Integer.valueOf(4), PrivacyPreferences.INSTANCE.intermediateDot(2, 6));
        assertEquals(Integer.valueOf(3), PrivacyPreferences.INSTANCE.intermediateDot(0, 6));
        assertNull(PrivacyPreferences.INSTANCE.intermediateDot(0, 5));

        List<Integer> normalized = PrivacyPreferences.INSTANCE.normalizePattern(Arrays.asList(0, 2, 8));
        assertEquals(Arrays.asList(0, 1, 2, 5, 8), normalized);

        assertFalse(PrivacyPreferences.INSTANCE.savePatternAndEnable(context, Arrays.asList(0, 1, 2)));
        assertFalse(PrivacyPreferences.INSTANCE.isAppLockEnabled(context));

        assertTrue(PrivacyPreferences.INSTANCE.savePatternAndEnable(context, Arrays.asList(0, 1, 2, 5)));
        assertTrue(PrivacyPreferences.INSTANCE.isAppLockEnabled(context));
        assertTrue(PrivacyPreferences.INSTANCE.verifyPattern(context, Arrays.asList(0, 2, 5))); // expands 0->2 to 0-1-2
        assertFalse(PrivacyPreferences.INSTANCE.verifyPattern(context, Arrays.asList(0, 1, 2, 4)));

        PrivacyPreferences.INSTANCE.disableAppLock(context);
        assertFalse(PrivacyPreferences.INSTANCE.isAppLockEnabled(context));
        assertFalse(PrivacyPreferences.INSTANCE.hasPattern(context));
    }

    @Test
    public void legacyPreferencesMigrateOnceWithoutChangingThePattern() {
        List<Integer> pattern = Arrays.asList(0, 1, 2, 5);
        assertTrue(PrivacyPreferences.INSTANCE.savePatternAndEnable(context, pattern));
        PrivacyState original = new PrivacyStore(context).read();
        assertTrue(context.getSharedPreferences("alicehub_privacy", Context.MODE_PRIVATE).edit()
                .putBoolean("secure_screen", true)
                .putBoolean("app_lock_enabled", true)
                .putString("pattern_salt", original.getSalt())
                .putString("pattern_hash", original.getHash()).commit());
        assertTrue(new File(context.getFilesDir(), "privacy.json").delete());

        assertTrue(PrivacyPreferences.INSTANCE.isSecureScreenEnabled(context));
        assertTrue(PrivacyPreferences.INSTANCE.verifyPattern(context, pattern));
        assertTrue(PrivacySessionController.INSTANCE.isLocked(context));
        PrivacyPreferences.INSTANCE.disableAppLock(context);
        assertFalse(new PrivacyStore(context).read().getLockEnabled());
    }

    @Test
    public void independentStoresSeeUnlockRelockAndCooldownImmediately() {
        PrivacyStore game = new PrivacyStore(context);
        PrivacySessionController session = PrivacySessionController.INSTANCE;
        assertTrue(PrivacyPreferences.INSTANCE.savePatternAndEnable(context, Arrays.asList(0, 1, 2, 5)));
        assertTrue(game.read().getNeedsUnlock());
        for (int i = 1; i < PrivacyPreferences.MAX_FAILED_ATTEMPTS; i++) {
            assertEquals(0, session.recordFailedAttempt());
            assertEquals(i, game.read().getFailures());
        }
        assertTrue(session.recordFailedAttempt() > 0);
        assertTrue(new PrivacyStore(context).read().getCooldownUntil() > 0L);

        session.markUnlocked();
        assertFalse(game.read().getNeedsUnlock());
        assertEquals(0L, game.read().getCooldownUntil());
        assertEquals(0, session.remainingCooldownSeconds());
        session.markLocked();
        assertTrue(game.read().getNeedsUnlock());
    }

    @Test
    public void onlyLastStoppedActivityRelocksAndDuplicateLockScreenFinishes() {
        PrivacySessionController session = PrivacySessionController.INSTANCE;
        try (ActivityController<Activity> game = Robolectric.buildActivity(Activity.class).create().start();
             ActivityController<AppLockActivity> lock = Robolectric.buildActivity(AppLockActivity.class)) {
            assertTrue(PrivacyPreferences.INSTANCE.savePatternAndEnable(context, Arrays.asList(0, 1, 2, 5)));
            assertTrue(session.shouldLaunchLockScreen(game.get()));
            lock.create().start();
            session.markUnlocked();
            lock.resume();
            assertTrue(lock.get().isFinishing());
            lock.pause().stop();
            assertFalse(session.shouldLaunchLockScreen(game.get()));
            game.resume().pause().stop();
            assertTrue(session.isLocked(context));
            game.restart().start();
            assertTrue(session.shouldLaunchLockScreen(game.get()));
        }
    }

    @Test
    public void privacyPopupHasOnlySecureScreenAndAppLockNoNotificationToggle() {
        ActivityController<SettingsActivity> controller = Robolectric.buildActivity(SettingsActivity.class)
                .create().start().resume();
        SettingsActivity activity = controller.get();
        ShadowLooper.idleMainLooper();

        View row = activity.findViewById(R.id.row_settings_privacy);
        assertNotNull(row);
        row.performClick();
        ShadowLooper.idleMainLooper();

        AlertDialog dialog = ShadowAlertDialog.getLatestAlertDialog();
        assertNotNull("Expected privacy settings popup dialog", dialog);

        View secureCard = dialog.findViewById(R.id.privacy_card_secure_screen);
        Switch secureSwitch = dialog.findViewById(R.id.privacy_switch_secure_screen);
        View appLockCard = dialog.findViewById(R.id.privacy_card_app_lock);
        Switch appLockSwitch = dialog.findViewById(R.id.privacy_switch_app_lock);
        View changeRow = dialog.findViewById(R.id.privacy_row_change_pattern);

        assertNotNull(secureCard);
        assertNotNull(secureSwitch);
        assertNotNull(appLockCard);
        assertNotNull(appLockSwitch);
        assertEquals(View.GONE, changeRow.getVisibility());

        // Ensure no notification hiding toggle exists in the popup
        ArrayList<View> notifMatches = new ArrayList<>();
        dialog.getWindow().getDecorView().findViewsWithText(notifMatches, "notification", View.FIND_VIEWS_WITH_TEXT);
        assertTrue("Notification hiding option must not be included", notifMatches.isEmpty());

        // Toggle Secure Screen ON -> FLAG_SECURE applied immediately to activity & dialog
        secureCard.performClick();
        ShadowLooper.idleMainLooper();
        assertTrue(PrivacyPreferences.INSTANCE.isSecureScreenEnabled(context));
        assertTrue(secureSwitch.isChecked());
        int actFlags = activity.getWindow().getAttributes().flags;
        assertTrue((actFlags & WindowManager.LayoutParams.FLAG_SECURE) != 0);

        // Toggle App Lock ON -> draw & confirm pattern
        appLockCard.performClick();
        ShadowLooper.idleMainLooper();
        AlertDialog patternDialog = ShadowAlertDialog.getLatestAlertDialog();
        assertNotNull(patternDialog);
        PatternLockView patternView = patternDialog.findViewById(R.id.privacy_pattern_view);
        assertNotNull(patternView);

        // Step 1: draw 0-1-2-5, Step 2: confirm 0-1-2-5
        patternView.simulatePattern(Arrays.asList(0, 1, 2, 5));
        ShadowLooper.idleMainLooper();
        patternView.simulatePattern(Arrays.asList(0, 1, 2, 5));
        ShadowLooper.idleMainLooper();

        assertTrue(PrivacyPreferences.INSTANCE.isAppLockEnabled(context));
        assertTrue(appLockSwitch.isChecked());
        assertEquals(View.VISIBLE, changeRow.getVisibility());
        assertFalse(PrivacySessionController.INSTANCE.isLocked(context));
    }

    @Test
    public void appLockActivityUnlocksWithCorrectPatternAndRejectsWrongPattern() {
        assertTrue(PrivacyPreferences.INSTANCE.savePatternAndEnable(context, Arrays.asList(0, 3, 6, 7)));
        PrivacySessionController.INSTANCE.markLocked();
        assertTrue(PrivacySessionController.INSTANCE.isLocked(context));

        ActivityController<AppLockActivity> lockController = Robolectric.buildActivity(AppLockActivity.class)
                .create().start().resume();
        AppLockActivity lockActivity = lockController.get();
        int lockFlags = lockActivity.getWindow().getAttributes().flags;
        assertTrue((lockFlags & WindowManager.LayoutParams.FLAG_SECURE) != 0);

        PatternLockView patternView = lockActivity.findViewById(R.id.privacy_pattern_view);
        assertNotNull(patternView);

        // Wrong pattern stays locked
        patternView.simulatePattern(Arrays.asList(0, 1, 2, 5));
        ShadowLooper.idleMainLooper();
        assertTrue(PrivacySessionController.INSTANCE.isLocked(context));
        assertFalse(lockActivity.isFinishing());

        // Correct pattern unlocks and finishes
        patternView.simulatePattern(Arrays.asList(0, 3, 6, 7));
        ShadowLooper.idleMainLooper();
        assertFalse(PrivacySessionController.INSTANCE.isLocked(context));
        assertTrue(lockActivity.isFinishing());
    }
}
