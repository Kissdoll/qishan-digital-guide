# AI数字导游 Android 客户端

在 Android Studio 打开本目录 `android`，等待 Gradle 同步后运行 `app`。应用包名为 `cn.qishan.guide`，支持 Android 8.0 及以上。

## 在自己的手机上使用

1. 安装 `AI数字导游-Android-调试版.apk`。也可以在 Android Studio 选择已开启 USB 调试的手机，点击 Run 安装。
2. 手机和电脑连接同一个可互访的 Wi-Fi。
3. 先结束占用 7861 端口的旧导游后端，再运行项目根目录 `启动器/手机移动端/启动Android手机联调.bat`，保持窗口运行。
4. 在手机浏览器打开启动窗口显示的 `/mini-api/health` 地址，确认返回 `status` 为 `ok`。
5. 打开 Android 应用，打开左上角菜单并选择“服务连接”，填写窗口显示的 API 地址，结尾为 `/mini-api`，点击保存。
6. 在个人中心登录现有账号。注册入口创建普通游客账号，志愿者、工作人员和管理员由管理员分配。
7. 登录后，个人中心按服务端角色显示工作台。电脑后台与手机使用同一套账号、景区资料和业务记录。

应用使用新增 Android 后端入口，工作台依赖 `/mini-api/mobile/` 接口。旧的小程序后端仍能提供游客通用接口，Android 四类角色联调请使用上述 Android 启动器。

## 四类角色

| 角色 | 已接入的业务 |
| --- | --- |
| 游客 | 注册、账号/手机/邮箱登录、微信扫码确认登录、退出、头像/昵称/密码、文字和图片问答、语音输入、朗读、实时语音通话、Live2D、照片数字人视频、景区导览图与地理地图、定位、景点详情、默认路线偏好、实时定位或手选景点规划下一站并在地图查看、半星评价、点赞踩、回复、个人记录、内部产品建议 |
| 志愿者 | 游客功能、真实定位签到、签退、服务时长与历史记录、工作人员联系人、私有调度对话及最多四张附图 |
| 工作人员 | 游客功能、在岗志愿者与签到位置、签到签退历史、志愿调度对话、工作反馈及处理对话、按类别和日期筛选反馈、运营五类报表、日期筛选、统计图示和AI多轮分析 |
| 管理员 | 游客功能、工作反馈及处理对话、用户新增/角色/封禁/解封/删除/长期未登录游客清理、景点介绍与图片/新增删除、选取地图景点并调整路线站点顺序、评论维护与审核、对话记录和产品建议维护、照片形象新增/重命名/删除、形象分语言音色配置和音色库维护 |

角色授权沿用 `user_auth.ROLES`。工作人员具有运营数据权限，管理员具有后台管理权限。产品开发者继续使用电脑端。Android 登录使用服务端生成的 `android` 会话标识，浏览器和微信小程序原有手机权限规则继续生效。

## 数字人与语音

- 底栏“AI导游”用于对话。右侧的加号气泡开启新对话，旁边的时钟打开历史记录。开启新对话后，历史讲解仍可查看。
- 在“个人中心”→“设置”→“数字人设置”预览并选择形象、讲解语言和音色。AI 模型显示景区的千问 Qwen 配置。底栏“游览偏好”可查看、选择和保存默认路线。
- 实时形象使用项目现有 Live2D 模型，在本地隔离画布渲染。问答、表单、账号、录音和音频控制由 Android 实现。
- “数字人讲解”在 Live2D 形象下播放原音色语音，并由音频幅值驱动口型。照片形象调用电脑 SadTalker 生成完整 MP4，在原生播放器播放。
- 照片视频需要电脑上的模型、权重、FFmpeg 和 GPU/CPU 推理环境，生成时保持页面打开。
- 实时通话采用 16kHz 单声道 PCM 收音、WebSocket 传输和 24kHz PCM 流式播放，支持字幕、关闭麦克风、打断、挂断和会话记录同步。
- 语音输入最长60秒，识别完成后先显示文字，由用户确认发送。
- 应用进入后台会结束录音和通话，停止音视频播放并释放音频焦点。
- 微信扫码登录展示后端生成的小程序登录码，需另一台设备的微信扫描并确认。它沿用已经配置的小程序凭据。

