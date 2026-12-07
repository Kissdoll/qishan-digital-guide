const api = require("../../utils/api");
Page({
  data: {
    register: false,
    identifier: "",
    password: "",
    phone: "",
    email: "",
    accepted: false,
    busy: false,
    error: "",
    demo: api.mode === "demo",
    bindExisting: false,
    qrVisible: false,
    qrImage: "",
    qrState: "",
    qrSeconds: 0,
    qrHint: "",
    scanRequest: "",
    scanReady: false,
    scanAccount: "",
    scanDevice: "",
    scanDone: false,
  },
  onLoad(options = {}) {
    let scene = "";
    try { scene = decodeURIComponent(options.scene || ""); } catch (_) {}
    const match = /^q=([A-Za-z0-9_-]{24})$/.exec(scene);
    if (match) this.setData({ scanRequest: match[1] });
  },
  onShow() {
    this.loginHidden = false;
    if (this.pendingLogin) {
      const out = this.pendingLogin;
      this.pendingLogin = null;
      this.completeLogin(out).catch(e => this.setData({ error: e.message }));
    } else if (this.data.scanRequest && api.token() && !this.data.scanDone) {
      this.loadScanConfirmation();
    } else if (this.data.qrVisible && this.qrRequest) {
      this.startQrPolling();
    }
  },
  onHide() {
    this.loginHidden = true;
    this.stopQrPolling();
  },
  onUnload() {
    this.loginHidden = true;
    this.loginClosed = true;
    this.cancelQr();
  },
  toggleWeChatBinding() {
    if (!this.data.busy) this.setData({ bindExisting: !this.data.bindExisting, error: "" });
  },
  input(e) {
    this.setData({ [e.currentTarget.dataset.field]: e.detail.value });
  },
  toggle() {
    if (this.data.busy) return;
    this.cancelQr();
    this.setData({ register: !this.data.register, error: "" });
  },
  agree(e) {
    this.setData({ accepted: e.detail.value.length > 0 });
  },
  privacy() {
    wx.navigateTo({ url: "/pages/privacy/index" });
  },
  async submit() {
    if (this.data.busy) return;
    if (!this.data.accepted)
      return this.setData({ error: "请先阅读并同意隐私说明。" });
    this.setData({ busy: true, error: "" });
    try {
      const path = this.data.register ? "/auth/register" : "/auth/login";
      const out = await api.request(path, {
        method: "POST",
        anonymous: true,
        data: {
          identifier: this.data.identifier,
          password: this.data.password,
          phone: this.data.phone,
          email: this.data.email,
        },
      });
      if (this.data.register) {
        this.setData({ register: false, password: "", error: out.message });
        return;
      }
      await this.completeLogin(out);
    } catch (e) {
      this.setData({ error: e.message });
    } finally {
      this.setData({ busy: false });
    }
  },
  async completeLogin(out) {
    if (this.loginClosed) return;
    if (!out || !out.token) throw new Error("登录未完成，请重新尝试。");
    if (this.loginHidden) { this.pendingLogin = out; return; }
    api.saveToken(out.token);
    this.setData({ password: "" });
    if (this.data.scanRequest) {
      await this.loadScanConfirmation();
      return;
    }
    wx.navigateBack({ fail: () => wx.switchTab({ url: "/pages/profile/index" }) });
  },
  checkWeChatReady() {
    if (!this.data.accepted) throw new Error("请先阅读并同意隐私说明。");
    if (this.data.demo) throw new Error("微信登录需要连接真实服务，请先启用小程序后端。");
  },
  async wechatLogin() {
    if (this.data.busy) return;
    try {
      this.checkWeChatReady();
      if (this.data.bindExisting && (!this.data.identifier.trim() || !this.data.password))
        throw new Error("请先填写要绑定的账号和密码。");
      this.setData({ busy: true, error: "" });
      await api.privacy();
      if (this.loginClosed) return;
      const code = await new Promise((resolve, reject) => wx.login({
        timeout: 10000,
        success: result => result.code ? resolve(result.code) : reject(new Error("未取得微信登录凭证，请重试。")),
        fail: () => reject(new Error("微信登录未完成，请重试或使用账号密码登录。")),
      }));
      if (this.loginClosed) return;
      const out = await api.request("/auth/wechat", { method: "POST", anonymous: true,
        data: { code, ...(this.data.bindExisting ? { identifier: this.data.identifier, password: this.data.password } : {}) } });
      await this.completeLogin(out);
    } catch (e) {
      if (!this.loginClosed) this.setData({ error: e.message });
    } finally {
      if (!this.loginClosed) this.setData({ busy: false });
    }
  },
  async showQr() {
    if (this.data.busy) return;
    try {
      this.checkWeChatReady();
      this.cancelQr();
      const generation = this.qrGeneration;
      this.setData({ busy: true, error: "", qrVisible: true, qrImage: "", qrHint: "正在生成登录码…", qrState: "loading" });
      const out = await api.request("/auth/qr/create", { method: "POST", anonymous: true });
      if (this.loginClosed || generation !== this.qrGeneration) {
        api.request("/auth/qr/cancel", { method: "POST", anonymous: true, data: { request_id: out.request_id, poll_token: out.poll_token } }).catch(() => {});
        return;
      }
      this.qrRequest = { request_id: out.request_id, poll_token: out.poll_token };
      this.qrExpires = Date.now() + out.expires_in * 1000;
      this.setData({ qrImage: api.media(out.image_url), qrSeconds: out.expires_in, qrState: "pending", qrHint: "请用另一台设备的微信扫一扫，登录后确认。" });
      if (!this.loginHidden) this.startQrPolling();
    } catch (e) {
      if (!this.loginClosed) this.setData({ error: e.message, qrState: "error", qrHint: "登录码生成失败，请重试。" });
    } finally {
      if (!this.loginClosed) this.setData({ busy: false });
    }
  },
  startQrPolling() {
    this.stopQrPolling();
    if (!this.qrRequest || this.data.qrState !== "pending") return;
    this.pollQr();
    this.qrTimer = setInterval(() => this.pollQr(), 2000);
  },
  stopQrPolling() {
    if (this.qrTimer) clearInterval(this.qrTimer);
    this.qrTimer = null;
  },
  qrImageError() {
    this.stopQrPolling();
    this.setData({ qrState: "error", qrHint: "登录码图片加载失败，请检查网络后刷新。" });
  },
  async pollQr() {
    if (this.qrPolling || !this.qrRequest || this.loginHidden || this.loginClosed) return;
    const seconds = Math.max(0, Math.ceil((this.qrExpires - Date.now()) / 1000));
    this.setData({ qrSeconds: seconds });
    if (!seconds) {
      this.stopQrPolling();
      this.setData({ qrState: "expired", qrHint: "登录码已过期，请刷新。" });
      return;
    }
    this.qrPolling = true;
    const generation = this.qrGeneration;
    try {
      const out = await api.request("/auth/qr/poll", { method: "POST", anonymous: true, data: this.qrRequest, timeout: 10000 });
      if (this.loginClosed || generation !== this.qrGeneration) return;
      if (out.state === "confirmed") {
        this.stopQrPolling();
        this.qrRequest = null;
        this.setData({ qrState: "confirmed", qrHint: "已确认，正在登录…" });
        await this.completeLogin(out);
      } else if (out.state !== "pending") {
        this.stopQrPolling();
        this.setData({ qrState: out.state, qrHint: out.state === "denied" ? "对方已取消登录，可刷新后重试。" : "登录码已使用，请刷新。" });
      } else {
        this.setData({ qrHint: "请用另一台设备的微信扫一扫，登录后确认。" });
      }
    } catch (e) {
      if (this.loginClosed || generation !== this.qrGeneration) return;
      if ([401, 403, 404, 410].includes(e.status)) {
        this.stopQrPolling();
        this.setData({ qrState: "expired", qrHint: "登录码或授权已失效，请刷新。" });
      } else this.setData({ qrHint: "网络暂时中断，正在重试…" });
    } finally { this.qrPolling = false; }
  },
  cancelQr() {
    this.qrGeneration = (this.qrGeneration || 0) + 1;
    this.stopQrPolling();
    const request = this.qrRequest;
    this.qrRequest = null;
    if (request) api.request("/auth/qr/cancel", { method: "POST", anonymous: true, data: request }).catch(() => {});
    if (!this.loginClosed) this.setData({ qrVisible: false, qrImage: "", qrState: "" });
  },
  async loadScanConfirmation() {
    try {
      const [info, user] = await Promise.all([
        api.request("/auth/qr/" + this.data.scanRequest + "/preview"), api.request("/me"),
      ]);
      if (this.loginClosed) return;
      if (info.state !== "pending") throw new Error("此登录码已处理，请在原设备刷新登录码。");
      this.setData({ scanReady: true, scanAccount: user.nickname || user.username, scanDevice: info.device, error: "" });
    } catch (e) {
      if (!this.loginClosed) this.setData({ error: e.message, scanReady: false });
    }
  },
  async approveScan(e) {
    if (this.data.busy || this.data.scanDone) return;
    this.setData({ busy: true, error: "" });
    try {
      const approved = e.currentTarget.dataset.approved === "yes";
      const out = await api.request("/auth/qr/" + this.data.scanRequest + "/approve", {
        method: "POST", data: { approved },
      });
      this.setData({ scanDone: true, qrHint: out.message });
    } catch (e) { this.setData({ error: e.message }); }
    finally { this.setData({ busy: false }); }
  },
});
