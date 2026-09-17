import os
import traceback

try:
    import dashscope
    from dashscope import Generation
    HAS_DASHSCOPE = True
except ImportError:
    HAS_DASHSCOPE = False


class LLMTalker():
    """Qwen LLM via DashScope API."""

    def __init__(self, api_key=None) -> None:
        # 模型列表：前端显示用旧名，实际调用优先用真实可用的模型
        self.models = {
            'qwen-turbo':    'qwen-turbo',
            'qwen-plus':     'qwen-plus',
            'qwen-max':      'qwen-max',
        }
        # 每个模型名对应的备选（403 时自动切换）
        self._fallbacks = {
            'qwen-turbo':    ['qwen-turbo-latest', 'qwen3-turbo'],
            'qwen-plus':     ['qwen-plus-latest',  'qwen3-plus'],
            'qwen-max':      ['qwen-max-latest',   'qwen3-max'],
            'qwen-turbo-latest': ['qwen-turbo',  'qwen3-turbo'],
            'qwen-plus-latest':  ['qwen-plus',   'qwen3-plus'],
            'qwen-max-latest':   ['qwen-max',    'qwen3-max'],
        }
        self.default_model = 'qwen-turbo'
        self.api_key = api_key or os.getenv('DASHSCOPE_API_KEY')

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
        """单次 API 调用，返回 (ok, response_or_error)"""
        try:
            response = Generation.call(
                model=model_name,
                messages=messages,
                result_format='message',
                temperature=temperature,
                top_p=top_p,
                max_tokens=max_tokens,
            )
        except Exception as e:
            return False, str(e)

        if response.status_code != 200:
            code = getattr(response, 'code', 'unknown')
            msg = getattr(response, 'message', str(response))
            return False, f"[{response.status_code}] code={code}, msg={msg}"

        if (response.output is None
                or response.output.choices is None
                or len(response.output.choices) == 0):
            return False, "API 返回空内容（模型不存在或余额不足）"

        content = response.output.choices[0].message.content
        if not content:
            return False, "API 返回空回复"

        return True, content

    def test(self, messages, model='qwen-turbo',
             system_prompt=None, api_key=None,
             temperature=0.85, top_p=0.8, max_tokens=400):
        """Call Qwen and return response text. 自动尝试备选模型名。"""
        if not HAS_DASHSCOPE:
            raise RuntimeError("[LLM] dashscope 未安装")

        key = self._resolve_api_key(api_key)
        dashscope.api_key = key

        # 构建完整消息列表
        full_messages = []
        if system_prompt and system_prompt.strip():
            full_messages.append({'role': 'system', 'content': system_prompt.strip()})
        full_messages.extend(messages)

        # 去重：合并连续同角色消息
        deduped = []
        for msg in full_messages:
            if deduped and deduped[-1]['role'] == msg['role']:
                deduped[-1]['content'] += '\n' + msg['content']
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

        errors = []
        for candidate in unique_candidates:
            if candidate not in self.models:
                # 动态加入 models 字典以便 UI 也能用
                self.models[candidate] = candidate
            print(f'[LLM] 尝试 {candidate} ...')
            ok, result = self._try_call(candidate, full_messages, temperature, top_p, max_tokens)
            if ok:
                print(f'[LLM] {candidate} 成功, {len(result)} chars')
                return result
            else:
                print(f'[LLM] {candidate} 失败: {result[:100]}')
                errors.append(f"{candidate}: {result}")

        raise RuntimeError(
            f"所有模型名均调用失败:\n" + "\n".join(errors)
        )
