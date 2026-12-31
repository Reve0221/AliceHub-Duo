package io.github.kichikuou.xsystem4;

import android.app.Activity;
import android.app.AlertDialog;
import android.os.Looper;
import android.view.View;
import android.widget.EditText;
import android.widget.ListAdapter;
import android.widget.ListView;
import android.widget.TextView;

import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.Shadows;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.annotation.Config;
import org.robolectric.shadows.ShadowAlertDialog;
import org.robolectric.shadows.ShadowEnvironment;

import java.io.File;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertTrue;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class LauncherCategoryFilterTest {

    @Before
    public void setUp() {
        ShadowEnvironment.setExternalStorageState(android.os.Environment.MEDIA_MOUNTED);
        Activity activity = Robolectric.buildActivity(Activity.class).setup().get();
        activity.getSharedPreferences("alicehub_settings", 0).edit().clear().commit();
        AppSettings.INSTANCE.completeOnboarding(activity, false);
        AppSettings.INSTANCE.setUpdateCheckEnabled(activity, false);
    }

    @Test
    public void builtInCatalogEngineCountsAndKeyGamesMatchCanonicalSplit() {
        List<String> allIds = GameCatalog.builtInSelectOrder();
        assertEquals(173, allIds.size());

        int sys4 = 0;
        int sys35 = 0;
        int sys13 = 0;
        for (String id : allIds) {
            GameEngine engine = GameCatalog.catalogEngine(id);
            if (engine == GameEngine.SYSTEM4) {
                sys4++;
            } else if (engine == GameEngine.SYSTEM35) {
                sys35++;
            } else if (engine == GameEngine.SYSTEM13) {
                sys13++;
            }
        }
        assertEquals(81, sys4);
        assertEquals(53, sys35);
        assertEquals(39, sys13);

        assertEquals(GameEngine.SYSTEM4, GameCatalog.catalogEngine(GameCatalog.ID_RANCE10));
        assertEquals(GameEngine.SYSTEM4, GameCatalog.catalogEngine(GameCatalog.ID_HAHARANMAN));
        assertEquals(GameEngine.SYSTEM4, GameCatalog.catalogEngine(GameCatalog.ID_OYAKORANKAN));
        assertEquals(GameEngine.SYSTEM4, GameCatalog.catalogEngine(GameCatalog.ID_ESCALAYER_REBOOT));

        assertEquals(GameEngine.SYSTEM35, GameCatalog.catalogEngine(GameCatalog.ID_KICHIKUOU));
        assertEquals(GameEngine.SYSTEM35, GameCatalog.catalogEngine(GameCatalog.ID_RANCE04));
        assertEquals(GameEngine.SYSTEM35, GameCatalog.catalogEngine(GameCatalog.ID_RANCE5D));
        assertEquals(GameEngine.SYSTEM35, GameCatalog.catalogEngine(GameCatalog.ID_DAIAKUJI));
        assertEquals(GameEngine.SYSTEM35, GameCatalog.catalogEngine(GameCatalog.ID_RANCE1CLASSIC));
        assertEquals(GameEngine.SYSTEM35, GameCatalog.catalogEngine(GameCatalog.ID_DRSTOP));
        assertEquals(GameEngine.SYSTEM35, GameCatalog.catalogEngine(GameCatalog.ID_TOUSHIN1));

        assertEquals(GameEngine.SYSTEM13, GameCatalog.catalogEngine(GameCatalog.ID_RANCE41));
        assertEquals(GameEngine.SYSTEM13, GameCatalog.catalogEngine(GameCatalog.ID_RANCE42));
        assertEquals(GameEngine.SYSTEM13, GameCatalog.catalogEngine(GameCatalog.ID_YAKATA1));
        assertEquals(GameEngine.SYSTEM13, GameCatalog.catalogEngine(GameCatalog.ID_YAKATA2));
        assertEquals(GameEngine.SYSTEM13, GameCatalog.catalogEngine(GameCatalog.ID_YAKATA3));
        assertEquals(GameEngine.SYSTEM13, GameCatalog.catalogEngine(GameCatalog.ID_ONLYYOU));
        assertEquals(GameEngine.SYSTEM13, GameCatalog.catalogEngine(GameCatalog.ID_NINGYO));
    }

    @Test
    public void resolveEnginePrefersInstalledDirectoryOverCatalogFallback() throws IOException {
        Activity activity = Robolectric.buildActivity(Activity.class).setup().get();
        File root = new File(activity.getFilesDir(), "engine_resolve_test");

        // Uninstalled falls back to catalog engine.
        GameDescriptor drstopDesc = GameCatalog.INSTANCE.descriptorFor(activity, GameCatalog.ID_DRSTOP, null);
        assertEquals(GameEngine.SYSTEM35, GameCatalog.resolveEngine(drstopDesc, null));

        // Installed PC-98 ADISK.DAT copy overrides catalog fallback to SYSTEM13.
        File sys13Dir = new File(root, "drstop_pc98");
        assertTrue(sys13Dir.mkdirs() || sys13Dir.isDirectory());
        assertTrue(new File(sys13Dir, "ADISK.DAT").createNewFile());
        assertTrue(new File(sys13Dir, "ACG.DAT").createNewFile());
        Item sys13Item = new Item("drstop_pc98", sys13Dir, root, null, null, null);
        assertEquals(GameEngine.SYSTEM13, GameCatalog.resolveEngine(drstopDesc, sys13Item));

        // Installed ALD directory resolves to SYSTEM35.
        File sys35Dir = new File(root, "custom_sys35");
        assertTrue(sys35Dir.mkdirs() || sys35Dir.isDirectory());
        assertTrue(new File(sys35Dir, "DS_SA.ALD").createNewFile());
        GameDescriptor customDesc = GameCatalog.INSTANCE.descriptorFor(
                activity, GameCatalog.PREFIX_CUSTOM + "custom_sys35", null);
        Item sys35Item = new Item("custom_sys35", sys35Dir, root, null, null, null);
        assertEquals(GameEngine.SYSTEM35, GameCatalog.resolveEngine(customDesc, sys35Item));

        // Installed AIN directory resolves to SYSTEM4.
        File sys4Dir = new File(root, "custom_sys4");
        assertTrue(sys4Dir.mkdirs() || sys4Dir.isDirectory());
        assertTrue(new File(sys4Dir, "AliceStart.ini").createNewFile());
        assertTrue(new File(sys4Dir, "Custom.ain").createNewFile());
        Item sys4Item = new Item("custom_sys4", sys4Dir, root, null, null, null);
        assertEquals(GameEngine.SYSTEM4, GameCatalog.resolveEngine(customDesc, sys4Item));
    }

    @Test
    public void launcherChipsCombinePrimaryAndEngineFiltersAndEmptyStates() {
        try (ActivityController<LauncherActivity> controller =
                     Robolectric.buildActivity(LauncherActivity.class).setup()) {
            LauncherActivity launcher = controller.get();
            ListView listView = launcher.findViewById(R.id.list);
            TextView emptyView = launcher.findViewById(R.id.search_empty_view);
            ListAdapter adapter = listView.getAdapter();
            assertNotNull(adapter);

            TextView chipAll = launcher.findViewById(R.id.filter_chip_all);
            TextView chipFav = launcher.findViewById(R.id.filter_chip_favorites);
            TextView chipInstalled = launcher.findViewById(R.id.filter_chip_installed);
            TextView engine = launcher.findViewById(R.id.filter_chip_engine);
            TextView chipSys4 = launcher.findViewById(R.id.filter_chip_system4);
            TextView chipSys35 = launcher.findViewById(R.id.filter_chip_system35);
            TextView chipSys13 = launcher.findViewById(R.id.filter_chip_system13);

            assertTrue(chipAll.isSelected());
            assertFalse(engine.isSelected());
            assertEquals(View.GONE, chipSys4.getVisibility());
            assertEquals(View.GONE, chipSys35.getVisibility());
            assertEquals(View.GONE, chipSys13.getVisibility());
            engine.performClick();
            assertTrue(chipAll.isSelected());
            assertEquals(View.VISIBLE, chipSys4.getVisibility());
            assertEquals(View.VISIBLE, chipSys35.getVisibility());
            assertEquals(View.VISIBLE, chipSys13.getVisibility());
            engine.performClick();
            assertEquals(View.GONE, chipSys4.getVisibility());
            assertEquals(173, adapter.getCount());
            assertEquals(View.GONE, emptyView.getVisibility());

            // Empty favorites shows localized empty state.
            chipFav.performClick();
            assertTrue(chipFav.isSelected());
            assertFalse(chipAll.isSelected());
            assertEquals(0, adapter.getCount());
            // ListView.setSelection(0) can query getItemId(0) on an empty
            // adapter; it must return the invalid id instead of indexing an empty list.
            assertEquals(android.widget.AdapterView.INVALID_ROW_ID, adapter.getItemId(0));
            assertEquals(View.VISIBLE, emptyView.getVisibility());
            assertEquals(View.GONE, listView.getVisibility());
            assertEquals(launcher.getString(R.string.launcher_empty_favorites), emptyView.getText().toString());

            // Empty installed shows localized empty state.
            chipInstalled.performClick();
            assertTrue(chipInstalled.isSelected());
            assertEquals(0, adapter.getCount());
            assertEquals(View.VISIBLE, emptyView.getVisibility());
            assertEquals(launcher.getString(R.string.launcher_empty_installed), emptyView.getText().toString());

            // Star one System 4 game and one System 3.5 game, then resume.
            AppSettings.INSTANCE.setGameFavorite(launcher, GameCatalog.ID_RANCE10, true);
            AppSettings.INSTANCE.setGameFavorite(launcher, GameCatalog.ID_KICHIKUOU, true);
            controller.pause().resume();
            Shadows.shadowOf(Looper.getMainLooper()).idle();

            // Favorites tab displays the two starred games flat (no redundant section header).
            chipFav.performClick();
            assertEquals(2, adapter.getCount());
            assertEquals(View.GONE, emptyView.getVisibility());
            assertEquals(View.VISIBLE, listView.getVisibility());
            assertTrue(adapter.getItem(0) instanceof GameSelectEntry);
            assertTrue(adapter.getItem(1) instanceof GameSelectEntry);

            // Engine is a refinement: All stays selected while an engine sub-chip is chosen.
            chipAll.performClick();
            engine.performClick();
            assertEngineControl(engine, true);
            assertTrue(chipAll.isSelected());
            assertFalse(chipSys4.isSelected());

            chipSys4.performClick();
            assertTrue(chipAll.isSelected());
            assertTrue(chipSys4.isSelected());
            assertFalse(chipSys35.isSelected());
            assertFalse(chipSys13.isSelected());
            assertEngineControl(engine, true);
            assertEquals(View.VISIBLE, launcher.findViewById(R.id.engine_subfilter_scroll).getVisibility());
            List<String> sys4Ids = collectGameIds(adapter);
            assertEquals(81, sys4Ids.size());
            assertTrue(sys4Ids.contains(GameCatalog.ID_RANCE10));
            assertFalse(sys4Ids.contains(GameCatalog.ID_KICHIKUOU));
            assertFalse(sys4Ids.contains(GameCatalog.ID_RANCE41));

            // Switching engine keeps the primary category highlighted as well.
            chipSys35.performClick();
            assertTrue(chipAll.isSelected());
            assertFalse(chipSys4.isSelected());
            assertTrue(chipSys35.isSelected());
            assertFalse(engine.isSelected());
            List<String> sys35Ids = collectGameIds(adapter);
            assertEquals(53, sys35Ids.size());
            assertTrue(sys35Ids.contains(GameCatalog.ID_KICHIKUOU));
            assertFalse(sys35Ids.contains(GameCatalog.ID_RANCE10));
            assertFalse(sys35Ids.contains(GameCatalog.ID_RANCE41));

            chipSys13.performClick();
            assertTrue(chipAll.isSelected());
            assertTrue(chipSys13.isSelected());
            assertFalse(chipSys35.isSelected());
            List<String> sys13Ids = collectGameIds(adapter);
            assertEquals(39, sys13Ids.size());
            assertTrue(sys13Ids.contains(GameCatalog.ID_RANCE41));
            assertFalse(sys13Ids.contains(GameCatalog.ID_RANCE10));

            // Search combines with both the primary filter and the engine refinement.
            EditText searchInput = launcher.findViewById(R.id.search_input);
            searchInput.setText("rance10");
            Shadows.shadowOf(Looper.getMainLooper()).idleFor(150, java.util.concurrent.TimeUnit.MILLISECONDS);
            assertEquals(0, adapter.getCount());
            assertEquals(View.VISIBLE, emptyView.getVisibility());
            assertEquals(launcher.getString(R.string.search_empty), emptyView.getText().toString());
            searchInput.setText("rance41");
            Shadows.shadowOf(Looper.getMainLooper()).idleFor(150, java.util.concurrent.TimeUnit.MILLISECONDS);
            assertEquals(1, adapter.getCount());
            assertEquals(GameCatalog.ID_RANCE41,
                    ((GameSelectEntry) adapter.getItem(0)).getDescriptor().getId());
            searchInput.setText("");
            Shadows.shadowOf(Looper.getMainLooper()).idleFor(150, java.util.concurrent.TimeUnit.MILLISECONDS);

            // Favorites and Installed intersect with the still-selected System 1-3 refinement.
            chipFav.performClick();
            assertTrue(chipFav.isSelected());
            assertFalse(chipAll.isSelected());
            assertTrue(chipSys13.isSelected());
            assertEquals(View.VISIBLE, launcher.findViewById(R.id.engine_subfilter_scroll).getVisibility());
            assertEquals(0, adapter.getCount());
            assertEquals(View.VISIBLE, emptyView.getVisibility());
            assertEquals(launcher.getString(R.string.launcher_empty_engine), emptyView.getText().toString());

            chipAll.performClick();
            chipSys35.performClick();
            chipFav.performClick();
            List<String> favoriteSys35 = collectGameIds(adapter);
            assertEquals(1, favoriteSys35.size());
            assertEquals(GameCatalog.ID_KICHIKUOU, favoriteSys35.get(0));
            assertTrue(chipFav.isSelected());
            assertFalse(chipAll.isSelected());
            assertTrue(chipSys35.isSelected());
            assertEngineControl(engine, true);

            chipInstalled.performClick();
            assertTrue(chipInstalled.isSelected());
            assertFalse(chipFav.isSelected());
            assertTrue(chipSys35.isSelected());
            assertEquals(View.VISIBLE, launcher.findViewById(R.id.engine_subfilter_scroll).getVisibility());
            assertEquals(View.VISIBLE, emptyView.getVisibility());
            assertEquals(launcher.getString(R.string.launcher_empty_engine), emptyView.getText().toString());

            // Collapsing only flips the disclosure arrow. It neither changes the primary
            // highlight nor clears/promotes the selected engine or changes the result set.
            chipAll.performClick();
            assertEquals(53, collectGameIds(adapter).size());
            engine.performClick();
            assertEngineControl(engine, false);
            assertTrue(chipAll.isSelected());
            assertFalse(engine.isSelected());
            assertTrue(chipSys35.isSelected());
            assertEquals(View.GONE, chipSys35.getVisibility());
            assertEquals(53, collectGameIds(adapter).size());

            // Expanding again reveals the same highlighted engine; tapping the active
            // engine a second time clears the optional refinement without changing primary.
            engine.performClick();
            assertEngineControl(engine, true);
            assertTrue(chipSys35.isSelected());
            chipSys35.performClick();
            assertFalse(chipSys35.isSelected());
            assertTrue(chipAll.isSelected());
            assertEngineControl(engine, true);
            assertEquals(173, collectGameIds(adapter).size());
        }
    }

    @Test
    public void defaultHomeFilterPersistenceSettingsDialogAndLauncherSync() {
        Activity probe = Robolectric.buildActivity(Activity.class).setup().get();
        assertEquals(LauncherHomeFilter.ALL, AppSettings.INSTANCE.getDefaultHomeFilter(probe));
        assertEquals(LauncherHomeFilter.ALL, LauncherHomeFilter.fromKey("unknown_key"));

        // Configure Default Home via SettingsActivity single-choice dialog.
        try (ActivityController<SettingsActivity> settingsController =
                     Robolectric.buildActivity(SettingsActivity.class).setup()) {
            SettingsActivity settings = settingsController.get();
            TextView valueView = settings.findViewById(R.id.value_settings_default_home);
            assertEquals(settings.getString(R.string.launcher_filter_all), valueView.getText().toString());

            settings.findViewById(R.id.row_settings_default_home).performClick();
            Shadows.shadowOf(Looper.getMainLooper()).idle();

            AlertDialog dialog = ShadowAlertDialog.getLatestAlertDialog();
            assertNotNull(dialog);
            assertTrue(dialog.isShowing());
            assertEquals(6, dialog.getListView().getCount());

            // Select System 3.5 (index 4).
            dialog.getListView().performItemClick(
                    dialog.getListView().getChildAt(4), 4, dialog.getListView().getItemIdAtPosition(4));
            Shadows.shadowOf(Looper.getMainLooper()).idle();

            assertEquals(LauncherHomeFilter.SYSTEM35, AppSettings.INSTANCE.getDefaultHomeFilter(settings));
            assertEquals(settings.getString(R.string.launcher_filter_system35), valueView.getText().toString());
        }

        // Cold launch of LauncherActivity starts directly on System 3.5.
        try (ActivityController<LauncherActivity> controller =
                     Robolectric.buildActivity(LauncherActivity.class).setup()) {
            LauncherActivity launcher = controller.get();
            ListView listView = launcher.findViewById(R.id.list);
            TextView chipSys35 = launcher.findViewById(R.id.filter_chip_system35);
            TextView engine = launcher.findViewById(R.id.filter_chip_engine);
            TextView chipSys4 = launcher.findViewById(R.id.filter_chip_system4);
            TextView chipInstalled = launcher.findViewById(R.id.filter_chip_installed);
            TextView chipAll = launcher.findViewById(R.id.filter_chip_all);

            // A legacy engine default maps to All + that engine refinement and opens
            // the engine row so both active highlights are visible.
            assertTrue(chipAll.isSelected());
            assertFalse(engine.isSelected());
            assertEngineControl(engine, true);
            assertTrue(chipSys35.isSelected());
            assertEquals(View.VISIBLE, chipSys35.getVisibility());
            assertEquals(53, collectGameIds(listView.getAdapter()).size());

            // Manual chip switch is preserved across pause/resume when Settings did not change.
            chipSys4.performClick();
            controller.pause().resume();
            Shadows.shadowOf(Looper.getMainLooper()).idle();
            assertTrue(chipAll.isSelected());
            assertFalse(engine.isSelected());
            assertEngineControl(engine, true);
            assertTrue(chipSys4.isSelected());
            assertFalse(chipSys35.isSelected());
            assertEquals(81, collectGameIds(listView.getAdapter()).size());

            // Changing default home in Settings applies on next resume.
            AppSettings.INSTANCE.setDefaultHomeFilter(launcher, LauncherHomeFilter.INSTALLED);
            controller.pause().resume();
            Shadows.shadowOf(Looper.getMainLooper()).idle();
            assertTrue(chipInstalled.isSelected());
            assertFalse(chipAll.isSelected());
            assertFalse(engine.isSelected());
            assertEngineControl(engine, false);
            assertFalse(chipSys4.isSelected());
            assertEquals(View.GONE, chipSys4.getVisibility());
            assertEquals(0, listView.getAdapter().getCount());
        }
    }

    @Test
    public void engineSelectionSurvivesReopeningTheChoicesAndActivityRecreation() {
        try (ActivityController<LauncherActivity> controller =
                     Robolectric.buildActivity(LauncherActivity.class).setup()) {
            LauncherActivity launcher = controller.get();
            TextView engine = launcher.findViewById(R.id.filter_chip_engine);
            TextView all = launcher.findViewById(R.id.filter_chip_all);
            TextView system35 = launcher.findViewById(R.id.filter_chip_system35);
            chooseEngine(engine, system35);
            assertTrue(all.isSelected());
            assertFalse(engine.isSelected());
            assertTrue(system35.isSelected());
            assertEquals(View.GONE, system35.getVisibility());
            assertEngineControl(engine, false);
            assertEquals(53, collectGameIds(((ListView) launcher.findViewById(R.id.list)).getAdapter()).size());

            controller.recreate();
            LauncherActivity recreated = controller.get();
            TextView restored = recreated.findViewById(R.id.filter_chip_engine);
            TextView restoredAll = recreated.findViewById(R.id.filter_chip_all);
            assertTrue(restoredAll.isSelected());
            assertFalse(restored.isSelected());
            assertEngineControl(restored, false);
            assertEquals(View.GONE, recreated.findViewById(R.id.filter_chip_system35).getVisibility());
            ListView list = recreated.findViewById(R.id.list);
            assertEquals(53, collectGameIds(list.getAdapter()).size());

            // The active engine refinement is still selected when its row is reopened,
            // while All remains the independently highlighted primary filter.
            restored.performClick();
            assertEngineControl(restored, true);
            assertTrue(restoredAll.isSelected());
            TextView reopenedSystem35 = recreated.findViewById(R.id.filter_chip_system35);
            assertEquals(View.VISIBLE, reopenedSystem35.getVisibility());
            assertTrue(reopenedSystem35.isSelected());
            assertEquals(53, collectGameIds(list.getAdapter()).size());

            controller.recreate();
            LauncherActivity recreatedExpanded = controller.get();
            TextView restoredExpandedEngine = recreatedExpanded.findViewById(R.id.filter_chip_engine);
            assertEngineControl(restoredExpandedEngine, true);
            assertTrue(recreatedExpanded.findViewById(R.id.filter_chip_all).isSelected());
            assertFalse(restoredExpandedEngine.isSelected());
            TextView restoredSystem35 = recreatedExpanded.findViewById(R.id.filter_chip_system35);
            assertEquals(View.VISIBLE, restoredSystem35.getVisibility());
            assertTrue(restoredSystem35.isSelected());
            assertEquals(53, collectGameIds(((ListView) recreatedExpanded.findViewById(R.id.list)).getAdapter()).size());
        }
    }

    private static void chooseEngine(TextView engine, TextView option) {
        assertEquals(View.GONE, option.getVisibility());
        engine.performClick();
        assertEngineControl(engine, true);
        assertFalse(engine.isSelected());
        assertEquals(View.VISIBLE, option.getVisibility());
        option.performClick();
        // Choosing an engine keeps the row open and highlights the chosen option
        // without taking over the Engine disclosure or the primary highlight.
        assertEquals(View.VISIBLE, option.getVisibility());
        assertTrue(option.isSelected());
        assertFalse(engine.isSelected());
        assertEngineControl(engine, true);
        // Clicking Engine again only collapses the row; selection remains active.
        engine.performClick();
        assertEquals(View.GONE, option.getVisibility());
        assertTrue(option.isSelected());
        assertEngineControl(engine, false);
    }

    private static void assertEngineControl(TextView engine, boolean expanded) {
        String label = engine.getContext().getString(R.string.launcher_filter_engine);
        assertEquals(label + (expanded ? "  ▴" : "  ▾"), engine.getText().toString());
        assertFalse(engine.isSelected());
        View subRow = engine.getRootView().findViewById(R.id.engine_subfilter_scroll);
        assertEquals(expanded ? View.VISIBLE : View.GONE, subRow.getVisibility());
    }

    @Test
    public void primaryFiltersStayIndependentFromEngineExpansionAndSelection() {
        try (ActivityController<LauncherActivity> controller =
                     Robolectric.buildActivity(LauncherActivity.class).setup()) {
            LauncherActivity launcher = controller.get();
            TextView engine = launcher.findViewById(R.id.filter_chip_engine);
            TextView all = launcher.findViewById(R.id.filter_chip_all);
            TextView favorites = launcher.findViewById(R.id.filter_chip_favorites);
            TextView installed = launcher.findViewById(R.id.filter_chip_installed);
            TextView chipSys4 = launcher.findViewById(R.id.filter_chip_system4);
            TextView chipSys35 = launcher.findViewById(R.id.filter_chip_system35);
            TextView chipSys13 = launcher.findViewById(R.id.filter_chip_system13);
            View secondRow = launcher.findViewById(R.id.engine_subfilter_scroll);
            ListView listView = launcher.findViewById(R.id.list);

            assertTrue(all.isSelected());
            assertEngineControl(engine, false);
            assertEquals(View.GONE, secondRow.getVisibility());
            engine.performClick();
            assertEngineControl(engine, true);
            assertEquals(View.VISIBLE, secondRow.getVisibility());
            assertTrue(all.isSelected());
            assertEquals(launcher.findViewById(R.id.engine_subfilter_container), chipSys4.getParent());
            assertEquals(launcher.findViewById(R.id.engine_subfilter_container), chipSys35.getParent());
            assertEquals(launcher.findViewById(R.id.engine_subfilter_container), chipSys13.getParent());
            assertFalse(engine.isSelected());

            // Selecting an engine keeps All highlighted and adds a second highlight
            // on the selected engine chip. The disclosure stays neutral.
            chipSys4.performClick();
            assertEquals(View.VISIBLE, secondRow.getVisibility());
            assertTrue(all.isSelected());
            assertFalse(favorites.isSelected());
            assertFalse(installed.isSelected());
            assertTrue(chipSys4.isSelected());
            assertFalse(chipSys35.isSelected());
            assertEngineControl(engine, true);
            assertEquals(81, collectGameIds(listView.getAdapter()).size());

            // Another engine can be selected directly without reopening the row.
            chipSys35.performClick();
            assertEquals(View.VISIBLE, secondRow.getVisibility());
            assertTrue(all.isSelected());
            assertFalse(chipSys4.isSelected());
            assertTrue(chipSys35.isSelected());
            assertEquals(53, collectGameIds(listView.getAdapter()).size());

            // Engine disclosure collapse is purely visual: it does not promote the
            // engine name, highlight the button, or drop the active refinement.
            engine.performClick();
            assertEquals(View.GONE, secondRow.getVisibility());
            assertEngineControl(engine, false);
            assertTrue(all.isSelected());
            assertTrue(chipSys35.isSelected());
            assertEquals(53, collectGameIds(listView.getAdapter()).size());

            // Expanding again shows the same engine highlight; primary clicks neither
            // collapse the row nor clear the engine refinement. The three primary
            // categories remain mutually exclusive with exactly one highlighted.
            engine.performClick();
            for (TextView nonEngineChip : new TextView[]{all, favorites, installed}) {
                assertEquals(View.VISIBLE, secondRow.getVisibility());
                nonEngineChip.performClick();
                assertEquals(View.VISIBLE, secondRow.getVisibility());
                assertTrue(nonEngineChip.isSelected());
                for (TextView other : new TextView[]{all, favorites, installed}) {
                    assertEquals(other == nonEngineChip, other.isSelected());
                }
                assertTrue(chipSys35.isSelected());
                assertFalse(chipSys4.isSelected());
                assertFalse(chipSys13.isSelected());
                assertEngineControl(engine, true);
            }

            // Favorites ∩ System 3.5 has no rows in the clean test profile; the empty
            // state message must refer to the engine refinement rather than claim that
            // the user's favorites are globally empty.
            favorites.performClick();
            TextView emptyView = launcher.findViewById(R.id.search_empty_view);
            assertEquals(View.VISIBLE, emptyView.getVisibility());
            assertEquals(launcher.getString(R.string.launcher_empty_engine), emptyView.getText().toString());

            // Tapping the selected engine removes only the refinement.
            chipSys35.performClick();
            assertEquals(View.VISIBLE, secondRow.getVisibility());
            assertFalse(chipSys35.isSelected());
            assertTrue(favorites.isSelected());
            assertEngineControl(engine, true);
        }
    }

    private static List<String> collectGameIds(ListAdapter adapter) {
        List<String> ids = new ArrayList<>();
        for (int i = 0; i < adapter.getCount(); i++) {
            Object item = adapter.getItem(i);
            if (item instanceof GameSelectEntry) {
                ids.add(((GameSelectEntry) item).getDescriptor().getId());
            }
        }
        return ids;
    }
}
