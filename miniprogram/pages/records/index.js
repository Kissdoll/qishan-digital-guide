const api = require("../../utils/api");
Page({
  data: { kind: "history", items: [], page: 1, pages: 1, total: 0, error: "" },
  onLoad(q) {
    this.setData({ kind: q.kind === "feedback" ? "feedback" : "history" });
    wx.setNavigationBarTitle({
      title: this.data.kind === "history" ? "我的讲解记录" : "我的反馈",
    });
    this.load();
  },
  async load() {
    if (!api.requireLogin()) return;
    try {
      const out = await api.request("/me/records", {
        data: { kind: this.data.kind, page: this.data.page },
      });
      this.setData({
        ...out,
        pages: Math.max(1, Math.ceil(out.total / 10)),
        error: "",
      });
    } catch (e) {
      this.setData({ error: e.message });
    }
  },
  previous() {
    if (this.data.page > 1) {
      this.setData({ page: this.data.page - 1 });
      this.load();
    }
  },
  next() {
    if (this.data.page < this.data.pages) {
      this.setData({ page: this.data.page + 1 });
      this.load();
    }
  },
});
