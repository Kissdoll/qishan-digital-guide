# --- 启动兼容性补丁（必须在所有 import 之前） ---
import os as _os, sys as _sys, types as _types

# 1. 修复 Windows SSL 证书问题（Python 3.9 + OpenSSL 3.x）
if _os.name == 'nt':
    import ssl as _ssl
    _orig_create_default_context = _ssl.create_default_context

    def _patched_create_default_context(purpose=_ssl.Purpose.SERVER_AUTH, cafile=None,
                                         capath=None, cadata=None):
        """绕过 Windows 证书存储：已显式指定证书则直接透传，否则用 certifi"""
        if cafile or capath or cadata:
            return _orig_create_default_context(purpose, cafile=cafile,
                                                capath=capath, cadata=cadata)
        try:
            import certifi as _certifi
            return _orig_create_default_context(purpose, cafile=_certifi.where())
        except Exception:
            return _orig_create_default_context(purpose)

    _ssl.create_default_context = _patched_create_default_context

# 2. 修复 torchvision >=0.19 移除了 functional_tensor 导致 basicsr 报错
try:
    import torchvision.transforms.functional as _tv_F
    _mod = _types.ModuleType('torchvision.transforms.functional_tensor')
    _mod.rgb_to_grayscale = _tv_F.rgb_to_grayscale
    _sys.modules['torchvision.transforms.functional_tensor'] = _mod
except Exception:
    pass

# 3. 把项目自带的 ffmpeg.exe 加入 PATH
#    gradio 的 Video 组件通过 ffmpy 按名字查找 ffmpeg。text2speech.py 虽然也往
#    PATH 里加了 imageio-ffmpeg 的目录，但那个二进制的文件名不是 ffmpeg.exe，
#    所以 ffmpy 仍然找不到 —— 结果就是视频能生成、却在页面上播放不了。
#    项目根的 ffmpeg.exe 名字正确，直接把它所在目录加到 PATH 最前面。
if _os.name == 'nt':
    _here = _os.path.dirname(_os.path.abspath(__file__))
    if _os.path.isfile(_os.path.join(_here, 'ffmpeg.exe')):
        _os.environ['PATH'] = _here + ';' + _os.environ.get('PATH', '')

# --- 正常 import ---
import os, sys as _unused_sys  # os 必须在补丁后重新导入
import uuid, tempfile, shutil, time
import html as _html, json as _json
from pydub import AudioSegment
import gradio as gr
from src.gradio_demo import SadTalker
from src.utils.text2speech import TTSTalker
from src.utils.llm_talker import LLMTalker
from src.utils.data_store import (log_chat, get_chat_stats, get_chat_logs, count_chat_logs,
                                   save_feedback, get_feedback, count_feedback, get_feedback_stats,
                                   get_visitor_profile, get_feedback_analysis)
from src.utils.avatar_manager import list_avatars, add_avatar, delete_avatar, rename_avatar, get_avatar_path
from src.utils.user_auth import (login, register, ensure_admin, list_users, delete_user,
                                   change_password, ban_user, unban_user, cleanup_inactive,
                                   add_user_by_admin)
from src.utils.asr_engine import transcribe
from src.utils.recommendation import (detect_interests, get_recommendations,
                                       build_personalized_prompt, ATTRACTION_KEYWORDS)
from src.utils.user_profile import (get_profile, record_question, maybe_summarize,
                                    build_profile_prompt, merge_interests,
                                    list_profiles, clear_profile, has_profile,
                                    interest_weights, SUMMARY_EVERY,
                                    MIN_QUESTIONS_FOR_PROFILE)

# 全局实例
SADTALKER_INSTANCE = None
TTS_INSTANCE = None
LLM_INSTANCE = None

# =====================================================================
# 自研前端页面（景区地图 / Live2D 实时数字人）
#
# 两个页面走的是同一套机制：自包含 HTML → srcdoc iframe → /file=assets/ 取资源。
# 详情见 _build_scenic_map_html 的注释，那里把这个机制的每个坑都写清楚了。
# =====================================================================
_HERE = os.path.dirname(os.path.abspath(__file__))
_ASSETS_DIR = os.path.join(_HERE, 'assets')
_SCENIC_MAP_HTML = os.path.join(_ASSETS_DIR, 'scenic_map.html')
_L2D_HTML = os.path.join(_ASSETS_DIR, 'live2d.html')
_L2D_MODELS_DIR = os.path.join(_ASSETS_DIR, 'live2d', 'models')

_SCENIC_MAP_KEY = os.path.join(_ASSETS_DIR, 'scenic_map.key')

_AKW_START = '/*__AKW_START__*/'
_AKW_END = '/*__AKW_END__*/'
_TK_START = '/*__TIANDITU_TK_START__*/'
_TK_END = '/*__TIANDITU_TK_END__*/'
_L2D_MODELS_START = '/*__L2D_MODELS_START__*/'
_L2D_MODELS_END = '/*__L2D_MODELS_END__*/'


def _load_tianditu_tk():
    """取天地图 key：环境变量 TIANDITU_TK → assets/scenic_map.key，都没有就返回 ''。

    这个 key 原先硬编码在 scenic_map.html 里。那样写它必然进 git 历史，而本仓库的
    origin 指向公开的 OpenTalker/SadTalker —— 一旦把 origin 换成自己的仓库并 push，
    key 就跟着历史一起公开，且删掉也还留在旧提交里。所以改成从仓库外读，
    模板文件本身就能安全入库。

    取不到 key 不是错误：地图页 :421 有现成的降级横幅，只是不显示底图。
    """
    tk = (os.environ.get('TIANDITU_TK') or '').strip()
    if tk:
        return tk
    try:
        # 允许写 # 注释行，方便在文件里留一句「这是什么」。
        with open(_SCENIC_MAP_KEY, encoding='utf-8-sig') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#'):
                    return line
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f'[地图] 警告：读取 assets/scenic_map.key 失败（{type(e).__name__}）')
    return ''


def _inject_between(src, start, end, body):
    """把 src 里 start/end 两个标记之间的内容整段换成 body（标记本身保留）。

    标记保留是为了人工还能在文件里搜到注入口。找不到标记就原样返回，不抛异常 ——
    这几个函数都在 Blocks 构造期被调用，此时抛异常用户刚等完模型预加载就看到 traceback。
    用户拿记事本另存时把标记弄丢，退回文件里的默认值才是对的。
    """
    if start not in src or end not in src:
        return src
    head, rest = src.split(start, 1)
    _, tail = rest.split(end, 1)
    return head + start + '\n' + body + '\n' + end + tail


def _register_assets_dir():
    """把 assets/ 加进 Gradio 的 allowed_paths。

    /file=assets/... 要靠它才放行（gradio/routes.py:588-605），而 allowed_paths
    只有两个来源、且互相覆盖：launch() 的入参，或 GRADIO_ALLOWED_PATHS 环境变量
    （gradio/blocks.py:2303-2312 —— 入参为 None 时读环境变量，两者都没有就清成 []）。
    Blocks.__init__ 不接受这个参数，所以构造之后再赋值也会被 launch() 清掉。

    本文件在 __main__ 里给 launch() 传了参，但 launcher.py:200 还会另调一次不带
    参数的 launch()。两条启动路径都要覆盖，所以这里先把环境变量设上，双保险。
    """
    cur = os.environ.get('GRADIO_ALLOWED_PATHS', '')
    parts = [p.strip() for p in cur.split(',') if p.strip()]
    if _ASSETS_DIR not in parts:
        parts.append(_ASSETS_DIR)
        os.environ['GRADIO_ALLOWED_PATHS'] = ','.join(parts)


_register_assets_dir()


def _build_scenic_map_html(height=760):
    """读 assets/scenic_map.html，转义后作为 iframe 的 srcdoc 交给 gr.HTML。

    为什么是 iframe + srcdoc，而不是 <iframe src="/file=scenic_map.html">：
    Gradio 的 /file= 路由只对白名单内的 MIME 返回 inline，其余一律
    Content-Disposition: attachment（gradio/routes.py:610-616），而
    XSS_SAFE_MIMETYPES 里恰恰没有 text/html —— 直接嵌会被浏览器当文件下载。
    srcdoc 则绕开整个路由，而且它继承父页面的 origin 和 base URL，所以地图页里
    的 /file=assets/scenic_map.png 能正确解析，将来做问答联动也能读 parent.document。

    这个函数在 sadtalker_demo() 里、模型预加载【之后】才被调用：任何异常都会让
    用户干等十几秒之后看到一个 traceback。所以这里只降级，不抛。
    """
    # /file= 的路径参数走 gradio/utils.py:1073 的 os.path.abspath，是相对【当前工作目录】
    # 解析的；而 allowed_paths 是相对 __file__ 的。两者不一致时拿到的是 403 而不是
    # 404，非常难查。启动数字导游.bat 里有 cd /d "%~dp0" 所以没问题，但 launcher.py
    # 不会切目录 —— 这里主动喊一声。
    if not os.path.exists(os.path.join(os.getcwd(), 'assets', 'scenic_map.html')):
        print(f'[地图] 警告：当前工作目录不是项目根目录，/file=assets/... 会返回 403。'
              f' 当前 cwd={os.getcwd()}，应为 {_HERE}')

    try:
        # utf-8-sig：用户用记事本「UTF-8 带 BOM」另存也能读；存成 GBK 会抛
        # UnicodeDecodeError，被下面的 except 兜住。srcdoc 文档本身永远按 UTF-8 解码，
        # 所以 BOM 必须在这里剥掉，否则它会漏进文档开头。
        with open(_SCENIC_MAP_HTML, encoding='utf-8-sig') as f:
            src = f.read()
    except Exception as e:
        return (f"<div style='padding:24px;color:#b71c1c;font-size:14px'>"
                f"景区地图未就绪：读取 assets/scenic_map.html 失败（{type(e).__name__}）。</div>")

    if not os.path.exists(os.path.join(_ASSETS_DIR, 'scenic_map.png')):
        print('[地图] 提示：assets/scenic_map.png 还不存在，导览图模式会显示提示条')

    # 关键词表整段替换成 recommendation.py 里的那一份。全项目只有一份词表，
    # 地图页的问答联动才不会和后台画像、当前兴趣检测慢慢走样。
    # （地图文件里留的副本只在单独双击打开调试时生效。）
    src = _inject_between(src, _AKW_START, _AKW_END,
                          'const ATTRACTION_KEYWORDS = '
                          + _json.dumps(ATTRACTION_KEYWORDS, ensure_ascii=False, indent=2) + ';')

    # 天地图 key 同理由外部注入，不写死在文件里（理由见 _load_tianditu_tk 的注释）。
    tk = _load_tianditu_tk()
    src = _inject_between(src, _TK_START, _TK_END, '  TK: ' + _json.dumps(tk))
    if not tk:
        print('[地图] 提示：没有天地图 key。设环境变量 TIANDITU_TK，或把 key 写进 '
              'assets/scenic_map.key（已被 .gitignore 排除）。地图页只显示降级提示，不显示底图。')

    # 属性值转义：& < > " ' 全转。浏览器解析属性时会做一次实体解码，srcdoc 拿到的
    # 就是原文，往返无损。这里不能用 urllib.parse.quote —— srcdoc 要的是 HTML 实体，
    # 不是百分号编码。
    #
    # 刻意不写 src 属性（有 srcdoc 时 src 本来也会被忽略），也刻意不加 sandbox：
    # 一旦加了 sandbox 又没带 allow-same-origin，iframe 就变成不透明 origin，
    # /file= 的 fetch 会变成跨域请求、parent.document 也会直接抛 SecurityError。
    return (f'<iframe title="景区地图" srcdoc="{_html.escape(src, quote=True)}" '
            f'style="width:100%;height:{height}px;border:0;display:block"></iframe>')


