let host = null,
  installed = false;
Component({
  data: { visible: false },
  lifetimes: {
    attached() {
      host = this;
      if (!installed && wx.onNeedPrivacyAuthorization) {
        installed = true;
        wx.onNeedPrivacyAuthorization((resolve) => {
          if (!host) return resolve({ event: "disagree" });
          host.resolve = resolve;
          host.setData({ visible: true });
        });
      }
    },
    detached() {
      if (host === this) host = null;
    },
  },
  pageLifetimes: {
    show() {
      host = this;
    },
    hide() {
      if (this.resolve) this.decline();
      if (host === this) host = null;
    },
  },
  methods: {
    open() {
      wx.openPrivacyContract({
        fail: () => wx.navigateTo({ url: "/pages/privacy/index" }),
      });
    },
    agree() {
      if (this.resolve)
        this.resolve({ buttonId: "privacy-agree", event: "agree" });
      this.resolve = null;
      this.setData({ visible: false });
    },
    decline() {
      if (this.resolve) this.resolve({ event: "disagree" });
      this.resolve = null;
      this.setData({ visible: false });
    },
  },
});
