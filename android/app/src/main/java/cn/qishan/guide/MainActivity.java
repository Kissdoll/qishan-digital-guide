package cn.qishan.guide;

import android.Manifest;
import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.location.*;
import android.media.*;
import android.net.Uri;
import android.os.*;
import android.provider.MediaStore;
import android.text.*;
import android.view.*;
import android.widget.*;
import org.json.*;
import java.io.*;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.function.Consumer;
import okhttp3.Request;
import okhttp3.Response;

/** Native Android visitor application sharing the desktop guide's accounts and API. */
public class MainActivity extends Activity {
    Api api;
    Ui ui;
    private LinearLayout root, navigation, header, chatScreen;
    LinearLayout body;
    RoleScreens roles;
    private ScrollView scroll;
    private TextView status;
    private String connectionStatus = "正在连接景区服务…";
    private JSONObject boot, prefs;
    private boolean offline = true, chatBusy;
    private volatile boolean recording;
    private String page = "guide", reviewSpot = "", recordKind = "history", spotId = "", draft = "", upload = "", selectedRoute = "";
    private int generation, reviewPage = 1, recordPage = 1;
    private String recordFrom = "profile";
    private String loginReturn = "guide";
    private boolean clearingChat;
    private long chatRevision;
    private String playbackText = "";
    private JSONArray chat = new JSONArray();
    private EditText question;
    private LinearLayout messages, attachmentRow, recommendations;
    private ScrollView conversation;
    private FrameLayout stage;
    private TextView avatarName;
    private Button avatarChoice, languageChoice, voiceChoice;
    private Button sendButton, recordButton;
    private ImageView recordIcon, speakerIcon;
    private ReviewComposer reviewComposer;
    private boolean reviewKeyboardVisible, reviewRecording, reviewPosting, reviewPhotoLoading;
    private String reviewDraft = "", reviewUpload = "";
    private float reviewDraftRating;
    private Bitmap reviewPhotoPreview;
    private long reviewPhotoIdentity = -1;
    private Bitmap attachmentPreview;
    private JSONArray avatarOptions = new JSONArray();
    private boolean savingGuideSettings, guideMuted;
    private boolean geographicMap;
    private int mapMinute = -1;
    private record CrowdReading(int percent, int level) { }
    private record CrowdLabel(LinearLayout row, TextView percent, String description) { }
    private Button geoMapButton, guideMapButton;
    private String routeDetailId = "", routeListFrom = "guide", mapFocusId = "";
    private JSONObject routePlan;
    private boolean routeMap;
    private Consumer<Location> pendingLocation;
    private ImageView attachment;
    private SceneView scene;
    private VoiceSession voice;
    private boolean voiceSyncPending;
    private final Map<String, TextView> transcript = new LinkedHashMap<>();
    private AudioRecord dictation;
    private ByteArrayOutputStream dictationBytes;
    private Thread captureThread;
    private MediaPlayer speechPlayer;
    private VideoView avatarVideo;
    private boolean videoBusy;
    private AudioManager audioManager;
    private AudioFocusRequest audioFocus;
    private LocationListener locationListener;
    private Runnable pendingMicrophone;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Runnable stopRecording = () -> finishRecording(true);
    private boolean destroyed;
    private boolean foreground;
    private Runnable mouthAnimation;
    private String photoPurpose = "guide";

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        api = new Api(this);
        ui = new Ui(this);
        audioManager = (AudioManager) getSystemService(AUDIO_SERVICE);
        roles = new RoleScreens(this, state);
        if (state != null) {
            page = state.getString("page", "guide");
            if (page.equals("call") || page.equals("avatar-playback")) page = "guide";
            recordFrom = state.getString("recordFrom", "profile");
            loginReturn = state.getString("loginReturn", "guide");
            reviewDraft = state.getString("reviewDraft", "");
            reviewDraftRating = state.getFloat("reviewDraftRating");
            draft = state.getString("draft", "");
            reviewSpot = state.getString("reviewSpot", "");
            recordKind = state.getString("recordKind", "history");
            spotId = state.getString("spotId", "");
            routeDetailId = state.getString("routeDetailId", "");
            routeListFrom = state.getString("routeListFrom", "guide");
            routeMap = state.getBoolean("routeMap");
            mapMinute = state.getInt("mapMinute", -1);
            try { routePlan = new JSONObject(state.getString("routePlan", "")); }
            catch (JSONException ignored) { }
            selectedRoute = state.getString("selectedRoute", "");
            photoPurpose = state.getString("photoPurpose", "guide");
        }
        try { boot = new JSONObject(readAsset("scenic.json")); }
        catch (Exception e) { boot = Api.object("site", new JSONObject(), "spots", new JSONArray(), "routes", new JSONArray()); }
        root = ui.column();
        root.setBackgroundColor(Ui.BACKGROUND);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            view.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                    insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            return insets;
        });
        header = ui.row();
        root.addView(header);
        status = ui.text(connectionStatus, 12, Ui.SECONDARY_INK);
        status.setPadding(ui.dp(15), ui.dp(4), ui.dp(15), ui.dp(6));
        status.setBackground(ui.pressable(null, 8));
        status.setOnClickListener(v -> navigate("connection"));
        root.addView(status);
        scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setVerticalScrollBarEnabled(false);
        body = ui.column();
        body.setPadding(ui.dp(16), ui.dp(8), ui.dp(16), ui.dp(16));
        scroll.addView(body);
        root.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        chatScreen = ui.column();
        chatScreen.setFocusableInTouchMode(true);
        chatScreen.addOnLayoutChangeListener((view, left, top, right, bottom, oldLeft, oldTop, oldRight, oldBottom) -> {
            if (recommendations != null && page.equals("guide")) {
                int visibility = bottom - top < ui.dp(380) ? View.GONE : View.VISIBLE;
                if (recommendations.getVisibility() != visibility) recommendations.setVisibility(visibility);
            }
        });
        root.addView(chatScreen, new LinearLayout.LayoutParams(-1, 0, 1));
        navigation = ui.row();
        navigation.setBackgroundColor(Color.WHITE);
        root.addView(navigation);
        setContentView(root);
        root.getViewTreeObserver().addOnGlobalLayoutListener(this::updateKeyboardVisibility);
        render();
        bootstrap();
    }
    @Override protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        out.putString("page", page);
        out.putString("draft", question == null ? draft : question.getText().toString());
        out.putString("reviewSpot", reviewSpot);
        out.putString("recordKind", recordKind);
        out.putString("recordFrom", recordFrom);
        out.putString("loginReturn", loginReturn);
        out.putString("reviewDraft", reviewComposer == null ? reviewDraft : reviewComposer.input.getText().toString());
        out.putFloat("reviewDraftRating", reviewComposer == null ? reviewDraftRating : reviewComposer.rating.getRating());
        out.putString("spotId", spotId);
        out.putString("routeDetailId", routeDetailId);
        out.putString("routeListFrom", routeListFrom);
        out.putBoolean("routeMap", routeMap);
        out.putInt("mapMinute", mapMinute);
        if (routePlan != null) out.putString("routePlan", routePlan.toString());
        out.putString("selectedRoute", selectedRoute);
        out.putString("photoPurpose", photoPurpose);
        roles.save(out);
    }
    private String readAsset(String name) throws IOException {
        try (InputStream input = getAssets().open(name)) { return new String(readBytes(input, 8 * 1024 * 1024), StandardCharsets.UTF_8); }
    }
    private static byte[] readBytes(InputStream input, int limit) throws IOException {
        ByteArrayOutputStream buffer = new ByteArrayOutputStream();
        byte[] block = new byte[8192];
        int count;
        while ((count = input.read(block)) != -1) {
            if (buffer.size() + count > limit) throw new IOException("文件超过允许大小。");
            buffer.write(block, 0, count);
        }
        return buffer.toByteArray();
    }
    private void bootstrap() {
        String server = api.base();
        api.async(() -> api.json("GET", "/bootstrap", null), (value, error) -> {
            if (destroyed || !server.equals(api.base())) return;
            if (page.equals("guide") && question != null) draft = question.getText().toString();
            if (error == null) {
                boot = value;
                offline = false;
                showConnection("已连接 · " + site().optString("name"));
                if (!page.equals("call") && !page.equals("avatar-playback") && !chatBusy && !recording) render();
            } else {
                offline = true;
                showConnection("服务未连接 · 点击设置连接");
                if (!page.equals("connection")) render();
            }
        });
    }
    private void showConnection(String message) {
        connectionStatus = message;
        status.setText(message);
        status.setVisibility(offline && !page.equals("connection") ? View.VISIBLE : View.GONE);
    }
    private JSONObject site() { return boot.optJSONObject("site") == null ? new JSONObject() : boot.optJSONObject("site"); }
    private JSONArray spots() { return array(boot, "spots"); }
    private JSONArray routes() { return array(boot, "routes"); }
    private static JSONArray array(JSONObject object, String field) {
        JSONArray value = object == null ? null : object.optJSONArray(field);
        return value == null ? new JSONArray() : value;
    }
    private static JSONObject item(JSONArray rows, int index) {
        JSONObject value = rows.optJSONObject(index);
        return value == null ? new JSONObject() : value;
    }
    private static String query(String value) {
        try { return URLEncoder.encode(value, "UTF-8"); }
        catch (java.io.UnsupportedEncodingException e) { throw new IllegalStateException(e); }
    }
    void error(String text) {
        if (!destroyed) new AlertDialog.Builder(this).setTitle("提示").setMessage(text).setPositiveButton("知道了", null).show();
    }
    void toast(String text) { Toast.makeText(this, text, Toast.LENGTH_SHORT).show(); }
    private boolean loginRequired() {
        if (!api.token().isEmpty()) return true;
        navigate("login");
        return false;
    }
    <T> void load(Api.Work<T> work, Consumer<T> success) {
        int current = generation;
        long identity = api.identity();
        api.async(work, (value, problem) -> {
            if (destroyed || current != generation) return;
            if (problem != null) {
                if (identity != api.identity() && api.token().isEmpty()) {
                    chat = new JSONArray(); upload = ""; prefs = null; draft = "";
                    roles.clearIdentity();
                    navigate("login");
                }
                error(problem);
            } else if (identity == api.identity()) success.accept(value);
        });
    }
    void submit(Button button, Api.Work<JSONObject> work, Consumer<JSONObject> success) {
        button.setEnabled(false);
        int current = generation;
        long identity = api.identity();
        api.async(work, (value, problem) -> {
            if (destroyed) return;
            button.setEnabled(true);
            if (current != generation) return;
            if (problem != null) { error(problem); return; }
            if (identity == api.identity()) success.accept(value);
        });
    }
    void navigate(String target) {
        if (target.equals("login")) loginReturn = Set.of("avatar", "reviews", "settings").contains(page) ? page : "guide";
        if (!Set.of("map", "map-full", "spot", "visits").contains(target)) routeMap = false;
        if (target.equals("routes") && !page.equals("route-detail")) {
            routeListFrom = Set.of("map", "profile", "settings").contains(page) ? page : "guide";
        }
        if (page.equals("guide") && question != null) draft = question.getText().toString();
        if (page.equals("call") && voice != null) { voice.close(""); voice = null; restoreAudio(); }
        if (recording) finishRecording(false);
        stopSpeech();
        page = target;
        render();
        scroll.scrollTo(0, 0);
    }
    void render() {
        if (reviewComposer != null) {
            reviewDraft = reviewComposer.input.getText().toString();
            reviewDraftRating = reviewComposer.rating.getRating();
        }
        reviewComposer = null;
        reviewKeyboardVisible = false;
        roles.pause();
        generation++;
        if (scene != null) { scene.destroy(); scene = null; }
        body.removeAllViews();
        chatScreen.removeAllViews();
        boolean showChat = page.equals("guide");
        scroll.setVisibility(showChat ? View.GONE : View.VISIBLE);
        chatScreen.setVisibility(showChat ? View.VISIBLE : View.GONE);
        question = null;
        messages = null;
        conversation = null;
        recommendations = null;
        stage = null;
        avatarVideo = null;
        avatarChoice = null;
        String title = switch (page) {
            case "guide" -> "AI 数字导游";
            case "avatar" -> "数字人设置";
            case "avatar-playback" -> "数字人讲解";
            case "map", "map-full" -> "景区地图";
            case "reviews" -> "游客评论";
            case "profile" -> "个人中心";
            case "routes", "route-detail" -> "游览路线";
            case "login" -> "登录 / 注册";
            case "connection" -> "服务连接";
            case "settings" -> "游览偏好";
            case "account" -> "账号设置";
            case "records" -> recordKind.equals("history") ? "讲解记录" : "我的反馈";
            case "feedback" -> "产品建议";
            case "call" -> "实时语音通话";
            case "spot" -> "景点详情";
            case "visits" -> "演示客流记录";
            case "work" -> "工作反馈";
            case "work-detail" -> "反馈与工作对话";
            case "volunteer" -> "志愿服务工作台";
            case "dispatch" -> "志愿调度对话";
            case "operations" -> "运营数据";
            case "console", "console-edit" -> "后台管理";
            default -> "隐私说明";
        };
        renderNavigation(title);
        switch (page) {
            case "guide": guide(); break;
            case "avatar": avatarSettings(); break;
            case "avatar-playback": avatarPlayback(); break;
            case "map": case "map-full": map(); break;
            case "reviews": reviews(); break;
            case "profile": profile(); break;
            case "routes": routeList(); break;
            case "route-detail": routeDetail(); break;
            case "login": login(); break;
            case "connection": connection(); break;
            case "settings": tourPreferences(); break;
            case "account": account(); break;
            case "records": records(); break;
            case "feedback": feedback(); break;
            case "call": call(); break;
            case "spot": spot(); break;
            case "visits": visits(); break;
            case "work": roles.work(); break;
            case "work-detail": roles.workDetail(); break;
            case "volunteer": roles.volunteer(); break;
            case "dispatch": roles.dispatch(); break;
            case "operations": roles.operations(); break;
            case "console": roles.console(); break;
            case "console-edit": roles.editor(); break;
            default: privacy(); break;
        }
    }
    private void renderNavigation(String title) {
        boolean guide = page.equals("guide"), fullMap = page.equals("map-full");
        boolean tab = Set.of("guide", "map", "reviews", "settings", "profile").contains(page);
        root.setBackground(guide ? ui.gradient(GradientDrawable.Orientation.TL_BR, 0, 0xffe6e2fb, 0xffe0ecfd, Ui.BACKGROUND)
                : ui.background(Ui.BACKGROUND, 0));
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        showConnection(connectionStatus);
        body.setPadding(ui.dp(fullMap ? 0 : 13), ui.dp(fullMap ? 0 : 10), ui.dp(fullMap ? 0 : 13), ui.dp(fullMap ? 0 : 18));
        header.removeAllViews();
        header.setVisibility(fullMap ? View.GONE : View.VISIBLE);
        LinearLayout.LayoutParams headerParams = new LinearLayout.LayoutParams(-1, -2);
        if (guide) headerParams.setMargins(ui.dp(13), ui.dp(8), ui.dp(13), ui.dp(2));
        header.setLayoutParams(headerParams);
        header.setPadding(ui.dp(guide ? 13 : 9), ui.dp(guide ? 8 : 2), ui.dp(guide ? 13 : 9), ui.dp(guide ? 8 : 2));
        header.setBackground(guide ? ui.surface(0xeaffffff, 13, 0x99ffffff) : ui.background(Ui.BACKGROUND, 0));
        if (guide) {
            header.addView(ui.icon("guide/menu.png", "打开板块导航", 22, Color.TRANSPARENT, 8, this::openDrawer), new LinearLayout.LayoutParams(ui.dp(42), ui.dp(42)));
            LinearLayout heading = ui.column();
            heading.setPadding(ui.dp(12), 0, 0, 0);
            TextView name = ui.section(title); name.setTextSize(18); name.setPadding(0, 0, 0, 0);
            heading.addView(name);
            header.addView(heading, new LinearLayout.LayoutParams(0, -2, 1));
            header.addView(ui.icon("guide/profile.png", "个人中心", 34, Color.TRANSPARENT, 12, () -> navigate("profile")),
                    new LinearLayout.LayoutParams(ui.dp(44), ui.dp(44)));
        } else {
            boolean tabHeader = tab && !routeMap;
            View leading = tabHeader ? ui.icon("guide/menu.png", "打开板块导航", 20, Color.TRANSPARENT, 8, this::openDrawer)
                    : ui.link("‹", this::back);
            if (!tabHeader) leading.setContentDescription("返回");
            header.addView(leading, new LinearLayout.LayoutParams(ui.dp(44), ui.dp(44)));
            TextView label = ui.section(tabHeader && !page.equals("settings") ? "AI 数字导游" : title);
            label.setGravity(Gravity.CENTER);
            header.addView(label, new LinearLayout.LayoutParams(0, -2, 1));
            header.addView(new Space(this), new LinearLayout.LayoutParams(ui.dp(44), ui.dp(44)));
        }
        String[] tabs = {"AI导游", "景区地图", "游览偏好", "游客评论", "个人中心"};
        String[] targets = {"guide", "map", "settings", "reviews", "profile"};
        navigation.removeAllViews();
        navigation.setVisibility(tab ? View.VISIBLE : View.GONE);
        for (int i = 0; i < tabs.length; i++) {
            String target = targets[i];
            boolean selected = page.equals(target);
            LinearLayout item = ui.column();
            item.setGravity(Gravity.CENTER);
            item.setBackground(ui.pressable(null, 8));
            ImageView icon;
            if (target.equals("settings")) {
                icon = new ImageView(this);
                icon.setImageResource(R.drawable.ic_tab_preferences);
                icon.setImageTintList(android.content.res.ColorStateList.valueOf(selected ? Ui.PURPLE : 0xff8791ab));
            } else {
                icon = ui.asset("tab-" + target + (selected ? "-active" : "") + ".png");
            }
            item.addView(icon, new LinearLayout.LayoutParams(ui.dp(23), ui.dp(23)));
            TextView caption = ui.text(tabs[i], 11, selected ? Ui.PURPLE : Ui.MUTED);
            caption.setPadding(0, ui.dp(3), 0, 0);
            item.addView(caption, new LinearLayout.LayoutParams(-2, -2));
            item.setSelected(selected);
            item.setContentDescription(tabs[i]);
            item.setFocusable(true);
            item.setOnClickListener(v -> { if (!selected) navigate(target); });
            navigation.addView(item, new LinearLayout.LayoutParams(0, ui.dp(55), 1));
        }
        navigation.setElevation(ui.dp(2));
    }
    private void openDrawer() {
        Dialog drawer = new Dialog(this);
        LinearLayout menu = ui.column();
        menu.setPadding(ui.dp(18), ui.dp(24), ui.dp(18), ui.dp(18));
        menu.setBackgroundColor(Color.WHITE);
        LinearLayout brand = ui.row();
        View mark = ui.icon("guide/temple.png", "景区导游首页", 26, 0xff7462ca, 13, () -> { drawer.dismiss(); navigate("guide"); });
        brand.addView(mark, new LinearLayout.LayoutParams(ui.dp(44), ui.dp(44)));
        TextView name = ui.title(site().optString("name", "AI 数字导游"));
        name.setPadding(ui.dp(10), 0, 0, 0);
        brand.addView(name, new LinearLayout.LayoutParams(0, -2, 1));
        menu.addView(brand);
        ui.space(menu, 22);
        String[] labels = {"AI 数字导游", "景区地图", "游览路线", "游览偏好", "游客评论", "个人中心", "服务连接"};
        String[] targets = {"guide", "map", "routes", "settings", "reviews", "profile", "connection"};
        for (int i = 0; i < labels.length; i++) {
            String target = targets[i];
            ui.menuItem(menu, labels[i], () -> { drawer.dismiss(); navigate(target); });
        }
        ui.space(menu, 14);
        menu.addView(ui.text(connectionStatus, 12, Ui.MUTED));
        ScrollView pane = new ScrollView(this); pane.addView(menu); pane.setFillViewport(true);
        drawer.setContentView(pane);
        Window window = drawer.getWindow();
        window.setBackgroundDrawableResource(android.R.color.transparent);
        window.setGravity(Gravity.START | Gravity.TOP);
        drawer.show();
        window.setLayout(Math.min(ui.dp(320), (int) (getResources().getDisplayMetrics().widthPixels * .81)), -1);
    }
    private void back() {
        switch (page) {
            case "guide": new AlertDialog.Builder(this).setMessage("退出数字导游？")
                    .setNegativeButton("继续使用", null).setPositiveButton("退出", (d, w) -> finish()).show(); break;
            case "spot": case "map-full": case "visits": navigate("map"); break;
            case "map": navigate(routeMap ? "route-detail" : "guide"); break;
            case "route-detail": navigate("routes"); break;
            case "routes": navigate(routeListFrom); break;
            case "records": navigate(recordFrom); break;
            case "login": navigate(loginReturn); break;
            case "account": case "feedback": case "avatar": navigate("profile"); break;
            case "work-detail": navigate("work"); break;
            case "dispatch": navigate("volunteer"); break;
            case "console-edit": navigate("console"); break;
            case "console": case "volunteer": case "operations": case "work": navigate("profile"); break;
            default: navigate("guide"); break;
        }
    }
    @Override public void onBackPressed() { back(); }

    private void connection() {
        LinearLayout card = ui.card(body);
        card.addView(ui.title("连接景区后台"));
        card.addView(ui.text("手机与电脑连接同一 Wi-Fi，运行「启动器 → 手机移动端 → 启动Android手机联调」，将窗口显示的接口地址填在下面。", 15, Ui.MUTED));
        EditText server = ui.field(card, "API 地址", false, 1);
        server.setText(api.base());
        server.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_VARIATION_URI);
        Button connect = ui.button("保存并检查连接", () -> { });
        card.addView(connect);
        connect.setOnClickListener(view -> {
            try {
                api.server(server.getText().toString());
                chat = new JSONArray(); prefs = null; upload = ""; roles.clearIdentity();
                offline = true;
                connect.setEnabled(false);
                String selected = api.base();
                api.async(() -> api.json("GET", "/bootstrap", null), (value, problem) -> {
                    connect.setEnabled(true);
                    if (destroyed || !selected.equals(api.base())) return;
                    if (problem != null) { error(problem + "\n请检查电脑后端、IP地址和同一Wi-Fi。模拟器可用10.0.2.2，USB转发可用127.0.0.1。"); return; }
                    boot = value; offline = false;
                    showConnection("已连接 · " + site().optString("name"));
                    navigate("guide");
                });
            } catch (Exception e) { error(e.getMessage()); }
        });
        ui.button(card, "使用 Android 模拟器地址", () -> server.setText("http://10.0.2.2:7861/mini-api"));
        ui.button(card, "使用 USB 转发地址", () -> server.setText("http://127.0.0.1:7861/mini-api"));
        card.addView(ui.text("电脑服务需保持运行。更换服务地址会清除本机登录，请重新登录对应后台。", 13, Ui.MUTED));
    }
    private void login() {
        TextView title = ui.title("欢迎回来"); body.addView(title);
        body.addView(ui.text("与现有网页共用账号，登录后可查看本人记录", 13, Ui.MUTED));
        ui.space(body, 10);
        LinearLayout card = ui.card(body);
        LinearLayout register = ui.card(body);
        register.setVisibility(View.GONE);
        EditText identifier = ui.field(card, "账号 / 手机号码 / 邮箱", false, 1);
        identifier.setHint("请输入账号");
        EditText password = ui.field(card, "密码", true, 1);
        password.setHint("请输入密码");
        LinearLayout privacyRow = ui.row();
        CheckBox consent = new CheckBox(this);
        consent.setText("已阅读并同意"); consent.setTextColor(Ui.MUTED);
        privacyRow.addView(consent);
        privacyRow.addView(ui.link("隐私说明", () -> new AlertDialog.Builder(this).setTitle("隐私说明")
                .setMessage(privacyText()).setPositiveButton("关闭", null).show()));
        card.addView(privacyRow);
        Button login = ui.primary("登录", () -> { });
        card.addView(login);
        login.setOnClickListener(v -> {
            if (!consent.isChecked()) { error("请阅读并同意隐私说明。"); return; }
            JSONObject payload = Api.object("identifier", identifier.getText().toString().trim(), "password", password.getText().toString());
            submit(login, () -> api.json("POST", "/mobile/auth/login", payload), result -> {
                api.setToken(result.optString("token"));
                roles.clearIdentity();
                chat = new JSONArray(); prefs = null; upload = "";
                navigate(loginReturn);
            });
        });
        ui.space(card, 10); ui.divider(card);
        TextView other = ui.text("其他登录方式", 12, Ui.MUTED);
        other.setGravity(Gravity.CENTER); card.addView(other);
        Button wechat = ui.button("微信扫码登录", () -> { });
        card.addView(wechat);
        wechat.setOnClickListener(v -> {
            if (!consent.isChecked()) { error("请阅读并同意隐私说明。"); return; }
            wechat.setEnabled(false);
            int current = generation;
            api.async(() -> api.json("POST", "/auth/qr/create", null), (result, problem) -> {
                wechat.setEnabled(true);
                if (destroyed || current != generation) {
                    if (result != null) cancelQr(Api.object("request_id", result.optString("request_id"), "poll_token", result.optString("poll_token")));
                    return;
                }
                if (problem != null) { error(problem); return; }
                showQr(result);
            });
        });
        Consumer<Boolean> showRegister = open -> {
            title.setText(open ? "注册账号" : "欢迎回来");
            card.setVisibility(open ? View.GONE : View.VISIBLE);
            register.setVisibility(open ? View.VISIBLE : View.GONE);
            scroll.scrollTo(0, 0);
        };
        ui.button(card, "没有账号，去注册", () -> showRegister.accept(true));
        EditText name = ui.field(register, "新账号（至少2个字符）", false, 1);
        EditText phone = ui.field(register, "11位手机号码", false, 1);
        phone.setInputType(android.text.InputType.TYPE_CLASS_PHONE);
        EditText email = ui.field(register, "邮箱", false, 1);
        email.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS);
        EditText secret = ui.field(register, "新密码（至少4位）", true, 1);
        EditText confirm = ui.field(register, "确认密码", true, 1);
        CheckBox registerConsent = new CheckBox(this); registerConsent.setText("已阅读并同意"); registerConsent.setTextColor(Ui.MUTED);
        LinearLayout registerPrivacy = ui.row(); registerPrivacy.addView(registerConsent);
        registerPrivacy.addView(ui.link("隐私说明", () -> new AlertDialog.Builder(this).setTitle("隐私说明")
                .setMessage(privacyText()).setPositiveButton("关闭", null).show()));
        register.addView(registerPrivacy);
        Button signup = ui.primary("注册普通游客账号", () -> { });
        register.addView(signup);
        signup.setOnClickListener(v -> {
            if (!registerConsent.isChecked()) { error("请阅读并同意隐私说明。"); return; }
            if (!secret.getText().toString().equals(confirm.getText().toString())) { error("两次密码不一致。"); return; }
            JSONObject payload = Api.object("identifier", name.getText().toString().trim(), "password", secret.getText().toString(),
                    "phone", phone.getText().toString().trim(), "email", email.getText().toString().trim());
            submit(signup, () -> api.json("POST", "/auth/register", payload), result -> {
                identifier.setText(name.getText());
                password.setText(""); secret.setText(""); confirm.setText("");
                toast(result.optString("message", "注册成功，请登录"));
                showRegister.accept(false);
            });
        });
        ui.button(register, "已有账号，去登录", () -> showRegister.accept(false));
    }
    private void cancelQr(JSONObject request) {
        api.async(() -> api.json("POST", "/auth/qr/cancel", request), (result, error) -> { });
    }
    private void showQr(JSONObject result) {
        JSONObject request = Api.object("request_id", result.optString("request_id"), "poll_token", result.optString("poll_token"));
        long expires = System.currentTimeMillis() + result.optInt("expires_in", 180) * 1000L;
        int current = generation;
        LinearLayout content = ui.column(); content.setPadding(ui.dp(20), ui.dp(10), ui.dp(20), ui.dp(10));
        ImageView image = new ImageView(this); image.setScaleType(ImageView.ScaleType.FIT_CENTER);
        content.addView(image, new LinearLayout.LayoutParams(-1, ui.dp(260)));
        TextView hint = ui.text("请用另一台设备的微信扫描，完成微信登录后确认本次登录。", 14, Ui.MUTED);
        content.addView(hint);
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle("微信扫码登录").setView(content).setNegativeButton("取消", null).create();
        boolean[] cancelled = {false}, confirmed = {false};
        Runnable[] poll = new Runnable[1];
        poll[0] = () -> {
            if (cancelled[0] || destroyed || current != generation) { dialog.dismiss(); return; }
            long seconds = (expires - System.currentTimeMillis()) / 1000;
            if (seconds <= 0) { hint.setText("登录码已过期，请关闭后重新生成。"); return; }
            api.async(() -> api.json("POST", "/mobile/auth/qr/poll", request), (value, error) -> {
                if (cancelled[0] || destroyed || current != generation) return;
                if (error != null) hint.setText(error + "\n剩余 " + seconds + " 秒，正在重试…");
                else if (value.optString("state").equals("confirmed")) {
                    confirmed[0] = true;
                    api.setToken(value.optString("token"));
                    roles.clearIdentity();
                    chat = new JSONArray(); prefs = null; upload = "";
                    dialog.dismiss(); navigate(loginReturn); return;
                } else if (!value.optString("state").equals("pending")) {
                    hint.setText("本次登录已取消或失效，请重新生成登录码。"); return;
                } else hint.setText("请用另一台设备的微信扫描并确认。剩余 " + seconds + " 秒");
                main.postDelayed(poll[0], 2000);
            });
        };
        dialog.setOnDismissListener(d -> {
            cancelled[0] = true;
            main.removeCallbacks(poll[0]);
            if (!confirmed[0]) cancelQr(request);
        });
        dialog.show();
        api.async(() -> api.bytes("GET", "/auth/qr/" + result.optString("request_id") + "/image", null), (bytes, error) -> {
            if (cancelled[0] || destroyed || current != generation) return;
            if (error != null) { hint.setText(error); return; }
            image.setImageBitmap(BitmapFactory.decodeByteArray(bytes, 0, bytes.length));
            poll[0].run();
        });
    }
    private void guide() {
        chatScreen.setPadding(ui.dp(13), ui.dp(8), ui.dp(13), ui.dp(3));
        LinearLayout toolbar = ui.row();
        toolbar.setGravity(Gravity.END | Gravity.CENTER_VERTICAL);
        toolbar.addView(ui.icon("tab-guide-active.png", "开启新对话", 19, Color.TRANSPARENT, 8, this::startNewChat),
                new LinearLayout.LayoutParams(ui.dp(44), ui.dp(44)));
        toolbar.addView(ui.icon("guide/history.png", "查看历史记录", 19, Color.TRANSPARENT, 8,
                () -> { if (loginRequired()) openRecords("history"); }),
                new LinearLayout.LayoutParams(ui.dp(44), ui.dp(44)));
        toolbar.addView(ui.icon("guide/phone.png", "语音通话", 19, Color.TRANSPARENT, 8,
                () -> { if (loginRequired()) microphone(() -> navigate("call")); }),
                new LinearLayout.LayoutParams(ui.dp(44), ui.dp(44)));
        FrameLayout speaker = (FrameLayout) ui.icon("guide/speaker.png", "静音", 19, Color.TRANSPARENT, 8, () -> {
            guideMuted = !guideMuted;
            if (guideMuted) stopSpeech();
            updateSpeaker();
        });
        speakerIcon = (ImageView) speaker.getChildAt(0);
        toolbar.addView(speaker, new LinearLayout.LayoutParams(ui.dp(44), ui.dp(44)));
        updateSpeaker();
        chatScreen.addView(toolbar);

        conversation = new ScrollView(this);
        conversation.setFillViewport(true);
        conversation.setVerticalScrollBarEnabled(false);
        messages = ui.column();
        conversation.addView(messages);
        chatScreen.addView(conversation, new LinearLayout.LayoutParams(-1, 0, 1));
        drawMessages();

        LinearLayout prompts = ui.column();
        prompts.setPadding(0, 0, 0, ui.dp(18));
        prompts.addView(ui.text("为你推荐", 14, Ui.MUTED));
        for (String prompt : new String[]{"有什么游览路线？", "开放时间是什么？", "游览时要注意什么？"}) {
            Button option = ui.button(prompt, () -> {
                if (question != null && !chatBusy && !clearingChat && !recording) question.setText(prompt);
            });
            option.setTextSize(14);
            option.setMinHeight(ui.dp(38));
            option.setMinimumHeight(ui.dp(38));
            option.setPadding(ui.dp(12), ui.dp(8), ui.dp(12), ui.dp(8));
            option.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
            option.setTextColor(Ui.INK);
            option.setBackground(ui.pressable(ui.surface(Color.WHITE, 8, 0xffe2def2), 8));
            LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-2, -2);
            params.topMargin = ui.dp(10);
            prompts.addView(option, params);
        }
        chatScreen.addView(prompts);
        recommendations = prompts;
        buildComposer(chatScreen);
        chatScreen.requestFocus();
        if (!api.token().isEmpty()) {
            refreshChat();
            load(() -> api.json("GET", "/preferences", null), this::applyGuidePreferences);
        }
    }
    private void refreshChat() {
        long revision = chatRevision;
        load(() -> api.json("GET", "/chat", null), result -> {
            if (revision == chatRevision && !chatBusy && !clearingChat) {
                chat = array(result, "items");
                drawMessages();
            }
        });
    }
    private void startNewChat() {
        if (chatBusy || clearingChat || recording || voiceSyncPending || !loginRequired()) return;
        new AlertDialog.Builder(this).setMessage("开启新对话？历史讲解仍可在「查看历史记录」中查看。")
                .setNegativeButton("取消", null).setPositiveButton("确定", (dialog, which) -> {
                    stopSpeech();
                    clearingChat = true;
                    updateComposer();
                    long identity = api.identity();
                    api.async(() -> api.json("DELETE", "/chat", null), (result, problem) -> {
                        clearingChat = false;
                        if (destroyed || identity != api.identity()) return;
                        if (problem == null) {
                            chatRevision++;
                            chat = new JSONArray();
                            draft = "";
                            upload = "";
                            attachmentPreview = null;
                            if (question != null) question.setText("");
                            toast(result.optString("message"));
                        } else {
                            error(problem);
                        }
                        updateComposer();
                        drawMessages();
                    });
                }).show();
    }
    private void avatarSettings() {
        LinearLayout preview = ui.card(body);
        avatarChoice = guideSetting(preview, "数字人形象", "avatar");
        ui.space(preview, 10);
        buildAvatarStage(preview, 268);
        LinearLayout settings = ui.card(body);
        languageChoice = guideSetting(settings, "讲解语言", "language");
        ui.space(settings, 8);
        voiceChoice = guideSetting(settings, "语音音色", "voice");
        ui.space(settings, 8);
        settings.addView(guideLabel("AI 模型"), new LinearLayout.LayoutParams(-2, -2));
        ui.space(settings, 5);
        TextView model = ui.text("千问 Qwen · 景区默认", 14, 0xff56617c);
        model.setBackground(ui.surface(0xfff8f9ff, 8, 0xffe8eaf4));
        model.setPadding(ui.dp(11), ui.dp(9), ui.dp(11), ui.dp(9));
        settings.addView(model, new LinearLayout.LayoutParams(-1, -2));
        updateGuideSettings();
        if (!api.token().isEmpty()) load(() -> api.json("GET", "/preferences", null), this::applyGuidePreferences);
    }
    private void buildAvatarStage(LinearLayout parent, int height) {
        stage = new FrameLayout(this);
        stage.setBackground(ui.background(0xff25285e, 13));
        stage.setClipToOutline(true);
        parent.addView(stage, new LinearLayout.LayoutParams(-1, ui.dp(height)));
        avatarName = ui.text(avatarLabel(), 12, 0xffe8f2f8);
        avatarName.setPadding(ui.dp(12), ui.dp(4), ui.dp(12), ui.dp(4));
        avatarName.setBackground(ui.background(0x9b0e1a24, 10));
        FrameLayout.LayoutParams nameParams = new FrameLayout.LayoutParams(-2, -2, Gravity.TOP | Gravity.CENTER_HORIZONTAL);
        nameParams.topMargin = ui.dp(10);
        stage.addView(avatarName, nameParams);
        updateAvatarStage();
    }
    private void avatarPlayback() {
        buildAvatarStage(body, 335);
        if (!currentAvatar().contains("Live2D")) {
            avatarVideo = new VideoView(this);
            avatarVideo.setAudioFocusRequest(AudioManager.AUDIOFOCUS_NONE);
            avatarVideo.setVisibility(View.GONE);
            avatarVideo.setMediaController(new MediaController(this));
            avatarVideo.setOnCompletionListener(player -> stopSpeech());
            avatarVideo.setOnErrorListener((player, what, extra) -> { stopSpeech(); error("视频播放失败，请重试。"); return true; });
            stage.addView(avatarVideo, 1, new FrameLayout.LayoutParams(-1, -1, Gravity.CENTER));
        }
        ui.space(body, 10);
        ui.button(body, "播放讲解", () -> startAvatarPlayback(playbackText));
        if (!playbackText.isEmpty()) {
            LinearLayout reply = ui.card(body);
            reply.addView(ui.text(playbackText, 15, Ui.INK));
        }
    }
    private void openRecords(String kind) {
        recordFrom = page.equals("guide") ? "guide" : "profile";
        recordKind = kind;
        recordPage = 1;
        navigate("records");
    }
    private void updateSpeaker() {
        ImageView image = ui.asset(guideMuted ? "guide/muted.png" : "guide/speaker.png");
        speakerIcon.setImageDrawable(image.getDrawable());
        ((View) speakerIcon.getParent()).setContentDescription(guideMuted ? "取消静音" : "静音");
    }
    private String currentAvatar() { return prefs == null ? "导游小灵（Live2D 实时）" : prefs.optString("avatar", "导游小灵（Live2D 实时）"); }
    private String avatarLabel() { return currentAvatar().replaceFirst("（.*$", ""); }
    private void updateAvatarStage() {
        if (scene != null) { stage.removeView(scene); scene.destroy(); }
        scene = new SceneView(this, api, "avatar.html", Api.object("avatar", currentAvatar()), offline, null);
        scene.setBackgroundColor(0xff25285e);
        stage.addView(scene, 0, new FrameLayout.LayoutParams(-1, -1));
        avatarName.setText(avatarLabel());
    }
    private TextView guideLabel(String label) {
        TextView view = ui.text(label, 12, 0xff53617f);
        view.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        view.setPadding(ui.dp(5), ui.dp(2), ui.dp(5), ui.dp(2));
        view.setBackground(ui.background(0xffeef0fb, 4));
        return view;
    }
    private Button guideSetting(LinearLayout panel, String label, String key) {
        panel.addView(guideLabel(label), new LinearLayout.LayoutParams(-2, -2));
        ui.space(panel, 5);
        Button choice = ui.button("", () -> chooseGuideSetting(key, label));
        choice.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        choice.setSingleLine(true);
        choice.setTextColor(0xff56617c);
        choice.setBackground(ui.pressable(ui.surface(0xfff8f9ff, 8, 0xffe8eaf4), 8));
        panel.addView(choice, new LinearLayout.LayoutParams(-1, -2));
        return choice;
    }
    private static JSONObject matching(JSONArray items, String key, String value) {
        for (int i = 0; i < items.length(); i++) {
            JSONObject candidate = item(items, i);
            if (candidate.optString(key).equals(value)) return candidate;
        }
        return item(items, 0);
    }
    private void updateGuideSettings() {
        JSONObject values = prefs == null ? new JSONObject() : prefs;
        JSONObject avatar = matching(avatarOptions, "avatar", currentAvatar());
        JSONObject language = matching(array(avatar, "languages"), "value", values.optString("language"));
        JSONObject voice = matching(array(language, "voices"), "value", values.optString("voice"));
        avatarChoice.setText(currentAvatar() + "  ▾");
        languageChoice.setText(language.optString("label", "普通话") + "  ▾");
        voiceChoice.setText(voice.optString("label", "景区默认音色") + "  ▾");
    }
    private void applyGuidePreferences(JSONObject response) {
        String previousAvatar = currentAvatar();
        prefs = response.optJSONObject("settings");
        avatarOptions = array(response, "options");
        if (page.equals("avatar")) {
            updateGuideSettings();
            if (!previousAvatar.equals(currentAvatar())) updateAvatarStage();
        } else if (page.equals("guide") && !previousAvatar.equals(currentAvatar())) {
            drawMessages();
        }
    }
    private void chooseGuideSetting(String key, String label) {
        if (chatBusy || recording || savingGuideSettings || !loginRequired()) return;
        if (prefs == null || avatarOptions.length() == 0) {
            load(() -> api.json("GET", "/preferences", null), result -> {
                applyGuidePreferences(result);
                if (prefs == null || avatarOptions.length() == 0) error("后台尚未配置可用的讲解设置。");
                else chooseGuideSetting(key, label);
            });
            return;
        }
        JSONObject avatar = matching(avatarOptions, "avatar", currentAvatar());
        JSONArray languages = array(avatar, "languages");
        JSONObject language = matching(languages, "value", prefs.optString("language"));
        JSONArray options = switch (key) {
            case "avatar" -> avatarOptions;
            case "language" -> languages;
            default -> array(language, "voices");
        };
        if (options.length() == 0) { error("当前形象暂无可用选项。"); return; }
        String idKey = key.equals("avatar") ? "avatar" : "value";
        String[] labels = new String[options.length()];
        int selected = 0;
        for (int i = 0; i < labels.length; i++) {
            JSONObject option = item(options, i);
            labels[i] = option.optString(key.equals("avatar") ? "avatar" : "label");
            if (prefs.optString(key).equals(option.optString(idKey))) selected = i;
        }
        new AlertDialog.Builder(this).setTitle(label).setSingleChoiceItems(labels, selected, (dialog, index) -> {
            dialog.dismiss();
            saveGuideSetting(key, item(options, index).optString(idKey));
        }).setNegativeButton("取消", null).show();
    }
    private void saveGuideSetting(String key, String selected) {
        JSONObject avatar = matching(avatarOptions, "avatar", key.equals("avatar") ? selected : currentAvatar());
        JSONObject language = matching(array(avatar, "languages"), "value", key.equals("language") ? selected : prefs.optString("language"));
        JSONObject voice = matching(array(language, "voices"), "value", key.equals("voice") ? selected : prefs.optString("voice"));
        if (!voice.has("value")) { error("该形象暂无可用音色。"); return; }
        JSONObject value = Api.object("avatar", avatar.optString("avatar"), "language", language.optString("value"),
                "voice", voice.optString("value"), "route", prefs.optString("route", "none"));
        int current = generation;
        long session = api.identity();
        savingGuideSettings = true;
        api.async(() -> api.json("PUT", "/preferences", value), (saved, problem) -> {
            savingGuideSettings = false;
            if (destroyed || session != api.identity()) return;
            if (problem != null) { if (current == generation) error(problem); return; }
            applyGuidePreferences(Api.object("settings", saved, "options", avatarOptions));
        });
    }
    private void buildComposer(LinearLayout workspace) {
        attachmentRow = ui.row();
        attachment = new ImageView(this);
        attachment.setScaleType(ImageView.ScaleType.CENTER_CROP);
        attachment.setBackground(ui.background(0xffeef0fb, 8));
        attachment.setClipToOutline(true);
        attachment.setContentDescription("已上传的景点照片");
        attachmentRow.addView(attachment, new LinearLayout.LayoutParams(ui.dp(52), ui.dp(52)));
        attachmentRow.addView(ui.link("移除图片 ×", () -> { upload = ""; attachmentPreview = null; updateComposer(); }));
        workspace.addView(attachmentRow);
        LinearLayout composer = ui.row();
        composer.setPadding(ui.dp(5), ui.dp(5), ui.dp(5), ui.dp(5));
        composer.setBackground(ui.surface(Color.WHITE, 12, 0xffd9dff4));
        Button add = ui.button("＋", this::choosePhoto);
        add.setTextSize(24); add.setPadding(0, 0, 0, 0);
        add.setBackground(ui.pressable(null, 8));
        add.setContentDescription("上传图片");
        composer.addView(add, new LinearLayout.LayoutParams(ui.dp(45), ui.dp(45)));
        question = new EditText(this);
        question.setTextColor(Ui.INK); question.setHintTextColor(Ui.MUTED); question.setTextSize(15);
        question.setBackgroundColor(Color.TRANSPARENT);
        question.setSingleLine(false);
        question.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
        question.setMaxLines(2);
        question.setGravity(Gravity.CENTER_VERTICAL | Gravity.START);
        question.setPadding(ui.dp(8), 0, ui.dp(6), 0);
        question.setImeOptions(android.view.inputmethod.EditorInfo.IME_ACTION_SEND);
        question.setOnEditorActionListener((view, action, event) -> {
            if (action != android.view.inputmethod.EditorInfo.IME_ACTION_SEND || (question.length() == 0 && upload.isEmpty())) return false;
            send(); return true;
        });
        question.setFilters(new InputFilter[]{new InputFilter.LengthFilter(2000)});
        question.setText(draft);
        composer.addView(question, new LinearLayout.LayoutParams(0, ui.dp(45), 1));
        FrameLayout right = new FrameLayout(this);
        recordButton = ui.button("", () -> {
            if (recording) finishRecording(true);
            else if (loginRequired()) microphone(() -> { if (question != null) record(false); });
        });
        recordIcon = ui.asset("guide/microphone.png");
        right.addView(recordButton, new FrameLayout.LayoutParams(-1, -1));
        right.addView(recordIcon, new FrameLayout.LayoutParams(ui.dp(22), ui.dp(22), Gravity.CENTER));
        sendButton = ui.button("↑", this::send);
        sendButton.setTextColor(Ui.PURPLE);
        sendButton.setContentDescription("发送"); sendButton.setTextSize(23); sendButton.setPadding(0, 0, 0, 0);
        sendButton.setBackground(ui.pressable(null, 8));
        right.addView(sendButton, new FrameLayout.LayoutParams(-1, -1));
        composer.addView(right, new LinearLayout.LayoutParams(ui.dp(45), ui.dp(45)));
        workspace.addView(composer);
        question.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence text, int start, int count, int after) { }
            @Override public void onTextChanged(CharSequence text, int start, int before, int count) { updateComposer(); }
            @Override public void afterTextChanged(Editable editable) { }
        });
        TextView note = ui.text("AI 生成内容，请结合景区现场公告核实", 11, Ui.MUTED);
        note.setGravity(Gravity.CENTER); workspace.addView(note);
        updateComposer();
    }
    private void showReviewKeyboard() {
        if (reviewComposer == null || !foreground) return;
        EditText editor = reviewComposer.input;
        editor.requestFocus();
        editor.post(() -> {
            if (reviewComposer != null && reviewComposer.input == editor && editor.hasFocus() && foreground) {
                getSystemService(android.view.inputmethod.InputMethodManager.class)
                        .showSoftInput(editor, android.view.inputmethod.InputMethodManager.SHOW_IMPLICIT);
            }
        });
    }
    private void updateKeyboardVisibility() {
        if (reviewComposer == null) return;
        if (!reviewComposer.input.hasFocus() && !reviewKeyboardVisible) return;

        WindowInsets insets = root.getRootWindowInsets();
        boolean visible = insets != null && (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R
                ? insets.isVisible(WindowInsets.Type.ime())
                : insets.getSystemWindowInsetBottom() > insets.getStableInsetBottom() + ui.dp(80));
        if (!visible) {
            Rect frame = new Rect();
            root.getWindowVisibleDisplayFrame(frame);
            int bottom;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                bottom = getWindowManager().getCurrentWindowMetrics().getBounds().bottom;
            } else {
                View decor = getWindow().getDecorView();
                int[] position = new int[2];
                decor.getLocationOnScreen(position);
                bottom = position[1] + decor.getHeight();
            }
            visible = frame.height() > 0 && bottom - frame.bottom > ui.dp(90);
        }
        if (reviewKeyboardVisible != visible) {
            reviewKeyboardVisible = visible;
            updateReviewComposer();
        }
    }
    private void updateComposer() {
        if (question == null) return;
        boolean hasImage = !upload.isEmpty();
        boolean showSend = !recording && (chatBusy || !question.getText().toString().trim().isEmpty() || hasImage);
        sendButton.setVisibility(showSend ? View.VISIBLE : View.GONE);
        sendButton.setEnabled(!chatBusy && !clearingChat);
        sendButton.setAlpha(chatBusy || clearingChat ? .6f : 1f);
        recordButton.setVisibility(showSend ? View.GONE : View.VISIBLE);
        recordIcon.setVisibility(showSend ? View.GONE : View.VISIBLE);
        recordButton.setContentDescription(recording ? "结束录音" : "语音输入");
        recordButton.setBackground(ui.pressable(null, 8));
        recordButton.setTextColor(0xffa64b5a);
        recordButton.setEnabled(!clearingChat);
        recordButton.setText(recording ? "■" : ""); recordButton.setPadding(0, 0, 0, 0);
        recordIcon.setAlpha(recording ? 0f : 1f);
        question.setHint(recording ? "正在录音 · 点击右侧结束" : "在这里输入您的问题…");
        attachmentRow.setVisibility(hasImage ? View.VISIBLE : View.GONE);
        if (hasImage && attachmentPreview != null) attachment.setImageBitmap(attachmentPreview);
    }
    private void updateReviewComposer() {
        if (reviewComposer == null) return;
        navigation.setVisibility(reviewKeyboardVisible ? View.GONE : View.VISIBLE);
        reviewComposer.update(reviewKeyboardVisible, recording && reviewRecording, reviewPosting || reviewPhotoLoading,
                reviewPhotoIdentity == api.identity() ? reviewPhotoPreview : null);
    }
    private void drawMessages() {
        if (messages == null) return;
        messages.removeAllViews();
        if (chat.length() == 0 && !chatBusy) {
            LinearLayout welcome = ui.column();
            welcome.setGravity(Gravity.CENTER); welcome.setPadding(ui.dp(13), 0, ui.dp(13), ui.dp(12));
            welcome.addView(ui.asset("guide/welcome.png"), new LinearLayout.LayoutParams(ui.dp(94), ui.dp(94)));
            ui.space(welcome, 12);
            TextView title = ui.section(site().optString("welcome_title", "欢迎使用 AI 数字导游"));
            title.setGravity(Gravity.CENTER); welcome.addView(title);
            TextView subtitle = ui.text(site().optString("welcome_text", "上传图片或语音提问，开启你的旅行咨询之旅"), 13, 0xff65748e);
            subtitle.setGravity(Gravity.CENTER); welcome.addView(subtitle);
            messages.addView(welcome, new LinearLayout.LayoutParams(-1, 0, 1));
        }
        for (int i = 0; i < chat.length(); i++) {
            JSONObject message = item(chat, i);
            boolean user = message.optString("role").equals("user");
            LinearLayout card = ui.column();
            card.setPadding(ui.dp(12), ui.dp(6), ui.dp(12), ui.dp(6));
            card.setBackground(ui.background(user ? 0xffe9e9fc : Color.WHITE, 11));
            LinearLayout.LayoutParams bubble = new LinearLayout.LayoutParams(-1, -2);
            bubble.setMargins(ui.dp(user ? 25 : 3), ui.dp(6), ui.dp(user ? 3 : 25), ui.dp(6));
            messages.addView(card, bubble);
            card.addView(ui.text(user ? "我" : avatarLabel(), 11, Ui.MUTED));
            String content = message.optString("content");
            TextView text = ui.text(content, 15, Ui.INK);
            text.setTextIsSelectable(true);
            card.addView(text);
            if (!user) {
                LinearLayout actions = ui.row();
                actions.addView(ui.link("朗读回复", () -> speak(content)));
                actions.addView(ui.link("数字人讲解", () -> playAvatar(content)));
                card.addView(actions);
            }
        }
        if (chatBusy) messages.addView(ui.text("正在为您整理讲解…", 13, Ui.MUTED));
        if (chat.length() != 0 || chatBusy) {
            ScrollView pane = conversation;
            LinearLayout content = messages;
            pane.post(() -> pane.scrollTo(0, content.getHeight()));
        }
    }
    private void send() {
        if (voiceSyncPending) { toast("正在同步通话记录，请稍候"); return; }
        if (chatBusy || clearingChat || recording || question == null || !loginRequired()) return;
        String text = question.getText().toString().trim();
        String picture = upload;
        if (text.isEmpty() && picture.isEmpty()) { error("请输入问题或选择图片。"); return; }
        draft = text;
        chatBusy = true;
        updateComposer();
        drawMessages();
        ((android.view.inputmethod.InputMethodManager) getSystemService(INPUT_METHOD_SERVICE))
                .hideSoftInputFromWindow(question.getWindowToken(), 0);
        long identity = api.identity();
        api.async(() -> api.json("POST", "/chat", Api.object("message", text, "upload_id", picture)), (result, problem) -> {
            chatBusy = false;
            if (destroyed) return;
            if (identity != api.identity()) { chat = new JSONArray(); upload = ""; if (page.equals("guide")) render(); return; }
            if (problem != null) {
                if (page.equals("guide")) { updateComposer(); drawMessages(); }
                error(problem); return;
            }
            chat.put(Api.object("role", "user", "content", text.isEmpty() ? "请介绍图片中的景点。" : text));
            chat.put(Api.object("role", "assistant", "content", result.optString("reply")));
            upload = ""; draft = ""; attachmentPreview = null;
            if (page.equals("guide")) {
                question.setText(""); updateComposer(); drawMessages();
            }
        });
    }
    private void choosePhoto() {
        if (chatBusy || clearingChat || recording || !loginRequired()) return;
        photoPurpose = "guide";
        showPhotoChoice();
    }
    void chooseRolePhoto() {
        photoPurpose = "role";
        showPhotoChoice();
    }
    private void showPhotoChoice() {
        new AlertDialog.Builder(this).setItems(new String[]{"拍摄照片", "从相册选择"}, (dialog, which) -> {
            try {
                if (which == 0) {
                    Uri uri = Uri.parse("content://cn.qishan.guide.photos/capture.jpg");
                    Intent intent = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
                    intent.putExtra(MediaStore.EXTRA_OUTPUT, uri);
                    intent.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_READ_URI_PERMISSION);
                    intent.setClipData(ClipData.newRawUri("景点照片", uri));
                    startActivityForResult(intent, 102);
                } else {
                    Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("image/*").addCategory(Intent.CATEGORY_OPENABLE);
                    startActivityForResult(intent, 101);
                }
            } catch (ActivityNotFoundException e) { error("当前设备没有可用的相机或相册应用。"); }
        }).show();
    }
    private record PhotoUpload(String id, Bitmap preview) { }
    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (result != RESULT_OK || (request != 101 && request != 102)) return;
        Uri uri = request == 102 ? Uri.parse("content://cn.qishan.guide.photos/capture.jpg") : data == null ? null : data.getData();
        if (uri == null) return;
        String purpose = photoPurpose;
        if (purpose.equals("review")) {
            reviewPhotoLoading = true;
            updateReviewComposer();
        }
        long revision = chatRevision;
        long identity = api.identity();
        api.async(() -> {
            byte[] raw;
            try (InputStream input = getContentResolver().openInputStream(uri)) { raw = readBytes(input, 30 * 1024 * 1024); }
            BitmapFactory.Options bounds = new BitmapFactory.Options();
            bounds.inJustDecodeBounds = true;
            BitmapFactory.decodeByteArray(raw, 0, raw.length, bounds);
            if (bounds.outWidth <= 0 || bounds.outHeight <= 0) throw new IOException("无法读取这张图片。");
            BitmapFactory.Options options = new BitmapFactory.Options();
            options.inSampleSize = Math.max(1, (int) Math.ceil(Math.max(bounds.outWidth, bounds.outHeight) / 1800.0));
            Bitmap bitmap = BitmapFactory.decodeByteArray(raw, 0, raw.length, options);
            if (bitmap == null) throw new IOException("图片解码失败。");
            android.media.ExifInterface exif = new android.media.ExifInterface(new ByteArrayInputStream(raw));
            int orientation = exif.getAttributeInt(android.media.ExifInterface.TAG_ORIENTATION, android.media.ExifInterface.ORIENTATION_NORMAL);
            Matrix matrix = new Matrix();
            switch (orientation) {
                case 2: matrix.setScale(-1, 1); break;
                case 3: matrix.setRotate(180); break;
                case 4: matrix.setScale(1, -1); break;
                case 5: matrix.setRotate(90); matrix.postScale(-1, 1); break;
                case 6: matrix.setRotate(90); break;
                case 7: matrix.setRotate(-90); matrix.postScale(-1, 1); break;
                case 8: matrix.setRotate(-90); break;
                default: break;
            }
            if (!matrix.isIdentity()) {
                Bitmap rotated = Bitmap.createBitmap(bitmap, 0, 0, bitmap.getWidth(), bitmap.getHeight(), matrix, true);
                if (rotated != bitmap) bitmap.recycle();
                bitmap = rotated;
            }
            ByteArrayOutputStream output = new ByteArrayOutputStream();
            bitmap.compress(Bitmap.CompressFormat.JPEG, 88, output);
            Bitmap preview = null;
            if (purpose.equals("guide") || purpose.equals("review")) {
                float scale = Math.min(1f, 180f / Math.max(bitmap.getWidth(), bitmap.getHeight()));
                preview = Bitmap.createScaledBitmap(bitmap, Math.max(1, Math.round(bitmap.getWidth() * scale)),
                        Math.max(1, Math.round(bitmap.getHeight() * scale)), true);
            }
            if (preview != bitmap) bitmap.recycle();
            JSONObject saved = api.upload("/uploads/image", output.toByteArray(), "scenic.jpg", "image/jpeg");
            return new PhotoUpload(saved.optString("upload_id"), preview);
        }, (value, problem) -> {
            if (destroyed) return;
            if (purpose.equals("review")) {
                reviewPhotoLoading = false;
                if (identity == api.identity() && problem == null) {
                    reviewUpload = value.id();
                    reviewPhotoPreview = value.preview();
                    reviewPhotoIdentity = identity;
                    if (page.equals("reviews")) showReviewKeyboard();
                }
                updateReviewComposer();
            }
            if (identity != api.identity() || (purpose.equals("guide") && revision != chatRevision)) return;
            if (problem != null) { error(problem); return; }
            if (purpose.equals("review")) return;
            if (purpose.equals("role")) { roles.addUpload(value.id()); return; }
            if (purpose.equals("account")) {
                JSONObject payload = Api.object("action", "save", "values", Api.object("upload", value.id()));
                load(() -> api.json("POST", "/mobile/account/avatar", payload), saved -> { toast("头像已更新"); render(); });
                return;
            }
            upload = value.id();
            attachmentPreview = value.preview();
            if (page.equals("guide")) updateComposer();
            toast("图片已上传，可以输入问题后发送");
        });
    }
    private void microphone(Runnable action) {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) action.run();
        else { pendingMicrophone = action; requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 201); }
    }
    @Override public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(request, permissions, results);
        if (request == 201) {
            Runnable action = pendingMicrophone; pendingMicrophone = null;
            if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED && action != null) action.run();
            else error("麦克风权限未开启，可以继续使用文字和图片问答。");
        } else if (request == 202) {
            Consumer<Location> action = pendingLocation;
            pendingLocation = null;
            if (action != null && checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED) locate(action);
            else error("定位权限未开启，可以继续浏览景区地图。");
        } else if (request == 203) {
            if (checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED) roles.checkIn();
            else error("签到需要定位权限，请在系统设置中允许后重试。");
        }
    }
    @SuppressWarnings("MissingPermission")
    private void record(boolean forReview) {
        reviewRecording = forReview;
        try {
            stopSpeech();
            int size = Math.max(8192, AudioRecord.getMinBufferSize(16000, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT));
            dictation = new AudioRecord(MediaRecorder.AudioSource.MIC, 16000, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, size);
            if (dictation.getState() != AudioRecord.STATE_INITIALIZED) throw new IOException("无法开启麦克风。");
            dictationBytes = new ByteArrayOutputStream();
            recording = true;
            dictation.startRecording();
            updateComposer();
            updateReviewComposer();
            captureThread = new Thread(() -> {
                byte[] chunk = new byte[3200];
                try {
                    while (recording && dictationBytes.size() < 16000 * 2 * 60) {
                        int count = dictation.read(chunk, 0, chunk.length);
                        if (count < 0) throw new IOException("录音中断，请重试。");
                        if (count > 0) dictationBytes.write(chunk, 0, count);
                    }
                    if (recording) main.post(() -> finishRecording(true));
                } catch (Exception e) { main.post(() -> { if (recording) { finishRecording(false); error("录音中断，请重试。"); } }); }
            }, "guide-dictation");
            captureThread.start();
            main.postDelayed(stopRecording, 60000);
        } catch (Exception e) { finishRecording(false); error("录音失败，请检查麦克风权限和设备。"); }
    }
    private void finishRecording(boolean transcribe) {
        if (!recording && dictation == null) return;
        recording = false;
        boolean forReview = reviewRecording;
        reviewRecording = false;
        main.removeCallbacks(stopRecording);
        if (dictation != null) { try { dictation.stop(); } catch (Exception ignored) { } }
        try { if (captureThread != null) captureThread.join(600); }
        catch (InterruptedException e) { Thread.currentThread().interrupt(); }
        if (dictation != null) { dictation.release(); dictation = null; }
        updateComposer();
        updateReviewComposer();
        if (!transcribe || dictationBytes == null || dictationBytes.size() == 0) return;
        byte[] pcm = dictationBytes.toByteArray();
        byte[] wav;
        try { wav = wav(pcm); }
        catch (IOException e) { error("录音保存失败，请重试。"); return; }
        toast("正在识别语音…");
        long revision = chatRevision;
        load(() -> api.upload("/asr", wav, "voice.wav", "audio/wav"), result -> {
            if (forReview) {
                if (reviewComposer != null) {
                    reviewComposer.insertText(result.optString("text"));
                    showReviewKeyboard();
                }
            } else if (revision == chatRevision) {
                draft = result.optString("text");
                if (question != null) question.setText(draft);
            }
            toast("识别完成，请确认文字后发送");
        });
    }
    private static byte[] wav(byte[] pcm) throws IOException {
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        java.nio.ByteBuffer header = java.nio.ByteBuffer.allocate(44).order(java.nio.ByteOrder.LITTLE_ENDIAN);
        header.put("RIFF".getBytes(StandardCharsets.US_ASCII)).putInt(pcm.length + 36)
                .put("WAVEfmt ".getBytes(StandardCharsets.US_ASCII)).putInt(16).putShort((short) 1).putShort((short) 1)
                .putInt(16000).putInt(32000).putShort((short) 2).putShort((short) 16)
                .put("data".getBytes(StandardCharsets.US_ASCII)).putInt(pcm.length);
        output.write(header.array()); output.write(pcm);
        return output.toByteArray();
    }
    private boolean focus() {
        audioFocus = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
                .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                .setOnAudioFocusChangeListener(change -> {
                    if (change < 0) {
                        stopSpeech();
                        if (voice != null) { voice.close("音频被其他应用中断，请重新拨打。"); voice = null; restoreAudio(); }
                    }
                }).build();
        return audioManager.requestAudioFocus(audioFocus) == AudioManager.AUDIOFOCUS_REQUEST_GRANTED;
    }
    private void speak(String text) {
        if (!loginRequired()) return;
        if (guideMuted && page.equals("guide")) { guideMuted = false; updateSpeaker(); }
        stopSpeech();
        if (text.length() > 800) text = text.substring(0, 800);
        String content = text;
        load(() -> api.bytes("POST", "/speech", Api.object("message", content)), bytes -> {
            if (!foreground) return;
            try {
                stopSpeech();
                if (!focus()) { error("当前无法取得音频播放权限，请稍后重试。"); return; }
                File file = new File(getCacheDir(), "speech.wav");
                try (FileOutputStream output = new FileOutputStream(file)) { output.write(bytes); }
                speechPlayer = new MediaPlayer();
                speechPlayer.setDataSource(file.getAbsolutePath());
                speechPlayer.setOnCompletionListener(player -> stopSpeech());
                speechPlayer.setOnErrorListener((player, what, extra) -> { stopSpeech(); error("音频播放失败。"); return true; });
                speechPlayer.prepare(); speechPlayer.start();
                animateMouth(bytes);
            } catch (Exception e) { stopSpeech(); error("音频播放失败，请重试。"); }
        });
    }
    private void stopSpeech() {
        if (mouthAnimation != null) main.removeCallbacks(mouthAnimation);
        if (speechPlayer != null) { speechPlayer.release(); speechPlayer = null; }
        if (scene != null) scene.mouth(0);
        if (avatarVideo != null) { avatarVideo.stopPlayback(); avatarVideo.setVisibility(View.GONE); if (scene != null) scene.setVisibility(View.VISIBLE); }
        if (voice == null && audioFocus != null) { audioManager.abandonAudioFocusRequest(audioFocus); audioFocus = null; }
    }
    private void playAvatar(String content) {
        if (!loginRequired()) return;
        playbackText = content;
        navigate("avatar-playback");
        startAvatarPlayback(content);
    }
    private void startAvatarPlayback(String content) {
        if (content.isEmpty()) return;
        if (avatarVideo == null) { speak(content); return; }
        if (videoBusy) { toast("数字人视频正在生成，请稍候"); return; }
        stopSpeech(); videoBusy = true;
        toast("正在生成完整数字人视频，请保持页面打开");
        int current = generation; long identity = api.identity();
        api.async(() -> api.video(content, new File(getCacheDir(), "avatar-" + java.util.UUID.randomUUID() + ".mp4")), (file, problem) -> {
            videoBusy = false;
            if (destroyed || !foreground || current != generation || identity != api.identity()) { if (file != null) file.delete(); return; }
            if (problem != null) { error(problem); return; }
            if (!focus()) { file.delete(); error("当前音频正被其他应用使用。"); return; }
            if (scene != null) scene.setVisibility(View.GONE);
            avatarVideo.setVisibility(View.VISIBLE);
            avatarVideo.setVideoPath(file.getAbsolutePath());
            avatarVideo.start();
            scroll.smoothScrollTo(0, 0);
        });
    }
    private void animateMouth(byte[] wav) {
        if (wav.length < 44) return;
        java.nio.ByteBuffer data = java.nio.ByteBuffer.wrap(wav).order(java.nio.ByteOrder.LITTLE_ENDIAN);
        int rate = data.getInt(24), offset = 12, start = -1, length = 0;
        while (offset + 8 <= wav.length) {
            int count = data.getInt(offset + 4);
            if (count < 0 || count > wav.length - offset - 8) return;
            if (wav[offset] == 'd' && wav[offset + 1] == 'a' && wav[offset + 2] == 't' && wav[offset + 3] == 'a') { start = offset + 8; length = count; break; }
            offset += 8 + count + (count % 2);
        }
        if (start < 0 || rate <= 0) return;
        int samples = Math.max(1, rate * 40 / 1000), frames = (length / 2 + samples - 1) / samples;
        float[] levels = new float[frames];
        for (int frame = 0; frame < frames; frame++) {
            double energy = 0; int count = 0;
            for (int i = frame * samples * 2; i + 1 < Math.min(length, (frame + 1) * samples * 2); i += 2) {
                short sample = data.getShort(start + i); energy += (double) sample * sample; count++;
            }
            levels[frame] = (float) Math.min(1, Math.sqrt(energy / Math.max(1, count)) / 8000);
        }
        mouthAnimation = new Runnable() {
            @Override public void run() {
                if (speechPlayer == null || scene == null || !foreground) return;
                int position = speechPlayer.getCurrentPosition() / 40;
                scene.mouth(position < levels.length ? levels[position] : 0);
                main.postDelayed(this, 40);
            }
        }; main.post(mouthAnimation);
    }
    private void restoreAudio() {
        audioManager.setMode(AudioManager.MODE_NORMAL);
        audioManager.setSpeakerphoneOn(false);
        if (audioFocus != null) { audioManager.abandonAudioFocusRequest(audioFocus); audioFocus = null; }
    }
    private void call() {
        if (api.token().isEmpty()) { ui.button(body, "登录后拨打", () -> navigate("login")); return; }
        FrameLayout callStage = new FrameLayout(this);
        callStage.setBackground(ui.background(0xff25285e, 16));
        callStage.setClipToOutline(true);
        scene = new SceneView(this, api, "avatar.html", Api.object("avatar", currentAvatar()), false, null);
        scene.setBackgroundColor(0xff25285e);
        callStage.addView(scene, new FrameLayout.LayoutParams(-1, -1));
        TextView name = ui.text(avatarLabel(), 13, Color.WHITE);
        name.setPadding(ui.dp(13), ui.dp(4), ui.dp(13), ui.dp(4));
        name.setBackground(ui.background(0x990e1a24, 15));
        FrameLayout.LayoutParams namePosition = new FrameLayout.LayoutParams(-2, -2, Gravity.TOP | Gravity.CENTER_HORIZONTAL);
        namePosition.topMargin = ui.dp(11);
        callStage.addView(name, namePosition);
        body.addView(callStage, new LinearLayout.LayoutParams(-1, ui.dp(335)));
        TextView phase = ui.text(voiceSyncPending ? "正在同步通话记录…" : "点击拨打开始通话", 15, Ui.PURPLE);
        phase.setGravity(Gravity.CENTER); body.addView(phase); ui.space(body, 6);
        LinearLayout controls = ui.row();
        Button mute = ui.button("关闭麦克风", () -> { });
        mute.setOnClickListener(v -> {
            if (voice == null || !voice.isReady()) return;
            voice.mute(); mute.setText(voice.isMuted() ? "打开麦克风" : "关闭麦克风");
        });
        Button interrupt = ui.button("打断回答", () -> { if (voice != null) voice.interrupt(); });
        Button hangup = ui.button("挂断", () -> { if (voice != null) voice.close(""); });
        hangup.setTextColor(0xffa64b5a);
        hangup.setBackground(ui.pressable(ui.background(0xfffae5ed, 9), 9));
        ui.pair(controls, mute);
        ui.pair(controls, interrupt); ui.pair(controls, hangup);
        controls.setVisibility(View.GONE); body.addView(controls);
        Button dial = ui.primary("拨打语音通话", () -> { }); body.addView(dial);
        dial.setEnabled(!voiceSyncPending);
        ui.space(body, 11);
        LinearLayout captions = ui.card(body);
        captions.addView(ui.section("实时字幕"));
        TextView hearing = ui.text("", 14, Ui.MUTED);
        captions.addView(hearing);
        transcript.clear();
        int current = generation;
        dial.setOnClickListener(v -> {
            if (voice != null || voiceSyncPending) return;
            microphone(() -> {
                if (!focus()) { error("音频正被其他应用使用，请稍后重试。"); return; }
                audioManager.setMode(AudioManager.MODE_IN_COMMUNICATION);
                audioManager.setSpeakerphoneOn(true);
                voiceSyncPending = true;
                dial.setVisibility(View.GONE); controls.setVisibility(View.VISIBLE);
                mute.setEnabled(false); interrupt.setEnabled(false);
                long account = api.identity();
                voice = new VoiceSession(api, new VoiceSession.Listener() {
                    @Override public void state(String text) {
                        if (current != generation) return;
                        phase.setText(text);
                        boolean ready = voice != null && voice.isReady();
                        mute.setEnabled(ready); interrupt.setEnabled(ready);
                    }
                    @Override public void transcript(String role, int turn, String text) {
                        if (current != generation) return;
                        if (role.equals("hearing")) { hearing.setText(text); return; }
                        hearing.setText("");
                        String id = role + turn;
                        TextView label = transcript.get(id);
                        if (label == null) { label = ui.text("", 16, Ui.INK); transcript.put(id, label); captions.addView(label); }
                        label.setText((role.equals("user") ? "我\n" : "数字导游 · AI生成\n") + text);
                    }
                    @Override public void mouth(float level) { if (current == generation && scene != null) scene.mouth(level); }
                    @Override public void ended(String error) {
                        if (current == generation) {
                            phase.setText(error.isEmpty() ? "通话已结束，正在同步记录…" : error);
                            controls.setVisibility(View.GONE); dial.setVisibility(View.VISIBLE); dial.setEnabled(false);
                        }
                        voice = null; restoreAudio();
                    }
                    @Override public void synced(String error) {
                        voiceSyncPending = false;
                        if (destroyed || account != api.identity()) return;
                        if (page.equals("guide")) refreshChat();
                        if (page.equals("call")) {
                            if (generation != current) { render(); return; }
                            dial.setEnabled(true);
                            if (error != null) phase.setText("通话结束 · 同步失败，可在个人中心查看讲解记录");
                            else if (phase.getText().toString().contains("正在同步")) phase.setText("通话已结束");
                        }
                    }
                });
                voice.start();
            });
        });
    }

    private void map() {
        boolean full = page.equals("map-full");
        if (!full) {
            LinearLayout heading = ui.row();
            LinearLayout labels = ui.column(); labels.addView(ui.title("景区地图"));
            labels.addView(ui.text("看地图 · 识景点 · 选路线", 13, Ui.MUTED));
            heading.addView(labels, new LinearLayout.LayoutParams(0, -2, 1));
            heading.addView(ui.button("游览路线", () -> navigate("routes")));
            body.addView(heading); ui.space(body, 8);
        }
        LinearLayout card = ui.column();
        card.setBackground(ui.background(Color.WHITE, full ? 0 : 14)); card.setClipToOutline(!full);
        body.addView(card);
        LinearLayout labels = ui.column();
        labels.setPadding(ui.dp(14), ui.dp(9), ui.dp(14), ui.dp(5));
        labels.addView(ui.section(site().optString("name", "景区导览")));
        labels.addView(ui.text(spots().length() + " 处景点 · 点击标点查看图文介绍", 13, Ui.MUTED));
        card.addView(labels);
        LinearLayout modes = ui.row(); modes.setPadding(ui.dp(12), 0, ui.dp(12), ui.dp(8));
        geoMapButton = ui.button("真实地图", () -> changeMapMode(true));
        guideMapButton = ui.button("景区导览图", () -> changeMapMode(false));
        modes.addView(geoMapButton);
        LinearLayout.LayoutParams next = new LinearLayout.LayoutParams(-2, -2);
        next.setMarginStart(ui.dp(6)); modes.addView(guideMapButton, next);
        card.addView(modes); updateMapModes();
        JSONArray entries = spots();
        JSONObject flowModel = boot.optJSONObject("flow_model");
        int opening = flowModel == null ? 0 : (int) Math.round(flowModel.optDouble("open", 7) * 60);
        int closing = flowModel == null ? 0 : (int) Math.round(flowModel.optDouble("close", 19) * 60);
        Map<String, CrowdReading> readings = Collections.emptyMap();
        if (flowModel != null) {
            int minute = mapMinute < 0 ? currentMinute() : mapMinute;
            mapMinute = Math.max(opening, Math.min(closing, minute));
            readings = crowdReadings(flowModel, entries, mapMinute);
        }
        JSONObject mapData = Api.object("site", site(), "spots", entries, "center", boot.opt("center"),
                "flow_levels", markerLevels(readings), "geographic", geographicMap);
        SceneView mapView = new SceneView(this, api, "map.html", mapData, offline, id -> { spotId = id; navigate("spot"); });
        scene = mapView;
        FrameLayout mapFrame = new FrameLayout(this);
        int screenHeight = getResources().getDisplayMetrics().heightPixels;
        int height = full ? Math.max(ui.dp(400), screenHeight - ui.dp(155)) : Math.max(ui.dp(315), (int) (screenHeight * .52f));
        card.addView(mapFrame, new LinearLayout.LayoutParams(-1, height));
        mapFrame.addView(scene, new FrameLayout.LayoutParams(-1, -1));
        mapControl(mapFrame, full ? "map-exit-fullscreen.png" : "map-fullscreen.png", full ? "退出全屏" : "全屏显示地图",
                Gravity.TOP | Gravity.END, 12, () -> navigate(full ? "map" : "map-full"));
        mapControl(mapFrame, "map-reset.png", "回到景区", Gravity.TOP | Gravity.END, 64, () -> scene.evaluateJavascript("window.resetMap()", null));
        mapControl(mapFrame, "map-locate.png", "我的位置", Gravity.BOTTOM | Gravity.END, 12, this::locate);
        scene.setOnTouchListener((view, event) -> {
            view.getParent().requestDisallowInterceptTouchEvent(event.getAction() != MotionEvent.ACTION_UP && event.getAction() != MotionEvent.ACTION_CANCEL);
            return false;
        });
        if (!selectedRoute.isEmpty()) applyRoute(scene, selectedRoute);
        if (!mapFocusId.isEmpty()) {
            scene.afterRender += ";window.focusSpot(" + JSONObject.quote(mapFocusId) + ")";
            mapFocusId = "";
        }
        if (full) return;
        ui.space(body, 12);
        Map<String, CrowdLabel> labelsBySpot = new LinkedHashMap<>();
        if (flowModel != null) {
            flow(opening, closing, minute -> {
                Map<String, CrowdReading> updated = crowdReadings(flowModel, entries, minute);
                labelsBySpot.forEach((id, label) -> showCrowdReading(label, updated.get(id)));
                JSONObject levels = markerLevels(updated);
                put(mapData, "flow_levels", levels);
                mapView.evaluateJavascript("window.flow?.(" + levels + ")", null);
            });
        }
        mapGallery(entries, readings, labelsBySpot);
    }
    private void mapGallery(JSONArray entries, Map<String, CrowdReading> readings, Map<String, CrowdLabel> labelsBySpot) {
        LinearLayout heading = ui.row();
        heading.addView(ui.section("景点图册"), new LinearLayout.LayoutParams(0, -2, 1));
        if (!readings.isEmpty()) heading.addView(ui.text("拥挤程度", 12, Ui.MUTED));
        body.addView(heading);
        EditText search = ui.field(body, "搜索景点", false, 1);
        LinearLayout list = ui.column();
        body.addView(list);
        for (int i = 0; i < entries.length(); i++) list.addView(galleryCard(item(entries, i), readings, labelsBySpot));

        search.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) { }
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {
                String text = s.toString().trim();
                for (int i = 0; i < entries.length(); i++) {
                    JSONObject spot = item(entries, i);
                    boolean matches = spot.optString("name").contains(text) || spot.optString("desc").contains(text);
                    list.getChildAt(i).setVisibility(matches ? View.VISIBLE : View.GONE);
                }
            }
            @Override public void afterTextChanged(Editable editable) { }
        });
    }
    private View galleryCard(JSONObject spot, Map<String, CrowdReading> readings, Map<String, CrowdLabel> labelsBySpot) {
        String name = spot.optString("name");
        JSONObject rating = spot.optJSONObject("rating");
        double average = rating == null ? Double.NaN : rating.optDouble("avg");
        boolean rated = rating != null && rating.optInt("count") > 0 && average >= 1 && average <= 5;
        String score = rated ? String.format(Locale.ROOT, "★%.1f", average) : "暂无评分";

        LinearLayout card = ui.row();
        LinearLayout.LayoutParams cardSize = new LinearLayout.LayoutParams(-1, -2);
        cardSize.bottomMargin = ui.dp(8);
        card.setLayoutParams(cardSize);
        card.setMinimumHeight(ui.dp(53));
        card.setPadding(ui.dp(13), ui.dp(7), ui.dp(13), ui.dp(7));
        card.setBackground(ui.pressable(ui.surface(Color.WHITE, 10, Ui.BORDER), 10));

        TextView caption = ui.text("", 16, Ui.INK);
        caption.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        SpannableString label = new SpannableString(name + "  " + score);
        int scoreStart = name.length() + 2;
        label.setSpan(new android.text.style.StyleSpan(Typeface.BOLD), 0, name.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        label.setSpan(new android.text.style.RelativeSizeSpan(.75f), scoreStart, label.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        label.setSpan(new android.text.style.ForegroundColorSpan(rated ? 0xff9b6715 : 0xff7d8a78),
                scoreStart, label.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        caption.setText(label);
        card.addView(caption, new LinearLayout.LayoutParams(0, -2, 1));

        String id = spot.optString("id");
        String description = name + "，" + (rated ? score.substring(1) + "分" : score);
        card.setContentDescription(description);
        CrowdReading reading = readings.get(id);
        if (reading != null) {
            TextView percent = ui.text("", 14, Ui.INK);
            percent.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
            percent.setGravity(Gravity.END | Gravity.CENTER_VERTICAL);
            percent.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
            LinearLayout.LayoutParams percentSize = new LinearLayout.LayoutParams(-2, -2);
            percentSize.setMarginStart(ui.dp(10));
            card.addView(percent, percentSize);
            CrowdLabel labelView = new CrowdLabel(card, percent, description);
            labelsBySpot.put(id, labelView);
            showCrowdReading(labelView, reading);
        }
        card.setFocusable(true);
        card.setOnClickListener(view -> { spotId = id; navigate("spot"); });
        return card;
    }
    private void mapControl(FrameLayout map, String asset, String label, int gravity, int end, Runnable action) {
        FrameLayout.LayoutParams params = new FrameLayout.LayoutParams(ui.dp(44), ui.dp(44), gravity);
        params.setMarginEnd(ui.dp(end)); params.topMargin = ui.dp(12); params.bottomMargin = ui.dp(12);
        View control = ui.icon(asset, label, 23, Color.WHITE, 10, action);
        control.setElevation(ui.dp(2)); map.addView(control, params);
    }
    private void updateMapModes() {
        for (Button button : new Button[]{geoMapButton, guideMapButton}) {
            boolean selected = (button == geoMapButton) == geographicMap;
            button.setSelected(selected);
            button.setTextColor(selected ? Color.WHITE : 0xff78618f);
            button.setBackground(ui.pressable(ui.background(selected ? 0xff7b5bc7 : 0xfff1ecfa, 8), 8));
        }
    }
    private void changeMapMode(boolean geographic) {
        geographicMap = geographic;
        updateMapModes();
        if (scene != null) scene.evaluateJavascript("window.mode(" + geographic + ")", null);
    }
    private void applyRoute(SceneView map, String routeId) {
        // Route is delivered after local scene initialization without changing its resource handler.
        JSONArray names = new JSONArray();
        for (int i = 0; i < routes().length(); i++) {
            JSONObject route = item(routes(), i);
            if (route.optString("id").equals(routeId)) {
                JSONArray stops = array(route, "stops");
                for (int j = 0; j < stops.length(); j++) names.put(item(stops, j).optString("spot"));
            }
        }
        map.afterRender = "window.route(" + names + ")";
    }
    private static int currentMinute() {
        Calendar time = Calendar.getInstance();
        return time.get(Calendar.HOUR_OF_DAY) * 60 + time.get(Calendar.MINUTE);
    }
    private static Map<String, CrowdReading> crowdReadings(JSONObject model, JSONArray entries, int minute) {
        double hour = minute / 60.0;
        double base = model.optDouble("base", .1);
        double ramp = Math.max(.01, model.optDouble("ramp", 1));
        double medium = model.optDouble("lv1", .5), high = model.optDouble("lv2", .8);
        Map<String, Double> peaksBySpot = new HashMap<>();
        JSONArray peaks = array(model, "peaks");
        for (int i = 0; i < peaks.length(); i++) {
            JSONObject peak = item(peaks, i);
            double distance = Math.max(0, Math.max(peak.optDouble("from") - hour, hour - peak.optDouble("to")));
            double value = base + (peak.optDouble("peak", base) - base) * Math.max(0, 1 - distance / ramp);
            peaksBySpot.merge(peak.optString("name"), value, Math::max);
        }

        Map<String, CrowdReading> result = new LinkedHashMap<>();
        for (int i = 0; i < entries.length(); i++) {
            JSONObject spot = item(entries, i);
            double value = Math.max(base, peaksBySpot.getOrDefault(spot.optString("name"), base));
            int level = value >= high ? 2 : value >= medium ? 1 : 0;
            result.put(spot.optString("id"), new CrowdReading((int) Math.round(value * 100), level));
        }
        return result;
    }
    private static JSONObject markerLevels(Map<String, CrowdReading> readings) {
        JSONObject levels = new JSONObject();
        readings.forEach((id, reading) -> put(levels, id, reading.level()));
        return levels;
    }
    private static void showCrowdReading(CrowdLabel label, CrowdReading reading) {
        String percent = reading.percent() + "%";
        label.percent().setText(percent);
        label.percent().setTextColor(switch (reading.level()) {
            case 2 -> 0xffc0392b;
            case 1 -> 0xff9b6715;
            default -> 0xff2f7d4f;
        });
        label.row().setContentDescription(label.description() + "，拥挤程度 " + percent);
    }
    private void flow(int opening, int closing, Consumer<Integer> onTimeChanged) {
        LinearLayout card = ui.card(body);
        card.addView(ui.title("景点压力统计"));

        SeekBar slider = new SeekBar(this);
        slider.setContentDescription("推演时间");
        slider.setMax(Math.max(0, closing - opening));
        slider.setProgress(mapMinute - opening);

        LinearLayout time = ui.row();
        TextView clock = ui.text(String.format(Locale.CHINA, "%02d:%02d", mapMinute / 60, mapMinute % 60), 18, Ui.PURPLE);
        time.addView(clock);
        View reset = ui.icon("guide/history.png", "定位到当前时间", 18, Color.TRANSPARENT, 8,
                () -> slider.setProgress(Math.max(0, Math.min(slider.getMax(), currentMinute() - opening))));
        reset.setTooltipText("定位到当前时间");
        time.addView(reset, new LinearLayout.LayoutParams(ui.dp(44), ui.dp(44)));
        card.addView(time);
        card.addView(slider);

        slider.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override public void onProgressChanged(SeekBar seek, int progress, boolean user) {
                mapMinute = opening + progress;
                clock.setText(String.format(Locale.CHINA, "%02d:%02d", mapMinute / 60, mapMinute % 60));
                onTimeChanged.accept(mapMinute);
            }
            @Override public void onStartTrackingTouch(SeekBar seek) { }
            @Override public void onStopTrackingTouch(SeekBar seek) { }
        });
    }
    private void locate() {
        locate(location -> {
            if (scene != null && (page.equals("map") || page.equals("map-full"))) {
                geographicMap = true;
                updateMapModes();
                scene.evaluateJavascript("window.locate(" + location.getLatitude() + "," + location.getLongitude() + ")", null);
            }
        });
    }
    @SuppressWarnings("MissingPermission")
    private void locate(Consumer<Location> action) {
        if (checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            pendingLocation = action;
            requestPermissions(new String[]{Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION}, 202);
            return;
        }
        LocationManager manager = (LocationManager) getSystemService(LOCATION_SERVICE);
        if (locationListener != null) manager.removeUpdates(locationListener);
        int current = generation;
        locationListener = new LocationListener() {
            @Override public void onLocationChanged(Location location) {
                manager.removeUpdates(this);
                locationListener = null;
                if (current == generation) action.accept(location);
            }
            @Override public void onProviderEnabled(String provider) { }
            @Override public void onProviderDisabled(String provider) { }
            @Override public void onStatusChanged(String provider, int status, Bundle extras) { }
        };
        try {
            String provider = manager.isProviderEnabled(LocationManager.NETWORK_PROVIDER) ? LocationManager.NETWORK_PROVIDER : LocationManager.GPS_PROVIDER;
            if (!manager.isProviderEnabled(provider)) { error("请在手机设置中开启定位服务。"); locationListener = null; return; }
            manager.requestLocationUpdates(provider, 1000, 1, locationListener);
            toast("正在获取当前位置…");
            LocationListener request = locationListener;
            main.postDelayed(() -> {
                if (locationListener == request) { manager.removeUpdates(request); locationListener = null; if (!destroyed) toast("定位超时，请到室外重试"); }
            }, 20000);
        } catch (Exception e) { locationListener = null; error("当前无法取得位置，请检查系统定位设置。"); }
    }
    private void spot() {
        JSONObject selected = null;
        for (int i = 0; i < spots().length(); i++) if (item(spots(), i).optString("id").equals(spotId)) selected = item(spots(), i);
        if (selected == null) { body.addView(ui.text("该景点已更新，请返回地图重新选择。", 16, Ui.MUTED)); return; }
        JSONObject current = selected;
        LinearLayout card = ui.card(body);
        card.addView(ui.title(current.optString("name")));
        JSONArray images = array(current, "images");
        for (int i = 0; i < images.length(); i++) image(card, images.optString(i), 240);
        card.addView(ui.text(current.optString("desc"), 16, Ui.INK));
        LinearLayout actions = ui.row();
        ui.pair(actions, ui.button("问问导游", () -> { draft = "请介绍" + current.optString("name"); navigate("guide"); }));
        ui.pair(actions, ui.button("查看评价", () -> { reviewSpot = current.optString("name"); reviewPage = 1; navigate("reviews"); }));
        card.addView(actions);
        ui.button(card, "外部地图导航", () -> {
            JSONObject geo = current.optJSONObject("geo");
            if (geo == null) { error("该景点尚未录入地理坐标。"); return; }
            String target = "androidamap://viewMap?sourceApplication=AI数字导游&poiname=" + query(current.optString("name"))
                    + "&lat=" + geo.optDouble("latitude") + "&lon=" + geo.optDouble("longitude") + "&dev=0";
            try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(target))); }
            catch (ActivityNotFoundException e) {
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse("https://uri.amap.com/marker?position=" + geo.optDouble("longitude")
                        + "," + geo.optDouble("latitude") + "&name=" + query(current.optString("name")) + "&coordinate=gaode&callnative=0")));
            }
        });
    }
    private void image(LinearLayout parent, String path, int height) {
        ImageView image = new ImageView(this);
        image.setScaleType(ImageView.ScaleType.CENTER_CROP);
        image.setContentDescription("景区图片");
        parent.addView(image, new LinearLayout.LayoutParams(-1, ui.dp(height)));
        boolean local = offline;
        load(() -> readScenicImage(path, local), image::setImageBitmap);
    }
    private Bitmap readScenicImage(String path, boolean local) throws IOException {
        byte[] bytes;
        if (local || path.startsWith("/assets/")) {
            try (InputStream stream = getAssets().open(path.replaceFirst("^/assets/", ""))) {
                bytes = readBytes(stream, 8 * 1024 * 1024);
            }
        } else {
            String url = api.media(path);
            if (url.isEmpty()) throw new IOException("图片地址不可用。");
            try (Response response = api.http.newCall(new Request.Builder().url(url).build()).execute()) {
                if (!response.isSuccessful() || response.body() == null) throw new IOException("图片暂不可用。");
                bytes = readBytes(response.body().byteStream(), 8 * 1024 * 1024);
            }
        }
        BitmapFactory.Options bounds = new BitmapFactory.Options();
        bounds.inJustDecodeBounds = true;
        BitmapFactory.decodeByteArray(bytes, 0, bytes.length, bounds);
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inSampleSize = Math.max(1, Math.max(bounds.outWidth, bounds.outHeight) / 1200);
        return BitmapFactory.decodeByteArray(bytes, 0, bytes.length, options);
    }
    private void routeList() {
        body.addView(ui.title("选择你的游览方式"));
        if (routes().length() == 0) { body.addView(ui.text("当前景区尚未发布游览路线", 14, Ui.MUTED)); return; }
        ui.space(body, 10);
        for (int i = 0; i < routes().length(); i++) {
            JSONObject route = item(routes(), i);
            LinearLayout card = ui.card(body);
            card.addView(ui.section(route.optString("name")));
            card.addView(pill("约 " + route.opt("hours") + " 小时 · " + array(route, "stops").length() + " 站"), new LinearLayout.LayoutParams(-2, -2));
            card.addView(ui.text(route.optString("intro"), 14, Ui.INK));
            ui.menuItem(card, "查看站点与规划", () -> {
                routePlan = null;
                routeDetailId = route.optString("id");
                navigate("route-detail");
            });
        }
    }
    private void routeDetail() {
        JSONObject route = null;
        for (int i = 0; i < routes().length(); i++) {
            JSONObject candidate = item(routes(), i);
            if (routeDetailId.equals(candidate.optString("id"))) { route = candidate; break; }
        }
        if (route == null) { body.addView(ui.text("这条路线已更新，请重新选择。", 15, Ui.MUTED)); return; }
        String id = route.optString("id");
        LinearLayout overview = ui.card(body);
        overview.addView(ui.title(route.optString("name")));
        overview.addView(ui.text(route.optString("headline"), 14, Ui.PURPLE));
        overview.addView(ui.text("约 " + route.opt("hours") + " 小时 · " + route.optString("target"), 14, Ui.INK));
        overview.addView(ui.text(route.optString("advice"), 14, Ui.MUTED));
        LinearLayout actions = ui.row();
        ui.pair(actions, ui.button("在地图看路线", () -> openRouteMap(id, "")));
        ui.pair(actions, ui.primary("设为默认路线", () -> {
                if (!loginRequired()) return;
                load(() -> {
                    JSONObject settings = api.json("GET", "/preferences", null).getJSONObject("settings");
                    settings.put("route", id);
                    return api.json("PUT", "/preferences", settings);
                }, result -> { prefs = result; toast("默认路线已保存"); });
        }));
        overview.addView(actions);

        LinearLayout planning = ui.card(body);
        planning.addView(ui.section("从当前位置出发"));
        List<String> origins = new ArrayList<>(); origins.add("我的实时位置");
        for (int i = 0; i < spots().length(); i++) origins.add(item(spots(), i).optString("name"));
        LinearLayout result = ui.column();
        int selectedOrigin = routePlan == null ? 0 : origins.indexOf(routePlan.optString("current"));
        Spinner origin = ui.spinner(planning, "当前位置", origins, selectedOrigin, index -> {
            if (routePlan != null && !origins.get(index).equals(routePlan.optString("current"))) {
                routePlan = null;
                result.removeAllViews();
            }
        });
        origin.setContentDescription("路线规划出发点");
        Button start = ui.primary("查看下一站", () -> { });
        planning.addView(start); planning.addView(result);
        if (routePlan != null) showRoutePlan(start, result, origin, origins, id, routePlan);
        start.setOnClickListener(v -> {
            if (offline) { error("连接景区服务后即可规划下一站，下方可查看游览顺序。"); return; }
            String current = origins.get(origin.getSelectedItemPosition());
            if (origin.getSelectedItemPosition() != 0) { requestRoutePlan(start, result, origin, origins, id, current, null); return; }
            new AlertDialog.Builder(this).setMessage("将当前位置发送给景区服务来计算下一站。也可以手动选择景点。")
                    .setNegativeButton("取消", null).setPositiveButton("定位", (dialog, which) -> locate(location ->
                            requestRoutePlan(start, result, origin, origins, id, current, Api.object("latitude", location.getLatitude(),
                                    "longitude", location.getLongitude(), "accuracy", location.getAccuracy())))).show();
        });

        LinearLayout itinerary = ui.card(body);
        itinerary.addView(ui.section("游览顺序"));
        JSONArray stops = array(route, "stops");
        for (int i = 0; i < stops.length(); i++) {
            JSONObject stop = item(stops, i);
            String name = stop.optString("spot");
            ui.menuItem(itinerary, (i + 1) + ". " + stop.optString("as", name), () -> focusRouteSpot(id, name));
            itinerary.addView(ui.text(stop.optString("tip"), 14, Ui.MUTED));
        }
    }
    private void requestRoutePlan(Button start, LinearLayout panel, Spinner origin, List<String> origins, String id, String current, JSONObject location) {
        JSONObject payload = Api.object("route", id, "current", current, "location", location == null ? JSONObject.NULL : location);
        submit(start, () -> api.json("POST", "/mobile/route-plan", payload), result -> {
            if (!current.equals(origin.getSelectedItem())) return;
            routePlan = result;
            showRoutePlan(start, panel, origin, origins, id, result);
        });
    }
    private void showRoutePlan(Button start, LinearLayout panel, Spinner origin, List<String> origins, String id, JSONObject result) {
        panel.removeAllViews();
        String next = result.optString("next");
        ui.space(panel, 8);
        if (!next.isEmpty()) {
            panel.addView(ui.section("下一站 · " + next));
            panel.addView(pill("直线约 " + result.optInt("metres") + " 米"), new LinearLayout.LayoutParams(-2, -2));
            panel.addView(ui.text(result.optString("description"), 14, Ui.INK));
            LinearLayout actions = ui.row();
            ui.pair(actions, ui.button("地图查看", () -> focusRouteSpot(id, next)));
            if (origins.contains(next)) ui.pair(actions, ui.button("已到达此站", () -> {
                origin.setSelection(origins.indexOf(next));
                requestRoutePlan(start, panel, origin, origins, id, next, null);
            }));
            panel.addView(actions);
        }
        panel.addView(ui.text(result.optString("message"), 14, Ui.MUTED));
        JSONArray stops = array(result, "stops");
        if (stops.length() > 0) panel.addView(ui.text("后续顺序 · " + TextUtils.join(" → ", jsonStrings(stops)), 14, Ui.INK));
    }
    private static List<String> jsonStrings(JSONArray rows) {
        List<String> values = new ArrayList<>();
        for (int i = 0; i < rows.length(); i++) values.add(rows.optString(i));
        return values;
    }
    private void focusRouteSpot(String route, String name) {
        JSONObject spot = matching(spots(), "name", name);
        if (!name.equals(spot.optString("name")) || (spot.isNull("px") && spot.isNull("geo"))) { error("该站点暂无地图位置。"); return; }
        if (spot.isNull("px")) geographicMap = true;
        if (spot.isNull("geo")) geographicMap = false;
        openRouteMap(route, spot.optString("id"));
    }
    private void openRouteMap(String route, String spot) {
        selectedRoute = route;
        mapFocusId = spot;
        routeMap = true;
        navigate("map");
    }
    private void reviews() {
        LinearLayout heading = ui.row();
        heading.addView(ui.title("游客评论"), new LinearLayout.LayoutParams(0, -2, 1));
        heading.addView(ui.link("写评价", this::showReviewKeyboard));
        body.addView(heading);
        body.addView(ui.text("分享游览体验，昵称已作隐藏处理", 13, Ui.MUTED));
        ui.space(body, 10);
        List<String> names = new ArrayList<>(); names.add("景区整体评价");
        int selected = 0;
        for (int i = 0; i < spots().length(); i++) {
            String name = item(spots(), i).optString("name"); names.add(name);
            if (reviewSpot.equals(name)) selected = i + 1;
        }
        if (selected == 0) reviewSpot = "";
        Spinner target = ui.spinner(body, "", names, selected, index -> { reviewSpot = index == 0 ? "" : names.get(index); reviewPage = 1; render(); });
        target.setContentDescription("评价对象");
        LinearLayout reviewList = ui.column(); body.addView(reviewList);
        String spot = reviewSpot;
        int pageNumber = reviewPage;
        load(() -> api.json("GET", "/reviews?spot=" + query(spot) + "&page=" + pageNumber, null), result -> {
            int total = result.optInt("total");
            LinearLayout summary = ui.row();
            summary.addView(ui.text("共 " + total + " 条评价", 14, Ui.INK), new LinearLayout.LayoutParams(0, -2, 1));
            summary.addView(pill(total == 0 ? "暂无评分" : "均分 " + result.optDouble("average") + " / 5"));
            reviewList.addView(summary); ui.space(reviewList, 9);
            JSONArray items = array(result, "items");
            if (items.length() == 0) {
                TextView empty = ui.text("还没有评论，来分享第一条吧", 14, Ui.MUTED);
                empty.setGravity(Gravity.CENTER); empty.setPadding(0, ui.dp(24), 0, ui.dp(24));
                reviewList.addView(empty);
            }
            for (int i = 0; i < items.length(); i++) addReviewCard(reviewList, item(items, i));
            paginate(reviewList, pageNumber, result.optInt("total"), next -> { reviewPage = next; render(); });
        });
        reviewComposer = new ReviewComposer(this, body, this::chooseReviewPhoto, this::recordReview,
                () -> publishReview(spot), this::removeReviewPhoto);
        reviewComposer.input.setText(reviewDraft);
        reviewComposer.rating.setRating(reviewDraftRating);
        updateReviewComposer();
    }
    private void chooseReviewPhoto() {
        if (recording || reviewPosting || reviewPhotoLoading || !loginRequired()) return;
        photoPurpose = "review";
        showPhotoChoice();
    }
    private void removeReviewPhoto() {
        if (reviewPosting || reviewPhotoLoading) return;
        reviewUpload = "";
        reviewPhotoPreview = null;
        reviewPhotoIdentity = -1;
        updateReviewComposer();
    }
    private void recordReview() {
        if (recording) { finishRecording(true); return; }
        if (reviewPosting || reviewPhotoLoading || !loginRequired()) return;
        microphone(() -> { if (reviewComposer != null) record(true); });
    }
    private void publishReview(String spot) {
        ReviewComposer editor = reviewComposer;
        if (editor == null || reviewPosting || reviewPhotoLoading || recording) return;
        String text = editor.input.getText().toString().trim();
        if (editor.rating.getRating() == 0 || text.isEmpty() || !loginRequired()) return;
        String photo = reviewPhotoIdentity == api.identity() ? reviewUpload : "";
        JSONObject payload = Api.object("rating", editor.rating.getRating(), "comment", text, "spot", spot, "upload_id", photo);
        reviewPosting = true;
        updateReviewComposer();
        long identity = api.identity();
        api.async(() -> api.json("POST", "/reviews", payload), (result, problem) -> {
            if (destroyed) return;
            reviewPosting = false;
            updateReviewComposer();
            if (editor != reviewComposer || identity != api.identity()) return;
            if (problem != null) { error(problem); return; }
            if (result.optBoolean("clear")) {
                editor.input.setText("");
                editor.rating.setRating(0);
                removeReviewPhoto();
                getSystemService(android.view.inputmethod.InputMethodManager.class)
                        .hideSoftInputFromWindow(editor.input.getWindowToken(), 0);
                reviewPage = 1;
                render();
            }
            error(result.optString("message", "评价已提交"));
        });
    }
    private void addReviewCard(LinearLayout list, JSONObject review) {
        LinearLayout card = ui.card(list);
        LinearLayout meta = ui.row();
        TextView author = ui.section(review.optString("author"));
        author.setSingleLine();
        author.setEllipsize(TextUtils.TruncateAt.END);
        author.setTextSize(14);
        meta.addView(author, new LinearLayout.LayoutParams(0, -2, 1));
        float score = (float) review.optDouble("rating", 0);
        RatingBar stars = new RatingBar(this, null, android.R.attr.ratingBarStyleSmall);
        stars.setIsIndicator(true);
        stars.setNumStars(5);
        stars.setStepSize(.5f);
        stars.setRating(score);
        stars.setProgressTintList(android.content.res.ColorStateList.valueOf(0xffdc9d45));
        stars.setContentDescription(score + " 分");
        meta.addView(stars);
        card.addView(meta);
        card.addView(ui.text(review.optString("comment"), 15, Ui.INK));
        if (review.optBoolean("has_image")) {
            ImageView photo = new ImageView(this);
            photo.setScaleType(ImageView.ScaleType.CENTER_CROP);
            photo.setBackground(ui.background(Ui.SECONDARY, 8));
            photo.setClipToOutline(true);
            photo.setContentDescription("评价配图");
            card.addView(photo, new LinearLayout.LayoutParams(-1, ui.dp(156)));
            int current = generation;
            String path = "/reviews/" + query(review.optString("id")) + "/image";
            api.async(() -> {
                byte[] bytes = api.bytes("GET", path, null);
                BitmapFactory.Options options = new BitmapFactory.Options();
                options.inSampleSize = 2;
                return BitmapFactory.decodeByteArray(bytes, 0, bytes.length, options);
            }, (bitmap, problem) -> {
                if (destroyed || generation != current) return;
                if (bitmap != null) photo.setImageBitmap(bitmap);
                else photo.setVisibility(View.GONE);
            });
        }

        LinearLayout footer = ui.row();
        String timestamp = review.optString("timestamp").replace('T', ' ');
        TextView date = ui.text(timestamp.substring(0, Math.min(16, timestamp.length())), 11, Ui.MUTED);
        footer.addView(date, new LinearLayout.LayoutParams(0, -2, 1));
        Button like = ui.link("", () -> { });
        Button dislike = ui.link("", () -> { });
        String interaction = "/reviews/" + query(review.optString("id")) + "/interaction";
        for (Button action : new Button[]{like, dislike}) {
            action.setPadding(ui.dp(7), 0, ui.dp(7), 0);
            action.setMinWidth(ui.dp(44));
            action.setMinimumWidth(ui.dp(44));
            action.setTextSize(12);
            action.setCompoundDrawablePadding(ui.dp(5));
            footer.addView(action, new LinearLayout.LayoutParams(-2, ui.dp(44)));
        }
        updateReviewVote(like, review, true);
        updateReviewVote(dislike, review, false);
        View.OnClickListener vote = action -> {
            if (!like.isEnabled() || !dislike.isEnabled() || !loginRequired()) return;
            String direction = action == like ? "up" : "down";
            submit((Button) action, () -> api.json("POST", interaction, Api.object("vote", direction)), saved -> {
                updateReviewVote(like, saved, true);
                updateReviewVote(dislike, saved, false);
            });
        };
        like.setOnClickListener(vote);
        dislike.setOnClickListener(vote);
        card.addView(footer);

        LinearLayout discussion = ui.column();
        discussion.setVisibility(View.GONE);
        LinearLayout replies = ui.column();
        discussion.addView(replies);
        showReviewReplies(replies, array(review, "replies"));
        EditText reply = ui.field(discussion, "回复评论", false, 2);
        reply.setHint("写下回复");
        reply.setFilters(new InputFilter[]{new InputFilter.LengthFilter(500)});
        Button send = ui.primary("发送回复", () -> { });
        send.setOnClickListener(view -> {
            String text = reply.getText().toString().trim();
            if (text.isEmpty()) { reply.setError("请填写回复"); return; }
            if (!loginRequired()) return;
            submit(send, () -> api.json("POST", interaction, Api.object("comment", text)), saved -> {
                reply.setText("");
                showReviewReplies(replies, array(saved, "replies"));
                toast("回复已发送");
            });
        });
        discussion.addView(send);
        card.addView(discussion);
        card.setForeground(ui.pressable(null, 14));
        card.setFocusable(true);
        card.setOnClickListener(view ->
                discussion.setVisibility(discussion.getVisibility() == View.VISIBLE ? View.GONE : View.VISIBLE));
    }
    private void updateReviewVote(Button button, JSONObject review, boolean positive) {
        String direction = positive ? "up" : "down";
        boolean selected = direction.equals(review.optString("my_vote"));
        int art = positive
                ? (selected ? R.drawable.ic_review_heart_filled : R.drawable.ic_review_heart)
                : (selected ? R.drawable.ic_review_broken_heart_filled : R.drawable.ic_review_broken_heart);
        android.graphics.drawable.Drawable icon = getDrawable(art);
        icon.setBounds(0, 0, ui.dp(19), ui.dp(19));
        button.setCompoundDrawablesRelative(icon, null, null, null);
        int votes = review.optInt(direction);
        button.setText(String.valueOf(votes));
        button.setTextColor(selected ? 0xffe4495e : Ui.MUTED);
        button.setSelected(selected);
        button.setContentDescription((selected ? "取消" : "") + (positive ? "赞" : "踩") + "，" + votes + "票");
    }
    private void showReviewReplies(LinearLayout target, JSONArray replies) {
        target.removeAllViews();
        ui.divider(target);
        for (int i = 0; i < replies.length(); i++) {
            JSONObject reply = item(replies, i);
            TextView line = ui.text(reply.optString("author") + "  " + reply.optString("comment"), 14, Ui.MUTED);
            target.addView(line);
        }
        ui.space(target, 8);
    }
    private void paginate(LinearLayout parent, int number, int total, Consumer<Integer> changed) {
        int pages = Math.max(1, (int) Math.ceil(total / 10.0));
        LinearLayout row = ui.row();
        Button previous = ui.button("上一页", () -> changed.accept(number - 1)); previous.setEnabled(number > 1);
        Button next = ui.button("下一页", () -> changed.accept(number + 1)); next.setEnabled(number < pages);
        ui.pair(row, previous);
        TextView text = ui.text(number + " / " + pages, 14, Ui.MUTED); text.setGravity(Gravity.CENTER); ui.pair(row, text);
        ui.pair(row, next); parent.addView(row);
    }
    private void profile() {
        body.addView(ui.title("个人中心"));
        ui.space(body, 9);
        FrameLayout hero = new FrameLayout(this);
        hero.setBackground(ui.background(0xff25285e, 15)); hero.setClipToOutline(true);
        body.addView(hero, new LinearLayout.LayoutParams(-1, -2));
        ImageView art = ui.asset("header.jpg"); art.setScaleType(ImageView.ScaleType.CENTER_CROP);
        hero.addView(art, new FrameLayout.LayoutParams(-1, -1));
        View shade = new View(this);
        shade.setBackground(ui.gradient(GradientDrawable.Orientation.LEFT_RIGHT, 0, 0xd6171c4f, 0x4025285e));
        hero.addView(shade, new FrameLayout.LayoutParams(-1, -1));
        LinearLayout info = ui.column(); info.setGravity(Gravity.CENTER_VERTICAL);
        info.setMinimumHeight(ui.dp(166)); info.setPadding(ui.dp(17), ui.dp(15), ui.dp(17), ui.dp(15));
        hero.addView(info, new FrameLayout.LayoutParams(-1, -2));
        boolean signedIn = !api.token().isEmpty();
        TextView name = ui.title(signedIn ? "正在读取账号…" : "欢迎来到数字导游");
        name.setTextColor(Color.WHITE); info.addView(name);
        info.addView(ui.text("收藏旅途里的故事，发现下一处风景", 13, 0xffe4e7ff));
        if (!signedIn) {
            ui.space(info, 8);
            info.addView(ui.primary("登录 / 注册", () -> navigate("login")));
        } else {
            TextView details = ui.text("", 12, 0xffe4e7ff); info.addView(details);
            LinearLayout totals = ui.row(); info.addView(totals);
            load(() -> api.json("GET", "/me", null), user -> {
                name.setText(user.optString("nickname"));
                details.setText((user.optString("phone") + " " + user.optString("email")).trim());
                details.setVisibility(details.length() == 0 ? View.GONE : View.VISIBLE);
                totals.addView(pill("我的讲解 " + user.optInt("history_count") + "条"));
                LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-2, -2);
                params.setMarginStart(ui.dp(8)); totals.addView(pill("我的反馈 " + user.optInt("feedback_count") + "条"), params);
            });
        }
        ui.space(body, 12);
        LinearLayout menu = ui.card(body);
        menu.addView(ui.section("设置"));
        ui.menuItem(menu, "账号设置", () -> { if (loginRequired()) navigate("account"); });
        ui.menuItem(menu, "数字人设置", () -> navigate("avatar"));
        ui.menuItem(menu, "我的讲解记录", () -> { if (loginRequired()) openRecords("history"); });
        ui.menuItem(menu, "我的反馈", () -> { if (loginRequired()) openRecords("feedback"); });
        ui.menuItem(menu, "游览路线", () -> navigate("routes"));
        ui.menuItem(menu, "默认游览路线", () -> navigate("settings"));
        ui.menuItem(menu, "提交产品建议", () -> { if (loginRequired()) navigate("feedback"); });
        ui.menuItem(menu, "隐私说明", () -> navigate("privacy"));
        ui.menuItem(menu, "服务连接设置", () -> navigate("connection"));
        if (signedIn) {
            LinearLayout workspace = ui.card(body);
            body.removeView(workspace);
            body.addView(workspace, body.indexOfChild(menu));
            workspace.setVisibility(View.GONE);
            load(() -> api.json("GET", "/mobile/capabilities", null), caps -> {
                JSONObject sections = caps.optJSONObject("sections");
                if (sections == null) return;
                if (!sections.optBoolean("volunteer") && !sections.optBoolean("work") && !sections.optBoolean("ops") && !sections.optBoolean("console")) return;
                workspace.setVisibility(View.VISIBLE);
                workspace.addView(ui.section(caps.optString("label") + "工作台"));
                if (sections.optBoolean("volunteer")) ui.menuItem(workspace, "志愿服务 / 调度", () -> navigate("volunteer"));
                if (sections.optBoolean("work")) ui.menuItem(workspace, "工作反馈与对话", () -> navigate("work"));
                if (sections.optBoolean("ops")) ui.menuItem(workspace, "运营数据与AI分析", () -> navigate("operations"));
                if (sections.optBoolean("console")) ui.menuItem(workspace, "后台管理", () -> navigate("console"));
            });
            ui.button(body, "退出登录", () -> new AlertDialog.Builder(this).setMessage("退出当前账号？")
                    .setNegativeButton("取消", null).setPositiveButton("退出", (d, w) -> {
                        long session = api.identity();
                        api.async(() -> api.json("POST", "/auth/logout", null), (result, problem) -> {
                            if (!destroyed && api.identity() == session) clearIdentity();
                        });
                    }).show());
        }
    }
    private TextView pill(String label) {
        TextView view = ui.text(label, 12, 0xff7755be);
        view.setPadding(ui.dp(8), ui.dp(4), ui.dp(8), ui.dp(4));
        view.setBackground(ui.background(0xffeee8fb, 8));
        return view;
    }
    private void clearIdentity() {
        api.setToken(""); chat = new JSONArray(); prefs = null; avatarOptions = new JSONArray();
        reviewDraft = ""; reviewDraftRating = 0; removeReviewPhoto();
        draft = ""; upload = ""; attachmentPreview = null; roles.clearIdentity(); render();
    }
    private void tourPreferences() {
        LinearLayout card = ui.card(body);
        card.addView(ui.section("默认游览路线"));
        List<String> routeIds = new ArrayList<>(List.of("none"));
        List<String> routeNames = new ArrayList<>(List.of("不设置默认路线"));
        JSONArray options = routes();
        for (int i = 0; i < options.length(); i++) {
            JSONObject route = item(options, i);
            routeIds.add(route.optString("id"));
            String name = route.optString("name");
            String title = route.optString("preference_title");
            routeNames.add(title.isEmpty() ? name : title + " · " + name);
        }
        int initial = prefs == null ? 0 : Math.max(0, routeIds.indexOf(prefs.optString("route")));
        TextView guidance = ui.text("", 13, Ui.MUTED);
        Consumer<Integer> showGuidance = index -> {
            String detail = index == 0 ? "提问时，导游会按游览需求推荐路线。"
                    : item(options, index - 1).optString("preference_subtitle");
            guidance.setText(detail);
            guidance.setVisibility(detail.isEmpty() ? View.GONE : View.VISIBLE);
        };
        Spinner route = ui.spinner(card, "", routeNames, initial, showGuidance::accept);
        route.setContentDescription("选择默认游览路线");
        showGuidance.accept(initial);
        card.addView(guidance);
        Button save = ui.primary(api.token().isEmpty() ? "登录后保存偏好" : "保存偏好", () -> { });
        card.addView(save);
        save.setOnClickListener(view -> {
            if (!loginRequired()) return;
            String id = routeIds.get(route.getSelectedItemPosition());
            submit(save, () -> {
                JSONObject latest = api.json("GET", "/preferences", null).getJSONObject("settings");
                latest.put("route", id);
                return api.json("PUT", "/preferences", latest);
            }, saved -> { prefs = saved; toast("默认路线已保存"); });
        });
        ui.menuItem(card, "浏览游览路线", () -> navigate("routes"));
        if (!api.token().isEmpty() && !offline) {
            load(() -> api.json("GET", "/preferences", null), result -> {
                applyGuidePreferences(result);
                if (prefs != null && route.getSelectedItemPosition() == initial) {
                    int saved = Math.max(0, routeIds.indexOf(prefs.optString("route")));
                    route.setSelection(saved);
                    showGuidance.accept(saved);
                }
            });
        }
    }
    private static void put(JSONObject object, String key, Object value) {
        try { object.put(key, value); } catch (JSONException e) { throw new IllegalArgumentException(e); }
    }
    private void account() {
        if (api.token().isEmpty()) { ui.button(body, "登录", () -> navigate("login")); return; }
        load(() -> api.json("GET", "/me", null), user -> {
            LinearLayout card = ui.card(body);
            card.addView(ui.text(user.optString("username") + "\n" + user.optString("phone") + "\n" + user.optString("email"), 15, Ui.MUTED));
            ImageView avatar = new ImageView(this); avatar.setScaleType(ImageView.ScaleType.CENTER_INSIDE);
            card.addView(avatar, new LinearLayout.LayoutParams(-1, ui.dp(110)));
            load(() -> api.json("GET", "/mobile/account/avatar", null), saved -> {
                String image = saved.optString("image");
                if (image.startsWith("data:image/jpeg;base64,")) {
                    byte[] bytes = android.util.Base64.decode(image.substring(image.indexOf(',') + 1), android.util.Base64.DEFAULT);
                    avatar.setImageBitmap(BitmapFactory.decodeByteArray(bytes, 0, bytes.length));
                } else avatar.setImageResource(android.R.drawable.ic_menu_myplaces);
            });
            ui.button(card, "拍照 / 更换头像", () -> { photoPurpose = "account"; showPhotoChoice(); });
            ui.button(card, "恢复默认头像", () -> load(() -> api.json("POST", "/mobile/account/avatar", Api.object("action", "reset")), saved -> render()));
            EditText nickname = ui.field(card, "昵称", false, 1); nickname.setText(user.optString("nickname"));
            nickname.setFilters(new InputFilter[]{new InputFilter.LengthFilter(20)});
            Button save = ui.button("保存昵称", () -> { }); card.addView(save);
            save.setOnClickListener(v -> submit(save, () -> api.json("PUT", "/me", Api.object("nickname", nickname.getText().toString().trim())), result -> toast("昵称已保存")));
            LinearLayout password = ui.card(body); password.addView(ui.title("修改密码"));
            boolean enabled = user.optBoolean("password_login_enabled", true);
            EditText old = ui.field(password, enabled ? "原密码" : "当前账号使用微信登录，可设置登录密码", true, 1);
            if (!enabled) old.setVisibility(View.GONE);
            EditText next = ui.field(password, "新密码", true, 1);
            EditText confirm = ui.field(password, "确认新密码", true, 1);
            Button change = ui.button("保存新密码", () -> { }); password.addView(change);
            change.setOnClickListener(v -> {
                if (!next.getText().toString().equals(confirm.getText().toString())) { error("两次新密码不一致。"); return; }
                JSONObject payload = Api.object("old_password", old.getText().toString(), "new_password", next.getText().toString());
                submit(change, () -> api.json("POST", "/auth/password", payload), result -> {
                    api.setToken(""); chat = new JSONArray(); prefs = null; upload = "";
                    toast(result.optString("message", "密码已修改，请重新登录")); navigate("login");
                });
            });
        });
    }
    private void records() {
        if (api.token().isEmpty()) { ui.button(body, "登录后查看", () -> navigate("login")); return; }
        load(() -> api.json("GET", "/me/records?kind=" + recordKind + "&page=" + recordPage, null), result -> {
            body.addView(ui.text("共 " + result.optInt("total") + " 条", 14, Ui.MUTED));
            JSONArray items = array(result, "items");
            if (items.length() == 0) body.addView(ui.text("暂时没有记录。", 16, Ui.MUTED));
            for (int i = 0; i < items.length(); i++) {
                JSONObject row = item(items, i); LinearLayout card = ui.card(body);
                card.addView(ui.text(row.optString("timestamp") + " · " + row.optString("scenic_name"), 12, Ui.MUTED));
                if (recordKind.equals("history")) {
                    card.addView(ui.text(row.optString("user_message"), 16, Ui.PURPLE));
                    card.addView(ui.text(row.optString("assistant_reply"), 16, Ui.INK));
                } else {
                    card.addView(ui.text(row.optString("category") + " · " + row.opt("rating") + "分", 14, Ui.PURPLE));
                    card.addView(ui.text(row.optString("comment"), 16, Ui.INK));
                }
            }
            paginate(body, recordPage, result.optInt("total"), next -> { recordPage = next; render(); });
        });
    }
    private void feedback() {
        LinearLayout card = ui.card(body);
        card.addView(ui.text("向产品团队反馈使用体验与改进建议。", 15, Ui.MUTED));
        RatingBar rating = ui.rating(card);
        EditText comment = ui.field(card, "建议内容", false, 5);
        comment.setFilters(new InputFilter[]{new InputFilter.LengthFilter(500)});
        Button send = ui.button("提交建议", () -> { }); card.addView(send);
        send.setOnClickListener(v -> {
            if (!loginRequired()) return;
            if (rating.getRating() == 0 || comment.getText().toString().trim().isEmpty()) { error("请选择评分并填写建议。"); return; }
            JSONObject payload = Api.object("rating", rating.getRating(), "comment", comment.getText().toString().trim());
            submit(send, () -> api.json("POST", "/feedback", payload), result -> { toast(result.optString("message")); navigate("profile"); });
        });
    }
    private void visits() {
        body.addView(ui.text("合成演示数据 · 用于功能演示，记录为模拟生成。", 14, Ui.MUTED));
        load(() -> api.json("GET", "/demo-visits", null), result -> {
            JSONArray dates = array(result, "dates"), hours = array(result, "hours"), values = array(result, "values"), names = array(result, "spots");
            if (dates.length() == 0) { body.addView(ui.text("当前景区暂无演示客流记录。", 16, Ui.MUTED)); return; }
            List<String> dateLabels = new ArrayList<>(), hourLabels = new ArrayList<>();
            for (int i = 0; i < dates.length(); i++) dateLabels.add(dates.optString(i));
            for (int i = 0; i < hours.length(); i++) hourLabels.add(hours.optString(i) + ":00");
            int[] selection = {dates.length() - 1, 0};
            LinearLayout rows = ui.column();
            Runnable refresh = () -> {
                rows.removeAllViews(); JSONArray day = values.optJSONArray(selection[0]);
                if (day == null) return;
                for (int i = 0; i < names.length(); i++) {
                    JSONArray spot = day.optJSONArray(i);
                    rows.addView(ui.text(names.optString(i) + "  " + (spot == null ? 0 : spot.optInt(selection[1])) + " 人次", 16, Ui.INK));
                }
            };
            ui.spinner(body, "日期", dateLabels, selection[0], index -> { selection[0] = index; refresh.run(); });
            ui.spinner(body, "时段", hourLabels, 0, index -> { selection[1] = index; refresh.run(); });
            body.addView(rows); refresh.run();
        });
    }
    private String privacyText() {
        return "AI数字导游使用你配置的景区后台。\n\n账号、昵称、评论、产品建议与讲解记录保存在该后台，Android端与网页端共用同一账号体系。登录令牌在本机使用Android Keystore加密保存。\n\n照片由你选择或拍摄并确认后上传，用于景点问答。语音输入会将录音发送至后台识别，实时通话期间会持续上传麦克风音频。录音与定位权限仅在你使用对应功能时申请。浏览地图时定位用于本机展示，地理底图由OpenStreetMap提供。你选择用实时位置规划下一站时，位置和精度会提交给景区后台计算路线。志愿者点击签到时，会将位置、精度与签到时间提交到景区后台，供工作人员调度。调度消息和附图按服务端权限供对话双方查看。工作人员和管理员在工作台的修改会同步至网页端。\n\nAI回答由后台配置的模型生成，开放时间、票务与路线以景区现场公告为准。压力曲线与合成客流数据属于演示推演。\n\n账号与数据相关事宜请联系实际景区运营方。你可在个人中心退出账号，在Android系统设置中撤销权限或清除应用数据。";
    }
    private void privacy() {
        LinearLayout card = ui.card(body);
        card.addView(ui.title("隐私说明"));
        card.addView(ui.text(privacyText(), 16, Ui.INK));
        LinearLayout about = ui.card(body);
        about.addView(ui.title("景区信息"));
        for (String key : new String[]{"intro", "address", "opening", "tickets", "transport", "contact", "rules"})
            if (!site().optString(key).isEmpty()) about.addView(ui.text(site().optString(key), 15, Ui.MUTED));
    }
    @Override protected void onStop() {
        super.onStop();
        foreground = false;
        roles.pause();
        finishRecording(false);
        stopSpeech();
        if (voice != null) { voice.close("应用已进入后台，通话已结束。"); voice = null; restoreAudio(); }
        if (scene != null) scene.onPause();
        if (locationListener != null) { ((LocationManager) getSystemService(LOCATION_SERVICE)).removeUpdates(locationListener); locationListener = null; }
    }
    @Override protected void onResume() {
        super.onResume();
        foreground = true;
        if (scene != null) scene.onResume();
        if (roles != null && page.equals("dispatch")) roles.resume();
    }
    @Override protected void onDestroy() {
        destroyed = true;
        if (voice != null) { voice.close(""); voice = null; }
        finishRecording(false); stopSpeech(); restoreAudio();
        if (scene != null) scene.destroy();
        main.removeCallbacksAndMessages(null);
        // In-flight voice finalization owns its bounded executor work until server cleanup completes.
        api.http.dispatcher().cancelAll();
        api.workers.shutdown();
        super.onDestroy();
    }
}
