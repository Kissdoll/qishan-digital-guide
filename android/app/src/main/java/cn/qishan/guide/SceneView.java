package cn.qishan.guide;

import android.content.Context;
import android.net.Uri;
import android.webkit.*;
import org.json.JSONObject;
import java.io.ByteArrayInputStream;
import java.util.function.Consumer;
import okhttp3.Request;
import okhttp3.Response;

/** Local, isolated map and Live2D canvases. No JavaScript-to-Java bridge. */
final class SceneView extends WebView {
    private static final String HOST = "guide.local";
    String afterRender = "";
    final WebViewClient client;
    SceneView(Context context, Api api, String document, JSONObject data, boolean offline, Consumer<String> spot) {
        super(context);
        getSettings().setJavaScriptEnabled(true);
        getSettings().setAllowFileAccess(false);
        getSettings().setAllowContentAccess(false);
        getSettings().setDomStorageEnabled(false);
        getSettings().setMediaPlaybackRequiresUserGesture(true);
        setBackgroundColor(Ui.BACKGROUND);
        client = new WebViewClient() {
            @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (!HOST.equals(uri.getHost())) {
                    if ("https".equals(uri.getScheme()) && "tile.openstreetmap.org".equals(uri.getHost())) return null;
                    return empty();
                }
                try {
                    String path = uri.getPath();
                    if (path == null || path.contains("..")) return empty();
                    String asset = path.substring(1);
                    if (asset.equals("avatar")) {
                        String name = uri.getQueryParameter("name");
                        if (name == null) return empty();
                        String remote = api.base() + "/mobile/avatars/image?name=" + java.net.URLEncoder.encode(name, "UTF-8");
                        try (Response response = api.http.newCall(new Request.Builder().url(remote).build()).execute()) {
                            if (!response.isSuccessful() || response.body() == null) return empty();
                            return new WebResourceResponse("image/jpeg", null, new ByteArrayInputStream(response.body().bytes()));
                        }
                    }
                    if (asset.startsWith("remote/")) {
                        if (offline) return empty();
                        String remote = api.media("/mini-api/assets/" + asset.substring(7));
                        try (Response response = api.http.newCall(new Request.Builder().url(remote).build()).execute()) {
                            if (!response.isSuccessful() || response.body() == null) return empty();
                            return new WebResourceResponse(response.header("Content-Type", "image/jpeg"), null,
                                    new ByteArrayInputStream(response.body().bytes()));
                        }
                    }
                    if (asset.startsWith("assets/")) asset = asset.substring(7);
                    String mime = asset.endsWith(".html") ? "text/html" : asset.endsWith(".js") ? "application/javascript"
                            : asset.endsWith(".css") ? "text/css" : asset.endsWith(".json") ? "application/json"
                            : asset.endsWith(".png") ? "image/png" : asset.endsWith(".jpg") ? "image/jpeg" : "application/octet-stream";
                    return new WebResourceResponse(mime, "UTF-8", context.getAssets().open(asset));
                } catch (Exception e) { return empty(); }
            }
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if ("guide".equals(uri.getScheme()) && "spot".equals(uri.getHost()) && spot != null) {
                    String id = uri.getLastPathSegment();
                    if (id != null) spot.accept(id);
                }
                return true;
            }
            @Override public void onPageFinished(WebView view, String url) {
                if (url.equals("https://" + HOST + "/" + document))
                    evaluateJavascript("Promise.resolve(window.render(" + data + "," + offline + ")).then(()=>{" + afterRender + "})", null);
            }
        };
        setWebViewClient(client);
        loadUrl("https://" + HOST + "/" + document);
    }
    private static WebResourceResponse empty() { return new WebResourceResponse("text/plain", "UTF-8", new ByteArrayInputStream(new byte[0])); }
    void mouth(float level) { evaluateJavascript("window.mouth&&window.mouth(" + level + ")", null); }
}
