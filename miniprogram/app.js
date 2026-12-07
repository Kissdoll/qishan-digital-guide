const api = require("./utils/api");
App({
  globalData: { bootstrap: null },
  async loadBootstrap() {
    const data = await api.request("/bootstrap", { anonymous: true });
    this.globalData.bootstrap = data;
    return data;
  },
});