def _discover_live2d_models():
    """扫描 assets/live2d/models/ 下所有 <名字>/<名字>.model3.json，返回名字列表。

    目录名和 .model3.json 的文件名必须一致：pixi-live2d-display 按
    `<名字>/<名字>.model3.json` 拼路径，这是它的约定。名字对不上时它只给一个
    404，页面只会显示「模型载入失败」—— 一个命名问题会伪装成加载问题，很难查。
    所以这里按同一个约定去扫，扫不到就当没有，页面自己会给出可读的提示。
    """
    try:
        return [d for d in sorted(os.listdir(_L2D_MODELS_DIR))
                if os.path.isfile(os.path.join(_L2D_MODELS_DIR, d, d + '.model3.json'))]
    except Exception:
        return []


def _build_live2d_html(height=460):
    """读 assets/live2d.html，注入模型清单，转义后作为 srcdoc 交给 gr.HTML。

    srcdoc / iframe / 不加 sandbox / utf-8-sig 这些的理由与 _build_scenic_map_html
    完全一致，那里已经写透了，此处不再重复。只说这个页面特有的两点：

    1. **模型清单必须由 Python 注入，不能写死在 HTML 里。** 否则「加一个模型」
       就变成「拷目录 + 手改 HTML + 别忘了改对」，而漏改的表现是页面永远只显示
       第一个模型 —— 不会报错，只会让人以为新模型有问题。现在拷目录即可生效。

    2. **没扫到模型也照常渲染页面**，不在这里提前返回错误。页面自己有一个
       说明「把模型放到 models/<名字>/」的浮层，比在这里拼一句 HTML 清楚得多。

       注意这两个函数都是在 **Blocks 构造期**被调用的，值会被烘进组件的初始
       config —— 所以中途往 models/ 里拷了新模型要**重启应用**才认得到，光刷新
       页面不行。这与 scenic_map.html 的行为一致（那个也是构造期读文件）。

    调用点在 sadtalker_demo() 里、模型预加载【之后】—— 任何异常都会让用户干等
    十几秒之后看到一个 traceback。所以这里只降级，不抛。
    """
    # 同 _build_scenic_map_html：/file= 按 cwd 解析、allowed_paths 按 __file__ 解析，
    # 两者不一致时拿到的是 403 而不是 404。启动数字导游.bat 里有 cd /d "%~dp0"，
    # 但 launcher.py 不会切目录 —— 这里主动喊一声。
    if not os.path.exists(os.path.join(os.getcwd(), 'assets', 'live2d.html')):
        print(f'[Live2D] 警告：当前工作目录不是项目根目录，/file=assets/... 会返回 403。'
              f' 当前 cwd={os.getcwd()}，应为 {_HERE}')

    try:
        with open(_L2D_HTML, encoding='utf-8-sig') as f:
            src = f.read()
    except Exception as e:
        return (f"<div style='padding:24px;color:#b71c1c;font-size:14px'>"
                f"实时数字人未就绪：读取 assets/live2d.html 失败（{type(e).__name__}）。</div>")

    models = _discover_live2d_models()
    if _L2D_MODELS_START in src and _L2D_MODELS_END in src:
        src = _inject_between(src, _L2D_MODELS_START, _L2D_MODELS_END,
                              'const MODELS = ' + _json.dumps(models, ensure_ascii=False) + ';')
        print(f'[Live2D] 模型清单: {models or "（空，assets/live2d/models/ 下没有可用模型）"}')

    return (f'<iframe title="实时数字人" srcdoc="{_html.escape(src, quote=True)}" '
            f'style="width:100%;height:{height}px;border:0;display:block;'
            f'border-radius:10px;overflow:hidden"></iframe>')


# 硬编码最优参数
PRESET = {
    'preprocess': 'crop',
    'still_mode': True,
    'enhancer': False,
    'batch_size': 1,
    'size': 256,
    'pose_style': 0,
}

MAX_CHAT_HISTORY = 20

# 回复长度上限（字符），兜底用。与 chat_handler 里 system_prompt 的要求配套：
# 提示词负责「让模型别写长」，这里只防模型偶尔超长，所以比提示词稍宽一点。
# 注意调大它 = 数字人视频变长（渲染耗时约为语音时长的 0.9 倍）。
MAX_REPLY_CHARS = 160

# ---------------------------------------------------------------------------
# 聊天处理
# ---------------------------------------------------------------------------

_LAST_CHAT_LOG_ID = None  # 全局变量存储最近一次对话ID，用于反馈关联

def _chat_out(chatbot_display, history, audio=None, video=None, payload=None,
              render_btn=None, status='', user_input=''):
    """统一构造对话链路的输出元组。

    顺序必须与 sadtalker_demo 内的 CHAT_OUTPUTS 严格一致：
        chatbot, chat_history_state, answer_audio, gen_video,
        render_payload, render_video_btn, status_text, user_input
    render_btn 未显式给出时，按有无 payload 自动启用/禁用生成按钮。
    """
    if render_btn is None:
        render_btn = gr.update(interactive=payload is not None)
    return (chatbot_display, history, audio, video, payload, render_btn, status, user_input)


def chat_handler(user_message, chat_history_state, avatar_name, voice, model,
                 personalized_mode=True, user_state=None):
    """数字人对话流水线（快速模式）：用户输入 → Qwen → TTS → 语音先出。

    视频改由 render_video_handler 按需生成，本函数不再渲染视频，
    因此前端约 2 秒即可听到语音，而不是等数十秒的视频。
    """
    global _LAST_CHAT_LOG_ID
    # 将形象名转为文件路径
    source_image = get_avatar_path(avatar_name) if avatar_name else None
    _t_start = time.time()
    try:
        if not user_message or not user_message.strip():
            return _chat_nop(chat_history_state, "请输入消息内容")

        print(f'[CHAT] 用户消息: {user_message[:50]}...')

        # 1. 构建消息列表 + 个性化导览推荐
        system_prompt = ("你是灵山胜境景区的智能导游助手。请用 2~4 句话回答游客问题，"
                         "把关键信息讲清楚，控制在 150 字以内，不要长篇大论。"
                         "涉及票价、开放时间、表演场次等可能变动的信息时，不要编造具体数字，"
                         "统一回答「具体以景区现场公告为准」。")

        # 1.1 长期画像埋点 —— 把这一题累加进该用户的提问历史。
        # 刻意放在 if personalized_mode 外面：勾选框管的是「提示词要不要个性化」，
        # 不是「要不要记录」。关掉个性化之后用户仍然在提问，管理员仍然需要看到这些
        # 问题；而且关掉再打开，历史不该断档。别把这段挪进 if 里。
        # user_state 为 None（未登录，或服务端被绕过直接调用）时整段跳过。
        profile = None
        username = user_state.get('username', '') if isinstance(user_state, dict) else ''
        if username:
            profile = record_question(username, user_message)

        personalized_recommendations = None
        if personalized_mode:
            # 长期画像片段先拼（位置越靠后权重越高，让「本次提问」压过「长期偏好」）
            if profile:
                profile_prompt = build_profile_prompt(profile)
                if profile_prompt:
                    system_prompt += '\n' + profile_prompt
                    top = '、'.join(c for c, _ in interest_weights(profile)[:3])
                    print(f'[画像] {username} 累计 {profile["question_count"]} 题 → {top}')

            interests = detect_interests(user_message, chat_history_state)
            # 当前意图 × 长期画像 加权融合：即时意图主导，长期偏好做底噪
            if profile:
                interests = merge_interests(interests, profile)
            if interests:
                recommendations = get_recommendations(interests, top_n=3)
                if recommendations:
                    personalized_recommendations = recommendations
                    personalized_prompt = build_personalized_prompt(interests, recommendations)
                    system_prompt += '\n' + personalized_prompt
                    top_cats = '、'.join([c for c, _ in interests[:2]])
                    print(f'[个性化] 兴趣: {top_cats} → 推荐 {len(recommendations)} 个景点')

        messages = [{'role': 'system', 'content': system_prompt}]
        messages.extend(chat_history_state)
        messages.append({'role': 'user', 'content': user_message.strip()})

        if len(messages) > MAX_CHAT_HISTORY + 1:
            messages = [messages[0]] + messages[-(MAX_CHAT_HISTORY):]

        # 2. LLM（知识库 RAG 已移除，由模型自带知识回答）
        try:
            qwen_response = LLM_INSTANCE.test(messages=messages, model=model)
        except Exception as e:
            return _chat_err(chat_history_state, user_message, f"LLM 调用失败: {e}",
                             username=username)

        # 截断过长回复：按整句累加，累计到上限为止。
        # 只在句末标点上截断，不会把一句话砍成半句，读出来和听起来都是完整的。
        if len(qwen_response) > MAX_REPLY_CHARS:
            kept, buf = '', ''
            for ch in qwen_response:
                buf += ch
                if ch in '。！？；':
                    if len(kept) + len(buf) > MAX_REPLY_CHARS:
                        break
                    kept += buf
                    buf = ''
            else:
                # 循环走完都没超限：把结尾这段没有句末标点的尾巴也带上
                if len(kept) + len(buf) <= MAX_REPLY_CHARS:
                    kept += buf
            # kept 为空 = 第一句本身就超长，退化成硬截断
            qwen_response = (kept or qwen_response[:MAX_REPLY_CHARS]).strip()
            print(f'[CHAT] LLM 回复截断至 {len(qwen_response)} 字符')
        else:
            print(f'[CHAT] LLM 回复 {len(qwen_response)} 字符')

        # 3. 更新历史（含个性化推荐）
        # 注意：用户消息已由 _show_user_msg 提前加入历史，此处不再重复添加
        new_history = list(chat_history_state)
        new_history.append({'role': 'assistant', 'content': qwen_response})
        # 个性化推荐景点
        if personalized_recommendations:
            rec_lines = '\n'.join([f"- 🏛 {r['name']}：{r['reason']}" for r in personalized_recommendations])
            new_history.append({'role': 'assistant', 'content': f'🎯 为您推荐：\n{rec_lines}'})
        chatbot_display = _history_to_chatbot(new_history)

        # 记录对话日志（用于反馈关联）
        _LAST_CHAT_LOG_ID = log_chat(
            user_message=user_message.strip(), assistant_reply=qwen_response,
            model=model, voice=voice, kb_used=False, status='ok',
            duration_ms=int((time.time() - _t_start) * 1000),
            username=username,
        )

        # 每积累 SUMMARY_EVERY 题，调一次千问把提问历史总结成一句画像描述。
        # 同步调用，最坏多花 1~2 秒 —— 十次才一次，相比本就要 2 秒的 TTS 和
        # 十几秒的视频渲染可以忽略；换来的是不必引入后台线程（那会让两个线程
        # 同时写 json，而落盘本身不是原子的）。
        # 内部吞掉所有异常，总结失败绝不影响对话，summary 保留上一次的旧值。
        if username:
            maybe_summarize(username, LLM_INSTANCE)

        if source_image is None:
            return _chat_out(chatbot_display, new_history,
                             status="已回复（请先选择数字人形象）")

        # 4. TTS —— 只朗读 LLM 答案
        # 切勿把检索原文塞进 TTS：那会让音频长度增加数倍，而视频逐帧渲染、
        # 耗时与音频时长线性相关；同时数字人还会念出带 '---' 的资料卡而非口语讲解。
        t0 = time.time()
        temp_audio = os.path.join(tempfile.gettempdir(), f"sadtalker_chat_{uuid.uuid4().hex}.wav")
        tts_text = qwen_response
        try:
            audio_path = TTS_INSTANCE.test(tts_text, voice=voice, output_file=temp_audio)
            print(f'[计时] TTS: {time.time()-t0:.1f}s ({len(tts_text)} 字)')
        except Exception as e:
            chatbot_display.append({'role': 'assistant', 'content': f"语音生成失败: {e}"})
            return _chat_out(chatbot_display, new_history, status="TTS 失败")

        # 5. 语音先出，视频留给 render_video_handler 按需生成
        payload = {'audio': audio_path, 'image': source_image, 'text': qwen_response}
        print(f'[CHAT] 语音就绪，等待按需生成视频')
        return _chat_out(chatbot_display, new_history, audio=audio_path,
                         payload=payload, status="回复已就绪，可点击「生成数字人视频」")

    except gr.Error:
        raise
    except Exception as e:
        import traceback; traceback.print_exc()
        raise gr.Error(f"对话处理失败: {str(e)}")


