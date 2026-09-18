# assets/live2d/ 依赖获取

`live2d.html` 要跑起来需要下面这些文件。**它们都不能用包管理器自动装进来**，
原因各不相同，见每一节的说明。全部放好后目录应该长这样：

```
assets/live2d/
├── README-依赖获取.md          ← 本文件
├── live2dcubismcore.min.js
├── pixi.min.js
├── pixi-live2d-display.min.js
├── LICENSE-Live2D.txt
└── models/
    └── Hiyori/
        ├── Hiyori.model3.json
        ├── Hiyori.moc3
        ├── Hiyori.2048/          （贴图目录，名字可能是 .2048 或 .4096）
        └── ...                   （physics3.json / motion3.json 等）
```

---

## 1. 两个 MIT 库（可以直接下载）

```bash
cd assets/live2d

# pixi-live2d-display 0.4.0 的 cubism4 构建
curl -sL -o pixi-live2d-display.min.js \
  https://cdn.jsdelivr.net/npm/pixi-live2d-display@0.4/dist/cubism4.min.js

# PIXI.js 6.x —— **必须是 6.x，不能是 7.x**
curl -sL -o pixi.min.js \
  https://cdn.jsdelivr.net/npm/pixi.js@6.5.10/dist/browser/pixi.min.js
```

**注意 PIXI 的路径里那个 `browser/`。** 这是 2026-09-18 实测确认的坑，
不写清楚会浪费很多时间：

| 路径 | 结果 |
|---|---|
| `pixi.js@6.5.10/dist/pixi.min.js` | ❌ 不存在。npmmirror 和 jsdelivr **都**报 NOT_FOUND |
| `pixi.js@6.5.10/dist/pixi.js` | ❌ 不存在 |
| `pixi.js@6.5.10/dist/pixi.mjs` | ❌ 不存在 |
| `pixi.js@6.5.10`（让 CDN 自己挑入口） | ⚠️ 下得到，但拿到的是 **CommonJS**（满屏 `require`/`exports`），浏览器 `<script>` 执行不了 |
| `pixi.js@6.5.10/dist/browser/pixi.min.js` | ✅ **这个才对**，460 KB，`var PIXI=function(t){...}` |

真实目录结构（`https://data.jsdelivr.com/v1/packages/npm/pixi.js@6.5.10` 的清单）
只有两处 min 构建：`dist/cjs/pixi.min.js`（CommonJS）和 `dist/browser/pixi.min.js`（浏览器）。
**`dist/` 下没有 `pixi.min.js`**，所以凭直觉写的那个路径一定 404。

拿不准的时候别猜路径，直接问 CDN 要清单：

```cmd
curl -s -o "%TEMP%\pixi_files.json" "https://data.jsdelivr.com/v1/packages/npm/pixi.js@6.5.10"
```

**另一个坑：`pixi-live2d-display` 不能从 npmmirror 下。** 回的是
`[FORBIDDEN] "pixi-live2d-display" is not allow to unpkg files` —— 它被
npmmirror 的 unpkg 白名单明确禁止，换路径也没用，只能走 jsdelivr。而 `pixi.js`
在两个镜像上都下得动，只是路径要对。

**为什么锁 PIXI 6.x**：`pixi-live2d-display@0.4.0` 不兼容 PIXI 7 的 API。
装错版本的表现是一片白屏，控制台报 `PIXI.Application is not a constructor`
之类 —— 看起来特别像模型加载失败，很容易往模型那边查半天。页面里对这种情况
做了专门的报错文案，但最好的办法还是别装错。

**怎么确认下对了**：`pixi.min.js` 应该是 460 KB 上下，`pixi-live2d-display.min.js`
约 120 KB。任何一个是**几十到一两百字节**，那都是报错文本而不是 JS —— 直接
`type pixi.min.js` 看它写了什么，别当作成功。

## 2. Live2D Cubism Core 与示例模型

### 2a. Cubism Core —— **必须用 5.2，不能用最新的 6.x**

⚠️ **这是本项目耗时最久的一个坑，2026-09-18 花了很久才定位，别踩第二次。**

Core 直接用官方托管的地址下载（不用注册、不用下 SDK 压缩包）：

```bash
cd assets/live2d
curl -sL -o live2dcubismcore.min.js \
  https://cubism.live2d.com/sdk-web/core/05/live2dcubismcore.min.js
```

正确的文件是 **207,155 字节**。这个地址是 Live2D 官方下载页自己的脚本里写死的
（`https://cubism.live2d.com/sdk-web/js/download.js` 里的 `CUBISMCORE_PATHS`），
属于官方「hosting use」用途，不是野链。

**为什么不能用最新的**：`pixi-live2d-display 0.4.0` 是给 Cubism Core 4 写的，
而 **Core 6 改了 Drawables 的字段名**：

