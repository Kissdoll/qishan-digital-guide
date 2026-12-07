# 旗山万佛寺 · AI 数字导游

[打开网页预览](https://kissdoll.github.io/qishan-digital-guide/) · [下载 Android 调试版](https://github.com/Kissdoll/qishan-digital-guide/raw/refs/heads/main/AI%E6%95%B0%E5%AD%97%E5%AF%BC%E6%B8%B8-Android-%E8%B0%83%E8%AF%95%E7%89%88.apk)

网页预览提供景点资料查询、导览地图、游览路线和演示评价。完整的千问问答、数字人视频、语音、登录及各角色工作台由 Python 后台提供。

## 本地运行

- 电脑网页端运行 `启动器/电脑网页端/启动数字导游.bat`，浏览器打开 `http://127.0.0.1:7861`。
- 网页、小程序和 Android App 同时使用时，运行 `启动器/启动多端联调.bat`。参见[启动器使用说明](启动器/使用说明.md)。
- 安卓手机直接安装项目主目录的 APK。修改 App 后可运行 `启动器/手机移动端/构建Android安装包.bat` 重新打包，详见 [Android 使用说明](android/README.md)。
- 微信 AppID 和局域网地址按实际环境配置，详见[小程序使用说明](miniprogram/README.md)。

Windows 批处理文件使用本项目配置的 sadtalker Python 环境，换电脑时需调整解释器路径。新环境需要安装 Python 依赖、FFmpeg 和 SadTalker 权重，Live2D 示例模型来源见 [Live2D 依赖说明](assets/live2d/README-依赖获取.md)。各环境使用自己的账号数据和 API 凭据。

## GitHub Pages

`main` 上的工作流运行 `node tools/build_github_pages.cjs`，从项目内已有的公开导览资源生成静态网页并发布。
