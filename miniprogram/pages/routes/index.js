const api = require("../../utils/api");
Page({
  data: { routes: [], selected: null, error: "", offline: false },
  async onLoad() {
    try {
      const boot = await getApp().loadBootstrap();
      this.setData({ routes: boot.routes, offline: !!boot.offline });
    } catch (e) {
      this.setData({ error: e.message });
    }
  },
  select(e) {
    this.setData({ selected: this.data.routes[e.currentTarget.dataset.index] });
  },
  map(e) {
    getApp().globalData.mapSpot = e.currentTarget.dataset.spot;
    wx.switchTab({ url: "/pages/map/index" });
  },
  async save() {
    if (!api.requireLogin()) return;
    try {
      const p = await api.request("/preferences");
      await api.request("/preferences", {
        method: "PUT",
        data: { ...p.settings, route: this.data.selected.id },
      });
      wx.showToast({ title: "偏好已保存" });
    } catch (e) {
      api.showError(e);
    }
  },
});
