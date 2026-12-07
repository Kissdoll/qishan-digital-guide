// Exercise actual iframe replacement and audio ownership in a headless browser.
const fs = require("fs");
const path = require("path");
const os = require("os");
const http = require("http");
const { spawn } = require("child_process");

const root = path.resolve(__dirname, "..");
const assetRoot = path.join(root, "assets", "live2d");
const template = fs.readFileSync(path.join(root, "assets", "live2d.html"), "utf8");
function modelDocument(model, label) {
  const html = template
    .replace("const MODELS = ['Hiyori'];", "const MODELS = " + JSON.stringify([model]) + ";")
    .replace("const CHAR_NAME = '导游小灵';", "const CHAR_NAME = " + JSON.stringify(label) + ";");
  return JSON.stringify(html).replaceAll("<", "\\u003c");
}

const fixture = '<!doctype html><style>body{margin:20px;font:18px sans-serif}'
  + '.live2d-wrap,iframe{height:620px;width:480px;border:0;display:inline-block}</style>'
  + '<div id="result">Live2D switching</div><div class="live2d-wrap"><iframe id="guide"></iframe></div>'
  + '<iframe id="admin" data-live2d-preview></iframe><script>window.hiyoriDoc='
  + modelDocument("Hiyori", "导游小灵") + ';window.chitoseDoc=' + modelDocument("Chitose", "千岁")
  + ';document.getElementById("guide").srcdoc=hiyoriDoc;document.getElementById("admin").srcdoc=chitoseDoc;</script>';

async function checkSwitching() {
  const frame = document.getElementById("guide");
  const preview = document.getElementById("admin");
  const waitFor = async (condition) => {
    for (let attempt = 0; attempt < 100; attempt++) {
      try { if (condition()) return; } catch (_) { /* Frame is navigating. */ }
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    throw new Error("Timed out loading model");
  };
  const assert = (value, message) => { if (!value) throw new Error(message); };
  await waitFor(() => frame.contentWindow.eval("currentModelName === 'Hiyori'")
    && preview.contentWindow.eval("currentModelName === 'Chitose'"));

  window.testAudio = document.createElement("audio");
  const listeners = new Set();
  const add = testAudio.addEventListener.bind(testAudio);
  const remove = testAudio.removeEventListener.bind(testAudio);
  testAudio.addEventListener = (type, listener, ...options) => {
    if (type === "play") listeners.add(listener);
    return add(type, listener, ...options);
  };
  testAudio.removeEventListener = (type, listener, ...options) => {
    if (type === "play") listeners.delete(listener);
    return remove(type, listener, ...options);
  };
  testAudio.load();
  assert(frame.contentWindow.eval("boundAudioEl === parent.testAudio"), "Initial audio binding failed");
  assert(listeners.size === 1, "Unexpected initial listeners");
  assert(preview.contentWindow.eval("boundAudioEl === null"), "Admin preview bound user audio");

  for (const [source, name] of [[chitoseDoc, "Chitose"], [hiyoriDoc, "Hiyori"], [chitoseDoc, "Chitose"]]) {
    frame.srcdoc = source;
    await waitFor(() => frame.contentWindow.eval("currentModelName === " + JSON.stringify(name)));
    testAudio.load();
    assert(frame.contentWindow.eval("boundAudioEl === parent.testAudio"), "Audio not rebound to " + name);
    assert(listeners.size === 1, "Leaked previous model audio listener");
    const parameters = frame.contentWindow.eval("(() => { guideVoiceMouth(0.25);"
      + "for(let i=0;i<12;i++) applyMouth(); const core=model.internalModel.coreModel;"
      + "return mouthParameterIds.map(id=>({id,index:core.getParameterIndex(id),"
      + "count:core.getParameterCount(),value:core.getParameterValueById(id)})); })()");
    assert(parameters.length > 0, "No mouth parameter declared for " + name);
    assert(parameters.every(parameter => parameter.index < parameter.count && parameter.value > 0.1),
      "Actual mouth parameter did not respond for " + name);
    if (name === "Chitose") assert(parameters[0].id === "PARAM_MOUTH_OPEN_Y", "Wrong Chitose mouth parameter");
  }
  document.getElementById("result").textContent = "PASS: Live2D switching, audio ownership and lip sync";
  return { models: "Hiyori > Chitose > Hiyori > Chitose", audioListeners: listeners.size, previewIsolated: true };
}

const types = { ".js": "application/javascript", ".json": "application/json", ".png": "image/png" };
const prefix = "/file=assets/live2d/";
const server = http.createServer((request, response) => {
  const pathname = new URL(request.url, "http://127.0.0.1").pathname;
  if (pathname === "/") {
    response.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
    response.end(fixture);
    return;
  }
  if (pathname.startsWith(prefix)) {
    const file = path.resolve(assetRoot, decodeURIComponent(pathname.slice(prefix.length)));
    if (file.startsWith(assetRoot + path.sep) && fs.existsSync(file) && fs.statSync(file).isFile()) {
      response.writeHead(200, { "Content-Type": types[path.extname(file)] || "application/octet-stream" });
      fs.createReadStream(file).pipe(response);
      return;
    }
  }
  response.writeHead(404);
  response.end();
});

server.listen(0, "127.0.0.1", () => {
  const output = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "guide-live2d-switch-")), "switch.png");
  const child = spawn(process.execPath, [path.join(__dirname, "screenshot_edge.cjs"),
    "--url", "http://127.0.0.1:" + server.address().port,
    "--out", output, "--width", "1040", "--height", "740", "--viewport", "--wait", "500",
    "--eval", "(" + checkSwitching.toString() + ")()",
  ], { stdio: "inherit", windowsHide: true });
  child.on("exit", code => { process.exitCode = code || 0; server.close(); });
  child.on("error", error => { console.error(error.message); process.exitCode = 1; server.close(); });
});
