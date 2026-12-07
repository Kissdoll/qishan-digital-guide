package cn.qishan.guide;

import android.app.*;
import android.content.*;
import android.graphics.*;
import android.os.*;
import android.view.*;
import android.widget.*;
import org.json.*;
import java.io.*;
import java.lang.reflect.*;
import java.util.*;
import java.util.concurrent.*;

/** Device integration checks against tools/serve_android_fixture.py, never production accounts. */
public class SmokeInstrumentation extends Instrumentation {
    private Api api;
    private MainActivity activity;
    private int passed;
    @Override public void onCreate(Bundle arguments) { super.onCreate(arguments); start(); }
    @Override public void onStart() {
        Bundle result = new Bundle();
        try {
            api = new Api(getTargetContext());
            api.server("http://10.0.2.2:18761/mini-api");
            api.setToken("");
            test("api-account-and-business", this::business);
            test("session-isolation", this::isolation);
            test("native-pages-and-scenes", this::pages);
            test("native-send-and-half-stars", this::nativeSend);
            test("pcm-voice-and-lifecycle", this::voice);
            test("photo-avatar-video-playback", this::videoPlayback);
            test("four-role-native-workspaces", this::rolePages);
            result.putString("stream", "\nPassed " + passed + " Android integration groups.\n");
            finish(Activity.RESULT_OK, result);
        } catch (Throwable error) {
            StringWriter detail = new StringWriter(); error.printStackTrace(new PrintWriter(detail));
            result.putString("stream", detail.toString());
            finish(Activity.RESULT_CANCELED, result);
        } finally {
            if (activity != null) runOnMainSync(() -> activity.finish());
            if (api != null) api.close();
        }
    }
    interface Check { void run() throws Exception; }
    private void test(String name, Check check) throws Exception {
        Bundle status = new Bundle(); status.putString("class", getClass().getName()); status.putString("test", name);
        status.putInt("numtests", 7); status.putInt("current", passed + 1);
        sendStatus(1, status);
        try { check.run(); passed++; status.putString("stream", "."); sendStatus(0, status); }
        catch (Exception | AssertionError error) { status.putString("stack", error.toString()); sendStatus(-2, status); throw error; }
    }
    private void require(boolean ok, String text) { if (!ok) throw new AssertionError(text); }
    private String login(String name) throws Exception {
        return api.json("POST", "/mobile/auth/login", Api.object("identifier", name, "password", "test1234")).getString("token");
    }
    private void business() throws Exception {
        require(api.json("GET", "/health", null).getString("status").equals("ok"), "health");
        JSONObject boot = api.json("GET", "/bootstrap", null);
        require(boot.getJSONArray("spots").length() > 0 && boot.getJSONArray("routes").length() > 0, "bootstrap");
        api.setToken(login("visitor"));
        require(api.json("GET", "/me", null).getString("username").equals("visitor"), "identity");
        JSONObject catalogue = api.json("GET", "/preferences", null);
        JSONObject preferences = catalogue.getJSONObject("settings");
        JSONObject first = catalogue.getJSONArray("options").getJSONObject(0);
        JSONObject firstLanguage = first.getJSONArray("languages").getJSONObject(0);
        preferences.put("avatar", first.getString("avatar")).put("language", firstLanguage.getString("value"))
                .put("voice", firstLanguage.getJSONArray("voices").getJSONObject(0).getString("value"));
        api.json("PUT", "/preferences", preferences);
        api.json("PUT", "/me", Api.object("nickname", "Android测试游客"));
        require(api.json("POST", "/chat", Api.object("message", "介绍一下景区")).has("reply"), "chat");
        Bitmap bitmap = Bitmap.createBitmap(32, 32, Bitmap.Config.ARGB_8888);
        ByteArrayOutputStream image = new ByteArrayOutputStream(); bitmap.compress(Bitmap.CompressFormat.JPEG, 90, image); bitmap.recycle();
        String upload = api.upload("/uploads/image", image.toByteArray(), "photo.jpg", "image/jpeg").getString("upload_id");
        api.json("POST", "/chat", Api.object("message", "介绍图片中的景点", "upload_id", upload));
        byte[] wav = new byte[44]; wav[0] = 'R'; wav[1] = 'I'; wav[2] = 'F'; wav[3] = 'F';
        require(api.upload("/asr", wav, "voice.wav", "audio/wav").has("text"), "asr");
        require(api.bytes("POST", "/speech", Api.object("message", "介绍山门")).length > 44, "tts");
        api.json("POST", "/feedback", Api.object("rating", 4.5, "comment", "Android联调建议"));
        require(api.json("GET", "/me/records?kind=feedback", null).getInt("total") > 0, "feedback");
        api.json("POST", "/reviews", Api.object("rating", 4.5, "comment", "山门参观环境很好，建筑细节很漂亮。", "spot", ""));
        api.json("POST", "/reviews", Api.object("rating", 4.5, "comment", "山门外侧的斗拱工艺细致，进门后可以慢慢欣赏。", "spot", "山门"));
        JSONObject reviews = api.json("GET", "/reviews", null);
        String id = reviews.getJSONArray("items").getJSONObject(0).getString("id");
        api.json("POST", "/reviews/" + id + "/interaction", Api.object("vote", "up"));
        api.json("POST", "/reviews/" + id + "/interaction", Api.object("comment", "Android联调回复"));
        JSONObject ticket = api.json("POST", "/voice/calls", null);
        api.json("POST", "/voice/end", Api.object("token", ticket.getString("token")));
        api.json("POST", "/voice/sync", Api.object("token", ticket.getString("token")));
    }
    private void isolation() throws Exception {
        api.setToken(login("other"));
        require(api.json("GET", "/me/records?kind=feedback", null).getInt("total") == 0, "private feedback leaked");
        api.setToken(login("visitor"));
        Api restored = new Api(getTargetContext());
        require(restored.token().equals(api.token()), "keystore token restore"); restored.close();
        String stored = getTargetContext().getSharedPreferences("connection", 0).getString("session", "");
        require(!stored.contains(api.token()), "plaintext token");
        api.server("http://127.0.0.1:18761/mini-api");
        require(api.token().isEmpty(), "server change token invalidation");
        api.server("http://10.0.2.2:18761/mini-api"); api.setToken(login("visitor"));
    }
    private void pages() throws Exception {
        Intent intent = new Intent(getTargetContext(), MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        activity = (MainActivity) startActivitySync(intent);
        Thread.sleep(2000);
        for (String page : new String[]{"guide", "avatar", "map", "routes", "reviews", "profile", "settings", "account", "records", "feedback", "privacy", "visits", "connection", "login"}) {
            navigate(page); Thread.sleep(page.equals("map") || page.equals("avatar") ? 1800 : 500);
            require(activity.getWindow().getDecorView().isShown(), "page not visible: " + page);
            if (page.equals("map")) scene("typeof window.render==='function' && !!document.querySelector('.leaflet-container')", "map initialized");
            if (page.equals("avatar")) scene("!!document.querySelector('canvas') && !!model", "Live2D initialized");
        }
        checkChatTabs();
        checkMapGallery();
        checkReviewCard();
        routePlanning();
    }
    private void checkPressColor(View view) {
        Bitmap image = Bitmap.createBitmap(view.getWidth(), view.getHeight(), Bitmap.Config.ARGB_8888);
        Canvas canvas = new Canvas(image);
        int x = image.getWidth() / 2;
        int y = image.getHeight() / 2;
        view.getBackground().draw(canvas);
        int resting = image.getPixel(x, y);
        view.setPressed(true);
        image.eraseColor(Color.TRANSPARENT);
        view.getBackground().draw(canvas);
        int pressed = image.getPixel(x, y);
        view.setPressed(false);
        image.eraseColor(Color.TRANSPARENT);
        view.getBackground().draw(canvas);
        int released = image.getPixel(x, y);
        image.recycle();
        require(pressed != resting && released == resting, "button must visibly highlight only while pressed");
    }
    private void checkChatTabs() throws Exception {
        navigate("guide");
        Thread.sleep(700);
        runOnMainSync(() -> {
            View reviews = findLabel("游客评论");
            View preferences = findLabel("游览偏好");
            View profile = findLabel("个人中心");
            require(preferences.getLeft() < reviews.getLeft() && reviews.getLeft() < profile.getLeft(), "tour preferences tab order");
            require(findLabel("数字人形象") == null && findLabel("讲解语言") == null, "preferences leaked onto chat");
            View newChat = findLabel("开启新对话");
            View history = findLabel("查看历史记录");
            View call = findLabel("语音通话");
            View mute = findLabel("静音");
            require(newChat instanceof FrameLayout && history instanceof FrameLayout, "chat actions are icon buttons");
            require(newChat.getRight() == history.getLeft() && history.getRight() == call.getLeft()
                    && call.getRight() == mute.getLeft() && mute.getRight() == ((View) mute.getParent()).getWidth(),
                    "chat actions grouped at the right");
            checkPressColor(preferences);
            checkPressColor(newChat);
            require(preferences.performClick(), "open tour preferences");
        });
        Thread.sleep(700);
        JSONObject original = api.json("GET", "/preferences", null).getJSONObject("settings");
        runOnMainSync(() -> {
            Spinner route = (Spinner) findLabel("选择默认游览路线");
            require(route != null && findLabel("数字人形象") == null, "tour tab must contain route preferences");
            route.setSelection(1);
            View save = findLabel("保存偏好");
            checkPressColor(save);
            require(save.performClick(), "save default route");
        });
        Thread.sleep(700);
        JSONObject saved = api.json("GET", "/preferences", null).getJSONObject("settings");
        require("ROUTE_001".equals(saved.optString("route")) && original.optString("avatar").equals(saved.optString("avatar"))
                && original.optString("language").equals(saved.optString("language")) && original.optString("voice").equals(saved.optString("voice")),
                "saving a tour route must preserve avatar preferences");
        saveScreenshot("android-tour-preferences.png");

        navigate("profile");
        runOnMainSync(() -> {
            View account = findLabel("账号设置");
            View avatar = findLabel("数字人设置");
            View history = findLabel("我的讲解记录");
            require(account != null && avatar != null && history != null && avatar.getParent() == account.getParent()
                            && account.getTop() < avatar.getTop() && avatar.getTop() < history.getTop(),
                    "avatar settings must sit between account settings and guide history");
            require(avatar.performClick(), "open avatar settings from profile");
        });
        Thread.sleep(1600);
        runOnMainSync(() -> {
            for (String label : new String[]{"数字人形象", "讲解语言", "语音音色", "AI 模型"}) {
                require(findLabel(label) != null, "missing avatar setting: " + label);
            }
        });
        scene("!!document.querySelector('canvas') && !!model", "avatar preview in settings");
        saveScreenshot("android-avatar.png");
    }
    private void checkMapGallery() throws Exception {
        navigate("map");
        JSONObject spot = api.json("GET", "/bootstrap", null).getJSONArray("spots").getJSONObject(0);
        String id = JSONObject.quote(spot.getString("id"));
        Thread.sleep(1500);
        runOnMainSync(() -> {
            SeekBar slider = (SeekBar) findLabel("推演时间");
            View heading = findLabel("景点压力统计");
            View reset = findLabel("定位到当前时间");
            require(slider != null && heading != null && reset != null, "pressure controls not found");
            require(findLabel("演示客流记录") == null && findLabel("查看模型参数") == null && findLabel("现在") == null,
                    "pressure section still shows removed controls");
            slider.setProgress(180);
            View clock = findLabel("10:00");
            View clockRow = (View) reset.getParent();
            require(clock != null && clock.getParent() == clockRow && reset.getLeft() >= clock.getRight()
                    && heading.getBottom() <= clockRow.getTop() && clockRow.getBottom() <= slider.getTop(),
                    "time and reset should fit between the heading and slider");
            Calendar before = Calendar.getInstance();
            require(reset.performClick(), "reset time icon not clickable");
            Calendar after = Calendar.getInstance();
            int expectedStart = Math.max(0, Math.min(slider.getMax(), before.get(Calendar.HOUR_OF_DAY) * 60 + before.get(Calendar.MINUTE) - 420));
            int expectedEnd = Math.max(0, Math.min(slider.getMax(), after.get(Calendar.HOUR_OF_DAY) * 60 + after.get(Calendar.MINUTE) - 420));
            require(slider.getProgress() == expectedStart || slider.getProgress() == expectedEnd, "reset must select the current time");
            slider.setProgress(0);
            require(findLabel("山门，4.5分，拥挤程度 42%") != null, "opening pressure should start at the baseline");
        });
        scene("(window.pressureTestMap = map) && pins.get(" + id + ").options.fillColor === '#2f7d4f'", "opening map color");

        int[] rowCenter = new int[2];
        runOnMainSync(() -> {
            SeekBar slider = (SeekBar) findLabel("推演时间");
            slider.setProgress(180);
            require(findLabel("10:00") != null, "pressure time did not change");
            LinearLayout row = (LinearLayout) findLabel("山门，4.5分，拥挤程度 95%");
            require(row != null && row.isClickable(), "scenic gallery row did not receive the updated pressure");
            require(findLabel("放生池·观音岛，暂无评分，拥挤程度 60%") != null, "unrated spot needs a pressure value");
            require(row.getChildCount() == 2 && row.getChildAt(0) instanceof TextView && row.getChildAt(1) instanceof TextView,
                    "gallery row should contain only the caption and percentage");
            TextView caption = (TextView) row.getChildAt(0);
            require("山门  ★4.5".contentEquals(caption.getText()), "average score must follow the spot name");
            View controls = (View) slider.getParent();
            ((ScrollView) activity.body.getParent()).scrollTo(0, controls.getTop());
            row.getLocationOnScreen(rowCenter);
            rowCenter[0] += row.getWidth() / 2;
            rowCenter[1] += row.getHeight() / 2;
        });
        scene("map === window.pressureTestMap && pins.get(" + id + ").options.fillColor === '#c0392b'", "peak color updated on the same map");
        saveScreenshot("android-gallery.png");
        tapAt(rowCenter);
        Thread.sleep(800);
        runOnMainSync(() -> {
            View name = findLabel("山门");
            require(findLabel("景点详情") != null && name != null, "tapping the gallery row must open its details");
            LinearLayout details = (LinearLayout) name.getParent();
            require(details.getChildAt(1) instanceof ImageView && ((ImageView) details.getChildAt(1)).getDrawable() != null,
                    "scenic details should still show the photo");
            require(findLabel(spot.optString("desc")) != null, "scenic introduction should still be in the details");
        });
    }
    private void checkReviewCard() throws Exception {
        navigate("reviews");
        JSONObject review = api.json("GET", "/reviews", null).getJSONArray("items").getJSONObject(0);
        String timestamp = review.getString("timestamp").substring(0, 16);
        Thread.sleep(700);
        runOnMainSync(() -> {
            View content = findLabel(review.optString("comment"));
            View date = findLabel(timestamp);
            require(content != null && date != null && ((View) date.getParent()).getTop() >= content.getBottom(),
                    "review time must follow the comment");
            require(findLabel("回复 1") == null && findLabel("发送回复") == null, "thread must begin collapsed");
            Button like = (Button) findLabel("取消赞，1票");
            require(like != null && like.isSelected() && like.getCurrentTextColor() == 0xffe4495e
                    && like.getCompoundDrawablesRelative()[0] != null, "saved like must display as selected");
            require(findLabel("踩，0票").performClick(), "tap dislike");
        });
        Thread.sleep(700);
        int[] commentCenter = new int[2];
        runOnMainSync(() -> {
            Button dislike = (Button) findLabel("取消踩，1票");
            require(dislike != null && dislike.isSelected() && dislike.getCurrentTextColor() == 0xffe4495e
                    && !findLabel("赞，0票").isSelected(), "votes must switch between selected icons");
            require(findLabel("发送回复") == null, "voting opened the thread");
            View comment = findLabel(review.optString("comment"));
            comment.getLocationOnScreen(commentCenter);
            commentCenter[0] += comment.getWidth() / 2;
            commentCenter[1] += comment.getHeight() / 2;
        });
        tapAt(commentCenter);
        runOnMainSync(() -> {
            require(findLabel("发送回复") != null, "tapping the review text must open its thread");
            require(findLabel("取消踩，1票").performClick(), "tap selected dislike to clear it");
        });
        Thread.sleep(700);
        runOnMainSync(() -> require(!findLabel("踩，0票").isSelected() && findLabel("发送回复") != null,
                "vote cancellation must preserve the open thread"));
        saveScreenshot("android-review-thread.png");
    }
    private void tapAt(int[] point) {
        long now = SystemClock.uptimeMillis();
        MotionEvent down = MotionEvent.obtain(now, now, MotionEvent.ACTION_DOWN, point[0], point[1], 0);
        MotionEvent up = MotionEvent.obtain(now, now, MotionEvent.ACTION_UP, point[0], point[1], 0);
        try {
            sendPointerSync(down);
            sendPointerSync(up);
        } finally {
            down.recycle();
            up.recycle();
        }
        waitForIdleSync();
    }
    private void routePlanning() throws Exception {
        navigate("routes");
        runOnMainSync(() -> require(findLabel("查看站点与规划").performClick(), "open route details"));
        waitForIdleSync();
        runOnMainSync(() -> {
            Spinner origin = (Spinner) findLabel("路线规划出发点");
            int index = 0;
            while (index < origin.getCount() && !"山门".equals(origin.getItemAtPosition(index))) index++;
            require(index < origin.getCount(), "route origin missing");
            origin.setSelection(index);
            require(findLabel("查看下一站").performClick(), "request route");
        });
        Thread.sleep(900);
        runOnMainSync(() -> {
            require(findLabel("下一站 · 放生池·观音岛") != null, "next stop missing");
            require(findLabel("已到达此站").performClick(), "advance route");
        });
        Thread.sleep(900);
        runOnMainSync(() -> {
            require(findLabel("下一站 · 天王殿") != null, "advanced stop missing");
            View result = findLabel("下一站 · 天王殿");
            result.requestRectangleOnScreen(new Rect(0, 0, result.getWidth(), result.getHeight()), true);
        });
        waitForIdleSync();
        saveScreenshot("android-route.png");
        runOnMainSync(() -> require(findLabel("地图查看").performClick(), "open route stop map"));
        Thread.sleep(1800);
        scene("document.querySelector('.leaflet-popup')?.textContent.includes('天王殿') === true", "route spot focused");
        runOnMainSync(() -> require(findLabel("返回").performClick(), "return to route"));
        waitForIdleSync();
        runOnMainSync(() -> require(findLabel("下一站 · 天王殿") != null, "route progress after map return"));
    }
    private View findLabel(String label) {
        ArrayList<View> views = new ArrayList<>();
        activity.getWindow().getDecorView().findViewsWithText(views, label,
                View.FIND_VIEWS_WITH_TEXT | View.FIND_VIEWS_WITH_CONTENT_DESCRIPTION);
        for (View view : views) {
            if (label.contentEquals(view.getContentDescription() == null ? "" : view.getContentDescription())) return view;
            if (view instanceof TextView && label.contentEquals(((TextView) view).getText())) return view;
        }
        return null;
    }
    private void navigate(String page) throws Exception {
        Method method = MainActivity.class.getDeclaredMethod("navigate", String.class); method.setAccessible(true);
        runOnMainSync(() -> { try { method.invoke(activity, page); } catch (Exception error) { throw new RuntimeException(error); } });
        waitForIdleSync();
    }
    private void scene(String expression, String message) throws Exception {
        Field field = MainActivity.class.getDeclaredField("scene"); field.setAccessible(true);
        CountDownLatch latch = new CountDownLatch(1); String[] result = {""};
        runOnMainSync(() -> { try {
            SceneView scene = (SceneView) field.get(activity);
            scene.evaluateJavascript(expression, value -> { result[0] = value; latch.countDown(); });
        } catch (Exception error) { throw new RuntimeException(error); } });
        require(latch.await(10, TimeUnit.SECONDS) && result[0].equals("true"), message + " = " + result[0]);
    }
    private void nativeSend() throws Exception {
        navigate("guide"); Thread.sleep(700);
        Field question = MainActivity.class.getDeclaredField("question"); question.setAccessible(true);
        Field send = MainActivity.class.getDeclaredField("sendButton"); send.setAccessible(true);
        EditText input = (EditText) question.get(activity);
        Button sendButton = (Button) send.get(activity);
        runOnMainSync(() -> {
            require(!sendButton.isShown() && findLabel("上传图片") != null && findLabel("语音输入") != null, "original guide toolbar");
            input.setText("Android原生页面提问");
            require(sendButton.isShown() && sendButton.performClick(), "send from the original guide composer");
        });
        Thread.sleep(1800);
        require(api.json("GET", "/chat", null).getJSONArray("items").toString().contains("Android原生页面提问"), "native chat failed");
        checkReviewComposer();
        navigate("feedback");
        final RatingBar[] rating = {null};
        runOnMainSync(() -> { rating[0] = findRating(activity.getWindow().getDecorView()); rating[0].setRating(4.5f); });
        require(rating[0] != null && rating[0].getRating() == 4.5f, "half-star score");
        navigate("guide"); Thread.sleep(800);
        runOnMainSync(() -> require(findLabel("开启新对话").performClick(), "open new chat confirmation"));
        waitForIdleSync();
        getUiAutomation().waitForIdle(250, 3000);
        var root = getUiAutomation().getRootInActiveWindow();
        require(root != null, "missing new chat confirmation");
        boolean clicked = false;
        for (var button : root.findAccessibilityNodeInfosByText("确定")) {
            if (button.isClickable() && "确定".contentEquals(button.getText())) {
                clicked = button.performAction(android.view.accessibility.AccessibilityNodeInfo.ACTION_CLICK);
                if (clicked) break;
            }
        }
        require(clicked, "confirm new chat");
        Thread.sleep(700);
        require(api.json("GET", "/chat", null).getJSONArray("items").length() == 0, "new chat retained current context");
        require(api.json("GET", "/me/records?kind=history", null).getInt("total") > 0, "new chat removed history");
        saveScreenshot("android-guide.png");
    }
    private void checkReviewComposer() throws Exception {
        navigate("reviews");
        Thread.sleep(600);
        Field field = MainActivity.class.getDeclaredField("reviewComposer"); field.setAccessible(true);
        ReviewComposer editor = (ReviewComposer) field.get(activity);
        runOnMainSync(() -> {
            require(findLabel("发送评价") == null, "review send shown with keyboard closed");
            require(findLabel("写评价").performClick(), "open review editor");
        });
        View send = waitForReviewToolbar();
        runOnMainSync(() -> {
            require(editor.rating.getScaleX() == .7f && editor.rating.getScaleY() == .7f
                            && editor.rating.getStepSize() == .5f,
                    "review stars should be 70% the original size and keep half stars");
            View image = findLabel("评价上传图片"), emoji = findLabel("评价表情"), mic = findLabel("评价语音输入");
            require(image != null && emoji != null && mic != null
                    && image.getLeft() < emoji.getLeft() && emoji.getLeft() < mic.getLeft()
                    && mic.getLeft() < send.getLeft() && !send.isEnabled(), "review keyboard tool order");
            editor.input.setText("前后");
            editor.input.setSelection(1);
            require(emoji.performClick() && findLabel("微笑").performClick(), "insert review emoji");
            require("前😊后".contentEquals(editor.input.getText()), "emoji must be inserted at the review cursor");
        });
        getUiAutomation().grantRuntimePermission(getTargetContext().getPackageName(), android.Manifest.permission.RECORD_AUDIO);
        runOnMainSync(() -> require(findLabel("评价语音输入").performClick(), "start review dictation"));
        Thread.sleep(650);
        runOnMainSync(() -> require(findLabel("结束评价录音").performClick(), "stop review dictation"));
        Thread.sleep(1000);
        runOnMainSync(() -> require(editor.input.getText().toString().contains("山门"), "recognized speech did not fill review"));

        Bitmap bitmap = Bitmap.createBitmap(36, 26, Bitmap.Config.ARGB_8888);
        bitmap.eraseColor(0xff7557d5);
        File photo = new File(activity.getCacheDir(), "review-fixture.jpg");
        try (FileOutputStream stream = new FileOutputStream(photo)) {
            bitmap.compress(Bitmap.CompressFormat.JPEG, 90, stream);
        } finally { bitmap.recycle(); }
        Field purpose = MainActivity.class.getDeclaredField("photoPurpose"); purpose.setAccessible(true);
        runOnMainSync(() -> {
            try { purpose.set(activity, "review"); }
            catch (IllegalAccessException error) { throw new RuntimeException(error); }
            activity.onActivityResult(101, Activity.RESULT_OK, new Intent().setData(android.net.Uri.fromFile(photo)));
        });
        Thread.sleep(1000);
        String message = "移动端旅游评价配图测试，建筑群很壮观，步道标识很清楚。😊";
        int[] star = new int[2];
        runOnMainSync(() -> {
            require(findLabel("评价配图预览") != null, "review picture preview missing");
            editor.rating.requestRectangleOnScreen(new Rect(0, 0, editor.rating.getWidth(), editor.rating.getHeight()), true);
            editor.rating.getLocationOnScreen(star);
            star[0] += Math.round(editor.rating.getWidth() * editor.rating.getScaleX() * .85f);
            star[1] += Math.round(editor.rating.getHeight() * editor.rating.getScaleY() * .5f);
        });
        tapAt(star);
        runOnMainSync(() -> {
            require(editor.rating.getRating() == 4.5f, "scaled rating bar should accept half-star touch");
            editor.input.setText(message);
        });
        saveScreenshot("android-review-composer.png");
        runOnMainSync(() -> require(send.isEnabled() && send.performClick(), "submit photographed review"));
        Thread.sleep(1000);
        String visitor = api.token();
        api.setToken(login("admin_test"));
        JSONObject seen = api.json("GET", "/mobile/console/reviews?status=%E5%BE%85%E5%AE%A1%E6%A0%B8", null);
        api.setToken(visitor);
        require(seen.getJSONArray("items").toString().contains(message)
                && seen.getJSONArray("items").toString().contains("\"has_image\":true"), "photo review did not enter moderation");
        getUiAutomation().executeShellCommand("input keyevent 4").close();
    }
    private View waitForReviewToolbar() throws InterruptedException {
        View[] send = {null};
        for (int attempt = 0; attempt < 25; attempt++) {
            runOnMainSync(() -> send[0] = findLabel("发送评价"));
            if (send[0] != null && send[0].isShown()) return send[0];
            Thread.sleep(150);
        }
        throw new AssertionError("review toolbar did not follow the keyboard");
    }
    private void saveScreenshot(String filename) throws IOException {
        Bitmap image = getUiAutomation().takeScreenshot();
        require(image != null, "screenshot unavailable");
        try (FileOutputStream output = new FileOutputStream(new File(activity.getExternalFilesDir(null), filename))) {
            image.compress(Bitmap.CompressFormat.PNG, 100, output);
        }
        image.recycle();
    }
    private void voice() throws Exception {
        getUiAutomation().grantRuntimePermission(getTargetContext().getPackageName(), android.Manifest.permission.RECORD_AUDIO);
        CountDownLatch answered = new CountDownLatch(1), ended = new CountDownLatch(1);
        String[] error = {""};
        VoiceSession session = new VoiceSession(api, new VoiceSession.Listener() {
            @Override public void state(String value) { }
            @Override public void transcript(String role, int turn, String text) { if (role.equals("assistant")) answered.countDown(); }
            @Override public void mouth(float level) { }
            @Override public void ended(String value) { error[0] = value; ended.countDown(); }
        });
        session.start();
        boolean received = answered.await(15, TimeUnit.SECONDS);
        session.mute(); session.interrupt(); session.close("");
        require(ended.await(3, TimeUnit.SECONDS), "voice not closed");
        require(received && error[0].isEmpty(), "PCM stream failed: " + error[0]);
        Thread.sleep(1800);
        require(api.json("GET", "/chat", null).getJSONArray("items").toString().contains("山门"), "voice transcript sync");
    }
    private RatingBar findRating(View view) {
        if (view instanceof RatingBar) return (RatingBar) view;
        if (view instanceof ViewGroup) for (int i = 0; i < ((ViewGroup) view).getChildCount(); i++) {
            RatingBar rating = findRating(((ViewGroup) view).getChildAt(i)); if (rating != null) return rating;
        }
        return null;
    }
    private void rolePages() throws Exception {
        for (String name : new String[]{"volunteer_test", "staff_test", "admin_test"}) {
            String token = login(name); api.setToken(token);
            runOnMainSync(() -> activity.api.setToken(token));
            navigate("profile"); Thread.sleep(600);
            String[] pages = name.equals("volunteer_test") ? new String[]{"volunteer"}
                    : name.equals("staff_test") ? new String[]{"work", "volunteer", "operations"} : new String[]{"work", "console"};
            for (String page : pages) {
                navigate(page); Thread.sleep(700);
                require(activity.hasWindowFocus(), "workspace dialog error: " + name + "/" + page);
                if (name.equals("staff_test") && page.equals("work")) saveScreenshot("android-work.png");
            }
            if (name.equals("admin_test")) {
                Field kind = RoleScreens.class.getDeclaredField("kind"); kind.setAccessible(true);
                Field editing = RoleScreens.class.getDeclaredField("editing"); editing.setAccessible(true);
                for (String section : new String[]{"users", "spots", "routes", "reviews", "chat", "feedback", "avatars", "voices"}) {
                    runOnMainSync(() -> { try { kind.set(activity.roles, section); } catch (Exception error) { throw new RuntimeException(error); } });
                    navigate("console"); Thread.sleep(600);
                    JSONObject result = api.json("GET", "/mobile/console/" + section, null);
                    JSONArray items = result.getJSONArray("items");
                    if (items.length() > 0) {
                        JSONObject item = items.getJSONObject(0);
                        runOnMainSync(() -> { try { editing.set(activity.roles, item); } catch (Exception error) { throw new RuntimeException(error); } });
                        navigate("console-edit"); Thread.sleep(500);
                        require(activity.hasWindowFocus(), "editor dialog error: " + section);
                    }
                }
            }
        }
    }
    private void videoPlayback() throws Exception {
        JSONObject preferences = api.json("GET", "/preferences", null);
        JSONArray options = preferences.getJSONArray("options"); JSONObject photo = null;
        for (int i = 0; i < options.length(); i++) if (!options.getJSONObject(i).getString("avatar").contains("Live2D")) { photo = options.getJSONObject(i); break; }
        require(photo != null, "no photo avatar");
        JSONObject language = photo.getJSONArray("languages").getJSONObject(0);
        JSONObject settings = preferences.getJSONObject("settings");
        settings.put("avatar", photo.getString("avatar")).put("language", language.getString("value"))
                .put("voice", language.getJSONArray("voices").getJSONObject(0).getString("value"));
        api.json("PUT", "/preferences", settings);
        String reply = api.json("POST", "/chat", Api.object("message", "介绍照片数字人")).getString("reply");
        navigate("guide"); Thread.sleep(1800);
        Method play = MainActivity.class.getDeclaredMethod("playAvatar", String.class); play.setAccessible(true);
        runOnMainSync(() -> { try { play.invoke(activity, reply); } catch (Exception error) { throw new RuntimeException(error); } });
        Thread.sleep(1000);
        Field video = MainActivity.class.getDeclaredField("avatarVideo"); video.setAccessible(true);
        boolean[] playing = {false};
        runOnMainSync(() -> { try { playing[0] = ((VideoView) video.get(activity)).isPlaying(); } catch (Exception error) { throw new RuntimeException(error); } });
        require(playing[0], "native MP4 playback did not start");
        navigate("profile");
    }
}