## 模拟器和 USB

运行 `启动器/电脑网页端/启动数字导游.bat` 后，模拟器 API 地址填 `http://10.0.2.2:7861/mini-api`。

USB 真机可先执行以下命令，再在 App 中填 `http://127.0.0.1:7861/mini-api`。

```powershell
& "$env:LOCALAPPDATA/Android/Sdk/platform-tools/adb.exe" reverse tcp:7861 tcp:7861
```

同一后端进程同时提供游客与 Android 工作台接口，共用原项目 JSON 文件锁。手机需要同时连接网页和小程序后台时，使用 `启动器/启动多端联调.bat`。启动一个后端即可。

## 构建

使用 JDK 17 或21、Android SDK 35。工程包含 Gradle Wrapper，首次同步需要访问 Google Maven 和 Maven Central。

```powershell
cd android
.\gradlew.bat :app:assembleDebug :app:lintDebug
```

输出位于 `app/build/outputs/apk/debug/app-debug.apk`。桌面项目的中文路径已经在工程配置中处理。本机 `local.properties` 保存 SDK 路径，由 Android Studio 按机器环境生成。

工程包含 Live2D 运行库、地图资源和许可文件。从新克隆构建时，按 [Live2D 依赖说明](../assets/live2d/README-依赖获取.md) 获取 Hiyori 示例模型，并从 Live2D 官方样例获取 Chitose。把模型运行文件放到 `app/src/main/assets/live2d/models/Hiyori/` 和 `app/src/main/assets/live2d/models/Chitose/`；入口分别为 `Hiyori.model3.json`、`Chitose.model3.json`。项目主目录提供的 APK 已包含这些运行资源。公开发行时沿用项目相应资源许可要求。当前交付为本机调试签名 APK。

## 验证

2026年12月6日完成调试 APK 构建与签名校验、59项服务端回归和7组 Android 14 模拟器集成测试。Lint 有 0 项错误和 25 项提示，涉及界面文字资源化、可访问性和依赖等。

```powershell
& 'D:/kissdoll/Anaconda3/envs/sadtalker/python.exe' -m unittest tools.test_android_api tools.test_visit_history tools.test_miniprogram_api tools.test_miniprogram_voice tools.test_login_devices tools.test_route_management tools.test_work_inline tools.test_work_feedback_cards tools.test_voice_language_management
```

Android 设备集成测试使用 `tools/serve_android_fixture.py` 的隔离服务，默认端口18761。其账号、业务写入与附件位于临时目录，AI、ASR、TTS和照片视频使用可重复的测试替身。模拟器测试源码位于 `app/src/androidTest/`，覆盖游客接口、账号隔离、主要页面、Live2D与地图渲染、数字人设置入口、新对话与历史保留、选取路线出发点、推进下一站、地图标点及返回路线、原生发送、半星、PCM通话、MP4播放和四类角色工作台。

```powershell
.\gradlew.bat :app:assembleDebug :app:assembleDebugAndroidTest
adb install -r app/build/outputs/apk/debug/app-debug.apk
adb install -r app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk
adb shell am instrument -w cn.qishan.guide.test/cn.qishan.guide.SmokeInstrumentation
```

真实手机的相机、GPS、系统权限弹窗、外部地图、跨网络服务器、微信身份和实际AI/语音/视频模型调用，还需连接实际设备与服务验证。模拟器记录不能代替这些验收。

应用内可配置 HTTPS 后台，局域网调试允许私有IP的 HTTP。公网部署同时代理 `/mini-api/` 和 WebSocket 路径，沿用项目现有单进程部署方式。
