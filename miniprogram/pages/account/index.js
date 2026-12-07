const api = require("../../utils/api");
Page({
  data: {
    nickname: "",
    oldPassword: "",
    newPassword: "",
    confirmPassword: "",
    busy: false,
    error: "",
    passwordLoginEnabled: true,
    username: "",
  },
  async onLoad() {
    if (!api.requireLogin()) return;
    try {
      const user = await api.request("/me");
      this.setData({ nickname: user.nickname, username: user.username,
        passwordLoginEnabled: user.password_login_enabled !== false });
    } catch (e) {
      this.setData({ error: e.message });
    }
  },
  input(e) {
    this.setData({ [e.currentTarget.dataset.field]: e.detail.value });
  },
  async saveNickname() {
    try {
      await api.request("/me", {
        method: "PUT",
        data: { nickname: this.data.nickname },
      });
      wx.showToast({ title: "昵称已保存" });
    } catch (e) {
      api.showError(e);
    }
  },
  async changePassword() {
    if (this.data.busy) return;
    if (this.data.newPassword !== this.data.confirmPassword)
      return this.setData({ error: "两次新密码不一致。" });
    this.setData({ busy: true, error: "" });
    try {
      const out = await api.request("/auth/password", {
        method: "POST",
        data: {
          old_password: this.data.oldPassword,
          new_password: this.data.newPassword,
        },
      });
      api.saveToken("");
      this.setData({ oldPassword: "", newPassword: "", confirmPassword: "" });
      wx.showModal({
        title: "修改成功",
        content: out.message,
        showCancel: false,
        success: () => wx.redirectTo({ url: "/pages/login/index" }),
      });
    } catch (e) {
      this.setData({ error: e.message });
    } finally {
      this.setData({ busy: false });
    }
  },
});