def render_video_handler(payload):
    """按需生成数字人视频。payload 由 chat_handler 写入，含语音路径与形象图路径。"""
    if not payload or not payload.get('audio'):
        return None, "请先提问，再生成视频"
    audio_path = payload['audio']
    source_image = payload.get('image')
    if not source_image or not os.path.exists(source_image):
        return None, "形象图片缺失，无法生成视频"
    if SADTALKER_INSTANCE is None:
        return None, "模型未就绪，无法生成视频"

    temp_image = os.path.join(tempfile.gettempdir(), f"sadtalker_chat_img_{uuid.uuid4().hex}.png")
    shutil.copy2(source_image, temp_image)

    t0 = time.time()
    try:
        video_path = SADTALKER_INSTANCE.test(
            source_image=temp_image,
            driven_audio=audio_path,
            preprocess=PRESET['preprocess'],
            still_mode=PRESET['still_mode'],
            use_enhancer=PRESET['enhancer'],
            batch_size=PRESET['batch_size'],
            size=PRESET['size'],
            pose_style=PRESET['pose_style'],
            result_dir='./results/'
        )
        print(f'[计时] 视频生成: {time.time()-t0:.1f}s')
    except Exception as e:
        import traceback; traceback.print_exc()
        try: os.remove(temp_image)      # 渲染失败时清掉临时图（成功时已被 move 走）
        except Exception: pass
        return None, f"视频生成失败: {e}"

    print('[CHAT] 视频生成完成')

    # SadTalker 的输出文件名形如 `<形象>##<音频>.mp4`。文件名里的 `#` 会让 gradio 的
    # Video 组件把扩展名解析成空串 —— gradio.utils.get_extension_from_file_path_or_url
    # 内部走 urllib.parse.urlparse，`#` 被当成 URL 的 fragment 分隔符，`.mp4` 被切掉。
    # 于是组件以为这个 mp4 没有扩展名、需要转码，就去执行
    # `ffmpeg -i 同一个文件 同一个文件`；ffmpeg 拒绝原地覆盖，抛 FFRuntimeError，
    # 页面上就显示「生成错误」—— 其实视频早已生成好，只是没能交到播放器手里。
    # 交给 UI 之前先把 `#` 去掉，扩展名得以正常识别，转码分支就不会被触发。
    if '#' in os.path.basename(video_path):
        safe_path = os.path.join(os.path.dirname(video_path),
                                 os.path.basename(video_path).replace('#', ''))
        shutil.copy2(video_path, safe_path)
        video_path = safe_path

    return video_path, "完成 ✓"


def _render_begin():
    """渲染开始：禁用按钮，避免重复点击把并发压到 GPU 上。"""
    return gr.update(interactive=False), "🎬 正在生成数字人视频，请稍候（约需数十秒）…"


def _render_end():
    return gr.update(interactive=True)


def _chat_nop(history_state, msg):
    return _chat_out(_history_to_chatbot(history_state), history_state, status=msg)


def _chat_err(history_state, user_msg, err_msg, username=''):
    """LLM/TTS 出错时：保存用户消息到历史，展示错误，不丢失上下文"""
    global _LAST_CHAT_LOG_ID
    _LAST_CHAT_LOG_ID = log_chat(
        user_message=user_msg.strip(), assistant_reply=err_msg,
        status='error', error=err_msg, duration_ms=0,
        username=username,
    )
    new_history = list(history_state)
    # 用户消息已由 _show_user_msg 提前加入，此处不再重复
    new_history.append({'role': 'assistant', 'content': f"[错误] {err_msg}"})
    return _chat_out(_history_to_chatbot(new_history), new_history, status="出错")


def _history_to_chatbot(history_state):
    """将内部消息列表 → Gradio 6.x Chatbot 格式（dict list）"""
    display = []
    for msg in history_state:
        if msg['role'] in ('user', 'assistant'):
            display.append({'role': msg['role'], 'content': msg['content']})
    return display


def clear_chat_handler():
    return _chat_out([], [], render_btn=gr.update(interactive=False), status="对话已清空")


# ---------------------------------------------------------------------------
# 反馈 & 管理后台函数
# ---------------------------------------------------------------------------

def submit_feedback(rating, comment):
    """游客提交反馈"""
    log_id = _LAST_CHAT_LOG_ID or 'anonymous'
    fid = save_feedback(log_id, int(rating) if rating else 3,
                        comment if comment else '')
    print(f'[Feedback] 已记录 {fid} (chat: {log_id})')
    return "感谢您的反馈！"


import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
import numpy as np
import io

# 设置中文字体
_FONT_CANDIDATES = ['Microsoft YaHei', 'SimHei', 'WenQuanYi Micro Hei', 'DejaVu Sans']
for _fc in _FONT_CANDIDATES:
    try:
        font_manager.findfont(_fc, fallback_to_default=False)
        plt.rcParams['font.sans-serif'] = [_fc, 'DejaVu Sans']
        plt.rcParams['axes.unicode_minus'] = False
        break
    except Exception:
        continue


def _fig_to_numpy(fig):
    """matplotlib figure → numpy array (RGB)"""
    buf = io.BytesIO()
    fig.savefig(buf, format='png', dpi=150, bbox_inches='tight', facecolor='white', pad_inches=0)
    buf.seek(0)
    img = plt.imread(buf)
    buf.close()
    plt.close(fig)
    img = (img * 255).astype(np.uint8)
    if img.shape[-1] == 4:  # RGBA → RGB
        img = img[:, :, :3]
    return img


def _refresh_dashboard():
    stats = get_chat_stats()
    fb_stats = get_feedback_stats()

    summary_md = f"""| 总对话数 | 今日对话 | 错误次数 | 知识库命中 | 反馈总数 | 平均评分 |
|----------|----------|----------|------------|----------|----------|
| **{stats['total']}** | **{stats['today']}** | {stats['errors']} | {stats['with_kb']} | {fb_stats['count']} | **{fb_stats['avg_rating']}** / 5 |
"""
    # ---- 图1: 评分分布柱状图 ----
    dist = fb_stats.get('distribution', {})
    fig1, ax1 = plt.subplots(figsize=(8, 5))
    labels = ['1 星', '2 星', '3 星', '4 星', '5 星']
    values = [dist.get(str(i), 0) for i in range(1, 6)]
    colors = ['#e74c3c', '#e67e22', '#f1c40f', '#2ecc71', '#27ae60']
    ax1.bar(range(5), values, color=colors, width=0.6, edgecolor='white')
    ax1.set_xticks(range(5))
    ax1.set_xticklabels(labels)
    ax1.set_title('评分分布', fontsize=13, fontweight='bold')
    ax1.set_ylabel('数量')
    for i, v in enumerate(values):
        if v > 0:
            ax1.text(i, v + 0.1, str(v), ha='center', fontsize=10)
    fig1.tight_layout() # 🌟 新增：自动调整子图参数，使之填充整个图像区域
    rating_img = _fig_to_numpy(fig1)

    # ---- 图2: 热门提问 Top 8 横向柱状图 ----
    top_q = stats.get('top_questions', [])[:8]
    fig2, ax2 = plt.subplots(figsize=(8, 5))
    if top_q:
        q_labels = [row['q'][:20] for row in reversed(top_q)]
        q_values = [row['n'] for row in reversed(top_q)]
        ax2.barh(range(len(q_values)), q_values, color='#3498db', height=0.6, edgecolor='white')
        ax2.set_yticks(range(len(q_labels)))
        ax2.set_yticklabels(q_labels, fontsize=9)
        ax2.set_xlabel('提问次数')
    ax2.set_title('热门提问 Top 8', fontsize=13, fontweight='bold')
    
    fig2.tight_layout() # 🌟 新增
    top_img = _fig_to_numpy(fig2)

    # ---- 图3: 每日趋势折线图 ----
    trend = stats.get('daily_trend', [])
    fig3, ax3 = plt.subplots(figsize=(8, 5))
    if trend:
        dates = [t['date'][-5:] for t in trend]
        counts = [t['count'] for t in trend]
        ax3.plot(range(len(dates)), counts, 'o-', color='#2ecc71', linewidth=2, markersize=6)
        ax3.fill_between(range(len(dates)), counts, alpha=0.15, color='#2ecc71')
        ax3.set_xticks(range(len(dates)))
        ax3.set_xticklabels(dates, rotation=45, ha='right', fontsize=8)
        ax3.set_ylabel('对话数')
    ax3.set_title('每日对话趋势', fontsize=13, fontweight='bold')
    ax3.grid(True, alpha=0.3)
    fig3.tight_layout() # 🌟 新增
    trend_img = _fig_to_numpy(fig3)

    return summary_md, rating_img, top_img, trend_img


PAGE_SIZE = 15
FB_PAGE_SIZE = 12


