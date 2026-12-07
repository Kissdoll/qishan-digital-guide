const api = require("../../utils/api");
const localContent = require("../../utils/scenic-content");
const voice = require("../../utils/voice-call");
const posters = {
  "导游小灵（Live2D 实时）": "/assets/guide/xiaoling.jpg",
  "千岁（Live2D 实时）": "/assets/guide/chitose-call.png",
  导游小艾: "/assets/guide/xiaoai.jpg",
  导游小翌: "/assets/guide/xiaoyi.jpg",
};
Page({
  data: {
    site: {},
    features: {},
    prompts: [],
    messages: [],
    text: "",
    busy: false,
    image: "",
    recording: false,
    error: "",
    scrollTarget: "",
    drawer: false,
    muted: false,
    settings: {},
    options: [],
    avatars: [],
    languages: [],
    voices: [],
    avatarIndex: 0,
    languageIndex: 0,
    voiceIndex: 0,
    poster: "/assets/guide/xiaoling.jpg",
    avatarName: "导游小灵",
    settingsChanged: false,
    savingSettings: false,
  },
  async onShow() {
    try {
      const sync = getApp().globalData.voiceSyncPending;
      if (sync) {
        await sync.catch(() => {});
        if (getApp().globalData.voiceSyncPending === sync)
          getApp().globalData.voiceSyncPending = null;
      }
      const boot = await getApp().loadBootstrap();
      this.setData({
        site: { ...boot.site, cover: api.media(boot.site.cover) },
        features: boot.features,
        prompts: ["有什么游览路线？", "开放时间是什么？", "游览时要注意什么？"],
      });
      this.applyCatalogue(boot.guide_catalog || localContent.guide_catalog);
      const identity = api.token();
      if (this.identity !== identity) {
        this.identity = identity;
        this.setData({ messages: [], text: "", image: "" });
      }
      if (identity) {
        const [chat, prefs] = await Promise.all([
          api.request("/chat"),
          api.request("/preferences"),
        ]);
        this.applyCatalogue(prefs);
        this.setData({
          messages: chat.items.map((m, i) => ({ ...m, id: "message-" + i })),
          scrollTarget: "message-" + (chat.items.length - 1),
        });
      }
      const askSpot = getApp().globalData.askSpot;
      if (askSpot) {
        getApp().globalData.askSpot = "";
        if (boot.spots.some((spot) => spot.name === askSpot))
          this.setData({ text: "请介绍一下" + askSpot });
      }
    } catch (e) {
      this.setData({ error: e.message });
    }
  },
  input(e) {
    this.setData({ text: e.detail.value });
  },
  applyCatalogue(catalogue) {
    if (!catalogue || !catalogue.options || !catalogue.options.length) return;
    this.setData({
      options: catalogue.options,
      avatars: catalogue.options.map((option) => option.avatar),
      settings: { ...(catalogue.settings || catalogue.defaults) },
      settingsChanged: false,
    });
    this.reconcileSettings();
  },
  reconcileSettings() {
    const settings = { ...this.data.settings };
    const avatarIndex = Math.max(
      0,
      this.data.options.findIndex(
        (option) => option.avatar === settings.avatar,
      ),
    );
    const option = this.data.options[avatarIndex];
    if (!option || !option.languages.length) return;
    const languageIndex = Math.max(
      0,
      option.languages.findIndex(
        (language) => language.value === settings.language,
      ),
    );
    const language = option.languages[languageIndex];
    const voiceIndex = Math.max(
      0,
      language.voices.findIndex((voice) => voice.value === settings.voice),
    );
    if (!language.voices[voiceIndex]) return;
    settings.avatar = option.avatar;
    settings.language = language.value;
    settings.voice = language.voices[voiceIndex].value;
    this.setData({
      settings,
      avatarIndex,
      languageIndex,
      voiceIndex,
      languages: option.languages,
      voices: language.voices,
      poster: posters[settings.avatar] || "",
      avatarName: settings.avatar.replace(/（.*$/, ""),
    });
  },
  pickSetting(e) {
    const field = e.currentTarget.dataset.field,
      index = Number(e.detail.value);
    const settings = { ...this.data.settings };
    if (field === "avatar") settings.avatar = this.data.avatars[index];
    if (field === "language")
      settings.language = this.data.languages[index].value;
    if (field === "voice") settings.voice = this.data.voices[index].value;
    this.setData({ settings, settingsChanged: true });
    this.reconcileSettings();
  },
  async saveSettings() {
    if (!api.requireLogin() || this.data.savingSettings) return;
    this.setData({ savingSettings: true });
    try {
      await api.request("/preferences", {
        method: "PUT",
        data: this.data.settings,
      });
      this.setData({ settingsChanged: false });
      wx.showToast({ title: "讲解设置已保存" });
    } catch (error) {
      api.showError(error);
    } finally {
      this.setData({ savingSettings: false });
    }
  },
  openMenu() {
    this.setData({ drawer: true });
  },
  closeMenu() {
    this.setData({ drawer: false });
  },
  navigate(e) {
    const page = e.currentTarget.dataset.page;
    this.closeMenu();
    if (page === "guide") return;
    if (page === "routes") return this.routes();
    if (["map", "reviews", "profile"].includes(page))
      wx.switchTab({ url: "/pages/" + page + "/index" });
  },
  profile() {
    wx.switchTab({ url: "/pages/profile/index" });
  },
  toggleMute() {
    this.setData({ muted: !this.data.muted });
    if (this.data.muted && this.audio) this.audio.stop();
  },
  async call() {
    if (this.data.busy || this.data.recording || this.data.savingSettings)
      return wx.showToast({
        title: "请先结束录音或等待当前回复",
        icon: "none",
      });
    if (api.mode === "live" && !api.requireLogin()) return;
    if (api.mode === "live" && this.data.settingsChanged) {
      await this.saveSettings();
      if (this.data.settingsChanged) return;
    }
    if (this.audio) this.audio.stop();
    getApp().globalData.callAppearance = {
      avatar: this.data.settings.avatar || "导游小灵（Live2D 实时）",
      poster: this.data.poster,
    };
    wx.navigateTo({ url: "/pages/voice-call/index" });
  },
  map() {
    wx.switchTab({ url: "/pages/map/index" });
  },
  routes() {
    wx.navigateTo({ url: "/pages/routes/index" });
  },
  prompt(e) {
    this.setData({ text: e.currentTarget.dataset.text });
  },
  featureInfo() {
    wx.showModal({
      title: "当前为离线体验",
      content:
        "现在可以浏览景区资料、地图与路线，并体验文字资料问答。连接景区后台后即可使用千问对话、看图提问及语音讲解。",
      showCancel: false,
    });
  },
  async send() {
    if (this.data.busy || !api.requireLogin()) return;
    if (!this.data.text.trim() && !this.data.image) return;
    this.setData({ busy: true, error: "" });
    try {
      let upload_id = "";
      if (this.data.image)
        upload_id = (await api.upload("/uploads/image", this.data.image))
          .upload_id;
      const text = this.data.text || "请介绍图片中的景点。";
      const result = await api.request("/chat", {
        method: "POST",
        data: { message: text, upload_id },
      });
      const messages = this.data.messages.concat([
        {
          role: "user",
          content: text,
          id: "message-" + Date.now(),
          image: this.data.image,
        },
        {
          role: "assistant",
          content: result.reply,
          id: "message-" + (Date.now() + 1),
        },
      ]);
      this.setData({
        messages,
        text: "",
        image: "",
        scrollTarget: messages[messages.length - 1].id,
      });
    } catch (e) {
      this.setData({ error: e.message });
    } finally {
      this.setData({ busy: false });
    }
  },
  async newChat() {
    if (!api.requireLogin()) return;
    try {
      await api.request("/chat", { method: "DELETE" });
      this.setData({ messages: [], image: "", text: "" });
    } catch (e) {
      api.showError(e);
    }
  },
  async chooseImage() {
    if (!this.data.features.image) return this.featureInfo();
    if (!api.requireLogin()) return;
    try {
      await api.privacy();
      const res = await new Promise((resolve, reject) =>
        wx.chooseMedia({
          count: 1,
          mediaType: ["image"],
          sizeType: ["compressed"],
          sourceType: ["album", "camera"],
          success: resolve,
          fail: reject,
        }),
      );
      this.setData({ image: res.tempFiles[0].tempFilePath });
    } catch (e) {
      if (!String(e.errMsg || "").includes("cancel")) api.showError(e);
    }
  },
  removeImage() {
    this.setData({ image: "" });
  },
  async record() {
    if (voice.isRecorderBusy && voice.isRecorderBusy())
      return api.showError(new Error("语音通话正在释放麦克风，请稍后再录音。"));
    if (!this.data.features.asr) return this.featureInfo();
    if (!api.requireLogin()) return;
    if (this.data.recording) {
      this.recorder.stop();
      return;
    }
    try {
      await api.privacy();
      if (!this.recorder) {
        const epoch = this.recordEpoch || 0;
        this.recorder = wx.getRecorderManager();
        this.onRecorded = async (r) => {
          if ((this.recordEpoch || 0) !== epoch) return;
          if (this.cancelRecording) {
            this.setData({ recording: false });
            return;
          }
          this.setData({ recording: false, busy: true });
          try {
            const out = await api.upload("/asr", r.tempFilePath);
            this.setData({ text: out.text });
          } catch (e) {
            api.showError(e);
          } finally {
            this.setData({ busy: false });
          }
        };
        this.onRecordError = () => {
          if ((this.recordEpoch || 0) !== epoch) return;
          this.setData({ recording: false });
          api.showError(new Error("未能录音，请检查微信的麦克风权限。"));
        };
        this.recorder.onStop(this.onRecorded);
        this.recorder.onError(this.onRecordError);
      }
      this.cancelRecording = false;
      this.recorder.start({
        duration: 60000,
        sampleRate: 16000,
        numberOfChannels: 1,
        format: "mp3",
        encodeBitRate: 48000,
      });
      this.setData({ recording: true });
    } catch (e) {
      api.showError(e);
    }
  },
  async speak(e) {
    if (this.data.muted)
      return wx.showToast({ title: "请先取消静音", icon: "none" });
    if (!this.data.features.tts) return this.featureInfo();
    if (!api.requireLogin()) return;
    try {
      wx.showLoading({ title: "正在合成语音" });
      const path = await api.speech(
        this.data.messages[e.currentTarget.dataset.index].content,
      );
      if (!this.audio) this.audio = wx.createInnerAudioContext();
      this.audio.src = path;
      this.audio.play();
    } catch (error) {
      api.showError(error);
    } finally {
      wx.hideLoading();
    }
  },
  history() {
    if (api.requireLogin())
      wx.navigateTo({ url: "/pages/records/index?kind=history" });
  },
  onHide() {
    this.recordEpoch = (this.recordEpoch || 0) + 1;
    if (this.audio) this.audio.stop();
    if (this.data.recording && this.recorder) {
      this.cancelRecording = true;
      this.recorder.stop();
    }
    if (this.recorder) {
      this.recorder.offStop(this.onRecorded);
      this.recorder.offError(this.onRecordError);
      this.recorder = null;
      this.setData({ recording: false });
    }
  },
  onUnload() {
    if (this.audio) this.audio.destroy();
    if (this.recorder) {
      this.recorder.offStop(this.onRecorded);
      this.recorder.offError(this.onRecordError);
    }
  },
});
