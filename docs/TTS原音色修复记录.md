# TTS 原音色修复记录（2026-10-13）

## 根因与证据

实际运行目录是 `C:/Users/Lenovo/Desktop/AI数字导游`，Python 是 `D:/kissdoll/Anaconda3/envs/sadtalker/python.exe`，edge-tts 版本为 7.2.8。

旧合成端点 `speech.platform.bing.com/consumer/speech/synthesize/readaloud/edge/v1` 返回 HTTP 403，WebSocket 握手被拒绝，尚未开始合成。重新请求相同地址不会解决这一问题。音色列表仍可返回 322 个音色，晓晓仍在列表中；本机时间与响应中的服务器时间相差约 1 秒，库内部校时重试后依然 403。

上游 2026-10-12 提交的尚未发布修复说明了接口迁移：
https://github.com/rany2/edge-tts/pull/491

在同一电脑、同一网络、同一音色参数下，将合成地址切换为 `api.msedgeservices.com/tts/cognitiveservices/websocket/v1` 后成功返回音频。因此，本次原始 403 的有效修复是合成接口迁移，不是更换音色。鉴权继续使用 edge-tts 库的客户端令牌及签名机制。

此前的本地语音替代会导致声音与下拉框不一致。本次已删除本地语音实现、冷却降级逻辑及调用入口，前端也没有浏览器 speechSynthesis 替代。

## 最终实现

- `src/utils/edge_tts_compat.py`：仅为旧端点应用上游迁移兼容；已使用其它端点的未来版本保持原样。不修改 site-packages，不关闭证书验证。
- `src/utils/text2speech.py`：完整文本和所选 voice ID 原样交给在线合成；连接超时、限流等瞬时失败最多重试 3 次，间隔为 1 秒、2 秒。明确的 400/401/403/404 不进行外层重复尝试。最终失败时明确报错，不切换引擎或声音。
- 音频下载、PCM 转换及非空校验成功后，才原子替换输出文件。失败不发布部分音频，也不覆盖已有文件。长讲解使用随文本长度调整的生成超时。
- `app_sadtalker.py`：移除本地降级回调。如果明确选择的音色已不在形象的可用列表中，提示重新选择，禁止静默使用默认音色。未选择音色时仍使用该形象的正常默认值。

## 实际在线验证

通过 `tools/probe_original_voices.py` 使用应用同一 SSL 环境、同一 TTS 实现，真实请求全部六种音色：

| 音色 ID | 33 字样本时长 | 结果 |
| --- | ---: | --- |
| zh-CN-XiaoxiaoNeural | 7.39 秒 | 成功 |
| zh-CN-YunxiNeural | 7.49 秒 | 成功 |
| zh-CN-XiaoyiNeural | 7.51 秒 | 成功 |
| zh-CN-YunjianNeural | 7.68 秒 | 成功 |
| zh-HK-HiuMaanNeural | 8.59 秒 | 成功 |
| zh-TW-HsiaoChenNeural | 8.40 秒 | 成功 |

另验证晓晓 597 字长讲解：129.84 秒，4,154,958 字节 WAV。服务端句子边界事件包含最后一句“以上就是完整的长段语音测试，最后一句已经朗读完毕。”，正常结束合成流，输出通过 WAV 格式及非静音校验。

样本及原始统计保存在 `C:/Users/Lenovo/AppData/Local/Temp/guide-original-voices-xaryo_em/`。该目录可能被系统临时文件清理回收；探针可再次运行。

10 项 TTS/路线单元测试、23 项既有应用回归测试、2 项新增音色传递及禁止静默替换测试通过。应用回归测试通过不等于在线 TTS 每次成功；上表是单独的真实服务验证。

已重启桌面项目到 7861 端口，并通过实际 `_show_user_msg` → `chat_handler` 接口发送欢迎语，明确选择 `zh-CN-XiaoyiNeural`。应用返回 6.48 秒、207,438 字节、16kHz 单声道 WAV，音频地址 HTTP 200。服务日志确认使用晓伊；本次请求遇到一次 429 后以相同音色成功重试。

启动及验证日志：
`C:/Users/Lenovo/.codex/backups/guide-original-voice-startup.stdout.log`

## 已知边界

测试期间出现过连接重置、连接超时及 HTTP 429，和最初的 HTTP 403 不同。经现有网络及现有本地代理分别探测，均出现过成功及瞬时失败，不能据此断言某一种网络路径始终可靠。本次没有更改系统代理、TUN 或 DNS 设置。

本修复恢复同一在线服务的原始音色 ID，不保证外部服务永不超时或限流，也不承诺与历史音频逐字节相同。若重试仍失败，会显示失败，不使用其它声音蒙混完成。

修改前备份：`C:/Users/Lenovo/.codex/backups/tts-original-voice-20261013-113215/`。
