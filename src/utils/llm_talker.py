import os
import traceback
import time
import requests


class LLMNetworkError(RuntimeError):
    """The shared DashScope transport failed; changing model names cannot fix it."""


def _call_with_network_retry(call, **kwargs):
    """Retry one failed connection, preserve certificate checks and proxy policy."""
    for attempt in range(2):
        try:
            return call(**kwargs)
        except (requests.exceptions.ConnectionError,
                requests.exceptions.ConnectTimeout) as exc:
            if attempt == 0:
                print('[LLM] 网络连接失败，重试当前模型一次…')
                time.sleep(0.5)
                continue
            raise LLMNetworkError(
                '暂时无法连接 AI 服务。请检查网络；如开启了 FlClash 等全局代理，'
                '请改用规则模式，并让 dashscope.aliyuncs.com 走直连后重试。'
            ) from exc
        except requests.exceptions.Timeout as exc:
            raise LLMNetworkError('AI 服务响应超时，请稍后重试。') from exc

try:
    import dashscope
    from dashscope import Generation
    HAS_DASHSCOPE = True
except ImportError:
    HAS_DASHSCOPE = False

# 看图（多模态）单独一个开关。为什么不合并进上面那个 try：万一 dashscope 版本
# 老到没有 MultiModalConversation，只该让「看图讲解」这条链路降级，绝不能把整个
# 文本问答一起拖死 —— 两者是独立的调用接口（Generation / MultiModalConversation）。
try:
    from dashscope import MultiModalConversation
    HAS_VL = True
except ImportError:
    HAS_VL = False


# ---------------------------------------------------------------------------
# 每个模型各自的额外调用参数
# ---------------------------------------------------------------------------

# **必须按模型查表，不能无条件传 enable_thinking** —— 这是实测结论
# （tools/probe_model_ids.py），不是推测：
#   - qwen3.7-max 默认**开着**思考：不传 4.3s / 思考 237 tokens，传 False 后
#     1.2s / 无思考。旗舰档这一条是唯一真正必需的。
#   - qwen-flash / qwen-plus / qwen3-max / qwen-max 默认就是非思考态，加这个键
#     是防御性的（平台若哪天翻默认值，我们不至于被动变慢）。
#   - 新 VL（qwen3-vl-plus / qwen3-vl-flash）默认就是非思考态，传了是空操作
#     → 表项显式留空 {}，表示「已确认过」，与「忘了填」区分开。
#
# ⚠️ 为什么 _extra_kwargs 要对未知键 raise：dashscope 把未知 kwargs **原样发到
# 服务端**（generation.py:169-170 是 `is not None` 判定 → :295 合并进 parameters
# → api_request_data.py:46-48 无白名单逐键写入）。所以键名打错（比如 enable_think）
# **本地不报任何错**，被服务端当未知参数忽略 → 思考照旧开着 → 延迟悄悄变长，
# 而所有日志都显示成功。这条 raise 是唯一的防线。
_MODEL_EXTRA = {
    'qwen-flash':     {'enable_thinking': False},
    'qwen-plus':      {'enable_thinking': False},
    'qwen3.7-max':    {'enable_thinking': False},   # 实测默认开着，这条是必需的
    'qwen3-max':      {'enable_thinking': False},
    'qwen-max':       {'enable_thinking': False},
    'qwen3-vl-plus':  {},                           # 实测默认就是非思考态
    'qwen3-vl-flash': {},
}

_ALLOWED_EXTRA_KEYS = {'enable_thinking', 'thinking_budget'}

