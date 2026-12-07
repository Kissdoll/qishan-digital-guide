// Source-based layout preview only; this does not emulate WeChat native widgets.
const fs = require("node:fs"),
  path = require("node:path"),
  vm = require("node:vm");
const root = path.resolve(__dirname, "../miniprogram");
const content = require(path.join(root, "utils/scenic-content.js"));
const mapPreview = process.argv.includes("--map");
const callPreview = process.argv.includes("--call");
const profilePreview = process.argv.includes("--profile");
const loginPreview = process.argv.includes("--login");
const pageSource = callPreview
  ? "pages/voice-call/index"
  : profilePreview
    ? "pages/profile/index"
  : loginPreview
    ? "pages/login/index"
  : mapPreview
    ? "components/scenic-map/index"
    : "pages/guide/index";
const seed = require(path.join(root, "utils/visitor-demo-data.js"));
const app = { loadBootstrap: async () => content, globalData: {} };
let definition;
vm.runInNewContext(
  fs.readFileSync(path.join(root, pageSource + ".js"), "utf8"),
  {
    require: (name) =>
      name.endsWith("/api")
        ? {
            media: (value) => value,
            token: () => "",
            request: async () => seed.visits,
          }
        : name.endsWith("scenic-flow")
          ? require(path.join(root, "utils/scenic-flow"))
          : content,
    Page: (value) => (definition = value),
    Component: (value) => (definition = value),
    setInterval: () => 1,
    clearInterval: () => {},
    getApp: () => app,
  },
);
const page = {
  data: structuredClone(definition.data),
  setData(values, callback) {
    Object.assign(this.data, values);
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
        callback({ width: 347, height: 568.4 });
      },
    };
  },
};
Object.assign(page, mapPreview ? definition.methods : definition);
page.data = structuredClone(definition.data);
(async () => {
  if (callPreview) {
    Object.assign(page.data, {
      demo: false,
      ready: true,
      phase: "speaking",
      status: "数字人正在回答",
      duration: "00:23",
      canInterrupt: true,
      items: [
        { id: "user-1", role: "user", content: "这里有哪些值得看的景点？" },
        {
          id: "assistant-1",
          role: "assistant",
          content:
            "您可以先打开景区地图，查看当前景点介绍，再选择适合自己的游览路线。",
        },
      ],
    });
  } else if (loginPreview) {
    page.data.register = process.argv.includes("--register");
  } else if (profilePreview && process.argv.includes("--logged-in")) {
    page.data.user = {
      nickname: "体验游客", phone: "", email: "", history_count: 3, feedback_count: 1,
    };
  } else if (mapPreview) {
    page.data.full = false;
    await page.load();
    await page.loadVisits(page.sequence);
    page.flowChange({ detail: { value: 720 } });
    page.data.showFlowSource = true;
    if (process.argv.includes("--visits")) page.data.showVisits = true;
  } else await page.onShow();
  page.data.demo = !callPreview;
  if (process.argv.includes("--drawer")) page.data.drawer = true;
  if (process.argv.includes("--conversation")) {
    page.data.messages = [
      {
        id: "preview-1",
        role: "user",
        content: "请介绍一下" + content.spots[0].name,
      },
      { id: "preview-2", role: "assistant", content: content.spots[0].desc },
    ];
    page.data.text = "还有什么游览建议？";
  }
  let template = fs
    .readFileSync(path.join(root, pageSource + ".wxml"), "utf8")
    .replace(
      /<demo-banner\s*\/>/,
      fs.readFileSync(
        path.join(root, "components/demo-banner/index.wxml"),
        "utf8",
      ),
    )
    .replace(/<privacy-gate\s*\/>/, "")
    .replace(/<movable-view\b/g, '<view data-movable="true"')
    .replace(/<\/movable-view>/g, "</view>")
    .replace(
      /<(\/?)(movable-area|cover-view|cover-image)(?=[\s>])/g,
      (_, end, tag) => "<" + end + (tag === "cover-image" ? "image" : "view"),
    )
    .replace(/<slider\b([^>]*?)\/>/g, '<input type="range" $1>')
    .replace(/<(map|star-rating)(\s[^>]*?)?\/>/g, "<$1$2></$1>")
    .replace(
      /<(\/?)(view|text|image|scroll-view|picker)(?=[\s>])/g,
      (_, end, tag) =>
        "<" +
        end +
        {
          view: "div",
          text: "span",
          image: "img",
          "scroll-view": "div",
          picker: "div",
        }[tag],
    )
    .replace(/<(div|span|textarea)(\s[^>]*?)?\/>/g, "<$1$2></$1>");
  const css = [
    "app.wxss",
    "components/demo-banner/index.wxss",
    pageSource + ".wxss",
  ]
    .map((file) => fs.existsSync(path.join(root, file)) ? fs.readFileSync(path.join(root, file), "utf8") : "")
    .join("\n")
    .replace(/(?<![\w.#-])page(?=\s*\{)/g, "body")
    .replace(
      /(?<![\w.#-])(view|image|text)(?=[\s,{>.:#])/g,
      (tag) => ({ view: "div", image: "img", text: "span" })[tag],
    )
    .replace(/(-?[\d.]+)rpx/g, (_, n) => Number(n) / 7.5 + "vw");
  const assets = {};
  for (const directory of ["assets", "assets/guide", "assets/scenic"])
    for (const file of fs.readdirSync(path.join(root, directory))) {
      if (!fs.statSync(path.join(root, directory, file)).isFile()) continue;
      const name = "/" + directory + "/" + file;
      assets[name] =
        "data:image/" +
        (file.endsWith(".png") ? "png" : "jpeg") +
        ";base64," +
        fs.readFileSync(path.join(root, name)).toString("base64");
    }
  const html = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>小程序首页源码布局预览（非真机）</title>
  <style>body{margin:0;font-family:'Microsoft YaHei','PingFang SC',sans-serif}button,textarea{font-family:inherit}button{border:0}img{object-fit:contain}img[mode="aspectFill"]{object-fit:cover}.conversation,.flow-list{overflow-y:auto}.guide-area{position:relative;overflow:hidden}[data-movable]{position:absolute}.flow-panel input[type=range]{width:90%;accent-color:#8470cd;margin:20px 5%}textarea{resize:none}${css}</style>
  <div id="preview"></div><script>
  const data=${JSON.stringify(page.data)}, assets=${JSON.stringify(assets)}, source=${JSON.stringify(template)};
  const expression=(text,scope)=>{try{return Function('s','with(s){return ('+text+')}')(scope)}catch(error){console.error(text,error);return ''}};
  const interpolate=(text,scope)=>text.replace(/{{([\\s\\S]*?)}}/g,(_,value)=>{const result=expression(value,scope);return result==null?'':String(result)});
  const unit=text=>text.replace(/(-?[\\d.]+)rpx/g,(_,n)=>Number(n)/7.5+'vw');
  function children(parent,scope,target){let taken=false;for(const child of parent.childNodes){
    if(child.nodeType===1){
      if(child.hasAttribute('wx:if')){taken=!!expression(child.getAttribute('wx:if').slice(2,-2),scope);if(!taken)continue}
      else if(child.hasAttribute('wx:elif')){if(taken)continue;taken=!!expression(child.getAttribute('wx:elif').slice(2,-2),scope);if(!taken)continue}
      else if(child.hasAttribute('wx:else')){if(taken)continue;taken=true}
      else taken=false;
    }
    render(child,scope,target);
  }}
  function render(node,scope,target){
    if(node.nodeType===3){target.append(document.createTextNode(interpolate(node.textContent,scope)));return}
    if(node.nodeType!==1)return;
    if(node.hasAttribute('wx:for')){const list=expression(node.getAttribute('wx:for').slice(2,-2),scope)||[];list.forEach((item,index)=>{const clone=node.cloneNode(true);clone.removeAttribute('wx:for');render(clone,{...scope,item,index},target)});return}
    const element=document.createElement(node.tagName);
    for(const attr of node.attributes){if(attr.name.startsWith('wx:')||attr.name.startsWith('bind'))continue;
      let value=unit(interpolate(attr.value,scope));if(['disabled','readonly'].includes(attr.name)&&value==='false')continue;
      if(attr.name==='src')value=assets[value]||value;
      element.setAttribute(attr.name,value);
    }
    if(node.tagName==='TEXTAREA')element.textContent=interpolate(node.getAttribute('value')||'',scope);
    else children(node,scope,element);
    if(element.hasAttribute('data-movable')){element.style.left=element.getAttribute('x')+'px';element.style.top=element.getAttribute('y')+'px';}
    target.append(element);
  }
  const tree=document.createElement('template');tree.innerHTML=source;children(tree.content,data,document.querySelector('#preview'));document.body.dataset.ready='true';
  </script>`;
  const target = path.resolve(
    __dirname,
    callPreview
      ? "../output/wechat-voice-call-layout-preview.html"
      : profilePreview
        ? "../output/wechat-profile-layout-preview.html"
      : loginPreview
        ? "../output/wechat-login-layout-preview.html"
      : mapPreview
        ? "../output/wechat-map-layout-preview.html"
        : "../output/wechat-guide-layout-preview.html",
  );
  fs.writeFileSync(target, html);
  console.log(target);
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
