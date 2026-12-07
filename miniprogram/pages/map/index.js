Page({
  onShow() {
    const map = this.selectComponent("#scenic-map");
    if (map) map.load();
  },
  routes() {
    wx.navigateTo({ url: "/pages/routes/index" });
  },
  async onPullDownRefresh() {
    try {
      const map = this.selectComponent("#scenic-map");
      if (map) await map.load();
    } finally {
      wx.stopPullDownRefresh();
    }
  },
});
