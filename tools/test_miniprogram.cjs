const fs = require("fs"),
  path = require("path"),
  vm = require("vm"),
  assert = require("node:assert/strict");
const root = path.resolve(__dirname, "../miniprogram");
let component;
vm.runInNewContext(
  fs.readFileSync(path.join(root, "components/star-rating/index.js"), "utf8"),
  { Component: (c) => (component = c) },
);
assert.equal(component.properties.value.value, 0);
const rating = {
  data: { value: 0, readonly: false },
  triggerEvent: (name, event) => {
    assert.equal(name, "change");
    rating.data.value = event.value;
  },
};
for (let star = 1; star <= 5; star++)
  for (const expected of [star - 0.5, star, star - 0.5]) {
    component.methods.choose.call(rating, {
      currentTarget: { dataset: { star } },
    });
    assert.equal(rating.data.value, expected);
  }
rating.data.readonly = true;
component.methods.choose.call(rating, {
  currentTarget: { dataset: { star: 1 } },
});
assert.equal(rating.data.value, 4.5);
const files = [];
function walk(folder) {
  for (const f of fs.readdirSync(folder)) {
    const full = path.join(folder, f);
    fs.statSync(full).isDirectory() ? walk(full) : files.push(full);
  }
}
walk(root);
for (const file of files) {
  if (file.endsWith(".json")) {
    const config = JSON.parse(fs.readFileSync(file, "utf8"));
    for (const component of Object.values(config.usingComponents || {})) {
      const target = component.startsWith("/")
        ? path.join(root, component)
        : path.resolve(path.dirname(file), component);
      for (const ext of [".js", ".wxml", ".json"])
        assert.ok(fs.existsSync(target + ext), file + ": " + component + ext);
    }
  }
  if (file.endsWith(".wxss")) {
    const style = fs
      .readFileSync(file, "utf8")
      .replace(/\/\*[\s\S]*?\*\//g, "");
    for (const rule of style.matchAll(/(?:^|[{}])\s*([^{}]+)\{/g))
      assert.ok(!rule[1].includes("*"), file + ": WXSS 不支持通配选择器");
  }
  if (file.endsWith(".js")) {
    const source = fs.readFileSync(file, "utf8");
    new vm.Script(source, { filename: file });
    for (const match of source.matchAll(/\brequire\(["']([^"']+)["']\)/g)) {
      assert.ok(
        match[1].startsWith("."),
        file + ": expected a local native module",
      );
      assert.ok(
        !/\.json$/.test(match[1]),
        file + ": 微信 require 不支持 JSON 数据模块",
      );
      const modulePath = path.resolve(
        path.dirname(file),
        match[1] + (match[1].endsWith(".js") ? "" : ".js"),
      );
      assert.ok(
        fs.existsSync(modulePath),
        file + ": missing JavaScript module " + match[1],
      );
    }
  }
}
const app = JSON.parse(fs.readFileSync(path.join(root, "app.json")));
for (const tab of app.tabBar.list)
  for (const icon of [tab.iconPath, tab.selectedIconPath])
    assert.ok(fs.existsSync(path.join(root, icon)), icon);
for (const page of app.pages)
  for (const ext of [".js", ".wxml", ".json"])
    assert.ok(fs.existsSync(path.join(root, page + ext)), page + ext);
for (const file of files.filter((f) => f.endsWith(".wxml"))) {
  let definition;
  vm.runInNewContext(fs.readFileSync(file.replace(/\.wxml$/, ".js"), "utf8"), {
    Page: (value) => (definition = value),
    Component: (value) => (definition = value.methods || {}),
    require: () => ({ mode: "demo" }),
  });
  const source = fs.readFileSync(file, "utf8");
  for (const match of source.matchAll(/src="(\/assets\/[^"{}]+)"/g))
    assert.ok(
      fs.existsSync(path.join(root, match[1])),
      file + ": missing image " + match[1],
    );
  for (const match of source.matchAll(
    /(?:bind|catch)[\w:]+="([a-zA-Z_$][\w$]*)"/g,
  )) {
    assert.equal(
      typeof definition[match[1]],
      "function",
      file + ": " + match[1],
    );
  }
}
assert.deepEqual(app.requiredPrivateInfos, ["getLocation"]);
let env = "develop",
  netCalls = 0;
const storage = new Map();
let config = { mode: "demo", apiBase: "", allowLocalHttp: false };
const wx = {
  getAccountInfoSync: () => ({ miniProgram: { envVersion: env } }),
  getStorageSync: (k) => storage.get(k),
  setStorageSync: (k, v) => storage.set(k, v),
  removeStorageSync: (k) => storage.delete(k),
  request: () => {
    netCalls++;
  },
  navigateTo: () => {},
  switchTab: () => {},
  showToast: () => {},
  showModal: () => {},
};
function load(file, extra = {}) {
  const module = { exports: {} };
  vm.runInNewContext(
    fs.readFileSync(path.join(root, file), "utf8"),
    {
      module,
      exports: module.exports,
      require: (name) => {
        if (name.includes("config")) return config;
        if (name === "./demo") return demo;
        if (name === "./scenic-content") return load("utils/scenic-content.js");
        if (name === "./visitor-demo-data")
          return load("utils/visitor-demo-data.js");
        throw Error(name);
      },
      wx,
      console,
      ...extra,
    },
    { filename: file },
  );
  return module.exports;
}
const demo = load("utils/demo.js"),
  api = load("utils/api.js");
(async () => {
  const boot = await api.request("/bootstrap");
  assert.equal(boot.offline, true);
  assert.ok(boot.spots.length > 0);
  assert.ok(boot.center && Number.isFinite(boot.center.latitude));
  assert.ok(boot.routes.length > 0);
  assert.ok(!boot.spots.some((row) => row.name === "万佛殿"));
  assert.ok(
    boot.demo_summary.reviews > 0 && boot.demo_summary.visit_records > 0,
  );
  for (const asset of [
    boot.site.guide_image,
    boot.site.cover,
    ...boot.spots.flatMap((s) => s.images),
  ].filter(Boolean)) {
    assert.ok(asset.startsWith("/assets/"));
    assert.ok(fs.existsSync(path.join(root, asset)), asset);
    assert.equal(api.media(asset), asset);
  }
  const login = await api.request("/auth/login", {
    method: "POST",
    data: { identifier: "tester", password: "test1234" },
  });
  api.saveToken(login.token);
  const answer = await api.request("/chat", {
    method: "POST",
    data: { message: "请介绍" + boot.spots[0].name },
  });
  assert.ok(answer.reply.includes(boot.spots[0].desc));
  assert.ok(answer.reply.includes("非千问生成"));
  const seedData = load("utils/visitor-demo-data.js");
  const imported = seedData.reviews[0];
  const beforeMe = await api.request("/me");
  const voted = await api.request("/reviews/" + imported.id + "/interaction", {
    method: "POST",
    data: { vote: "up" },
  });
  assert.equal(voted.up, imported.up + 1);
  assert.equal(
    (await api.request("/me")).feedback_count,
    beforeMe.feedback_count,
  );
  const cancelled = await api.request(
    "/reviews/" + imported.id + "/interaction",
    { method: "POST", data: { vote: "up" } },
  );
  assert.equal(cancelled.up, imported.up);
  let mapDefinition;
  let timerSequence = 0;
  const timers = new Map();
  const mapApp = { globalData: {}, loadBootstrap: async () => boot };
  vm.runInNewContext(
    fs.readFileSync(path.join(root, "components/scenic-map/index.js"), "utf8"),
    {
      require: (name) =>
        name.endsWith("scenic-flow") ? load("utils/scenic-flow.js") : api,
      setInterval: (callback) => {
        const id = ++timerSequence;
        timers.set(id, callback);
        return id;
      },
      clearInterval: (id) => timers.delete(id),
      getApp: () => mapApp,
      Component: (value) => (mapDefinition = value),
    },
  );
  const map = {
    data: structuredClone(mapDefinition.data),
    setData(value, callback) {
      Object.assign(this.data, value);
      if (callback) callback();
    },
    createSelectorQuery() {
      let callback;
      return {
        select() {
          return this;
        },
        boundingClientRect(cb) {
          callback = cb;
          return this;
        },
        exec() {
          callback({ width: 320, height: 500 });
        },
      };
    },
  };
  Object.assign(map, mapDefinition.methods);
  await map.load();
  assert.equal(map.data.mode, "guide");
  map.flowChange({ detail: { value: 720 } });
  for (const tick of timers.values()) tick();
  assert.equal(map.data.flowClock, "12:00");
  assert.ok(map.data.flowRows.length > 0);
  await map.loadVisits(map.sequence);
  assert.equal(map.data.visitRecords, seedData.visits.source_records);
  map.pickVisit({
    currentTarget: { dataset: { field: "visitDateIndex" } },
    detail: { value: 0 },
  });
  assert.equal(map.data.visitRows.length, boot.spots.length);
  mapDefinition.pageLifetimes.hide.call(map);
  assert.equal(timers.size, 0);
  mapDefinition.pageLifetimes.show.call(map);
  assert.equal(timers.size, 1);
  let guideDefinition;
  vm.runInNewContext(
    fs.readFileSync(path.join(root, "pages/guide/index.js"), "utf8"),
    {
      require: (name) =>
        name.endsWith("/api") ? api : load("utils/scenic-content.js"),
      getApp: () => mapApp,
      wx,
      Page: (value) => (guideDefinition = value),
    },
  );
  const guide = {
    data: structuredClone(guideDefinition.data),
    setData(value) {
      Object.assign(this.data, value);
    },
  };
  Object.assign(guide, guideDefinition);
  guide.data = structuredClone(guideDefinition.data);
  await guide.onShow();
  assert.equal(guide.data.error, "");
  assert.ok(guide.data.avatars.includes("导游小艾"));
  assert.ok(guide.data.poster.endsWith("xiaoling.jpg"));
  guide.pickSetting({
    currentTarget: { dataset: { field: "avatar" } },
    detail: { value: guide.data.avatars.indexOf("千岁（Live2D 实时）") },
  });
  assert.equal(guide.data.settings.avatar, "千岁（Live2D 实时）");
  assert.ok(guide.data.poster.endsWith("chitose-call.png"));
  assert.equal(guide.data.settings.voice, "zh-CN-YunxiNeural");
  await api.request("/preferences", {
    method: "PUT",
    data: { ...guide.data.settings, avatar: "Jin（Live2D 实时）" },
  });
  assert.equal((await api.request("/preferences")).settings.avatar, "千岁（Live2D 实时）");
  guide.pickSetting({
    currentTarget: { dataset: { field: "avatar" } },
    detail: { value: guide.data.avatars.indexOf("导游小艾") },
  });
  assert.ok(guide.data.poster.endsWith("xiaoai.jpg"));
  assert.equal(guide.data.settingsChanged, true);
  await guide.saveSettings();
  assert.equal(guide.data.settingsChanged, false);
  assert.equal((await api.request("/preferences")).settings.avatar, "导游小艾");
  let stopped = 0;
  guide.audio = {
    stop() {
      stopped++;
    },
  };
  guide.toggleMute();
  assert.equal(guide.data.muted, true);
  assert.equal(stopped, 1);
  guide.openMenu();
  assert.equal(guide.data.drawer, true);
  guide.closeMenu();
  assert.equal(guide.data.drawer, false);
  assert.ok(map.data.guideImage.startsWith("/assets/"));
  assert.equal(map.data.markers.length, boot.spots.filter((s) => s.geo).length);
  assert.equal(
    map.data.guideSpots.length,
    boot.spots.filter((s) => s.px).length,
  );
  assert.ok(
    map.data.guideSpots.every(
      (s) => s.left >= 0 && s.left <= 100 && s.top >= 0 && s.top <= 100,
    ),
  );
  assert.equal(map.data.showSpotAtlas, false);
  map.toggleSpotAtlas();
  assert.equal(map.data.showSpotAtlas, true);
  map.toggleSpotAtlas();
  assert.equal(map.data.showSpotAtlas, false);
  map.search({ detail: { value: boot.spots[0].name } });
  assert.equal(map.data.showSpotAtlas, true);
  assert.ok(map.data.filteredSpots.some((s) => s.id === boot.spots[0].id));
  const matchingIds = map.data.filteredSpots.map((s) => s.id);
  map.toggleSpotAtlas();
  assert.equal(map.data.showSpotAtlas, false);
  assert.equal(map.data.query, boot.spots[0].name);
  map.toggleSpotAtlas();
  assert.deepEqual(map.data.filteredSpots.map((s) => s.id), matchingIds);
  map.search({ detail: { value: "不存在的景点关键词" } });
  assert.equal(map.data.showSpotAtlas, true);
  assert.equal(map.data.filteredSpots.length, 0);
  map.search({ detail: { value: "" } });
  assert.equal(map.data.filteredSpots.length, map.data.spots.length);
  map.data.mode = "geo";
  map.mapError();
  assert.equal(map.data.mode, "guide");
  assert.ok(map.data.notice);
  mapApp.globalData.mapSpot = boot.spots[0].name;
  await map.load();
  assert.equal(map.data.selected.id, boot.spots[0].id);
  assert.equal(map.data.mode, "guide");
  const originalReviews = await api.request("/reviews");
  await api.request("/reviews", {
    method: "POST",
    data: { rating: 4.5, comment: "半星体验", spot: "" },
  });
  const rows = await api.request("/reviews");
  assert.equal(rows.total, originalReviews.total + 1);
  const seededGeneral = load("utils/visitor-demo-data.js").reviews.filter(
    (row) => !row.spot,
  );
  assert.equal(
    rows.average,
    Math.round(
      ((seededGeneral.reduce((sum, row) => sum + row.rating, 0) + 4.5) /
        rows.total) *
        100,
    ) / 100,
  );
  assert.equal(netCalls, 0);
  env = "release";
  await assert.rejects(api.request("/bootstrap"), /正式版不能/);
  config = {
    mode: "live",
    apiBase: "http://127.0.0.1:7861/mini-api",
    allowLocalHttp: true,
    operatorName: "测试主体",
    privacyContact: "test@example.com",
  };
  const live = load("utils/api.js");
  await assert.rejects(live.request("/bootstrap"), /HTTPS/);
  assert.equal(netCalls, 0);
  config.apiBase = "https://example.com/mini-api";
  config.privacyContact = "";
  await assert.rejects(live.request("/bootstrap"), /隐私/);
  console.log(
    "PASS: native JS/JSON, page bindings, offline scenic assets/map fallback/search/deep links, local factual answers, five-star toggles, demo isolation, release guards.",
  );
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
