const api = require("../../utils/api");
Page({
  data: {
    spots: [],
    choices: ["景区整体评价"],
    choice: 0,
    spot: "",
    items: [],
    total: 0,
    average: 0,
    page: 1,
    rating: 0,
    comment: "",
    busy: false,
    replyTo: "",
    replyText: "",
    error: "",
  },
  async onShow() {
    try {
      const boot = await getApp().loadBootstrap();
      const spots = boot.spots;
      const selected = getApp().globalData.reviewSpot;
      if (selected) {
        getApp().globalData.reviewSpot = "";
        this.setData({
          spot: selected,
          choice: spots.findIndex((s) => s.name === selected) + 1,
          page: 1,
        });
      }
      const currentIndex = spots.findIndex(
        (spot) => spot.name === this.data.spot,
      );
      if (this.data.spot && currentIndex < 0)
        this.setData({ spot: "", choice: 0, page: 1, rating: 0, comment: "" });
      else this.setData({ choice: this.data.spot ? currentIndex + 1 : 0 });
      this.setData({
        spots,
        choices: ["景区整体评价"].concat(spots.map((s) => s.name)),
      });
      await this.load();
    } catch (e) {
      this.setData({ error: e.message });
    }
  },
  async load() {
    try {
      const result = await api.request("/reviews", {
        data: { spot: this.data.spot, page: this.data.page },
      });
      this.setData({
        ...result,
        pages: Math.max(1, Math.ceil(result.total / 10)),
        error: "",
      });
    } catch (e) {
      this.setData({ error: e.message });
    }
  },
  change(e) {
    const choice = Number(e.detail.value);
    this.setData({
      choice,
      spot: choice ? this.data.spots[choice - 1].name : "",
      page: 1,
      rating: 0,
      comment: "",
      replyTo: "",
    });
    this.load();
  },
  score(e) {
    this.setData({ rating: e.detail.value });
  },
  input(e) {
    this.setData({ comment: e.detail.value });
  },
  async publish() {
    if (this.data.busy || !api.requireLogin()) return;
    if (!this.data.rating)
      return api.showError(new Error("请先点击星星选择评分。"));
    if (!this.data.comment.trim())
      return api.showError(new Error("请填写评论内容。"));
    this.setData({ busy: true });
    try {
      const out = await api.request("/reviews", {
        method: "POST",
        data: {
          rating: this.data.rating,
          comment: this.data.comment,
          spot: this.data.spot,
        },
      });
      wx.showModal({
        title: "提交结果",
        content: out.message,
        showCancel: false,
      });
      if (out.clear) this.setData({ rating: 0, comment: "", page: 1 });
      await this.load();
    } catch (e) {
      api.showError(e);
    } finally {
      this.setData({ busy: false });
    }
  },
  async vote(e) {
    if (!api.requireLogin()) return;
    try {
      await api.request(
        "/reviews/" + e.currentTarget.dataset.id + "/interaction",
        { method: "POST", data: { vote: e.currentTarget.dataset.vote } },
      );
      await this.load();
    } catch (error) {
      api.showError(error);
    }
  },
  toggleReply(e) {
    const id = e.currentTarget.dataset.id;
    this.setData({
      replyTo: this.data.replyTo === id ? "" : id,
      replyText: "",
    });
  },
  replyInput(e) {
    this.setData({ replyText: e.detail.value });
  },
  async reply(e) {
    if (!api.requireLogin()) return;
    if (!this.data.replyText.trim()) return;
    try {
      await api.request(
        "/reviews/" + e.currentTarget.dataset.id + "/interaction",
        { method: "POST", data: { comment: this.data.replyText } },
      );
      this.setData({ replyText: "" });
      await this.load();
    } catch (error) {
      api.showError(error);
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