| | Core ≤5.2 | Core 6 |
|---|---|---|
| drawable 绘制顺序 | `drawables.renderOrders` | `drawables.drawOrders` |
| 模型级绘制顺序 | —— | 新增 `model.renderOrders` + `getRenderOrders()` |

框架读的是旧名字。装 Core 6 的表现分两段，**每段都极难查**：

1. **先整页白屏**，控制台报
   `Cannot read properties of undefined (reading '0') at doDrawModel`
   —— 报错栈全在压缩过的框架内部，看着像模型坏了，其实模型一点问题没有。
2. 补上兼容垫片后**不报错了，但模型变成一个几百像素的小点**。
   画布上只有 633 个非透明像素（总像素 52 万），而 `model.getBounds()`、
   缩放、贴图数量全部正常 —— 所有能想到的参数都是对的，就是画不出来。

官方托管地址只有 Core 5.2（`05/`）和 Core 6（`06/`，即 `core/` 默认）两个，
**没有 4.x**。5.2 仍然提供 `getDrawableRenderOrders`（旧名字），所以换上去就通。
`live2d.html` 里的兼容垫片会自动让路（它只在旧名字不存在时才补）。

**怎么确认换对了**：刷新后控制台应有

```
[CSM][I]Live2D Cubism Core version: 05.xx.xxxx
```

若是 `06.00.0001`，说明浏览器缓存里还是旧文件，换无痕窗口或加 `?v=N` 强刷。

### 2b. 示例模型（**必须你本人下载**）

模型和许可文件仍然要从官方 SDK 包里取。去官方下载页选「Cubism SDK for Web」：

> https://www.live2d.com/download/cubism-sdk/

需要注册 Live2D 账号并**同意许可条款**才能下载。这一步我不代做 —— 接受许可是
你的法律行为，而且 SDK 包有几百 MB，本来也该由你决定放在哪。

**注意：从最新 SDK 包里只取模型和许可文件，`Core/` 目录里的那个不要用**（那是
Core 6，见 2a）。下载解压后取两样：

| 从 SDK 包里取 | 放到 |
|---|---|
| `Samples/TypeScript/Demo/Resources/Hiyori/` 整个目录 | `assets/live2d/models/Hiyori/` |
| `LICENSE.txt`（或包里的许可文件） | `assets/live2d/LICENSE-Live2D.txt` |

想多放几个模型就多拷几个目录，比如 `Haru/`、`Mao/`。**不用改任何代码** ——
`app_sadtalker.py` 启动时会扫 `models/` 下所有 `*.model3.json` 并把清单注入页面。

模型能不能被 Core 5.2 读，取决于 `.moc3` 的格式版本号（文件第 5 个字节）：

| 版本号 | 含义 |
|---|---|
| 3 | Cubism 4 时代格式 —— **Hiyori 就是这个，Core 5.2 读得了** |
| 5 / 6 | Cubism 5/6 格式 —— 新导出的人物模型可能是这个，用 5.2 读不了 |

换自制模型后如果加载失败，先查这个字节。

---

## 许可说明（重要，别跳过）

这个项目是**个人/学生的参赛作品，非商业用途**。在这个前提下：

- **Cubism SDK 免费商用**，无需申请 Release License。Live2D 的门槛是「最近一个
  财年总收入低于 1000 万日元的个人 / 学生 / 社团」，你远在门槛之下。
- **Cubism Core（`live2dcubismcore.min.js`）属于「可再分发代码」**，允许随作品
  分发，前提是**保留许可声明** —— 这就是为什么 `LICENSE-Live2D.txt` 必须一起
  放进版本库，不能删。
- **示例模型（Hiyori / Haru 等）适用 Free Material License**，可以用于作品演示。

两条需要你自己拿捏的边界：

1. **`pixi-live2d-display` 是第三方社区项目（MIT），不是 Live2D 官方**。它能用，
   也很成熟，但它对 Cubism Core 是「自托管」用法。Live2D 官方对自托管的表述
   在不同文档里并不完全一致 —— 主流读法是允许的（Core 明确列在可再分发清单里），
   但如果你要较真，最稳的是走 Cubism SDK for Web 官方示例的加载方式。
2. **赛后将作品转为实际运营时，上面「非商业」这个前提就没了**，届时需要重新评估
   授权。现在不影响开工。

---

## 3. 验收

不依赖 Gradio，直接双击跑：

```
双击 assets/live2d.html
```

- 模型出现、会眨眼、有呼吸 → 渲染通了
- 左上角出现「本地试听」，选一段**中文语音 wav** → 嘴跟着张合 → 口型通了
- 嘴张不满 / 一直张着不闭 → 调 `live2d.html` 顶部的 `CONFIG.MOUTH_GAIN`，
  见那里的注释

这一步不通过就别往 Gradio 里接 —— 接入之后要排查的东西只会更多。
