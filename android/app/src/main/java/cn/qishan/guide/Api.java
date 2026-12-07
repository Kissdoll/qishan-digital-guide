package cn.qishan.guide;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.Looper;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import org.json.JSONObject;
import java.io.IOException;
import java.net.URI;
import java.security.KeyStore;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import okhttp3.*;

/** Shared server protocol. Tokens belong to one server and are encrypted at rest. */
public final class Api {
    interface Result<T> { void done(T value, String error); }
    interface Work<T> { T run() throws Exception; }
    final OkHttpClient http = new OkHttpClient.Builder().connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(120, TimeUnit.SECONDS).writeTimeout(60, TimeUnit.SECONDS)
            .followRedirects(false).followSslRedirects(false).build();
    final ExecutorService workers = Executors.newFixedThreadPool(4);
    final Handler main = new Handler(Looper.getMainLooper());
    private final SharedPreferences preferences;
    private volatile String base, token;
    private volatile long identity;
    private record Connection(String server, String token, long identity) { }
    private final ThreadLocal<Connection> operation = new ThreadLocal<>();

    Api(Context context) {
        preferences = context.getSharedPreferences("connection", Context.MODE_PRIVATE);
        base = preferences.getString("server", "http://10.0.2.2:7861/mini-api");
        token = decrypt(preferences.getString("session", ""));
    }
    String base() { return base; }
    String token() { return token; }
    long identity() { return identity; }
    synchronized void setToken(String value) {
        token = value;
        identity++;
        if (value.isEmpty()) preferences.edit().remove("session").apply();
        else {
            String encrypted = encrypt(value);
            if (encrypted.isEmpty()) preferences.edit().remove("session").apply();
            else preferences.edit().putString("session", encrypted).apply();
        }
    }
    synchronized void server(String value) throws Exception {
        value = normalize(value);
        if (!value.equals(base)) {
            setToken("");
            base = value;
            preferences.edit().putString("server", base).apply();
        }
    }
    static String normalize(String value) throws Exception {
        value = value.trim().replaceAll("/+$", "");
        URI uri = new URI(value);
        String host = uri.getHost();
        if (host == null || uri.getUserInfo() != null || uri.getQuery() != null || uri.getFragment() != null)
            throw new IOException("请填写有效的服务器地址。");
        boolean local = host.equals("localhost") || host.equals("127.0.0.1") || host.equals("10.0.2.2")
                || host.matches("10\\.\\d{1,3}\\.\\d{1,3}\\.\\d{1,3}")
                || host.matches("192\\.168\\.\\d{1,3}\\.\\d{1,3}")
                || host.matches("172\\.(1[6-9]|2\\d|3[01])\\.\\d{1,3}\\.\\d{1,3}");
        if (!"https".equals(uri.getScheme()) && !("http".equals(uri.getScheme()) && local))
            throw new IOException("公网服务请使用 HTTPS，局域网调试可使用 HTTP。");
        String path = uri.getPath();
        if (path == null || path.isEmpty()) value += "/mini-api";
        else if (!path.endsWith("/mini-api")) throw new IOException("接口地址应以 /mini-api 结尾。");
        return value;
    }
    <T> void async(Work<T> work, Result<T> result) {
        Connection connection = new Connection(base, token, identity);
        workers.execute(() -> {
            T value = null;
            String error = null;
            try {
                if (connection.identity != identity || !connection.server.equals(base))
                    throw new IOException("账号或服务地址已变化，请重新操作。");
                operation.set(connection);
                value = work.run();
            }
            catch (Exception e) {
                error = e instanceof IOException ? e.getMessage() : "操作失败，请检查输入后重试。";
                if (error == null || error.isBlank()) error = "网络连接失败，请检查服务器地址和网络。";
            }
            finally { operation.remove(); }
            T output = value;
            String problem = error;
            main.post(() -> result.done(output, problem));
        });
    }
    JSONObject json(String method, String path, JSONObject body) throws Exception {
        return new JSONObject(new String(bytes(method, path, body), java.nio.charset.StandardCharsets.UTF_8));
    }
    byte[] bytes(String method, String path, JSONObject body) throws Exception {
        RequestBody payload = method.equals("GET") ? null : RequestBody.create(
                body == null ? "{}" : body.toString(), MediaType.get("application/json; charset=utf-8"));
        Connection context = operation.get();
        String session = context == null ? token : context.token;
        String server = context == null ? base : context.server;
        Request request = new Request.Builder().url(server + path).method(method, payload)
                .header("Authorization", "Bearer " + session).header("User-Agent", "QishanGuide-Android/1.0").build();
        return execute(request, server, session);
    }
    JSONObject upload(String path, byte[] bytes, String name, String mime) throws Exception {
        Connection context = operation.get();
        String session = context == null ? token : context.token;
        String server = context == null ? base : context.server;
        RequestBody file = RequestBody.create(bytes, MediaType.get(mime));
        MultipartBody form = new MultipartBody.Builder().setType(MultipartBody.FORM)
                .addFormDataPart("file", name, file).build();
        Request request = new Request.Builder().url(server + path).header("Authorization", "Bearer " + session)
                .post(form).build();
        return new JSONObject(new String(execute(request, server, session), java.nio.charset.StandardCharsets.UTF_8));
    }
    java.io.File video(String content, java.io.File output) throws Exception {
        Connection context = operation.get();
        String session = context == null ? token : context.token;
        String server = context == null ? base : context.server;
        Request request = new Request.Builder().url(server + "/mobile/avatar/video")
                .header("Authorization", "Bearer " + session)
                .post(RequestBody.create(object("content", content).toString(), MediaType.get("application/json"))).build();
        OkHttpClient renderer = http.newBuilder().readTimeout(10, TimeUnit.MINUTES).build();
        try (Response response = renderer.newCall(request).execute()) {
            if (!response.isSuccessful() || response.body() == null) throw new IOException("数字人视频生成失败，请检查后端模型后重试。");
            try (java.io.InputStream input = response.body().byteStream(); java.io.FileOutputStream target = new java.io.FileOutputStream(output)) {
                byte[] buffer = new byte[16384]; int count; long size = 0;
                while ((count = input.read(buffer)) != -1) {
                    size += count;
                    if (size > 150 * 1024 * 1024) throw new IOException("数字人视频过大，请缩短回答后重试。");
                    target.write(buffer, 0, count);
                }
            }
            return output;
        } catch (Exception error) { output.delete(); throw error; }
    }
    private byte[] execute(Request request, String server, String session) throws Exception {
        try (Response response = http.newCall(request).execute()) {
            if (response.body() == null) throw new IOException("服务器返回空响应。");
            byte[] data = response.body().bytes();
            if (!response.isSuccessful()) {
                if (response.code() == 401 && base.equals(server) && token.equals(session)) setToken("");
                String detail = "服务返回错误（" + response.code() + "），请稍后重试。";
                try {
                    Object error = new JSONObject(new String(data, java.nio.charset.StandardCharsets.UTF_8)).opt("detail");
                    if (error instanceof String) detail = (String) error;
                    else if (response.code() == 422) detail = "填写内容格式不正确，请检查后重试。";
                } catch (Exception ignored) { }
                throw new IOException(detail);
            }
            return data;
        }
    }
    String media(String path) {
        if (path.startsWith("/mini-api/assets/")) return base.substring(0, base.length() - 9) + path;
        if (path.startsWith("https://")) return path;
        return "";
    }
    static JSONObject object(Object... pairs) {
        JSONObject result = new JSONObject();
        try { for (int i = 0; i < pairs.length; i += 2) result.put((String) pairs[i], pairs[i + 1]); }
        catch (Exception e) { throw new IllegalArgumentException(e); }
        return result;
    }
    private SecretKey key() throws Exception {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        if (!store.containsAlias("guide-session")) {
            KeyGenerator generator = KeyGenerator.getInstance("AES", "AndroidKeyStore");
            generator.init(new KeyGenParameterSpec.Builder("guide-session", KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
            generator.generateKey();
        }
        return (SecretKey) store.getKey("guide-session", null);
    }
    private String encrypt(String value) {
        try {
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.ENCRYPT_MODE, key());
            return Base64.encodeToString(cipher.getIV(), Base64.NO_WRAP) + "." +
                    Base64.encodeToString(cipher.doFinal(value.getBytes(java.nio.charset.StandardCharsets.UTF_8)), Base64.NO_WRAP);
        } catch (Exception e) { return ""; }
    }
    private String decrypt(String value) {
        try {
            String[] parts = value.split("\\.");
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE, key(), new GCMParameterSpec(128, Base64.decode(parts[0], Base64.NO_WRAP)));
            return new String(cipher.doFinal(Base64.decode(parts[1], Base64.NO_WRAP)), java.nio.charset.StandardCharsets.UTF_8);
        } catch (Exception e) { return ""; }
    }
    void close() { http.dispatcher().cancelAll(); workers.shutdownNow(); }
}
