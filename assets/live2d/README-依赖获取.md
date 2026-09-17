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

## 2. Live2D Cubism Core 与示例模型（**必须你本人下载**）

去官方下载页，选「Cubism SDK for Web」：

> https://www.live2d.com/download/cubism-sdk/

需要注册 Live2D 账号并**同意许可条款**才能下载。这一步我不代做 —— 接受许可是
你的法律行为，而且 SDK 包有几百 MB，本来也该由你决定放在哪。

下载解压后从这个包里取三样东西：

| 从 SDK 包里取 | 放到 |
|---|---|
| `Core/live2dcubismcore.min.js` | `assets/live2d/live2dcubismcore.min.js` |
| `Samples/TypeScript/Demo/Resources/Hiyori/` 整个目录 | `assets/live2d/models/Hiyori/` |
| `LICENSE.txt`（或包里的许可文件） | `assets/live2d/LICENSE-Live2D.txt` |

想多放几个模型就多拷几个目录，比如 `Haru/`、`Mao/`。**不用改任何代码** ——
`app_sadtalker.py` 启动时会扫 `models/` 下所有 `*.model3.json` 并把清单注入页面。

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
