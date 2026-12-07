const api = require("./api");
let recorderOwner = null;

class PcmPlayer {
  constructor(platform) {
    if (!platform.createWebAudioContext)
      throw new Error("当前微信不支持流式语音，请升级微信后重试。");
    this.platform = platform;
    this.context = platform.createWebAudioContext();
    this.nodes = new Set();
    this.next = 0;
    this.carry = null;
    this.closed = false;
  }
  async resume() {
    await this.context.resume();
  }
  queued() {
    return this.closed ? 0 : Math.max(0, this.next - this.context.currentTime);
  }
  add(encoded, rate) {
    if (this.closed) return;
    if (rate !== 24000 || encoded.length > 100000)
      throw new Error("语音数据格式异常，请重新拨打。");
    let bytes = new Uint8Array(this.platform.base64ToArrayBuffer(encoded));
    if (this.carry !== null) {
      const joined = new Uint8Array(bytes.length + 1);
      joined[0] = this.carry;
      joined.set(bytes, 1);
      bytes = joined;
      this.carry = null;
    }
    if (bytes.length % 2) {
      this.carry = bytes[bytes.length - 1];
      bytes = bytes.subarray(0, bytes.length - 1);
    }
    if (!bytes.length) return;
    if (this.queued() > 14)
      throw new Error("网络或音频播放延迟过高，请结束后重拨。");
    const buffer = this.context.createBuffer(1, bytes.length / 2, rate),
      channel = buffer.getChannelData(0);
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    for (let i = 0; i < channel.length; i++)
      channel[i] = view.getInt16(i * 2, true) / 32768;
    const source = this.context.createBufferSource();
    source.buffer = buffer;
    source.connect(this.context.destination);
    source.onended = () => {
      this.nodes.delete(source);
      try {
        source.disconnect();
      } catch (_) {}
    };
    this.nodes.add(source);
    const start = Math.max(this.context.currentTime + 0.035, this.next);
    source.start(start);
    this.next = start + buffer.duration;
  }
  clear() {
    for (const node of this.nodes) {
      try {
        node.stop();
        node.disconnect();
      } catch (_) {}
    }
    this.nodes.clear();
    this.carry = null;
    if (!this.closed) this.next = this.context.currentTime;
  }
  close() {
    if (this.closed) return;
    this.clear();
    this.closed = true;
    try {
      const promise = this.context.close();
      if (promise && promise.catch) promise.catch(() => {});
    } catch (_) {}
  }
}

