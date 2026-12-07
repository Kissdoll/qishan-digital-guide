package cn.qishan.guide;

import android.Manifest;
import android.app.AlertDialog;
import android.content.*;
import android.content.pm.PackageManager;
import android.graphics.BitmapFactory;
import android.location.*;
import android.net.Uri;
import android.os.*;
import android.text.InputType;
import android.view.*;
import android.widget.*;
import org.json.*;
import java.net.URLEncoder;
import java.util.*;
import java.util.function.Consumer;

/** Volunteer, staff and administrator screens. Every action is authorized again by the server. */
final class RoleScreens {
    private final MainActivity app;
    private final Api api;
    private final Ui ui;
    private String workId = "", contact = "", kind = "users", keyword = "", filter = "全部";
    private String workStatus = "全部", workCategory = "全部", workStart = "", workEnd = "", consoleStart = "", consoleEnd = "";
    private String report = "用户对话分析", preset = "近30天", start = "", end = "", selectedUser = "";
    private String accountId = "";
    private int workPage = 1, volunteerPage = 1, consolePage = 1, dispatchPage = 1;
    private JSONObject editing = new JSONObject(), catalogue = new JSONObject();
    private final List<String> uploads = new ArrayList<>();
    private TextView uploadHint;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private Runnable refresh;
    private LocationListener location;
    private boolean running;
    private int refreshGeneration;
    private final Map<String, EditText> inputs = new LinkedHashMap<>();
    private final Map<String, String> choices = new LinkedHashMap<>();
    private final List<StopFields> routeStops = new ArrayList<>();
    private record StopFields(LinearLayout view, Spinner spot, EditText tip, EditText label, TextView title) { }

