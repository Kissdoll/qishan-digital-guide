const api = require("../../utils/api");
Page({
  data: {
    user: null,
    error: "",
    showFeedback: false,
    rating: 0,
    comment: "",
    busy: false,
    showPreferences: false,
    settings: {},
    options: [],
    avatars: [],
    languages: [],
    voices: [],
    routes: [],
    avatarIndex: 0,
    languageIndex: 0,
    voiceIndex: 0,
    routeIndex: 0,
  },
  async onShow() {
    if (!api.token()) {
      this.setData({ user: null, showFeedback: false, showPreferences: false });
      return;
    }
    try {
      this.setData({ user: await api.request("/me"), error: "" });
    } catch (e) {
      this.setData({ user: null, error: e.message });
    }
  },
  login() {
    wx.navigateTo({ url: "/pages/login/index" });
  },
  records(e) {
    if (api.requireLogin())
      wx.navigateTo({
        url: "/pages/records/index?kind=" + e.currentTarget.dataset.kind,
      });
  },
  routes() {
    wx.navigateTo({ url: "/pages/routes/index" });
  },
  privacy() {
    wx.navigateTo({ url: "/pages/privacy/index" });
  },
  account() {
    if (api.requireLogin()) wx.navigateTo({ url: "/pages/account/index" });
  },
  feedback() {
    if (api.requireLogin())
      this.setData({
        showFeedback: !this.data.showFeedback,
        rating: 0,
        comment: "",
      });
  },
  score(e) {
    this.setData({ rating: e.detail.value });
  },
  input(e) {
    this.setData({ comment: e.detail.value });
  },
  async submit() {
    if (!api.requireLogin() || this.data.busy) return;
    if (!this.data.rating) return api.showError(new Error("请先选择评分。"));
    this.setData({ busy: true });
    try {
      const out = await api.request("/feedback", {
        method: "POST",
        data: { rating: this.data.rating, comment: this.data.comment },
      });
      wx.showModal({
        title: "提交结果",
        content: out.message,
        showCancel: false,
      });
      this.setData({ rating: 0, comment: "", showFeedback: false });
      this.onShow();
    } catch (e) {
      api.showError(e);
    } finally {
      this.setData({ busy: false });
    }
  },
  async logout() {
    try {
      await api.request("/auth/logout", { method: "POST" });
    } catch (e) {}
    api.saveToken("");
    this.setData({ user: null, showFeedback: false, showPreferences: false });
  },
  async preferences() {
    if (!api.requireLogin()) return;
    try {
      const [prefs, boot] = await Promise.all([
        api.request("/preferences"),
        getApp().loadBootstrap(),
      ]);
      const routes = [{ id: "none", name: "不设置默认路线" }].concat(
        boot.routes,
      );
      this.setData({
        options: prefs.options,
        avatars: prefs.options.map((o) => o.avatar),
        settings: prefs.settings,
        routes,
        showPreferences: true,
      });
      this.reconcile();
    } catch (e) {
      api.showError(e);
    }
  },
  reconcile() {
    let ai = this.data.options.findIndex(
      (o) => o.avatar === this.data.settings.avatar,
    );
    if (ai < 0) ai = 0;
    const option = this.data.options[ai];
    if (!option) return;
    const languages = option.languages;
    let li = languages.findIndex(
      (o) => o.value === this.data.settings.language,
    );
    if (li < 0) li = 0;
    const language = languages[li];
    if (!language) return;
    let vi = language.voices.findIndex(
      (o) => o.value === this.data.settings.voice,
    );
    if (vi < 0) vi = 0;
    this.setData({
      avatarIndex: ai,
      languageIndex: li,
      voiceIndex: vi,
      languages,
      voices: language.voices,
      routeIndex: Math.max(
        0,
        this.data.routes.findIndex((r) => r.id === this.data.settings.route),
      ),
      settings: {
        ...this.data.settings,
        avatar: option.avatar,
        language: language.value,
        voice: language.voices[vi].value,
      },
    });
  },
  pick(e) {
    const field = e.currentTarget.dataset.field,
      index = Number(e.detail.value),
      settings = { ...this.data.settings };
    if (field === "avatar") settings.avatar = this.data.avatars[index];
    if (field === "language")
      settings.language = this.data.languages[index].value;
    if (field === "voice") settings.voice = this.data.voices[index].value;
    if (field === "route") settings.route = this.data.routes[index].id;
    this.setData({ settings });
    this.reconcile();
  },
  async savePreferences() {
    try {
      await api.request("/preferences", {
        method: "PUT",
        data: this.data.settings,
      });
      this.setData({ showPreferences: false });
      wx.showToast({ title: "偏好已保存" });
    } catch (e) {
      api.showError(e);
    }
  },
});
