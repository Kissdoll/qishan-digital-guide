const config = require("../../config");
Page({
  data: {
    operator: config.operatorName,
    contact: config.privacyContact,
    demo: config.mode === "demo",
  },
  openContract() {
    wx.openPrivacyContract({
      fail: () =>
        wx.showToast({
          title: "请先在小程序后台配置隐私保护指引",
          icon: "none",
        }),
    });
  },
});