def _refresh_profile(days):
    """刷新多维度游客画像"""
    data = get_visitor_profile(days=int(days) if days else 30)

    lines = [f"### 📊 游客画像 · 全体（近 {days if days else 30} 天，共 {data['total_analyzed']} 条对话）",
             "",
             "*按天聚合的全局统计。要看某个具体用户的兴趣画像，去「用户画像」子页。*",
             ""]

    for dim_name, items in data['profile'].items():
        lines.append(f"**{dim_name}**")
        bars = []
        max_count = max((i['count'] for i in items), default=1)
        for item in items:
            pct = int(item['count'] / max_count * 10) if max_count > 0 else 0
            bar = "█" * pct + "░" * (10 - pct)
            bars.append(f"| {item['label']} | {bar} | {item['count']} |")
        lines.append("| 类别 | 热度 | 次数 |")
        lines.append("|------|------|------|")
        lines.extend(bars)
        lines.append("")

    return "\n".join(lines) if data['total_analyzed'] > 0 else "暂无对话数据，无法生成画像"


# ---------------------------------------------------------------------------
# 用户画像（按用户累计，与上面按天聚合的「多维度游客画像」是两回事）
# ---------------------------------------------------------------------------

def _md_escape(text, limit=60):
    """把用户原文安全地嵌进 Markdown 表格 / 列表。

    `|` 会把表格撑破、行首 `#` 会变成标题 —— 这些都在 Markdown 层面，
    gradio 的 HTML sanitize 管不着，只能自己挡。用户问一句
    `门票|多少钱` 就足以让后台表格错位。
    """
    s = str(text or '').replace('|', '\\|').replace('\n', ' ').replace('\r', ' ')
    s = s.replace('<', '&lt;').replace('>', '&gt;')
    return s[:limit] + ('…' if len(s) > limit else '')


def _profile_user_choices():
    """下拉选项 = 有画像的用户 ∪ 全部注册用户。

    取并集是必须的：刚注册、还没提过问的用户也得能选到，
    否则管理员会以为账号没建成功。
    """
    names = {p['username'] for p in list_profiles()}
    names |= {u['username'] for u in list_users()}
    return sorted(names)


def _profile_stats_md():
    """概览第一行的汇总数字。"""
    users = list_users()
    rows = list_profiles(usernames={u['username'] for u in users})
    profiled = [r for r in rows if r['question_count'] > 0]
    total_q = sum(r['question_count'] for r in rows)
    avg = total_q / len(profiled) if profiled else 0
    return (f"### 👤 用户画像\n\n"
            f"注册用户 **{len(users)}** 人 ｜ 有提问记录 **{len(profiled)}** 人 ｜ "
            f"累计提问 **{total_q}** 条 ｜ 人均 **{avg:.1f}** 条")


def _profile_detail(username):
    """选中用户的详情：兴趣分布热度条 + 千问画像总结 + 最近提问。"""
    if not username:
        return "请选择用户查看详情"
    profile = get_profile(username)
    if not profile or profile.get('question_count', 0) == 0:
        return f"### {_md_escape(username)}\n\n该用户暂无提问记录。"

    n = profile['question_count']
    lines = [f"### {_md_escape(username)}", ""]
    if has_profile(profile):
        lines.append(f"累计提问 **{n}** 次 ｜ 最后更新 {profile.get('updated_at') or '—'}")
    else:
        lines.append(f"累计提问 **{n}** 次 —— 样本少于 {MIN_QUESTIONS_FOR_PROFILE} 题，"
                     f"暂不生成画像，也不注入对话")
    lines.append("")

    weights = interest_weights(profile)
    counts = profile.get('category_counts') or {}
    if weights:
        lines.append("**兴趣分布**")
        lines.append("| 类别 | 占比 | 题数 |")
        lines.append("|------|------|------|")
        top = weights[0][1] or 1.0
        for cat, w in weights:
            filled = int(w / top * 10)
            lines.append(f"| {cat} | {'█' * filled}{'░' * (10 - filled)} | {counts.get(cat, 0)} |")
        lines.append("")

    summary = (profile.get('summary') or '').strip()
    lines.append("**千问画像总结**")
    if summary:
        lines.append(_md_escape(summary, 500))
    else:
        lines.append(f"— 暂无。每累计 {SUMMARY_EVERY} 题自动生成一次，也可点上方「重新生成总结」。")
    lines.append("")

    recent = profile.get('recent_questions') or []
    if recent:
        lines.append("**最近提问**")
        lines.extend(f"- {_md_escape(q, 80)}" for q in reversed(recent[-15:]))

    return '\n'.join(lines)


def _refresh_user_profiles(selected):
    """刷新「用户画像」面板 → (下拉, 汇总数字, 总览表, 选中用户详情)。"""
    choices = _profile_user_choices()
    if not choices:
        return (gr.update(choices=[], value=None), _profile_stats_md(),
                gr.update(value=[]), "暂无用户")
    # 原选中项可能刚被清空或账号被删，回落到第一个，避免 value 指向不存在的选项
    if selected not in choices:
        selected = choices[0]
    rows = [[r['username'], r['question_count'], r['top_interests'],
             _md_escape(r['summary'], 40) or '—', r['updated_at']]
            for r in list_profiles(usernames=set(choices))]
    return (gr.update(choices=choices, value=selected), _profile_stats_md(),
            gr.update(value=rows), _profile_detail(selected))


def _profile_select(selected):
    """下拉切换只刷详情，不动总览 —— 免得每点一次就全量重算。"""
    return _profile_detail(selected)


def _regen_profile_summary(selected):
    """手动触发一次千问总结（把「定期」变成「随时可看」，演示用）。"""
    if not selected:
        return "请先选择用户"
    profile = get_profile(selected)
    if not profile or not (profile.get('recent_questions') or []):
        return f"{_md_escape(selected)} 暂无提问记录，无法生成总结。"
    ok = maybe_summarize(selected, LLM_INSTANCE, force=True)
    note = "" if ok else "\n\n> ⚠️ 总结生成失败（无网络或额度不足），已保留上一次的结果。\n"
    return note + _profile_detail(selected)


def _clear_user_profile(selected):
    """隐私出口：删掉该用户的画像。"""
    if not selected:
        return "请先选择用户", gr.update(), gr.update()
    note = (f"✅ 已清除 **{_md_escape(selected)}** 的画像"
            if clear_profile(selected) else f"{_md_escape(selected)} 没有画像记录")
    _, stats, table, detail = _refresh_user_profiles(selected)
    return note + "\n\n---\n\n" + detail, stats, table


def _log_query(days):
    """查询日志（重置到第1页）"""
    return _query_logs(days, {'days': int(days) if days else 7, 'page': 1})


def _query_logs(days, page_state):
    """查询日志（分页）"""
    days = int(days) if days else 7
    page = page_state.get('page', 1) if page_state else 1
    total = count_chat_logs(days=days)
    total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(1, min(page, total_pages))
    offset = (page - 1) * PAGE_SIZE
    logs = get_chat_logs(days=days, offset=offset, count=PAGE_SIZE)

    new_state = {'days': days, 'page': page}

    if not logs:
        empty_rows = [[0, '', '', '', '']]
        return (gr.update(value=empty_rows),
                f"暂无记录",
                gr.update(value=f"第 0/0 页"),
                new_state)

    rows = [[offset + i + 1, l['timestamp'][:16].replace('T', ' '), l['user_message'][:50],
             l['status'], l.get('error', '')[:40]]
            for i, l in enumerate(logs)]

    return (gr.update(value=rows),
            f"共 {total} 条记录，第 {page}/{total_pages} 页",
            gr.update(value=f"第 {page}/{total_pages} 页"),
            new_state)


def _log_prev_page(page_state):
    """上一页"""
    if page_state is None:
        return _query_logs(7, {'page': 1})
    page_state['page'] = max(1, page_state.get('page', 1) - 1)
    return _query_logs(page_state.get('days', 7), page_state)


def _log_next_page(page_state):
    """下一页"""
    if page_state is None:
        return _query_logs(7, {'page': 1})
    days = page_state.get('days', 7)
    total = count_chat_logs(days=days)
    total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page_state['page'] = min(total_pages, page_state.get('page', 1) + 1)
    return _query_logs(page_state.get('days', 7), page_state)


# ---------------------------------------------------------------------------
# 前端
# ---------------------------------------------------------------------------

CSS = """
.gradio-container { max-width: 70% !important; width: 70% !important; margin: 0 auto !important; }
.header { text-align: center; padding: 24px 0 16px 0; }
.header h1 { font-size: 1.8em; margin: 0; color: #b71c1c; letter-spacing: 2px; }
.header p { color: #888; margin: 6px 0 0 0; font-size: 0.95em; }
.video-wrap video { border-radius: 16px; max-height: 580px; width: 100%; object-fit: contain; }
.video-wrap { display: flex; justify-content: center; }
.status-ok { color: #22c55e; font-weight: bold; text-align: center; }
.hint-text { text-align: center; color: #aaa; font-size: 0.85em; }
.footer { text-align: center; color: #bbb; font-size: 0.8em; padding: 16px; margin-top: 20px; }

/* 形象管理 — 滚动条 */
.avatar-gallery { overflow-y: auto !important; }
/* 知识库表格 — 取消横向滚动条 + 列宽控制 */
.kb-table-wrap { overflow-x: hidden !important; }
.kb-table-wrap table { table-layout: fixed; width: 100%; }
.kb-table-wrap th:first-child, .kb-table-wrap td:first-child { width: 50px; }
.kb-table-wrap th:nth-child(2), .kb-table-wrap td:nth-child(2) { width: 30%; }
.kb-table-wrap th:nth-child(3), .kb-table-wrap td:nth-child(3) { width: calc(70% - 50px); }

/* 图表占满容器，不留空白 */
.dash-chart { width: 100% !important; height: 100% !important;}

/* 精准定位 Gradio 的图片容器层，而不是针对所有 div，防止破坏右上角的下载按钮 */
.dash-chart .image-container,
.dash-chart .image-frame { 
    width: 100% !important; 
    height: 100% !important;
    padding: 0 !important; 
    margin: 0 !important; 
    max-width: none !important; 
}
/* 强制图片本身拉伸填满整个区域 */
.dash-chart img { 
    width: 100% !important; 
    height: 100% !important; 
    object-fit: fill !important; /* fill 会忽略原图比例进行强制拉伸 */
    max-width: none !important; 
    max-height: none !important;
    margin: 0 !important;
    padding: 0 !important;
}

/* 登录页面：全屏固定遮罩，覆盖所有内容 */
.login-overlay {
    position: fixed;
    top: 0; left: 0; width: 100vw; height: 100vh;
    z-index: 9999;
    background: #f5f5f5;
    display: flex;
    flex-direction: column;
    justify-content: center;
    align-items: center;
    overflow-y: auto;
}
.login-spacer { flex: 1; min-height: 5vh; }
.login-card {
    max-width: 630px !important;
    width: 90% !important;
    padding: 80px 54px !important;
    background: transparent !important;
}
/* 顶部栏：标题+用户信息左，按钮右，sticky 固定 */
.top-bar {
    position: sticky;
    top: 0;
    z-index: 100;
    background: #fff;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 8px 24px;
    border-bottom: 1px solid #eee;
    margin: 0;
    gap: 12px;
}
.top-bar .top-title {
    font-size: 1.8em;
    font-weight: 700;
    color: #b71c1c;
    white-space: nowrap;
    letter-spacing: 1px;
}
.top-bar {
    background: linear-gradient(135deg, #fff8e1, #fff3e0) !important;
}
.top-bar .status-ok { margin: 0 !important; flex: 1 !important; text-align: center !important; }
.top-bar button { flex-shrink: 0 !important; }
.top-btn { width: 15px !important; height: 30px !important; font-size: 1em !important; padding: 0 !important; line-height: 30px !important; }
/* 去掉标题和内容之间的空白 */
.header { padding: 12px 0 4px 0 !important; }
.header h1 { margin-bottom: 0 !important; }
.header p { margin: 2px 0 0 0 !important; }
.gradio-container .tabs { margin-top: 0 !important; }
/* 对话 + 视频宽度加宽（容器100%后自动撑满） */
/* 图片上传区域圆角 */
.gradio-container .image-container img { border-radius: 12px; }
/* 统一卡片风格 */
.gradio-container .image-container,
.gradio-container .chatbot,
.gradio-container .video-wrap {
    border: 1px solid #eee;
    border-radius: 12px;
    box-shadow: 0 2px 12px rgba(0,0,0,0.06);
}
/* 去掉聊天框消息之间的竖线 */
.chatbot .message,
.chatbot .bubble-wrap,
.chatbot [class*=\"border\"],
.chatbot [class*=\"divider\"],
.chatbot [class*=\"separator\"] {
    border-left: none !important;
    border-right: none !important;
    box-shadow: none !important;
}
.chatbot .gap { border: none !important; }
.chatbot .message-row { border: none !important; }
/* Gradio 6.x chatbot: 去掉消息块左边框 */
.chatbot .prose { border-left: none !important; }
.chatbot .avatar-column { border: none !important; }
/* 去掉 user/assistant 角色消息两侧边框 */
.chatbot [role] { border: none !important; outline: none !important; }
/* 形象上传区域收紧 */
.gradio-container .image-container {
    max-width: 320px;
    margin: 0 auto;
}
"""