    RoleScreens(MainActivity app, Bundle state) {
        this.app = app; this.api = app.api; this.ui = app.ui;
        if (state != null) {
            workId = state.getString("role.workId", ""); contact = state.getString("role.contact", "");
            kind = state.getString("role.kind", "users");
            ArrayList<String> attached = state.getStringArrayList("role.uploads");
            if (attached != null) uploads.addAll(attached);
            try { editing = new JSONObject(state.getString("role.editing", "{}")); }
            catch (JSONException ignored) { }
        }
    }
    void save(Bundle state) {
        state.putString("role.workId", workId); state.putString("role.contact", contact);
        state.putString("role.kind", kind); state.putString("role.editing", editing.toString());
        state.putStringArrayList("role.uploads", new ArrayList<>(uploads));
    }
    private static JSONObject row(JSONArray rows, int i) { JSONObject value = rows.optJSONObject(i); return value == null ? new JSONObject() : value; }
    private static JSONArray array(JSONObject data, String key) { JSONArray rows = data.optJSONArray(key); return rows == null ? new JSONArray() : rows; }
    private static String encode(String value) {
        try { return URLEncoder.encode(value, "UTF-8"); } catch (Exception e) { throw new IllegalArgumentException(e); }
    }
    private static JSONObject object(JSONObject data, String key) { JSONObject value = data.optJSONObject(key); return value == null ? new JSONObject() : value; }
    private String commandPath() { return "/mobile/console/" + kind; }
    private JSONObject command(String action, JSONObject values) {
        return Api.object("action", action, "id", editing.optString("id"), "revision", editing.optString("revision"), "values", values);
    }
    private void confirm(String message, Runnable action) {
        new AlertDialog.Builder(app).setMessage(message).setNegativeButton("取消", null).setPositiveButton("确定", (dialog, which) -> action.run()).show();
    }
    private void pages(LinearLayout parent, int page, int total, Consumer<Integer> changed) {
        int count = Math.max(1, (total + 9) / 10);
        if (count == 1 && page == 1) return;
        LinearLayout bar = ui.row();
        Button previous = ui.button("上一页", () -> changed.accept(page - 1)); previous.setEnabled(page > 1);
        Button next = ui.button("下一页", () -> changed.accept(page + 1)); next.setEnabled(page < count);
        TextView position = ui.text(page + " / " + count, 14, Ui.MUTED);
        position.setGravity(Gravity.CENTER);
        ui.pair(bar, previous); ui.pair(bar, position); ui.pair(bar, next); parent.addView(bar);
    }
    void pause() {
        running = false;
        refreshGeneration++;
        handler.removeCallbacksAndMessages(null);
        if (location != null) { ((LocationManager) app.getSystemService(Context.LOCATION_SERVICE)).removeUpdates(location); location = null; }
    }
    void clearIdentity() {
        pause(); refresh = null; uploads.clear(); editing = new JSONObject(); catalogue = new JSONObject();
        workId = ""; contact = ""; accountId = ""; inputs.clear(); choices.clear();
        kind = "users"; keyword = ""; filter = "全部";
    }
    void addUpload(String key) {
        if (uploads.size() >= 4) { app.error("每次最多附加4张图片。"); return; }
        uploads.add(key);
        if (uploadHint != null) uploadHint.setText("已附加 " + uploads.size() + " 张图片");
        app.toast("图片已上传");
    }
    void resume() { if (!running && refresh != null) { running = true; refresh.run(); } }
    private void attachments(LinearLayout parent) {
        uploadHint = ui.text("已附加 " + uploads.size() + " 张图片", 13, Ui.MUTED); parent.addView(uploadHint);
        LinearLayout row = ui.row();
        ui.pair(row, ui.button("拍照 / 选择图片", () -> { if (uploads.size() < 4) app.chooseRolePhoto(); else app.error("每次最多附加4张图片。"); }));
        ui.pair(row, ui.button("清除附图", () -> { uploads.clear(); uploadHint.setText("已附加0张图片"); }));
        parent.addView(row);
    }
    void work() {
        LinearLayout query = ui.card(app.body);
        query.addView(ui.section("工作反馈记录"));
        List<String> statuses = List.of("全部", "未接收", "处理中", "已处理");
        List<String> categories = List.of("全部", "问题报错", "使用体验", "功能建议", "其他");
        Spinner status = ui.spinner(query, "处理状态", statuses, statuses.indexOf(workStatus), value -> { });
        Spinner categoryFilter = ui.spinner(query, "反馈类型", categories, categories.indexOf(workCategory), value -> { });
        LinearLayout dates = ui.row();
        LinearLayout startDate = ui.column(), endDate = ui.column();
        EditText from = dateField(startDate, "开始日期", workStart), to = dateField(endDate, "结束日期", workEnd);
        ui.pair(dates, startDate);
        ui.pair(dates, endDate);
        query.addView(dates);
        ui.button(query, "筛选反馈", () -> {
            workStatus = statuses.get(status.getSelectedItemPosition());
            workCategory = categories.get(categoryFilter.getSelectedItemPosition());
            workStart = from.getText().toString(); workEnd = to.getText().toString();
            workPage = 1; app.render();
        });
        LinearLayout list = ui.column(); app.body.addView(list);
        String path = "/mobile/work?status=" + encode(workStatus) + "&category=" + encode(workCategory)
                + "&start=" + encode(workStart) + "&end=" + encode(workEnd) + "&page=" + workPage;
        app.load(() -> api.json("GET", path, null), result -> {
            Button compose = ui.primary("发起工作反馈", () -> { });
            app.body.addView(compose, 0, new LinearLayout.LayoutParams(-1, ui.dp(43)));
            View spacer = new View(app); app.body.addView(spacer, 1, new LinearLayout.LayoutParams(-1, ui.dp(9)));
            JSONArray items = array(result, "items");
            if (items.length() == 0) list.addView(ui.text("暂无工作反馈。", 16, Ui.MUTED));
            for (int i = 0; i < items.length(); i++) {
                JSONObject row = row(items, i); LinearLayout card = ui.card(list);
                card.addView(ui.title(row.optString("title")));
                card.addView(ui.text(row.optString("status") + " · " + row.optString("category") + "\n"
                        + row.optString("sender_username") + " → " + row.optString("recipient_username", "产品开发者") + "\n" + row.optString("updated_at"), 14, Ui.MUTED));
                ui.button(card, "查看与回复", () -> { workId = row.optString("id"); app.navigate("work-detail"); });
            }
            pages(list, workPage, result.optInt("total"), next -> { workPage = next; app.render(); });
            LinearLayout create = ui.card(app.body); create.addView(ui.title("发起工作反馈"));
            create.setVisibility(View.GONE);
            compose.setOnClickListener(v -> {
                create.setVisibility(create.getVisibility() == View.VISIBLE ? View.GONE : View.VISIBLE);
                if (create.getVisibility() == View.VISIBLE) create.post(() -> create.requestRectangleOnScreen(new android.graphics.Rect(0, 0, create.getWidth(), create.getHeight())));
            });
            EditText title = ui.field(create, "标题", false, 1);
            String[] recipient = {""}, category = {"问题报错"};
            JSONArray contacts = array(result, "contacts"); List<String> contactLabels = new ArrayList<>(); contactLabels.add("产品开发者");
            for (int i = 0; i < contacts.length(); i++) contactLabels.add(row(contacts, i).optString("label"));
            ui.spinner(create, "接收人", contactLabels, 0, index -> recipient[0] = index == 0 ? "" : row(contacts, index - 1).optString("id"));
            List<String> types = List.of("问题报错", "使用体验", "功能建议", "其他");
            ui.spinner(create, "反馈类型", types, 0, index -> category[0] = types.get(index));
            EditText text = ui.field(create, "详细描述", false, 5);
            Button send = ui.primary("提交工作反馈", () -> { }); create.addView(send);
            send.setOnClickListener(v -> {
                JSONObject body = Api.object("values", Api.object("title", title.getText().toString(), "category", category[0], "recipient_id", recipient[0], "content", text.getText().toString()));
                app.submit(send, () -> api.json("POST", "/mobile/work", body), saved -> { workId = saved.optString("id"); app.navigate("work-detail"); });
            });
        });
    }
    private EditText dateField(LinearLayout parent, String label, String value) {
        EditText field = ui.field(parent, label, false, 1);
        field.setText(value); field.setHint("不限");
        field.setFocusable(false);
        field.setOnClickListener(v -> {
            java.time.LocalDate initial;
            try { initial = java.time.LocalDate.parse(field.getText()); }
            catch (java.time.format.DateTimeParseException error) { initial = java.time.LocalDate.now(); }
            android.app.DatePickerDialog picker = new android.app.DatePickerDialog(app, (view, year, month, day) ->
                    field.setText(java.time.LocalDate.of(year, month + 1, day).toString()), initial.getYear(), initial.getMonthValue() - 1, initial.getDayOfMonth());
            picker.setButton(AlertDialog.BUTTON_NEUTRAL, "清除日期", (dialog, button) -> field.setText(""));
            picker.show();
        });
        return field;
    }
    void workDetail() {
        if (workId.isEmpty()) { app.navigate("work"); return; }
        app.load(() -> api.json("GET", "/mobile/work/" + encode(workId), null), result -> {
            LinearLayout card = ui.card(app.body); card.addView(ui.title(result.optString("title")));
            card.addView(ui.text(result.optString("status") + " · " + result.optString("category") + "\n" + result.optString("created_at"), 14, Ui.PURPLE));
            card.addView(ui.text(result.optString("content"), 16, Ui.INK));
            JSONArray history = array(result, "status_history");
            for (int i = 0; i < history.length(); i++) {
                JSONObject event = row(history, i); card.addView(ui.text(event.optString("timestamp") + " · " + event.optString("username") + " · " + event.optString("status"), 12, Ui.MUTED));
            }
            if (result.optBoolean("can_process") && !result.optString("status").equals("已处理")) {
                String next = result.optString("status").equals("未接收") ? "处理中" : "已处理";
                ui.button(card, next.equals("处理中") ? "接收反馈" : "标记已处理", () -> confirm("将这条反馈标记为「" + next + "」？", () ->
                        app.load(() -> api.json("POST", "/mobile/work/" + encode(workId), Api.object("action", "status", "values", Api.object("status", next))), saved -> app.render())));
            }
            LinearLayout messages = ui.card(app.body); messages.addView(ui.text("工作对话", 14, Ui.MUTED));
            showMessages(messages, array(result, "messages"), false);
            EditText text = ui.field(app.body, "补充信息 / 回复", false, 4);
            Button send = ui.button("发送", () -> { }); app.body.addView(send);
            send.setOnClickListener(v -> {
                String message = text.getText().toString().trim();
                if (message.isEmpty()) { app.error("请填写回复内容。"); return; }
                app.submit(send, () -> api.json("POST", "/mobile/work/" + encode(workId), Api.object("action", "message", "values", Api.object("content", message))), saved -> app.render());
            });
            ui.button(app.body, "刷新对话", app::render);
        });
    }
    void volunteer() {
        app.load(() -> api.json("GET", "/mobile/volunteer?page=" + volunteerPage, null), result -> {
            accountId = result.optString("account_id");
            boolean staff = result.optString("role").equals("staff");
            LinearLayout card = ui.card(app.body); card.addView(ui.title(staff ? "志愿者调度" : "我的志愿服务"));
            JSONObject active = result.optJSONObject("active");
            if (!staff) {
                card.addView(ui.text(active == null ? "当前未签到" : "服务进行中 · " + active.optString("check_in") + "\n服务时长 " + duration(result.optDouble("now") - active.optDouble("started_at")), 16, Ui.PURPLE));
                if (active == null) ui.button(card, "定位并签到", this::checkIn);
                else ui.button(card, "签退", () -> confirm("结束本次志愿服务并签退？", () ->
                        app.load(() -> api.json("POST", "/mobile/volunteer", Api.object("action", "out")), saved -> app.render())));
            } else {
                JSONArray duty = array(result, "duty"); card.addView(ui.text("在岗志愿者 " + duty.length() + " 人", 16, Ui.PURPLE));
                for (int i = 0; i < duty.length(); i++) {
                    JSONObject volunteer = row(duty, i); JSONObject position = object(volunteer, "location");
                    card.addView(ui.text(volunteer.optString("username") + " · " + duration(result.optDouble("now") - volunteer.optDouble("started_at"))
                            + "\n" + position.optDouble("latitude") + ", " + position.optDouble("longitude") + " · 精度 " + Math.round(position.optDouble("accuracy")) + "米", 14, Ui.INK));
                    ui.button(card, "查看签到位置", () -> app.startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse("https://www.openstreetmap.org/?mlat="
                            + position.optDouble("latitude") + "&mlon=" + position.optDouble("longitude") + "#map=17/" + position.optDouble("latitude") + "/" + position.optDouble("longitude")))));
                }
            }
            JSONArray contacts = array(result, "contacts"); LinearLayout people = ui.card(app.body);
            people.addView(ui.title("调度联系人"));
            for (int i = 0; i < contacts.length(); i++) {
                JSONObject person = row(contacts, i);
                ui.button(people, person.optString("username"), () -> { contact = person.optString("id"); dispatchPage = 1; uploads.clear(); app.navigate("dispatch"); });
            }
            LinearLayout attendance = ui.card(app.body); attendance.addView(ui.title("签到签退记录"));
            JSONArray items = array(result, "items");
            if (items.length() == 0) attendance.addView(ui.text("暂无服务记录。", 15, Ui.MUTED));
            for (int i = 0; i < items.length(); i++) {
                JSONObject record = row(items, i);
                attendance.addView(ui.text((staff ? record.optString("username") + "\n" : "") + record.optString("check_in") + " → "
                        + (record.isNull("ended_at") ? "服务中" : record.optString("check_out")) + "\n"
                        + duration(record.isNull("ended_at") ? result.optDouble("now") - record.optDouble("started_at") : record.optDouble("duration_seconds")), 14, Ui.INK));
            }
            pages(attendance, volunteerPage, result.optInt("total"), next -> { volunteerPage = next; app.render(); });
            ui.button(app.body, "刷新工作台", app::render);
        });
    }
    private static String duration(double value) {
        int seconds = Math.max(0, (int) value);
        return String.format(Locale.CHINA, "%02d:%02d:%02d", seconds / 3600, seconds / 60 % 60, seconds % 60);
    }
    @SuppressWarnings("MissingPermission")
    void checkIn() {
        if (app.checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            app.requestPermissions(new String[]{Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION}, 203); return;
        }
        LocationManager manager = (LocationManager) app.getSystemService(Context.LOCATION_SERVICE);
        if (location != null) manager.removeUpdates(location);
        app.toast("正在取得签到位置…");
        location = new LocationListener() {
            @Override public void onLocationChanged(Location value) {
                manager.removeUpdates(this); location = null;
                JSONObject position = Api.object("account_id", accountId, "latitude", value.getLatitude(), "longitude", value.getLongitude(),
                        "accuracy", value.getAccuracy(), "timestamp", System.currentTimeMillis());
                app.load(() -> api.json("POST", "/mobile/volunteer", Api.object("action", "in", "values", position)), saved -> app.render());
            }
            @Override public void onProviderDisabled(String provider) { }
            @Override public void onProviderEnabled(String provider) { }
            @Override public void onStatusChanged(String provider, int status, Bundle extras) { }
        };
        try {
            String provider = manager.isProviderEnabled(LocationManager.GPS_PROVIDER) ? LocationManager.GPS_PROVIDER : LocationManager.NETWORK_PROVIDER;
            if (!manager.isProviderEnabled(provider)) { app.error("请先开启系统定位服务。"); location = null; return; }
            manager.requestLocationUpdates(provider, 500, 0, location);
            LocationListener request = location;
            handler.postDelayed(() -> { if (location == request) { manager.removeUpdates(request); location = null; app.error("签到定位超时，请在室外重试。"); } }, 25000);
        } catch (Exception e) { location = null; app.error("无法定位，请检查权限与系统定位设置。"); }
    }
    void dispatch() {
        LinearLayout messages = ui.card(app.body);
        messages.addView(ui.text("私有调度对话 · 自动刷新", 14, Ui.MUTED));
        LinearLayout contents = ui.column(); messages.addView(contents);
        LinearLayout pagination = ui.column(); messages.addView(pagination);
        EditText text = ui.field(app.body, "消息内容", false, 4);
        attachments(app.body);
        Button send = ui.button("发送调度消息", () -> { }); app.body.addView(send);
        send.setOnClickListener(v -> {
            String value = text.getText().toString().trim();
            if (value.isEmpty()) { app.error("请填写消息内容。"); return; }
            JSONObject payload = Api.object("content", value, "uploads", new JSONArray(uploads));
            app.submit(send, () -> api.json("POST", "/mobile/dispatch/" + encode(contact), payload), result -> { uploads.clear(); text.setText(""); uploadHint.setText("已附加0张图片"); });
        });
        running = true;
        refresh = new Runnable() {
            @Override public void run() {
                if (!running) return;
                int current = refreshGeneration;
                String path = "/mobile/dispatch/" + encode(contact) + "?page=" + dispatchPage;
                api.async(() -> api.json("GET", path, null), (result, error) -> {
                    if (!running || current != refreshGeneration) return;
                    if (error == null) {
                        contents.removeAllViews(); showMessages(contents, array(result, "items"), true);
                        pagination.removeAllViews(); pages(pagination, dispatchPage, result.optInt("total"), next -> { dispatchPage = next; });
                    }
                    if (running) handler.postDelayed(this, 3000);
                });
            }
        }; refresh.run();
    }
    private void showMessages(LinearLayout parent, JSONArray messages, boolean descending) {
        for (int index = 0; index < messages.length(); index++) {
            int i = descending ? messages.length() - index - 1 : index;
            JSONObject message = row(messages, i);
            parent.addView(ui.text(message.optString("sender_username", message.optString("username")) + " · " + message.optString("timestamp"), 12, Ui.MUTED));
            parent.addView(ui.text(message.optString("content"), 16, Ui.INK));
            JSONArray images = array(message, "images");
            for (int j = 0; j < images.length(); j++) {
                String uri = images.optString(j);
                if (!uri.startsWith("data:image/jpeg;base64,")) continue;
                byte[] bytes = android.util.Base64.decode(uri.substring(uri.indexOf(',') + 1), android.util.Base64.DEFAULT);
                ImageView image = new ImageView(app); image.setScaleType(ImageView.ScaleType.CENTER_INSIDE);
                image.setImageBitmap(BitmapFactory.decodeByteArray(bytes, 0, bytes.length));
                parent.addView(image, new LinearLayout.LayoutParams(-1, ui.dp(200)));
            }
        }
    }
    void operations() {
        LinearLayout filters = ui.card(app.body);
        List<String> reports = List.of("景点分时热度", "用户对话分析", "多维度游客画像", "用户画像", "反馈趋势分析");
        ui.spinner(filters, "运营报表", reports, reports.indexOf(report), index -> { report = reports.get(index); app.render(); });
        List<String> periods = List.of("今天", "昨天", "近7天", "近30天", "本月", "上月", "自定义");
        ui.spinner(filters, "时间范围", periods, Math.max(0, periods.indexOf(preset)), index -> { preset = periods.get(index); app.render(); });
        EditText from = ui.field(filters, "开始日期 YYYY-MM-DD（自定义时填写）", false, 1); from.setText(start);
        EditText to = ui.field(filters, "结束日期 YYYY-MM-DD（自定义时填写）", false, 1); to.setText(end);
        EditText user = ui.field(filters, "用户名（用户画像报表）", false, 1); user.setText(selectedUser);
        ui.button(filters, "应用筛选", () -> { start = from.getText().toString().trim(); end = to.getText().toString().trim(); selectedUser = user.getText().toString().trim(); app.render(); });
        if (preset.equals("自定义") && (!start.matches("\\d{4}-\\d{2}-\\d{2}") || !end.matches("\\d{4}-\\d{2}-\\d{2}"))) return;
        app.load(() -> api.json("GET", "/mobile/operations?report=" + encode(report) + "&preset=" + encode(preset)
                + "&start=" + encode(start) + "&end=" + encode(end) + "&username=" + encode(selectedUser), null), result -> {
            LinearLayout reportCard = ui.card(app.body); reportCard.addView(ui.title(report));
            JSONObject snapshot = object(result, "snapshot");
            reportCard.addView(ui.text("样本数 " + snapshot.optInt("samples") + "\n" + snapshot.optString("source"), 14, Ui.MUTED));
            showData(reportCard, snapshot, 0);
            if (report.equals("用户画像")) {
                JSONArray profiles = array(result, "profiles");
                for (int i = 0; i < profiles.length(); i++) {
                    JSONObject profile = row(profiles, i);
                    ui.button(reportCard, profile.optString("username") + " · 提问 " + profile.optInt("question_count") + "次", () -> { selectedUser = profile.optString("username"); app.render(); });
                }
            }
            LinearLayout analysis = ui.card(app.body); analysis.addView(ui.title("AI运营分析"));
            LinearLayout conversation = ui.column(); analysis.addView(conversation);
            Button begin = ui.button("分析当前报表", () -> { }); analysis.addView(begin);
            EditText question = ui.field(analysis, "继续追问", false, 3);
            Button follow = ui.button("发送追问", () -> { }); follow.setEnabled(false); analysis.addView(follow);
            begin.setOnClickListener(v -> {
                JSONObject values = Api.object("report", report, "selection", Api.object("preset", preset, "start", start, "end", end), "username", selectedUser);
                app.submit(begin, () -> api.json("POST", "/mobile/operations/analyze", Api.object("action", "start", "values", values)), answer -> {
                    conversation.removeAllViews(); showAi(conversation, array(answer, "items")); follow.setEnabled(true);
                });
            });
            follow.setOnClickListener(v -> app.submit(follow, () -> api.json("POST", "/mobile/operations/analyze", Api.object("action", "follow", "values", Api.object("question", question.getText().toString()))), answer -> {
                conversation.removeAllViews(); showAi(conversation, array(answer, "items")); question.setText("");
            }));
        });
    }
    private void showAi(LinearLayout parent, JSONArray rows) {
        for (int i = 0; i < rows.length(); i++) {
            JSONObject row = row(rows, i); parent.addView(ui.text((row.optString("role").equals("user") ? "我\n" : "AI分析\n") + row.optString("content"), 15, Ui.INK));
        }
    }
    private static final Map<String, String> LABELS = Map.ofEntries(
            Map.entry("stats", "统计明细"), Map.entry("total", "总计"), Map.entry("total_analyzed", "已分析样本"), Map.entry("avg_rating", "平均评分"),
            Map.entry("avg_llm_ms", "平均模型耗时毫秒"), Map.entry("top_spots", "景点热度"), Map.entry("hourly_totals", "分时热度"),
            Map.entry("category_counts", "兴趣分类"), Map.entry("summary", "画像摘要"), Map.entry("trend", "时间趋势"), Map.entry("pain_points", "待改善反馈"),
            Map.entry("feedback", "反馈统计"), Map.entry("period", "统计范围"), Map.entry("start", "开始日期"), Map.entry("end", "结束日期"),
            Map.entry("timestamp", "时间"), Map.entry("comment", "评论"), Map.entry("rating", "评分"), Map.entry("question_count", "提问次数"),
            Map.entry("date", "日期"), Map.entry("count", "数量"), Map.entry("user_message", "游客提问"), Map.entry("assistant_reply", "导游回答"),
            Map.entry("today", "今日对话"), Map.entry("errors", "异常对话"), Map.entry("with_image", "图片问答"), Map.entry("with_illustration", "景点配图"),
            Map.entry("llm_samples", "模型耗时样本"), Map.entry("avg_render_ms", "平均渲染耗时毫秒"), Map.entry("render_samples", "渲染样本"),
            Map.entry("avg_total_ms", "平均总耗时毫秒"), Map.entry("total_samples", "总耗时样本"), Map.entry("daily_trend", "每日对话趋势"),
            Map.entry("top_questions", "热门提问"), Map.entry("estimated_users", "估计游客数"), Map.entry("profile", "游客画像维度"),
            Map.entry("rating_breakdown", "评分分布"), Map.entry("distribution", "评分分布"), Map.entry("top_topics", "反馈主题"),
            Map.entry("top_attractions", "关联景点"), Map.entry("keywords", "高频词"), Map.entry("word", "关键词"),
            Map.entry("label", "名称"), Map.entry("latest", "数据最新日期"), Map.entry("preset", "时间范围"), Map.entry("q", "问题"), Map.entry("n", "次数"));
    private void showData(LinearLayout parent, Object value, int depth) {
        if (depth > 5 || value == null || value == JSONObject.NULL) return;
        if (value instanceof JSONObject) {
            JSONObject object = (JSONObject) value;
            for (Iterator<String> keys = object.keys(); keys.hasNext();) {
                String key = keys.next();
                if (Set.of("report", "scenic", "source", "samples", "ip", "user_id").contains(key)) continue;
                Object child = object.opt(key);
                String label = LABELS.getOrDefault(key, key);
                if (child instanceof JSONObject || child instanceof JSONArray) {
                    parent.addView(ui.text(label, 14, Ui.PURPLE)); showData(parent, child, depth + 1);
                } else parent.addView(ui.text(label + "  " + child, 14, Ui.INK));
            }
        } else if (value instanceof JSONArray) {
            JSONArray array = (JSONArray) value;
            if (bars(parent, array)) return;
            for (int i = 0; i < Math.min(90, array.length()); i++) {
                Object child = array.opt(i);
                if (child instanceof JSONArray) {
                    JSONArray pair = (JSONArray) child;
                    if (pair.length() == 2) parent.addView(ui.text(pair.optString(0) + "  " + pair.optString(1), 14, Ui.INK));
                    else showData(parent, child, depth + 1);
                } else showData(parent, child, depth + 1);
            }
        } else parent.addView(ui.text(String.valueOf(value), 14, Ui.INK));
    }
    private boolean bars(LinearLayout parent, JSONArray data) {
        if (data.length() == 0) return false;
        List<String> labels = new ArrayList<>(); List<Double> values = new ArrayList<>(); double maximum = 0;
        for (int i = 0; i < data.length(); i++) {
            Object item = data.opt(i); String label; Object value;
            if (item instanceof JSONArray && ((JSONArray) item).length() == 2) {
                label = ((JSONArray) item).optString(0); value = ((JSONArray) item).opt(1);
            } else if (item instanceof JSONObject) {
                JSONObject row = (JSONObject) item;
                label = row.optString("label", row.optString("date", row.optString("q", row.optString("word"))));
                value = row.has("count") ? row.opt("count") : row.opt("n");
            } else return false;
            if (label.isEmpty() || !(value instanceof Number)) return false;
            double number = ((Number) value).doubleValue(); maximum = Math.max(maximum, number); labels.add(label); values.add(number);
        }
        for (int i = 0; i < labels.size(); i++) {
            parent.addView(ui.text(labels.get(i) + "  " + values.get(i).intValue(), 13, Ui.INK));
            ProgressBar bar = new ProgressBar(app, null, android.R.attr.progressBarStyleHorizontal);
            bar.setMax(1000); bar.setProgress(maximum > 0 ? (int) (values.get(i) / maximum * 1000) : 0);
            bar.setProgressTintList(android.content.res.ColorStateList.valueOf(Ui.PURPLE));
            parent.addView(bar, new LinearLayout.LayoutParams(-1, ui.dp(8)));
        }
        return true;
    }
    void console() {
        List<String> kinds = List.of("users", "spots", "routes", "reviews", "chat", "feedback", "avatars", "voices");
        List<String> names = List.of("用户管理", "景点图片与介绍", "路线与游览偏好", "评论管理与审核", "对话记录", "产品建议", "数字人形象", "语音音色");
        LinearLayout controls = ui.card(app.body);
        ui.spinner(controls, "管理板块", names, Math.max(0, kinds.indexOf(kind)), index -> {
            kind = kinds.get(index); catalogue = new JSONObject(); consolePage = 1; keyword = ""; filter = "全部";
            consoleStart = ""; consoleEnd = ""; app.render();
        });
        EditText search = ui.field(controls, "搜索", false, 1); search.setText(keyword);
        search.setHint("输入关键词");
        boolean dated = kind.equals("chat") || kind.equals("feedback");
        EditText from = dated ? dateField(controls, "开始日期", consoleStart) : null;
        EditText to = dated ? dateField(controls, "结束日期", consoleEnd) : null;
        ui.button(controls, "查询 / 刷新", () -> {
            keyword = search.getText().toString().trim();
            if (dated) { consoleStart = from.getText().toString(); consoleEnd = to.getText().toString(); }
            consolePage = 1; app.render();
        });
        if (kind.equals("reviews")) {
            List<String> statuses = List.of("全部", "已发布", "待审核", "自动拦截", "已删除");
            ui.spinner(controls, "评论状态", statuses, Math.max(0, statuses.indexOf(filter)), index -> { filter = statuses.get(index); consolePage = 1; app.render(); });
        }
        if (!kind.equals("chat") && !kind.equals("feedback")) ui.button(app.body, "新增", () -> { editing = new JSONObject(); uploads.clear(); app.navigate("console-edit"); });
        if (kind.equals("users")) ui.button(app.body, "清理40天未登录的游客账号", () -> confirm("清理超过40天未登录的普通游客账号？", () ->
                app.load(() -> api.json("POST", commandPath(), Api.object("action", "cleanup", "values", Api.object("days", 40))), result -> { app.toast(result.optString("message")); app.render(); })));
        String path = commandPath() + "?keyword=" + encode(keyword) + "&status=" + encode(filter) + "&page=" + consolePage
                + "&start=" + encode(consoleStart) + "&end=" + encode(consoleEnd);
        app.load(() -> api.json("GET", path, null), result -> {
            catalogue = result;
            JSONArray rows = array(result, "items");
            app.body.addView(ui.text("共 " + result.optInt("total") + " 条", 14, Ui.MUTED));
            for (int i = 0; i < rows.length(); i++) {
                JSONObject record = row(rows, i); LinearLayout card = ui.card(app.body);
                card.addView(ui.section(record.optString("title")));
                card.addView(ui.text(record.optString("summary"), 15, Ui.MUTED));
                ui.menuItem(card, "查看 / 维护", () -> { editing = record; uploads.clear(); app.navigate("console-edit"); });
            }
            pages(app.body, consolePage, result.optInt("total"), next -> { consolePage = next; app.render(); });
        });
    }
    private EditText input(LinearLayout parent, String key, String label, Object value, boolean multiline) {
        EditText view = ui.field(parent, label, key.equals("password"), multiline ? 4 : 1);
        view.setText(value == null || value == JSONObject.NULL ? "" : String.valueOf(value));
        if (key.equals("rating") || key.equals("hours") || key.equals("index")) view.setInputType(InputType.TYPE_CLASS_NUMBER | InputType.TYPE_NUMBER_FLAG_DECIMAL);
        inputs.put(key, view); return view;
    }
    private void select(LinearLayout parent, String key, String label, List<String> values, List<String> names, String value) {
        int index = Math.max(0, values.indexOf(value));
        choices.put(key, values.get(index));
        ui.spinner(parent, label, names, index, selected -> choices.put(key, values.get(selected)));
    }
    private JSONObject values() throws Exception {
        JSONObject data = new JSONObject();
        for (Map.Entry<String, EditText> input : inputs.entrySet()) {
            String key = input.getKey(); String value = input.getValue().getText().toString();
            if (key.equals("rating") || key.equals("hours")) data.put(key, Double.parseDouble(value));
            else if (key.equals("aliases")) {
                JSONArray aliases = new JSONArray();
                for (String alias : value.split("[,，\n]")) if (!alias.trim().isEmpty()) aliases.put(alias.trim());
                data.put(key, aliases);
            } else data.put(key, value);
        }
        for (Map.Entry<String, String> choice : choices.entrySet()) data.put(choice.getKey(), choice.getValue());
        if (kind.equals("routes")) {
            JSONArray stops = new JSONArray();
            for (StopFields stop : routeStops) stops.put(Api.object("spot", stop.spot().getSelectedItem().toString(),
                    "tip", stop.tip().getText().toString().trim(), "as", stop.label().getText().toString().trim()));
            data.put("stops", stops);
        }
        return data;
    }
    private void save(LinearLayout parent, String action) {
        Button save = ui.primary("保存", () -> { }); parent.addView(save);
        save.setOnClickListener(v -> {
            try {
                JSONObject values = values();
                if (kind.equals("spots")) values.put("uploads", new JSONArray(uploads));
                if (kind.equals("avatars") && action.equals("create")) values.put("upload", uploads.isEmpty() ? "" : uploads.get(0));
                String path = commandPath(); JSONObject payload = command(action, values);
                app.submit(save, () -> api.json("POST", path, payload), result -> { uploads.clear(); app.toast(result.optString("message")); app.navigate("console"); });
            } catch (Exception error) { app.error(error.getMessage() == null ? "请核对填写的数字与站点格式。" : error.getMessage()); }
        });
    }
    private void action(LinearLayout parent, String label, String action, JSONObject values) {
        ui.button(parent, label, () -> confirm(label + "？", () -> {
            String path = commandPath(); JSONObject payload = command(action, values);
            app.load(() -> api.json("POST", path, payload), result -> { app.toast(result.optString("message")); app.navigate("console"); });
        }));
    }
    void editor() {
        if (!catalogue.has("voices") || (kind.equals("routes") && !catalogue.has("route_spots"))) {
            String path = commandPath();
            app.load(() -> api.json("GET", path, null), result -> { catalogue = result; app.render(); });
            return;
        }
        inputs.clear(); choices.clear(); routeStops.clear();
        LinearLayout card = ui.card(app.body);
        boolean create = editing.optString("id").isEmpty();
        card.addView(ui.title(create ? "新增资料" : editing.optString("title")));
        JSONObject record = object(editing, "record");
        switch (kind) {
            case "users":
                JSONArray roles = array(catalogue, "roles"); List<String> ids = new ArrayList<>(), labels = new ArrayList<>();
                for (int i = 0; i < roles.length(); i++) { ids.add(row(roles, i).optString("value")); labels.add(row(roles, i).optString("label")); }
                if (ids.isEmpty()) { ids = List.of("user", "volunteer", "staff", "admin"); labels = List.of("普通游客", "志愿者", "景区工作人员", "后台管理员"); }
                if (create) {
                    input(card, "username", "新账号", "", false); input(card, "password", "初始密码", "", false);
                    input(card, "phone", "手机号码", "", false); input(card, "email", "邮箱", "", false);
                    select(card, "role", "角色", ids, labels, "user"); save(card, "create");
                } else {
                    card.addView(ui.text("状态 " + editing.optString("status") + "\n创建 " + editing.optString("created_at") + "\n最后登录 " + editing.optString("last_login"), 14, Ui.MUTED));
                    select(card, "role", "角色", ids, labels, editing.optString("role"));
                    Button role = ui.button("保存角色", () -> { }); card.addView(role);
                    role.setOnClickListener(v -> confirm("修改这个账号的角色？", () -> app.submit(role, () -> api.json("POST", commandPath(), command("role", Api.object("role", choices.get("role")))), result -> { app.toast(result.optString("message")); app.navigate("console"); })));
                    action(card, editing.optString("status").equals("banned") ? "解封账号" : "封禁账号", editing.optString("status").equals("banned") ? "unban" : "ban", new JSONObject());
                    action(card, "删除账号", "delete", new JSONObject());
                }
                break;
            case "spots":
                if (create) input(card, "name", "景点名称（2—12字）", "", false);
                input(card, "description", "景点介绍", record.optString("desc"), true);
                JSONArray images = array(record, "images");
                for (int i = 0; i < images.length(); i++) {
                    int index = i;
                    privateImage(card, "/assets/" + images.optString(i));
                    action(card, "移除第" + (i + 1) + "张图片", "delete_image", Api.object("index", index));
                }
                attachments(card); save(card, create ? "create" : "save");
                if (!create) action(card, "删除景点", "delete", new JSONObject());
                break;
            case "routes":
                for (String[] field : new String[][]{{"name","路线名称"},{"hours","预计小时数"},{"target","适合人群"},{"headline","路线主题"},
                        {"intro","路线简介"},{"advice","游览建议"},{"preference_title","游览偏好名称"},{"preference_subtitle","偏好说明"}})
                    input(card, field[0], field[1], record.opt(field[0]), field[0].equals("intro") || field[0].equals("advice"));
                JSONArray aliases = array(record, "aliases"); List<String> aliasList = new ArrayList<>(); for (int i = 0; i < aliases.length(); i++) aliasList.add(aliases.optString(i));
                input(card, "aliases", "路线别名（逗号分隔）", String.join("，", aliasList), false);
                routeStopEditor(card, array(record, "stops"));
                save(card, "save"); if (!create) action(card, "删除路线", "delete", new JSONObject());
                break;
            case "reviews":
                if (record.optBoolean("has_image")) {
                    privateImage(card, "/mobile/console/reviews/" + encode(editing.optString("id")) + "/image");
                }
                input(card, "rating", "评分（0.5—5，支持半星）", record.opt("rating"), false);
                input(card, "comment", "评论内容", record.optString("comment"), true);
                select(card, "kind", "评论类型", List.of("景区评价", "景点评论"), List.of("景区评价", "景点评论"), record.optString("kind_label", "景区评价"));
                input(card, "spot", "景点名称（景点评价时填写）", record.optString("spot"), false);
                card.addView(ui.text("审核状态 " + record.optString("status") + "\n自动分类 " + record.optString("classification") + "\n原因 " + record.optString("reason"), 14, Ui.MUTED));
                save(card, "save");
                if (!create) { action(card, "审核通过并发布", "approve", new JSONObject()); action(card, "删除评论", "delete", new JSONObject()); action(card, "封禁发布账号", "ban", new JSONObject()); }
                break;
            case "chat":
                input(card, "user_message", "游客提问", record.optString("user_message"), true);
                input(card, "assistant_reply", "导游回答", record.optString("assistant_reply"), true);
                select(card, "status", "处理状态", List.of("ok", "partial", "error"), List.of("成功", "部分完成", "错误"), record.optString("status"));
                input(card, "error", "错误说明", record.optString("error"), false);
                int imageCount = editing.optInt("image_count");
                for (int i = 0; i < imageCount; i++) privateImage(card, "/mobile/console/chat/" + encode(editing.optString("id")) + "/images/" + i);
                save(card, "save"); action(card, "删除对话记录", "delete", new JSONObject());
                break;
            case "feedback":
                input(card, "rating", "使用评分", record.opt("rating"), false);
                input(card, "comment", "产品建议", record.optString("comment"), true);
                save(card, "save"); action(card, "删除建议记录", "delete", new JSONObject());
                break;
            case "voices":
                input(card, "voice_id", "Edge TTS 音色标识", editing.optString("id"), false);
                input(card, "label", "音色名称", record.optString("label"), false);
                select(card, "gender", "声音类型", List.of("女声", "男声"), List.of("女声", "男声"), record.optString("gender", "女声"));
                select(card, "language", "讲解语言", List.of("zh-CN", "zh-HK", "zh-TW"), List.of("普通话", "粤语", "台湾普通话"), editing.optString("id").startsWith("zh-HK") ? "zh-HK" : editing.optString("id").startsWith("zh-TW") ? "zh-TW" : "zh-CN");
                save(card, "save");
                break;
            case "avatars":
                if (create) { input(card, "name", "形象名称", "", false); attachments(card); save(card, "create"); }
                else avatarConfiguration(card, record);
                break;
            default: app.error("管理板块不可用，请重新打开。");
        }
    }
    private void routeStopEditor(LinearLayout card, JSONArray stations) {
        card.addView(ui.section("沿途景点"));
        JSONArray available = array(catalogue, "route_spots");
        List<String> names = new ArrayList<>();
        for (int i = 0; i < available.length(); i++) names.add(available.optString(i));
        LinearLayout list = ui.column(); card.addView(list);
        for (int i = 0; i < stations.length(); i++) addRouteStop(list, names, row(stations, i));
        ui.button(card, "添加路线站点", () -> {
            if (routeStops.size() >= 30) { app.error("一条路线最多30个站点。"); return; }
            if (names.isEmpty()) { app.error("请先在景区地图录入景点。"); return; }
            addRouteStop(list, names, new JSONObject());
        });
        ui.space(card, 9);
    }
    private void addRouteStop(LinearLayout list, List<String> names, JSONObject stop) {
        LinearLayout card = ui.card(list);
        TextView title = ui.section("第 " + (routeStops.size() + 1) + " 站"); card.addView(title);
        List<String> options = new ArrayList<>(names);
        String current = stop.optString("spot");
        if (!current.isEmpty() && !options.contains(current)) options.add(current);
        Spinner selection = ui.spinner(card, "景点", options, Math.max(0, options.indexOf(current)), index -> { });
        EditText label = ui.field(card, "讲解显示名（可选）", false, 1); label.setText(stop.optString("as"));
        EditText tip = ui.field(card, "讲解要点", false, 2); tip.setText(stop.optString("tip"));
        StopFields fields = new StopFields(card, selection, tip, label, title);
        routeStops.add(fields);
        LinearLayout actions = ui.row();
        ui.pair(actions, ui.button("上移", () -> moveStop(list, fields, -1)));
        ui.pair(actions, ui.button("下移", () -> moveStop(list, fields, 1)));
        ui.pair(actions, ui.button("移除", () -> { routeStops.remove(fields); arrangeStops(list); }));
        card.addView(actions);
    }
    private void moveStop(LinearLayout list, StopFields fields, int delta) {
        int before = routeStops.indexOf(fields), after = before + delta;
        if (after < 0 || after >= routeStops.size()) return;
        Collections.swap(routeStops, before, after);
        arrangeStops(list);
    }
    private void arrangeStops(LinearLayout list) {
        list.removeAllViews();
        for (int i = 0; i < routeStops.size(); i++) {
            StopFields stop = routeStops.get(i);
            stop.title().setText("第 " + (i + 1) + " 站");
            list.addView(stop.view());
        }
    }
    private void privateImage(LinearLayout parent, String path) {
        ImageView image = new ImageView(app); image.setScaleType(ImageView.ScaleType.CENTER_INSIDE);
        parent.addView(image, new LinearLayout.LayoutParams(-1, ui.dp(200)));
        app.load(() -> {
            byte[] bytes = api.bytes("GET", path, null);
            BitmapFactory.Options bounds = new BitmapFactory.Options(); bounds.inJustDecodeBounds = true;
            BitmapFactory.decodeByteArray(bytes, 0, bytes.length, bounds);
            BitmapFactory.Options options = new BitmapFactory.Options(); options.inSampleSize = Math.max(1, Math.max(bounds.outWidth, bounds.outHeight) / 1000);
            return BitmapFactory.decodeByteArray(bytes, 0, bytes.length, options);
        }, image::setImageBitmap);
    }
    private void avatarConfiguration(LinearLayout card, JSONObject config) {
        select(card, "gender", "形象声音类型", List.of("女声", "男声"), List.of("女声", "男声"), config.optString("gender", "女声"));
        List<String> languages = List.of("zh-CN", "zh-HK", "zh-TW");
        LinearLayout list = ui.column();
        String[] language = {"zh-CN"};
        Map<String, CheckBox> checks = new LinkedHashMap<>();
        Spinner[] defaultVoice = {null}; List<String> defaultIds = new ArrayList<>();
        Consumer<Integer> build = index -> {
            language[0] = languages.get(index); list.removeAllViews(); checks.clear(); defaultIds.clear();
            JSONArray voices = array(catalogue, "voices"), assigned = array(config, "voices"); Set<String> selected = new HashSet<>();
            for (int i = 0; i < assigned.length(); i++) selected.add(assigned.optString(i));
            List<String> labels = new ArrayList<>();
            String desiredDefault = object(config, "defaults").optString(language[0], config.optString("default"));
            for (int i = 0; i < voices.length(); i++) {
                JSONObject voice = row(voices, i); String id = voice.optString("value");
                if (!id.startsWith(language[0] + "-") || !voice.optString("gender").equals(choices.get("gender"))) continue;
                CheckBox check = new CheckBox(app); check.setText(voice.optString("label")); check.setChecked(selected.contains(id)); list.addView(check);
                checks.put(id, check); defaultIds.add(id); labels.add(voice.optString("label"));
            }
            if (!defaultIds.isEmpty()) defaultVoice[0] = ui.spinner(list, "当前语言默认音色", labels, Math.max(0, defaultIds.indexOf(desiredDefault)), i -> { });
            else list.addView(ui.text("当前类型与语言暂无音色，请先到音色管理添加。", 14, Ui.MUTED));
        };
        ui.spinner(card, "讲解语言", List.of("普通话", "粤语", "台湾普通话"), 0, build::accept);
        ui.button(card, "按声音类型刷新音色", () -> build.accept(languages.indexOf(language[0])));
        card.addView(list); build.accept(0);
        Button save = ui.button("保存当前语言音色配置", () -> { }); card.addView(save);
        save.setOnClickListener(v -> {
            JSONArray ids = new JSONArray(); for (Map.Entry<String, CheckBox> entry : checks.entrySet()) if (entry.getValue().isChecked()) ids.put(entry.getKey());
            if (defaultIds.isEmpty() || defaultVoice[0] == null) { app.error("请先配置可用音色。"); return; }
            JSONObject values = Api.object("gender", choices.get("gender"), "language", language[0], "voices", ids, "default", defaultIds.get(defaultVoice[0].getSelectedItemPosition()));
            app.submit(save, () -> api.json("POST", commandPath(), command("config", values)), result -> { app.toast(result.optString("message")); app.navigate("console"); });
        });
        if (!editing.optBoolean("live")) {
            EditText rename = ui.field(card, "新形象名称", false, 1);
            ui.button(card, "重命名形象", () -> confirm("重命名这个形象？", () -> app.load(() -> api.json("POST", commandPath(), command("rename", Api.object("name", rename.getText().toString()))), result -> app.navigate("console"))));
            action(card, "删除照片形象", "delete", new JSONObject());
        }
    }
}
