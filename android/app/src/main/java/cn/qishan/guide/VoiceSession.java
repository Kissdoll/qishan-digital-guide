package cn.qishan.guide;

import android.media.*;
import android.media.audiofx.AcousticEchoCanceler;
import android.util.Base64;
import org.json.JSONObject;
import java.util.Arrays;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.atomic.AtomicLong;
import okhttp3.*;
import okio.ByteString;

/** 16 kHz mono PCM capture and 24 kHz streaming playback using the existing protocol. */
final class VoiceSession extends WebSocketListener {
    interface Listener {
        void state(String message);
        void transcript(String role, int turn, String text);
        void mouth(float level);
        void ended(String error);
        default void synced(String error) { }
    }
    private final Api api;
    private final Listener listener;
    private final String access;
    private final long identity;
    private final ArrayBlockingQueue<byte[]> queue = new ArrayBlockingQueue<>(160);
    private final AtomicLong remaining = new AtomicLong();
    private volatile boolean closed, ready, muted, replying, listening, done;
    private volatile int turn = -1, blocked = -2, playbackGeneration;
    private volatile long lastServer = System.currentTimeMillis(), started;
    private volatile String ticket = "";
    private volatile boolean requestingTicket;
    private boolean finalizing;
    private WebSocket socket;
    private AudioRecord recorder;
    private AudioTrack player;
    private AcousticEchoCanceler echo;
    private byte carry;
    private boolean hasCarry;
    private final Runnable tick = new Runnable() {
        @Override public void run() {
            if (closed) return;
            if (api.identity() != identity) { close("登录状态已变化，请重新拨打。"); return; }
            if (System.currentTimeMillis() - lastServer > 35000) { close("语音连接超时，请重新拨打。"); return; }
            if (!ready && System.currentTimeMillis() - started > 25000) { close("连接超时，请检查语音服务。"); return; }
            send(Api.object("type", "ping"));
            send(Api.object("type", "playback", "queued", remaining.get() / 48000.0));
            if (done && replying && remaining.get() == 0) {
                replying = false;
                if (!muted) send(Api.object("type", "mute", "muted", false));
            }
            if (ready) state((muted ? "麦克风已关闭" : replying ? "数字人正在回答" : "正在聆听")
                    + " · " + ((System.currentTimeMillis() - started) / 1000) + "秒");
            api.main.postDelayed(this, 1000);
        }
    };
    VoiceSession(Api api, Listener listener) {
        this.api = api;
        this.listener = listener;
        this.access = api.token();
        this.identity = api.identity();
    }
    void start() {
        started = System.currentTimeMillis();
        requestingTicket = true;
        state("正在连接语音服务…");
        api.main.postDelayed(tick, 1000);
        api.async(() -> api.json("POST", "/voice/calls", null), (result, error) -> {
            if (result != null) ticket = result.optString("token");
            requestingTicket = false;
            if (error != null) { close(error); finishServer(); return; }
            if (closed || api.identity() != identity) { finishServer(); return; }
            String url = api.base().replaceFirst("^http", "ws") + "/voice/ws";
            socket = api.http.newWebSocket(new Request.Builder().url(url).build(), this);
        });
    }
    @Override public void onOpen(WebSocket socket, Response response) {
        if (closed) { socket.close(1000, "ended"); return; }
        socket.send(Api.object("type", "authenticate", "token", ticket).toString());
    }
    @Override public void onMessage(WebSocket socket, String text) {
        if (closed) return;
        lastServer = System.currentTimeMillis();
        try {
            JSONObject message = new JSONObject(text);
            String type = message.optString("type");
            int messageTurn = message.optInt("turn", -1);
            switch (type) {
                case "ready":
                    startAudio();
                    ready = true;
                    listening = true;
                    started = System.currentTimeMillis();
                    break;
                case "user":
                    turn = messageTurn;
                    blocked = -2;
                    replying = true;
                    done = false;
                    listening = false;
                    send(Api.object("type", "mute", "muted", true));
                    transcript("user", turn, message.optString("text"));
                    break;
                case "assistant":
                    if (messageTurn == turn && messageTurn != blocked)
                        transcript("assistant", turn, message.optString("text"));
                    break;
                case "audio":
                    if (messageTurn != turn || messageTurn == blocked) break;
                    if (message.optInt("rate") != 24000 || message.optString("data").length() > 100000)
                        throw new IllegalStateException("语音数据格式异常。");
                    byte[] data = Base64.decode(message.optString("data"), Base64.DEFAULT);
                    if (hasCarry) {
                        byte[] joined = new byte[data.length + 1];
                        joined[0] = carry;
                        System.arraycopy(data, 0, joined, 1, data.length);
                        data = joined;
                    }
                    hasCarry = data.length % 2 != 0;
                    if (hasCarry) { carry = data[data.length - 1]; data = Arrays.copyOf(data, data.length - 1); }
                    remaining.addAndGet(data.length);
                    if (remaining.get() > 48000 * 14 || !queue.offer(data)) throw new IllegalStateException("音频积压，请重新拨打。");
                    break;
                case "turn_done":
                    if (messageTurn == turn) done = true;
                    break;
                case "interrupted": break;
                case "microphone": listening = !message.optBoolean("muted"); break;
                case "hearing": transcript("hearing", turn, message.optString("text")); break;
                case "error": close(message.optString("text", "语音服务暂不可用。")); break;
                default: break;
            }
        } catch (Exception e) { close("语音处理失败，请检查麦克风和音频服务后重拨。"); }
    }
    @SuppressWarnings("MissingPermission")
    private synchronized void startAudio() {
        if (closed) return;
        int captureBuffer = Math.max(8192, AudioRecord.getMinBufferSize(16000, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT));
        recorder = new AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION, 16000,
                AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, captureBuffer);
        if (recorder.getState() != AudioRecord.STATE_INITIALIZED) throw new IllegalStateException("麦克风初始化失败。");
        if (AcousticEchoCanceler.isAvailable()) {
            echo = AcousticEchoCanceler.create(recorder.getAudioSessionId());
            if (echo != null) echo.setEnabled(true);
        }
        player = new AudioTrack.Builder().setAudioAttributes(new AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                .setAudioFormat(new AudioFormat.Builder().setSampleRate(24000).setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT).build())
                .setBufferSizeInBytes(Math.max(9600, AudioTrack.getMinBufferSize(24000, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT)))
                .setTransferMode(AudioTrack.MODE_STREAM).build();
        player.play();
        recorder.startRecording();
        new Thread(this::capture, "guide-capture").start();
        new Thread(this::play, "guide-playback").start();
    }
    private void capture() {
        byte[] data = new byte[3200];
        try {
            while (!closed) {
                int count = recorder.read(data, 0, data.length);
                if (count < 0) throw new IllegalStateException();
                if (count > 0 && ready && !muted && !replying && listening && socket != null) {
                    if (socket.queueSize() > 256000 || !socket.send(ByteString.of(data, 0, count)))
                        throw new IllegalStateException();
                }
            }
        } catch (Exception e) { if (!closed) close("麦克风或网络已中断，请重新拨打。"); }
    }
    private void play() {
        try {
            while (!closed) {
                byte[] data = queue.poll(300, java.util.concurrent.TimeUnit.MILLISECONDS);
                if (data == null) continue;
                int generation = playbackGeneration;
                int offset = 0;
                while (!closed && offset < data.length && generation == playbackGeneration) {
                    int size = Math.min(960, data.length - offset);
                    int written = player.write(data, offset, size, AudioTrack.WRITE_BLOCKING);
                    if (written < 0) throw new IllegalStateException();
                    if (written == 0) continue;
                    double energy = 0;
                    for (int i = offset; i + 1 < offset + written; i += 2) {
                        short sample = (short) ((data[i] & 255) | (data[i + 1] << 8));
                        energy += (double) sample * sample;
                    }
                    float mouth = (float) Math.min(1, Math.sqrt(energy / Math.max(1, written / 2)) / 8000);
                    api.main.post(() -> { if (!closed) listener.mouth(mouth); });
                    Thread.sleep(Math.max(1, written * 1000L / 48000));
                    if (generation == playbackGeneration) remaining.updateAndGet(value -> Math.max(0, value - written));
                    offset += written;
                }
            }
        } catch (Exception e) { if (!closed) close("音频播放失败，请重新拨打。"); }
    }
    void mute() {
        if (!isReady()) return;
        muted = !muted;
        listening = false;
        send(Api.object("type", "mute", "muted", muted || replying));
    }
    boolean isReady() { return ready && !closed; }
    boolean isMuted() { return muted; }
    synchronized void interrupt() {
        if (closed || !ready) return;
        blocked = turn;
        playbackGeneration++;
        queue.clear();
        remaining.set(0);
        hasCarry = false;
        if (player != null) { player.pause(); player.flush(); player.play(); }
        replying = false;
        done = true;
        listening = false;
        send(Api.object("type", "interrupt"));
        send(Api.object("type", "mute", "muted", muted));
        api.main.post(() -> listener.mouth(0));
    }
    private void send(JSONObject data) { if (!closed && socket != null) socket.send(data.toString()); }
    private void state(String text) { api.main.post(() -> { if (!closed) listener.state(text); }); }
    private void transcript(String role, int id, String text) {
        api.main.post(() -> { if (!closed) listener.transcript(role, id, text); });
    }
    @Override public void onFailure(WebSocket socket, Throwable error, Response response) { close("语音连接失败，请检查网络后重拨。"); }
    @Override public void onClosed(WebSocket socket, int code, String reason) { if (!closed) close("通话已断开。"); }
    synchronized void close(String error) {
        if (closed) return;
        closed = true;
        api.main.removeCallbacks(tick);
        if (socket != null) { socket.send(Api.object("type", "end").toString()); socket.close(1000, "ended"); }
        if (recorder != null) { try { recorder.stop(); } catch (Exception ignored) { } recorder.release(); }
        if (echo != null) echo.release();
        if (player != null) { try { player.pause(); player.flush(); } catch (Exception ignored) { } player.release(); }
        queue.clear();
        api.main.post(() -> { listener.mouth(0); listener.ended(error); });
        finishServer();
    }
    private synchronized void finishServer() {
        if (requestingTicket || finalizing) return;
        finalizing = true;
        if (ticket.isEmpty() || api.identity() != identity || !api.token().equals(access)) {
            api.main.post(() -> listener.synced(null));
            return;
        }
        String ownedTicket = ticket;
        api.async(() -> {
            JSONObject result = api.json("POST", "/voice/end", Api.object("token", ownedTicket));
            for (int retry = 0; !result.optBoolean("closed") && retry < 3; retry++) {
                Thread.sleep(400);
                result = api.json("POST", "/voice/end", Api.object("token", ownedTicket));
            }
            api.json("POST", "/voice/sync", Api.object("token", ownedTicket));
            return true;
        }, (value, error) -> listener.synced(error));
    }
}
