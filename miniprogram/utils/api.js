const config = require("../config");
const demo = require("./demo");
const TOKEN = "guide.mini.token";
function version() {
  try {
    return wx.getAccountInfoSync().miniProgram.envVersion;
  } catch (e) {
    return "develop";
  }
}
function base() {
  if (config.mode !== "live" || !config.apiBase)
    throw new Error("请先配置真实API地址。");
  if (
    version() === "release" &&
    (!config.operatorName || !config.privacyContact)
  )
    throw new Error("上线前请配置运营主体和隐私联系信息。");
  const value = config.apiBase.replace(/\/$/, "");
  if (
    !/^https:\/\//.test(value) &&
    !(
      version() === "develop" &&
      config.allowLocalHttp &&
      /^http:\/\/(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)(:\d+)?\//.test(
        value,
      )
    )
  )
    throw new Error("正式接口必须使用HTTPS域名。");
  return value;
}
function token() {
  return wx.getStorageSync(TOKEN) || "";
}
function saveToken(value) {
  if (value) wx.setStorageSync(TOKEN, value);
  else wx.removeStorageSync(TOKEN);
}
function failure(status, data) {
  if (status === 401) saveToken("");
  const detail = data && data.detail;
  const error = new Error(
    typeof detail === "string"
      ? detail
      : status === 422
        ? "填写内容格式不正确，请检查后重试。"
        : "服务暂不可用，请稍后重试。",
  );
  error.status = status;
  return error;
}
function request(path, options = {}) {
  const method = options.method || "GET";
  if (config.mode === "demo") {
    if (version() === "release")
      return Promise.reject(
        new Error("正式版不能使用演示数据，请配置真实服务。"),
      );
    return demo.request(path, method, options.data || {}, token());
  }
  let url;
  try {
    url = base() + path;
  } catch (e) {
    return Promise.reject(e);
  }
  return new Promise((resolve, reject) =>
    wx.request({
      url,
      method,
      data: options.data || {},
      timeout: options.timeout || 120000,
      header: {
        "content-type": "application/json",
        ...(options.anonymous ? {} : { Authorization: "Bearer " + token() }),
      },
      success: (r) =>
        r.statusCode >= 200 && r.statusCode < 300
          ? resolve(r.data)
          : reject(failure(r.statusCode, r.data)),
      fail: () =>
        reject(new Error("网络连接失败，请检查服务器域名、HTTPS和网络。")),
    }),
  );
}
function upload(path, filePath) {
  if (config.mode === "demo")
    return Promise.reject(
      new Error("看图与语音识别需要接入真实服务，演示模式不上传文件。"),
    );
  let url;
  try {
    url = base() + path;
  } catch (e) {
    return Promise.reject(e);
  }
  return new Promise((resolve, reject) =>
    wx.uploadFile({
      url,
      filePath,
      name: "file",
      header: { Authorization: "Bearer " + token() },
      success: (r) => {
        let data;
        try {
          data = JSON.parse(r.data);
        } catch (e) {
          return reject(new Error("服务器返回内容有误。"));
        }
        r.statusCode === 200
          ? resolve(data)
          : reject(failure(r.statusCode, data));
      },
      fail: () =>
        reject(new Error("上传失败，请检查网络和uploadFile合法域名。")),
    }),
  );
}
function speech(message) {
  if (config.mode === "demo")
    return Promise.reject(new Error("语音朗读需要接入真实服务。"));
  let url;
  try {
    url = base() + "/speech";
  } catch (e) {
    return Promise.reject(e);
  }
  return new Promise((resolve, reject) =>
    wx.request({
      url,
      method: "POST",
      data: { message },
      header: { Authorization: "Bearer " + token() },
      responseType: "arraybuffer",
      timeout: 120000,
      success: (r) => {
        if (r.statusCode !== 200) return reject(failure(r.statusCode, {}));
        const path = wx.env.USER_DATA_PATH + "/guide-speech.wav";
        wx.getFileSystemManager().writeFile({
          filePath: path,
          data: r.data,
          success: () => resolve(path),
          fail: () => reject(new Error("音频保存失败。")),
        });
      },
      fail: () => reject(new Error("语音服务连接失败。")),
    }),
  );
}
function media(path) {
  if (/^\/assets\//.test(path || "")) return path;
  if (!path || /^https?:\/\//.test(path)) return path || "";
  if (config.mode === "demo") return "";
  return base().replace(/\/mini-api$/, "") + path;
}
function voiceUrl() {
  return base().replace(/^http/, "ws") + "/voice/ws";
}
function requireLogin() {
  if (token()) return true;
  wx.navigateTo({ url: "/pages/login/index" });
  return false;
}
function showError(error) {
  wx.showModal({
    title: "提示",
    content: error.message || "操作失败，请稍后重试。",
    showCancel: false,
  });
}
async function privacy() {
  if (typeof wx.requirePrivacyAuthorize === "function")
    await new Promise((resolve, reject) =>
      wx.requirePrivacyAuthorize({
        success: resolve,
        fail: () =>
          reject(
            new Error("未同意隐私保护指引，您仍可使用文字问答和浏览功能。"),
          ),
      }),
    );
}
module.exports = {
  request,
  upload,
  speech,
  voiceUrl,
  media,
  token,
  saveToken,
  requireLogin,
  showError,
  privacy,
  mode: config.mode,
};
