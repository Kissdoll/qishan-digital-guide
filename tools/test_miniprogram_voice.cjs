const fs = require("node:fs"),
  path = require("node:path"),
  vm = require("node:vm"),
  assert = require("node:assert/strict");
let now = 1000,
  sequence = 0;
const timers = new Map();
const later = (callback) => {
  const id = ++sequence;
  timers.set(id, callback);
  return id;
};
const moduleObject = { exports: {} };
vm.runInNewContext(
  fs.readFileSync(
    path.join(__dirname, "../miniprogram/utils/voice-call.js"),
    "utf8",
  ),
  {
    module: moduleObject,
    require: () => ({}),
    ArrayBuffer,
    Uint8Array,
    DataView,
    Date: { now: () => now },
    setInterval: later,
    setTimeout: later,
    clearTimeout: (id) => timers.delete(id),
    clearInterval: (id) => timers.delete(id),
  },
);
const { VoiceCall, PcmPlayer, isRecorderBusy } = moduleObject.exports;
class Audio {
  constructor() {
    this.currentTime = 0;
    this.destination = {};
    this.buffers = [];
    this.sources = [];
  }
  resume() {
    return Promise.resolve();
  }
  createBuffer(channels, length, rate) {
    const samples = new Float32Array(length);
    const b = { duration: length / rate, getChannelData: () => samples };
    this.buffers.push(samples);
    return b;
  }
  createBufferSource() {
    const source = {
      connect() {},
      disconnect() {},
      start(time) {
        source.startTime = time;
      },
      stop() {
        source.stopped = true;
      },
    };
    this.sources.push(source);
    return source;
  }
  close() {
    this.closed = true;
    return Promise.resolve();
  }
}
function platform(options = {}) {
  const handlers = {},
    socketHandlers = {},
    sent = [],
    deleted = [];
  const recorder = {
    starts: [],
    stops: 0,
    recording: false,
    start(value) {
      this.starts.push(value);
      if (options.startFailure) throw new Error("device unavailable");
      if (!options.delayed) {
        this.recording = true;
        handlers.Start && handlers.Start();
      }
    },
    stop() {
      this.stops++;
      if (this.recording) {
        this.recording = false;
        handlers.Stop &&
          handlers.Stop({ tempFilePath: "wxfile://own-recording.pcm" });
      }
    },
  };
  for (const event of [
    "Start",
    "Stop",
    "FrameRecorded",
    "Error",
    "InterruptionBegin",
  ]) {
    recorder["on" + event] = (handler) => (handlers[event] = handler);
    recorder["off" + event] = (handler) => {
      if (handlers[event] === handler) delete handlers[event];
    };
  }
  const socket = {
    send(value) {
      if (options.sendFailure) {
        value.fail && value.fail();
        return;
      }
      sent.push(value.data);
      value.success && value.success();
    },
    close() {
      socket.closed = true;
    },
  };
  for (const event of ["Open", "Message", "Close", "Error"])
    socket["on" + event] = (handler) => (socketHandlers[event] = handler);
  const contexts = [];
  return {
    handlers,
    socketHandlers,
    sent,
    deleted,
    recorder,
    socket,
    contexts,
    authorize(value) {
      options.deny ? value.fail() : value.success();
    },
    createWebAudioContext() {
      const ctx = new Audio();
      contexts.push(ctx);
      return ctx;
    },
    getRecorderManager: () => recorder,
    getFileSystemManager: () => ({
      unlink: ({ filePath }) => deleted.push(filePath),
    }),
    base64ToArrayBuffer(text) {
      const b = Buffer.from(text, "base64");
      return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength);
    },
    connectSocket: () => socket,
  };
}
function api(mode = "live") {
  const calls = [];
  return {
    mode,
    calls,
    token: () => "private-bearer",
    voiceUrl: () => "wss://example.test/mini-api/voice/ws",
    privacy: async () => {},
    async request(url, options) {
      calls.push({ url, options });
      return url === "/voice/calls"
        ? {
            token: "one-use-ticket",
            avatar: "导游小灵（Live2D 实时）",
            language: "zh-CN",
          }
        : { closed: true, items: [] };
    },
  };
}
function message(w, value) {
  w.socketHandlers.Message({ data: JSON.stringify(value) });
}
async function connected(options = {}) {
  const w = platform(options),
    a = api(),
    states = [];
  const call = new VoiceCall({
    platform: w,
    api: a,
    changed: (value) => states.push(value),
  });
  await call.start();
  assert.equal(w.recorder.starts.length, 0);
  w.socketHandlers.Open();
  message(w, { type: "ready" });
  return { w, a, call, states };
}
(async () => {
  const audioPlatform = platform(),
    player = new PcmPlayer(audioPlatform);
  player.add(Buffer.from([0]).toString("base64"), 24000);
  assert.equal(audioPlatform.contexts[0].buffers.length, 0);
  player.add(Buffer.from([128, 0, 64]).toString("base64"), 24000);
  assert.equal(audioPlatform.contexts[0].buffers[0][0], -1);
  assert.equal(audioPlatform.contexts[0].buffers[0][1], 0.5);
  player.close();
  assert.equal(player.queued(), 0);
  const { w, a, call } = await connected();
  assert.equal(w.recorder.starts[0].format, "PCM");
  assert.equal(w.recorder.starts[0].sampleRate, 16000);
  assert.ok(isRecorderBusy());
  w.handlers.FrameRecorded({ frameBuffer: new ArrayBuffer(4096) });
  assert.ok(w.sent.some((value) => value instanceof ArrayBuffer));
  const sent = w.sent.length;
  message(w, { type: "user", turn: 1, text: "介绍山门" });
  w.handlers.FrameRecorded({ frameBuffer: new ArrayBuffer(4096) });
  assert.equal(w.sent.length, sent + 1);
  message(w, {
    type: "audio",
    turn: 1,
    rate: 24000,
    data: Buffer.alloc(4800).toString("base64"),
  });
  message(w, { type: "turn_done", turn: 1 });
  assert.equal(call.replyInFlight, true);
  w.contexts[0].currentTime = 1;
  now += 1500;
  call.tick();
  assert.equal(call.replyInFlight, false);
  assert.ok(
    w.sent.some(
      (value) =>
        typeof value === "string" &&
        JSON.parse(value).type === "mute" &&
        !JSON.parse(value).muted,
    ),
  );
  call.toggleMute();
  assert.equal(call.muted, true);
  assert.equal(w.recorder.recording, false);
  call.toggleMute();
  assert.equal(w.recorder.recording, true);
  message(w, { type: "user", turn: 2, text: "继续" });
  call.interrupt();
  const count = w.contexts[0].sources.length;
  message(w, {
    type: "audio",
    turn: 2,
    rate: 24000,
    data: Buffer.alloc(100).toString("base64"),
  });
  assert.equal(w.contexts[0].sources.length, count);
  await call.close();
  assert.equal(w.recorder.recording, false);
  assert.equal(isRecorderBusy(), false);
  assert.ok(w.socket.closed);
  assert.ok(w.contexts[0].closed);
  assert.ok(w.deleted.length);
  assert.ok(a.calls.some((value) => value.url === "/voice/end"));
  assert.ok(a.calls.some((value) => value.url === "/voice/sync"));
  assert.equal(timers.size, 0);
  const delayed = await connected({ delayed: true });
  await delayed.call.close();
  assert.ok(isRecorderBusy());
  delayed.w.recorder.recording = true;
  delayed.w.handlers.Start();
  assert.equal(delayed.w.recorder.recording, false);
  assert.equal(isRecorderBusy(), false);
  const failed = await connected({ sendFailure: true });
  await failed.call.close();
  assert.ok(failed.call.closed);
  assert.equal(isRecorderBusy(), false);
  const startupFailure = await connected({ startFailure: true });
  await startupFailure.call.close();
  assert.ok(startupFailure.call.closed);
  assert.equal(isRecorderBusy(), false);
  assert.equal(timers.size, 0);
  const deniedPlatform = platform({ deny: true }),
    deniedStates = [];
  const denied = new VoiceCall({
    platform: deniedPlatform,
    api: api(),
    changed: (state) => deniedStates.push(state),
  });
  await denied.start();
  assert.equal(deniedPlatform.recorder.starts.length, 0);
  assert.equal(deniedStates.at(-1).phase, "error");
  const offline = new VoiceCall({ platform: platform(), api: api("demo") });
  await offline.start();
  assert.ok(offline.closed);
  assert.equal(timers.size, 0);
  console.log(
    "PASS: native PCM codec, streaming microphone/playback, echo gate, mute, interrupt, denied permission, delayed startup and teardown.",
  );
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
