package io.github.kichikuou.xsystem4;

import android.app.Activity;
import android.app.AlertDialog;
import android.view.View;
import android.view.ViewGroup;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.ConscryptMode;
import org.robolectric.shadows.ShadowAlertDialog;

import java.lang.reflect.Method;

import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34, qualifiers = "w810dp-h381dp-land-480dpi")
@ConscryptMode(ConscryptMode.Mode.OFF)
public class ItemPickerScrollLayoutTest {

    private static ScrollView findFirstScrollView(View v) {
        if (v instanceof ScrollView) return (ScrollView) v;
        if (v instanceof ViewGroup) {
            ViewGroup vg = (ViewGroup) v;
            for (int i = 0; i < vg.getChildCount(); i++) {
                ScrollView found = findFirstScrollView(vg.getChildAt(i));
                if (found != null) return found;
            }
        }
        return null;
    }

    private static JSONObject makeDohnaItemsState(int count) throws Exception {
        JSONArray arr = new JSONArray();
        for (int i = 1; i <= count; i++) {
            JSONObject item = new JSONObject();
            item.put("id", "item_" + i);
            item.put("itemId", i);
            item.put("name", i == count ? "Vamp徽章" : (i == count - 1 ? "Virus徽章" : ("测试物品" + i)));
            item.put("desc", "强化怒气技能\n增益持续+2回合");
            item.put("category", "badge");
            item.put("type", 0);
            item.put("count", i <= 16 ? 1 : 0);
            item.put("maxCount", 99);
            item.put("stackable", true);
            arr.put(item);
        }
        JSONObject root = new JSONObject();
        root.put("inGame", true);
        root.put("modItems", arr);
        return root;
    }

    @Test
    public void landscapeItemPickerNeverClipsBottomItem() throws Exception {
        try (ActivityController<Activity> c = Robolectric.buildActivity(Activity.class).create().start().resume()) {
            Activity activity = c.get();
            activity.setTheme(R.style.AppTheme);

            // Simulate a 2633x1240 landscape phone (480dpi / 3.0 density -> 1240px tall).
            activity.getResources().getDisplayMetrics().widthPixels = 2633;
            activity.getResources().getDisplayMetrics().heightPixels = 1240;

            FloatingModifierOverlay overlay = new FloatingModifierOverlay(activity);
            Method showItems = FloatingModifierOverlay.class.getDeclaredMethod(
                    "showSrItemsDialog", JSONObject.class);
            showItems.setAccessible(true);
            showItems.invoke(overlay, makeDohnaItemsState(135));

            AlertDialog dlg = ShadowAlertDialog.getLatestAlertDialog();
            assertNotNull("Expected item picker dialog", dlg);
            ViewGroup custom = dlg.findViewById(android.R.id.custom);
            assertNotNull("Expected custom view container", custom);
            assertEquals(1, custom.getChildCount());
            View root = custom.getChildAt(0);
            ScrollView listScroll = findFirstScrollView(root);
            assertNotNull("Expected ScrollView inside item picker", listScroll);
            LinearLayout listContainer = (LinearLayout) listScroll.getChildAt(0);
            assertEquals("Expected all 135 item cards", 135, listContainer.getChildCount());

            // Simulate AlertDialog's constrained customPanel height in 1240px landscape (~720px left after title & buttons).
            int availableW = 1400;
            int availableH = 720;
            root.measure(
                    View.MeasureSpec.makeMeasureSpec(availableW, View.MeasureSpec.EXACTLY),
                    View.MeasureSpec.makeMeasureSpec(availableH, View.MeasureSpec.AT_MOST)
            );
            root.layout(0, 0, root.getMeasuredWidth(), root.getMeasuredHeight());

            assertTrue(
                    "Root height (" + root.getMeasuredHeight() + ") must fit within customPanel (" + availableH + ")",
                    root.getMeasuredHeight() <= availableH
            );
            assertTrue(
                    "ScrollView bottom (" + listScroll.getBottom() + ") must not clip past root height (" + root.getMeasuredHeight() + ")",
                    listScroll.getBottom() <= root.getMeasuredHeight()
            );
            assertTrue("ScrollView must have positive visible height", listScroll.getHeight() > 0);

            int viewportH = listScroll.getHeight() - listScroll.getPaddingTop() - listScroll.getPaddingBottom();
            int contentH = listContainer.getHeight();
            assertTrue("Content must be taller than viewport so scrolling is active", contentH > viewportH);

            int maxScrollY = Math.max(0, contentH - viewportH);
            listScroll.scrollTo(0, maxScrollY);
            assertEquals("ScrollView must scroll all the way to maxScrollY", maxScrollY, listScroll.getScrollY());

            View lastCard = listContainer.getChildAt(134);
            int lastCardBottomInViewport = lastCard.getBottom() - listScroll.getScrollY();
            assertTrue(
                    "Last item (#135 Vamp徽章) bottom (" + lastCardBottomInViewport + ") must be fully inside ScrollView viewport (" + viewportH + ")",
                    lastCardBottomInViewport <= viewportH
            );

            // Also verify shrinking further (e.g. IME soft keyboard open in landscape -> 460px left).
            int imeAvailableH = 460;
            root.measure(
                    View.MeasureSpec.makeMeasureSpec(availableW, View.MeasureSpec.EXACTLY),
                    View.MeasureSpec.makeMeasureSpec(imeAvailableH, View.MeasureSpec.AT_MOST)
            );
            root.layout(0, 0, root.getMeasuredWidth(), root.getMeasuredHeight());
            assertTrue(
                    "With IME open, ScrollView bottom (" + listScroll.getBottom() + ") must still stay inside root (" + root.getMeasuredHeight() + ")",
                    listScroll.getBottom() <= root.getMeasuredHeight() && root.getMeasuredHeight() <= imeAvailableH
            );

            dlg.dismiss();
        }
    }