class VoiceCall {
  constructor(options = {}) {
    this.wx = options.platform || wx;
    this.api = options.api || api;
    this.changed = options.changed || (() => {});
    this.transcript = options.transcript || (() => {});
    this.closed = false;
    this.open = false;
    this.ready = false;
    this.muted = false;
    this.replyInFlight = false;
    this.serverListening = false;
    this.turnDone = false;
    this.turn = 0;
    this.blockedTurn = -1;
    this.pendingBytes = 0;
  }
  state(phase, text) {
    if (this.closed && !["ended", "error"].includes(phase)) return;
    this.changed({
      phase,
      status: text,
      muted: this.muted,
      ready: this.ready && !this.closed,
      canInterrupt:
        this.replyInFlight || !!(this.player && this.player.queued() > 0),
      seconds: this.started
        ? Math.floor((Date.now() - this.started) / 1000)
        : 0,
    });
  }
  async start() {
    this.state("connecting", "正在连接语音服务…");
    this.deadline = setTimeout(
      () => this.fail("连接超时，请检查网络及语音服务后重试。"),
      25000,
    );
    try {
      if (this.api.mode !== "live")
        throw new Error("当前为离线体验，请先连接景区后台后拨打实时语音通话。");
      if (!this.api.token())
        throw new Error("请先登录景区账号，再拨打语音通话。");
      await this.api.privacy();
      if (this.closed) return;
      await new Promise((resolve, reject) =>
        this.wx.authorize({
          scope: "scope.record",
          success: resolve,
          fail: () =>
            reject(
              new Error("未取得麦克风权限，请在小程序设置中允许录音后重试。"),
            ),
        }),
      );
      if (this.closed) return;
      this.player = new PcmPlayer(this.wx);
      await this.player.resume();
      if (this.closed) return;
      const ticket = await this.api.request("/voice/calls", {
        method: "POST",
        timeout: 20000,
      });
      this.ticket = ticket.token;
      if (this.closed) {
        this.api
          .request("/voice/end", {
            method: "POST",
            data: { token: this.ticket },
          })
          .catch(() => {});
        return;
      }
      this.changed({ avatar: ticket.avatar, language: ticket.language });
      this.socket = this.wx.connectSocket({
        url: this.api.voiceUrl(),
        timeout: 15000,
        fail: () =>
          this.fail("无法建立语音连接，请检查服务器和Socket合法域名。"),
      });
      this.socket.onOpen(() => {
        if (this.closed) {
          this.socket.close();
          return;
        }
        this.open = true;
        this.send({ type: "authenticate", token: this.ticket });
      });
      this.socket.onMessage((event) => {
        if (this.closed) return;
        this.lastServer = Date.now();
        try {
          this.message(JSON.parse(event.data));
        } catch (error) {
          this.fail(error.message || "通话数据异常，请重新拨打。");
        }
      });
      this.socket.onError(() =>
        this.fail("语音连接失败，请检查网络及服务器后重试。"),
      );
      this.socket.onClose(() => {
        if (!this.closed) this.fail("语音连接已断开，请重新拨打。");
      });
    } catch (error) {
      this.fail(error.message || "暂时无法开始通话，请重试。");
    }
  }
  send(value) {
    if (this.closed || !this.open || !this.socket) return;
    const size =
      Object.prototype.toString.call(value) === "[object ArrayBuffer]"
        ? value.byteLength
        : 0;
    this.pendingBytes += size;
    if (this.pendingBytes > 256000) {
      this.fail("网络发送延迟过高，请结束后重拨。");
      return;
    }
    try {
      this.socket.send({
        data: size ? value : JSON.stringify(value),
        success: () => {
          this.pendingBytes = Math.max(0, this.pendingBytes - size);
        },
        fail: () => this.fail("音频发送失败，请检查网络后重拨。"),
      });
    } catch (_) {
      this.fail("语音连接已中断，请重新拨打。");
    }
  }
  message(message) {
    const type = message.type;
    if (type === "ready") {
      clearTimeout(this.deadline);
      this.ready = true;
      this.serverListening = true;
      this.started = Date.now();
      this.lastServer = Date.now();
      this.ticker = setInterval(() => this.tick(), 500);
      this.installRecorder();
      this.recordingWanted = true;
      this.startRecording();
      this.state("listening", "正在聆听，您可以直接说话");
    } else if (type === "error")
      this.fail(message.text || "语音服务暂时不可用，请重新拨打。");
    else if (type === "hearing" && !this.replyInFlight)
      this.transcript({ type: "hearing", text: message.text });
    else if (type === "user") {
      this.turn = message.turn;
      this.blockedTurn = -1;
      this.turnDone = false;
      this.replyInFlight = true;
      this.serverListening = false;
      this.send({ type: "mute", muted: true });
      this.transcript({ type: "user", turn: this.turn, text: message.text });
      this.state("thinking", "正在思考…");
    } else if (
      type === "assistant" &&
      message.turn === this.turn &&
      message.turn !== this.blockedTurn
    ) {
      this.transcript({
        type: "assistant",
        turn: this.turn,
        text: message.text,
      });
    } else if (
      type === "audio" &&
      message.turn === this.turn &&
      message.turn !== this.blockedTurn
    ) {
      this.player.add(message.data, message.rate);
      this.playbackReleaseAt = Date.now() + this.player.queued() * 1000 + 250;
      this.state("speaking", "数字人正在回答");
    } else if (type === "interrupted") {
      this.player.clear();
      this.playbackReleaseAt = 0;
      this.replyInFlight = false;
      this.turnDone = true;
      this.listen();
    } else if (type === "turn_done") {
      if (message.turn === this.turn) {
        this.turnDone = true;
        this.listen();
      }
      this.sync().catch(() => {});
    } else if (type === "microphone") {
      this.serverListening = !message.muted;
      if (!this.replyInFlight)
        this.state(
          this.muted ? "muted" : "listening",
          this.muted ? "麦克风已关闭" : "正在聆听，您可以直接说话",
        );
    }
  }
  tick() {
    if (this.closed) return;
    const now = Date.now();
    if (now - this.lastServer > 35000) {
      this.fail("网络长时间无响应，请重新拨打。");
      return;
    }
    if (!this.lastPing || now - this.lastPing >= 10000) {
      this.lastPing = now;
      this.send({ type: "ping" });
    }
    this.send({ type: "playback", queued: this.player.queued() });
    this.listen();
    const phase = this.muted
      ? "muted"
      : this.player.queued() > 0.05
        ? "speaking"
        : this.replyInFlight
          ? "thinking"
          : "listening";
    const text = {
      muted: "麦克风已关闭",
      speaking: "数字人正在回答",
      thinking: "正在思考…",
      listening: "正在聆听，您可以直接说话",
    }[phase];
    this.state(phase, text);
  }
  listen() {
    if (
      !this.turnDone ||
      this.player.queued() > 0 ||
      Date.now() < (this.playbackReleaseAt || 0)
    )
      return;
    const resume = this.replyInFlight;
    this.replyInFlight = false;
    if (resume && !this.muted) {
      this.serverListening = false;
      this.send({ type: "mute", muted: false });
    }
  }
  interrupt() {
    if (!this.ready || this.closed) return;
    this.blockedTurn = this.turn;
    this.turnDone = true;
    this.replyInFlight = false;
    this.player.clear();
    this.playbackReleaseAt = 0;
    this.send({ type: "interrupt" });
    if (!this.muted) {
      this.serverListening = false;
      this.send({ type: "mute", muted: false });
    }
    this.state(
      this.muted ? "muted" : "listening",
      this.muted ? "麦克风已关闭" : "已打断，请继续说话",
    );
  }
  toggleMute() {
    if (!this.ready || this.closed) return;
    this.muted = !this.muted;
    this.recordingWanted = !this.muted;
    if (this.muted) {
      this.serverListening = false;
      this.send({ type: "mute", muted: true });
      try {
        this.recorder.stop();
      } catch (_) {}
    } else {
      this.startRecording();
      if (!this.replyInFlight) this.send({ type: "mute", muted: false });
    }
    this.state(
      this.muted ? "muted" : "listening",
      this.muted ? "麦克风已关闭" : "麦克风已打开",
    );
  }
  installRecorder() {
    if (recorderOwner && recorderOwner !== this)
      throw new Error("麦克风尚未释放，请稍后重试。");
    recorderOwner = this;
    this.recorder = this.wx.getRecorderManager();
    this.handlers = {
      Start: () => {
        this.recording = true;
        this.recorderStarting = false;
        if (this.closed || !this.recordingWanted) this.recorder.stop();
      },
      FrameRecorded: (event) => {
        if (
          !this.closed &&
          this.ready &&
          !this.muted &&
          !this.replyInFlight &&
          this.serverListening &&
          event.frameBuffer.byteLength
        )
          this.send(event.frameBuffer);
      },
      Stop: (event) => {
        this.recording = false;
        this.recorderStarting = false;
        if (event && event.tempFilePath) {
          try {
            this.wx
              .getFileSystemManager()
              .unlink({ filePath: event.tempFilePath, fail: () => {} });
          } catch (_) {}
        }
        if (this.closed) this.releaseRecorder();
        else if (this.recordingWanted)
          this.restartTimer = setTimeout(() => this.startRecording(), 120);
      },
      Error: () => {
        this.recording = false;
        this.recorderStarting = false;
        if (this.closed) this.releaseRecorder();
        else this.fail("录音失败，请检查麦克风权限或使用手机微信重试。");
      },
      InterruptionBegin: () =>
        this.fail("录音被电话或其它应用中断，请结束后重新拨打。"),
    };
    for (const [event, handler] of Object.entries(this.handlers))
      if (this.recorder["on" + event]) this.recorder["on" + event](handler);
  }
  startRecording() {
    if (
      this.closed ||
      !this.recordingWanted ||
      this.recording ||
      this.recorderStarting
    )
      return;
    this.recorderStarting = true;
    try {
      this.recorder.start({
        duration: 600000,
        sampleRate: 16000,
        numberOfChannels: 1,
        format: "PCM",
        frameSize: 4,
        audioSource: "auto",
      });
    } catch (_) {
      this.recorderStarting = false;
      this.fail("无法开启录音，请检查麦克风权限后重试。");
    }
  }
  releaseRecorder() {
    if (this.handlers && this.recorder) {
      for (const [event, handler] of Object.entries(this.handlers))
        if (this.recorder["off" + event]) this.recorder["off" + event](handler);
    }
    this.handlers = null;
    if (recorderOwner === this) recorderOwner = null;
  }
  async sync() {
    if (this.ticket)
      return this.api.request("/voice/sync", {
        method: "POST",
        timeout: 5000,
        data: { token: this.ticket },
      });
  }
  fail(text) {
    if (this.closed) return;
    this.close().catch(() => {});
    this.state("error", text);
  }
  close() {
    if (this.closing) return this.closing;
    this.closed = true;
    this.ready = false;
    this.recordingWanted = false;
    this.replyInFlight = false;
    if (this.open && this.socket) {
      try {
        this.socket.send({
          data: JSON.stringify({ type: "end" }),
          fail: () => {},
        });
      } catch (_) {}
    }
    clearTimeout(this.deadline);
    clearTimeout(this.restartTimer);
    clearInterval(this.ticker);
    if (this.player) this.player.close();
    if (this.recorder) {
      try {
        this.recorder.stop();
      } catch (_) {}
      if (!this.recording && !this.recorderStarting) this.releaseRecorder();
    }
    if (this.socket) {
      try {
        this.socket.close({ code: 1000, reason: "user ended call" });
      } catch (_) {}
    }
    this.open = false;
    this.closing = (async () => {
      if (this.ticket) {
        try {
          const ended = await this.api.request("/voice/end", {
            method: "POST",
            timeout: 7000,
            data: { token: this.ticket },
          });
          if (!ended.closed)
            await new Promise((resolve) => setTimeout(resolve, 500));
          await this.sync();
        } catch (_) {}
      }
    })();
    return this.closing;
  }
}
module.exports = {
  VoiceCall,
  PcmPlayer,
  isRecorderBusy: () => !!recorderOwner,
};
