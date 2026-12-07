// Deliberately labelled UI fixtures. These never call Qwen or write server data.
const BOOT = require("./scenic-content");
const SEED = require("./visitor-demo-data");
const RETIRED_SPOTS = ["万佛殿"];
const KEY = "guide.mini.demo.state";
function read() {
  const state = wx.getStorageSync(KEY) || {
    name: "体验游客",
    reviews: [],
    feedback: [],
    history: [],
    chat: [],
    preferences: {
      avatar: "导游小灵（Live2D 实时）",
      language: "zh-CN",
      voice: "zh-CN-XiaoxiaoNeural",
      route: "none",
    },
  };
  if (state.preferences.avatar === "Jin（Live2D 实时）") {
    state.preferences.avatar = "千岁（Live2D 实时）";
    wx.setStorageSync(KEY, state);
  }
  // Clean retired content from an existing simulator's local history as well.
  for (const key of ["reviews", "feedback", "history", "chat"]) {
    const oldLength = (state[key] || []).length;
    state[key] = (state[key] || []).filter(
      (row) =>
        !RETIRED_SPOTS.some((name) => JSON.stringify(row).includes(name)),
    );
    if (state[key].length !== oldLength) wx.setStorageSync(KEY, state);
  }
  return state;
}
function allReviews(state) {
  const rows = new Map(SEED.reviews.map((row) => [row.id, row]));
  for (const row of state.reviews) rows.set(row.id, row);
  const names = new Set(["", ...BOOT.spots.map((row) => row.name)]);
  return [...rows.values()]
    .filter((row) => names.has(row.spot || ""))
    .sort((a, b) => b.timestamp.localeCompare(a.timestamp));
}
function clone(value) {
  return JSON.parse(JSON.stringify(value));
}
function offlineAnswer(message, history) {
  const text = String(message || "");
  const site = BOOT.site;
  let answer;
  const match = BOOT.spots.find((s) => text.includes(s.name));
  const prior =
    !match && /这里|它|这个景点|继续/.test(text)
      ? BOOT.spots.find((s) =>
          history.slice(-4).some((row) => row.content.includes(s.name)),
        )
      : null;
  if (match || prior) {
    const spot = match || prior;
    answer = spot.name + "：" + spot.desc;
  } else if (/路线|顺序|怎么逛|游览/.test(text) && BOOT.routes.length) {
    const route = BOOT.routes[0];
    answer =
      route.name +
      "：" +
      route.stops.map((s) => s.spot).join(" → ") +
      "。" +
      (route.advice || "");
  } else if (/开放|开门|几点|时间/.test(text)) answer = site.opening;
  else if (/门票|收费|票价/.test(text)) answer = site.tickets;
  else if (/交通|地址|怎么去|在哪里/.test(text))
    answer = site.address + "。" + (site.transport || "");
  else if (/注意|须知|规则|拍照/.test(text)) answer = site.rules;
  else answer = site.intro;
  return (
    "【离线资料答复，非千问生成】\n" +
    (answer || "当前景区尚未录入这项资料，请以现场公告为准。") +
    "\n\n可以继续询问景点名称、开放时间、门票或游览路线。"
  );
}
async function request(path, method, data, token) {
  if (path === "/auth/wechat" || path.startsWith("/auth/qr/"))
    throw new Error("微信登录需要连接真实服务，请先启用小程序后端。");
  const state = read(),
    stamp = new Date().toISOString().replace("T", " ").slice(0, 19);
  if (path === "/bootstrap") {
    const boot = clone(BOOT);
    for (const spot of boot.spots) {
      const reviews = allReviews(state).filter((row) => row.spot === spot.name);
      if (reviews.length)
        spot.rating = {
          avg:
            Math.round(
              (reviews.reduce((sum, row) => sum + row.rating, 0) /
                reviews.length) *
                10,
            ) / 10,
          count: reviews.length,
        };
    }
    return boot;
  }
  if (path === "/demo-visits") return clone(SEED.visits);
  if (path === "/auth/register")
    return {
      message: "演示注册已完成，请使用演示账号登录；未在服务器创建账号。",
    };
  if (path === "/auth/login") {
    state.name = data.identifier || "体验游客";
    wx.setStorageSync(KEY, state);
    return {
      token: "demo-token",
      user: { username: state.name, role: "user" },
    };
  }
  if (path === "/auth/logout") return { message: "已退出演示账号。" };
  if (path === "/reviews" && method === "GET") {
    const rows = allReviews(state).filter((r) => r.spot === (data.spot || ""));
    return {
      items: clone(
        rows.slice(((data.page || 1) - 1) * 10, (data.page || 1) * 10),
      ),
      total: rows.length,
      average: rows.length
        ? Math.round(
            (rows.reduce((s, r) => s + r.rating, 0) / rows.length) * 100,
          ) / 100
        : 0,
      synthetic: true,
      imported: SEED.reviews.filter((row) => row.spot === (data.spot || ""))
        .length,
    };
  }
  if (!token) {
    const error = new Error("请先登录演示账号。");
    error.status = 401;
    throw error;
  }
  let result;
  if (path === "/me" && method === "PUT") {
    state.nickname = String(data.nickname || "").trim();
    if (!state.nickname) throw new Error("请填写昵称。");
    wx.setStorageSync(KEY, state);
  }
  if (path === "/me")
    return {
      username: state.name,
      nickname: state.nickname || state.name,
      phone: "",
      email: "",
      role: "user",
      preferences: state.preferences,
      history_count: state.history.length,
      feedback_count:
        state.feedback.length +
        state.reviews.filter((row) => !row.id.startsWith("seed-")).length,
    };
  if (path === "/me/records") {
    const rows =
      data.kind === "history"
        ? state.history
        : state.feedback.concat(
            state.reviews.filter((row) => !row.id.startsWith("seed-")),
          );
    return {
      items: clone(
        rows.slice(((data.page || 1) - 1) * 10, (data.page || 1) * 10),
      ),
      total: rows.length,
    };
  }
  if (path === "/preferences" && method === "GET")
    return {
      settings: clone(state.preferences),
      options: clone(BOOT.guide_catalog.options),
    };
  if (path === "/preferences" && method === "PUT") {
    state.preferences = clone(data);
    result = state.preferences;
  }
  if (path === "/chat" && method === "GET") return { items: clone(state.chat) };
  if (path === "/chat" && method === "DELETE") {
    state.chat = [];
    result = {};
  }
  if (path === "/chat" && method === "POST") {
    const reply = offlineAnswer(data.message, state.chat);
    state.chat.push(
      { role: "user", content: data.message },
      { role: "assistant", content: reply },
    );
    state.history.unshift({
      id: String(Date.now()),
      timestamp: stamp,
      user_message: data.message,
      assistant_reply: reply,
      scenic_name: BOOT.site.name,
    });
    result = { reply };
  }
  if ((path === "/reviews" || path === "/feedback") && method === "POST") {
    if (data.spot && !BOOT.spots.some((row) => row.name === data.spot))
      throw new Error("该景点已移除，请刷新景点列表。");
    if (
      !Number.isFinite(data.rating) ||
      data.rating < 0.5 ||
      data.rating > 5 ||
      (data.rating * 2) % 1
    )
      throw new Error("请先选择半星或整星评分。");
    if (path === "/reviews" && !(data.comment || "").trim())
      throw new Error("请填写评论。");
    const row = {
      id: String(Date.now()),
      author: "体***客",
      rating: data.rating,
      comment: data.comment,
      timestamp: stamp,
      spot: data.spot || "",
      replies: [],
      up: 0,
      down: 0,
      category: path === "/reviews" ? "游客评论" : "产品建议",
      is_demo: true,
    };
    (path === "/reviews" ? state.reviews : state.feedback).unshift(row);
    result = {
      message: "演示记录已保存在当前设备，未提交至景区。",
      status: "published",
      clear: true,
    };
  }
  if (/^\/reviews\/.+\/interaction$/.test(path)) {
    const id = path.split("/")[2];
    let row = state.reviews.find((r) => r.id === id);
    if (!row) {
      const imported = SEED.reviews.find((r) => r.id === id);
      if (imported) {
        row = clone(imported);
        state.reviews.push(row);
      }
    }
    if (!row) throw new Error("该演示评论不存在。");
    if (data.vote) {
      if (!["up", "down"].includes(data.vote))
        throw new Error("无效的评价操作。");
      const previous = row.my_vote || "";
      if (previous) row[previous] = Math.max(0, (row[previous] || 0) - 1);
      row.my_vote = previous === data.vote ? "" : data.vote;
      if (row.my_vote) row[row.my_vote] = (row[row.my_vote] || 0) + 1;
    } else
      row.replies.push({
        id: String(Date.now()),
        author: "体***客",
        comment: data.comment,
      });
    result = row;
  }
  if (result === undefined) throw new Error("该功能需要切换到真实服务模式。");
  wx.setStorageSync(KEY, state);
  return clone(result);
}
module.exports = { request };