# 单次请求超时（秒）。键名是 request_timeout，**不是 timeout** —— 写成 timeout 会
# 掉进 parameters 被当未知参数发给服务端，等于没设。见
# dashscope/common/constants.py:21 与 api_entities/api_request_factory.py:33。
# 超时会抛异常，被 _try_call 的 except 接住 → 天然就是「该候选失败、落下一个」。
#
# 两点局限，别误解：① requests 的标量 timeout 是 connect + 单次 socket read，
# **不是端到端墙钟**；② 它**不覆盖图片上传**（utils/oss_utils.py:98 上传超时硬编码
# 3600），而 VL 首包延迟的主因正是图大小。别指望加超时能治 VL 慢。
REQUEST_TIMEOUT_TEXT = 30
REQUEST_TIMEOUT_VL = 45


def _extra_kwargs(model_name):
    """按模型名返回额外调用参数。未知模型返回空 dict（= 维持现状）。"""
    extra = _MODEL_EXTRA.get(model_name) or {}
    bad = set(extra) - _ALLOWED_EXTRA_KEYS
    if bad:
        raise ValueError(
            f'_MODEL_EXTRA[{model_name!r}] 含非法键 {bad}。未知键会被 dashscope '
            f'静默透传给服务端、本地不报错 —— 也就是「以为关了思考，其实没关」。')
    return dict(extra)


def _usage_brief(resp):
    """从 response 里取 finish_reason 与 reasoning tokens，拼成日志后缀。

    为什么要这个：原先 response 对象在 _try_call 里被整个丢弃，于是两件事都不可见
    —— (a)「思考真的关了吗」无法验证（只剩耗时，而耗时短也可能是网络好）；
    (b) 若某候选思考没关、max_tokens 被思维链吃光 → 空 content → 静默落到下一个
    候选，日志里和「模型不存在」长得一模一样。补上这两个字段，这两类才查得动。
    """
    finish, reason = None, None
    try:
        choices = getattr(resp.output, 'choices', None)
        if choices:
            finish = getattr(choices[0], 'finish_reason', None)
    except Exception:
        pass
    try:
        usage = getattr(resp, 'usage', None)
        if isinstance(usage, dict):
            det = usage.get('output_tokens_details') or {}
            reason = det.get('reasoning_tokens', usage.get('reasoning_tokens'))
    except Exception:
        pass
    bits = []
    if finish:
        bits.append(f'finish={finish}')
    if reason:
        bits.append(f'思考tokens={reason}')
    return (' ' + ' '.join(bits)) if bits else ''


def _plain(messages):
    """只保留 role / content，削掉 images、spot 等附加键。

    ★ 这是「聊天历史新增 images 字段」唯一的闸门。
    DashScope 是把 messages 原样序列化后发出去的（见下面 _try_call），历史条目上
    挂的 images/spot 属于未知字段，会被参数校验拒掉。削平放在这里、而不是要求每个
    调用方记得别传 —— 加字段的人不会去翻谁在发请求，但所有请求都必经这个函数。
    """
    return [{'role': m.get('role', 'user'), 'content': m.get('content', '')}
            for m in messages]


def _to_parts(content):
    """归一成多模态的 parts 列表：str → [{'text': s}]，已是 list 则原样。

    注意 VL 的 parts 与 Gradio Chatbot 的 content 是两套完全不同的格式，
    别混：这里是 DashScope 的 [{'text':..}, {'image':..}]，Gradio 那边是
    字符串或 (路径, alt) 元组，见 app_sadtalker._history_to_chatbot。
    """
    if isinstance(content, str):
        return [{'text': content}] if content else []
    return [p for p in (content or []) if isinstance(p, dict)]


def _merge_into_last(deduped, msg):
    """把 msg 合并进 deduped 末尾（两者同角色）。**content 类型安全**。

    原来这里是 `deduped[-1]['content'] += '\\n' + msg['content']`，它要求两边都是
    str。多模态的 content 是 parts 列表，str + list 会直接 TypeError。所以：
    两边都是 str 时走原路径（行为一字不变），否则双双升格成 parts 再拼。
    """
    prev = deduped[-1]
    a, b = prev.get('content'), msg.get('content')
    if isinstance(a, str) and isinstance(b, str):
        prev['content'] = a + '\n' + b
    else:
        prev['content'] = _to_parts(a) + _to_parts(b)
    return prev


