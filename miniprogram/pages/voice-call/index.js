const api = require("../../utils/api");
const { VoiceCall } = require("../../utils/voice-call");
const posters = {
  "导游小灵（Live2D 实时）": "/assets/guide/xiaoling-call.png",
  "千岁（Live2D 实时）": "/assets/guide/chitose-call.png",
  导游小艾: "/assets/guide/xiaoai.jpg",
  导游小翌: "/assets/guide/xiaoyi.jpg",
};
Page({
  data: {
    phase: "connecting",
    status: "正在连接语音服务…",
    duration: "00:00",
    ready: false,
    muted: false,
    canInterrupt: false,
    avatar: "导游小灵",
    poster: posters["导游小灵（Live2D 实时）"],
    items: [],
    hearing: "",
    scrollTarget: "",
    ending: false,
    demo: api.mode !== "live",
  },
  onLoad() {
    this.alive = true;
    const appearance = getApp().globalData.callAppearance;
    if (appearance)
      this.setData({
        avatar: appearance.avatar.replace(/（.*$/, ""),
        poster: posters[appearance.avatar] || appearance.poster,
      });
  },
  onReady() {
    this.start();
  },
  async start() {
    if (this.call && !this.call.closed) return;
    if (this.call) await this.call.close();
    if (!this.alive) return;
    this.setData({
      items: [],
      hearing: "",
      ending: false,
      ready: false,
      phase: "connecting",
      duration: "00:00",
    });
    this.call = new VoiceCall({
      changed: (state) => {
        if (!this.alive) return;
        const values = { ...state };
        if (Number.isFinite(state.seconds))
          values.duration =
            String(Math.floor(state.seconds / 60)).padStart(2, "0") +
            ":" +
            String(state.seconds % 60).padStart(2, "0");
        if (state.avatar) {
          values.avatar = state.avatar.replace(/（.*$/, "");
          values.poster = posters[state.avatar] || "";
        }
        this.setData(values);
      },
      transcript: (message) => this.updateTranscript(message),
    });
    await this.call.start();
  },
  updateTranscript(message) {
    if (!this.alive) return;
    if (message.type === "hearing") {
      this.setData({ hearing: message.text });
      return;
    }
    const role = message.type === "user" ? "user" : "assistant",
      id = role + "-" + message.turn;
    const items = this.data.items.slice();
    const index = items.findIndex((row) => row.id === id);
    const row = { id, role, content: message.text };
    if (index < 0) items.push(row);
    else items[index] = row;
    this.setData({ items: items.slice(-24), hearing: "", scrollTarget: id });
  },
  microphone() {
    if (this.call) this.call.toggleMute();
  },
  interrupt() {
    if (this.call) this.call.interrupt();
  },
  stop() {
    const pending = this.call ? this.call.close() : Promise.resolve();
    getApp().globalData.voiceSyncPending = pending;
    return pending;
  },
  async hangup() {
    if (this.data.ending) return;
    this.setData({
      ending: true,
      ready: false,
      phase: "ended",
      status: "通话已结束，正在同步记录…",
    });
    await this.stop();
    if (this.alive) wx.navigateBack();
  },
  setup() {
    wx.showModal({
      title: "连接真实语音服务",
      content:
        "请在电脑项目目录手动运行「小程序启动器/启用小程序实时语音通话.bat」，再回到开发者工具重新编译，登录网页端已有的游客账号。手机测试还需把接口地址改为电脑局域网地址或已配置的HTTPS域名。",
      showCancel: false,
    });
  },
  onHide() {
    this.stop();
    if (this.alive)
      this.setData({
        ready: false,
        phase: "ended",
        status: "通话已结束，点击重新拨打",
      });
  },
  onUnload() {
    this.alive = false;
    this.stop();
  },
});