def sadtalker_demo(checkpoint_path='checkpoints', config_path='src/config'):
    global SADTALKER_INSTANCE, TTS_INSTANCE, LLM_INSTANCE

    # --- 启动时预加载 ---
    print('=' * 50)
    print('[启动] 预加载模型...')

    import torch
    print(f'[启动] CUDA: {torch.cuda.is_available()}  |  Device: {"cuda" if torch.cuda.is_available() else "CPU (慢!)"}')

    SADTALKER_INSTANCE = SadTalker(checkpoint_path, config_path, preload=True)
    print('[启动] SadTalker 模型就绪')

    TTS_INSTANCE = TTSTalker()
    LLM_INSTANCE = LLMTalker()

    print('=' * 50)

    # --- UI ---
    ensure_admin()
    with gr.Blocks(analytics_enabled=False, title="灵山胜境 · AI 数字导游",
                   css=CSS, theme=gr.themes.Soft()) as demo:

        user_state = gr.State(None)
        admin_tab_hider = gr.HTML("")  # CSS/JS 注入：隐藏/显示管理后台标签
        login_hider = gr.HTML("", visible=True)        # CSS 注入：隐藏/显示登录遮罩（必须可见否则 style 标签不生效）

        # ---- 登录表单（全屏固定遮罩，CSS 注入控制显隐） ----
        with gr.Column(elem_id="login-overlay", elem_classes="login-overlay") as login_col:
            gr.HTML("""
            <div style='text-align:center;padding-top:8vh;'>
                <h1 style='font-size:1.8em;color:#b71c1c;letter-spacing:2px;margin:0;'>灵山胜境 · AI 数字导游</h1>
                <p style='color:#888;margin:4px 0 0 0;'>请登录或注册后使用</p>
            </div>
            """)
            gr.HTML('<div class="login-spacer"></div>')
            with gr.Column(elem_classes="login-card"):
                gr.Markdown("### 登录 / 注册")
                login_username = gr.Textbox(label="用户名", placeholder="输入用户名", scale=2)
                login_password = gr.Textbox(label="密码", placeholder="输入密码", type="password", scale=2)
                with gr.Row():
                    login_btn = gr.Button("登录", variant='primary', size='lg')
                    reg_btn = gr.Button("注册", variant='secondary', size='lg')
                login_msg = gr.Markdown("")
            gr.HTML('<div class="login-spacer"></div>')

        # ---- 主界面头部（登录后可见，固定顶栏：标题+按钮） ----
        with gr.Row(visible=False, elem_classes="top-bar") as header_row:
            gr.HTML("<span class='top-title'>灵山胜境 · AI 数字导游</span>")
            user_info = gr.Markdown("", elem_classes="status-ok")
            change_pwd_btn = gr.Button("修改密码", size='sm', variant='secondary', elem_classes="top-btn")
            logout_btn = gr.Button("退出登录", size='sm', variant='stop', elem_classes="top-btn")

        # ---- 修改密码表单（默认隐藏） ----
        with gr.Row(visible=False) as change_pwd_row:
            with gr.Column():
                gr.Markdown("### 修改密码")
                pwd_old = gr.Textbox(label="旧密码", type="password")
                pwd_new = gr.Textbox(label="新密码", type="password")
                pwd_confirm = gr.Textbox(label="确认新密码", type="password")
                with gr.Row():
                    pwd_submit_btn = gr.Button("确认修改", variant='primary', size='sm')
                    pwd_cancel_btn = gr.Button("取消", size='sm')
                pwd_msg = gr.Markdown("")

        with gr.Tabs(visible=False) as tabs:

            # =================================================================
            # Tab 1: AI 数字导游
            # =================================================================
            with gr.TabItem("AI 数字导游"):

                # 上半行：形象选择 + 设置（左）+ 对话（右）
                with gr.Row():
                    with gr.Column(scale=1, min_width=220):
                        gr.Markdown("### 数字人形象")
                        avatar_list = list_avatars()
                        avatar_choices = [name for name, _ in avatar_list]
                        default_avatar = avatar_choices[0] if avatar_choices else None
                        avatar_dropdown = gr.Dropdown(
                            label="选择形象", choices=avatar_choices,
                            value=default_avatar, interactive=True
                        )
                        avatar_preview = gr.Image(
                            label="", type="filepath", height=300, width=220,
                            value=get_avatar_path(default_avatar) if default_avatar else None,
                            show_label=False, interactive=False
                        )
                        gr.Markdown("---")
                        voice_choices = [(label, key) for key, label in TTS_INSTANCE.voice_labels.items()]
                        voice_select = gr.Dropdown(
                            label="语音音色",
                            choices=voice_choices,
                            value='zh-CN-XiaoxiaoNeural'
                        )
                        model_select = gr.Dropdown(
                            label="AI 模型",
                            choices=list(LLM_INSTANCE.models.keys()),
                            value=LLM_INSTANCE.default_model
                        )
                        personalized_mode = gr.Checkbox(label="个性化导览推荐", value=True)

                    with gr.Column(scale=3):
                        # elem_id 是景区地图做问答联动时的 DOM 钩子：地图页在 iframe 里
                        # 通过 parent.document.getElementById('main-chatbot') 观察游客消息。
                        # 没有它就只能在 Gradio 的内部类名上瞎猜，升级一次就废。
                        chatbot = gr.Chatbot(label="", height=620, show_label=False, type="messages",
                                             elem_id="main-chatbot",
                                             placeholder="<div style='text-align:center;color:#999;padding-top:160px;'>选择形象后开始对话</div>")
                        # 语音先出：约 2 秒即可听到回答，无需等待视频渲染
                        # elem_id 是 Live2D 实时数字人的唯一钩子：它嵌在 srcdoc iframe
                        # 里，同源可读父文档，靠这个 id 找到 <audio> 拿到音频 URL
                        # （不会影响播放 —— 声音仍由这个播放器放，iframe 只旁路取包络）。
                        # 改这个 id 就要同步改 assets/live2d.html 里的 'guide-audio'。
                        answer_audio = gr.Audio(label="🔊 语音回答", type="filepath",
                                                autoplay=True, elem_id="guide-audio")
                        with gr.Row():
                            user_input = gr.Textbox(
                                label="", lines=3, scale=7,
                                placeholder="在这里输入您的问题，或点击🎤语音输入",
                                show_label=False
                            )
                            with gr.Column(scale=0, min_width=80):
                                send_btn = gr.Button("发送", variant='primary', size='lg')
                                clear_btn = gr.Button("清空", size='lg')
                            voice_audio = gr.Audio(
                                label="", type="filepath", sources=["microphone"],
                                show_label=False, scale=2, min_width=100
                            )
                        voice_status = gr.Markdown("", elem_classes="hint-text")
                        status_text = gr.Markdown("就绪，选择形象后即可提问", elem_classes="status-ok")

                # 下半行：数字人形象。两种并存，用户自选 ——
                #   实时：Live2D，跟着 TTS 音频立刻动嘴，零等待
                #   精细：SadTalker，照片 + 唇形同步，按需渲染（十几秒）
                # 默认实时：导游场景里游客不会为一个回答等十几秒。
                with gr.Row():
                    avatar_mode = gr.Radio(
                        choices=["实时数字人（Live2D）", "精细视频（SadTalker）"],
                        value="实时数字人（Live2D）",
                        label="数字人形象", elem_classes="avatar-mode"
                    )

                # 显隐挂在 Row 上而不是里面的 gr.HTML 上：只藏组件的话，外层 Row
                # 会留下一条带内边距的空行。布局块做 outputs 在 Gradio 4 里是支持的。
                with gr.Row(visible=True) as live2d_row:      # 实时：Live2D
                    live2d_panel = gr.HTML(
                        _build_live2d_html(), elem_classes="live2d-wrap"
                    )

                with gr.Row():                       # 精细：SadTalker 视频
                    with gr.Column(visible=False) as video_col:
                        render_video_btn = gr.Button(
                            "🎬 生成数字人视频", variant='primary', size='lg', interactive=False
                        )
                        gen_video = gr.Video(
                            label="", format="mp4", height=540,
                            show_label=False, elem_classes="video-wrap"
                        )
                        gr.Markdown("*回答后点击上方按钮，由数字人生成口播视频*", elem_classes="hint-text")

                # 游客反馈
                with gr.Accordion("📝 使用反馈", open=False):
                    with gr.Row():
                        fb_rating = gr.Radio(choices=[1, 2, 3, 4, 5], value=5, label="评分",
                                            interactive=True)
                        fb_comment = gr.Textbox(label="建议/意见", lines=1,
                                                placeholder="可选：说说您的感受...")
                    fb_submit = gr.Button("提交反馈", variant='secondary', size='sm')
                    fb_result = gr.Markdown("")

                # 事件绑定
                chat_history_state = gr.State([])
                pending_msg = gr.State("")
                # 待渲染载荷：{audio, image, text}，由 chat_handler 写入、渲染按钮读取
                render_payload = gr.State(None)

                # 对话链路的输出顺序，只在此处定义一次，避免多处元组不同步。
                # 必须与 _chat_out() 的返回顺序严格一致。
                CHAT_OUTPUTS = [chatbot, chat_history_state, answer_audio, gen_video,
                                render_payload, render_video_btn, status_text, user_input]

                def _show_user_msg(user_message, chat_history_state):
                    """立即将用户消息显示在对话框中（不等 AI 回复）"""
                    if not user_message or not user_message.strip():
                        return (
                            _history_to_chatbot(chat_history_state),
                            chat_history_state,
                            gr.update(),
                            ""
                        )
                    new_history = list(chat_history_state)
                    new_history.append({'role': 'user', 'content': user_message.strip()})
                    return (
                        _history_to_chatbot(new_history),
                        new_history,
                        gr.update(value=""),
                        user_message.strip(),
                    )

                send_btn.click(
                    fn=_show_user_msg,
                    inputs=[user_input, chat_history_state],
                    outputs=[chatbot, chat_history_state, user_input, pending_msg]
                ).then(
                    fn=chat_handler,
                    inputs=[pending_msg, chat_history_state, avatar_dropdown,
                            voice_select, model_select, personalized_mode, user_state],
                    outputs=CHAT_OUTPUTS
                )
                user_input.submit(
                    fn=_show_user_msg,
                    inputs=[user_input, chat_history_state],
                    outputs=[chatbot, chat_history_state, user_input, pending_msg]
                ).then(
                    fn=chat_handler,
                    inputs=[pending_msg, chat_history_state, avatar_dropdown,
                            voice_select, model_select, personalized_mode, user_state],
                    outputs=CHAT_OUTPUTS
                )
                # 按需生成数字人视频：渲染期间按钮禁用，避免重复点击压垮 GPU
                render_video_btn.click(
                    fn=_render_begin,
                    inputs=[],
                    outputs=[render_video_btn, status_text]
                ).then(
                    fn=render_video_handler,
                    inputs=[render_payload],
                    outputs=[gen_video, status_text]
                ).then(
                    fn=_render_end,
                    inputs=[],
                    outputs=[render_video_btn]
                )

                # 形象切换。只切 visible，**不重建 iframe** —— gr.HTML 里的 iframe
                # 被 display:none 时不会被卸载，Pixi 停在 0×0 渲染，切回来必须要
                # resize 否则白屏。live2d.html 里用 ResizeObserver + 500ms 看门狗
                # 兜住了这件事，所以这里放心切。
                #
                # 刻意不把 live2d_row / video_col 放进 CHAT_OUTPUTS 或
                # SESSION_OUTPUTS：那两个元组现在是 8 元和 14 元，登录、登出、清空
                # 三处都要严格同步，为一次纯前端的显隐去碰它们不划算。
                def _switch_avatar_mode(choice):
                    live = not (choice or '').startswith('精细')
                    return gr.update(visible=live), gr.update(visible=not live)

                avatar_mode.change(
                    fn=_switch_avatar_mode,
                    inputs=[avatar_mode],
                    outputs=[live2d_row, video_col]
                )
                clear_btn.click(
                    fn=clear_chat_handler,
                    inputs=[],
                    outputs=CHAT_OUTPUTS
                )
                # 语音输入转录
                def _voice_to_text(audio_path):
                    if audio_path is None:
                        return gr.update(), ""
                    try:
                        text = transcribe(audio_path)
                        if text:
                            return gr.update(value=text), "语音识别完成 ✓"
                        return gr.update(), "未检测到语音"
                    except Exception as e:
                        return gr.update(), f"识别失败: {str(e)[:50]}"

                voice_audio.stop_recording(
                    fn=_voice_to_text,
                    inputs=[voice_audio],
                    outputs=[user_input, voice_status]
                )

                # 切换形象时更新预览
                avatar_dropdown.change(
                    fn=lambda name: get_avatar_path(name) if name else None,
                    inputs=[avatar_dropdown],
                    outputs=[avatar_preview]
                )
                fb_submit.click(
                    fn=submit_feedback,
                    inputs=[fb_rating, fb_comment],
                    outputs=[fb_result]
                )

            # =================================================================
            # Tab 2: 景区地图
            #
            # 整个板块就是一个 iframe，里面是 assets/scenic_map.html。这样地图自己的
            # CSS/JS 不会和 Gradio 的页面打架，那份 HTML 还能单独双击打开调试。
            # 它不注册任何服务端事件，所以跟 CHAT_OUTPUTS / SESSION_OUTPUTS /
            # _on_admin_tab_select 这些 outputs 元组完全无关，插入它是安全的。
            # =================================================================
            with gr.TabItem("景区地图", elem_id="scenic-map-tab"):
                gr.HTML(_build_scenic_map_html(), elem_id="scenic-map-frame")

            # =================================================================
            # Tab 3: 管理后台
            # =================================================================
            with gr.TabItem("管理后台", visible=False) as admin_tab_item:
                with gr.Tabs() as admin_tabs:

                    # ---- 运营数据 ----
                    with gr.TabItem("运营数据"):
                        dash_btn = gr.Button("刷新数据", size='sm')
                        dash_summary = gr.Markdown("点击「刷新数据」加载...")
                        dash_rating = gr.Image(label="评分分布", value=None, height=520, show_label=True, elem_classes="dash-chart")
                        dash_top = gr.Image(label="热门提问 Top 8", value=None, height=570, show_label=True, elem_classes="dash-chart")
                        dash_trend = gr.Image(label="每日对话趋势", value=None, height=550, show_label=True, elem_classes="dash-chart")

                        dash_btn.click(fn=_refresh_dashboard, inputs=[],
                                       outputs=[dash_summary, dash_rating, dash_top, dash_trend])

                    # ---- 对话日志 ----
                    with gr.TabItem("对话日志"):
                        log_page_state = gr.State({'days': 7, 'page': 1})
                        with gr.Row():
                            log_days = gr.Slider(1, 30, value=7, step=1, label="查询天数")
                            log_btn = gr.Button("查询日志", size='sm')
                        log_table = gr.Dataframe(
                            headers=['#', '时间', '用户消息', '状态', '错误信息'],
                            label="对话记录", row_count=PAGE_SIZE
                        )
                        with gr.Row():
                            log_prev_btn = gr.Button("◀ 上一页", size='sm', scale=1)
                            log_page_label = gr.Markdown("第 0/0 页", elem_classes="hint-text")
                            log_next_btn = gr.Button("下一页 ▶", size='sm', scale=1)
                        log_status = gr.Markdown("")
                        # 查询按钮 → 重置到第1页
                        log_btn.click(fn=_log_query, inputs=[log_days],
                                      outputs=[log_table, log_status, log_page_label, log_page_state])
                        log_prev_btn.click(fn=_log_prev_page, inputs=[log_page_state],
                                           outputs=[log_table, log_status, log_page_label, log_page_state])
                        log_next_btn.click(fn=_log_next_page, inputs=[log_page_state],
                                           outputs=[log_table, log_status, log_page_label, log_page_state])

                        # ---- 多维度游客画像 ----
                        gr.Markdown("---")
                        gr.Markdown("### 📊 多维度游客画像")
                        with gr.Row():
                            profile_days = gr.Slider(7, 90, value=30, step=1, label="分析天数")
                            profile_btn = gr.Button("分析画像", size='sm')
                        profile_result = gr.Markdown("点击「分析画像」查看游客偏好分布")
                        profile_btn.click(fn=_refresh_profile, inputs=[profile_days],
                                          outputs=[profile_result])

                    # ---- 游客反馈 ----
                    with gr.TabItem("游客反馈"):
                        fb_page_state = gr.State({'page': 1})
                        fb_refresh_btn = gr.Button("刷新反馈", size='sm')
                        fb_table = gr.Dataframe(
                            headers=['#', '时间', '评分', '评论'],
                            label="反馈记录", row_count=FB_PAGE_SIZE
                        )
                        with gr.Row():
                            fb_prev_btn = gr.Button("◀ 上一页", size='sm', scale=1)
                            fb_page_label = gr.Markdown("第 0/0 页", elem_classes="hint-text")
                            fb_next_btn = gr.Button("下一页 ▶", size='sm', scale=1)
                        fb_fb_status = gr.Markdown("")

                        def _fb_query(page_state):
                            """分页查询反馈"""
                            page = page_state.get('page', 1) if page_state else 1
                            total = count_feedback(days=30)
                            total_pages = max(1, (total + FB_PAGE_SIZE - 1) // FB_PAGE_SIZE)
                            page = max(1, min(page, total_pages))
                            offset = (page - 1) * FB_PAGE_SIZE
                            items = get_feedback(days=30, offset=offset, count=FB_PAGE_SIZE)

                            new_state = {'page': page}

                            if not items:
                                return (gr.update(value=[]),
                                        "暂无反馈",
                                        gr.update(value="第 0/0 页"),
                                        new_state)

                            rows = [[offset + i + 1, f['timestamp'][:16].replace('T', ' '),
                                     '★' * f['rating'] + '☆' * (5 - f['rating']),
                                     f.get('comment', '')[:60]]
                                    for i, f in enumerate(items)]
                            stats = get_feedback_stats()
                            s = f"共 {stats['count']} 条 | 均分 {stats['avg_rating']}/5 | 第 {page}/{total_pages} 页"
                            return (gr.update(value=rows), s,
                                    gr.update(value=f"第 {page}/{total_pages} 页"),
                                    new_state)

                        def _fb_refresh():
                            """刷新反馈（重置到第1页）"""
                            return _fb_query({'page': 1})

                        def _fb_prev_page(page_state):
                            """上一页"""
                            if page_state is None:
                                return _fb_query({'page': 1})
                            page_state['page'] = max(1, page_state.get('page', 1) - 1)
                            return _fb_query(page_state)

                        def _fb_next_page(page_state):
                            """下一页"""
                            if page_state is None:
                                return _fb_query({'page': 1})
                            total = count_feedback(days=30)
                            total_pages = max(1, (total + FB_PAGE_SIZE - 1) // FB_PAGE_SIZE)
                            page_state['page'] = min(total_pages, page_state.get('page', 1) + 1)
                            return _fb_query(page_state)

                        fb_refresh_btn.click(fn=_fb_refresh, inputs=[],
                                             outputs=[fb_table, fb_fb_status, fb_page_label, fb_page_state])
                        fb_prev_btn.click(fn=_fb_prev_page, inputs=[fb_page_state],
                                          outputs=[fb_table, fb_fb_status, fb_page_label, fb_page_state])
                        fb_next_btn.click(fn=_fb_next_page, inputs=[fb_page_state],
                                          outputs=[fb_table, fb_fb_status, fb_page_label, fb_page_state])

                        # ---- 反馈分析报表 ----
                        gr.Markdown("---")
                        gr.Markdown("### 📊 反馈趋势分析")
                        with gr.Row():
                            analysis_days = gr.Slider(7, 90, value=30, step=1, label="分析天数")
                            analysis_btn = gr.Button("生成报表", size='sm')
                        analysis_report = gr.Markdown("点击「生成报表」查看反馈趋势与游客诉求")

                        def _feedback_report(days):
                            data = get_feedback_analysis(days=int(days) if days else 30)
                            if data['total'] == 0:
                                return "暂无反馈数据"

                            lines = [
                                f"#### 📈 总览（近 {days} 天）",
                                f"| 总反馈 | 均分 | 好评率(≥4) | 差评率(≤2) |",
                                f"|--------|------|------------|------------|",
                            ]
                            total = data['total']
                            good = sum(data['rating_breakdown'].get(str(r), 0) for r in [4, 5])
                            bad = sum(data['rating_breakdown'].get(str(r), 0) for r in [1, 2])
                            lines.append(
                                f"| {total} | {data['avg_rating']}/5 | {good}/{total} ({int(good/total*100) if total else 0}%) | {bad}/{total} ({int(bad/total*100) if total else 0}%) |"
                            )

                            # 评分分布
                            lines.append("")
                            lines.append("**评分分布**")
                            dist = data['rating_breakdown']
                            lines.append(f"| 1星 | 2星 | 3星 | 4星 | 5星 |")
                            lines.append(f"|-----|-----|-----|-----|-----|")
                            lines.append(f"| {dist.get('1', 0)} | {dist.get('2', 0)} | {dist.get('3', 0)} | {dist.get('4', 0)} | {dist.get('5', 0)} |")

                            # 评分趋势
                            trend = data.get('trend', [])
                            if trend:
                                lines.append("")
                                lines.append("**评分趋势**")
                                lines.append("| 日期 | 反馈数 | 均分 | 趋势 |")
                                lines.append("|------|--------|------|------|")
                                for t in trend[-14:]:
                                    bar = "█" * int(t['avg_rating']) + ("▌" if t['avg_rating'] % 1 >= 0.5 else "")
                                    lines.append(f"| {t['date']} | {t['count']} | {t['avg_rating']} | {bar} |")

                            # 话题分类
                            topics = data.get('top_topics', [])
                            if topics:
                                lines.append("")
                                lines.append("**游客关注话题**")
                                lines.append("| 类别 | 提及次数 |")
                                lines.append("|------|----------|")
                                for t in topics[:10]:
                                    lines.append(f"| {t['label']} | {t['count']} |")

                            # 景点关联
                            attrs = data.get('top_attractions', [])
                            if attrs:
                                lines.append("")
                                lines.append("**景点相关反馈**")
                                lines.append("| 景点 | 提及次数 |")
                                lines.append("|------|----------|")
                                for a in attrs[:8]:
                                    lines.append(f"| {a['label']} | {a['count']} |")

                            # 高频词
                            kw = data.get('keywords', [])
                            if kw:
                                lines.append("")
                                lines.append(f"**高频关键词**：{' · '.join([k['word'] for k in kw[:15]])}")

                            # 痛点
                            pains = data.get('pain_points', [])
                            if pains:
                                lines.append("")
                                lines.append(f"**⚠️ 服务痛点（{len(pains)} 条低分反馈）**")
                                for p in pains[:10]:
                                    lines.append(f"- [{p['rating']}★] {p['date']} — {p['comment'][:80]}")

                            return "\n".join(lines)

                        analysis_btn.click(fn=_feedback_report, inputs=[analysis_days],
                                           outputs=[analysis_report])

                    # ---- 形象管理 ----
                    with gr.TabItem("形象管理"):
                        gr.Markdown("### 管理数字人形象")
                        avatars_gallery = gr.Gallery(
                            value=[p for _, p in list_avatars()],
                            label="当前形象", columns=4, height=400,
                            allow_preview=True, elem_classes="avatar-gallery"
                        )
                        avatars_label = gr.Markdown("")
                        with gr.Row():
                            # 左：添加形象
                            with gr.Column(scale=1):
                                gr.Markdown("**添加形象**")
                                add_name = gr.Textbox(label="形象名称", placeholder="给新形象起个名字...")
                                add_file = gr.File(label="上传图片", file_types=["image"])
                                add_btn = gr.Button("添加形象", variant='primary')
                                add_status = gr.Markdown("")

                            # 右：编辑形象
                            with gr.Column(scale=1):
                                gr.Markdown("**编辑形象**")
                                edit_select = gr.Dropdown(
                                    label="选择要编辑的形象",
                                    choices=[n for n, _ in list_avatars()]
                                )
                                edit_new_name = gr.Textbox(label="重命名（可选）", placeholder="留空则不更名")
                                edit_new_file = gr.File(label="替换图片（可选）", file_types=["image"])
                                with gr.Row():
                                    edit_save_btn = gr.Button("保存修改", variant='primary')
                                    edit_del_btn = gr.Button("删除形象", variant='stop')
                                edit_status = gr.Markdown("")

                        def _refresh_avatar_names():
                            return [n for n, _ in list_avatars()]

                        def _refresh_all_avatars():
                            avatars = list_avatars()
                            paths = [p for _, p in avatars]
                            names = [n for n, _ in avatars]
                            info = f"共 {len(avatars)} 个形象"
                            return gr.update(value=paths), info, gr.update(choices=names)

                        def _add_avatar(name, file):
                            if not name or not name.strip():
                                return _refresh_all_avatars() + ("请输入形象名称",) + (gr.update(choices=_refresh_avatar_names()),) + (gr.update(), gr.update())
                            if file is None:
                                return _refresh_all_avatars() + ("请选择图片文件",) + (gr.update(choices=_refresh_avatar_names()),) + (gr.update(), gr.update())
                            ok = add_avatar(name.strip(), file.name)
                            msg = f"已添加「{name}」" if ok else "添加失败"
                            return _refresh_all_avatars() + (msg,) + (gr.update(choices=_refresh_avatar_names()),) + ("", None)

                        def _edit_avatar(select_name, new_name, file):
                            if not select_name:
                                return _refresh_all_avatars() + ("",) + ("请选择要编辑的形象",) + (gr.update(choices=_refresh_avatar_names()),) + (gr.update(value=None),)
                            msg_parts = []
                            if new_name and new_name.strip() and new_name.strip() != select_name:
                                if rename_avatar(select_name, new_name.strip()):
                                    msg_parts.append(f"已重命名为「{new_name}」")
                                    select_name = new_name.strip()
                                else:
                                    msg_parts.append("重命名失败")
                            if file is not None:
                                delete_avatar(select_name)
                                add_avatar(select_name, file.name)
                                msg_parts.append(f"已更新「{select_name}」的图片")
                            msg = '；'.join(msg_parts) if msg_parts else "未做任何修改"
                            return _refresh_all_avatars() + ("",) + (msg,) + (gr.update(choices=_refresh_avatar_names()),) + (gr.update(value=None),)

                        def _del_avatar(name):
                            if not name:
                                return _refresh_all_avatars() + ("",) + ("请选择要删除的形象",) + (gr.update(choices=_refresh_avatar_names()),)
                            ok = delete_avatar(name)
                            msg = f"已删除「{name}」" if ok else "删除失败"
                            return _refresh_all_avatars() + ("",) + (msg,) + (gr.update(choices=_refresh_avatar_names()),)

                        add_btn.click(
                            fn=_add_avatar,
                            inputs=[add_name, add_file],
                            outputs=[avatars_gallery, avatars_label, edit_select, add_status, avatar_dropdown, add_name, add_file]
                        )
                        edit_save_btn.click(
                            fn=_edit_avatar,
                            inputs=[edit_select, edit_new_name, edit_new_file],
                            outputs=[avatars_gallery, avatars_label, edit_select, edit_new_name, edit_status, avatar_dropdown, edit_new_file]
                        )
                        edit_del_btn.click(
                            fn=_del_avatar,
                            inputs=[edit_select],
                            outputs=[avatars_gallery, avatars_label, edit_select, edit_new_name, edit_status, avatar_dropdown]
                        )

                    # ---- 用户管理 ----
                    with gr.TabItem("用户管理"):
                        gr.Markdown("### 管理用户账号")

                        _initial_users = list_users()
                        _initial_names = [u['username'] for u in _initial_users if u['username'] != 'admin']

                        def _refresh_user_list():
                            users = list_users()
                            if not users:
                                return (gr.update(value=[]),
                                        "暂无用户",
                                        gr.update(choices=[]))
                            rows = [[u['username'], u['role'], u.get('status', 'active'),
                                     u.get('last_login', '-')[:16] if u.get('last_login') else '-']
                                    for u in users]
                            names = [u['username'] for u in users if u['username'] != 'admin']
                            active = sum(1 for u in users if u.get('status', 'active') == 'active')
                            banned = sum(1 for u in users if u.get('status') == 'banned')
                            return (gr.update(value=rows),
                                    f"共 {len(users)} 个用户 | 活跃 {active} | 封禁 {banned}",
                                    gr.update(choices=names))

                        user_table = gr.Dataframe(
                            headers=['用户名', '角色', '状态', '最后登录'],
                            label="用户列表", row_count=8,
                            value=[[u['username'], u['role'], u.get('status', 'active'),
                                    u.get('last_login', '-')[:16] if u.get('last_login') else '-']
                                   for u in _initial_users]
                        )
                        user_status = gr.Markdown("")

                        with gr.Row():
                            with gr.Column(scale=1):
                                gr.Markdown("**新增用户**")
                                new_user_name = gr.Textbox(label="用户名", placeholder="输入新用户名...")
                                new_user_pwd = gr.Textbox(label="密码", type="password", placeholder="输入密码...")
                                new_user_btn = gr.Button("新增用户", variant='primary', size='sm')
                                new_user_msg = gr.Markdown("")

                            with gr.Column(scale=1):
                                gr.Markdown("**封禁/解封**")
                                ban_select = gr.Dropdown(
                                    label="选择用户", choices=_initial_names,
                                    value=_initial_names[0] if _initial_names else None
                                )
                                with gr.Row():
                                    ban_btn = gr.Button("封禁", variant='stop', size='sm')
                                    unban_btn = gr.Button("解封", size='sm')
                                ban_msg = gr.Markdown("")

                            with gr.Column(scale=1):
                                gr.Markdown("**清理僵尸账号**")
                                gr.Markdown("*删除40天未登录的普通用户*")
                                cleanup_btn = gr.Button("清理僵尸账号", variant='stop', size='sm')
                                cleanup_msg = gr.Markdown("")

                        # 事件绑定
                        def _admin_add_user(name, pwd):
                            if not name or not name.strip():
                                return ("", "", "❌ 请输入用户名") + _refresh_user_list()
                            if not pwd or len(pwd) < 4:
                                return (gr.update(), gr.update(), "❌ 密码至少4位") + _refresh_user_list()
                            ok, msg = add_user_by_admin(name.strip(), pwd)
                            prefix = "✅" if ok else "❌"
                            if ok:
                                return ("", "", f"{prefix} {msg}") + _refresh_user_list()
                            else:
                                return (gr.update(), gr.update(), f"{prefix} {msg}") + _refresh_user_list()

                        new_user_btn.click(
                            fn=_admin_add_user,
                            inputs=[new_user_name, new_user_pwd],
                            outputs=[new_user_name, new_user_pwd, new_user_msg,
                                     user_table, user_status, ban_select]
                        )

                        def _admin_ban(name):
                            if not name:
                                return ("❌ 请选择用户",) + _refresh_user_list()
                            ok, msg = ban_user(name)
                            return (f"{'✅' if ok else '❌'} {msg}",) + _refresh_user_list()

                        ban_btn.click(
                            fn=_admin_ban,
                            inputs=[ban_select],
                            outputs=[ban_msg, user_table, user_status, ban_select]
                        )

                        def _admin_unban(name):
                            if not name:
                                return ("❌ 请选择用户",) + _refresh_user_list()
                            ok, msg = unban_user(name)
                            return (f"{'✅' if ok else '❌'} {msg}",) + _refresh_user_list()

                        unban_btn.click(
                            fn=_admin_unban,
                            inputs=[ban_select],
                            outputs=[ban_msg, user_table, user_status, ban_select]
                        )

                        def _admin_cleanup():
                            count, names = cleanup_inactive(days=40)
                            if count == 0:
                                return "没有需要清理的僵尸账号", *_refresh_user_list()
                            return f"✅ 已删除 {count} 个僵尸账号：{', '.join(names)}", *_refresh_user_list()

                        cleanup_btn.click(
                            fn=_admin_cleanup,
                            inputs=[],
                            outputs=[cleanup_msg, user_table, user_status, ban_select]
                        )

                    # ---- 用户画像 ----
                    with gr.TabItem("用户画像"):
                        _profile_choices = _profile_user_choices()

                        with gr.Row():
                            profile_user_dd = gr.Dropdown(
                                label="选择用户", choices=_profile_choices,
                                value=_profile_choices[0] if _profile_choices else None,
                                interactive=True, scale=3)
                            profile_regen_btn = gr.Button("重新生成总结", size='sm', scale=1)
                            profile_clear_btn = gr.Button("清除该用户画像",
                                                          variant='stop', size='sm', scale=1)

                        profile_stats = gr.Markdown(_profile_stats_md())
                        profile_detail = gr.Markdown("加载中…")
                        gr.Markdown("---")
                        profile_table = gr.Dataframe(
                            headers=['用户名', '累计提问', 'Top 兴趣', '画像总结', '最后更新'],
                            label="用户画像总览", row_count=10)

                        profile_regen_btn.click(
                            fn=_regen_profile_summary,
                            inputs=[profile_user_dd],
                            outputs=[profile_detail]
                        )
                        profile_clear_btn.click(
                            fn=_clear_user_profile,
                            inputs=[profile_user_dd],
                            outputs=[profile_detail, profile_stats, profile_table]
                        )
                        profile_user_dd.change(
                            fn=_profile_select,
                            inputs=[profile_user_dd],
                            outputs=[profile_detail]
                        )

                # 切换 Tab 时自动加载数据
                def _on_admin_tab_select(profile_user):
                    """运营数据 / 游客反馈 / 对话日志 / 用户画像 自动加载，无需手动刷新"""
                    return (_refresh_dashboard() + _fb_refresh() + _log_query(7)
                            + (_refresh_profile(30),) + (_feedback_report(30),)
                            + _refresh_user_profiles(profile_user))

                # 把 profile_user 传进来（而不是每次都传 None）是为了让管理员切到别的
                # 子 Tab 再切回来时，选中的用户不会被重置成列表第一个。
                admin_tabs.select(
                    fn=_on_admin_tab_select,
                    inputs=[profile_user_dd],
                    outputs=[dash_summary, dash_rating, dash_top, dash_trend,
                             fb_table, fb_fb_status, fb_page_label, fb_page_state,
                             log_table, log_status, log_page_label, log_page_state,
                             profile_result, analysis_report,
                             profile_user_dd, profile_stats, profile_table, profile_detail]
                )

        # 页脚
        gr.HTML('<div class="footer">灵山胜境 AI 数字导游 · 管理后台</div>')

        # =================================================================
        # 登录 / 注册 / 登出 事件
        # =================================================================
        def _admin_tab_js(show):
            """注入 JS 强制 隐藏/显示 管理后台标签按钮"""
            if show:
                return """<script>(function(){var b=document.querySelectorAll('button,[role="tab"]');for(var i=0;i<b.length;i++){if(b[i].textContent.includes('管理后台')){b[i].style.display='';}}})()</script>"""
            else:
                return """<script>(function(){var b=document.querySelectorAll('button,[role="tab"]');for(var i=0;i<b.length;i++){if(b[i].textContent.includes('管理后台')){b[i].style.display='none';}}})()</script>"""

        def _login_hider_js(hide):
            """通过 CSS 注入强制 隐藏/显示 登录遮罩"""
            if hide:
                return """<style>#login-overlay{display:none!important}</style>"""
            else:
                return """<style>#login-overlay{display:flex!important}</style>"""

        def _reset_chat_session():
            """换账号时清空上一位游客的对话上下文。

            gr.State 的生命周期是**整个浏览器会话**，不是登录会话。不清的话，
            alice 登出、bob 在同一台机器上登录后，chat_history_state 里仍然是
            alice 的对话：界面上会看到上一个人的问答，而且
            detect_interests(..., chat_history_state) 会把 alice 的兴趣算到 bob
            头上。景区 kiosk 就是真人轮换使用的场景，这不是理论风险。
            返回 (chatbot, chat_history_state, pending_msg, render_payload, render_video_btn)
            """
            return ([], [], "", None, gr.update(interactive=False))

        def handle_login(username, password):
            ok, msg, user = login(username, password)
            if ok:
                role_text = "管理员" if user['role'] == 'admin' else "用户"
                is_admin = user['role'] == 'admin'
                return (
                    user,                                    # user_state
                    gr.update(visible=False),                # login_col
                    gr.update(visible=True),                 # header_row
                    gr.update(visible=True),                 # tabs
                    f"欢迎，{user['username']}（{role_text}）", # user_info
                    gr.update(visible=is_admin),             # admin_tab_item
                    msg,                                     # login_msg
                    _admin_tab_js(is_admin),                 # admin_tab_hider
                    _login_hider_js(True),                   # login_hider
                ) + _reset_chat_session()
            else:
                return (
                    None,                                    # user_state
                    gr.update(),                             # login_col
                    gr.update(),                             # header_row
                    gr.update(),                             # tabs
                    gr.update(),                             # user_info
                    gr.update(),                             # admin_tab_item
                    f"❌ {msg}",                             # login_msg
                    _admin_tab_js(False),                    # admin_tab_hider
                    _login_hider_js(False),                  # login_hider
                ) + _reset_chat_session()

        def handle_register(username, password):
            ok, msg = register(username, password)
            if ok:
                return f"✅ {msg}", "", ""
            else:
                return f"❌ {msg}", gr.update(), gr.update()

        def handle_logout():
            return (
                None,                       # user_state
                gr.update(visible=True),    # login_col
                gr.update(visible=False),   # header_row
                gr.update(visible=False),   # tabs
                gr.update(),                # user_info
                gr.update(visible=False),   # admin_tab_item
                "",                         # login_msg
                _admin_tab_js(False),       # admin_tab_hider
                _login_hider_js(False),     # login_hider
            ) + _reset_chat_session()

        # 登录/登出都要清掉上一位游客的对话上下文，见 _reset_chat_session 的注释
        SESSION_OUTPUTS = [user_state, login_col, header_row, tabs, user_info,
                           admin_tab_item, login_msg, admin_tab_hider, login_hider,
                           chatbot, chat_history_state, pending_msg, render_payload,
                           render_video_btn]

        login_btn.click(
            fn=handle_login,
            inputs=[login_username, login_password],
            outputs=SESSION_OUTPUTS
        )
        reg_btn.click(
            fn=handle_register,
            inputs=[login_username, login_password],
            outputs=[login_msg, login_username, login_password]
        )
        logout_btn.click(
            fn=handle_logout,
            inputs=[],
            outputs=SESSION_OUTPUTS
        )

        # 修改密码 — 显示表单
        def _show_change_pwd():
            return (gr.update(visible=True),   # change_pwd_row
                    gr.update(visible=False),   # tabs
                    "", "", "", "", "")          # 清空输入和消息

        change_pwd_btn.click(
            fn=_show_change_pwd,
            inputs=[],
            outputs=[change_pwd_row, tabs, pwd_old, pwd_new, pwd_confirm, pwd_msg]
        )

        # 修改密码 — 取消
        def _cancel_change_pwd():
            return (gr.update(visible=False),   # change_pwd_row
                    gr.update(visible=True),     # tabs
                    "", "", "", "")              # 清空

        pwd_cancel_btn.click(
            fn=_cancel_change_pwd,
            inputs=[],
            outputs=[change_pwd_row, tabs, pwd_old, pwd_new, pwd_confirm, pwd_msg]
        )

        # 修改密码 — 提交
        def _submit_change_pwd(user, old_pwd, new_pwd, confirm_pwd):
            if not user:
                return (gr.update(visible=False), gr.update(visible=True),
                        "", "", "", "请先登录")
            if new_pwd != confirm_pwd:
                return (gr.update(), gr.update(),
                        gr.update(), gr.update(), gr.update(), "两次输入的新密码不一致")
            ok, msg = change_password(user['username'], old_pwd, new_pwd)
            if ok:
                return (gr.update(visible=False), gr.update(visible=True),
                        "", "", "", f"✅ {msg}")
            else:
                return (gr.update(), gr.update(),
                        gr.update(), gr.update(), gr.update(), f"❌ {msg}")

        pwd_submit_btn.click(
            fn=_submit_change_pwd,
            inputs=[user_state, pwd_old, pwd_new, pwd_confirm],
            outputs=[change_pwd_row, tabs, pwd_old, pwd_new, pwd_confirm, pwd_msg]
        )

    return demo


if __name__ == "__main__":
    demo = sadtalker_demo()
    demo.queue(max_size=10)
    # 端口可用环境变量覆盖：启动数字导游.bat 里设 SADTALKER_PORT 即可，
    # 端口被占时不用改代码。默认 7861（7860 常被别的 Gradio 应用占用）。
    _port = int(os.environ.get('SADTALKER_PORT', '7861'))
    # allowed_paths：景区地图的导览图走 /file=assets/scenic_map.png 取，
    # 不加这一条会 403（gradio/routes.py:598-605）。它只是往白名单里追加目录，
    # 头像和生成视频走的是 temp_file_sets（created_by_app）那条路，不受影响。
    demo.launch(server_name="127.0.0.1", server_port=_port,
                allowed_paths=[_ASSETS_DIR])