    private static void collectAllTexts(View v, java.util.List<String> out) {
        if (v instanceof TextView) {
            CharSequence t = ((TextView) v).getText();
            if (t != null && t.length() > 0) out.add(t.toString());
        }
        if (v instanceof ViewGroup) {
            ViewGroup vg = (ViewGroup) v;
            for (int i = 0; i < vg.getChildCount(); i++) {
                collectAllTexts(vg.getChildAt(i), out);
            }
        }
    }

    @Test
    public void rance10CardPickerDefaultsToUnownedWithUnlockButtonAndNoQuantityControls() throws Exception {
        try (ActivityController<Activity> c = Robolectric.buildActivity(Activity.class).create().start().resume()) {
            Activity activity = c.get();
            activity.setTheme(R.style.AppTheme);

            JSONArray arr = new JSONArray();
            JSONObject owned = new JSONObject();
            owned.put("id", "Lv42 兰斯");
            owned.put("itemId", 1);
            owned.put("name", "Lv42 兰斯");
            owned.put("desc", "兰斯");
            owned.put("category", "card_char");
            owned.put("type", 1);
            owned.put("count", 1);
            owned.put("maxCount", 1);
            owned.put("atk", 42);
            owned.put("hp", 50);
            owned.put("stackable", false);
            arr.put(owned);

            JSONObject unowned = new JSONObject();
            unowned.put("id", "魔王 兰斯");
            unowned.put("itemId", 2);
            unowned.put("name", "魔王 兰斯");
            unowned.put("desc", "兰斯");
            unowned.put("category", "card_char");
            unowned.put("type", 8);
            unowned.put("count", 0);
            unowned.put("maxCount", 1);
            unowned.put("atk", 2000);
            unowned.put("hp", 1500);
            unowned.put("stackable", false);
            arr.put(unowned);

            JSONObject rootState = new JSONObject();
            rootState.put("inGame", true);
            rootState.put("modItemKind", "card");
            rootState.put("modItems", arr);

            FloatingModifierOverlay overlay = new FloatingModifierOverlay(activity);
            Method showItems = FloatingModifierOverlay.class.getDeclaredMethod(
                    "showSrItemsDialog", JSONObject.class);
            showItems.setAccessible(true);
            showItems.invoke(overlay, rootState);

            AlertDialog dlg = ShadowAlertDialog.getLatestAlertDialog();
            assertNotNull("Expected card picker dialog", dlg);
            ViewGroup custom = dlg.findViewById(android.R.id.custom);
            assertNotNull(custom);
            ScrollView listScroll = findFirstScrollView(custom);
            assertNotNull(listScroll);
            LinearLayout listContainer = (LinearLayout) listScroll.getChildAt(0);
            // Defaults to Unowned filter -> only the 1 unowned card is shown
            assertEquals("Default Unowned filter should show only unowned card", 1, listContainer.getChildCount());

            java.util.List<String> texts = new java.util.ArrayList<>();
            collectAllTexts(listContainer, texts);
            assertTrue("Should show unowned card name", texts.contains("魔王 兰斯"));
            assertFalse("Should hide already-owned card under default Unowned tab", texts.contains("Lv42 兰斯"));
            assertTrue("Should show Unlock button", texts.stream().anyMatch(s -> s.equals("解锁") || s.equals("Unlock") || s.equals("解放")));
            assertFalse("Must NOT show +1 quantity button", texts.contains("+1"));
            assertFalse("Must NOT show +10 quantity button", texts.contains("+10"));
            assertFalse("Must NOT show quantity input button", texts.contains("数量") || texts.contains("Set"));
            assertFalse("Must NOT show Sengoku Rance Consumable label", texts.stream().anyMatch(s -> s.contains("消耗品") || s.contains("Consumable")));

            dlg.dismiss();
        }
    }
}