def _image_part(path):
    """本地图片 → DashScope 多模态 part。

    为什么是 file:// 前缀：SDK 的 oss_utils 认这个前缀，会把文件**上传到
    DashScope 的临时 OSS** 换成 https URL 再发出去。两个后果：
      (a) 文件必须真实存在，否则抛 InvalidInput；
      (b) 每次调用都要重传一遍 —— 所以 app_sadtalker._prepare_image_for_vl
          会先把图压到最长边 1024，那不是优化，是必需。
    用 file:// 而不是裸路径：裸 Windows 路径里的 'C:' 冒号在 urlparse 里会有歧义。
    """
    return {'image': 'file://' + os.path.abspath(path).replace('\\', '/')}


class LLMTalker():
    """Qwen LLM via DashScope API."""

    def __init__(self, api_key=None) -> None:
        # 模型列表 = 前端「AI 模型」下拉框的 choices（app_sadtalker.py:2535 取一次
        # 快照）。**顺序即下拉框顺序**，第一项是默认档。
        #
        # 这里每个名字都是 tools/probe_model_ids.py 实测能调通的。凡 2026-10-10 在册
        # 下线的名字（qwen-turbo、qwen-vl-max、qwen-vl-plus 及其 -latest）一律不再
        # 出现 —— 公告 #118177，下线后报的是 403 access_denied，**报文里不含「已
        # 下线」字样**，照日志看会像欠费或权限问题，所以留着它们不算「退路」。
        self.models = {
            'qwen-flash':  'qwen-flash',   # 默认：延迟优先（接替 10-10 下线的旧默认档）
            'qwen-plus':   'qwen-plus',
            'qwen3.7-max': 'qwen3.7-max',
            'qwen-max':    'qwen-max',     # 10-10 不在册，留作应急退路
        }
        # 降级链（调用失败时依次尝试）。原则：**不要跨档乱跳** —— 若 flash 一失败
        # 就落到 max，游客会在最糟的时刻拿到最慢的模型。链条按「快到慢」走，且每条
        # 都以一个确定可用的名字收尾。
        self._fallbacks = {
            'qwen-flash':  ['qwen-plus', 'qwen3-max'],
            'qwen-plus':   ['qwen-flash', 'qwen3-max'],
            'qwen3.7-max': ['qwen3-max', 'qwen-max'],
            'qwen-max':    ['qwen3-max', 'qwen-plus'],
            'qwen3-max':   ['qwen-max', 'qwen-plus'],
        }
        self.default_model = 'qwen-flash'
        # 看图链路（多模态）与文本链路是两套独立模型，不进上面那个 models 表 ——
        # 那张表是给前端下拉框用的，把 vl 名字混进去会让游客能选到它，而选它再问
        # 纯文字问题是浪费（VL 比 flash 慢且贵）。
        #
        # ⚠️ 这个属性**曾经是死代码**：两个调用点都显式传了 model（app_sadtalker 传
        # VL_MODEL、_diag_vl 传 A.VL_MODEL），所以改它零效果、也不报错。现在 app 侧
        # 改成读 LLM_INSTANCE.vl_default_model，这里才是唯一来源。
        #
        # 为什么是 plus 而不是 flash：实测 flash 答一张图 **146 字**、plus 只有
        # 60 字，而本应用回复上限 160 字且要送 TTS —— flash 反而更啰嗦、语音更久。
        self.vl_default_model = 'qwen3-vl-plus'
        self._vl_fallbacks = {
            # 只能建在新一代内部：两个旧 VL（qwen-vl-max / qwen-vl-plus）**同批在
            # 10-10 全死**，把它们留作「退路」是假的。
            'qwen3-vl-plus':  ['qwen3-vl-flash'],
            'qwen3-vl-flash': ['qwen3-vl-plus'],
        }
        self.api_key = api_key or os.getenv('DASHSCOPE_API_KEY')
        self._check_model_table()

    def _check_model_table(self):
        """启动自检：凡会出现在调用链上的名字，都必须在 _MODEL_EXTRA 里有显式条目。

        重点不是「有没有关思考」，而是**有没有人替这个模型做过决定** —— 每个模型的
        思考默认状态不同（实测：qwen3.7-max 默认开着，qwen-flash 默认关着），从代码
        上看不出来，漏了就是静默变慢。值为 {} 也算过关，表示「已确认它不需要额外
        参数」，与「忘了填」区分开。

        只告警不抛异常：一张过期的小表不该让整个应用起不来。
        """
        names = set(self.models) | set(self._fallbacks)
        for v in self._fallbacks.values():
            names.update(v)
        names.add(self.vl_default_model)
        names |= set(self._vl_fallbacks)
        for v in self._vl_fallbacks.values():
            names.update(v)
        missing = sorted(n for n in names if n not in _MODEL_EXTRA)
        if missing:
            print(f'[LLM] 警告：这些型号没在 _MODEL_EXTRA 里登记 {missing} —— '
                  f'它们的思考模式将按平台默认走，可能悄悄变慢。'
                  f'若确认不需要额外参数，显式登记为 {{}}。')

    def _resolve_api_key(self, api_key=None):
        key = api_key or self.api_key
        if not key:
            raise RuntimeError(
                "未配置 DashScope API Key。\n"
                "请去 https://dashscope.aliyun.com 获取 Key，"
                "然后设置环境变量：set DASHSCOPE_API_KEY=sk-xxx"
            )
        return key

    def _try_call(self, model_name, messages, temperature, top_p, max_tokens):
        """单次 API 调用，返回 (ok, response_or_error, 日志后缀)。"""
        try:
            response = _call_with_network_retry(Generation.call,
                model=model_name,
                messages=messages,
                result_format='message',
                temperature=temperature,
                top_p=top_p,
                max_tokens=max_tokens,
                request_timeout=REQUEST_TIMEOUT_TEXT,
                **_extra_kwargs(model_name),
            )
        except LLMNetworkError:
            raise
        except Exception as e:
            return False, str(e), ''

        if response.status_code != 200:
            code = getattr(response, 'code', 'unknown')
            msg = getattr(response, 'message', str(response))
            return False, f"[{response.status_code}] code={code}, msg={msg}", ''

        if (response.output is None
                or response.output.choices is None
                or len(response.output.choices) == 0):
            return False, (f"API 返回空内容（模型不存在或余额不足）"
                           f"{_usage_brief(response)}"), ''

        content = response.output.choices[0].message.content
        if not content:
            # 空回复最常见的成因是「思考没关、max_tokens 被思维链吃光」，所以必须把
            # usage 带出来 —— 不带的话它和「模型不存在」在日志里无法区分。
            return False, f"API 返回空回复{_usage_brief(response)}", ''

        return True, content, _usage_brief(response)

    def test(self, messages, model=None,
             system_prompt=None, api_key=None,
             temperature=0.85, top_p=0.8, max_tokens=400):
        """Call Qwen and return response text. 自动尝试备选模型名。

        **默认参必须是 None，不能写死某个型号名。** 原先写的是 'qwen-turbo'，而下面
        有 `model_name = model or self.default_model` —— 恒真的字符串让 default_model
        永远不生效。而后台画像那一路（user_profile.py）恰恰不传 model，于是一直吃写死
        的旧型号：改 default_model 带不动它，还不报错。
        """
        if not HAS_DASHSCOPE:
            raise RuntimeError("[LLM] dashscope 未安装")

        key = self._resolve_api_key(api_key)
        dashscope.api_key = key

        # 构建完整消息列表。_plain 会把历史条目上的 images/spot 等附加键削掉 ——
        # 那些键是聊天界面用的，发出去会被 API 拒掉，见 _plain 的说明。
        full_messages = []
        if system_prompt and system_prompt.strip():
            full_messages.append({'role': 'system', 'content': system_prompt.strip()})
        full_messages.extend(_plain(messages))

        # 去重：合并连续同角色消息（类型安全版，见 _merge_into_last）
        deduped = []
        for msg in full_messages:
            if deduped and deduped[-1]['role'] == msg['role']:
                _merge_into_last(deduped, msg)
            else:
                deduped.append(dict(msg))
        full_messages = deduped

        # 确定要尝试的模型名列表
        model_name = model or self.default_model
        candidates = [model_name] + self._fallbacks.get(model_name, [])
        # 去重
        seen = set()
        unique_candidates = []
        for c in candidates:
            if c not in seen:
                seen.add(c)
                unique_candidates.append(c)

        # 这里原先有一段「把候选名动态写回 self.models 以便 UI 也能用」——已删。
        # 它是死代码：app_sadtalker.py:2535 的 choices=list(LLM_INSTANCE.models.keys())
        # 在构建期取一次快照，之后再改 self.models 也到不了界面。留着只会让人以为
        # 下拉框会跟着变。
        errors = []
        for candidate in unique_candidates:
            print(f'[LLM] 尝试 {candidate} ...')
            ok, result, brief = self._try_call(candidate, full_messages,
                                               temperature, top_p, max_tokens)
            if ok:
                print(f'[LLM] {candidate} 成功, {len(result)} chars{brief}')
                return result
            print(f'[LLM] {candidate} 失败: {result[:120]}')
            errors.append(f"{candidate}: {result}")

        raise RuntimeError(
            f"所有模型名均调用失败:\n" + "\n".join(errors)
        )

    def stream(self, messages, model=None, cancelled=None):
        """通话专用增量输出；已经输出正文后不跨模型重放回答。"""
        if not HAS_DASHSCOPE:
            raise RuntimeError('未安装语音问答所需的模型 SDK。')
        dashscope.api_key = self._resolve_api_key()
        selected = model or self.default_model
        for candidate in dict.fromkeys([selected, *self._fallbacks.get(selected, [])]):
            emitted = False
            response = None
            try:
                response = Generation.call(model=candidate, messages=_plain(messages),
                                           result_format='message', stream=True, incremental_output=True,
                                           max_tokens=500, request_timeout=20, **_extra_kwargs(candidate))
                for chunk in response:
                    if cancelled is not None and cancelled.is_set():
                        return
                    if chunk.status_code != 200:
                        raise RuntimeError('模型流式请求失败。')
                    text = chunk.output.choices[0].message.content
                    if text:
                        emitted = True
                        yield text
                if emitted:
                    return
            except Exception:
                if emitted:
                    raise
            finally:
                if response is not None and hasattr(response, 'close'):
                    response.close()
            if cancelled is not None and cancelled.is_set():
                return
        raise RuntimeError('AI 服务暂时无法回复，请稍后重试。')

    # ------------------------------------------------------------------
    # 看图讲解（多模态）
    # ------------------------------------------------------------------

    def _try_call_vl(self, model_name, messages, temperature, top_p, max_tokens):
        """VL 单次调用，返回 (ok, 文本 或 错误, 日志后缀)。"""
        try:
            response = _call_with_network_retry(MultiModalConversation.call,
                model=model_name,
                messages=messages,
                result_format='message',
                temperature=temperature,
                top_p=top_p,
                max_tokens=max_tokens,
                request_timeout=REQUEST_TIMEOUT_VL,
                **_extra_kwargs(model_name),
            )
        except LLMNetworkError:
            raise
        except Exception as e:
            return False, str(e), ''

        if response.status_code != 200:
            code = getattr(response, 'code', 'unknown')
            msg = getattr(response, 'message', str(response))
            return False, f"[{response.status_code}] code={code}, msg={msg}", ''

        if (response.output is None
                or response.output.choices is None
                or len(response.output.choices) == 0):
            return False, (f"API 返回空内容（模型不存在或余额不足）"
                           f"{_usage_brief(response)}"), ''

        # ★ VL 的 message.content 是 **list**，不是 str（SDK 里声明为
        # Union[str, List]，典型形态 [{'text': '这是万佛殿……'}]）。
        # 不在这里拼成 str 的话，下游 len() / .strip() / TTS 会连环崩，
        # 而报错信息会指向 TTS —— 从那里反推回多模态要绕很远，所以在这里收口。
        content = response.output.choices[0].message.content
        if isinstance(content, str):
            text = content
        else:
            text = ''.join(p.get('text', '') for p in (content or [])
                           if isinstance(p, dict) and p.get('text'))
        text = (text or '').strip()
        if not text:
            return False, f"API 返回空回复{_usage_brief(response)}", ''

        return True, text, _usage_brief(response)

    def test_vl(self, messages, image_paths, model=None, system_prompt=None,
                api_key=None, temperature=0.7, top_p=0.8, max_tokens=400):
        """看图讲解。image_paths 是**本轮**上传图片的本地绝对路径列表。

        与 test() 的两点不同：
          1. 返回 (文本, 实际跑通的模型名)。多返回一个是给 log_chat 用的 ——
             模型名可能因 403 落到备选名上，日志里记错的话，后台会把 VL 调用
             统计成文本模型。
          2. 历史条目**刻意不带图**。只有本轮新传的图会挂到最后一条 user 消息上；
             追问不复用旧图（VL 更慢更贵，复用就得每轮都走多模态）。
        """
        if not HAS_VL:
            raise RuntimeError(
                "[LLM] 当前 dashscope 不支持 MultiModalConversation，请升级 dashscope")

        key = self._resolve_api_key(api_key)
        dashscope.api_key = key

        # 多模态的 content 一律是 parts 列表，system 也不例外
        full_messages = []
        if system_prompt and system_prompt.strip():
            full_messages.append({'role': 'system',
                                  'content': [{'text': system_prompt.strip()}]})
        for m in _plain(messages):
            full_messages.append({'role': m['role'],
                                  'content': _to_parts(m['content'])})

        # 本轮图片挂到最后一条 user 消息上。图片放在文字**前面**（官方示例的顺序，
        # 先图后问更稳）。若一条 user 消息都没有，就补一条纯图消息，别让图丢失。
        if image_paths:
            for m in reversed(full_messages):
                if m['role'] == 'user':
                    m['content'] = [_image_part(p) for p in image_paths] + m['content']
                    break
            else:
                full_messages.append({'role': 'user',
                                      'content': [_image_part(p) for p in image_paths]})

        deduped = []
        for msg in full_messages:
            if deduped and deduped[-1]['role'] == msg['role']:
                _merge_into_last(deduped, msg)
            else:
                deduped.append(dict(msg))
        full_messages = deduped

        head = [model or self.vl_default_model]
        head += self._vl_fallbacks.get(head[0], [])
        seen = set()
        unique_candidates = []
        for c in head:
            if c not in seen:
                seen.add(c)
                unique_candidates.append(c)

        errors = []
        for candidate in unique_candidates:
            print(f'[LLM-VL] 尝试 {candidate} ...')
            ok, result, brief = self._try_call_vl(candidate, full_messages,
                                                  temperature, top_p, max_tokens)
            if ok:
                print(f'[LLM-VL] {candidate} 成功, {len(result)} chars{brief}')
                return result, candidate
            print(f'[LLM-VL] {candidate} 失败: {result[:120]}')
            errors.append(f"{candidate}: {result}")

        raise RuntimeError("所有 VL 模型名均调用失败:\n" + "\n".join(errors))
