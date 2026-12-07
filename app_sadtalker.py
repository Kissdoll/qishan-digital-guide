# --- 启动兼容性补丁（必须在所有 import 之前） ---
import os as _os, sys as _sys, types as _types

# 1. 修复 Windows SSL 证书问题（Python 3.9 + OpenSSL 3.6 的 DER 解析 bug）
if _os.name == 'nt':
    import ssl as _ssl

    # 1a. 治本。本环境的 OpenSSL 3.6.3 解析 DER 的那条分支坏了：
    #     load_verify_locations(cadata=<DER 字节>) 一律报
    #     [ASN1: NOT_ENOUGH_DATA]，而把**同一份字节**转成 PEM 就正常。
    #     偏偏 ssl.py 的 _load_windows_store_certs() 正是把 Windows 证书存储里的
    #     DER 整段拼起来喂给 cadata= 的 —— 于是 load_default_certs() 必炸、
    #     create_default_context() 跟着炸，任何在 import 阶段就建默认 SSL 上下文的
    #     库（aiohttp → edge-tts → src/utils/text2speech.py）都会把整个 app 拖死。
    #     报错栈落在 _ssl.c 里，看着像证书坏了，其实证书一张都没坏。
    #     修法：改成逐个证书转 PEM 再喂，只用公开 API。信任库仍来自系统存储。
    #     旁证：同机另外三个 Python（OpenSSL 3.0.20 / 3.5.6）读同一个证书存储都正常。
    try:
        def _patched_load_windows_store_certs(self, storename, purpose):
            pems = []
            try:
                for _cert, _encoding, _trust in _ssl.enum_certificates(storename):
                    # CA 证书不会是 PKCS#7 编码的
                    if _encoding != 'x509_asn':
                        continue
                    if _trust is True or purpose.oid in _trust:
                        pems.append(_ssl.DER_cert_to_PEM_cert(_cert))
            except PermissionError:
                pass
            if pems:
                self.load_verify_locations(cadata=''.join(pems))

        _ssl.SSLContext._load_windows_store_certs = _patched_load_windows_store_certs
    except Exception:
        pass

    # 1b. 兜底。1a 万一没生效（比如将来 Python 改了那个私有方法名），退一步让
    #     create_default_context 改读 certifi 的 CA bundle。
    #     ⚠️ 它**盖不住 urllib / urllib3**：ssl.py 里
    #     `_create_default_https_context = create_default_context` 是模块加载时
    #     绑死的一次性赋值，替换 create_default_context 影响不到它。
    #     所以 1b 只是兜底，主力是 1a。
    _orig_create_default_context = _ssl.create_default_context

    def _patched_create_default_context(purpose=_ssl.Purpose.SERVER_AUTH, cafile=None,
                                         capath=None, cadata=None):
        """已显式指定证书则直接透传，否则用 certifi"""
        if cafile or capath or cadata:
            return _orig_create_default_context(purpose, cafile=cafile,
                                                capath=capath, cadata=cadata)
        try:
            import certifi as _certifi
            return _orig_create_default_context(purpose, cafile=_certifi.where())
        except Exception:
            return _orig_create_default_context(purpose)

    _ssl.create_default_context = _patched_create_default_context

    # 1c. 自检。这一步是刻意加的：上面两个补丁的失败路径都是静默的，而这次这个
    #     bug 拖了很久，恰恰就是因为补丁静默回落到坏路径、表面上"早就修过了"。
    #     宁可启动时吵一句，也不要让"所有 HTTPS 都失败"变成一个谜。
    try:
        _ctx = _ssl.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
        _ctx.load_default_certs()
        del _ctx
    except Exception as _ssl_err:
        _sys.stderr.write('[启动补丁] SSL 修补没生效，所有 HTTPS 都会失败: %r\n' % (_ssl_err,))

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
import uuid, tempfile, shutil, time, threading
import html as _html, json as _json
from pydub import AudioSegment
import gradio as gr
from src.gradio_demo import SadTalker
from src.utils.text2speech import TTSTalker
from src.utils import avatar_voices, visit_planner, chat_history, live2d_avatars
from src.utils.personal_home import home_html
from src.utils import personal_home as personal_settings
from src.utils.personal_center_ui import build_personal_center, choose_avatar, choose_language, update_profile
from src.utils.voice_admin_ui import build_voice_admin
from src.utils.work_feedback import build_work_feedback_panel
from src.utils.volunteer_ui import build_volunteer_panel
from src.utils.popular_questions import top_questions
from src.utils.followup_questions import FOLLOWUP_PROMPT, split_reply, questions_from_history
from src.utils.voice_call import VoiceRegistry, VoiceEngine, install_voice_routes
from src.utils.llm_talker import LLMTalker, LLMNetworkError
from src.utils.data_store import (log_chat, update_chat_log, backfill_render_ms,
                                   get_chat_stats, get_chat_logs, count_chat_logs,
                                   save_feedback, get_feedback, count_feedback, get_feedback_stats,
                                   get_visitor_profile, get_feedback_analysis)
from src.utils.avatar_manager import list_avatars, add_avatar, delete_avatar, rename_avatar, get_avatar_path
from src.utils.user_auth import (login, register, ensure_admin, list_users, delete_user,
                                   change_password, ban_user, unban_user, cleanup_inactive,
                                   current_account, require_section,
                                   add_user_by_admin, set_user_role, role_label, can_open,
                                   ROLES)
from src.utils.public_reviews import public_feedback_page, publish_review
from src.utils.asr_engine import transcribe
from src.utils.recommendation import (detect_interests, get_recommendations,
                                       build_personalized_prompt, ATTRACTION_KEYWORDS,
                                       detect_routes, build_route_prompt,
                                       build_script_personalization,
                                       ensure_route_recommended, is_route_name,
                                       strip_route_recommendations,
                                       routes_for_map, current_preferences, current_attraction_keywords,
                                       visit_preference, visit_option_summary,
                                       build_visit_preference_prompt,
                                       NO_ROUTE, resolve_route_hits, chat_route_choice, apply_chat_route_choice)
from src.utils.scenic_spots import (find_spots, image_for, spot_images,
                                    spot_search_order, should_skip_spot,
                                    MAX_SPOT_IMAGES)
from src.utils.scenic_map_data import attraction_names
from src.utils.scenic_facts import SCENIC_FACTS_PROMPT, SCENIC_TAIL_GUARD, get_scenic_facts_prompt, get_scenic_tail_guard
from src.utils import scenic_sites
from src.utils.scenic_sites import scenic_request
from src.utils.user_profile import (get_profile, record_question, maybe_summarize,
                                    build_profile_prompt, merge_interests,
                                    list_profiles, clear_profile, has_profile,
                                    interest_weights, interest_breakdown,
                                    SUMMARY_EVERY, MIN_QUESTIONS_FOR_PROFILE)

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
# 路线数据（ROUTES）注入地图页，供左侧列表高亮路线站点。
# 与 AKW 注入同样只有一个来源 —— recommendation.py，地图里的副本只在单独双击调试时生效。
_ROUTES_START = '/*__ROUTES_START__*/'
_ROUTES_END = '/*__ROUTES_END__*/'

# 默认形象的旧名称保留，用于兼容已保存的偏好。实时形象名单统一来自 live2d_avatars。
_LIVE2D_CHOICE = live2d_avatars.DEFAULT

# 个性化导览推荐。2026-09-18 按需求去掉前台的勾选框，改为**恒定开启**。
#
# 为什么留一个常量而不是把 if 整段删掉：勾选框管的是「喂给大模型的提示词要不要
# 带用户画像」，画像本身照样在埋点（见 chat_handler 里那段），所以关掉它只是
# 换了种问法，两条路径都还有用。留一行就能对比效果，也方便赛后按需放回 UI。
_PERSONALIZED_MODE = True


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


def _allow_dir(path):
    """把一个目录追加进 Gradio 的 allowed_paths 白名单。

    /file=... 要靠它才放行（gradio/routes.py:588-605），而 allowed_paths
    只有两个来源、且**互相覆盖**：launch() 的入参，或 GRADIO_ALLOWED_PATHS 环境变量
    （gradio/blocks.py:2303-2312 —— 入参为 None 时读环境变量，两者都没有就清成 []）。
    Blocks.__init__ 不接受这个参数，所以构造之后再赋值也会被 launch() 清掉。

    本文件在 __main__ 里给 launch() 传了参，但 launcher.py:200 还会另调一次不带
    参数的 launch()。两条启动路径都要覆盖，所以这里先把环境变量设上，双保险 ——
    ⚠️ 反过来说，__main__ 那处 launch() 的入参列表要和这里保持同步，否则环境变量
    会被入参整个顶掉（入参不为 None 时环境变量根本不读）。
    """
    cur = os.environ.get('GRADIO_ALLOWED_PATHS', '')
    parts = [p.strip() for p in cur.split(',') if p.strip()]
    if path not in parts:
        parts.append(path)
        os.environ['GRADIO_ALLOWED_PATHS'] = ','.join(parts)


_allow_dir(_ASSETS_DIR)


def _device_is_mobile(device_raw):
    """识别登录回调已综合浏览器检测和请求头得到的设备类型。"""
    return str(device_raw or '').strip() == 'mobile'


_LOGIN_DEVICE_EXPRESSION = """((/Android|iPhone|iPad|iPod|Mobile|Windows Phone/i.test(navigator.userAgent)
    || (navigator.userAgentData && navigator.userAgentData.mobile)
    || (/Macintosh/i.test(navigator.userAgent) && navigator.maxTouchPoints > 1)
    || (window.matchMedia('(max-width: 1024px)').matches
        && window.matchMedia('(pointer: coarse)').matches)) ? 'mobile' : 'desktop')"""


def _route_hider_js(hide):
    """强制 隐藏/显示「本次游览偏好」浮层（#route-overlay）。

    与 `_login_hider_js` 是同一套做法，但**故意不抄那个双写 id 的技巧**：
    那个 `#login-overlay#login-overlay` 是为了压过 _LOGIN_CSS 末尾窄屏 @media 里
    同样 (1,0,0)!important 的 `display:flex` —— 两条同特异性同重要性时靠文档序
    决胜负，而 login_hider 偏偏排在遮罩**前面**，只能靠加一个 id 把特异性提到
    (2,0,0)。#route-overlay 没有这个问题：_ROUTE_CSS 里那条基础规则**不带**
    !important（见那边的注释），所以这里单写一遍 id + !important 就稳赢。

    ⚠️ 放模块级而不是像 _login_hider_js 那样写在 sadtalker_demo 里面：
    浮层的**初始**内容要能在构造时就用上它（见 route_hider 那行），而嵌套函数
    要等到定义那一行执行过才存在 —— 构造发生在定义之前，会直接 NameError。
    """
    if hide:
        return "<style>#route-overlay{display:none!important}</style>"
    return "<style>#route-overlay{display:block!important}</style>"


def _build_scenic_map_html(height=836):
    """读 assets/scenic_map.html，转义后作为 iframe 的 srcdoc 交给 gr.HTML。

    为什么是 iframe + srcdoc，而不是 <iframe src="/file=scenic_map.html">：
    Gradio 的 /file= 路由只对白名单内的 MIME 返回 inline，其余一律
    Content-Disposition: attachment（gradio/routes.py:610-616），而
    XSS_SAFE_MIMETYPES 里恰恰没有 text/html —— 直接嵌会被浏览器当文件下载。
    srcdoc 则绕开整个路由，而且它继承父页面的 origin 和 base URL，所以地图页里
    的 /file=assets/scenic_map.jpg 能正确解析，将来做问答联动也能读 parent.document。

    这个函数在 sadtalker_demo() 里、模型预加载【之后】才被调用：任何异常都会让
    用户干等十几秒之后看到一个 traceback。所以这里只降级，不抛。
    """
    # /file= 的路径参数走 gradio/utils.py:1073 的 os.path.abspath，是相对【当前工作目录】
    # 解析的；而 allowed_paths 是相对 __file__ 的。两者不一致时拿到的是 403 而不是
    # 404，非常难查。启动数字导游.bat 里有 cd /d "%~dp0" 所以没问题，但 launcher.py
    # 不会切目录 —— 这里主动喊一声。
    site = scenic_sites.get_site()
    if not scenic_sites.is_legacy() or site.get('content_managed'):
        from src.utils.scenic_map_data import load_all_spots
        from src.utils.scenic_site_map import pending_map
        spots = load_all_spots()
        if not any(s.get('geo') or (s.get('px') and site.get('guide_image')) for s in spots):
            return pending_map(site, spots)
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

    if not os.path.exists(os.path.join(_ASSETS_DIR, 'scenic_map.jpg')):
        print('[地图] 提示：assets/scenic_map.jpg 还不存在，导览图模式会显示提示条')

    from src.utils.scenic_map_data import load_attractions
    import re
    records = [{k: v for k, v in r.items() if k != 'raw'} for r in load_attractions()]
    data_js = _json.dumps(records, ensure_ascii=False).replace('<', '\\u003c')
    src = re.sub(r'const ATTRACTIONS\s*=\s*\[.*?\]\s*;',
                 lambda _: 'const ATTRACTIONS = ' + data_js + ';', src, count=1, flags=re.S)

    # 地图列表评分：首次打开即带当前汇总；后续由独立信号更新，避免重建地图。
    from src.utils.map_ratings import spot_ratings
    ratings_js = _json.dumps(spot_ratings(), ensure_ascii=False).replace('<', '\\u003c')
    src = src.replace('let SPOT_RATINGS = {};', 'let SPOT_RATINGS = ' + ratings_js + ';', 1)

    # 关键词表整段替换成 recommendation.py 里的那一份。全项目只有一份词表，
    # 地图页的问答联动才不会和后台画像、当前兴趣检测慢慢走样。
    # （地图文件里留的副本只在单独双击打开调试时生效。）
    src = _inject_between(src, _AKW_START, _AKW_END,
                          'const ATTRACTION_KEYWORDS = '
                          + _json.dumps(current_attraction_keywords(), ensure_ascii=False, indent=2) + ';')

    # 路线数据同理注入（数字人讲哪条路线 → 地图左边哪几个站点亮）。
    # 这里**多做一次标记存在性检查**，是这个注入点和上面两个不同的地方：
    # _inject_between 找不到标记时静默返回原文（见它的注释，那是刻意的），可这里静默的
    # 代价不一样 —— 地图文件里那份 ROUTES 是手工副本，迟早和 recommendation.ROUTES 走样，
    # 而走样的表现是「数字人讲了路线、左边列表不亮」，页面上没有任何报错可查。
    if _ROUTES_START not in src or _ROUTES_END not in src:
        print('[地图] 警告：assets/scenic_map.html 里找不到 ROUTES 注入口'
              '（/*__ROUTES_START__*/ 与 /*__ROUTES_END__*/），路线联动将退化成文件内的副本。')
    else:
        # ⚠️ 变量名必须与地图里**读**的那个名字逐字相同：地图侧写的是
        # `ROUTE_DATA.routes`（见 scenic_map.html 的 findRoute / onChat 一带）。
        # 这里曾经注入 'const ROUTES = '（少了 _DATA），后果是地图里 ROUTE_DATA
        # 始终 undefined → `ROUTE_DATA.routes` 抛 TypeError → **路线高亮在应用里
        # 从来没亮过**，而单独双击打开地图页时（用文件里那份副本）却完全正常，
        # 所以只看截图/只看文件都发现不了。tools/sync_map_copies.py 生成的也是
        # 这个名字，两边必须一致 —— 自检里有一条专门守它。
        src = _inject_between(src, _ROUTES_START, _ROUTES_END,
                              'const ROUTE_DATA = '
                              + _json.dumps(routes_for_map(), ensure_ascii=False, indent=2) + ';')

    # 天地图 key 同理由外部注入，不写死在文件里（理由见 _load_tianditu_tk 的注释）。
    tk = _load_tianditu_tk()
    src = _inject_between(src, _TK_START, _TK_END, '  TK: ' + _json.dumps(tk))
    if not tk:
        print('[地图] 提示：没有天地图 key。设环境变量 TIANDITU_TK，或把 key 写进 '
              'assets/scenic_map.key（已被 .gitignore 排除）。地图页只显示降级提示，不显示底图。')

    if not scenic_sites.is_legacy() or site.get('content_managed'):
        from src.utils.scenic_site_map import configure_map
        src = configure_map(src, site, records)

    # 属性值转义：& < > " ' 全转。浏览器解析属性时会做一次实体解码，srcdoc 拿到的
    # 就是原文，往返无损。这里不能用 urllib.parse.quote —— srcdoc 要的是 HTML 实体，
    # 不是百分号编码。
    #
    # 刻意不写 src 属性（有 srcdoc 时 src 本来也会被忽略），也刻意不加 sandbox：
    # 一旦加了 sandbox 又没带 allow-same-origin，iframe 就变成不透明 origin，
    # /file= 的 fetch 会变成跨域请求、parent.document 也会直接抛 SecurityError。
    from src.utils.scenic_site_map import site_information
    return site_information(site) + (f'<iframe title="景区地图" allowfullscreen allow="fullscreen" srcdoc="{_html.escape(src, quote=True)}" '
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


def _build_live2d_html(height=460, avatar_name=_LIVE2D_CHOICE, preview=False):
    """为选中的形象注入唯一模型和名称，返回 srcdoc iframe。

    切换 Live2D 时更新 iframe，避免多个形象都加载清单中的第一个模型。
    缺少模型时交给模板展示加载提示，不回退为另一个人物。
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

    spec = live2d_avatars.AVATARS.get(live2d_avatars.canonical_name(avatar_name))
    models = [spec['model']] if spec and spec['model'] in _discover_live2d_models() else []
    if _L2D_MODELS_START in src and _L2D_MODELS_END in src:
        src = _inject_between(src, _L2D_MODELS_START, _L2D_MODELS_END,
                              'const MODELS = ' + _json.dumps(models, ensure_ascii=False) + ';')
        print(f'[Live2D] 模型清单: {models or "（空，assets/live2d/models/ 下没有可用模型）"}')

    src = _inject_between(src, '/*__L2D_CHARACTER_START__*/', '/*__L2D_CHARACTER_END__*/',
                          'const CHAR_NAME = ' + _json.dumps(spec['label'] if spec else '数字导游', ensure_ascii=False) + ';')

    preview_attribute = ' data-live2d-preview' if preview else ''
    return (f'<iframe title="实时数字人"{preview_attribute} srcdoc="{_html.escape(src, quote=True)}" '
            f'style="width:100%;height:{height}px;border:0;display:block;'
            f'border-radius:10px;overflow:hidden"></iframe>')


# 硬编码最优参数
PRESET = {
    'preprocess': 'crop',
    'still_mode': True,
    'enhancer': False,
    'batch_size': 1,
    # 渲染分辨率。2026-09-20 曾改成 512，2026-09-21 **改回 256**，两次都是实测拍板。
    #
    # **先说结论**：512 画质是真的更好，但代价是渲染时间变成语音时长的 3.84 倍，
    # 长回答下等待无法接受，用户决定换回速度。改回 256 只需改这一行 —— 分段流式
    # 渲染整条路都跟着这个值走（见 _segments_for_render）。
    #
    # **512 到底好多少**（留着备查，别再当成「没人验证过的选项」）：
    # 当时的视频显示边长是 540px —— 256x256 方视频遇上 `object-fit: contain` 会按
    # **短边**撑满盒子，256 因此被放大 2.11 倍（540/256，2026-09-27 实测复现，
    # 见 tools/_shots/probe_video_size.py）。在**同一个 540px 显示边长**下实测清晰度
    # 256=11.46、512=28.53，且经对照实验确认 512 是**真细节**而非插值
    # （4 个时间点上都赢 2.3~2.7 倍；眼睛局部看，512 的眉毛/睫毛是**有方向的真结构**，
    # 双三次造不出来，Lanczos 造出来的是振铃假锐）。见 tools/upscale_control.py。
    # 所以要分清两件事、「糊」有两个来源：
    #   (a) **显示端放大** —— 540/256=2.11 倍。2026-09-27 已把显示边长降到 360px
    #       （gen_video 的 height=，放大 1.41 倍）。纯显示端，不动渲染，代价是数字人变小。
    #   (b) **生成侧本身就比原照片差** —— 这部分显示端一点都修不了：低分辨率下的
    #       五官结构、脸部与脖子的贴图接缝，都在模型输出里。
    # ⚠️ 报告二投诉的正是「比**原照片**差了一大截」+「贴图痕迹」，指向 (b)。
    #    别把显示端这一改说成「报告里的发糊解决了」——两份报告从头到尾没提过显示尺寸
    #    （「540」「px」「显示尺寸」在原文里 0 次出现），它给的方案全在算法侧。
    #
    # **代价（决定改回的原因）**，实测：
    #   回复 5.0s 音频 → 256 用 5.4s，512 用 20.7s
    #   回复 16.8s 音频 → 256 用 15.6s，512 用 **66.0s**
    # 渲染时间正比于语音长度，而真实回答常有 16 秒以上，512 下就是一分多钟。
    # 更关键的是**边际倍率 0.86x → 3.84x**：256 下渲染比播放快，分段流式渲染成立
    # （首屏约 7 秒）；512 下渲染远慢于播放，分段会变成「播 6 秒、卡 18 秒」，
    # 只能整段渲完再交给播放器 —— 首屏优势直接归零。
    #
    # **512 的提速捷径全部试过，全部否定**（别再重复踩，都留了工具）：
    #   · fp16 autocast 只包逐帧生成段 → 3.84x 只降到 3.04x，且有可见差异
    #     （平均绝对差 3.06/255）。tools/bench_fp16.py
    #   · 逐帧循环批量化 → batch=2 慢 2.6 倍（53.5s，显存 5.54G 装得下仍更慢）、
    #     batch=4 溢出到 9.86G 慢 4 倍。这张卡对 batch>1 的 cudnn 算法选择本身就差，
    #     不是显存不够。tools/bench_batch.py
    #   · cudnn.benchmark=True → 20.3/20.4s 基线 vs 20.7/22.0s 开启后，**比噪声还差**。
    #   · channels_last → 架构上不适用：生成器的重活是 3D 卷积 + 5D 三线性
    #     grid_sample（feature_3d 是 `bs, c, d, h, w`），NHWC 只对 4D 有意义。
    #     见 tools/bench_knobs.py
    # 结论：512 的 3.84x 是这张卡上的硬成本，没有便宜的捷径。
    'size': 256,
    'pose_style': 0,
    # 表情幅度。原来没暴露，一直是 test() 的默认值 1.0，PRESET 管不到。
    # 作用点唯一：src/generate_facerender_batch.py 里 generated_3dmm[:, :64] *= exp_scale，
    # 只放大表情系数、不动姿态（64:70），对耗时和显存都没有影响。
    # >1 表情更夸张，<1 更收敛；调太大容易显得狰狞，微调即可。
    'exp_scale': 1.0,
}

MAX_CHAT_HISTORY = 20

# 回复长度上限（字符），兜底用。与 chat_handler 里 system_prompt 的要求配套：
# 提示词负责「让模型别写长」，这里只防模型偶尔超长，所以比提示词稍宽一点。
# 注意调大它 = 数字人视频变长（渲染耗时约为语音时长的 0.9 倍）。
MAX_REPLY_CHARS = 160

# 讲路线专用的回复上限。**只在 detect_routes 命中时生效**，其余各轮一律还是 160。
#
# 为什么必须放开：一条路线最多 7 站，逐站讲一句就是 240 字上下，卡在 160 会把后几站
# 直接截掉 —— 游客听到的是一条走到一半就断的路线，而且截断是按句末标点做的，
# 断得很「自然」，看不出是被截的。
#
# 2026-09-27 从 320 提到 400（用户拍板）。原因是实测发现 320 也一直在截：
# 7 站路线模型实际产出 327~404 字（它把「每站不超过 per 字」当建议听，每站写 ~50 字，
# 不是 30），按 320 截断后**保留 5/7 站，丢掉石松古寺与入不二门牌坊**，而且断在句末，
# 听起来像讲完了 —— 不报错、日志正常、游客听不出少了站。
# 试过在提示词里加显式总字数预算：**没用**，加完再测 3/3 仍然超。qwen-flash 不做字数
# 自限，所以只能抬上限。代价（用户已知并接受）：音频 +80 字 ≈ +18 秒，完整渲染再
# +17 秒，单条路线讲解从约 25 秒涨到约 60 秒。
#
# 三个数字必须互相配合，改任一个都要一起看：
#   ① recommendation.build_route_prompt 里每站的字数预算（per = 45）
#   ② 本常量 —— 截断兜底，比预算宽一点，只防模型偶尔写超
#   ③ scenic_facts.SCENIC_TAIL_GUARD 里的「路线任务」字数例外
# 少了 ③，尾闸那句「150 字以内」会按 recency 压过路线片段，模型照样只讲两站。
ROUTE_REPLY_CHARS = 400

# --- 看图讲解（游客传图）------------------------------------------------
# 只有【本轮带了新图】才走 VL 链路；纯文字提问继续走原来的文本链路（约 2 秒出语音）。
# 追问不带新图时**不复用旧图** —— VL 更慢更贵，而复用就得每轮都走多模态。
#
# ⚠️ 这里原先有一个 `VL_MODEL = 'qwen-vl-max'` 常量，已删。它是 llm_talker
# `vl_default_model` 的**第二份独立定义**，而 :856 又显式把值传进 test_vl，于是
# llm_talker 里那个属性永远不被读 —— 改一处不改另一处就是「改了没生效，还不报错」。
# 现在唯一来源是 LLM_INSTANCE.vl_default_model，调用点直接读它。
#
# 交给 VL 之前把图压到最长边这个像素数。这不是优化而是必需：DashScope SDK 每次
# 调用都要把本地图片重新上传到它的临时 OSS，4000×3000 的手机原图光首包就要多等
# 好几秒，而 VL 模型本身还按像素计费。
VL_MAX_SIDE = 1024
# 纯图片消息（游客只传图不打字）在**发给 LLM / 记日志 / 记画像**时用的占位文字。
# 不能用空串：空串会让模型直接返回空回复，日志里也会留下一条看不出所以然的记录。
# 它不进显示层 —— 聊天窗口里那条消息只渲染图片气泡，见 _history_to_chatbot。
IMG_ONLY_PLACEHOLDER = '[游客上传了一张图片]'

# --- 游客上传图片的限制与归档 -------------------------------------------
# 一次最多几张。再多没有意义：VL 只送本轮这几张，3 张已经够讲清「我在这个
# 地方看到的」，而且缩略图条一屏放得下（CSS 里每张 112px）。
MAX_UPLOAD_IMAGES = 3
# 单张字节上限。gradio 侧也配了 max_file_size，但它超限时弹的是**英文** toast
# （"File size exceeds the maximum allowed size of..."），这里再拦一道是为了
# 给中文提示，顺带拦住绕过前端直接打接口的情况。
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
# 归档副本的最长边。1280 是「后台点开看得清」与「磁盘别爆」的折中；
# 送 VL 时还会被 _prepare_image_for_vl 再压到 VL_MAX_SIDE。
UPLOAD_MAX_SIDE = 1280
# 归档目录与保留期。游客照片是隐私物，留在盘上只为「后台可查」，到期必须清掉，
# 启动时由 _prune_uploads() 扫一遍。
_UPLOAD_DIR = os.path.join(_HERE, 'data', 'uploads')
UPLOAD_KEEP_DAYS = 30
# 归档目录也要放行 —— 聊天气泡里的 <img src="/file=data/uploads/…">、后台
# 「对话日志」选中记录后看到的缩略图，走的都是 /file= 这条路由。不加这一句
# 拿到的是 403（不是 404），表现为「图全都加载不出来、但路径明明是对的」。
# __main__ 那处 launch(allowed_paths=[...]) 也要一起加上，见 _allow_dir 的注释。
_allow_dir(_UPLOAD_DIR)
# gradio 自己的上传缓存目录（%TEMP%\gradio\<内容hash>\原文件名）也要放行。
# 为什么需要：点「发送」之后 `_show_user_msg` 会**立刻**把游客消息显示出来（不等
# LLM+TTS，否则十几秒里界面像卡住了），那一刻图还没归档，气泡里的 src 只能是
# gradio 缓存里那份。不放行的话那十几秒里气泡上是两个碎图标 —— 图没坏、路径也对，
# 只是被 403 挡了，**页面上不报任何错**（2026-09-25 探针量出来的，naturalWidth=0）。
# 归档完成后 chat_handler 会把这一条换成 data/uploads 的持久副本，所以临时路径
# 只在「已发送、还在等回答」这一小段窗口里出现，历史与日志里存的始终是副本。
# 放行的代价可以忽略：server_name 默认是 127.0.0.1，只在 localhost 上监听，而同机
# 能访问这个端口的人本来就直接读得到 %TEMP%。
# ⚠️ 2026-09-27：这句话**只在默认监听地址下成立**。launch 那段的 server_name 现在
# 可以用 SADTALKER_HOST 覆盖（手机要连就得设 0.0.0.0），一旦开了，同一网段上
# 任何人都能读到这个目录 —— 详见 __main__ 里 _host 那段注释。别把这句当成
# 无条件的安全保证。
# （另注：这个目录在项目根之外，_file_url 给它的 src 会是**绝对路径**形态，
#   原因见那边的 `..` 那条注释 —— 放行和绝对形态是两件独立的事，缺一不可。）
_TEMP_GRADIO_DIR = os.path.join(tempfile.gettempdir(), 'gradio')
_allow_dir(_TEMP_GRADIO_DIR)

# --- 数字人自动配图 ------------------------------------------------------
# 回复里提到某个景点时，自动在气泡下方附该景点的官方照片。
ILLUSTRATE_REPLIES = True
# 预期能配出图的景点数（地图 ATTRACTIONS 里 img 非 null 的条数）。
# 只用于启动自检打告警：解析出来的比这个少，说明地图被改坏 / 图片文件缺失 /
# 解析格式变了 —— 这三种情况**都不会抛异常**，只是配图静默变少。
EXPECTED_SPOT_IMAGES = 15
# 去重窗口、索图豁免、取哪几个景点，2026-09-25 全部挪进 src/utils/scenic_spots.py
# 的 recent_illustrated_spots / should_skip_spot / spot_search_order —— 抽成
# 纯函数是为了让 tools/check_scenic_alignment.py 能直接下断言（这些逻辑原先
# 一行测试都没有）。这里不再保留 ILLUSTRATE_RECENT_TURNS 那个常量：它名字说
# 「最近几轮」，实现切的却是 history 的最后 4 条**消息**，两种口径差一倍以上。

# ---------------------------------------------------------------------------
# 聊天处理
# ---------------------------------------------------------------------------

_LAST_CHAT_LOG_ID = None  # 全局变量存储最近一次对话ID，用于反馈关联


def _prepare_image_for_vl(path, max_side=VL_MAX_SIDE):
    """把游客上传的图压到最长边 max_side，返回新临时文件的路径。

    失败一律**原样返回 path** —— 宁可发原图慢一点，也绝不能因为一张图压不动
    就把游客的照片丢掉。

    ⚠️ 产出的 vl_*.jpg 是**临时件**，由调用方（chat_handler）在 finally 里删掉。
    这个函数自己不删：返回值就是路径，删了调用方就没得用了。
    """
    try:
        from PIL import Image
        with Image.open(path) as im:
            im = im.convert('RGB')   # 顺带干掉 PNG 透明通道 / 调色板 / 动图首帧
            w, h = im.size
            scale = max_side / float(max(w, h))
            if scale < 1:
                im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))),
                               Image.LANCZOS)
            out = os.path.join(tempfile.gettempdir(), f'vl_{uuid.uuid4().hex}.jpg')
            im.save(out, 'JPEG', quality=85)
            return out
    except Exception as e:
        print(f'[VL] 图片预处理失败（{type(e).__name__}: {e}），改用原图')
        return path


def _archive_upload(im, day):
    """一张游客上传的图 → 存档副本路径（data/uploads/<日期>/<uuid>.jpg）。

    统一转 RGB + 长边压到 UPLOAD_MAX_SIDE：手机原图 4000×3000 直接存会把磁盘
    和后台页面一起拖垮；转成 JPEG 顺带解决了 PNG 透明通道、调色板、动图首帧
    这些格式差异（转不了就返回 None，调用方按「这张图发不了」处理）。
    """
    try:
        from PIL import Image
        im = im.convert('RGB')
        w, h = im.size
        scale = UPLOAD_MAX_SIDE / float(max(w, h))
        if scale < 1:
            im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))),
                           Image.LANCZOS)
        d = os.path.join(_UPLOAD_DIR, day)
        os.makedirs(d, exist_ok=True)
        out = os.path.join(d, uuid.uuid4().hex[:12] + '.jpg')
        im.save(out, 'JPEG', quality=85)
        return out
    except Exception as e:
        print(f'[上传] 归档失败（{type(e).__name__}: {e}）')
        return None


def _prune_uploads(keep_days=UPLOAD_KEEP_DAYS):
    """删掉 data/uploads 下超过保留期的日期目录。启动时跑一次。

    为什么要删：游客照片是隐私物，留在盘上只为「后台可查」这一件事，没有理由
    无限期留着。目录名就是日期（YYYY-MM-DD），按名字比即可，不必看文件时间。
    失败只打日志 —— 清不掉旧照片不该拦住应用启动。
    """
    cutoff = time.strftime('%Y-%m-%d', time.localtime(time.time() - keep_days * 86400))
    try:
        names = sorted(os.listdir(_UPLOAD_DIR))
    except OSError:
        return
    for name in names:
        if name >= cutoff:
            continue
        try:
            shutil.rmtree(os.path.join(_UPLOAD_DIR, name))
            print(f'[上传] 已清理超过 {keep_days} 天的游客图片: {name}')
        except OSError as e:
            print(f'[上传] 清理 {name} 失败（{type(e).__name__}: {e}）')


def _screen_uploads(paths):
    """游客传的图 → (归档后的持久副本路径列表, 给游客看的中文提示列表)。

    三道关卡，一次过完，后面所有分支都假定这批图是「读得出来、大小合适」的：
      1. 条数（MAX_UPLOAD_IMAGES）
      2. 单张字节数（MAX_UPLOAD_BYTES）—— 超限只跳过那一张，不整批拒
      3. 能不能真的打开（PIL）—— HEIC / 损坏图在这里就拦住。以前 HEIC 会在
         gradio 的 preprocess 阶段抛 UnidentifiedImageError，游客看到的是一片
         红色报错，既不知道错在哪也不知道怎么办。

    通过体检的图**归档**成 data/uploads/<日期>/ 下的副本，返回的是存档路径：
    gradio 会把上传的图按内容 hash 重编码写进 %TEMP%\\gradio\\（而本应用的
    Blocks 没传 delete_cache，gradio 不会清那个目录），一旦被系统清理，聊天里的
    图就静默消失、后台日志里的路径也悬空。历史与日志一律指向存档副本。
    """
    kept, notes = [], []
    raw = [p for p in (paths or []) if isinstance(p, str)]
    if len(raw) > MAX_UPLOAD_IMAGES:
        notes.append(f'一次最多发送 {MAX_UPLOAD_IMAGES} 张，这次先发前 {MAX_UPLOAD_IMAGES} 张')
        raw = raw[:MAX_UPLOAD_IMAGES]
    day = time.strftime('%Y-%m-%d')
    for p in raw:
        try:
            if os.path.getsize(p) > MAX_UPLOAD_BYTES:
                notes.append(f'有一张超过 {MAX_UPLOAD_BYTES // (1024 * 1024)}MB，'
                             f'没有发送（网络慢的时候传大图要等很久）')
                continue
        except OSError:
            continue
        try:
            from PIL import Image
            im = Image.open(p)
            im.load()          # 只 open 不 load 的话，损坏文件到后面才炸
        except Exception as e:
            print(f'[上传] 打不开的图 {p!r}（{type(e).__name__}: {e}）')
            notes.append('有一张图我打不开（可能是 HEIC 或文件损坏），'
                         '换一张 JPG 或 PNG 试试')
            continue
        out = _archive_upload(im, day)
        if out:
            kept.append(out)
    return kept, notes


def _pick_illustration(reply_text, user_text, history):
    """给回复挑景点配图，返回景点名列表（可能为空，最多 MAX_SPOT_IMAGES 个）。

    挑哪些景点：spot_search_order —— 回复优先，游客明确索图时游客那句优先，
    回复里的景点不够时用游客句里没被提到的补位（原来是一句 `or` 短路，
    回复里只要命中一个景点，游客问的那处就再也不看了）。

    挑完逐个过去重：最近配过的景点不再配，除非游客这次明确索图。
    """
    if not ILLUSTRATE_REPLIES:
        return []
    out = []
    for name in spot_search_order(reply_text, user_text):
        if should_skip_spot(name, history, user_text):
            print(f'[配图] {name} 最近已配过，跳过')
            continue
        if name not in out:
            out.append(name)
    if not out:
        # 以前「没配出图」是彻底静默的，运维分不清「游客没提景点」和
        # 「链路坏了」。这一行是唯一的区分依据。
        print('[配图] 未命中景点')
    return out

# 哨兵：表示「本次不改动这个输出」。目前只用于 video —— 见 _chat_out 内的说明。
_KEEP = object()


def _chat_out(chatbot_display, history, audio=None, video=_KEEP, payload=None,
              user_input=''):
    """统一构造对话链路的输出元组。

    顺序必须与 sadtalker_demo 内的 CHAT_OUTPUTS 严格一致：
        chatbot, chat_history_state, answer_audio, gen_video,
        render_payload, user_input

    2026-09-28：原来这里还有第 6 项 render_video_btn（「🎬 生成数字人视频」按钮）。
    自动渲染上线后按钮整个删掉，参数与返回值一并去掉。原来 render_btn 承担的
    「有没有 payload 可渲」这个信号现在由 render_payload 自己表达（None = 没得渲）。

    2026-09-18：原来这里还有第 7 个元素 status —— 输入框下面那行提示文字
    （「回复已就绪」「回复已就绪，可点击…」等）。按需求该行整个删除，参数一并
    去掉。原本走 status 的反馈现在各自另找出路，都不占布局：
      - 出错类：本来就已写进 chatbot_display / history，聊天窗口里看得到
      - 视频渲染中：改用按钮自己的文案（按钮已删，见上）
      - 语音识别失败、空消息提交：改走 gr.Warning 弹 toast
    注意参数是**位置**对应的，删掉这个参数后所有调用点都不能再传 status=，
    否则会撞成 TypeError（多给了一个关键字参数）。
    """
    if video is _KEEP:
        # 未显式传入 = 保持原样。**默认值不能是 None**：CHAT_OUTPUTS 的第 4 项就是
        # gen_video，默认 None 会让**每一轮新对话都把正在播放的视频清空**。
        # 今天不明显（渲染是一次性的，用户很少在渲染中途提问），但视频生成改成
        # 分段之后用户必然要在等待时提问，那一刻视频就会从播放器里消失，看起来像坏了。
        # 真要清空的地方（清空对话按钮）显式传 video=None。
        video = gr.update()
    if isinstance(history, list):
        history = [dict(m, scenic_id=scenic_sites.active_id()) for m in history]
    return (chatbot_display, history, audio, video, payload, user_input)


def _rec_icon(name):
    """推荐气泡里每条前面的图标。三类，看的是条目**类型**而不是名字长什么样。

    路线借 is_route_name 判定，不要用名称后缀（「（约 3 小时）」）去猜 —— 那个格式虽然
    冻结了，但拿它做匹配太脆，改一次格式图标就全变成景点。寺院咨询服务是官方口径的
    交通答案（公交/地铁怎么来），与景点区分开。
    """
    if is_route_name(name):
        return '🧭'
    return '☎️' if name == '寺院咨询服务' else '🏛'


@scenic_request
def chat_handler(user_message, chat_history_state, avatar_name, voice, model,
                 user_state=None, pending_images=None, visit_route=None, language=None):
    """数字人对话流水线（快速模式）：用户输入 → Qwen → TTS → 语音先出。

    视频改由 render_video_handler 按需生成，本函数不再渲染视频，
    因此前端约 2 秒即可听到语音，而不是等数十秒的视频。

    2026-09-18：末尾新增 pending_images（本轮游客上传的图片路径列表）。
    2026-09-29：末尾新增 visit_route（登录后那张「本次游览偏好」浮层选的路线 id，
    空串 = 没选）。它整段都是**取向**，不是动作 —— 见 build_visit_preference_prompt
    的注释，别把它当成「每轮都讲一遍路线」。
    ⚠️ 新参数**只能加在最后** —— inputs 是按位置对应的，插在中间会让 user_state
    落到别的槽里，拿到的成了图片列表，登录态静默失效（用户画像、日志归属全错）。
    """
    global _LAST_CHAT_LOG_ID, _RENDER_GEN
    if any(m.get('scenic_id', scenic_sites.LEGACY_ID) != scenic_sites.active_id() for m in (chat_history_state or [])):
        chat_history_state = []
        visit_route = ''
    # 空形象名一律按**默认的导游小灵**处理，与 _on_avatar_change 里那句
    # 两处都用 live2d_avatars 判断实时形象，空值回到默认人物。
    # 不这么兜的话，空值会一路走到 avatar_voices.selection(None, ...)：config(None)
    # 算出「未设置」性别 → 音色库为空 → 下面那句 `if not voice` 直接把**整轮提问**
    # 换成一句「请管理员先为这个形象配置音色库」，游客打的问题一个字都没发给模型。
    # 空值有真实路径（登录/复位那一瞬间下拉框还没被赋值），不是理论风险。
    avatar_name = live2d_avatars.canonical_name(avatar_name or _LIVE2D_CHOICE)
    # 实时形象使用 Live2D；照片形象使用口播视频。
    # live_mode 必须在这里算出来，因为下面 :479 的守卫要放实时模式过去 —— 否则游客
    # 一登录就直接提问会被「请先选择数字人形象」挡在 TTS 之前，连语音都没有。
    live_mode = live2d_avatars.is_live2d(avatar_name)
    # 将形象名转为文件路径。实时模式下不要去查文件：那个名字不是文件，查了也是 None，
    # 但显式短路能表明这是「本来就不需要照片」，而不是「照片丢了」。
    source_image = get_avatar_path(avatar_name) if avatar_name and not live_mode else None
    requested_voice = voice
    if language and not requested_voice:
        return _chat_nop(chat_history_state, '请先选择有效音色；不会自动替换您保存的声音。')
    _, voice = avatar_voices.selection(avatar_name, requested_voice)
    if requested_voice and voice != requested_voice:
        return _chat_nop(chat_history_state, '所选音色已不在当前形象的可用音色中，请重新选择；未自动替换声音。')
    if not voice:
        return _chat_nop(chat_history_state, '请管理员先为这个形象配置音色库。')
    language = language or personal_settings.voice_language(voice)
    if language not in personal_settings.LANGUAGES or personal_settings.voice_language(voice) != language:
        return _chat_nop(chat_history_state, '讲解语言与所选音色不匹配，请确认语言和音色后再提问。')
    _t_start = time.time()
    try:
        # 本轮携带的新图。过滤掉已被 Gradio 临时目录清掉的路径：传给 VL 一个不存在的
        # 文件，SDK 会抛 InvalidInput 把整轮对话打成错误气泡，而游客只是隔久了才发。
        raw_images = [p for p in (pending_images or [])
                      if isinstance(p, str) and os.path.isfile(p)]
        text_in = (user_message or '').strip()
        # 纯图片消息不算空提交。原来只判文本，游客只传一张照片会被回一句
        # 「请输入消息内容」，看起来像没反应。
        if not text_in and not raw_images:
            return _chat_nop(chat_history_state, "请输入消息内容")

        # 限条数/限大小/验能否打开，然后归档成持久副本（返回的是存档路径）。
        # 拿不到任何一张、但游客打了字时要继续走 —— 他至少该拿到一个文字回答。
        turn_images, upload_notes = _screen_uploads(raw_images)
        if turn_images or upload_notes:
            print(f'[上传] 收到 {len(raw_images)} 张，可用 {len(turn_images)} 张'
                  + (f'，提示: {upload_notes}' if upload_notes else ''))
        # 提示合并成一条 toast 弹出去，不占布局。为什么不写进气泡：这几种情况
        # （超条数 / 超大 / 打不开）都不是数字人的话，混进对话历史会污染 LLM 输入，
        # 也会被 TTS 念出来。gr.Warning 是排队执行的，这里调用对后面各条 return
        # 分支都生效。
        if upload_notes:
            gr.Warning('；'.join(upload_notes))
        if upload_notes and not turn_images and not text_in:
            # 只传了图、且一张都没过 —— 没有文字可以问，也没有图可以看。
            # 不再弹第二条 toast：上面那条已经说明了原因（超条数/超大/打不开），
            # 两句连弹反而像出了问题。这里只把这一轮干净地结束掉。
            # 不返回的话会带着 IMG_ONLY_PLACEHOLDER 去问模型「这张图是什么」，
            # 而图根本没送过去，回答必然是编的。
            return _chat_out(_history_to_chatbot(chat_history_state),
                             chat_history_state)

        # 送进 LLM / 日志 / 画像的文本。纯图片时用占位符而不是空串 —— 空串会让模型
        # 直接返回空回复，后台日志里也会留下一条看不出所以然的记录。
        # 注意它**不进显示层**：聊天窗口里那条消息只渲染图片气泡。
        turn_text = text_in or IMG_ONLY_PLACEHOLDER
        route_choice = chat_route_choice(text_in)
        visit_route = apply_chat_route_choice(text_in, visit_route)

        print(f'[CHAT] 用户消息: {turn_text[:50]}...'
              + (f'（含 {len(turn_images)} 张图）' if turn_images else ''))

        # 1. 构建消息列表 + 个性化导览推荐
        # 角色设定与回答规则。景区名 + 事实卡一起给 —— 事实卡不是可选项：
        # 万佛寺是闽侯的地方寺院，模型自带知识里几乎没有它，不喂资料就会编。
        # 素材文档的来历、以及事实卡里刻意绕开的 4 处史料矛盾，见 scenic_facts 的模块注释。
        #
        # 注意第 3 条规则（「不要编造具体数字」）与事实卡里那些数字（门票免费、
        # 07:00—19:00、素斋 28 元）表面上冲突，实际是分工：规则管「卡片之外的」，
        # 事实卡开头第一行声明「卡片内的可以直接回答」。三者要一起看，别单改一处。
        system_prompt = (f"你是{scenic_sites.active_name()}的智能导游助手。请用 2~4 句话回答游客问题，"
                         "把关键信息讲清楚，控制在 150 字以内，不要长篇大论。"
                         "涉及票价、开放时间、表演场次等可能变动的信息时，不要编造具体数字，"
                         "统一回答「具体以景区现场公告为准」。") + get_scenic_facts_prompt()

        # 1.1 长期画像埋点 —— 把这一题累加进该用户的提问历史。
        # 刻意放在 if _PERSONALIZED_MODE 外面：那个开关管的是「提示词要不要个性化」，
        # 不是「要不要记录」。关掉个性化之后用户仍然在提问，管理员仍然需要看到这些
        # 问题；而且关掉再打开，历史不该断档。别把这段挪进 if 里。
        # user_state 为 None（未登录，或服务端被绕过直接调用）时整段跳过。
        profile = None
        username = user_state.get('username', '') if isinstance(user_state, dict) else ''
        if username:
            # 画像里记的是**人读得懂的一句话**，不是 IMG_ONLY_PLACEHOLDER。
            # maybe_summarize 会把提问历史整段喂给千问生成画像摘要，让它读到
            # 「[游客上传了一张图片]」这种机器占位符，摘要里就会原样冒出这句，
            # 后台「用户画像」栏看起来很傻。日志那边仍然用 turn_text（占位符
            # 在日志里反而是对的 —— 一眼看出那条记录是纯图提问）。
            profile = record_question(
                username, text_in or '（游客上传了一张照片，想让我看看）')

        personalized_recommendations = None
        # 选过游览偏好（浮层四张卡 /「游览偏好」标签页）之后，推荐这一条线上**不再出现路线**。
        # 一次判定、两处生效，因为路线是从两个口子漏进推荐列表的：
        #   1.1 兴趣类别命中「游览路线」→ get_recommendations 给出三条路线；
        #   1.2 路线任务命中 → ensure_route_recommended 把那条顶到第一位。
        # 只堵一处不够 —— 实测选了「亲子休闲游」再问「怎么逛」，气泡里仍是三条路线，
        # 其中两条根本不是他选的，看起来就像「选择没生效」。
        # 判据用 visit_preference()（选中了某条真实路线），**不是** visit_route 非空：
        # 「暂时跳过」留空串、「清空选择」发哨兵 NO_ROUTE，两者都表示**没选路线偏好**，
        # 那时个性化导览推荐必须照常给（用户的验收测试直接钉着这一条）。
        # 只有选中一条真实路线才静音。
        _route_muted = bool(visit_preference(visit_route))
        # ★ interests 必须在 if 外面先建空表：讲稿级个性化（1.2 下半段）要读它，而那一
        #   段在 if _PERSONALIZED_MODE 块**外面**（讲路线是主功能，关掉画像不该让它失效）。
        #   不先建，关掉开关时那里会 NameError —— 正是本项目「变量只在某个分支里绑定」
        #   的老坑。见 build_script_personalization 的注释。
        interests = []
        if _PERSONALIZED_MODE:
            # 长期画像片段先拼（位置越靠后权重越高，让「本次提问」压过「长期偏好」）
            if profile:
                profile_prompt = build_profile_prompt(profile)
                if profile_prompt:
                    system_prompt += '\n' + profile_prompt
                    top = '、'.join(c for c, _ in interest_weights(profile)[:3])
                    print(f'[画像] {username} 累计 {profile["question_count"]} 题 → {top}')

            interests = detect_interests(turn_text, chat_history_state)
            # 当前意图 × 长期画像 加权融合：即时意图主导，长期偏好做底噪
            if profile:
                interests = merge_interests(interests, profile)
            if not interests and not _route_muted:
                interests = [('游览路线', 1.0)]
            if interests:
                recommendations = get_recommendations(interests, top_n=3)
                # 漏点 1/2：兴趣类别命中「游览路线」时这里会给出三条路线。必须在上面的
                # build_personalized_prompt **之前**摘 —— 那个函数会把列表原样写进提示词
                # 并让模型「主动推荐列表中的景点」，只摘气泡不摘提示词，数字人嘴里照样念路线。
                if _route_muted:
                    recommendations = strip_route_recommendations(recommendations)
                if recommendations:
                    personalized_recommendations = recommendations
                    personalized_prompt = build_personalized_prompt(interests, recommendations)
                    system_prompt += '\n' + personalized_prompt
                    top_cats = '、'.join([c for c, _ in interests[:2]])
                    print(f'[个性化] 兴趣: {top_cats} → 推荐 {len(recommendations)} 个景点')

        # 1.2 路线任务 —— 独立于个性化开关，也独立于兴趣检测。
        # 放在 if _PERSONALIZED_MODE 块**外面**：讲路线是主功能，关掉画像不该让它失效。
        # 也刻意不传 chat_history_state（detect_routes 的注释里写了理由 —— 它的产物是
        # **动作**，而 kiosk 换人时历史会串号，兴趣串了只是推荐偏一点，动作串了会答非所问）。
        route_hits = [] if route_choice is not None else detect_routes(turn_text)
        # 本次游览偏好（登录浮层／「游览偏好」标签页选的）对「泛意图」的两条作用：
        #   ① 选过某条 → 泛意图改走他选的那条（覆盖）
        #   ② 按过「清空选择」→ 泛意图直接作废（撤销）
        # 两条都只动 intent、不动 name。判据与真值表全在 resolve_route_hits 的
        # docstring 里（搬去 recommendation.py 是为了能纯函数级地验，chat_handler
        # 起不来就验不了）。这里只留调用，**别把判定再抄回来** ——
        # check_scenic_alignment 有一条守则盯着「只许存在一份」。
        route_hits = resolve_route_hits(route_hits, visit_route)
        if route_hits:
            route_prompt = build_route_prompt(route_hits)
            if route_prompt:
                # 拼在画像/个性化**之后**、尾闸**之前**：
                #  - 之后：那两段也是往尾部追加的，路线任务得比它们更靠后才有足够权重；
                #  - 之前：尾闸必须仍是最后一段（那是它存在的全部理由，见 scenic_facts）。
                # 尾闸里那条「150 字以内」的例外就是为这段写的，两处必须一起看 —— 少了它
                # 模型按 recency 只会讲前两站。
                system_prompt += '\n' + route_prompt
                # 讲稿级个性化（模块二方案 A）：路径不变，重心变。紧贴站点列表拼，
                # recency 最高；仍在本块内，所以还是尾闸之前。interests 为空
                # （_PERSONALIZED_MODE 关掉、或本轮没识别出兴趣）时返回空串，此处无副作用。
                script_prompt = build_script_personalization(interests, route_hits)
                if script_prompt:
                    system_prompt += '\n' + script_prompt
                    print(f'[讲稿个性化] 路线「{route_hits[0][0]["name"]}」→ 重心偏向 '
                          f'{interests[0][0]}（站序与长度不变）')

            # 推荐气泡补位。recommendations 为 None 时这一步照样建出只含路线的气泡：
            # 有些路线名不带任何兴趣词（如「摄影打卡路线」），detect_interests 什么都不命中，
            # 不补位就变成数字人单方面在讲路线、气泡里一个相关条目都没有。
            # 漏点 2/2：这一手专门把命中的那条路线顶进气泡，选过偏好时整手跳过。
            if not _route_muted:
                personalized_recommendations = ensure_route_recommended(
                    personalized_recommendations, route_hits, top_n=3)
            route0, strength0 = route_hits[0]
            print(f'[路线] 命中 {route0["name"]}（{strength0}）→ '
                  f'{len(route0["stops"])} 站，回复上限放宽到 {ROUTE_REPLY_CHARS} 字')

        # 1.3 本次游览偏好 —— 也是**取向**不是动作，所以独立于上面那个 if：
        # 没命中路线时它照样要生效（游客选了亲子出行之后问「先看什么」，
        # detect_routes 可能什么都不命中，取向仍要起作用）。
        # 拼在所有片段之后、尾闸之前：与画像/个性化/路线任务同一套位置规矩。
        visit_prompt = build_visit_preference_prompt(visit_route)
        if visit_prompt:
            system_prompt += '\n' + visit_prompt
            _p = visit_preference(visit_route)
            print(f'[游览偏好] 本次取向：{_p["title"]} → {_p["route_id"]}')

        if _route_muted:
            system_prompt += '\n游客已经选定路线，不要主动推荐其它路线或附加路线推荐；围绕当前问题和已选路线回答。'

        # ★ 硬约束必须压在这里，也就是**所有**片段都拼完之后。
        # 上面那个 if 块会把长期画像和个性化推荐追加到 system_prompt 的**尾部**，
        # 而画像的 summary 是当年千问生成的自由文本，可能仍写着旧景区名。
        # 按 recency，模型最后读到的内容影响力最大 —— 只把事实卡接在规则后面
        # 挡不住这个。详见 scenic_facts.SCENIC_TAIL_GUARD 的注释。
        system_prompt += '\n' + get_scenic_tail_guard()
        if _route_muted:
            system_prompt += '\n已选路线是会话状态，不是推荐请求。问候只回应问候，问景点只讲该景点；不要追加路线名称、站点串或路线推荐。只有本轮明确询问路线走法或比较路线时才讲路线。'
        if route_choice is not None:
            system_prompt += '\n本轮是设置或取消路线选择：简短确认已生效即可，不逐站介绍、不附加任何推荐。'


        system_prompt += '\n' + personal_settings.LANGUAGE_PROMPTS[language]
        system_prompt += FOLLOWUP_PROMPT
        messages = [{'role': 'system', 'content': system_prompt}]
        # 历史条目只取 role/content，**images 一律丢掉**：图片是给聊天界面看的，
        # 不是给模型看的。追问不复用旧图（已确认），所以图片只在下面走 VL 那一条支线。
        # 另外 llm_talker._plain 也会再削一次，那是兜底，不是这里可以不筛的理由。
        messages.extend({'role': m.get('role'), 'content': m.get('content', '')}
                        for m in chat_history_state
                        if not (_route_muted and m.get('role') == 'assistant'
                                and (m.get('kind') == 'recommendations'
                                     or m.get('content', '').startswith('🎯 为您推荐：'))))
        messages.append({'role': 'user', 'content': turn_text})

        if len(messages) > MAX_CHAT_HISTORY + 1:
            messages = [messages[0]] + messages[-(MAX_CHAT_HISTORY):]

        # 2. LLM（知识库 RAG 已移除，由模型自带知识回答）
        # 本轮带了新图 → 走多模态（型号见 LLM_INSTANCE.vl_default_model）；
        # 否则原样走文本链路（默认 LLM_INSTANCE.default_model）。
        # used_model 要记进日志：VL 可能因 403 落到备选模型名上，不记的话后台会把
        # 多模态调用统计成文本模型。
        used_model = model
        # 降级留痕：只要有一步从「看图回答」掉回「按文字回答」，状态就记 partial、
        # 并在气泡里说一句。以前这条是**静默**的 —— 游客以为图被看了，其实没有。
        log_status = 'ok'
        vl_note = ''
        prepared = []
        try:
            if turn_images:
                prepared = [_prepare_image_for_vl(p) for p in turn_images]
                qwen_response, used_model = LLM_INSTANCE.test_vl(
                    messages=messages, image_paths=prepared,
                    model=LLM_INSTANCE.vl_default_model, max_tokens=700)
            else:
                qwen_response = LLM_INSTANCE.test(messages=messages, model=model, max_tokens=700)
        except Exception as e:
            import traceback; traceback.print_exc()
            # 看图失败时降级：只要游客还打了字，就退回纯文本链路，至少让他拿到回答。
            # 纯图片消息无路可退（没有文字可问），只能按错误路径走。
            # ⚠️ 网络类失败**也走这条降级**：LLMNetworkError 同时盖住「连不上」和「超时」，
            #    而 VL 的超时（llm_talker.REQUEST_TIMEOUT_VL = 45s）不代表文本链路也会超时，
            #    白白丢掉一次能答上的机会不值得。真答不上，下面那句网话会兜住。
            if turn_images and text_in:
                print(f'[CHAT] VL 调用失败，降级为纯文本链路: {e}')
                try:
                    qwen_response = LLM_INSTANCE.test(messages=messages, model=model, max_tokens=700)
                    used_model = model
                    log_status = 'partial'
                    vl_note = '图片这次没看懂，已按你打的字回答'
                except Exception as e2:
                    if _is_net(e2):
                        return _chat_err(chat_history_state, turn_text, _NET_ERR_MSG,
                                         username=username, detail=f'网络失败: {e2}',
                                         prefix=False)
                    return _chat_err(chat_history_state, turn_text,
                                     f"LLM 调用失败: {e2}", username=username)
            # 到这里说明没有可退的文字链路。网络类先判：网络断了还说「这张图我没看清」
            # 是误导 —— 图没问题，是网断了。
            if _is_net(e):
                return _chat_err(chat_history_state, turn_text, _NET_ERR_MSG,
                                 username=username, detail=f'网络失败: {e}', prefix=False)
            if turn_images:
                # 纯图 + VL 失败。这里**不要**把原始错误串给游客：llm_talker 拼的是
                # 「所有 VL 模型名均调用失败: …」，游客既看不懂也帮不上忙。日志留细节。
                return _chat_err(chat_history_state, turn_text,
                                 '这张图我没看清，换个角度再拍一张，或者直接打字问我',
                                 username=username, detail=f'VL 调用失败: {e}')
            return _chat_err(chat_history_state, turn_text,
                             f"LLM 调用失败: {e}", username=username)
        finally:
            # 删掉本轮自己生成的 vl_*.jpg —— 这个函数自 2026-09-18 上线起就没删过，
            # 每传一张图就在临时目录里永久留一份。⚠️ 只认准「临时目录里 vl_ 开头」
            # 这个特征：_prepare_image_for_vl 失败时返回的是原图路径，而现在的原图
            # 是刚归档好的游客照片（在 data/uploads 下），误删就再也找不回来了。
            _tmp = tempfile.gettempdir()
            for _p in prepared:
                try:
                    if os.path.dirname(_p) == _tmp and os.path.basename(_p).startswith('vl_'):
                        os.remove(_p)
                except OSError:
                    pass

        qwen_response, followup = split_reply(qwen_response, text_in, chat_history_state)
        if not qwen_response:
            return _chat_err(chat_history_state, turn_text, '这次回复未能生成，请重试。', username=username, prefix=False)

        # 截断过长回复：按整句累加，累计到上限为止。
        # 只在句末标点上截断，不会把一句话砍成半句，读出来和听起来都是完整的。
        # 上限不是固定的：命中路线时放宽到 ROUTE_REPLY_CHARS —— 7 站按 160 字会被腰斩，
        # 而且是断在句末标点上，看起来自然得像讲完了，看不出是被截的。
        cap = max(ROUTE_REPLY_CHARS, 60 + 45 * len(route_hits[0][0]['stops'])) if route_hits else MAX_REPLY_CHARS
        if len(qwen_response) > cap:
            kept, buf = '', ''
            for ch in qwen_response:
                buf += ch
                if ch in '。！？；':
                    if len(kept) + len(buf) > cap:
                        break
                    kept += buf
                    buf = ''
            else:
                # 循环走完都没超限：把结尾这段没有句末标点的尾巴也带上
                if len(kept) + len(buf) <= cap:
                    kept += buf
            # kept 为空 = 第一句本身就超长，退化成硬截断
            qwen_response = (kept or qwen_response[:cap]).strip()
            print(f'[CHAT] LLM 回复截断至 {len(qwen_response)} 字符（上限 {cap}）')
        else:
            print(f'[CHAT] LLM 回复 {len(qwen_response)} 字符')

        # 3. 更新历史（含个性化推荐）
        # 注意：用户消息已由 _show_user_msg 提前加入历史，此处不再重复添加
        new_history = list(chat_history_state)
        # 把历史里那条游客消息的图换成**归档副本**：_show_user_msg 写进去的是
        # gradio 临时目录里的路径（%TEMP%\gradio\…，本应用从不清理它，但系统会），
        # 换成 data/uploads 下的副本之后，这一屏对话在本进程生命周期内不会再
        # 变成破图。顺手把缩略图条一并改成归档路径。
        if turn_images and new_history and new_history[-1].get('role') == 'user':
            entry = dict(new_history[-1])     # 浅拷贝：chat_history_state 里的那份不动
            entry['images'] = turn_images
            entry['html'] = _upload_strip_html(turn_images)
            new_history[-1] = entry
        assistant_msg = {'role': 'assistant', 'content': qwen_response, 'followup_questions': followup}
        # 数字人自动配图：回复（或游客那句）提到某个景点时，附该景点的官方照片。
        # ⚠️ 配图放在**截断之后**（上面那一段），顺序不能调换：这样命中的景点名
        # 一定出现在截断后的正文里，标题和正文不会自相矛盾。反过来先配图再截断，
        # 会出现「配了图、但正文里那句话被截掉了」。
        # spot 存一份给去重（scenic_spots.should_skip_spot 按「最近几条带图的回复」
        # 计窗口），多张时存第一个 —— 去重只需要一个代表。
        spots = _pick_illustration(qwen_response, text_in, new_history)
        if spots:
            assistant_msg['spot'] = spots[0]
            assistant_msg['images'] = [p for p in (image_for(n) for n in spots) if p]
            print(f"[配图] {len(assistant_msg['images'])} 张：{'、'.join(spots)}")
        # 降级提示（「图片这次没看懂，已按你打的字回答」）走 html 而**不进 content**：
        # 它是一句给游客看的界面说明，不是数字人说的话 —— 混进 content 会被 TTS
        # 念出来（数字人自己说「图片没看懂」很奇怪），也会被下一轮的模型当成
        # 自己的历史发言。理由同 _illustration_html 的注释。
        html_parts = []
        if spots:
            html_parts.append(_illustration_html(spots))
        if vl_note:
            html_parts.append(f'<p class="vl-note">提示：{vl_note}</p>')
        if html_parts:
            assistant_msg['html'] = ''.join(p for p in html_parts if p)
        new_history.append(assistant_msg)
        # 个性化推荐景点
        if personalized_recommendations and route_choice is None:
            rec_lines = '\n'.join([f"- {_rec_icon(r['name'])} {r['name']}：{r['reason']}"
                                   for r in personalized_recommendations])
            new_history.append({'role': 'assistant', 'kind': 'recommendations', 'content': f'🎯 为您推荐：\n{rec_lines}'})
        chatbot_display = _history_to_chatbot(new_history)

        # 记录对话日志（用于反馈关联）
        # user_message 传 turn_text 而不是原文本：纯图片消息在这里会是占位符，
        # 后台「对话日志」才看得出来那条记录是「游客传了张图」而不是空白。
        # llm_ms 是「从收到这一问、到拿到文字」的那一段（含图片筛选、画像更新、
        # 路线/兴趣判定与 LLM/VL 调用），_t_start 在 try 开头，口径见 data_store.log_chat。
        # tts_ms 与 render_ms **此刻还没有**（TTS 在下面、渲染在另一个 handler 里），
        # 它们由后面的 update_chat_log 回填 —— 这正是那个函数存在的唯一理由。
        _LAST_CHAT_LOG_ID = log_chat(
            user_message=turn_text, assistant_reply=qwen_response,
            model=used_model, voice=voice, status=log_status,
            llm_ms=int((time.time() - _t_start) * 1000),
            username=username,
            # 传本轮**归档后**的图片路径（data/uploads 下的持久副本，不是 %TEMP%
            # 里那份）：后台「对话日志」要靠它把图显示出来，%TEMP% 会被清掉。
            images=turn_images,
            spot=assistant_msg.get('spot', ''),
            user_id=(user_state or {}).get('id', ''), scenic_name=scenic_sites.active_name(),
        )

        # 每积累 SUMMARY_EVERY 题，调一次千问把提问历史总结成一句画像描述。
        # 同步调用，最坏多花 1~2 秒 —— 十次才一次，相比本就要 2 秒的 TTS 和
        # 十几秒的视频渲染可以忽略；换来的是不必引入后台线程（那会让两个线程
        # 同时写 json，而落盘本身不是原子的）。
        # 内部吞掉所有异常，总结失败绝不影响对话，summary 保留上一次的旧值。
        if username:
            maybe_summarize(username, LLM_INSTANCE)

        # 只有「精细模式（照片形象）却没拿到照片」才拦。实时模式本来就没有照片，
        # 要放它过去做 TTS —— 否则默认的导游小灵一提问就被挡住。
        if source_image is None and not live_mode:
            return _chat_out(chatbot_display, new_history)

        # 4. TTS —— 只朗读 LLM 答案
        # 切勿把检索原文塞进 TTS：那会让音频长度增加数倍，而视频逐帧渲染、
        # 耗时与音频时长线性相关；同时数字人还会念出带 '---' 的资料卡而非口语讲解。
        t0 = time.time()
        temp_audio = os.path.join(tempfile.gettempdir(), f"sadtalker_chat_{uuid.uuid4().hex}.wav")
        tts_text = qwen_response
        try:
            audio_path = TTS_INSTANCE.test(tts_text, voice=voice, output_file=temp_audio)
            print(f'[计时] TTS: {time.time()-t0:.1f}s ({len(tts_text)} 字)')
            # 回填语音耗时。日志是在 **TTS 之前**写的（那条路径上有几个提前 return，
            # 把 log_chat 挪到 TTS 之后会让它们漏记），所以这里补写一次。
            # 找不到 id 就算了（比如应用重启过），统计少一条不影响本轮对话。
            update_chat_log(_LAST_CHAT_LOG_ID,
                            tts_ms=int((time.time() - t0) * 1000))
        except Exception as e:
            update_chat_log(_LAST_CHAT_LOG_ID, status='tts_error', error=str(e)[:200])
            chatbot_display.append({'role': 'assistant', 'content': f"语音生成失败: {e}"})
            return _chat_out(chatbot_display, new_history)

        # 5. 语音就绪。照片形象下**不在这里下发音频** —— 见下面 _RENDER_GEN 那段。
        # payload 照常带上 image（实时模式下是 None）：前端 Live2D 只要 audio，
        # 而 payload 还要传给 render_video_handler 判空。
        # 'key' 是本轮回答的唯一标识：render_video_handler 用它挡住「同一条回答渲两次」，
        # 分段渲染时也用它做代次校验。
        # log_id 也塞进 payload：渲染结束时要回填 render_ms/total_ms，而渲染是
        # **异步**发生的（链上下一环），那时 _LAST_CHAT_LOG_ID 可能已经被下一轮
        # 对话覆盖了（游客在等画面时又问了别的），所以必须随 payload 走。
        payload = {'audio': audio_path, 'image': source_image, 'text': qwen_response,
                   'key': uuid.uuid4().hex[:8], 'log_id': _LAST_CHAT_LOG_ID}

        # 代次号 +1：「游客开了新的一轮」= 上一轮的视频没必要再渲下去了。
        # 渲染是**分段流式**的（一段一段 yield），每段开头都会拿自己的代次跟这个
        # 全局号比一次，不等就退场。不停在这里加一刀的话，kiosk 场景下「上一位的
        # 长视频占着 GPU，下一位已经问完了在新一轮排队等」—— demo.queue 是串行的，
        # 排队中的渲染打断不了正在跑的那次（那是线程 + 生成器，不是可取消任务）。
        # 只有靠这个全局号让运行中的那次自己在段边界上退出。
        _RENDER_GEN += 1

        if live_mode:
            # 实时模式（Live2D）没有真人形象可渲，视频这条路整条不走：
            # 音频此刻就下发，链上的 render_video_handler 会看见 image=None 而静默跳过。
            print(f'[CHAT] 语音就绪（实时模式，无需生成视频）')
            return _chat_out(chatbot_display, new_history, audio=audio_path,
                             payload=payload)

        # Keep the answer private to this session until its complete video exists.
        payload.update(display=chatbot_display, history=new_history)
        print('[CHAT] 文字与语音已就绪，等待完整视频后一起展示')
        return _chat_out(gr.update(), chat_history_state, video=None, payload=payload)

    except gr.Error:
        raise
    except Exception as e:
        import traceback; traceback.print_exc()
        raise gr.Error(f"对话处理失败: {str(e)}")


# 最近一次已成功渲染的 payload 键，用于挡住「重复点击生成按钮」。见 render_video_handler。
_LAST_RENDER_KEY = None

# 渲染代次：每开始一轮分段渲染就 +1。上一轮那个还在跑的生成器在段与段之间比对这个
# 号，发现变了就静默退场 —— 游客已经换了问题，旧回答的视频没必要再往下渲。
_RENDER_GEN = 0

# GPU 串行闸。分段之后一个渲染请求会跨越多段、活几十秒，而游客完全可能在中途
# 追问并再点一次生成；没有这把锁，两个 test() 会同时压到显存上。
_RENDER_LOCK = threading.Lock()

# 分段参数（秒）。见 _split_audio_for_segments。
SEG_TARGET = 6.0     # 目标段长 —— 它直接决定「首屏要等多久」
SEG_MIN = 3.0        # 比这还短的段不值得单独渲（每段有约 0.4 秒固定开销）
SEG_MAX = 10.0       # 单段上限，兜住一口气说十几秒不停顿的情况
SEG_MAX_COUNT = 14   # 段数上限，防止长回答把固定开销累加成可观数字


def _split_audio_for_segments(audio_path, work_dir):
    """把整段驱动音频按**静音处**切成若干段，供分段渲染使用。

    返回 [(wav 路径, 秒数), ...]。切不动、或本来就不长，就返回单段 ——
    短回答的行为与分段之前**完全一致**。

    为什么按静音切、而不是按文本的句子切：TTS 把整段音频**一次**合出来了，
    句子边界在音频里就是那几处停顿。按字数比例硬切是不行的 —— 语速并不均匀，
    算出来的切点会落到字中间，听起来就是一句话被拦腰砍断。这里用 pydub 的
    静音检测找出所有停顿，再在停顿处贪心攒够 SEG_TARGET 秒。

    兜底：某一"口气"本身长过 SEG_MAX（连着十几秒没停顿），就在 SEG_MAX 处
    硬切一刀。那一刀确实落在字中间，但总比首屏要干等半分钟强。
    """
    def _whole(reason):
        print(f'[分段] {reason}，按单段渲染')
        return [(audio_path, 0.0)]

    try:
        from pydub import AudioSegment
        from pydub.silence import detect_nonsilent
    except Exception as e:
        return _whole(f'pydub 不可用（{e}）')

    try:
        seg = AudioSegment.from_file(audio_path)
    except Exception as e:
        return _whole(f'读不出音频（{e}）')

    total_ms = len(seg)
    if total_ms <= SEG_MAX * 1000:
        return _whole(f'整段只有 {total_ms/1000:.1f}s，不用切')

    try:
        # 阈值取整段的平均电平往下 16dB，而不是写死一个绝对值：不同 TTS、不同
        # 音色的输出电平差很多，写死会在音量偏小的音频上把每个字都判成静音。
        thresh = seg.dBFS - 16
        if thresh == float('-inf') or thresh != thresh:   # 全静音 / NaN
            return _whole('整段没有可用的电平信息')
        spans = detect_nonsilent(seg, min_silence_len=250, silence_thresh=thresh)
    except Exception as e:
        return _whole(f'静音检测失败（{e}）')

    if not spans:
        return _whole('没检测到有声区间')

    # 先只求**切点**（毫秒），再按切点把整段音频首尾相接地分开。
    cur_start, cur_end = spans[0]
    cuts = []
    for s, e in spans[1:]:
        # 手里这段够长了，就在它后面那个停顿处收口
        if e - cur_start >= SEG_TARGET * 1000 and cur_end - cur_start >= SEG_MIN * 1000:
            # 刀口落在停顿的**正中间**：给上一段留半口气收尾、给下一段留半口气起头。
            # 不能直接切在 cur_end 上 —— 那样句间停顿整段被丢掉，合成起来总时长
            # 会短掉一截，而且数字人念起句子来会变得急促、句与句之间没有呼吸。
            cuts.append((cur_end + s) // 2)
            cur_start, cur_end = s, e
        else:
            cur_end = e

    bounds = [0] + cuts + [total_ms]
    chunks = [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1)]

    # 兜底：还有超过 SEG_MAX 的段就等分硬切。两种来源 ——
    #   1. 一口气说了十几秒不停顿，上面根本没找到可用的切点
    #   2. 第一句本身就超长（开场白常见的「欢迎来到灵山胜境，这里……」）
    # 这一刀确实落在字中间。但首屏等待正比于**第一段**的长度，不切就是干等十几秒，
    # 两害相权取其轻。
    max_ms = int(SEG_MAX * 1000)
    split_again = []
    for s, e in chunks:
        n = -(-(e - s) // max_ms)          # 向上取整
        if n <= 1:
            split_again.append((s, e))
            continue
        step = (e - s) / n
        for k in range(n):
            split_again.append((int(s + k * step), int(s + (k + 1) * step)))
    chunks = split_again

    # 尾巴太短就并回上一段：一段 0.8 秒的碎片，本身要花 0.4 秒固定开销去渲。
    if len(chunks) >= 2 and chunks[-1][1] - chunks[-1][0] < SEG_MIN * 1000:
        last_s, last_e = chunks.pop()
        prev_s, _ = chunks[-1]
        chunks[-1] = (prev_s, last_e)

    # 段数超上限就把相邻两段两两合并，直到降下来。宁可每段长一点，也不要为了
    # 首屏快而让总的固定开销失控（每段约 0.4s，20 段就是白扔 8 秒）。
    while len(chunks) > SEG_MAX_COUNT:
        merged = []
        for i in range(0, len(chunks) - 1, 2):
            merged.append((chunks[i][0], chunks[i + 1][1]))
        if len(chunks) % 2:
            merged.append(chunks[-1])
        chunks = merged

    out = []
    for i, (s, e) in enumerate(chunks):
        piece = seg[s:e]
        p = os.path.join(work_dir, f'seg_{i:03d}.wav')
        # 与 SadTalker 期望的驱动音频对齐：16kHz 单声道 wav
        piece.set_frame_rate(16000).set_channels(1).export(p, format='wav')
        out.append((p, len(piece) / 1000.0))

    if len(out) <= 1:
        return _whole('切完只剩一段')
    print(f'[分段] {total_ms/1000:.1f}s 切成 {len(out)} 段：'
          + '、'.join(f'{d:.1f}s' for _, d in out))
    return out


def _strip_hash(video_path):
    """去掉输出文件名里的 `#`，返回可以交给 gr.Video 的路径。

    SadTalker 的输出文件名形如 `<形象>##<音频>.mp4`。文件名里的 `#` 会让 gradio 的
    Video 组件把扩展名解析成空串 —— gradio.utils.get_extension_from_file_path_or_url
    内部走 urllib.parse.urlparse，`#` 被当成 URL 的 fragment 分隔符，`.mp4` 被切掉。
    于是组件以为这个 mp4 没有扩展名、需要转码，就去执行
    `ffmpeg -i 同一个文件 同一个文件`；ffmpeg 拒绝原地覆盖，抛 FFRuntimeError，
    页面上就显示「生成错误」—— 其实视频早已生成好，只是没能交到播放器手里。
    """
    if '#' not in os.path.basename(video_path):
        return video_path
    safe_path = os.path.join(os.path.dirname(video_path),
                             os.path.basename(video_path).replace('#', ''))
    shutil.copy2(video_path, safe_path)
    return safe_path


def _segments_for_render(audio_path, work_dir):
    """All image-driven replies are rendered as one complete clip, at every resolution."""
    return [(audio_path, len(AudioSegment.from_file(audio_path)) / 1000.0)]


def render_video_handler(payload):
    """Render the complete audio once; MP4 is the sole audio/video playback source."""
    global _LAST_RENDER_KEY
    if not payload or not payload.get('audio') or not payload.get('image'):
        yield gr.update(), gr.update()
        return
    audio_path, source_image = payload['audio'], payload['image']
    if not os.path.isfile(source_image) or SADTALKER_INSTANCE is None:
        gr.Warning('数字人暂时无法生成视频，请检查形象图片和模型；本轮回答已保留在对话框。')
        yield gr.update(value=None), gr.update(value=None)
        return
    job_key = payload.get('key')
    work_dir = tempfile.mkdtemp(prefix='sadtalker_full_')
    image_copy = os.path.join(work_dir, 'portrait' + os.path.splitext(source_image)[1])
    audio_copy = os.path.join(work_dir, 'answer.wav')
    try:
        with _RENDER_LOCK:
            if job_key and job_key == _LAST_RENDER_KEY:
                yield gr.update(), gr.update()
                return
            shutil.copy2(source_image, image_copy)
            shutil.copy2(audio_path, audio_copy)
            started = time.monotonic()
            video_path = SADTALKER_INSTANCE.test(
                source_image=image_copy, driven_audio=audio_copy,
                preprocess=PRESET['preprocess'], still_mode=PRESET['still_mode'],
                use_enhancer=PRESET['enhancer'], batch_size=PRESET['batch_size'],
                size=PRESET['size'], pose_style=PRESET['pose_style'],
                exp_scale=PRESET['exp_scale'], result_dir='./results/')
            video_path = _strip_hash(video_path)
            if not os.path.isfile(video_path):
                raise RuntimeError('没有生成完整视频文件')
            render_ms = int((time.monotonic() - started) * 1000)
            backfill_render_ms(payload.get('log_id'), render_ms)
            _LAST_RENDER_KEY = job_key
        print(f'[RENDER] 完整视频就绪，渲染耗时 {render_ms / 1000:.1f}s；使用视频内音轨')
        yield gr.update(value=video_path, autoplay=True), gr.update(value=None, autoplay=False)
    except Exception:
        import traceback
        traceback.print_exc()
        gr.Warning('数字人视频生成失败，请重试；本轮文字回答已保留。')
        yield gr.update(value=None), gr.update(value=None)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def complete_video_reply(payload):
    """Publish the pending answer in the same update as the ready full video."""
    for video, audio in render_video_handler(payload):
        if payload and 'display' in payload:
            yield video, audio, payload['display'], payload['history']
        else:
            yield video, audio, gr.update(), gr.update()


def _chat_nop(history_state, msg):
    # 提示改走 toast：输入框下面那行文字已删除，见 _chat_out 的注释
    gr.Warning(msg)
    return _chat_out(_history_to_chatbot(history_state), history_state)


# 网络类失败（连不上 / 超时）在气泡里只说这一句。
# llm_talker.LLMNetworkError 自带的文案是「…请检查网络；如开启了 FlClash 等全局代理，
# 请改用规则模式，并让 dashscope.aliyuncs.com 走直连后重试」—— 那是写给开发者的排查步骤，
# 甩给游客既看不懂也帮不上忙。详细原因不丢，仍然进日志（见 _chat_err 的 detail）。
_NET_ERR_MSG = '暂时无法连接 AI 服务，请检查网络连接！'


def _is_net(e):
    """是不是「网络不通/超时」这一类。

    只有这一类能精确识别：llm_talker._call_with_network_retry 重试一次后抛
    LLMNetworkError，而 _try_call 对它是**显式重抛**（网络故障不会白费力气去切模型）。
    其余失败（key 无效、限流、返回空）会走完整条模型降级链，最后抛普通 RuntimeError。
    """
    return isinstance(e, LLMNetworkError)


def _chat_err(history_state, user_msg, err_msg, username='', detail='', prefix=True):
    """LLM/TTS 出错时：保存用户消息到历史，展示错误，不丢失上下文。

    detail 是给**日志**用的原始错误串。气泡里说的和日志里记的分开，是因为
    看图失败那条路上，原始错误是「所有 VL 模型名均调用失败: …」这种内部信息，
    砸给游客既看不懂又没必要；换成人话之后细节不能一起丢，就存在 detail 里。

    prefix=False 时气泡原文照出、不加 `[错误] `。目前只给网络类用：用户明确要求
    那句话就长「暂时无法连接 AI 服务，请检查网络连接！」，多一个前缀就不是原话了。
    日志侧不受影响（status='error' + detail 照旧），后台照样查得到原因。
    """
    global _LAST_CHAT_LOG_ID
    # ⚠️ 耗时三个字段必须显式传 **None**，不能用默认的 0。
    # get_chat_stats 的 _avg() 只统计「值是个数字」的记录，0 正是个数字 ——
    # 传 0 会把这条「连一次成功的 LLM 调用都没有」的记录算进均值里，把响应时间
    # 拽低，得到一个谁也不信的漂亮数字。（老代码这里写的就是 duration_ms=0，
    # 是同一个坑，只是那时没人拿这个字段算过平均。）
    _LAST_CHAT_LOG_ID = log_chat(
        user_message=user_msg.strip(), assistant_reply=err_msg,
        status='error', error=(detail or err_msg),
        llm_ms=None, tts_ms=None,
        username=username,
    )
    new_history = list(history_state)
    # 用户消息已由 _show_user_msg 提前加入，此处不再重复
    new_history.append({'role': 'assistant',
                        'content': f"[错误] {err_msg}" if prefix else err_msg})
    return _chat_out(_history_to_chatbot(new_history), new_history)


def _display_image_paths(paths):
    """过滤成「真实存在的本地文件」的路径列表。

    游客上传的图活在 %TEMP%\\gradio 下，会被 Gradio 清理掉；历史里留着旧路径的话，
    重绘聊天窗口时会渲染成一张 404 破图。过滤之后最坏也只是「少显示一张图」。
    景点图在 assets/spots 下，不会消失。

    2026-09-25 起游客上传的图会**另存一份到 data/uploads/**（见 _archive_upload），
    历史里存的是那份持久副本，所以这条过滤现在基本只会为「管理员手工删过文件」
    和「超过保留期被清理」两种情况兜底。
    """
    out = []
    for p in (paths or []):
        if isinstance(p, str) and os.path.isfile(p):
            out.append(p)
        else:
            print(f'[配图] 跳过不存在的图片: {p!r}')
    return out


def _file_url(path):
    """本地路径 → Gradio 的 file= URL（聊天气泡里 <img src> 用）。

    ⚠️ **不能带开头的斜杠。** 这一点踩过坑，别再改回去：
    gradio 4.44 的前端会把聊天气泡里的 `src="/file=` 重写成
    `<root>` + `file=`，而本应用的 root 是 `http://127.0.0.1:7861`
    ——**结尾没有斜杠**（`/config` 里实测）。两者一拼就得到
        http://127.0.0.1:7861file=assets/spots/tianwang_dian.jpg
    斜杠被吃掉了，图片 404、naturalWidth 恒为 0：DOM 里 <img> 在、
    CSS 也对、页面上就是一块空白，**不会有任何报错**。

    写成 `file=...`（不带斜杠）就绕开了那条重写规则 —— 它匹配的是 `/file=`。
    浏览器把不带斜杠的路径按**文档所在目录**解析，而本应用就挂在 `/` 上，
    于是解析结果和 `/file=...` 完全相同（探针实测两种写法都取到 1706×1279）。
    附带好处：kiosk 换个主机名/端口访问也不用改。
    代价：如果把应用挂到子路径（root_path）下，这条要跟着改。

    ⚠️ **`..` 开头的相对路径不能用。** 这是 2026-09-25 抓到的第三个坑，
    比前两个更隐蔽：浏览器在发请求**之前**先把相对路径规范化掉，而基准是
    `http://127.0.0.1:7861/`（路径就是 `/`），`..` 上不去，直接被吃掉：
        file=../../AppData/Local/Temp/gradio/<hash>/visitor_0.png
        → http://127.0.0.1:7861/AppData/Local/Temp/gradio/<hash>/visitor_0.png
    `file=` 这个前缀是第一段路径，会连着一起被 `..` 消掉。curl 用 --path-as-is
    打原样字符串是 **200**（服务端毫无问题），浏览器打出去的是 **404** ——
    探针里 new Image() 实测：绝对形态 natural=500×380，这种形态 natural=0×0。
    所以**出了工作目录的路径一律改成绝对路径**，形状 `file=C:/Users/…/x.png`
    服务端认（同样是 200），浏览器也不把它当 scheme（`file=C:` 里有 `=`，
    不满足 scheme 的字符集）。上面那条实测就是拿绝对形态量出来的。

    /file= 的路径按【当前工作目录】解析、allowed_paths 按 __file__ 解析 ——
    与地图里 /file=assets/scenic_map.jpg 同一套约定，见 _allow_dir()。
    项目根以外的路径（实际只有 gradio 那份上传缓存）走绝对形态，因此
    `../..` 这个形状不再出现在任何 src 里；cwd 不是项目根时地图仍会坏，
    启动时 _build_scenic_map_html 会先喊一声。
    """
    rel = os.path.relpath(path, os.getcwd())
    if rel.startswith('..'):       # 出了工作目录：相对形态会被浏览器规范化没
        rel = os.path.abspath(path)
    return 'file=' + rel.replace(os.sep, '/')


def _strip_html(items):
    """[(图片路径, alt)] → 一条缩略图条的 HTML。

    **一条消息里的 N 张图合成一条显示气泡**：每张图各占一条气泡的话，
    3 张 190px 的图加上正文就能把 620px 的聊天窗口顶跑一屏，游客得往上翻
    才看得到数字人说了什么。缩略图条的 CSS 总高固定在约 112px，不随张数增长。

    ⚠️ 两个必须遵守的形状约束（都是实测出来的）：
      · **整段一行写完，中间不能有空行** —— marked 用空行终止 HTML block，
        空行之后的 <img> 会被当成普通段落，图与图之间多出一段缝。
      · **所有路径都必须包在 src="…" 引号内** —— chatbot.py 会把 content 按
        空格切词、逐个词试 is_file()，裸路径 token 会凭空多渲染出一条图片消息。
    """
    imgs = [f'<img src="{_file_url(p)}" alt="{alt}">'
            for p, alt in items if p and os.path.isfile(p)]
    return '<div class="spot-strip">' + ''.join(imgs) + '</div>' if imgs else ''


def _gallery_paths(value):
    """gr.Gallery 的值 → 本地文件路径列表。

    Gallery 的 preprocess 返回的是 **[(路径, caption)] 列表**（`type="filepath"`
    是默认值），不是单个字符串。这段归一化就是「控件换成 Gallery」与「服务端按
    多图处理」之间的咬合点，**两件事必须同一批上线**：漏了它，`isinstance(x, str)`
    判假 → images 为空 → 消息照常发出、图全丢、无任何报错。

    同时兼容老的单张形状（str / None），这样别处手工调用不会炸。
    """
    if isinstance(value, str):
        return [value] if value else []
    out = []
    for item in (value or []):
        if isinstance(item, (tuple, list)) and item:
            item = item[0]
        elif isinstance(item, dict):          # 防御：别的 gradio 版本给的是 dict
            item = item.get('image') or item.get('path') or item.get('name')
        if isinstance(item, str) and item:
            out.append(item)
    return out


def _upload_strip_html(paths, alt='游客上传的照片'):
    """游客上传的图 → 一条缩略图条 HTML（进 msg['html']，**不进 content**）。

    与配图共用 _strip_html：条高固定，一张和三条占的高度一样，输入行那边的
    对齐（左右两栏下边界）不会被聊天内容撑坏。
    """
    return _strip_html([(p, alt) for p in (paths or [])])


def _illustration_html(names):
    """配图用的「标题条 + 缩略图条」HTML。

    标题做成 <a href="#spot-focus=景点名">，点击由父窗口那段 JS（见 _BLOCKS_JS）
    接住 → 切到「景区地图」tab → 调地图的 focusOn() 定位到那一处。

    **只给标题做链接、缩略图不做**：给 <img> 也套一层 <a> 的话，点图会同时
    触发 gradio 自带的放大遮罩和我们的跳转委托 —— 两个动作一起发生。
    现在点标题 = 跳地图，点图 = 放大，各管各的。

    ⚠️ 只能进 msg['html']，绝不能拼进 msg['content']：llm_talker 把整份历史的
    content 原样发给模型，recommendation.detect_interests 也拿 content 做拼接 ——
    拼进去等于每轮都给模型看一遍 /file= 路径和 HTML 标记。
    """
    if not names:
        return ''
    caps, items = [], []
    for name in names:
        path = image_for(name)
        if not path:
            continue
        caps.append(f'<a class="spot-link" data-spot="{name}" '
                    f'href="#spot-focus={name}">{name}</a>')
        items.append((path, name))
    if not items:
        return ''
    return (f'<p class="spot-caption">📷 ' + ' · '.join(caps) + '</p>'
            + _strip_html(items))


def _history_to_chatbot(history_state):
    """将内部消息列表 → Gradio 4.44 Chatbot(type="messages") 格式（dict list）。

    ★ 一条内部条目最多展开成**两条**显示消息：图一条、文一条。
    绝不能把图文塞进同一条消息的 content 里 —— gradio/components/chatbot.py 里
    `isinstance(chat_message, (tuple, list)): filepath = str(chat_message[0])`，
    list 会被当成「文件元组」解包，实测直接抛 ValidationError（且文字一并丢失）。
    图片只能以 `(路径, alt文字)` 元组的形式、作为**整条**消息的 content 出现。
    顺序按聊天习惯：游客「图在前、文在后」，数字人「文在前、图在后」。

    另注意 content 若是一段合法文件路径的**纯字符串**，Gradio 也会自动把它变成
    一张图。所以除了图片气泡，其它地方不要输出裸路径。

    content 保持 str 是硬约束：recommendation.detect_interests 直接对历史条目的
    content 做字符串拼接，这里对非 str 的 content 直接跳过（防御性写法）。

    2026-09-25 新增 msg['html']：**仅供显示**的 HTML 片段（配图的标题条+缩略图条、
    游客上传图的缩略图条），由助手拼在 content 之后、游客拼在 content 之前
    （沿用上面「游客图在前、数字人文在前」的习惯）。它是独立字段而不是拼进
    content，理由见 _illustration_html 的注释 —— content 会原样喂给大模型。
    有 html 的条目**整条只占一个气泡**，不再每个路径一条图片消息。
    """
    display = []
    for msg in history_state:
        role = msg.get('role')
        if role not in ('user', 'assistant'):
            continue
        content = msg.get('content')
        if not isinstance(content, str):
            continue
        html = msg.get('html') or ''
        parts = [content, html] if role == 'assistant' else [html, content]
        joined = '\n\n'.join(p for p in parts if p)
        if joined:
            display.append({'role': role, 'content': joined})
            continue
        # 兜底：没有 html 但有 images 的条目仍按老路子逐张展开。
        # 现在正常链路（配图、游客传图）都会写 html，走到这里说明是别的什么
        # 代码路径只填了 images —— 留着这几行是为了「历史里有的图一定显示得出来」。
        display.extend({'role': role, 'content': (p, '')}
                       for p in _display_image_paths(msg.get('images')))
    return display


def clear_chat_handler():
    # 必须显式传 video=None：video 的默认值现在是「保持原样」哨兵，
    # 不传的话清空对话之后上一个视频还挂在播放器里。
    return _chat_out([], [], video=None)


# ---------------------------------------------------------------------------
# 反馈 & 管理后台函数
# ---------------------------------------------------------------------------

def submit_feedback(rating, comment, user=None):
    """游客提交反馈。

    ⚠️ 未选评分时**直接拒收、不入库**。旧实现在空评分时补一个中间值存进去，
    于是后台「差评率(≤2 星)」永远是 0 —— 报告二点名要的「差评自动挖掘」
    在网页端是空转的：1~2 星根本产生不出来，而且假中评比默认满分更难查。
    所以这里必须显式拒收，不能替游客打分。
    """
    if rating is None:
        # 文案要能同时解释「刚提交完、表单空了再点一次」这种情形 —— 只说
        # 「请先选择评分」的话，紧跟一次成功提交之后看，像在报错。
        return ("请先选择评分（0.5～5 星）再提交。提交成功后表单会自动清空，"
                "需要再评一次请重新选择。"), gr.update(), gr.update()
    try:
        account = current_account(user)
    except PermissionError as exc:
        return str(exc), gr.update(), gr.update()
    log_id = _LAST_CHAT_LOG_ID or ''
    from src.utils.data_store import _load_json
    if not any(r.get('id') == log_id and r.get('username') == account['username'] for r in _load_json('chat_logs.json')):
        log_id = ''
    from src.utils.ratings import normalize_rating
    try:
        rating = normalize_rating(rating)
    except ValueError as exc:
        return str(exc), gr.update(), gr.update()
    fid = save_feedback(log_id, rating, comment if comment else '', username=account['username'], public=False,
                        user_id=account['id'], scenic_name=scenic_sites.active_name())
    print(f'[Feedback] 已记录 {fid} (chat: {log_id})')
    # 提交成功后清空表单：一是避免同一条反馈被连点重复入库，
    # 二是让下一位游客不会看到上一位留下的评分。
    return "感谢您的产品建议！", gr.update(value=None), gr.update(value='')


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


def _ms_text(avg_ms, samples):
    """耗时均值 + 样本数。**没有样本时给「—」，不给 0。**

    0 毫秒是一个会被读成「很快」的假数字，而「这一项还没测到」是完全不同的意思。
    样本数必须一起显示：渲染/全链路只有「按过生成视频」的回答才有值，
    在本机自测语料里这个比例很低，不标样本数会把人误导成系统平均。
    """
    if not samples:
        return '—（暂无样本）'
    return f'{avg_ms / 1000:.1f} 秒（{samples} 条）'


# 后台三张图的画布：13x4.5 英寸 @ dpi150 -> 自然约 1906x632。
#
# ⚠️ 这个尺寸是**照着「显示宽度」倒推**出来的，不是审美选择：
#   · 图表盒子实测 1564px 宽（vw=1680 时）。旧的 figsize=(8,5) 自然只有 1153px，
#     于是被浏览器**放大 1.356 倍**显示 —— 图上每个字都是插值出来的虚边，
#     这才是后台图「发糊」的根因（不是字体、不是 dpi、不是模型）。
#   · 13 英寸 -> 自然 1906px > 1564，变成**降采样**，字是真的清晰。
#   · 顺带：盒子高度是跟着图片固有比例走的（`height:100%` 那条链最后落到 img
#     的宽高比上），所以自然比从 1.64 变成 3.02 之后，单张图从 955px 矮到 518px，
#     整页从 3123px 缩到 1700px 上下，不用滚三屏。
#   · **不要**给盒子单独写死高度：写死就会重新引入拉伸（object-fit 默认 fill）。
#     要调大小就调这里的 figsize。
_DASH_FIGSIZE = (13, 4.5)
# 字号必须跟着画布一起放大，否则是「图变大了、字变小了」——8 英寸上 13pt 的字
# 换到 13 英寸宽的画布，要乘 13/8 才在屏幕上一样大。
_DASH_K = 13 / 8


def _dash_pt(old):
    """按 8 英寸画布定的字号 -> 在 _DASH_FIGSIZE 画布上的等效字号。

    写成函数而不是直接写数字：`fontsize=_dash_pt(13)` 一眼看得出「这里原来是
    13pt」，改画布时也不用回来重算六个魔法数。
    """
    return round(old * _DASH_K)


def _rating_chart(fb_stats):
    # ---- 图1: 评分分布柱状图 ----
    dist = fb_stats.get('distribution', {})
    fig1, ax1 = plt.subplots(figsize=_DASH_FIGSIZE)
    from src.utils.ratings import SCORE_KEYS
    labels = [key + ' 星' for key in SCORE_KEYS]
    values = [dist.get(key, 0) for key in SCORE_KEYS]
    colors = ['#e74c3c', '#e74c3c', '#e67e22', '#e67e22', '#f1c40f', '#f1c40f', '#2ecc71', '#2ecc71', '#27ae60', '#27ae60']
    ax1.bar(range(10), values, color=colors, width=0.6, edgecolor='white')
    ax1.set_xticks(range(10))
    ax1.set_xticklabels(labels, fontsize=_dash_pt(10))
    ax1.set_title('评分分布', fontsize=_dash_pt(13), fontweight='bold')
    ax1.set_ylabel('数量', fontsize=_dash_pt(10))
    for i, v in enumerate(values):
        if v > 0:
            ax1.text(i, v + 0.1, str(v), ha='center', fontsize=_dash_pt(10))
    fig1.tight_layout() # 🌟 新增：自动调整子图参数，使之填充整个图像区域
    rating_img = _fig_to_numpy(fig1)

    return rating_img


def _refresh_dashboard():
    stats = get_chat_stats()
    fb_stats = get_feedback_stats()

    # 「带图提问」「配图命中」两项是 2026-09-25 加的：一条回答给游客配了景点照片，
    # 是这条链路唯一可量化的成效指标（配图命中率低 = 关键词表该补词了）。
    # 老记录里没有这两个字段，get_chat_stats 用 .get 兜底，不会炸。
    #
    # ⚠️「知识库命中」列 2026-09-27 删掉了。它的数据源 kb_used 自 2026-09-16 移除
    # RAG 之后就被调用点写死成 False，这一列**永远显示 0**，却一直照常渲染 ——
    # 典型的「指标在、数据假」：留着不但没信息，评委一问「命中率怎么会是 0」
    # 还要现解释。没有检索就没有命中判定，这一列本就不该存在。
    #
    # 三段时间分开显示且**各自带样本数**：渲染/全链路只对「按过生成视频」的回答
    # 有值，样本远少于总对话数，不标出来「平均 34 秒」会被读成全站平均。
    # 样本为 0 时显示「—」而不是 0 —— 0 是一个能被误读成「很快」的假数字。
    summary_md = f"""| 总对话数 | 今日对话 | 带图提问 | 配图命中 | 错误次数 | 反馈总数 | 平均评分 |
|----------|----------|----------|----------|----------|----------|----------|
| **{stats['total']}** | **{stats['today']}** | {stats['with_image']} | {stats['with_illustration']} | {stats['errors']} | {fb_stats['count']} | **{fb_stats['avg_rating']}** / 5 |

**平均响应** 文字 {_ms_text(stats['avg_llm_ms'], stats['llm_samples'])} · 视频渲染 {_ms_text(stats['avg_render_ms'], stats['render_samples'])} · 全链路 {_ms_text(stats['avg_total_ms'], stats['total_samples'])}

"""
    rating_img = _rating_chart(fb_stats)

    # ---- 图2: 热门提问 Top 8 横向柱状图 ----
    top_q = stats.get('top_questions', [])[:8]
    fig2, ax2 = plt.subplots(figsize=_DASH_FIGSIZE)
    if top_q:
        q_labels = [row['q'][:20] for row in reversed(top_q)]
        q_values = [row['n'] for row in reversed(top_q)]
        ax2.barh(range(len(q_values)), q_values, color='#3498db', height=0.6, edgecolor='white')
        ax2.set_yticks(range(len(q_labels)))
        ax2.set_yticklabels(q_labels, fontsize=_dash_pt(9))
        ax2.set_xlabel('提问次数', fontsize=_dash_pt(10))
    ax2.set_title('热门提问 Top 8', fontsize=_dash_pt(13), fontweight='bold')
    
    fig2.tight_layout() # 🌟 新增
    top_img = _fig_to_numpy(fig2)

    # ---- 图3: 每日趋势折线图 ----
    trend = stats.get('daily_trend', [])
    fig3, ax3 = plt.subplots(figsize=_DASH_FIGSIZE)
    if trend:
        dates = [t['date'][-5:] for t in trend]
        counts = [t['count'] for t in trend]
        ax3.plot(range(len(dates)), counts, 'o-', color='#2ecc71', linewidth=2, markersize=6)
        ax3.fill_between(range(len(dates)), counts, alpha=0.15, color='#2ecc71')
        ax3.set_xticks(range(len(dates)))
        ax3.set_xticklabels(dates, rotation=45, ha='right', fontsize=_dash_pt(8))
        ax3.set_ylabel('对话数', fontsize=_dash_pt(10))
    ax3.set_title('每日对话趋势', fontsize=_dash_pt(13), fontweight='bold')
    ax3.grid(True, alpha=0.3)
    fig3.tight_layout() # 🌟 新增
    trend_img = _fig_to_numpy(fig3)

    return summary_md, rating_img, top_img, trend_img


PAGE_SIZE = 15
FB_PAGE_SIZE = 12


def _profile_dim_md(dim_name, items):
    """一个维度（景点偏好 / 兴趣偏好）画成一张「类别 | 热度条 | 次数」表。

    热度条按**本维度**的最高次数归一化，不是跨维度 —— 两个维度的词表大小差得远
    （景点 15 条、兴趣十几条），跨维度归一化会让小维度整列贴地。
    """
    bars = []
    max_count = max((i['count'] for i in items), default=1)
    for item in items:
        pct = int(item['count'] / max_count * 10) if max_count > 0 else 0
        bar = "█" * pct + "░" * (10 - pct)
        bars.append(f"| {item['label']} | {bar} | {item['count']} |")
    return "\n".join([f"**{dim_name}**", "| 类别 | 热度 | 次数 |",
                      "|------|------|------|"] + bars)


def _refresh_profile(days):
    """刷新多维度游客画像 → (标题行, 左栏, 右栏)。

    2026-09-29 由「一整块纵向 Markdown」改成**两栏**：原来景点偏好、兴趣偏好
    一上一下各占半屏，右边空着一大片。现在两个维度各自成一个 gr.Markdown，
    由 UI 放进同一行的两个 Column（见 :5330 那一带）—— 所以这里返回的是
    **三个**值，不是拼成一个大字符串。
    """
    from src.utils.admin_time_ranges import source_selection, range_pair
    selection = source_selection(days, 'chat')
    data = get_visitor_profile(days=0, date_range=range_pair(selection))
    if data['total_analyzed'] <= 0:
        return "暂无对话数据，无法生成画像", "", ""

    head = (f"### 📊 游客画像 · 全体"
            f"（{selection['label']}：{selection['start']} ~ {selection['end']}，共 {data['total_analyzed']} 条对话）\n\n"
            f"*按天聚合的全局统计。要看某个具体用户的兴趣画像，去「用户画像」子页。*")

    dims = list(data['profile'].items())
    # 设计上是两维（recommendation.VISITOR_PROFILE_DIMS），一维一栏。
    # 万一将来加到三维：**多余的并进右栏**，而不是丢掉 —— UI 只有两个 Column，
    # 但「静默少显示一维」比「右栏长一点」严重得多。
    left = _profile_dim_md(*dims[0]) if dims else ""
    right = "\n\n".join(_profile_dim_md(*d) for d in dims[1:])
    return head, left, right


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
    """选中用户的详情 → (左栏, 右栏)。

    左栏：用户名/累计提问 + 兴趣分布 + 千问画像总结；
    右栏：最近提问。2026-10-23 用户要求把「最近提问」挪到兴趣分布的右边 ——
    原先三块竖着排，左栏很长、右半屏整片空着。拆成两个 gr.Markdown 由 UI
    放进同一行的两个 Column（见「用户画像」子页签），所以这里是**两个**返回值。
    """
    if not username:
        return "请选择用户查看详情", ""
    profile = get_profile(username)
    if not profile or profile.get('question_count', 0) == 0:
        return f"### {_md_escape(username)}\n\n该用户暂无提问记录。", ""

    n = profile['question_count']
    lines = [f"### {_md_escape(username)}", ""]
    if has_profile(profile):
        lines.append(f"累计提问 **{n}** 次 ｜ 最后更新 {profile.get('updated_at') or '—'}")
    else:
        lines.append(f"累计提问 **{n}** 次 —— 样本少于 {MIN_QUESTIONS_FOR_PROFILE} 题，"
                     f"暂不生成画像，也不注入对话")
    lines.append("")

    # 全类别（含 0 次）展示，见 user_profile.interest_breakdown 的注释；
    # 热度条按本表最大占比归一化，和「多维度游客画像」两张表同一套画法。
    rows = interest_breakdown(profile)
    if rows:
        lines.append("**兴趣分布**")
        lines.append("| 类别 | 占比 | 题数 |")
        lines.append("|------|------|------|")
        top = max((w for _, w, _ in rows), default=0.0) or 1.0
        for cat, w, count in rows:
            filled = int(w / top * 10)
            lines.append(f"| {cat} | {'█' * filled}{'░' * (10 - filled)} | {count} |")
        lines.append("")

    summary = (profile.get('summary') or '').strip()
    lines.append("**千问画像总结**")
    if summary:
        lines.append(_md_escape(summary, 500))
    else:
        lines.append(f"— 暂无。每累计 {SUMMARY_EVERY} 题自动生成一次。")
    lines.append("")

    recent = profile.get('recent_questions') or []
    right = ["**最近提问**"]
    if recent:
        right.extend(f"- {_md_escape(q, 80)}" for q in reversed(recent[-15:]))
    else:
        right.append("— 暂无提问记录")
    return '\n'.join(lines), '\n'.join(right)


def _refresh_user_profiles(selected):
    """刷新「用户画像」面板 → (下拉, 汇总数字, 总览表, 详情左栏, 详情右栏)。"""
    choices = _profile_user_choices()
    if not choices:
        return (gr.update(choices=[], value=None), _profile_stats_md(),
                gr.update(value=[]), "暂无用户", "")
    # 原选中项可能刚被清空或账号被删，回落到第一个，避免 value 指向不存在的选项
    if selected not in choices:
        selected = choices[0]
    rows = [[r['username'], r['question_count'], r['top_interests'],
             _md_escape(r['summary'], 40) or '—', r['updated_at']]
            for r in list_profiles(usernames=set(choices))]
    return (gr.update(choices=choices, value=selected), _profile_stats_md(),
            gr.update(value=rows), *_profile_detail(selected))


def _profile_select(selected):
    """下拉切换只刷详情（左右两栏），不动总览 —— 免得每点一次就全量重算。"""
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
    detail, recent = _profile_detail(selected)
    return note + detail, recent


def _clear_user_profile(selected):
    """隐私出口：删掉该用户的画像。"""
    if not selected:
        return "请先选择用户", gr.update(), gr.update(), ""
    note = (f"✅ 已清除 **{_md_escape(selected)}** 的画像"
            if clear_profile(selected) else f"{_md_escape(selected)} 没有画像记录")
    _, stats, table, detail, recent = _refresh_user_profiles(selected)
    return note + "\n\n---\n\n" + detail, stats, table, recent


def _log_query(days):
    """查询日志（重置到第1页）"""
    return _query_logs(days, {'days': days if type(days) is int else None, 'page': 1})


def _query_logs(days, page_state):
    """查询日志（分页）

    2026-09-25：表格加了一列「图片」；同时把**当前页的原始记录**塞进
    log_page_state。后者是「点某一行 → 看那一行的游客图片」的数据来源 ——
    表格单元格里放不下 <img>（gr.Dataframe 只认纯文本），只能靠 select 事件
    拿行号回到原始记录里取路径。状态里存的仍然只是路径，不含 base64。

    返回值第 5 项是「选中图片」画廊 —— 每次查/翻页都清空，否则会留着一页之前
    选中那行的图，看起来像是跟当前页对上了。所有调用点的 outputs 都要带上它。
    """
    from src.utils.admin_time_ranges import source_selection, range_pair
    selection = (page_state or {}).get('range') or source_selection(days, 'chat')
    date_range = range_pair(selection)
    days = days if type(days) is int else None
    page = page_state.get('page', 1) if page_state else 1
    total = count_chat_logs(days=0, date_range=date_range)
    total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(1, min(page, total_pages))
    offset = (page - 1) * PAGE_SIZE
    logs = get_chat_logs(days=0, offset=offset, count=PAGE_SIZE, date_range=date_range)

    new_state = {'days': days, 'page': page, 'logs': logs, 'offset': offset, 'range': selection}

    if not logs:
        empty_rows = [[0, '', '', '', '', '']]
        return (gr.update(value=empty_rows),
                f"暂无记录",
                gr.update(value=f"第 0/0 页"),
                new_state,
                gr.update(value=None, visible=False))

    rows = [[offset + i + 1, l['timestamp'][:16].replace('T', ' '), l['user_message'][:50],
             (f"{l['image_count']} 张" if l.get('image_count') else '—'),
             l['status'], l.get('error', '')[:40]]
            for i, l in enumerate(logs)]

    return (gr.update(value=rows),
            f"共 {total} 条记录，第 {page}/{total_pages} 页",
            gr.update(value=f"第 {page}/{total_pages} 页"),
            new_state,
            gr.update(value=None, visible=False))


def _log_pick(evt: gr.SelectData, page_state):
    """点击对话记录的图片列时展开图片；其他选择收起预览。

    ⚠️ 行号是**表格里的行**（0 基），不是全局序号 —— 要和当前页的 offset 对上，
    所以只能从 log_page_state['logs'] 里按同一个下标取。翻页之后 state 会被
    _query_logs 一起更新，不会串页。
    """
    logs = (page_state or {}).get('logs') or []
    idx = getattr(evt, 'index', None)
    if not isinstance(idx, (list, tuple)) or len(idx) < 2 or idx[1] != 3:
        return gr.update(value=None, visible=False)
    row = idx[0] if isinstance(idx, (list, tuple)) and idx else idx
    try:
        row_value = getattr(evt, 'row_value', None)
        row = (int(row_value[0]) - int((page_state or {}).get('offset', 0)) - 1
               if row_value else int(row))
    except (TypeError, ValueError):
        row = -1
    if not (0 <= row < len(logs)):
        return gr.update(value=None, visible=False)
    paths = [p for p in (logs[row].get('images') or [])
             if isinstance(p, str) and os.path.isfile(p)]
    # 空着也要给一句人话，不然点一行没图的记录会看起来像坏了
    if not paths:
        gr.Info('这一条没有游客图片')
    return gr.update(value=paths or None, visible=bool(paths), selected_index=0 if paths else None)


def _log_prev_page(page_state):
    state = dict(page_state or {})
    state['page'] = max(1, state.get('page', 1) - 1)
    return _query_logs(state.get('range', state.get('days')), state)


def _log_next_page(page_state):
    state = dict(page_state or {})
    state['page'] = state.get('page', 1) + 1
    return _query_logs(state.get('range', state.get('days')), state)


# ---------------------------------------------------------------------------
# 前端
# ---------------------------------------------------------------------------

with open(os.path.join(_ASSETS_DIR, 'app_theme.css'), encoding='utf-8') as _theme_file:
    _APP_THEME_CSS = _theme_file.read()

CSS = """
.gradio-container { max-width: 70% !important; width: 70% !important; margin: 0 auto !important; }
.header { text-align: center; padding: 24px 0 16px 0; }
.header h1 { font-size: 1.8em; margin: 0; color: #b71c1c; letter-spacing: 2px; }
.header p { color: #888; margin: 6px 0 0 0; font-size: 0.95em; }
/* ⚠️ 这里**不许**再写死像素高度当驱动值 —— 视频画多大不归这条规则管。
   真正定尺寸的是**卡片上的内联 height**（来自 gr.Video(height=...)，实测就是
   `.video-wrap` 的 inline style「height: 360px; ...」），它再沿 Player 自己那两级
   height:100% 传下去：.video-wrap -> div.wrap.svelte-euo1cw（height:100%）
   -> div.mirror-wrap -> video。活体样式表里那条 `.wrap.svelte-euo1cw video` 的
   height 是 var(--size-full)（=100%，特异性 0,2,1，压得过 gradio reset 的
   video height:auto）。于是 `<video>` 的盒子高**恒等于卡片高**；
   object-fit:contain 再把这个 1370x360 的横盒子里的 256x256 方源按**短边**铺满 ——
   「内容画多大」= min(盒宽, 盒高) = 卡片高，最终由 height= 那一个数决定。

   ⚠️ 2026-09-27 更正机理（数字没错、理由错了，而错理由会把人带去改错地方）：
   以前这里写的是「`.video-wrap` 是 flex 容器，align-items 默认 stretch 把 video
   拉满」。**video 并不是 .video-wrap 的 flex 子项** —— 中间隔着 Player 的
   div.wrap / div.mirror-wrap 两层。两种说法在这个 DOM 下算出同一个数，几何实测
   分辨不出来；判据是活体样式表那条后代选择器 + 编译产物里的两层 wrapper
   （workflow 侦察实测，探针 tools/_shots/probe_video_size.py）。

   ⚠️ 也**不是**「CSS 改不了视频尺寸」，真实情况分两半：
     - 改**卡片**高度：无效。内联 height 压在卡片上，非 !important 的规则一律输。
     - 改 `<video>` 自己：**有效**。A/B 实测把这条规则里的 max-height 设成
       280px，画面真的变成 280px。但**卡片不会跟着缩** —— 画面贴顶、下面留一条
       80px 空带。那正是我们没选的那条路，所以这里才写成跟卡片走的 100%。
   ⚠️ 100% 对**高度 auto 的父级等于失效**：万一 height= 被删掉，方源加 width:100%
   会让卡片一路冲到容器宽那么高（实测 1370px，下巴被 overflow:hidden 裁掉）。
   §14.4k 有两条静态断言专断 height= 还在、且与空态 min-width 相等，删了会红。
   **故意不在这里补一条像素上限**：原来的 max-height:580px 就是这种「永远不生效的
   兜底数」，它反过来把人误导了两周（当时的 2.11 倍就是这么被记成「CSS 决定的」）。
   再加一个死数字，只会再造一个同样的坑。 */
.video-wrap video { border-radius: 16px; max-height: 100%; width: 100%; object-fit: contain; }
/* 卡片**贴住画面**，不再横铺满整列。
   为什么非要这么做：源是 1:1 的方视频，而卡片是横条 —— contain 之下画面只占中间
   一块，**原生进度条却铺满整个元素宽度**（实测 1372px，试过 align-self:center /
   width:auto / aspect-ratio 全被 gradio 自己的宽度规则压回去，见
   tools/_shots/_vid_css_lab.py 的 V0~V6 表）。画面越小，这条满宽进度条越像贴错地方。
   2026-09-27 之前它没被注意到，是因为当时卡片是 920 宽（见 PRESET 那段注释），
   药丸改版把容器拉到 1392 之后，两侧空出 400 多像素才显形。

   `width:fit-content` 的宽度是**内容推出来的**，不是又一个魔法数 —— 实测卡片宽
   恒等于 height+20（300->320、360->380、540->560），内容边长恒等于 height。
   所以尺寸的唯一源头仍然是 gr.Video 的 height=，改那一个数两边一起走。
   ⚠️ !important 不能省：gradio 给 .block 定了宽度，不加就被按回满宽（实验室 V6）。
   max-width:100% 兜窄屏，免得 380px 的卡片在 340px 的列里溢出。 */
/* min-width 那一条是**空态**用的：还没渲染时卡片里没有 `<video>`，
   `fit-content` 无内容可推，会一路塌到 gradio 内联的 `min-width:min(160px,100%)` ——
   屏幕上先是个 160px 宽的细槽，渲染完才跳到 380px。补一条 min-width 把空态
   先站住，跳变就只剩 20px（卡片的 1px 边框 + 10px 内边距），看不出来。
   ⚠️ 这个数必须与 gr.Video 的 height= **逐字相等**，自检里有一条专门断它俩一致。
   ⚠️ !important 不能省 —— gradio 把 `min-width:min(160px,100%)` 写成**内联**样式，
      不带 !important 的规则一律被它压过去（第一版就是这么写的，探针实测仍是
      160，看起来像「这条规则没写对」，其实是内联赢了）。这条规律本块已经出现
      三次：width、min-width、以及 height= 落成内联 height:。 */
.video-wrap { display: flex; justify-content: center;
              width: fit-content !important; max-width: 100%;
              min-width: min(100%, 360px) !important; margin: 0 auto; }
/* ===========================================================================
   数字人视频：盖在左栏的静态形象图上（2026-09-28 自动渲染上线）
   ---------------------------------------------------------------------------
   需求原话：「原本的静态图片在用户提问后 AI 生成回复后变成一个动态的数字人
   讲解视频」。所以视频不再是页面下方一个独立模块，而是 photo_col 里的一层
   覆盖物：默认 display:none（露出静态形象图），视频一开始播就显示。
   「开始播」这个信号由 _BLOCKS_JS 里那条看门狗加 .guide-video-on 给出，见那边。
   （类名加在**外层** guide-photo-col 上，因为那条看门狗还要用它判「photo 模式
   现在可不可见」；内层 stage 只是定位上下文。CSS 这边用后代选择器接住。）

   为什么选择器要写这么长：gradio 给 css= 串里每条规则加了 3 类 + 1 元素的前缀
   （见本文件 CSS 串顶上那段注释），而**上面那条 .video-wrap 基础规则自己也在这个
   串里、也带前缀**，两条只差选择器本身。加上一个 id 就到 (1,4,2) > (0,4,1)，
   稳赢 —— 不需要去动那条基础规则（它还被 §14.4k 两条静态断言钉着，改它会红）。

   ⚠️ 尺寸必须用 !important 压**内联**样式，不是压那条基础规则：
   gr.Video(height=360) 落成 `.video-wrap` 上的内联 style="height:360px;
   min-width:min(160px,100%)"。内联压得过任何不带 !important 的规则 ——
   这条规律本文件已经踩过三次（width / min-width / max-height），别再来第四次。
   覆盖层要的尺寸是「跟静态形象图同框」，所以这里把它拆回 inset:0 + auto。
   ⚠️ 但 gr.Video 的 height=360 **一个字不能删**：它是这个组件尺寸的唯一源头，
   也是 §14.4k 断言的锚点。

   ⚠️ **定位上下文是内层那个 guide-photo-stage，不是 guide-photo-col。**
   这不是随手多套一层 —— 实测（tools/_shots/_photocol_geom.py）：
   `#guide-photo-col` 被 gradio 的 `.column` 默认值 `flex-grow:1` 撑着，
   在 1680 下是 371x**509**，而里面的形象图只有 371x**320**（多出来的 189px 是
   左栏用来跟右栏下边界对齐的那块余量，动了它就破对齐）。`inset:0` 是照
   padding box 算的，直接挂在 col 上的话覆盖层会比形象图**高 189px** ——
   画面放大、还伸到图外面去。内层 stage 是 `flex-grow:0`，正好贴着形象图。
   =========================================================================== */
#guide-photo-stage { position: relative; flex-grow: 0 !important; }
#guide-photo-stage .video-wrap {
  display: none !important;
  position: absolute !important;
  inset: 0 !important;
  width: auto !important; height: auto !important;
  min-width: 0 !important; max-width: none !important;
  margin: 0 !important;
  background: #000; border-radius: 16px; overflow: hidden;
  z-index: 3;
}
#guide-photo-col.guide-video-on .video-wrap { display: block !important; }
/* 进度条。**这不是原生 controls** —— 原生控件本来就是关的：gradio 的
   Video 组件从不给 Player 传第 8 号 prop（controls），实测 video.controls === false。
   屏幕上那条是 Player 自己画的覆盖层 div.controls（里面一个 <progress>），
   所以 removeAttribute('controls') 是**空动作**，只有 CSS 管用。
   一起没掉的还有播放键 / 时间 / 全屏 —— 需求就是「只能读一遍、不可自调进度」，
   整条控制条留着任何一格都能把进度拖走，索性整条藏掉。
   拖不动的第二道保险在看门狗里（掐右键菜单、disablePictureInPicture）。 */
#guide-photo-col .video-wrap .controls { display: none !important; }
/* ⚠️ 上面那条只管住 `.controls`，**管不住下载钮**。2026-09-28 实测（探针里那条
   「舞台最上层」）：覆盖层盖着时，右上角命中的是
       svg < DIV < BUTTON < A < DIV.icon-buttons < DIV#component-50.block（视频块）
   —— gr.Video 的图标组 `.icon-buttons` 是**播放器外面**的兄弟节点，不在 `.controls`
   里，所以那个下载箭头一直浮在数字人右上角。既是视觉上的杂点，也违背「只能读
   一遍、不可自调进度」：把 mp4 下下来就能随便拖。
   只在 `.video-wrap` 里藏它 —— 静态图自己那个下载钮不动（要下载形象图照旧可以）。 */
#guide-photo-stage .video-wrap .icon-buttons { display: none !important; }
/* Live2D 面板。边框和阴影由下面「统一卡片风格」那一组给（.live2d-wrap 已加进去），
   这里只需要 overflow:hidden —— 否则圆形圆角裁不掉 iframe 的直角。
   iframe 自带 border-radius:10px，见 _build_live2d_html。 */
.live2d-wrap { overflow: hidden; }
/* 左栏「语音音色 / AI 模型」板块的下边界，必须与右栏内容的下边界**严格对齐**。
   2026-09-26 之前，左栏天生比右栏矮（右栏多一个「语音回答」框），Gradio 给每列
   flex-grow:1，这段差额总得有人吃掉：不让卡片吃，它就会变成卡片和板块之间
   （或板块下面）的一块空白，「板块下边界 = 右栏下边界」就不成立。所以让
   live2d_col 照常涨满整列，再让里面的 .live2d-wrap 撑满 live2d_col ——
   左栏一点剩余空白都没有，板块自然落在最底，两栏下边界严格相等。
   2026-09-26：那个「语音回答」框从页面上藏掉了，差额也**原样补给输入框**了
   （见 .chat-input-row / .guide-input 那两条），所以两栏现在是天然等高的，
   这条 flex-grow 退化成「±几像素的兜底」。留着它不是因为还在吃差额，
   而是因为一旦有人再动输入框的高度，对齐就得靠它来兜。别删。
   高度必须一层一层传下去。实测的 DOM 链是：
       #40 .live2d-wrap（flex 子项）
         ├─ div.wrap.center.full.hide   ← Gradio 的空占位层，iframe 不在这里
         └─ div（匿名）
              └─ div.prose.live2d-wrap  ← iframe 在这一支里
                   └─ iframe（内联 style="height:460px"）
   div.wrap 撑满没用 —— 真正装 iframe 的是另一支，中间那层不定高的话，下面
   iframe 的 height:100% 就没有参照物，会掉回浏览器默认的 150px（第一次改就踩了
   这个坑：面板 563、iframe 150，卡片中间是空的）。所以 4 条都要写。
   iframe 的高度是 _build_live2d_html() 写进 style 的内联值，内联优先级高于
   样式表，不加 !important 压不住。live2d.html 自带 fitStage() + ResizeObserver +
   500ms 看门狗，拿到新高度会自己重排，那个文件不用动。
   沿革：同一件事 2026-09-18 来回改过三轮 —— 先撑满卡片，被要求撤回（嫌卡片变高），
   改成关掉 flex-grow 让板块上移，又发现那样板块会悬在半空、下边界对不上。最终
   确认「卡片不变高」和「两栏下边界严格对齐」**在左栏更矮的前提下**不可能同时成立，
   用户选了保对齐，于是回到这一版。别再改成 flex-grow:0。
   （2026-09-26 之后那个前提消失了：两栏等高，「卡片不变高」与「两栏对齐」可以
   同时成立 —— 实测 iframe 仍是 510、两栏下边界仍是差 0px。）
   2026-09-26 补：**下面移动端那段的 flex-grow:0 !important 不算违反这条** ——
   窄屏下两栏上下摞、左栏独占一行，根本不存在「和右栏对齐」这件事，
   照搬这条反而会让 iframe 塌回 150px（原因见那段自己的注释）。两者是一件事的两面，别互删。 */
.gradio-container .live2d-col { flex-grow: 1 !important; }
.gradio-container .live2d-wrap { flex: 1 1 auto; }
.gradio-container .live2d-wrap > div { height: 100%; }
.gradio-container .live2d-wrap .prose { height: 100%; }
.gradio-container .live2d-wrap iframe { height: 100% !important; }

.status-ok { color: #22c55e; font-weight: bold; text-align: center; }
.hint-text { text-align: center; color: #aaa; font-size: 0.85em; }
.footer { text-align: center; color: #bbb; font-size: 0.8em; padding: 16px; margin-top: 20px; }

/* 形象与音色管理 — 滚动条 */
.avatar-gallery { overflow-y: auto !important; }
/* 知识库表格 — 取消横向滚动条 + 列宽控制 */
.kb-table-wrap { overflow-x: hidden !important; }
.kb-table-wrap table { table-layout: fixed; width: 100%; }
.kb-table-wrap th:first-child, .kb-table-wrap td:first-child { width: 50px; }
.kb-table-wrap th:nth-child(2), .kb-table-wrap td:nth-child(2) { width: 30%; }
.kb-table-wrap th:nth-child(3), .kb-table-wrap td:nth-child(3) { width: calc(70% - 50px); }

/* 图表占满容器，不留空白 */
/* ⚠️ height:100% 这条链最后会落到 img 的**固有宽高比**上（父级都是 auto），
   所以盒子的高度=宽度/图片比例，图片永远是等比缩放的 —— 实测盒子 1564x955.7
   对自然 1153x704，比值 1.6365 vs 1.6378，没有形变。
   下面的 object-fit:contain 是**冗余保险**：万一哪天有人给盒子写死高度，
   也会走信箱模式而不是把图拉变形（object-fit 默认是 fill，会拉）。*/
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
/* 图片填满整个区域，但**等比**填 */
.dash-chart img {
    width: 100% !important;
    height: 100% !important;
    /* contain 而不是 fill：fill 会忽略原图比例硬拉。今天盒比恰好等于图比
       （都是 1.637 上下），所以 fill 看不出问题；但哪天盒子高度被写死、
       或者换一张比例不同的图，fill 就会把图拉变形，而 contain 只会留边。
       留边是看得见的、可修的；拉变形是不报错的。 */
    object-fit: contain !important;
    max-width: none !important;
    max-height: none !important;
    margin: 0 !important;
    padding: 0 !important;
}

/* 登录页面：全屏固定遮罩，盖住下面的应用本体。
   ⚠️ 这里只留「首屏不许闪」的最小骨架 —— 完整版式在 _LOGIN_CSS 里，
   它由 gr.HTML 的 <style> 服务端直接铺进首屏（见 :2971 那段注释）。

   ⚠️⚠️ 这条骨架的**特异性比 _LOGIN_CSS 高**，不是「谁在后面谁赢」：
   Gradio 会把 css= 串里每条选择器都改写成
   `gradio-app .gradio-container.gradio-container-4-44-1 .contain #login-overlay`
   （3 个类 + 1 个 id），而 _LOGIN_CSS 那条只有 1 个 id。所以这里写下的每一条
   属性都会盖住 _LOGIN_CSS —— 实测踩过：background 简写会把 background-image
   重置成 none，于是 assets/login/bg.jpg 根本没上屏，整页只剩这里的兜底色。
   规矩：**这里只写「_LOGIN_CSS 也要一模一样」的属性**（底色、定位、层级），
   凡是完整版需要改的（display 在窄屏要变 flex、overflow 要变 auto），
   都得到 _LOGIN_CSS 里用 !important 顶回来。
   底色用 background-color 而不是 background 简写：简写会顺手清掉
   background-image，这正是上面那个坑。 */
#login-overlay {
    position: fixed;
    top: 0; left: 0; width: 100vw; height: 100vh;
    z-index: 9999;
    background-color: #1b2054;
    display: block;
    overflow: hidden;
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
.gradio-container .video-wrap,
.gradio-container .live2d-wrap {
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
/* 首页左栏的「照片形象预览」撑满整栏，与上面「选择形象」、下面「语音音色 / AI 模型」
   两个下拉框左右边缘严格对齐。
   这条必须写：上面那条 320px 是给**后台**上传区域写的，但 .image-container 是全局
   选择器，把前台的预览图也一起卡在 320px 并居中。只把组件上的 width=300 去掉是
   不够的 —— 图片只会从 300px 长到 320px，依旧对不齐（实测时这里的坑）。
   用 !important 而不是只靠多一个类：.dash-chart 那组（974 行）压同一条 320px 时
   就是加的 !important —— 两条规则优先级相同时由先后顺序决定，而 320px 在后面，
   不加 !important 的话日后谁把这两段调个位置就会静默失效。

   注意：**`.image-container` 只在有图时才存在**（value=None 时 Gradio 不渲染它），
   所以别指望 `querySelector('.image-container')` 能验证这条规则 —— 默认态下整个页面
   一个都搜不到，会误判成死代码。必须真选一个照片形象再量。2026-09-18 实测（选中
   「导游小翌」后，把同一个 .image-container 克隆到 .gradio-container 下做对照）：
       在 .guide-photo 里 → 宽 419，max-width none，margin 0
       脱掉 .guide-photo → 宽 320，max-width 320px，margin-left 698.75px
   也就是说没有这条规则，预览图会被压到 320px 并居中，左右各留 350px 的缝。 */
.gradio-container .guide-photo .image-container {
    max-width: none !important;
    width: 100% !important;
    margin: 0 !important;
}
/* 聊天输入行的上传框。上面「形象上传区域收紧」那条 .image-container 是**全局**
   选择器，会把这里的上传框也卡成 320px 并居中 —— 与 .guide-photo 是同一个问题、
   同一种解法（!important），理由见那一段的长注释，不再重复。 */
.gradio-container .chat-upload .image-container {
    max-width: none !important;
    width: 100% !important;
    margin: 0 !important;
}
/* 聊天里渲染出来的图片气泡（游客上传的图 + 数字人自动配的景点图）。
   不覆盖的话，上面「统一卡片风格」那条会给气泡里的图再套一层白底圆角边框，
   看起来像「卡片里还有一张卡片」。限高是为了图文混排时图片不把一屏聊天顶跑。 */
.chatbot .image-container {
    border: none !important;
    box-shadow: none !important;
    max-width: 260px !important;
    margin: 0 !important;
    border-radius: 12px;
    overflow: hidden;
}
.chatbot .image-container img { max-height: 190px; width: auto; border-radius: 12px; }

/* ===========================================================================
   数字人配图：标题条 + 缩略图条（见 _illustration_html / _strip_html）
   ===========================================================================
   缩略图必须显式写 max-width/max-height：chatbot 自带一条
   `.message-wrap img{max-width:30vw;max-height:30vw}`，1300px 宽的窗口下是 390px，
   一行两张就把聊天窗口顶跑一屏。写了这两条，尺寸才由我们说了算。
   固定 112px 还有个副作用是好的：一条 strip 不管 1 张还是 2 张，占的高度一样，
   聊天气泡的高度不会因为配图张数跳来跳去。 */
.chatbot .spot-strip {
    display: flex !important;
    gap: 8px;
    margin: 6px 0 2px 0;
}
.chatbot .spot-strip img {
    width: 112px !important;
    height: 112px !important;
    max-width: 112px !important;
    max-height: 112px !important;
    object-fit: cover;
    border-radius: 10px;
    cursor: zoom-in;
}
/* 标题条：只给**标题**做链接，缩略图保持裸标签（见 _illustration_html 的注释）。
   游客上传图的那条 strip 没有标题行，所以这几条只作用于配图。 */
.chatbot .spot-caption {
    margin: 10px 0 0 0;
    font-size: 0.88em;
    color: #8a6d3b;
}
.chatbot .spot-link {
    color: #b71c1c !important;
    text-decoration: underline;
    cursor: pointer;
    font-weight: 600;
}
.chatbot .spot-link:hover { color: #e74c3c !important; }
/* 降级提示（「图片这次没看懂，已按你打的字回答」）。刻意做得比正文轻，
   它不是数字人说的话，只是一句界面说明。 */
.chatbot .vl-note {
    margin: 8px 0 0 0;
    font-size: 0.85em;
    color: #999;
}

/* 点开大图后的遮罩。实测**遮罩里的 img 没有任何限高规则** —— Gradio 那条
   `.preview` 选择器匹配不上遮罩内的 img，不补这一条放大后图片会溢出屏幕。 */
.chatbot .image-preview img,
.image-preview img {
    max-width: 95% !important;
    max-height: 93% !important;
    object-fit: contain !important;
}

/* ===========================================================================
   聊天输入行的多图上传框（gr.Gallery，见 user_image 那段注释）
   ===========================================================================
   ⚠️ 下面这些选择器全部是**照着真页面 dump 出来的 DOM** 写的，不是照着
   gradio 源码猜的（tools/_shots/_dom_upload.py 就是干这个的，改完 CSS 用它复核）。
   实测到的三件事，每一件都得压住，缺一个就出可见的毛病：

   1. 空态溢出了。内容实际高 133px（29px 的「File」浮动标签 + 104px 的上传按钮），
      而这个组件是死高 104px —— 不压就是「下半截被裁掉」。
   2. 空态是**中英混杂**的：gradio 4.44 有 i18n，按 navigator.language 翻，
      中文系统下能翻的翻成「- 或 -」「点击上传」，翻不了的（"File"、
      "Drop Image(s) Here"）原样留着英文。不能只靠 i18n，得自己接管。
   3. 有图之后网格会**摞成一列 312px 高**：三处 minmax(100px,1fr) 把每行撑到
      ≥100px，在 104px 的框里只能看到最上面一小条。必须改成单行 flex。
   ⚠️ 这些全依赖 gradio 内部类名，升级 gradio 会**崩布局但不报错** ——
   tools/_shots/probe_upload.py 里为此加了哨兵断言。 */

/* 输入行从 2026-09-26 起是一条**药丸形的单行输入条**（照参考图 `新界面排版.png`
   重做）。它**必须是一行**：宽度稍微一变（实测：加了图片、或左右两栏比例动一点）
   就够触发 flex 换行，成员掉到第二行、整行变高。那是用户当年明确否决过的形态。

   ⚠️ 别为了「让它挤得下」给整行所有孩子写 min-width:0 —— 试过，量过：
   那会先把按钮压成 **0 宽**，两个按钮从并排变成上下摞，整行反而涨高 36px。
   正确的分工是：上传圆钮、麦克风/发送都是**固定尺寸的控件**，一律
   flex-shrink:0 不许被压扁；宽度差由输入框去吸收。

   宽度账（2026-09-27 第二版，条里只剩三个成员）：
       56(上传) + 872(输入，伸缩) + 56(麦克风 **或** 发送) + 2×8 间距 = 1000
       = 行内容宽（行 1016 减左右各 8 的 padding）。
   后两个是**同一个槽**：空着显示麦克风，有字显示发送，**尺寸都是 56** ——
   不一样就会在「打了字」和「删光了」之间左右跳一下。
   收缩下限那一版：输入收到 min_width=88 → 56+88+56 + 16 = 216，
   窄屏 360（可用约 316）放得下，余 100px 全给输入框。但「别随手改大
   min_width」依然成立。

   沿革（2026-09-26 第一版）：那时是五个成员 56/270/48/28/56，合计 458 加
   4×8 间距 = 490 ≈ 内容宽 492。发送 48、清空 28（做成小图标），靠
   align-items:center 把三种尺寸居中。2026-09-27 用户要求「条里只留 +、
   单行输入框、麦克风；有字时麦克风变发送（向上的箭头），把播放按钮去掉」——
   发送收成 56 与麦克风同槽，清空整条收起来（见下面 pill-btn 那段）。

   ⚠️ 高度 72px 是**算出来的，不是调出来的**。右栏就靠这一笔账：
       879(右栏总高，不变量) = 791(聊天框) + 16(间距) + 72(药丸行)
   而 72 = 56(圆钮直径) + 上下各 8 的呼吸位。三个数任何一个变了，左栏那张
   Live2D 卡片就会被压扁或撑高 —— 2026-09-26 实测过一次 510 → 375。
   圆角取 36 = 高度的一半，两端才是正圆。 */
.gradio-container .chat-input-row {
    flex-wrap: nowrap !important;
    align-items: center !important;
    gap: 8px !important;
    height: 72px !important;
    box-sizing: border-box !important;
    padding: 0 8px !important;
    border: 1px solid rgba(0, 0, 0, .10) !important;
    border-radius: 36px !important;
    background: var(--background-fill-primary, #fff) !important;
}
.gradio-container .chat-input-row > .gap,
.gradio-container .chat-input-row > .block:not(.chat-upload) {
    flex-shrink: 0 !important;
}
/* 总开关：上传框一被拉高，右栏的 Live2D 卡片就会被撑高。宁可裁掉也不许撑高。 */
.gradio-container .chat-upload { overflow: hidden !important; }

/* 输入框是药丸里**唯一**伸缩的成员。
   ⚠️ textarea 的 56 与 .guide-input 的 padding:0 是一对：那个 wrapper 自带
   `padding: 10px 12px`（实测 243 = 223 + 20），只压 textarea 的话整条药丸会变成
   56 + 20 = 76 高 —— 药丸的 72 和聊天框的 791 就全错位了。
   textarea 自己固定 56：gradio 的自动增高写的是**内联** style.height（无 !important），
   压得住；overflow-y 也从 gradio 内联写的 scroll 改成 auto，否则药丸里平白
   多一条滚动条。长问题就在框内滚动，不再撑高 —— 这是「收成单行」的代价，已知并接受。 */
.gradio-container .chat-input-row .guide-input {
    padding: 0 !important;
    height: 56px !important;
}
.gradio-container .chat-input-row .guide-input textarea {
    height: 56px !important;
    box-sizing: border-box !important;
    overflow-y: auto !important;
    /* gradio 默认 resize: vertical —— 右下角带一个**拖拽把手**（斜纹那个小角），
       在药丸里既难看又没人会去拖。实测把整条药丸拍下来放大才看清。 */
    resize: none !important;
    /* 药丸是**单行**控件，占位文字不许折行。窄屏（390）里输入框只剩 130px 宽，
       十四个字的占位会被折成两行挤在 56 的高度里（2026-09-27 手机上放大看到的）：
       「请说出你的问 / 题......」。nowrap 之后超出的部分直接被裁掉，
       这是窄屏上该有的样子。 */
    white-space: nowrap !important;
}

/* 「语音回答」的波形板块从页面上拿掉 —— 只是**不显示**：组件照常挂载、
   音频照常自动播、数字人口型照常跟着动。三条警告（别 visible=False、别删组件、
   它占 134px）写在下面「语音先出」那段注释里（就在 answer_audio 那个
   gr.Audio 定义的上方）。
   ⚠️ 这里刻意不写完整代码字面量、也不写行号：行号改得勤必然漂；
   而写出 `answer_audio = gr.Audio(` 这种完整字面量，会让
   tools/check_scenic_alignment.py 里按字面量定位的那条断言**第一个命中注释**、
   从注释往后截 400 字符 —— 断言就再也看不到真正的组件定义了（踩过）。 */
.gradio-container .guide-audio { display: none !important; }

/* ===========================================================================
   药丸里的圆钮：发送 / 清空 / 麦克风
   =========================================================================== */

/* ---- 发送：有字时顶替麦克风出场的那个圆钮 ---- */
/* 文字**必须留在 DOM 里**（别改成 gr.Button("") 换成空串）：
     · 5 个探针是按 textContent.trim() 找按钮的，改了它们全部失效；
     · 按钮的无障碍名也靠它。
   手法是 font-size:0 把文字节点渲染成 0 宽，再用 ::after 画图标 ——
   和上面 .chat-upload 空态那套完全一样。
   尺寸 56 = 麦克风槽的直径：这两个是**同一个槽**（见下面「两个状态」那段），
   差一两个像素就会在「打了字」「删光了」之间让输入框左右跳一下。 */
.gradio-container .chat-input-row .pill-btn {
    font-size: 0 !important;
    padding: 0 !important;
    min-width: 0 !important;
    width: 56px !important;
    height: 56px !important;
    flex: 0 0 56px !important;
    border-radius: 50% !important;
    display: flex !important;
    align-items: center !important;
    justify-content: center !important;
}
.gradio-container .chat-input-row .pill-btn:hover { opacity: .88; }
/* 发送钮照参考图那枚麦克风的配色（紫→蓝渐变），它俩本来就是同一个位置的两种形态。
   ⚠️ 图标用 ↑ 不用 ▶：2026-09-27 用户点名要「一个向上的箭头」。
   （更早那版用过 ➤ —— 尾巴在左边咬掉一块，48 的圆里看着偏左。） */
.gradio-container .chat-input-row .pill-btn.primary {
    background: linear-gradient(135deg, #8b5cf6, #3b82f6) !important;
    color: #fff !important;
}
.gradio-container .chat-input-row .pill-btn.primary::after {
    content: "↑";
    font-size: 24px;
    line-height: 1;
}

/* ---- 清空：整条收起来了（2026-09-27 用户要求条里只留 + / 输入框 / 麦克风）----
   **只藏不拆**：组件照旧挂在 Row 里，clear_btn.click(...) 那条链一个字没动，
   按 textContent 找按钮的探针也照旧找得到（display:none 不影响 textContent）。
   ⚠️ 「不用碰 _reset_chat_session / SESSION_OUTPUTS 的两个元组」这句话仍然成立，
   但元组本身已经因为别的原因变短了（2026-09-28 删 render_video_btn：8→7、17→16）
   —— 别再按这里的老数字去数。
   想请它回来：删掉这条 display 即可，原来的皮是
   「28px 透明底 + 1px 描边 + ::after 的 ✕」，一并留在这一段的 git 历史里。 */
.gradio-container .chat-input-row .pill-btn.secondary { display: none !important; }

/* ---- 输入条只有两个状态：空 → 麦克风；有字 → 发送 ---- */
/* has-text 这个类由 _BLOCKS_JS 里那段观察器打在 .chat-input-row 上。
   两个成员是**同一个槽**：发送排在麦克风前面，谁不显示谁就不占位，
   剩下那个自动顶上来 —— 尺寸都是 56，所以位置严丝合缝，输入框不跳。
   ⚠️ 这里写 display:…!important 是安全的：压的是**容器**（.pill-btn / #voice-audio），
   不是麦克风内部那 5 个态按钮 —— 那 5 个靠 gradio 的**内联 style.display**
   互斥切换（录制/停止/暂停/继续），给它们压 display 就变成「按了录制停不下来」
   （上面那段注释里有）。gradio 从不给这两个容器写内联 display，所以藏掉、
   放出来都不留痕。 */
.gradio-container .chat-input-row:not(.has-text) .pill-btn.primary { display: none !important; }
.gradio-container .chat-input-row.has-text #voice-audio { display: none !important; }

/* ---- 麦克风：一个紫→蓝渐变的圆钮 ---- */
/* gradio 的录音控件里有 5 个按钮（录制 / 停止 / 停止(暂停态) / 暂停 / 继续），
   靠**内联 style.display** 互斥切换。
   ⚠️ 这一整段**不许出现 display**。给它们写 display:…!important 会压住那条内联
      切换 —— 表现是「按了录制就停不下来」，而页面上看不出任何异常。
      下面那几条 display:none 挂的是 select / data-testid / 清除按钮，不是这 5 个。
   文字同样是裸文本节点（「录制」「停止」「继续」），用 font-size:0 压掉再画图标。 */
#voice-audio {
    width: 56px !important;
    height: 56px !important;
    overflow: hidden !important;
}
/* ⚠️ 这一条是 2026-09-27 补的，修的是**药丸化自己带出来的**一个裁切：
   gradio 在 Audio 组件的第一层塞了个 <label class="hide sr-only">（无障碍名）。
   sr-only 本该靠 position:absolute 脱离文档流，这一版**没带上**（实测 pos=static），
   于是它变成一个静态的 1x1 行内盒，把行盒撑出 20px。槽高从前是没有上限的
   （56 的钮 + 上方 20px 空白 = 76），药丸把它钉死成 56 之后，这 20px 就把
   下面的 .audio-container 整体推下去 —— 圆钮的下半截被 overflow:hidden 切掉。
   特写里那个「圆顶 + 顶上一块白」就是这么来的：白块是槽自己的底色，
   圆顶是被切剩的上 36px 圆钮（整页截图里只是一团白，看不出来）。
   这里只是把 sr-only 本该有的样子**补回去**：还是 1x1、还是读屏能读到，只是不再占位。 */
#voice-audio > label {
    position: absolute !important;
    width: 1px !important;
    height: 1px !important;
    margin: 0 !important;
    padding: 0 !important;
    border: 0 !important;
    overflow: hidden !important;
    clip: rect(0, 0, 0, 0) !important;
    white-space: nowrap !important;
}
#voice-audio .audio-container,
#voice-audio .component-wrapper,
#voice-audio .controls,
#voice-audio .controls .wrapper {
    width: 56px !important;
    height: 56px !important;
    padding: 0 !important;
    border: 0 !important;
}
#voice-audio .controls {
    display: flex !important;
    align-items: center !important;
    justify-content: center !important;
}
/* 设备选择器在改版前就已经溢出了：它自己宽 118px，而外面的 .controls 只有 76px。
   药丸里更放不下，藏掉 = 固定用系统默认麦克风（一体机上没有第二个设备可选）。
   另两条是 0 高的波形占位和录音时那个 20px 的「清除」小按钮 —— 后者已经多余：
   录完音由 stop_recording().then() 那条链自动清空（见 app 里那段注释）。 */
#voice-audio select.mic-select,
#voice-audio div[data-testid="microphone-waveform"],
#voice-audio div[data-testid="recording-waveform"],
#voice-audio button[aria-label="清除"] {
    display: none !important;
}
/* 这 4 个态按钮里 gradio 自带的那个小标记（停止钮上是个 16 的靛蓝圆点）藏掉。
   它是**静态的 flex 子项**，跟我们的 ::after 并排参与 justify-content:center ——
   表现是图标被挤到圆的右边，看着像没居中（2026-09-27 放大 6 倍才看清；
   整页截图里只是一团白）。图标一律由 ::after 画。（录制钮的 ::before 不在
   这一组里：它被上面接管成麦克风的「托」了。）
   ⚠️ 这两条挂的是**伪元素**，不是那 5 个态按钮本身 —— 那几个的 display 归
      gradio 的内联切换管，一个字都不能碰（见上面那段注释）。
   ⚠️ 另一条：`.record-icon` 那个类名是**别的版本**的 gradio 才有的，4.44.1 里
      根本没有（实测 querySelector 返回 null）。当初那条 display:none 打在了
      空气上 —— 当时看到的白块其实是槽自己的底色（见 #voice-audio > label 那条），
      所以这里不再留那条规则。 */
#voice-audio button.stop-button::before,
#voice-audio button.stop-button-paused::before,
#voice-audio button.pause-button::before,
#voice-audio button.resume-button::before {
    display: none !important;
}
#voice-audio button.record-button,
#voice-audio button.stop-button,
#voice-audio button.stop-button-paused,
#voice-audio button.pause-button,
#voice-audio button.resume-button {
    font-size: 0 !important;
    /* ⚠️ margin 必须归零：gradio 给录音钮写了 margin-right:6px，56 的槽位里
       扣掉 6 就成了 50x56 —— 一个**竖着的椭圆**（2026-09-27 实测到的形态）。 */
    margin: 0 !important;
    width: 56px !important;
    height: 56px !important;
    min-width: 0 !important;
    /* 空闲态只有一个按钮，56 正好是那个圆；录制态 gradio 会把停止（可能还有
       暂停/继续）一起露出来，几个 56 并排在 56 的槽里会各自被裁掉一半 ——
       中间那个「停止」正好被裁成一条缝，**按了就停不下来**。所以让它们能收：
       flex-shrink 1 + min-width 0，几个按钮平分这 56px，都还看得见、点得到。 */
    flex: 0 1 56px !important;
    padding: 0 !important;
    border: 0 !important;
    border-radius: 50% !important;
    align-items: center !important;
    justify-content: center !important;
}
/* 空闲态：紫→蓝渐变圆 + 白麦克风。emoji 用 brightness(0) invert(1) 压成纯白剪影 ——
   直接上彩色 emoji 会跟渐变底打架。 */
#voice-audio button.record-button {
    background: linear-gradient(135deg, #8b5cf6, #3b82f6) !important;
    position: relative !important;
}
/* 麦克风用**两条伪元素画**（话筒头 + 下面那个托），不用 🎤：
   emoji 的形状和大小随平台变，而且 🎤 在所有平台上都是**斜着的手持麦**，
   放在圆的中间看着就是歪的（2026-09-27 放大 6 倍看到的形态）。
   停止钮当初就是为了同一个理由才手画方块的（见下面那条）—— 这是同一条理由的
   第二次应用。两条都绝对定位挂在按钮几何上，所以上面补了 position:relative。 */
#voice-audio button.record-button::after {   /* 话筒头 */
    content: "";
    position: absolute;
    left: 50%;
    top: 14px;
    width: 10px;
    height: 16px;
    margin-left: -5px;
    background: #fff;
    border-radius: 5px;
}
#voice-audio button.record-button::before {  /* 托：一个开口朝上的 U 形弧 */
    content: "";
    position: absolute;
    left: 50%;
    top: 29px;
    width: 16px;
    height: 9px;
    margin-left: -8px;
    border: 2px solid #fff;
    border-top: 0;
    border-radius: 0 0 8px 8px;
    background: none;
    box-sizing: border-box;
    /* gradio 自己那个 ::before 是录音时脉动的标记（靛蓝），被这条接管之后
       别再让它的动画回来 —— 一个靛蓝色块在录音时压在我们的托上面。 */
    animation: none !important;
}
/* 录制中：红色圆 + 白方块。方块用伪元素画而不是 ⏹ —— emoji 在各平台的形状/大小
   差异太大，而这个按钮是**唯一的停止入口**，不能长得像别的。 */
#voice-audio button.stop-button,
#voice-audio button.stop-button-paused {
    background: linear-gradient(135deg, #ef4444, #dc2626) !important;
}
#voice-audio button.stop-button::after,
#voice-audio button.stop-button-paused::after {
    content: "";
    width: 16px;
    height: 16px;
    background: #fff;
    border-radius: 3px;
}
/* 暂停 / 继续：同一族的浅色圆，尺寸缩小（它们只在暂停态出现，不占主视线） */
#voice-audio button.pause-button,
#voice-audio button.resume-button {
    background: rgba(239, 68, 68, .16) !important;
}
#voice-audio button.pause-button::after {
    content: "";
    width: 12px;
    height: 14px;
    border-left: 4px solid #dc2626;
    border-right: 4px solid #dc2626;
}
#voice-audio button.resume-button::after {
    content: "";
    width: 0;
    height: 0;
    border-left: 13px solid #dc2626;
    border-top: 8px solid transparent;
    border-bottom: 8px solid transparent;
    margin-left: 3px;
}

/* ---- 对话记录区：一张大圆角描边卡片 ---- */
/* 高度是内联的 height=791（写在 gr.Chatbot 上），这里只管皮。
   box-sizing 显式写成 border-box：加 1px 描边不能让外层变成 793，否则右栏那笔账
   （879 = 791 + 16 + 72）当场就错 2px。 */
#main-chatbot {
    box-sizing: border-box !important;
    border: 1px solid rgba(0, 0, 0, .10) !important;
    border-radius: 16px !important;
    overflow: hidden !important;
}

/* Gallery 自带的浮动标签（"File"），show_label=False 也照渲染，白占 29px。
   它同时是空态溢出的主因。 */
.gradio-container .chat-upload > label[data-testid="block-label"] {
    display: none !important;
}

/* ---- 空态：一个 56px 的圆「+」（照参考图重画）---- */
/* 那三段文字是**文本节点**（不是元素），CSS 选不中它们。唯一的办法是把字号
   归零让它们渲染成 0px，再用 ::after 画自己的内容。这是唯一可用的手法，
   别改成 display:none 去找父元素 —— 父元素里就装着上传按钮。
   :not(.default) 是为了避开 gradio 拖拽时那层 .wrap.default 覆盖层，
   它也匹配 .wrap，但高度是 0，会把 ::after 也变成 0 高。 */
.gradio-container .chat-upload .wrap:not(.default) {
    position: relative !important;
    min-height: 0 !important;
    padding: 0 !important;
    font-size: 0 !important;
}
/* 加号同样用 ::after 画（文字节点选不中，且「+」用文本节点渲染时基线不好对）。
   圆底 + 加号：底给到 .wrap 自己，加号是 ::after 的一条伪元素。 */
.gradio-container .chat-upload .wrap:not(.default)::before {
    content: "";
    position: absolute;
    inset: 0;
    border-radius: 50%;
    background: rgba(0, 0, 0, .06);
    pointer-events: none;
}
.gradio-container .chat-upload .wrap:not(.default)::after {
    content: "+";
    position: absolute;
    inset: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 30px;
    font-weight: 300;
    line-height: 1;
    color: #6b7280;
    /* 不吃点击：它盖在整块上传按钮上，挡住的话就点不开文件选择框了 */
    pointer-events: none;
}
/* 上传钮的每一层都要是圆的。空态那层是 .wrap + button，有图之后是网格 ——
   网格那层由下面 :has() 那条把它抻宽，圆角在展开态由 CSS 自己收回直角。
   ⚠️ 两条都要 :not(.preview)。灯箱（点缩略图弹出来的大图）**本身就是个
      button.preview**，它也在 .chat-upload 里 —— 不排除的话这两条
      (0,3,1) 会压过灯箱那条 (0,3,0) 的 100vw/100vh，把一个整屏灯箱
      裁成 56x56 的小方块（2026-09-27 实测到的形态：定位是 fixed、inset 是 0，
      尺寸却是 56x56，看着像没生效，其实是**赢了一半**）。 */
.gradio-container .chat-input-row .chat-upload,
.gradio-container .chat-input-row .chat-upload button:not(.preview),
.gradio-container .chat-input-row .chat-upload .wrap:not(.default) {
    border-radius: 50% !important;
}
.gradio-container .chat-input-row .chat-upload button:not(.preview) {
    width: 56px !important;
    height: 56px !important;
}
.gradio-container .chat-upload .icon-wrap,
.gradio-container .chat-upload svg,
.gradio-container .chat-upload .or {
    display: none !important;
}

/* ---- 有图：单行并排 + 张数徽标 ---- */
/* 这个框只有 120px 宽（输入行按 scale 分配之后的地板值），3 张并排每张只剩
   几十像素 —— 它本来就只是「哪几张待发送」的提示，看得清的地方是发出去之后
   的聊天气泡（缩略图 112px，见 .spot-strip）。 */
.gradio-container .chat-upload .gallery-container,
.gradio-container .chat-upload .grid-wrap {
    height: 100% !important;
    max-height: 56px !important;   /* 跟随药丸：104 → 56 */
    padding: 0 !important;
    overflow: hidden !important;
}
.gradio-container .chat-upload .grid-container {
    display: flex !important;
    flex-direction: row !important;
    align-items: stretch !important;
    grid-template-columns: none !important;
    grid-template-rows: none !important;
    gap: 3px !important;
    height: 100% !important;
    padding: 0 !important;
    overflow: hidden !important;
    position: relative !important;
    counter-reset: pics;
}
.gradio-container .chat-upload .grid-container > .thumbnail-item {
    flex: 1 1 0 !important;
    min-width: 0 !important;
    height: auto !important;
    max-height: none !important;
    padding: 0 !important;
    counter-increment: pics;
}
.gradio-container .chat-upload .grid-container > .thumbnail-item img {
    width: 100% !important;
    height: 100% !important;
    max-width: none !important;
    max-height: none !important;
    object-fit: cover !important;
}
/* 角上那个「清空/重选整批」图标。
   ⚠️ 这里原来写的是 `flex: 0 0 24px` —— 那是**没用的**：这货是 position:absolute
   （.grid-container 那条 relative 就是为它写的），绝对定位的元素不吃 flex。
   所以它一直按自己的 64x64 长，在 176 宽的网格上正好把**最后一格缩略图整个盖住**：
   特写里看见的「一格白框 + 右边一道蓝弧」，白框是它、蓝弧是第 3 张图从白框的
   圆角缝里漏出来的（2026-09-27 用 elementFromPoint 命中测试才确认，肉眼只会
   觉得「第 3 张图没出来」）。
   改成右上角一个小圆徽标：既留着「清掉重选」这个入口，又不吃图。 */
.gradio-container .chat-upload .grid-container > .icon-button,
.gradio-container .chat-upload .grid-container > .icon-button > div,
.gradio-container .chat-upload .grid-container > .icon-button > div > button {
    width: 22px !important;
    height: 22px !important;
    min-width: 0 !important;
    padding: 0 !important;
    margin: 0 !important;
}
.gradio-container .chat-upload .grid-container > .icon-button {
    top: 0 !important;
    right: 0 !important;
    left: auto !important;
    bottom: auto !important;
}
.gradio-container .chat-upload .grid-container > .icon-button > div > button {
    display: flex !important;
    align-items: center !important;
    justify-content: center !important;
    border: 0 !important;
    border-radius: 50% !important;
    background: rgba(17, 24, 39, .72) !important;
    color: #fff !important;
    box-shadow: 0 1px 3px rgba(0, 0, 0, .35) !important;
}
/* 徽标里那个 ✕ 也由 ::after 画。gradio 自带的是个 <svg stroke="currentColor">
   套在 .small 里，缩到 12px 之后**什么都没画出来**（特写里是个纯色圆，
   2026-09-27 实测）—— 与其去追它内部的 transform，不如按本文件一贯的做法自己画。 */
.gradio-container .chat-upload .grid-container > .icon-button .small {
    display: none !important;
}
.gradio-container .chat-upload .grid-container > .icon-button > div > button::after {
    content: "✕";
    font-size: 11px;
    line-height: 1;
    color: #fff;
}
/* 张数徽标：框太窄，缩略图并排之后光看图数不出是几张。纯 CSS 的 counter，
   不需要任何 JS。 */
.gradio-container .chat-upload .grid-container::after {
    content: counter(pics) " 张";
    position: absolute;
    right: 2px;
    bottom: 2px;
    background: rgba(183, 28, 28, .85);
    color: #fff;
    font-size: 10px;
    line-height: 1;
    padding: 2px 4px;
    border-radius: 6px;
    pointer-events: none;
}

/* 真灯箱。Gallery 自己的 .preview 是 position:absolute + height:100%，基准是
   同样 100% 高的 .image-container → 在 104px 的框里预览图只有约 44px 高
   （药丸化之后框只有 56px，更惨）。
   ⚠️ 选择器里必须带 .chat-input-row：圆钮那两条（见上面 button:not(.preview)
      那段注释）是 (0,3,1)，比 (0,3,0) 具体 —— 少挂这一层的话灯箱会被裁成
      56x56。这里是 (0,4,0)，稳赢。实测改成 fixed 之后：位置 [0,0]，尺寸 == 视口。 */
.gradio-container .chat-input-row .chat-upload .preview,
.gradio-container .chat-input-row .chat-upload .preview img {
    position: fixed !important;
    inset: 0 !important;
    width: 100vw !important;
    height: 100vh !important;
    max-width: 100vw !important;
    max-height: 100vh !important;
    z-index: 1000 !important;
    object-fit: contain !important;
    background: rgba(0, 0, 0, .9) !important;
}

/* ---------------------------------------------------------------------------
   「反馈趋势分析」报表里的 markdown 表格：撑满所在那一栏。

   为什么要写这条（用户 2026-09-29 报的「右边大量空白」的**真正来源**）：
   Markdown 里的 <table> 默认 width:auto，**按内容宽收缩**。于是一张四列的表
   在 1472px 宽的块里只占 ~350px，右边空掉 1100px —— 换成分栏也一样，每一栏
   里都只是「一张小表 + 一片空白」。2026-09-29 光把版面改成两栏并没能治它，
   是「整页截图量出来还是空一半」才回头找到这里的。

   撑满之后和紧挨在上面的「反馈记录」那个 Dataframe 观感一致（那个本来就是
   整宽的），也就是这一页里两张表终于对齐了。

   只作用于打了 .fb-report 的块（见 feedback 报表那个 gr.HTML 的 elem_classes）——
   聊天气泡、画像面板、后台其它表都不受影响。

   ⚠️ 选择器里那个 `.prose` **不是装饰，去掉就会静默失效**（2026-09-29 实测红过一次，
      表从 1472px 缩回 360px，右边空掉 1100px）。原因不在本文件里，在
      `assets/app_theme.css:128`：

          .gradio-container .fb-report table { width: auto !important;
                                               min-width: min(100%, 360px) !important; … }

      那条是**更早一轮**「紧凑报表」的写法，与本段意图正好相反（360px 就是它给的）。
      两条选择器的特异性都是 (0,2,1)、都带 !important —— 平局时**后出现的赢**，
      而主题那份 CSS 不是在 css= 串里注入的（`_APP_THEME_CSS` 全仓只有一处使用：
      拼进**登录遮罩那个 gr.HTML 的 <style>**，见本文件 :4907），它在 DOM 里
      排在 css= 串**后面** → 平局它赢 → 表缩回 360px。

      所以这里必须**主动压过**它，不能靠顺序：加一个类把特异性抬到 (0,3,1)。
      别改成 `!important` 加更多感叹号、也别去删主题那条（那条同时管着边框/内边距/
      斑马纹的紧凑观感，删了整张表会变形）；就在这条上抬特异性，一眼能看出是
      「本规则 vs 主题那条」的对抗。

      挂 `.prose` 是安全的：gr.HTML 渲染出来的 markdown 容器实测类名就是
      `prose fb-report svelte-xxxx`（探针 `probe_admin_log.py` 的 FILL_CHECK
      会把「块类名」打出来，坏了能立刻看见），而表一定在它里面。
   --------------------------------------------------------------------------- */
.gradio-container .fb-report.prose table { width: 100% !important; }

/* ===========================================================================
   移动端（≤768px）的样式**不在这里** —— 在 _BLOCKS_JS 里运行时注入。
   ===========================================================================
   别把它搬回来（2026-09-26 实测，搬回来是**静默失效**，比不存在更糟）。

   Gradio 会把 css= 串整体变换一遍，给每条选择器加前缀：
       gradio-app .gradio-container.gradio-container-4-44-1 .contain <原选择器>
   顶层那条裸 `.gradio-container`，它**额外**留一份不带前缀的副本 —— 桌面那条
   70% 就是靠这份副本生效的。但在 **@media 块里它只生成带前缀的那份**：
     · .gradio-container → 「.contain 里的 .gradio-container」。而外层容器正是
       .contain 的**祖先**（全页只有 1 个 .gradio-container，在 .contain 外面）
       → 永远匹配不上，宽度锁死在 70%。
     · .gradio-container .live2d-col / .chat-input-row 之类 → 前缀后要求
       「.contain 里还得有个 .gradio-container」→ 同样匹配不上。
     · 只有 #id 那几条（#main-chatbot / #scenic-map-frame iframe）因为 id 的
       特异性够高、目标又确实在 .contain 里，才真的生效。
   实测对照（390×844，**同一段 CSS**）：
     走 css= 串  → container 273px / maxW 70% / padL 32px；inputRow
                   scrollWidth 492 vs clientWidth 298 且 nowrap；iframe 150px
     运行时注入  → container 390px / maxW 100% / padL 8px；inputRow
                   284 == 284 且 wrap；iframe 298px
   所以移动端整段唯一可靠的位置是运行时注入（见 _BLOCKS_JS 里的 MOBILE_CSS）。
   tools/check_scenic_alignment.py 会断言这一段的实际位置，搬回来会红。 */
"""


# ===========================================================================
# 「本次游览偏好」浮层 —— 登录后弹出的那张卡（图1.png）
#
# 为什么走**服务端铺进首屏**（跟登录页同一套），而不是写进 css= 串或 _BLOCKS_JS：
#   · css= 串会被 gradio 的 CSSOM 变换加 `.contain` 前缀，@media 里的类选择器
#     静默失效（见上面那段长注释）—— 这张卡窄屏要改单列，全靠 @media；
#   · _BLOCKS_JS 注入要等 JS 跑完才有效，而浮层是登录后**立刻**要用的，
#     而且要能像 #login-overlay 那样被一段 <style> 开关。
#   · 这里的选择器全部带 #route-overlay（(1,0,0) 起），压在 gradio 的类选择器上，
#     不会出现「写了没生效」那种静默失败。
#
# ⚠️ 显示/隐藏只有两个来源：本段里的 `display:none`（不带 !important）与
#   _route_hider_js() 注入的 display 规则。本段**故意不带 !important** ——
#   带了的话，本段在文档里排在 route_hider 之后，同特异性同重要性下后写的赢，
#   浮层就永远打不开了（#login-overlay 踩过同一个坑，见 _login_hider_js 的注释）。
#
# 九个卡槽保持固定组件编号；按路线数量显示 2×2、2×3 或 3×3。
# 超过九条时切换批次，所有卡片读取当前景区的路线资料。
# ===========================================================================
_ROUTE_CSS = """
#route-overlay {
  position:fixed!important;inset:0!important;z-index:9998!important;
  display:none;margin:0!important;padding:0!important;overflow:auto;
  background:rgba(228,231,249,.84)!important;
  -webkit-backdrop-filter:blur(10px);backdrop-filter:blur(10px);
}
#rt-card {
  position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);
  width:min(1150px,94vw);max-height:92vh;overflow-y:auto;box-sizing:border-box;
  padding:40px 44px 26px!important;background:#fff;border:1px solid #e0e4f3;
  border-radius:24px;box-shadow:0 26px 70px rgba(52,57,117,.22);gap:0!important;
}
#rt-head .rt-kicker {font-size:16px;font-weight:700;letter-spacing:1px;color:#7d6ad6;}
#rt-head .rt-title {margin:10px 0 0;font-size:34px;line-height:1.25;font-weight:800;color:#232c4a;}
#rt-head .rt-sub {margin:12px 0 0;font-size:15px;line-height:1.7;color:#66718d;}
#rt-head .prose {padding:0!important;margin:0!important;}
#rt-head .prose * {max-width:none!important;}
#rt-grid {
  display:grid!important;grid-template-columns:repeat(var(--route-columns,2),minmax(0,1fr));
  gap:16px!important;margin:22px 0 0!important;min-width:0!important;
}
#rt-grid .rt-option {
  position:relative!important;display:flex;align-items:flex-start!important;justify-content:flex-start!important;
  width:100%!important;min-width:0!important;height:clamp(132px,18vh,156px)!important;
  box-sizing:border-box!important;padding:18px 18px 72px!important;
  white-space:normal!important;overflow-wrap:anywhere;overflow:hidden;text-align:left;
  line-height:1.3!important;font-size:clamp(15px,1.5vw,21px)!important;font-weight:700!important;
  color:#2b3452!important;background:#fbfbff!important;border:1.5px solid #e2e6f5!important;
  border-radius:16px!important;box-shadow:none!important;
}
#rt-grid .rt-option.hidden, #rt-grid .rt-option.hide {display:none!important;}
#rt-grid .rt-option:not(:disabled):hover {background:#f5f5ff!important;border-color:#c3c9ee!important;}
#rt-grid .rt-option.primary {
  color:#fff!important;background:linear-gradient(110deg,#8a70e7,#536fed)!important;border-color:#6f70e5!important;
}
#rt-grid .rt-option::after {
  content: var(--route-summary, "");position:absolute;left:18px;right:18px;top:54%;
  display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:3;overflow:hidden;
  color:#66718d;font-size:13px;font-weight:400;line-height:1.4;white-space:normal;
}
#rt-grid .rt-option.primary::after {color:#e6e9ff;}
#rt-grid .rt-option:disabled {color:#a1a8bc!important;background:#f8f9fc!important;border-style:dashed!important;opacity:.65;}
#rt-card-style {min-height:0!important;padding:0!important;border:0!important;}
#rt-next-batch {
  flex:none!important;align-self:center!important;width:max-content!important;min-width:0!important;
  margin:12px 0 0!important;padding:3px 8px!important;background:transparent!important;
  border:0!important;box-shadow:none!important;color:#7363bd!important;font-size:13px!important;
  text-decoration:underline!important;text-underline-offset:3px;
}
#rt-msg {min-height:0!important;margin:16px 0 0!important;}
#rt-msg .prose {padding:0!important;}
#rt-msg p {margin:0!important;font-size:14px;color:#4b5a86;}
#rt-actions {gap:20px!important;margin:22px 0 0!important;align-items:center;justify-content:flex-end;}
#rt-skip, #rt-go {
  flex:0 0 auto;width:auto!important;min-width:0!important;height:48px!important;
  padding:0 26px!important;border-radius:12px!important;font-size:16px!important;font-weight:700!important;
}
#rt-skip {background:transparent!important;border:0!important;color:#66718d!important;}
#rt-skip:hover {color:#3b4a72!important;background:#f2f4fd!important;}
#rt-go {background:linear-gradient(110deg,#8a70e7,#536fed)!important;border:0!important;color:#fff!important;}
#rt-foot {margin:14px 0 0!important;}
#rt-foot .prose {padding:0!important;text-align:right;}
#rt-foot .rt-note {font-size:12px;color:#98a0ba;}
@media(max-width:720px) {
  #rt-card {width:94vw;padding:24px 16px 18px!important;}
  #rt-head .rt-kicker {font-size:13px;}
  #rt-head .rt-title {font-size:24px;}
  #rt-head .rt-sub {font-size:13px;}
  #rt-grid {gap:8px!important;margin-top:16px!important;}
  #rt-grid .rt-option {height:132px!important;padding:12px 8px 70px!important;font-size:13px!important;border-radius:12px!important;}
  #rt-grid .rt-option::after {left:8px;right:8px;top:54px;font-size:11px;-webkit-line-clamp:4;}
  #rt-actions {gap:10px!important;justify-content:space-between;}
  #rt-skip, #rt-go {height:44px!important;padding:0 14px!important;font-size:14px!important;}
  #rt-foot .prose {text-align:center;}
}
"""


# ===========================================================================
# 登录页 —— 照设计稿「登录页.png」（1672x941）1:1 重建
# ===========================================================================
# 为什么整段 CSS 塞在 gr.HTML 的 <style> 里、而不是进上面那个 CSS 串：
#   ① CSS 串会被 gradio 过一遍 CSSOM（给每条选择器加 .contain 前缀）。@font-face
#      和 url() 都没在别处用过，过一道会不会变形没实测过 —— 塞进 <style> 就完全
#      不过那道工序（同 MOBILE_CSS 的道理，见 :2941）。
#   ② 它是**服务端直接铺进首屏 HTML** 的，不像 _BLOCKS_JS 注入的样式要等 JS 跑完，
#      所以背景图不会先闪一下纯色底。
#
# 版面怎么定死的：设计稿 1672x941，所有坐标都直接写成设计稿像素。
#   --lg-u = 「设计稿上 1px 在屏幕上等于多少 px」= min(100vw, 177.78vh) / 1672
# 于是 16:9 屏幕上 --lg-u 正好是 1 —— 与设计稿逐像素重合；别的比例等比缩放，
# 不是拉伸（拉的话标题和她的脸会变形）。941 * var(--lg-u) 是整块版式的高度，
# --lg-oy 把它垂直居中，所以 16:10 屏幕上多出来的高度上下均分，版式不漂。
#
# 窄屏（<=1179px）不进这套版式：--lg-u 会缩到 0.2 上下，整页小得没法看。
# 那个断点里把 --lg-u 钉死成 1px，于是所有 calc(N * var(--lg-u)) 自动退化成
# N px —— 尺寸全免费复用，只有「位置」需要重写成流式。
#
# ⚠️ 选择器一律用 #id。@media 块里的类选择器会被前缀化成「.contain 里还得有
#    个 .gradio-container」，永远匹配不上（见 :2945 那段注释）——
#    这张表里除了 #login-overlay 和 #lc-*/#lg-*，没有别的选择器。
_LOGIN_CSS = """
@font-face {
    font-family: "ZCOOL QingKe HuangYou";
    src: url("/file=assets/login/title.woff2") format("woff2");
    font-weight: 400; font-style: normal; font-display: swap;
}

/* 整页画布：固定全屏盖住应用本体。背景走 cover —— 背景是虚化的紫调，
   裁掉哪边都看不出；但版式**不跟着背景裁**，它按上面的等比规则走。
   ⚠️ 背景图能不能上屏，取决于 css= 里那条骨架写的是 background-color 而不是
   background 简写（简写会重置 background-image，而骨架的特异性更高）——
   见 :2243 那段注释。 */
#login-overlay {
    position: fixed; inset: 0; z-index: 9999;
    display: block; overflow: hidden;
    background: #1b2054 url("/file=assets/login/bg.jpg") center / cover no-repeat;
    --lg-u: calc(min(100vw, 177.78vh) / 1672);
    --lg-oy: calc((100vh - 941 * var(--lg-u)) / 2);
    --lc-w: calc(483 * var(--lg-u));
    --lc-pad: calc(35 * var(--lg-u));
    --lc-in: calc(var(--lc-w) - 70 * var(--lg-u));
    font-family: "Microsoft YaHei", "PingFang SC", "Hiragino Sans GB", sans-serif;
    color: #fff;
    -webkit-font-smoothing: antialiased;
}
/* 每个块都绝对定位在设计稿坐标上；gradio 给的外层内边距/边框/底色全清掉 */
#login-overlay [id^="lg-"] {
    position: absolute;
    margin: 0 !important; padding: 0 !important;
    border: 0 !important; background: none !important;
    box-shadow: none !important; min-width: 0 !important; gap: 0 !important;
}
#login-overlay [id^="lg-"] .prose { padding: 0 !important; margin: 0 !important; }
#login-overlay [id^="lg-"] .prose * { max-width: none !important; }

/* ---------- 顶栏：徽标 + 站名 ｜ 标语 ----------
   尺寸对着设计稿量的（按列扫墨迹）：徽标 x 75..110 / y 40..80（36x41 的水滴），
   站名 x 123..231（5 个字，21~22px），分隔线 ≈250，标语 x 277..391。 */
#lg-top { left: calc(75 * var(--lg-u)); top: calc(var(--lg-oy) + 40 * var(--lg-u)); }
#lg-top .lg-top-in { display: flex; align-items: center; }
#lg-top .lg-badge {
    width: calc(36 * var(--lg-u)); height: calc(42 * var(--lg-u));
    background: none; border-radius: 0;
    filter: drop-shadow(0 calc(5 * var(--lg-u)) calc(13 * var(--lg-u)) rgba(56, 78, 220, .40));
    display: flex; align-items: center; justify-content: center; flex: 0 0 auto;
}
#lg-top .lg-badge svg { width: 100%; height: 100%; }
#lg-top .lg-brand {
    margin-left: calc(12 * var(--lg-u));
    font-size: calc(22 * var(--lg-u)); font-weight: 700;
    color: #fff; line-height: 1; letter-spacing: calc(0.3 * var(--lg-u));
    white-space: nowrap;
}
#lg-top .lg-sep {
    flex: 0 0 auto; width: 1px; height: calc(20 * var(--lg-u));
    background: rgba(255, 255, 255, .34);
    margin: 0 calc(27 * var(--lg-u)) 0 calc(18 * var(--lg-u));
}
#lg-top .lg-tag {
    font-size: calc(16 * var(--lg-u)); line-height: 1;
    color: rgba(255, 255, 255, .74); white-space: nowrap;
}

/* ---------- 主标题 + 手绘下划线 + 副标题 ----------
   这一块里三个元素都**绝对定位**，不再靠 margin 串行 —— 标题带了 scaleX，
   transform 不占布局空间，用流式的话副标题的位置会跟着字体的 line box 漂。 */
#lg-hero { left: calc(61 * var(--lg-u)); top: calc(var(--lg-oy) + 130 * var(--lg-u)); }
/* 标题尺寸怎么来的（对设计稿量的，别凭感觉调）：
   设计稿标题墨迹 x 76..741 y 149..221 —— 宽 666、高 72（按列扫墨迹量的）。
   站酷庆科黄油体的墨迹高宽比是 0.98 em、字宽 0.85 em，比设计稿那种「宽扁圆体」
   窄得多；所以字号按**墨迹高**定（74px ⇔ 墨迹高 72），再用 scaleX 把宽度拉到
   666。字号要是按宽度定（98px），字会高出 33%，一行顶到副标题上。
   letter-spacing 是**负的**：这个字体的字身框留白比设计稿大得多（实测字缝
   11~12px，设计稿只有 4~8），正字距只会更散；压到 -3.8 再配 1.41 的 scaleX，
   宽度和字缝才同时对得上。字形本身对不上是已知的、用户接受过的偏离。 */
#lg-hero .lg-title {
    position: absolute; left: calc(10 * var(--lg-u)); top: calc(14.5 * var(--lg-u));
    transform-origin: 0 0; transform: scaleX(1.41);
    margin: 0 !important;
    font-family: "ZCOOL QingKe HuangYou", "Microsoft YaHei", sans-serif;
    font-weight: 400; font-size: calc(74 * var(--lg-u)); line-height: 1;
    letter-spacing: calc(-2 * var(--lg-u)); white-space: nowrap;
    background: linear-gradient(98deg, #c47cf2 0%, #9b7bf6 20%, #7ea6f8 48%,
                                        #8fd2fc 74%, #a6e9fe 100%);
    -webkit-background-clip: text; background-clip: text;
    color: #b98cf0;
    -webkit-text-fill-color: transparent;
}
/* 逗号：全角逗号自带一整个字的步进，再被 scaleX 放大，就在 山 和 慧 之间
   拉出一道 38px 的沟；设计稿上逗号是**贴着 山** 的（前 13px / 后 37px）。
   所以单独包一层、用负外边距把前面收掉。margin 是布局量，会一起被 scaleX 乘，
   所以这里按设计稿像素直接写、不用预先除掉 1.41。 */
#lg-hero .lg-title .lg-c {
    margin-left: calc(-14.2 * var(--lg-u));
    margin-right: calc(3.8 * var(--lg-u));
}
/* 手绘下划线：设计稿上是**两笔**（不是一笔连续线）——
   左笔紫色，从一个小圈（x 64..113 / y 230..251）起、向右拉到 x≈333 收尖；
   中间 x 333..500 是空的；右笔蓝色，x≈500 起 y≈231 一路平推到 x≈739 收一个上翘的钩。
   见 _LG_SQUIGGLE 里的 viewBox —— 那个 viewBox 用的是**设计稿坐标**，
   而这里的 left/top 是相对 #lg-hero（它自己落在设计稿 61,130）的，
   所以写的是 55-61 = -6 / 210-130 = 80。两块必须一起改，改了一边就对不上。 */
#lg-hero .lg-squiggle {
    position: absolute; left: calc(-6 * var(--lg-u)); top: calc(80 * var(--lg-u));
    width: calc(700 * var(--lg-u)); height: calc(50 * var(--lg-u)); overflow: visible;
}
/* 副标题：设计稿墨迹 x 76..552 y 256..274 —— 宽 476、高 19，换算下来 ≈ 21px */
#lg-hero .lg-sub {
    position: absolute; left: calc(12 * var(--lg-u)); top: calc(122 * var(--lg-u));
    margin: 0 !important;
    font-size: calc(21 * var(--lg-u)); line-height: 1;
    letter-spacing: calc(0.4 * var(--lg-u)); color: rgba(255, 255, 255, .94);
    white-space: nowrap;
}

/* ---------- 少女（从设计稿里抠出来的透明 PNG，原始尺度 504x332） ---------- */
#lg-girl {
    left: calc(156 * var(--lg-u)); top: calc(var(--lg-oy) + 274 * var(--lg-u));
    width: calc(504 * var(--lg-u));
}
#lg-girl img { display: block; width: 100%; height: auto; }

/* ---------- 三张功能卡 ---------- */
#lg-feats {
    left: calc(74 * var(--lg-u)); top: calc(var(--lg-oy) + 605 * var(--lg-u));
    width: calc(890 * var(--lg-u));
}
#lg-feats .lg-feats-in { display: flex; gap: calc(34 * var(--lg-u)); }
#lg-feats .lg-feat {
    position: relative; box-sizing: border-box;
    width: calc(274 * var(--lg-u)); height: calc(236 * var(--lg-u));
    padding: calc(26 * var(--lg-u)) calc(27 * var(--lg-u));
    border-radius: calc(24 * var(--lg-u));
    background: rgba(255, 255, 255, .10);
    border: 1px solid rgba(255, 255, 255, .28);
    -webkit-backdrop-filter: blur(calc(6 * var(--lg-u)));
    backdrop-filter: blur(calc(6 * var(--lg-u)));
}
#lg-feats .lg-fico {
    width: calc(64 * var(--lg-u)); height: calc(64 * var(--lg-u));
    border-radius: calc(18 * var(--lg-u));
    background: linear-gradient(135deg, #a9aaf4 0%, #5470ee 100%);
    display: flex; align-items: center; justify-content: center;
}
#lg-feats .lg-fico svg { width: calc(34 * var(--lg-u)); height: calc(34 * var(--lg-u)); }
/* 卡片里的三段都是拿卡 1 的墨迹逐行量的（设计稿 / 实测，行带 y）：
     标题  y712..731 x103..207(105宽) | y712..733 x102..212(111宽) → 字号 22 大了 6%
     说明1 y750..763 x104..237(134)   | y755..768 x102..236(135)  → 宽度对、位置低了 5px
     说明2 y774..787                  | y778..790                 → 行距 24（我们是 23）
   所以：标题 22→21；说明上边距 16→12（把两行整体提上去）；行距 23→24。 */
#lg-feats .lg-ftitle {
    margin-top: calc(16 * var(--lg-u));
    font-size: calc(21 * var(--lg-u)); font-weight: 700;
    line-height: 1; letter-spacing: calc(-0.3 * var(--lg-u)); color: #fff;
}
#lg-feats .lg-fdesc {
    margin-top: calc(12 * var(--lg-u));
    font-size: calc(15 * var(--lg-u)); line-height: calc(24 * var(--lg-u));
    /* 透明度是反推的：设计稿说明文字最亮的一撮相对卡底约等于白 0.70，
       我们是 0.80 —— 肉眼上就是「我们的说明偏白、偏亮」。
       （同一套算法量我们自己的 0.80 会读成 0.82，所以设计稿读到的 0.72 折 0.70。） */
    color: rgba(255, 255, 255, .70);
}
/* 箭头：设计稿墨迹 x314..330 y808..819（17x12，比高宽）。原来那个 path 是
   15.5x13 的「细高」形，怎么放大比例都不对，所以把 path 改扁了。 */
#lg-feats .lg-farrow {
    position: absolute; right: calc(14 * var(--lg-u)); bottom: calc(16 * var(--lg-u));
}
#lg-feats .lg-farrow svg { display: block; width: calc(21 * var(--lg-u)); height: calc(21 * var(--lg-u)); }

/* ---------- 登录卡 ---------- */
#login-overlay #lg-card {
    left: calc(1119 * var(--lg-u));
    top: calc(var(--lg-oy) + 234 * var(--lg-u));
    width: var(--lc-w); height: calc(450 * var(--lg-u)); box-sizing: border-box;
    background: #fbfcfe !important;
    border-radius: calc(24 * var(--lg-u));
    box-shadow: 0 calc(28 * var(--lg-u)) calc(64 * var(--lg-u)) rgba(10, 16, 60, .38) !important;
}
/* ⚠️ 只能是**直接子元素**（`>`）。写成后代选择器的话会连 #lc-tabrow / #lc-submit
   里的 <button> 一起抓成 position:absolute —— 两个页签会叠在同一格上，
   页面上就只剩一个「登录」。踩过一次。
   另外注意：这里的 left/top 是**卡内坐标**（相对 #lg-card），
   不是设计稿整页坐标 —— #lc-msg 当初写成整页坐标，落到卡片右侧外面去了。 */
#lg-card > [id^="lc-"] {
    position: absolute;
    margin: 0 !important; padding: 0 !important;
    border: 0 !important; background: none !important; box-shadow: none !important;
    min-width: 0 !important;
}
/* 两个页签。用真的 gradio Button 是为了点击能走服务端；视觉上按设计稿压平。
   设计稿上两个页签的中心在卡内 x=142 / 334.5（间距 192.5），比「整卡对半分」
   （120.75 / 362.25）窄 —— 所以这一行是**内缩 49px** 的，不是满卡宽。 */
#lc-tabrow {
    top: 0; left: calc(46 * var(--lg-u)); width: calc(385 * var(--lg-u));
    height: calc(87 * var(--lg-u)); display: flex !important;
    /* gradio 给 Row 默认带 gap:16 —— 不去掉的话两个按钮各只剩 184.5 宽，
       中心间距变成 200.5（设计稿 192.5，实测出来的）。 */
    gap: 0 !important;
}
#lc-tabrow > * { flex: 1 1 0 !important; min-width: 0 !important; }
/* 字号 23→22、字距 1→0：设计稿「登录」墨迹 x1239..1283（45 宽、两字之间空 2），
   23px + 字距 1 时实测 1236..1283（48 宽、空 3）—— 两个字各宽 1px、缝也宽 1px。
   padding-top 23 是把字**压下去**的：设计稿文字 y 278..300，中心 289 —— 在
   87px 高的行里是 55，不是行中心 43.5。gradio 的按钮是 flex 居中的，所以
   加一个上内边距就能把中心顶到 23+(87-23)/2 = 55。 */
#lc-tabrow button {
    width: 100% !important; height: 100% !important; margin: 0 !important;
    padding: calc(23 * var(--lg-u)) 0 0 0 !important;
    background: transparent !important; border: 0 !important; box-shadow: none !important;
    font-family: inherit !important; font-size: calc(22 * var(--lg-u)) !important;
    line-height: 1 !important; letter-spacing: 0 !important;
    color: #767db2 !important; font-weight: 500 !important; cursor: pointer;
}
/* 高亮条：轨道半宽（只在激活的那一半下面），上面压一条 124px 的实心条。
   哪一半由注入的 <style> 改 --lg-tab 切，见 _login_tab_js()。 */
/* 高亮条的轨道比页签行**更宽**（不是同一根）：设计稿上轨道 x1160..1361 的半幅
   = 201，而页签行半幅只有 192.5 —— 设计稿本身就不对齐，按实测的来。 */
#lc-ind { top: calc(86 * var(--lg-u)); left: calc(40.5 * var(--lg-u)); width: calc(402 * var(--lg-u)); height: calc(2.5 * var(--lg-u)); --lg-tab: 0; }
#lc-ind .lg-ind {
    position: absolute; top: 0; left: 0; width: 50%; height: 100%;
    border-radius: 99px; background: #e4e3fe;
    transform: translateX(calc(var(--lg-tab) * 100%));
    transition: transform .22s ease;
}
/* 实心条 124px（设计稿 x 1198..1321）居中在激活的那一半下面。
   颜色是量出来的：设计稿条芯 RGB(63,16,250)，比页签文字浅一点点。 */
#lc-ind .lg-ind::after {
    content: ""; position: absolute; top: 0; left: 50%;
    width: calc(124 * var(--lg-u)); height: 100%; margin-left: calc(-62 * var(--lg-u));
    border-radius: 99px; background: #3f10fa;
}
/* 两个输入框：gradio 的 textbox 换成设计稿那种圆角白底 + 左侧图标内缩 */
#lc-user { top: calc(134 * var(--lg-u)); left: var(--lc-pad); width: var(--lc-in); height: calc(60 * var(--lg-u)); }
#lc-pass { top: calc(220 * var(--lg-u)); left: var(--lc-pad); width: var(--lc-in); height: calc(60 * var(--lg-u)); }
/* 输入框内缩：设计稿上占位文字起于 x=1218、框左沿 1155 —— 即内缩 63。
   字号 17.5 是拿「用户名 / 手机号」整串的墨迹宽反推的：设计稿 1218..1340 = 123，
   字号 22 时实测 155（大了 26%）。单看墨迹高会偏大（18 vs 21），以宽度为准——
   中文字宽基本就是一个 em，宽度比高度可靠。 */
#lc-user input, #lc-user textarea, #lc-pass input, #lc-pass textarea {
    width: 100% !important; height: 100% !important; box-sizing: border-box !important;
    border: 1px solid #e8ebfa !important; border-radius: calc(14 * var(--lg-u)) !important;
    background: #fff !important; box-shadow: none !important; resize: none !important;
    padding: 0 calc(16 * var(--lg-u)) 0 calc(63 * var(--lg-u)) !important;
    font-family: inherit !important; font-size: calc(17.5 * var(--lg-u)) !important;
    line-height: calc(58 * var(--lg-u)) !important; color: #2b3057 !important;
}
#lc-pass input, #lc-pass textarea { padding-right: calc(56 * var(--lg-u)) !important; }
/* 占位色 #8d95c0 = 设计稿占位文字最暗那撮像素的实测值。判据：我们的字号也是
   17.5px 时，实测出来的芯色正好等于我们写的 CSS 色，说明这个尺寸下墨迹能压到
   本色，于是设计稿量到的芯色也可以直接当色值用（早先的 #a9aed0 浅了 28 级）。 */
#lc-user input::placeholder, #lc-user textarea::placeholder,
#lc-pass input::placeholder, #lc-pass textarea::placeholder { color: #8d95c0 !important; }
/* 图标层：盖在输入框上、默认不吃鼠标事件；只有眼睛那个按钮单独打开 */
#lc-ico {
    left: var(--lc-pad); top: calc(134 * var(--lg-u));
    width: var(--lc-in); height: calc(147 * var(--lg-u)); pointer-events: none;
}
#lc-ico .lg-ico { position: absolute; }
/* 图标落位：设计稿图标左沿 x=1180、输入框左沿 1155 → 偏移 25。
   字号按墨迹宽 20 反推（22px 时只有 16 宽）。 */
#lc-ico .lg-ico-u { left: calc(25 * var(--lg-u)); top: calc(30 * var(--lg-u)); transform: translateY(-50%); }
#lc-ico .lg-ico-p { left: calc(24 * var(--lg-u)); top: calc(116 * var(--lg-u)); transform: translateY(-50%); }
#lc-ico .lg-ico svg { display: block; width: calc(26 * var(--lg-u)); height: calc(26 * var(--lg-u)); }
#lc-ico .lg-eye {
    position: absolute; right: calc(15 * var(--lg-u)); top: calc(116 * var(--lg-u));
    transform: translateY(-50%);
    width: calc(30 * var(--lg-u)); height: calc(30 * var(--lg-u));
    display: flex; align-items: center; justify-content: center;
    pointer-events: auto; cursor: pointer;
}
#lc-ico .lg-eye svg { width: calc(24 * var(--lg-u)); height: auto; opacity: .5; }
#lc-ico .lg-eye:hover svg, #lc-ico .lg-eye.on svg { opacity: 1; }
/* 眼睛是**纯前端**的（同工程里静音圆钮那套）：gradio 的 gr.HTML 不执行 <script>，
   所以点击由 _BLOCKS_JS 里那段 document 级委托接，见那边的 .lg-eye 分支。 */
#lc-pass textarea.lg-mask { -webkit-text-security: disc; }

/* ★ 2026-09-29（用户报「密码框上有两个显示密码的眼睛，去掉一个」）：
   浏览器自己也会给 <input type=password> 画一个「显示密码」的眼睛 —— Edge/IE 是
   `::-ms-reveal`，**Chrome 不画**。这台机器的默认浏览器是 Edge（注册表
   UrlAssociations\\http\\UserChoice = MSEdgeHTM），所以游客/评审看到的是
   「设计稿那颗 .lg-eye」+「Edge 那颗」= 两个。这里把**浏览器那颗**关掉，
   留下我们这颗 —— 只有它带 .on 斜杠状态、并且和后端点击委托是配套的。

   ⚠️ 只关本卡片这一处，**不要写成全局**。同一个应用里还有两处密码框没有我们自己的
   眼睛（顶栏「修改密码」的三个框、后台「用户管理 → 新增用户」一个框），
   在那几处原生眼睛是**唯一**的显示密码入口 —— 全局关掉等于把它们的眼睛也挖了。

   ⚠️ 这条在 Chrome 里是**空操作**：Chrome 不认这个伪元素，
   getComputedStyle(input,'::-ms-reveal').display 实测返回空串（Edge 返回 block）。
   所以 Chrome 下的截图**永远看不到第二个眼睛**，别拿它当反证 —— 要复现必须用 Edge，
   见 tools/_shots/_diag_login_eyes.py 的 EDGE=1 开关。

   ⚠️ 兜底给 textarea 也写一条：Gradio 的密码框渲染成 <input> 还是 <textarea>
   实测是 <input>（`_diag_login_eyes.py` dump 过），但上面那段点击委托两种都兜了，
   这里跟着一起兜，免得哪天换成 textarea 时眼睛又回来。 */
/* ⚠️ 2026-10-01：注册页新增了第二个密码框 #lc-confirm（「再次输入密码」）。
   上面那颗自定义眼睛 .lg-eye 只认 #lc-pass，不关这条 Edge 就会画出自己那颗 ——
   注册页于是变成「密码框光秃秃、确认框有眼睛」。 */
#lc-pass input::-ms-reveal, #lc-pass input::-ms-clear,
#lc-pass textarea::-ms-reveal, #lc-pass textarea::-ms-clear,
#lc-confirm input::-ms-reveal, #lc-confirm input::-ms-clear,
#lc-confirm textarea::-ms-reveal, #lc-confirm textarea::-ms-clear {
    display: none !important;
}

#lc-submit { top: calc(336 * var(--lg-u)); left: var(--lc-pad); width: var(--lc-in); height: calc(67 * var(--lg-u)); }
#lg-card #lc-submit button {
    width: 100% !important; height: 100% !important; padding: 0 !important;
    border: 0 !important; border-radius: calc(34 * var(--lg-u)) !important;
    background: linear-gradient(100deg, #845dfd 0%, #3d70f9 100%) !important;
    color: #fff !important; font-family: inherit !important;
    font-size: calc(23 * var(--lg-u)) !important; font-weight: 700 !important;
    letter-spacing: calc(1.5 * var(--lg-u));
    box-shadow: 0 calc(12 * var(--lg-u)) calc(28 * var(--lg-u)) rgba(70, 86, 250, .40) !important;
    cursor: pointer;
}
#lg-card #lc-submit button:hover { filter: brightness(1.07); }
/* 提示语在设计稿里没有 —— 放在卡片下沿（卡高 450）和底部标语之间的空档里，不挤版面。
   left/top 都是**卡内坐标**：卡底 450，再留 10px 起排。

   ⚠️ 它在**卡片外面**、压在背景照片上，而照片这一块是偏亮的：白字 16px 上去
   几乎读不出来。2026-10-13 那次「注册成功了、用户却以为自己失败」就是这么来的 ——
   注册成功会把卡片切回登录布局，提示语随之从白卡里挪到这片照片上（同一句话在
   注册失败时却是落在白卡里的红字，看得一清二楚），于是「成功」看起来像「没反应」。
   登录失败那句「❌ 密码错误」同样落在这里，一直是这个毛病。
   所以这里给字配一层深色半透明胶囊底：底下是照片的哪一块都读得出来。

   ⚠️ 胶囊挂在 .lg-ok / .lg-err 这两个 **span** 上，不挂在 #lc-msg 上：这两个类
   只由服务端在**有话说**的时候包进去（见 _login_msg_html），消息清空时 span
   不存在，照片上也就不会留一只空胶囊。 */
#lc-msg {
    left: 0; top: calc(460 * var(--lg-u));
    width: var(--lc-w); text-align: center;
    color: #fff;
}
#lc-msg p { margin: 0 !important; font-size: calc(16 * var(--lg-u)) !important; line-height: 1.3 !important; }
#lc-msg p code, #lc-msg code { background: none !important; }
#lc-msg .lg-ok, #lc-msg .lg-err {
    display: inline-block;
    padding: calc(7 * var(--lg-u)) calc(18 * var(--lg-u));
    border-radius: calc(999 * var(--lg-u));
    background: rgba(14, 19, 55, .68);
}
#lc-msg .lg-err { color: #ffc9c9; }
#lc-msg .lg-ok  { color: #7fe3ad; }

/* ---------- 底部标语 ---------- */
/* 顶 823 → 820.5：设计稿文字墨迹 y821..834，我们 824..836，低了 2.5px。
   透明度 .80 → .86：设计稿文字峰值比背景高 99 级，我们只有 74（画面这块的底
   比设计稿亮，同样的白叠上去对比就小一截）。 */
#lg-tag { left: calc(1119 * var(--lg-u)); top: calc(var(--lg-oy) + 820.5 * var(--lg-u)); width: var(--lc-w); }
#lg-tag .lg-tag-in { display: flex; align-items: center; justify-content: center; }
#lg-tag .lg-rule { flex: 0 0 auto; width: calc(80 * var(--lg-u)); height: 1px; background: rgba(255, 255, 255, .32); }
#lg-tag .lg-tag-tx {
    margin: 0 calc(28 * var(--lg-u));
    font-size: calc(15 * var(--lg-u)); line-height: 1;
    letter-spacing: calc(1 * var(--lg-u)); color: rgba(255, 255, 255, .86);
    white-space: nowrap;
}

/* ===========================================================================
   窄屏（<=1179px）：不出设计稿那套版式，改成一列流式。
   1179 这个门槛是算出来的：--lg-u = 宽/1672，卡片宽 483*--lg-u；
   要卡片还有 348px 就得 --lg-u >= 0.72，即宽度 >= 1204。取整到 1179。
   这里把 --lg-u 钉成 1px —— 于是所有 calc(N * var(--lg-u)) 自动变成 N px，
   尺寸全部复用上面那套，只有「位置」需要重写。
   display / overflow / height 这三条**必须带 !important** —— 不是怕文档序，
   是怕特异性：css= 里那条 #login-overlay 骨架被 CSSOM 改写成
   `...gradio-container-4-44-1 .contain #login-overlay`（3 类 1 id），
   永远压过这里。见 :2243 那段注释。

   ⚠️ 而这里带上 !important 之后，就和 _login_hider_js 注入的那条
   #login-overlay{display:none!important} **同特异性 (1,0,0)、同 !important**，
   于是**文档序**成了唯一裁判 —— login_hider 排在 login_col 前，这条 media 在
   后，所以是**这条赢**：登录成功了遮罩也不退（只在 <=1179px 复现，桌面不命中
   这条 media 所以正常）。修法是把 hider 那条加到 (2,0,0)，见 _login_hider_js。
   这条注释原先写的是「hider 更晚进 head，它赢」—— 反了，别照着它推。
   =========================================================================== */
@media (max-width: 1179px) {
    #login-overlay {
        display: flex !important; flex-direction: column; align-items: center;
        /* safe center：够高时居中，不够高时退回顶端对齐 —— 不然 flex 居中 +
           overflow 会把卡片顶部裁掉且滚不上去（老版式踩过）。 */
        justify-content: flex-start; justify-content: safe center;
        height: 100vh !important; height: 100dvh !important;
        padding: 20px 16px; box-sizing: border-box; overflow: hidden !important;
        overflow-y: auto !important;
        --lg-u: 1px;
    }
    #lg-girl, #lg-feats, #lg-hero .lg-squiggle { display: none !important; }
    #lg-top { position: static !important; margin-bottom: 16px; }
    /* 窄屏不用 --lg-u（已钉成 1px），所以这里的字号是写死的，得跟着宽屏的 22 一起动 */
    #lg-top .lg-brand { font-size: 20px; }
    #lg-hero { position: static !important; text-align: center; margin-bottom: 18px; }
    /* 标题/副标题在宽屏是**绝对定位 + scaleX** 的（见上面那段），窄屏得全部还原。
       letter-spacing / .lg-c 的负边距也是照 74px 定的，30px 下会挤成一团，
       一起还原掉。 */
    #lg-hero .lg-title {
        position: static !important; transform: none !important;
        font-size: 30px !important; white-space: normal;
        letter-spacing: 0 !important;
    }
    #lg-hero .lg-title .lg-c { margin: 0 !important; }
    #lg-hero .lg-sub {
        position: static !important; margin: 8px 0 0 0 !important;
        font-size: 12.5px !important; white-space: normal;
    }
    #lg-card {
        position: relative !important; left: auto !important; top: auto !important;
        width: 100% !important; max-width: 400px;
        height: calc(378 * var(--lg-u)) !important;
        border-radius: calc(20 * var(--lg-u)) !important;
    }
    #lc-tabrow { top: 0 !important; left: 0 !important; width: 100% !important; height: calc(62 * var(--lg-u)) !important; }
    #lc-ind { top: calc(59 * var(--lg-u)) !important; left: calc(22 * var(--lg-u)) !important;
              width: calc(100% - 44 * var(--lg-u)) !important; }
    #lc-user { top: calc(84 * var(--lg-u)) !important; left: calc(22 * var(--lg-u)) !important;
               width: calc(100% - 44 * var(--lg-u)) !important; }
    #lc-pass { top: calc(152 * var(--lg-u)) !important; left: calc(22 * var(--lg-u)) !important;
               width: calc(100% - 44 * var(--lg-u)) !important; }
    #lc-ico  { top: calc(84 * var(--lg-u)) !important; left: calc(22 * var(--lg-u)) !important;
               width: calc(100% - 44 * var(--lg-u)) !important; height: calc(122 * var(--lg-u)) !important; }
    /* 输入框间距由桌面的 86px 改为 68px，图标和密码眼睛同步到中心线。 */
    #lc-ico .lg-ico-p, #lc-ico .lg-eye { top: calc(98 * var(--lg-u)) !important; }
    #lc-submit { top: calc(230 * var(--lg-u)) !important; left: calc(22 * var(--lg-u)) !important;
                 width: calc(100% - 44 * var(--lg-u)) !important; height: calc(54 * var(--lg-u)) !important; }
    #lc-msg { top: calc(300 * var(--lg-u)) !important; left: calc(22 * var(--lg-u)) !important;
              width: calc(100% - 44 * var(--lg-u)) !important; }
    #lg-tag { position: static !important; margin-top: 16px; }
}
"""

# 设计稿里那两句文案。改文案只要动这里，_LOGIN_CSS 里的坐标不用动。
_LOGIN_TAGLINE = '一座寺庙 · 一段故事 · 一次心灵之旅'
_LOGIN_SUB = '用 AI 发现更深的文化，用科技解锁更好的旅行体验'
_LOGIN_TITLE = '智游旗山，慧解万佛'

# 三张功能卡的图标（内联 SVG，不用 emoji —— 见 [[gradio-css-scoping]]）。
# 「知识图谱问答」那张是设计稿里唯一一个**这款应用没有的功能**（RAG 知识库
# 2026-09-16 已移除），换成了真实的「数字人伴游」，文案见 _LOGIN_FEATS。
_LG_ICO_CAM = ("<svg viewBox='0 0 32 32' fill='none' stroke='#fff' stroke-width='2' "
               "stroke-linecap='round' stroke-linejoin='round'>"
               "<rect x='4' y='8' width='24' height='17' rx='4'/>"
               "<path d='M11 8l2-3h6l2 3'/>"
               "<circle cx='12.5' cy='16' r='2.2'/><circle cx='20' cy='15' r='1.6'/>"
               "<path d='M7 23c3-3 5-4 7-2s4 2 7-2'/></svg>")
_LG_ICO_AVATAR = ("<svg viewBox='0 0 32 32' fill='none' stroke='#fff' stroke-width='2' "
                  "stroke-linecap='round' stroke-linejoin='round'>"
                  "<circle cx='16' cy='11' r='5.5'/>"
                  "<path d='M5 27c1.8-5.2 6-8 11-8s9.2 2.8 11 8'/>"
                  "<path d='M25.5 6.5l1.2 2.6 2.6 1.2-2.6 1.2-1.2 2.6-1.2-2.6-2.6-1.2 2.6-1.2z'/>"
                  "</svg>")
_LG_ICO_ROUTE = ("<svg viewBox='0 0 32 32' fill='none' stroke='#fff' stroke-width='2' "
                 "stroke-linecap='round' stroke-linejoin='round'>"
                 "<path d='M6 12l8-4 8 4 6-3v15l-6 3-8-4-8 4z'/>"
                 "<path d='M14 8v15M22 12v15'/>"
                 "<circle cx='17' cy='14' r='3.4' fill='#fff' stroke='none'/></svg>")
# 箭头要**扁**：设计稿墨迹 17x12，而这个 path 的墨迹是 17.2x12.4 的 viewBox 比例，
# 放到 21px 时正好落在设计稿的 314..330 / 808..819 上。
_LG_ARROW = ("<svg viewBox='0 0 24 24' fill='none' stroke='#fff' stroke-width='2.2' "
             "stroke-linecap='round' stroke-linejoin='round'>"
             "<path d='M3 12h17M13 5.8l6.2 6.2-6.2 6.2'/></svg>")
_LG_ICO_USER = ("<svg viewBox='0 0 24 24' fill='none' stroke='#9aa3c8' stroke-width='1.7' "
                "stroke-linecap='round' stroke-linejoin='round'>"
                "<circle cx='12' cy='8' r='3.6'/>"
                "<path d='M4.8 20c.9-3.7 3.7-5.8 7.2-5.8S18.3 16.3 19.2 20'/></svg>")
_LG_ICO_LOCK = ("<svg viewBox='0 0 24 24' fill='none' stroke='#9aa3c8' stroke-width='1.7' "
                "stroke-linecap='round' stroke-linejoin='round'>"
                "<rect x='4.5' y='10' width='15' height='10.5' rx='2.5'/>"
                "<path d='M8 10V7.5a4 4 0 018 0V10'/>"
                "<circle cx='12' cy='15.2' r='1.3' fill='#9aa3c8' stroke='none'/></svg>")
# 眼睛：设计稿上就是一只**素眼**，没有斜杠（早先那版自己加了道斜杠，对不上）。
# 设计稿眼睛墨迹高 15（我们 22px 时只有 13），所以下面的 css 把它放到 24。
_LG_ICO_EYE = ("<svg viewBox='0 0 24 24' fill='none' stroke='#4a5178' stroke-width='1.7' "
               "stroke-linecap='round' stroke-linejoin='round'>"
               "<path d='M2.5 12S6 5.8 12 5.8 21.5 12 21.5 12 18 18.2 12 18.2 2.5 12 2.5 12z'/>"
               "<circle cx='12' cy='12' r='3.1'/></svg>")
# 顶栏徽标：设计稿上是一个**定位水滴**（圆头、下收成尖，中间一个白圈），
# 不是圆角方块 —— 早先那版做成了「紫色圆角方块 + 相机图标」，形状完全对不上。
# 徽标本体没有背景色/投影了，形状由这个 path 决定（投影改成按 alpha 走的 drop-shadow）。
_LG_ICO_BRAND = (
    "<svg viewBox='0 0 36 42' fill='none' aria-hidden='true'>"
    "<defs><linearGradient id='lgpin' x1='0' y1='0' x2='0' y2='1'>"
    "<stop offset='0' stop-color='#9b86fb'/><stop offset='1' stop-color='#5762e8'/>"
    "</linearGradient></defs>"
    "<path d='M18 1.6C8.9 1.6 1.6 8.9 1.6 18c0 12.6 16.4 22 16.4 22s16.4-9.4 16.4-22"
    "C34.4 8.9 27.1 1.6 18 1.6z' fill='url(#lgpin)'/>"
    "<circle cx='18' cy='17.6' r='6.3' stroke='#fff' stroke-width='3.2'/></svg>")
# 手绘下划线：设计稿上是**两笔**，照着描的，不是现成字体。
#   viewBox 直接用设计稿坐标（见 #lg-hero .lg-squiggle 的 left/top，一起改）。
#   第一笔（紫，粗 2.8）：从 (333,234) 一路向左，y 缓缓降到 246 —— 设计稿上它是
#       往左下斜的；到 x≈128 折进小圈：探到 (70,250) 一带再收上来，绕一圈结束在 (113,237)。
#       ⚠️ 小圈是**挂在线的下方**的（设计稿 y 230..251，线的中心在 240 上下）；
#       早先那版把小圈整个画在线的**上方**，看着像个气球，和设计稿不是一回事。
#   第二笔（蓝，粗 2.1）：从 (500,232) 起几乎水平往右，中间在 x≈710 微微下探到 234
#       再抬起来，到 x≈741 收一个上翘的钩。
#   两笔之间 x=333..500 在设计稿上是**空的**，别好心连起来。
_LG_SQUIGGLE = (
    "<svg class='lg-squiggle' viewBox='55 210 700 50' fill='none' aria-hidden='true'>"
    "<path d='M333 234C300 236 250 239 212 240C180 241 152 243 132 245"
    "C110 248 88 252 74 251C62 250 58 244 63 239C69 235 82 234 92 236"
    "C100 237.5 106 238.5 110 241' stroke='#b286f2' stroke-width='2.8' "
    "stroke-linecap='round'/>"
    "<path d='M500 232C545 231 600 230 650 230C688 230 708 235 722 233"
    "C731 231.5 737 225 741 227' stroke='#6f9ceb' stroke-width='2.1' "
    "stroke-linecap='round'/></svg>")

# 三张功能卡：(图标, 标题, 第一行, 第二行)
_LOGIN_FEATS = (
    (_LG_ICO_CAM,    'AI实时导览',   '看图识景，智能讲解',   '让每一处风景都有故事'),
    (_LG_ICO_AVATAR, '数字人伴游',   '拟真形象口型同步',     '语音问答随问随答'),
    (_LG_ICO_ROUTE,  '个性化路线规划', '根据兴趣智能推荐路线', '轻松玩转旗山万佛寺'),
)


def _login_feats_html():
    out = ["<div class='lg-feats-in'>"]
    for ico, title, d1, d2 in _LOGIN_FEATS:
        out.append("<div class='lg-feat'>"
                   "<div class='lg-fico'>%s</div>"
                   "<div class='lg-ftitle'>%s</div>"
                   "<div class='lg-fdesc'>%s<br>%s</div>"
                   "<div class='lg-farrow'>%s</div>"
                   "</div>" % (ico, title, d1, d2, _LG_ARROW))
    out.append('</div>')
    return ''.join(out)


def _login_tab_js(mode):
    """切页签：返回 #lc-ind 的内容 —— 会滑动的轨道 + 一小段 <style>。

    高亮靠**两条并行的路**，哪条能跑通都行（都跑通时结论一致，不打架）：
      · gr.update(variant=...) 让按钮带上 .primary / .secondary —— 不依赖 DOM 结构；
      · 注入的 <style> 用 button:nth-of-type() 选 —— 不依赖 variant 更新是否被支持。
    gradio 4.44.1 里 Button 的 variant 更新没实测过，而「往 gr.HTML 塞 <style>」
    是这个工程跑了很久的手法（login_hider / admin_tab_hider 都是它），所以两条都留。
    """
    reg = (mode == 'register')
    on_n, off_n = (2, 1) if reg else (1, 2)
    on_id, off_id = ('lc-tab-reg', 'lc-tab-login') if reg else ('lc-tab-login', 'lc-tab-reg')
    return (
        "<div class='lg-ind'></div>"
        "<style>#lc-ind{--lg-tab:%d}"
        "#lc-tabrow button:nth-of-type(%d),#%s,#%s button"
        "{color:#1d05ef!important;font-weight:700!important;background:transparent!important}"
        "#lc-tabrow button:nth-of-type(%d),#%s,#%s button"
        "{color:#767db2!important;font-weight:500!important;background:transparent!important}"
        "</style>" % (1 if reg else 0, on_n, on_id, on_id, off_n, off_id, off_id)
    )


# 提交钮文案。2026-09-29 按用户要求去掉末尾的「→」。
# ⚠️ 去掉箭头之后 `#lc-go` 的文案与页签钮 `#lc-tab-login` **完全相同**（都是「登录」），
#   而 `#lc-tab-login` 在 DOM 里排在前面。任何「在 #login-overlay 里按文案找提交钮」
#   的老写法（`=== '登录'` / `includes('登录')`）从这一刻起会**静默点到页签上** ——
#   点了什么都不提交，表现是「登录没成功」。一律用 id `#lc-go` 取，别按文字。
_VISITOR_FEATURE_CSS = """
/* ===================== 注册模式 =====================
   五个字段排在普通文档流里，顺序 = 构造顺序（见那段 gr.Textbox 的注释）：
   账号 → 手机号 → 邮箱 → 密码 → 再次输入密码。

   为什么整体退回流式：登录模式的版式是**绝对定位**的（#lc-user{top:134} 等，
   坐标按设计稿逐个手算）。多两个框就要再算两组坐标，而窄屏还有另一套 ——
   退回流式之后桌面和手机共用同一套，加字段不用再动坐标。

   :has(#lc-register:not(.hide)) 就是模式开关：#lc-register 这个 Column 只在
   注册时 visible，gradio 给隐藏组件挂 .hide，于是这一整段只在注册模式生效。 */
/* min-height 是**兜底**，不是目标高度：五个框 + 页签 + 按钮实测约 470px，
   给到 500 是留一点余量。写大了（试过 560）卡片会在按钮底下空出一大块，
   桌面和手机都是。 */
#lg-card:has(#lc-register:not(.hide)) {
  height:auto!important; min-height:500px; padding:22px!important; gap:14px!important;
}
#lg-card:has(#lc-register:not(.hide)) > [id^="lc-"] {
  position:relative!important; top:auto!important; left:auto!important;
  width:100%!important; margin:0!important; flex:none!important;
}
#lg-card:has(#lc-register:not(.hide)) #lc-tabrow { height:52px!important; }
#lg-card:has(#lc-register:not(.hide)) #lc-tabrow button { padding:0!important; font-size:20px!important; }
/* 高亮条和那层装饰图标都收掉。图标层尤其要收：它是绝对定位盖在
   #lc-user/#lc-pass 上的，而注册模式已经把这两个框挪进了普通流，
   不收就会飘到别的框上面去。 */
#lg-card:has(#lc-register:not(.hide)) #lc-ind,
#lg-card:has(#lc-register:not(.hide)) #lc-ico { display:none!important; }

/* 五个框同一种盒子。原先账号/密码是「圆角白底 + 左侧内缩 63px」，手机号/邮箱
   是 gradio 默认的「标签在上、框在下」，两套观感摞在一起就是「排版乱」；
   而且左边距一边 63 一边 0，左边缘对不齐。这里全部按账号那个样式统一。 */
#lg-card:has(#lc-register:not(.hide)) #lc-user,
#lg-card:has(#lc-register:not(.hide)) #lc-pass,
#lg-card:has(#lc-register:not(.hide)) #lc-confirm,
#lg-card:has(#lc-register:not(.hide)) #lc-phone,
#lg-card:has(#lc-register:not(.hide)) #lc-email {
  height:52px!important; min-height:52px!important; flex:none!important;
}
#lg-card:has(#lc-register:not(.hide)) #lc-user input,
#lg-card:has(#lc-register:not(.hide)) #lc-user textarea,
#lg-card:has(#lc-register:not(.hide)) #lc-pass input,
#lg-card:has(#lc-register:not(.hide)) #lc-pass textarea,
#lg-card:has(#lc-register:not(.hide)) #lc-confirm input,
#lg-card:has(#lc-register:not(.hide)) #lc-confirm textarea,
#lg-card:has(#lc-register:not(.hide)) #lc-phone input,
#lg-card:has(#lc-register:not(.hide)) #lc-phone textarea,
#lg-card:has(#lc-register:not(.hide)) #lc-email input,
#lg-card:has(#lc-register:not(.hide)) #lc-email textarea {
  width:100%!important; height:52px!important; box-sizing:border-box!important;
  border:1px solid #e8ebfa!important; border-radius:14px!important;
  background:#fff!important; box-shadow:none!important; resize:none!important;
  /* 左右都是 16：桌面那个 63 是给装饰图标留的内缩，注册模式图标已收，
     再留着会让五个框的文字都比框靠右一截。 */
  padding:0 16px!important; font-family:inherit!important;
  font-size:16px!important; line-height:50px!important; color:#2b3057!important;
}
#lg-card:has(#lc-register:not(.hide)) #lc-user input::placeholder,
#lg-card:has(#lc-register:not(.hide)) #lc-user textarea::placeholder,
#lg-card:has(#lc-register:not(.hide)) #lc-pass input::placeholder,
#lg-card:has(#lc-register:not(.hide)) #lc-pass textarea::placeholder,
#lg-card:has(#lc-register:not(.hide)) #lc-confirm input::placeholder,
#lg-card:has(#lc-register:not(.hide)) #lc-confirm textarea::placeholder,
#lg-card:has(#lc-register:not(.hide)) #lc-phone input::placeholder,
#lg-card:has(#lc-register:not(.hide)) #lc-phone textarea::placeholder,
#lg-card:has(#lc-register:not(.hide)) #lc-email input::placeholder,
#lg-card:has(#lc-register:not(.hide)) #lc-email textarea::placeholder { color:#8d95c0!important; }
/* 手机号和邮箱在 #lc-register 这个 Column 里，间距与卡片其它间距取同一个值，
   否则五个框看起来是「四段等距 + 中间一段更紧」。 */
#lg-card:has(#lc-register:not(.hide)) #lc-register { gap:14px!important; }
#lg-card:has(#lc-register:not(.hide)) #lc-submit { height:54px!important; }
#lg-card:has(#lc-register:not(.hide)) #lc-msg { color:#912c39!important; }
/* 注册模式下 #lc-msg 跟着卡片退回普通流、落在**白卡里面**（登录模式它在卡外面、
   压着背景照片，见上面 #lc-msg 那段）。所以那套「浅色字 + 深色胶囊」在这儿既不
   需要也不好看：胶囊去掉，颜色换成白卡上读得清的深色一套。

   ⚠️ 上面那条不带类的规则**是兜底，别删**：万一以后有人往 login_msg 里写了句
   没包 span 的话，在白卡上它至少是红的、看得见，而不是白字白底。
   真正决定成败颜色的是下面这两条 —— 原来只有上面那一条不分青红皂白的
   color:#912c39!important，于是「✅ 注册成功，请登录」也被画成错误红，
   用户正是照着这个颜色判断自己注册失败的。 */
#lg-card:has(#lc-register:not(.hide)) #lc-msg .lg-ok,
#lg-card:has(#lc-register:not(.hide)) #lc-msg .lg-err {
    padding:0!important; background:none!important;
}
#lg-card:has(#lc-register:not(.hide)) #lc-msg .lg-ok  { color:#1f8a4c!important; }
#lg-card:has(#lc-register:not(.hide)) #lc-msg .lg-err { color:#c0392b!important; }
#main-tabs > .tab-nav { flex-wrap:wrap!important; overflow:visible!important; }
#main-tabs > .tab-nav button { min-height:44px; white-space:nowrap; }
#visitor-feedback-tab .feedback-card { display:flex !important; flex-wrap:nowrap !important; align-items:center !important; gap:10px !important; }
/* 上面那条 display:flex!important 会盖掉 gradio 给隐藏组件打的 .hide{display:none}，
   于是「本页没填满 page_size」时，多出来的空卡片会露成一条空栏加三个点赞按钮。
   全站列表每页正好 10 条（2400/10）所以一直没露;景点评论区一开始就是空的，必现。
   多一个类名提高特异性 + !important 才能压回去。 */
#visitor-feedback-tab .feedback-card.hide { display:none !important; }
#visitor-feedback-tab .feedback-comment { flex:1 1 0 !important; min-width:0 !important; white-space:pre-wrap !important; text-align:left !important; justify-content:flex-start !important; overflow-wrap:anywhere; padding:18px !important; font-size:18px !important; line-height:1.8 !important; font-weight:400 !important; color:#000 !important; background:#fff !important; border:1px solid #e4e4e8 !important; box-shadow:none !important; }
#visitor-feedback-tab .feedback-comment:hover { background:#f8f8fa !important; border-color:#c7c7cf !important; }
#visitor-feedback-tab .feedback-detail article p { font-size:18px; line-height:1.8; color:#000; }
#visitor-feedback-tab .feedback-detail article b { color:#000; }
#visitor-feedback-tab .feedback-actions { flex:0 0 auto !important; width:auto !important; min-width:0 !important; display:flex !important; flex-wrap:nowrap !important; gap:4px !important; }
#visitor-feedback-tab .feedback-actions button { flex:0 0 40px !important; min-width:40px !important; width:40px !important; height:40px; padding:0 !important; font-size:20px !important; }
@media(max-width:480px) { #visitor-feedback-tab .feedback-card { gap:4px !important; } #visitor-feedback-tab .feedback-comment { padding:10px !important; } }
#visitor-feedback-tab .review-card { padding:16px; border:1px solid #d9dae1; border-radius:12px; margin:12px 0; overflow-wrap:anywhere; }
#visitor-feedback-tab textarea { font-size:16px; }
/* 「选择景点」下方、评论列表上方的评价汇总。样式全部挂在 #visitor-feedback-tab 下 ——
   gr.HTML 的 elem_id 只用来定位，不要拿它当样式钩子（会和里面那个 div 叠两层）。 */
/* 景点评价汇总的字号、间距和评分条统一放大 20%。 */
#visitor-feedback-tab .spot-summary { font-size:16.8px; margin:14.4px 0; padding:19.2px; border:1.2px solid #d9dae1; border-radius:14.4px; background:#fafbff; }
#visitor-feedback-tab .spot-summary-head { font-weight:600; margin-bottom:9.6px; }
#visitor-feedback-tab .spot-summary-stats { display:flex; align-items:baseline; gap:12px; flex-wrap:wrap; margin-bottom:9.6px; }
#visitor-feedback-tab .spot-summary-avg { font-size:33.6px; font-weight:700; color:#2b3057; line-height:1; }
#visitor-feedback-tab .spot-summary-stars { color:#f0b429; font-size:18px; letter-spacing:1.2px; }
#visitor-feedback-tab .spot-summary-total { color:#5a6070; font-size:15.6px; }
#visitor-feedback-tab .spot-summary-empty { color:#8d95c0; font-size:15.6px; }
/* 半星分布条限宽，标签保留小数所需的宽度。 */
#visitor-feedback-tab .spot-summary-bars { max-width:504px; }
#visitor-feedback-tab .spot-summary-row { display:flex; align-items:center; gap:9.6px; font-size:15.6px; }
#visitor-feedback-tab .spot-summary-star { flex:0 0 56px; color:#5a6070; white-space:nowrap; }
#visitor-feedback-tab .spot-summary-bar { flex:1 1 auto; height:9.6px; background:#e8ebfa; border-radius:4.8px; overflow:hidden; }
#visitor-feedback-tab .spot-summary-bar i { display:block; height:100%; background:#f0b429; }
#visitor-feedback-tab .spot-summary-num { flex:0 0 33.6px; text-align:right; color:#5a6070; }
/* Gradio 4.44 virtual tables overwrite their inline height while scrolling.
   Bound the actual viewport, not the surrounding tab or the virtual row spacer. */
.stable-dataframe .table-wrap { height:360px !important; min-height:360px !important; max-height:360px !important; flex:0 0 360px !important; overflow:hidden !important; }
.stable-dataframe .table-wrap > table.table { height:100% !important; overflow:auto !important; overscroll-behavior:contain; }
#scenic-site-photos img {object-fit:contain!important;}
#scenic-site-photos .preview img {max-width:100%!important;max-height:100%!important;object-fit:contain!important;}
@media(max-width:640px) {
  #main-tabs > .tab-nav { display:grid!important; grid-template-columns:repeat(2,minmax(0,1fr)); gap:6px!important; }
  #main-tabs > .tab-nav button { width:100%!important; margin:0!important; padding:10px 4px!important; }
  #visitor-feedback-tab { padding:12px!important; }
  #lg-card:has(#lc-register:not(.hide)) { min-height:500px; flex-shrink:0!important; }
}
"""

_LOGIN_TAB_LABEL = {'login': '登录', 'register': '注册'}


def _login_msg_html(text, ok=None):
    """登录卡那句提示语。**颜色全靠 .lg-ok / .lg-err 这两个 span 带。**

    2026-10-13 修：这两个类原先只在 CSS 里定义、**全项目没有一处写出来过**，
    于是「成功」和「失败」看上去一模一样 —— 登录模式下都是裸的白字，注册模式下
    都被 :has(...) 那条规则按错误红染成 #912c39。用户注册成功后看到一句红字，
    判断自己失败了，再注册一次得到「用户已存在」。span 同时带来那层深色胶囊底
    （见 CSS 里 #lc-msg 那段），让字压在背景照片上也读得出来。

    ⚠️ 空字符串**不**包 span：清空消息（登出、复位）时得让 #lc-msg 什么都不剩，
    否则照片上会挂着一只空胶囊。所以 `''` 原样传进来就行。
    ok 为 None 时按文案里的 ✅/❌ 认；两边都没有按失败算（红字）。
    """
    text = (text or '').strip()
    if not text:
        return ''
    if ok is None:
        ok = text.startswith('✅')
    return '<span class="%s">%s</span>' % ('lg-ok' if ok else 'lg-err', _html.escape(text))

# 点到配图标题（<a href="#spot-focus=景点名">）时跳到「景区地图」并定位。
#
# ⚠️ 这段挂在 Blocks(js=...) 上，是**整个项目里唯一真正会执行的父窗口 JS**。
# 对比之下，gr.HTML 里的 <script> 在 gradio 4.44.1 **永远不执行**（项目里
# _admin_tab_js / _login_hider_js 两处就是这么死的，看起来在工作其实没跑）。
# 别把这段挪进 gr.HTML。
#
# 机制：capture 阶段的委托 —— 气泡是聊天记录重绘时重新生成的，绑在元素上的
# 监听器会随重绘丢掉，绑在 document 上就不会。
#
# 两个绕不开的时序/安全约束：
#   · **先切 tab、后 focusOn**：tab 面板是 display:none 而不是销毁，隐藏状态下
#     地图算出来的像素位置是偏的。地图自己挂了 ResizeObserver + 定时
#     invalidateSize，显现之后会补正，所以那 180ms 是必要的等待。
#   · **整段必须 try/catch**：这里抛异常会中断 gradio 的前端挂载 —— 比静默
#     失效更糟，整个页面都点不动。
#
# 「跳转失败」是**可接受的降级**：标题仍看得见、图仍点得开放大，只是没跳过去。
# tools/_shots/probe_spotlink.py 会实测这一条。
_BLOCKS_JS = r"""
() => {
  const PREFIX = '#spot-focus=';
  document.addEventListener('click', (ev) => {
    try {
      const el = ev.target;
      const a = (el && el.closest) ? el.closest('a[href^="#spot-focus="]') : null;
      if (!a) return;
      // 拦掉浏览器默认的「改 location.hash」—— 那会让页面滚到锚点、并在
      // 地址栏里留下 #spot-focus=大雄宝殿 这种垃圾。探针会断言 hash 没变。
      ev.preventDefault();
      const name = (a.dataset && a.dataset.spot)
        || decodeURIComponent((a.getAttribute('href') || '').slice(PREFIX.length));
      if (!name) return;
      const btn = document.querySelector('#scenic-map-tab-button');
      if (btn && btn.getAttribute('aria-selected') !== 'true') btn.click();
      // Tab selection can refresh srcdoc after the server returns updated content.
      // Apply focus once per iframe instance while that refresh settles.
      let attempts = 0, focusedWindow = null;
      const focusWhenReady = () => {
        try {
          const frame = document.querySelector('#scenic-map-frame iframe');
          const win = frame && frame.contentWindow;
          // 同源 srcdoc iframe，focusOn 是地图里的函数声明，挂在它的 window 上。
          if (win && win !== focusedWindow && typeof win.focusOn === 'function') {
            win.focusOn(name, true);
            focusedWindow = win;
          }
        } catch (e) { console.warn('[spot-link] 地图定位失败', e); }
        if (++attempts < 20) setTimeout(focusWhenReady, 250);
      };
      setTimeout(focusWhenReady, 180);
    } catch (e) { console.warn('[spot-link]', e); }
  }, true);

  // -------------------------------------------------------------------------
  // 移动端（≤768px）样式表。
  //
  // **为什么必须在这里注入，不能写进 css= 串**（2026-09-26 实测，别再搬回去）：
  // Gradio 会把 css= 串变换一遍，给每条选择器加前缀
  //     gradio-app .gradio-container.gradio-container-4-44-1 .contain <原选择器>
  // 顶层那条裸 `.gradio-container` 它**额外**留一份不带前缀的副本（桌面那条
  // 70% 就靠这份副本活着），但**在 @media 块里只生成带前缀的那份**。于是：
  //     · .gradio-container → 「.contain 里的 .gradio-container」。而外层容器
  //       恰恰是 .contain 的**祖先**（全页只有 1 个 .gradio-container，在
  //       .contain 外面）→ 永远匹配不上，宽度锁死 70%。
  //     · .gradio-container .live2d-col / .chat-input-row 之类 → 前缀后要求
  //       「.contain 里还得有个 .gradio-container」→ 同样匹配不上。
  //     · 只有 #id 那几条（#main-chatbot / #scenic-map-frame iframe）因为 id
  //       特异性够高、目标又确实在 .contain 里，才真的生效。
  // 实测对照（390×844，**同一段 CSS**）：
  //     走 css= 串  → container 273px / maxW 70% / padL 32px；inputRow
  //                   scrollW 492 / clientW 298 且 nowrap；iframe 150px（三条全死）
  //     运行时注入  → container 390px / maxW 100% / padL 8px；inputRow
  //                   284 == 284 且 wrap；iframe 298px（三条全活）
  // 代价是移动端版式依赖这段 js 跑起来。可接受：js 挂掉时是版式退回旧样子，
  // 不是数据损坏；而且这里和 --map-h 共用同一条命，坏了一起坏、看得见。
  //
  // ⚠️ 下面这段 CSS 是**模板字面量**：里面**不能出现反引号和美元花括号**，
  //    否则整个 js 串解析失败，Gradio 的前端挂载会断（比静默失效更糟）。
  // -------------------------------------------------------------------------
  const MOBILE_CSS = `
@media (max-width: 768px) {
  /* 70% 宽是桌面为了居中留白，手机上等于白扔 30% 的屏幕（实测 390 → 273）。 */
  .gradio-container {
    width: 100% !important;
    max-width: 100% !important;
    padding-left: 8px !important;
    padding-right: 8px !important;
  }

  /* Live2D：本页唯一的功能性修复。窄屏下两栏上下摞，左栏独占一行 →
     不再被右栏的高度拉伸，.live2d-wrap 塌成内容高度，iframe 掉回浏览器
     默认的 150px（实测 150）。所以这里必须给固定高度，并把桌面那条
     flex-grow:1 反掉 —— 它管的「两栏下边界严格对齐」只在桌面成立（见
     css 串 :1985 那段注释）。300px：够看清人物半身，又给聊天框留出位置。 */
  .gradio-container .live2d-col { flex-grow: 0 !important; }
  .gradio-container .live2d-wrap {
    flex: 0 0 auto;
    height: 300px;
  }

  /* 聊天框：内联 height:620px 靠 !important 压（Gradio 把 id 和内联 style
     写在同一个元素上，已验证）。58vh 给下面的输入行和设置留位置。 */
  #main-chatbot {
    height: 58vh !important;
    height: 58dvh !important;      /* 认 dvh 的浏览器赢，不认的留在 vh */
  }

  /* 药丸在窄屏**仍然是一行**，只把固定件收小一点、间距收紧。
     2026-09-26 药丸化之前这里靠 flex-wrap 折成两行的理由是「四个成员 min-width
     合计 492px 放不下」；现在五个成员合计 308px，折行的理由没了，而药丸一折行
     就不成其为药丸。所以改回 nowrap，靠收尺寸而不是折行来适配。
     尺寸账（360px 屏，可用宽约 316）：56(上传) + 88(输入下限) + 56(麦克风)
     = 200，加 2×6 的间距 12、药丸左右内边距 12、描边 2 = 226 ≤ 316 ✅，
     余下 90px 全给输入框。2026-09-27 条里只剩三个成员之后余量更大，
     低于 360 都还放得下，而 360 已经是最窄的受测机型。
     ⚠️ 桌面那条 flex-shrink:0 保留不动：它才是防固定件被压成 0 宽的那一条。 */
  .gradio-container .chat-input-row {
    flex-wrap: nowrap !important;
    gap: 6px !important;
    padding: 0 6px !important;
    height: 72px !important;
  }
  /* ⚠️ 别在这儿补 min-width:0 / flex-basis:auto / width:100% 去「让药丸在手机上填满」。
     窄屏这里什么都不用写：桌面那条 884 的硬宽已经被 @media (min-width: 1400px)
     挡在门外了，列和行都没被我们碰过。多写一条就是把一个我们造的 flex 值
     顶到 gradio 自己那套上 —— 实测会把列压到 258px、药丸横向溢出 92px。 */
  /* ⚠️ 「+」和麦克风在窄屏**故意保持桌面的 56px**，不收小 —— 这是量出来的结论，
     不是懒得改。两个原因：
       1. 收不动。桌面那两条写在 css= 串里，gradio 会给它们生成一份带
          .contain 前缀的高优先级副本（实测 (1,3,1)，压过运行时这份 (0,1,0)）。
          压不赢的后果不是「没生效」，而是**半生效**：宽度收成 48、高度仍是 56，
          「+」变成一个 48x56 的**椭圆**（2026-09-27 手机上实测到的形态）。
       2. 不用收。360 屏可用 316：56+88+56 加 2 个 6px 间距 = 212，放得下。
          （那个 88 是输入框的收缩下限，写在 user_input 的 min_width 上；
            原来写 120 时下限 336 > 316，实测横向溢出 14px —— 见那条的注释。）
     ⚠️ 这里**曾经**还有两条收发送(44)/清空(24)的规则，2026-09-27 删掉了：
        · 发送改成与麦克风**同槽同尺寸 56** —— 收成 44 的话，打字/删字之间
          输入框会左右跳 12px；
        · 清空整条收起来了（display:none），尺寸写多少都没意义。
     删掉它们的另一个后果要想清楚：窄屏现在**没有任何一条**覆盖 .pill-btn 的尺寸，
     桌面那份原样生效。以后要再收，得重新验一遍「运行时注入压不压得住
     .contain 那份」这件事（就是上面第 1 条）。 */

  /* 输入框在窄屏要能继续缩：它的 min-width 是 gradio 写的**内联**值
     min(88px, 100%)（那个 88 就是 user_input 的 min_width），
     不压掉的话药丸在窄屏会横向顶出去。
     高度不用在这条里写 —— 桌面那条 56px 是药丸的一部分，窄屏照用（药丸的
     高度两边都是 72，窄屏两栏上下摞，不存在「和右栏对齐」那笔账）。
     ⚠️ 上面这两处原来写成带反引号的代码体 ——**反引号会让整个模板字面量提前收尾**，
     _BLOCKS_JS 整段解析失败（Chrome 抛 SyntaxError: Invalid or unexpected token），
     移动端样式、景点跳转、静音圆钮、缩略图展开**全都静默失效**。
     所以这段 CSS 里**一个反引号都不许出现**（美元符号紧跟花括号同理）。 */
  .gradio-container .chat-input-row .guide-input {
    min-width: 0 !important;
    height: 56px !important;
  }
  .gradio-container .chat-input-row .guide-input textarea { height: 56px !important; }

  /* 登录遮罩在窄屏的版式**不在这里** —— 在 _LOGIN_CSS 末尾那条
     @media (max-width: 1179px) 里。2026-09-28 换设计稿前这里是两条
     .login-overlay / .login-card 的规则，那条 .login-overlay 连
     「顶部被裁且滚不上去」的注释一起作废了：现在是 #id 选择器 + 服务端铺进
     首屏，比这里注入得早、也不会被 gradio 前缀化。别再往这加。 */

  .header h1 { font-size: 1.35em; }
  .top-bar { padding: 8px 12px; }

  /* 地图 iframe 高度：由下面的 --map-h 量出来写进 :root；这条是 js 量的
     那半没跑出来时的兜底值。 */
  #scenic-map-frame iframe { height: var(--map-h, 806px) !important; }
}

/* ========== tab 栏改顶部横排：只在 ≤640px 生效 ==========
   桌面是 198px 宽的**左侧竖排导轨**（两个按钮各 108×955，文字折两行），
   那是既定版式，1280/1680 下都靠它。窄到某个程度导轨会被压塌：
   实测 390 下只剩 64px 宽，两个按钮被挤成上下两条 64×824 / 64×803 的细柱，
   「景区地图」的**文字**画在 y=1364，而视口只有 844、整页最多也只能滚 1078px
   —— 要滚到页面底部才看得见第二个页面的入口，等于没有入口。
   改法：.tabs 转 column（导航条在上、内容面板在下），.tab-nav 恢复 row 并
   撑满宽度，按钮取消被拉伸的高度、均分整行。实测 390：nav 374×42，两个按钮
   各 187×42，「景区地图」文字中心 y=179，落在首屏内，且 elementFromPoint
   直接命中它本身（CDP 真鼠标点得中）。42px 是触摸目标的可用下限，别改小。

   ⚠️ 为什么是 640 而不是跟着上面那个 768：把导航条从那一行里挪走，内容面板
   就从 ~554px 涨到整宽 752px，于是**数字导游页的那两栏会从「上下摞」翻成
   「左右并排」**，聊天框被挤到 350px（768 实测）—— 那违背了用户选定的
   「固定高度堆在上面」，也把桌面导轨本来该有的版式搅了。768 保持原样。
   注意桌面导轨在 1280 下「景区地图」也在 y=1233、视口只有 900，即桌面用户
   本来就要滚一下才看得见它 —— 那是导轨版式的固有属性，不是本次要修的东西。
   这里只治「导轨被压塌成竖排细柱」这个新病灶，所以门槛取在压塌之前。 */
@media (max-width: 640px) {
  .gradio-container .tabs { flex-direction: column !important; }
  .gradio-container .tab-nav {
    flex-direction: row !important;
    width: 100% !important;
    height: auto !important;
    align-items: stretch !important;
  }
  .gradio-container .tab-nav button {
    height: auto !important;
    flex: 1 1 0 !important;
    padding: 10px 8px !important;
    white-space: nowrap !important;
  }

  /* ---- 顶栏：照 移动端顶栏.jpg（2800x1280）复刻，比例全部折成 vw ----
     折算基准是「图片宽 2800 = 视口宽」，所以任意机宽都等比，不必逐档调。
     设计稿实测：
       面板   左右外边距 1.786vw，上外边距 2.571vw，圆角 2.143vw，
              底色 RGB(15,15,14)
       标题   左内缩 7.0vw，字墨宽 2304/2800 = 82.29vw，色 RGB(222,129,98)
       节奏   面板顶→标题墨顶 13.036vw，标题墨底→按钮顶 13.0vw（两侧对称）
       按钮   左右内缩 7.536vw，高 8.607vw，圆角 2.143vw，缝 4.0vw，
              底 RGB(76,81,92)，字 RGB(232,234,235)，字墨高 3.393vw
     设计稿最下面那张图是**被裁过的**（按钮底到图片底只剩 49px，比侧边距还小），
     所以「按钮底→面板底」量不到，这里取 4.0vw 收口。

     字号是**按宽度**反解的，不是按高度。按字墨高 192px 折出来是 7.97vw，
     那样标题比面板的内宽还宽，nowrap 下直接顶出右边界（实测溢到视口外）。
     按墨宽 82.29vw 反解得 7.36vw，实测排版宽 82.28vw —— 与设计稿差 0.01%。

     clamp 的上下界取 360px / 430px 两个机宽的对应值：于是 360~430 之间是严格
     的 1:1，两端各自截断（不截断的话 640px 上限时顶栏会长到 290px 高）。

     ⚠️ 三条不能改的写法，每条都是踩出来的：
     1. display 只挂在 :not(.hide) 上。gradio 用 .hide 表示 visible=False，
        写成 .top-bar{display:grid!important} 会把没登录的顶栏也顶出来。
     2. **选择器必须长到 (0,5,0)**。css= 里那条 .top-btn{height:30px!important}
        会被 CSSOM 改写出一份带前缀的副本，特异性 (0,4,1) 且同样 !important ——
        (0,2,0) 的 !important 压不过它。实测后果：font-size / height / padding
        全部丢失（font-size 退成 1em = 14px），只有 background / color 生效。
        .gradio-container .contain .top-bar:not(.hide) .top-btn = (0,5,0) 才赢。
     3. 深色底板走 ::before，不走 background。css= 里那条
        .top-bar{background:linear-gradient(...)!important} 同样有一份 (0,4,1)
        的 !important 副本，改不动。伪元素是**另一个盒子**，那条规则管不到它。
        父元素本来就是 position:sticky（自带层叠上下文），所以 ::before 的
        z-index:-1 只会盖住父元素自己的背景，不会漏到页面背后去。 */
  .gradio-container .contain .top-bar:not(.hide) {
    display: grid !important;
    grid-template-columns: 1fr 1fr !important;
    align-items: stretch !important;
    column-gap: clamp(14px, 4vw, 17px) !important;
    row-gap: clamp(44px, 12.3vw, 53px) !important;
    margin: clamp(9px, 2.571vw, 11px) clamp(6px, 1.786vw, 8px) 0 !important;
    padding: clamp(44px, 12.3vw, 53px) clamp(27px, 7.536vw, 32px) clamp(14px, 4vw, 17px) !important;
    border: 0 !important;
    border-radius: clamp(8px, 2.143vw, 9px) !important;
  }
  .gradio-container .contain .top-bar:not(.hide)::before {
    content: '' !important;
    position: absolute !important;
    inset: 0 !important;
    border-radius: inherit !important;
    background: #0f0f0e !important;
    z-index: -1 !important;
    pointer-events: none !important;
  }
  /* 标题那个 gr.HTML 是**一整个 div**，所以“占满一整行”得写在外层 div 上，
     写 .top-title 是没用的（它是 div 里的 span，不是网格项）。 */
  .gradio-container .contain .top-bar > *:has(.top-title) { grid-column: 1 / -1 !important; }
  .gradio-container .contain .top-bar .top-title {
    font-size: clamp(26px, 7.36vw, 32px) !important;
    font-weight: 700 !important;
    color: #de8162 !important;
    letter-spacing: 0 !important;
    line-height: 1.05 !important;
    white-space: nowrap !important;
  }
  /* 设计稿的顶栏里没有「欢迎，xxx」这一行，收掉。 */
  .gradio-container .contain .top-bar > .status-ok { display: none !important; }
  /* 顶栏上面那 48px 死白：16 是 .gradio-container 自己的 padding-top，另外 32
     是两个**空的高度为 0 的** gr.HTML（admin-tab-hider / login-hider）—— 它们
     不画东西，但作为同一行 flex 的孩子，各自白占一份 16px 的 row-gap。顶栏因此
     被顶到 y=58，而设计稿（2800x1280 的切片，折 390 宽）面板上沿在 10px。
     收掉这两个之后顶栏落到 16+10=26：剩下的 16 是容器 padding，那是有意留的。
     只写窄屏：桌面版式是另一套，没跟着设计稿调过，别顺手改它。 */
  .gradio-container .contain #admin-tab-hider,
  .gradio-container .contain #login-hider { display: none !important; }
  /* 「游览偏好」那颗重开按钮窄屏收掉：移动端顶栏是照「移动端顶栏.jpg」
     1:1 复刻的，设计稿上就两颗按钮，多一颗就不叫复刻了。
     ⚠️ 必须放在这里而不是 app 顶部那个 css= 串里 —— 上面那组 .top-btn 规则是
     (0,5,0)，css= 里的 (0,1,0) 压不过它；这里同处一张运行时样式表，靠 id 的
     (1,0,0) 赢，而且 display 不是那组规则管的属性，不会互相打架。 */
  #route-open-btn { display: none !important; }
  .gradio-container .contain .top-bar:not(.hide) .top-btn {
    width: auto !important;
    min-width: 0 !important;
    height: clamp(31px, 8.607vw, 37px) !important;
    font-size: clamp(14px, 3.94vw, 17px) !important;
    line-height: 1 !important;
    padding: 0 !important;
    border: 0 !important;
    border-radius: clamp(8px, 2.143vw, 9px) !important;
    background: #4c515c !important;
    color: #e8eaeb !important;
    font-weight: 400 !important;
  }
}
`;
  try {
    if (!document.getElementById('mobile-css')) {
      const st = document.createElement('style');
      st.id = 'mobile-css';
      st.textContent = MOBILE_CSS;
      document.head.appendChild(st);
    }
  } catch (e) { console.warn('[mobile-css] 装不上', e); }

  // -------------------------------------------------------------------------
  // 「选完图 → 药丸里的上传圆钮展开成缩略图条」。
  //
  // 为什么这条 CSS 必须**运行时注入**，而不是写进 app 顶部那个 css= 串：
  //   那条串会被 gradio 过一遍 CSSOM（给每条选择器加 `.contain` 前缀）。
  //   选择器里带 `:has()` 时，一旦 selectorText 读回空串，前缀副本会退化成
  //   一条挂在 `.contain` 上的**通用**规则 —— 那是全站级的副作用，而且不报错。
  //   运行时注入的 <style> 完全不过那道工序（同 MOBILE_CSS 的道理）。
  //
  // 用 `:has()` 而不是 MutationObserver：它是**跟着 DOM 自己变**的，
  // 不需要轮询、也不需要观察器。实测支持（Chrome 105+，探针里也在查）。
  // 不支持时退化成「固定 56px、缩略图不展开」—— 版面不坏，只是少个展开。
  // 176 = 三个 56px 缩略图 + 两道 3px 缝 + 22px 的「清空」小徽标位，取整数。
  //
  // 这块里还有第二条规则（宽屏把两栏那一整块拉满）—— 它是必须的，
  // 理由写在规则自己的注释里。
  try {
    if (!document.getElementById('pill-css')) {
      if (window.CSS && CSS.supports && CSS.supports('selector(:has(*))')) {
        const st = document.createElement('style');
        st.id = 'pill-css';
        st.textContent = `
/* ---------------------------------------------------------------------------
   ⚠️ 宽屏（≥1400）把「两栏那一整块」拉满。三条缺一不可，**逐条都在 Chrome 里
      单变量量过**（tools/_shots/_q15.py 就是这么量出来的）：

      ① .gradio-container 的 70% 必须放掉。app 原来居中留白，1680 下容器只有
         1176（左右各空 252）、两栏块右边空 301px ——「右侧有大量空白」说的就是它。
         css= 串里那条 70% 保留不动（那是 <1400 的基准，也是窄屏那段的对照），
         只在宽屏覆盖。
      ② .tabs > .tabitem 要能自己长大。它默认 flex:0 1 auto（按内容宽），
         而它的内容就是两栏块 —— 不写这条，两栏块说自己 100%，tabitem 又按
         「内容宽」缩回去，实测缩到 744，**比原来还窄**（第一次就踩了这个）。
      ③ 两栏块自己 width:100%。
      量出来的结果：1680 下 右栏 508 → **1016**、1440 下 → **776**；
      左栏**纹丝不动** 360、iframe 仍是 358x510、右栏总高仍是 879、横向溢出 0。
      多出来的宽度**全进右栏**（左栏 flex-basis 被 iframe 的 358 撑着，不参与分）。

    ⚠️ 必须**只在宽屏生效**。这组是硬规则，手机上照搬会把整块顶出去
      （实测 390 上就是 884 宽、横向被切掉一半）。1400 这个门槛是照 2026-09-26
      就定下的那条选的（「1400 以下本来就会折成上下两栏」）：门槛以下一律不动，
      免得把 1280 那档从「上下两栏、iframe 510」改成「并排、右栏只有 342」。
   --------------------------------------------------------------------------- */
@media (min-width: 1400px) {
  .gradio-container {
    max-width: 100% !important;
    width: 100% !important;
  }
  .tabs > .tabitem {
    flex: 1 1 auto !important;
    min-width: 0 !important;
  }
  .gradio-container div:has(> #chat-col) {
    width: 100% !important;
    max-width: 100% !important;
  }
}
.gradio-container .chat-input-row:has(.chat-upload .thumbnail-item) .chat-upload {
  flex: 0 0 176px !important;
  height: 56px !important;
  border-radius: 12px !important;
}
.gradio-container .chat-input-row:has(.chat-upload .thumbnail-item) .chat-upload .wrap:not(.default),
.gradio-container .chat-input-row:has(.chat-upload .thumbnail-item) .chat-upload button:not(.preview) {
  border-radius: 12px !important;
}
/* 有图之后那个圆底和「+」要让位给缩略图 */
.gradio-container .chat-input-row:has(.chat-upload .thumbnail-item) .chat-upload .wrap:not(.default)::before,
.gradio-container .chat-input-row:has(.chat-upload .thumbnail-item) .chat-upload .wrap:not(.default)::after {
  content: none !important;
}
`;
        document.head.appendChild(st);
      }
    }
  } catch (e) { console.warn('[pill-css] 装不上', e); }

  // -------------------------------------------------------------------------
  // 输入条的两个状态：**空 → 麦克风；有字或有图 → 发送**（一个向上的箭头）。
  //
  // 这里只干一件事：给 .chat-input-row 打上/摘掉 `has-text` 这个类，
  // 谁显示谁不显示由上面那块 CSS 决定（:not(.has-text) 藏发送、.has-text 藏麦克风）。
  // 两个成员尺寸都是 56，是**同一个槽**，所以切换时输入框一点不跳。
  // 「有图也算」是 2026-09-27 补的，理由见下面 hasImg 那几行。
  //
  // 为什么「轮询 + 一个代理监听」两条都要，缺一条都会静默坏：
  //   · 只挂监听：**gradio 发完消息是把 textarea.value 直接赋值清空的**
  //     （属性赋值不派发任何事件）。发完一次，麦克风就再也回不来了 ——
  //     和「录完音控件不复位」（见 stop_recording 那条复位链）是同一类坑。
  //   · 只轮询：探针（probe_voice / probe_spotlink / probe_upload / probe_models_e2e）
  //     填字的手法是「原生 setter + dispatchEvent('input')」，紧接着就按
  //     **坐标**去点发送按钮。轮询有 200ms 的窗口，那个窗口里按钮还是 display:none、
  //     包围盒是 0x0，点到的就是空气 —— 四条探针会一起假红。
  //     挂上代理监听，dispatchEvent 那一下类就打上去了，跟探针同一个 tick。
  //
  // 监听挂在 document 上（capture）而不是 textarea 上：gradio 会重建输入框，
  // 挂在元素上迟早挂到一个已经离开 DOM 的节点。
  // 类打在**行**上而不是 body 上：只有一条输入条，写在最近的祖先上更好读。
  //
  // ⚠️ 这段必须在上面那个箭头函数的**函数体内**、且自成 try/catch ——
  //    理由见紧跟着的下一段（map-h 那条）注释：写到那个 `}` 外面，就落进
  //    `let result = await ( … )()` 的括号里，`(` 里出现语句 =
  //    SyntaxError，**Gradio 的前端挂载整个断掉**，比静默失效更糟。
  // -------------------------------------------------------------------------
  try {
    const pillHasText = () => {
      try {
        const row = document.querySelector('.chat-input-row');
        if (!row) return;
        const ta = row.querySelector('.guide-input textarea');
        // 只传图不打字时，发送按钮原来是不出现的（has-text 只看文字），于是
        // 「只发一张照片」在**触摸屏上根本完不成**：回车那条路（上面 lines=1 +
        // max_lines=2 换来的）是给有键盘的电脑留的，一体机上没有回车键。
        // ⚠️ 代价（已知并接受）：挂了图之后麦克风会被一起藏掉 —— 两个按钮是
        //    同一个槽，56 宽放不下两个，CSS 那边没有第三个状态可切。
        //    所以「图 + 语音提问」要**先说后挂**：语音转写先填进输入框（此时
        //    已经 has-text、发送按钮在场），再附照片，两条路都在。
        const hasImg = !!row.querySelector('.chat-upload .thumbnail-item');
        // 无条件 toggle（不比对上一次的值）：万一 gradio 重渲染把类冲掉，
        // 下一拍自己就长回来。状态没变时 classList.toggle 不动 DOM，代价可忽略。
        row.classList.toggle('has-text',
          !!(ta && ta.value && ta.value.trim()) || hasImg);
      } catch (e) { console.warn('[pill-mode]', e); }
    };
    document.addEventListener('input', pillHasText, true);
    document.addEventListener('keyup', pillHasText, true);
    pillHasText();
    setInterval(pillHasText, 200);
  } catch (e) { console.warn('[pill-mode] 装不上', e); }

  // -------------------------------------------------------------------------
  // 手机上把「景区地图」那个 iframe 的高度钉成「视口高 − 它距文档顶部的距离」，
  // 写进 :root 的 --map-h，由 CSS 里那条 `#scenic-map-frame iframe { height: var(--map-h, …) }` 消化。
  //
  // 为什么必须用 JS 量，不能在 CSS 里写 calc(100dvh - 180px)：
  // 那个 180 是顶栏 + tab 导航的高度，它随字号/主题/有没有滚动条变，写死必然错位；
  // 而且 tab 面板初始是 display:none，构建期**根本量不到**这个偏移量。
  //
  // 为什么要轮询而不是只挂 resize：
  // 同上 —— 用户切到地图那个 tab 之前，iframe 一直在 display:none 的面板里，
  // getBoundingClientRect 全是 0。只有等它真的显出来才量得到。
  // 1000ms 一次、只写一个 CSS 变量，代价可以忽略（地图自己也有 500ms 的看门狗，
  // live2d 有 500ms，本项目对这类轮询是接受的）。
  //
  // ⚠️ 两件事必须同时成立，缺一个都会**中断 Gradio 的前端挂载**（比静默失效更糟，
  //    见 :2373 那段注释）：
  //    1) 这段代码必须在上面那个箭头函数的**函数体内**。Gradio 把整个 js 串包成
  //       `let result = await (<js>)(); return …`（js/core/src/Blocks.svelte 的
  //       handle_mount）。箭头函数在 `}, true);` 那行的 `}` 就结束了 —— 把 try 写在
  //       那个 `}` **后面**，就落到括号里的表达式位置，`(` 里出现了语句 →
  //       `SyntaxError: Unexpected token 'try'`，整段 js 一行都跑不了。
  //       （实测踩过：--map-h 一直空着，iframe 卡在 CSS 兜底的 620px。）
  //    2) 本段自成 try/catch，且定时器回调再各包一层 —— 定时器里抛异常
  //       不会被外层的 try 接住。
  // -------------------------------------------------------------------------
  try {
    const isPhone = () => window.matchMedia('(max-width: 768px)').matches;
    const fitMapHeight = () => {
      try {
        const root = document.documentElement;
        if (window.guideMapFullscreen?.isActive()) return;
        if (!isPhone()) { root.style.removeProperty('--map-h'); return; }
        const f = document.querySelector('#scenic-map-frame iframe');
        if (!f) return;
        const r = f.getBoundingClientRect();
        // 还没显出来（切到地图 tab 之前）：r 全是 0。这时**别写**，
        // 保留上一次量到的好值，否则会把高度设成 innerHeight、把顶栏顶出屏幕。
        if (!r.width || !r.height) return;
        // 用 top + scrollY 而不是 top：页面滚过之后 top 会变负。
        const top = r.top + window.scrollY;
        // 在原有自适应地图高度上增加30%，保留页面自然滚动；全屏时由独立样式接管。
        const h = Math.round(Math.max(window.innerHeight - top, window.innerHeight * 0.98) * 1.3);
        if (h > 200) root.style.setProperty('--map-h', h + 'px');
      } catch (e) { console.warn('[map-h]', e); }
    };
    fitMapHeight();
    window.addEventListener('resize', fitMapHeight);
    // 切 tab 不改 innerWidth，matchMedia 的 change 不会响，所以还得靠轮询。
    setInterval(fitMapHeight, 1000);
  } catch (e) { console.warn('[map-h] 装不上', e); }

  // -------------------------------------------------------------------------
  // 对话区右上角的「关掉 AI 语音」小圆钮 —— **纯前端**，后端一行不动。
  //
  // 为什么不做成 gr.Button + gr.State：
  //   answer_audio 占着 CHAT_OUTPUTS 的第 3 个位置，而那几个元组是**按位置**
  //   对应的（7 / 8 / 17 项，三处必须同步）。为了一个「静音」去动它们，
  //   风险和收益完全不成比例 —— 而这个按钮要干的事（把浏览器里的声音静掉）
  //   在客户端就能闭环，不必让服务端知道。
  //   代价（已知、接受）：它是**浏览器会话级**的，刷新/重新登录即回到默认开启。
  //   在景区 kiosk 上这恰恰是想要的（换人自动复位），所以没接 _reset_chat_session。
  //
  // 静音怎么落到那个 <audio> 上：gradio 4.44.1 的音频组件**不往 DOM 里放
  //   <audio>**（wavesurfer 的 media element 是游离元素，getElementById 找不到它）。
  //   唯一的入口是 HTMLMediaElement.prototype.play/load —— 那个元素一定会调它们。
  //   这和 live2d.html 用的是同一个办法（见那边 hookParentMediaPlayback）。
  //   两份包装叠在同一个原型方法上互不干扰，前提是**各自都转发原函数**。
  //
  // 关掉时为什么要 pause() 而不是只设 muted：
  //   光 muted 的话，Live2D 那边照旧拿音频包络驱动口型 —— 会变成
  //   「没声音、嘴还在动」。pause 会让 live2d 的 pause 处理器收尾，口型跟着停。
  //   muted 仍然要设，它是兜底：万一 pause 那一拍没赶上，声音也出不来。
  //
  // ★ 作用对象是**集合**，不是单槽（2026-09-29 修「图标变了、声音不停」）：
  //   window.__guideMedia 只有一个槽，而它有两个写入点、**最后写的赢** ——
  //   下面原型包装里的 load/play，加照片舞台 video 的 playing。它记的是
  //   「最后一次被 load/play 过的元素」，**不是「正在出声的元素」**：每一轮对话
  //   更新里 gradio 对 gen_video / answer_audio 做 destroy 时都会走
  //   media.src=''; media.load()，每一次都把槽抢到自己身上。所以点圆钮那一刻
  //   槽里是谁，取决于「最后一次 load 是谁」——**静态读码定不了**，新写法也就不猜。
  //   视频那一路看不出毛病，是因为它另有第二道保险（下面 guide-video 的 tick
  //   每 250ms 无条件重申 muted）；音频（Live2D 那个游离 <audio>）**完全没有**
  //   这道保险，槽一旦被打偏，真正在响的元素就无人可管。这正是用户看到的
  //   「图标变了、声音不停」—— 图标是纯前端状态，一定生效，坏的是静音打错了对象。
  //   槽名**保留不动**（check_scenic_alignment:1451 与 probe_voice.py 都在读它），
  //   另加一个集合 __guideMedias；作用时遍历 allMedia()：集合漏了谁，DOM 查得到。
  // -------------------------------------------------------------------------
  try {
    const OFF_ICON = '🔇', ON_ICON = '🔊';
    const TITLE_ON = '关闭 AI 语音答复', TITLE_OFF = '开启 AI 语音答复';
    const voiceOff = () => window.__guideVoiceOff === true;

    // 现在可能出声的所有媒体元素 = 集合 ∪ 文档里全部 audio/video ∪ 照片舞台里的。
    // 三路并集是「不猜」的关键：游离元素（wavesurfer 那个 <audio> 从不进 DOM）
    // 只能在集合里找到，而 gradio 新造出来的元素只能在 DOM 里找到，两处都查才全。
    const allMedia = () => {
      const out = [];
      const push = (el) => { if (el && out.indexOf(el) === -1) out.push(el); };
      const bag = window.__guideMedias;
      if (bag && bag.forEach) bag.forEach(push);
      push(window.__guideMedia);
      try { document.querySelectorAll('audio, video').forEach(push); } catch (e) {}
      try {
        const stage = document.getElementById('guide-photo-stage');
        if (stage) stage.querySelectorAll('audio, video').forEach(push);
      } catch (e) {}
      return out;
    };

    // 被这个按钮暂停过的元素 —— 重新打开时**只恢复它们**。
    // 不记的话「开」这一侧只能对所有元素 play()：那会把麦克风控件之类本不该出声的
    // 东西也拉起来，还会多撞几次浏览器的自动播放拦截。
    let pausedByUs = [];

    const applyState = () => {
      const els = allMedia();
      if (voiceOff()) {
        // 立刻停下，而不是「下一轮才生效」—— 用户点这一下就是想把当前这段停掉。
        els.forEach((el) => {
          el.muted = true;
          if (!el.paused) {
            try { el.pause(); } catch (e) { /* 没在播就算了 */ }
            if (pausedByUs.indexOf(el) === -1) pausedByUs.push(el);
          }
        });
        return;
      }
      els.forEach((el) => { el.muted = false; });
      const back = pausedByUs;
      pausedByUs = [];
      back.forEach((el) => {
        // 只恢复「还在原地、而且确实有东西可放」的那些：src 被清空的（下一轮对话
        // 已经把旧音频撤了）不该拉起来 —— 那会播出一段空响，还会顺手把槽抢过去。
        if (!el.paused || !el.currentSrc) return;
        try { const p = el.play(); if (p && p.catch) p.catch(() => {}); } catch (e) {}
      });
    };

    const HME = window.HTMLMediaElement;
    if (HME && HME.prototype && !HME.prototype.__guideVoiceHooked) {
      HME.prototype.__guideVoiceHooked = true;
      const wrap = (name) => {
        const orig = HME.prototype[name];
        if (typeof orig !== 'function') return;
        HME.prototype[name] = function (...args) {
          // 这个 try 包住但**绝不能吞掉原调用**：wrapper 里抛异常会让整个页面
          // 放不出声音，那比按钮失效严重得多（同 live2d.html 那条注释）。
          //
          // SadTalker uses the MP4 audio track; Live2D uses the audio element.
          try {
            // 单槽 —— 这个名字**不能改**，守则（check_scenic_alignment:1451）与
            // probe_voice.py 都在读它，改名等于静默废掉两条自检。
            window.__guideMedia = this;
            // 集合：去重（Set）、丢掉已经彻底哑掉的、最多留 8 个。
            // 不留着哑元素是因为 applyState 每次点击都要遍历一遍，而每一轮对话
            // 更新都会造一个新元素进来，长会话下会无界增长。
            if (!window.__guideMedias) window.__guideMedias = new Set();
            const bag = window.__guideMedias;
            bag.forEach((m) => {
              if (m !== this && !m.currentSrc && m.paused && m.currentTime === 0) bag.delete(m);
            });
            bag.add(this);
            if (bag.size > 8) {
              const oldest = bag.values().next().value;
              if (oldest && oldest !== this) bag.delete(oldest);
            }
            this.muted = voiceOff();
            if (!this.__guideVoiceWatch) {
              this.__guideVoiceWatch = true;
              // 捕获时就挂上，因为 autoplay 是浏览器内部直接播的、
              // 不经过 JS 层的 play()，只能靠这个事件兜住。
              this.addEventListener('playing', () => {
                if (voiceOff()) { try { this.pause(); } catch (e) {} }
              });
            }
          } catch (e) { /* 交给下面的原生调用 */ }
          return orig.apply(this, args);
        };
      };
      wrap('load');    // 主路径：wavesurfer 每次换音频都是 src=url 紧跟 load()
      wrap('play');    // 兜底：手点播放按钮
    }

    const paint = (btn) => {
      btn.textContent = voiceOff() ? OFF_ICON : ON_ICON;
      btn.title = voiceOff() ? TITLE_OFF : TITLE_ON;
      btn.setAttribute('aria-label', btn.title);
      btn.style.opacity = voiceOff() ? '0.45' : '0.9';
    };

    const inject = () => {
      const col = document.getElementById('chat-col');
      if (!col) return;
      const historyButton = document.getElementById('chat-history-open');
      if (historyButton) { historyButton.setAttribute('aria-label', '查看历史聊天记录'); historyButton.title = '查看历史聊天记录'; }
      let btn = document.getElementById('voice-toggle');
      if (btn) {
        if (btn.parentElement === col) { paint(btn); return; }
        btn.remove();
      }
      btn = document.createElement('div');
      btn.id = 'voice-toggle';
      btn.setAttribute('role', 'button');
      btn.setAttribute('tabindex', '0');
      // 定位祖先是 #chat-col；顺手把它的 position 设上 —— 写在**内联样式**里而不是
      // css= 串里，就绕开了 gradio 改写选择器那个坑（见 :2372 那段）。
      col.style.position = 'relative';
      // 绝对定位 = 脱离文档流、不占高度，所以对右栏那个 878px 没有任何影响。
      // z-index 6 必须低于 #login-overlay 的 9999：未登录时被遮罩盖住，
      // 否则会浮在登录卡片上。
      btn.style.cssText = [
        'position:absolute', 'top:6px', 'right:12px', 'z-index:6',
        'width:30px', 'height:30px', 'box-sizing:border-box', 'border-radius:50%',
        'display:flex', 'align-items:center', 'justify-content:center',
        'font-size:14px', 'line-height:1', 'cursor:pointer',
        'background:rgba(255,255,255,.82)', 'border:1px solid rgba(0,0,0,.10)',
        'box-shadow:0 1px 4px rgba(0,0,0,.12)', 'user-select:none',
        '-webkit-user-select:none', 'transition:opacity .15s'
      ].join(';');
      const toggle = () => {
        window.__guideVoiceOff = !voiceOff();
        paint(btn);
        applyState();
      };
      btn.addEventListener('click', toggle);
      btn.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggle(); }
      });
      col.appendChild(btn);
      paint(btn);
    };

    inject();
    // 看门狗：gradio 每渲染一条消息都可能重建那一带的 DOM，注入的节点会被抹掉。
    // 1000ms 一次、只查一个 id，代价可以忽略（本项目对这类轮询是接受的）。
    setInterval(() => { try { inject(); } catch (e) {} }, 1000);

    // 静音侧看门狗：形状照抄下面 guide-video 的 tick（250ms），它是真正治病的一步。
    // 即便点下去那一刻槽是错的、或者点完之后 gradio 又造了个新元素并 autoplay
    // 起来，250ms 内也会静下来 —— 而不是「作用在一个哑掉的元素上、真正的声源
    // 无人可管」。只在**关着**的时候跑：开着时一个字都不做，不打扰正常播放。
    setInterval(() => {
      try { if (voiceOff()) applyState(); } catch (e) {}
    }, 250);
  } catch (e) { console.warn('[voice-toggle] 装不上', e); }

  // -------------------------------------------------------------------------
  // 数字人视频：盖在左栏的静态形象图上，只播一遍、不可拖进度（2026-09-28）
  //
  // 组件侧的改动在 sadtalker_demo 里（gen_video 搬进 photo_col），定位与隐藏
  // 进度条在 css= 串里（搜 guide-photo-col）。这里只做 CSS 做不到的三件事：
  //
  //   1. **什么时候显示**。需求是「静态图在回复后变成动态视频」，所以覆盖层默认
  //      藏着的那个 CSS 里写着 display:none，得有人在「真的开始播了」的时候把它
  //      露出来。判据用 playing 事件而不是「拿到 src」—— 后者会在还没解码出画面的
  //      那一两拍里先闪一块黑。
  //   2. **播完退回静态图**。ended 后撤掉标记类。**故意等 1.2 秒再撤**：分段渲染下
  //      每段是一个独立视频，段与段之间 ended 会先响一次，立刻撤会看到画面在换段处
  //      闪一下静态图。等一秒再看 v.ended 还成不成立，成立才是真的播完了。
  //   3. **把「再看一遍」的路堵死**。CSS 藏掉的是 Player 画的控制条；原生右键菜单里
  //      有「显示控件」，点一下原生 controls 就回来了，进度条跟着回来。掐掉右键菜单，
  //      再关掉画中画（画中画自带一套进度控制，是另一个后门）。
  //
  // 另外两条兜底：
  //   · **静音**（主路径在 voice-toggle 的 play/load 钩子里，那里才赶得上自动播放
  //     策略判定的那一拍；这里再补一次是防漏）。
  //   · 舞台被藏起来时（切回 Live2D、切走 tab、登出）把画面停下，否则会在看不见的
  //     地方继续出声。
  //
  // 安全阀：进度条没了 = 播不动就永远播不动。万一自动播放被拦（理论上不会 ——
  // 静音视频不受策略限制），画面会永远停在一帧黑上。这里推它一把；推不动就撤掉
  // 覆盖层，退回静态形象图 —— 至少页面还是能用的。
  // -------------------------------------------------------------------------
  try {
    const tick = () => {
      const stage = document.getElementById('guide-photo-col');
      const host = document.getElementById('guide-photo-stage');
      if (!stage || !host) return;
      const v = stage.querySelector('video');
      let start = host.querySelector('.guide-start-video');
      if (!start) {
        start = document.createElement('button');
        start.className = 'guide-start-video';
        start.type = 'button';
        start.textContent = '播放数字人解答';
        start.hidden = true;
        host.appendChild(start);
      }
      if (!v) { stage.classList.remove('guide-video-on'); start.hidden = true; return; }
      v.muted = window.__guideVoiceOff === true;
      v.loop = false;
      v.playsInline = true;
      start.onclick = () => {
        v.muted = window.__guideVoiceOff === true;
        v.play().catch(() => { start.hidden = false; });
      };
      if (!v.__guideVideoHooked) {
        v.__guideVideoHooked = true;
        v.addEventListener('playing', () => {
          window.__guideMedia = v;
          start.hidden = true;
          stage.classList.add('guide-video-on');
        });
        v.addEventListener('ended', () => {
          stage.classList.remove('guide-video-on');
          start.hidden = true;
        });
        v.addEventListener('emptied', () => {
          stage.classList.remove('guide-video-on');
          start.hidden = true;
          v.__guideStartedSrc = '';
        });
        v.addEventListener('error', () => {
          stage.classList.remove('guide-video-on'); start.hidden = true;
        });
      }
      if (!stage.offsetParent) { if (!v.paused) v.pause(); return; }
      if (!v.paused && !v.ended) stage.classList.add('guide-video-on');
      const src = v.currentSrc || v.src;
      if (src && src !== v.__guideStartedSrc && v.readyState >= 2) {
        v.__guideStartedSrc = src;
        v.play().catch(() => { start.hidden = false; stage.classList.remove('guide-video-on'); });
      }
    };
    tick();
    setInterval(tick, 250);
  } catch (e) { console.warn('[guide-video]', e); }

  // -------------------------------------------------------------------------
  // 登录卡上那个「眼睛」：显示/隐藏密码（2026-09-28，照设计稿加的）
  //
  // 为什么是**纯前端**：登录卡整体是 _LOGIN_CSS 铺出来的 HTML，眼睛也在里面 ——
  // 而 gr.HTML 里的 <script> 在本版 gradio 上**永远不执行**（见 :2968 那段）。
  // 所以挂在 document 上做委托，和上面麦克风那条同一个路子（也是同
  // 「静音圆钮纯前端」的既有先例）。
  //
  // 两种控件都要兜：gradio 的密码框到底渲染成 <input type=password> 还是
  // <textarea> 没实测过（用户名那个实测是 textarea）。是 input 就翻 type，
  // 是 textarea 就挂 .lg-mask（CSS 里用 -webkit-text-security 遮）。
  // 整段有自己的 try/catch：这里抛异常会顺着冒泡打断别的委托。
  try {
    document.addEventListener('click', (ev) => {
      try {
        const t = ev.target;
        if (!t || !t.closest) return;
        const eye = t.closest('.lg-eye');
        if (!eye) return;
        ev.preventDefault();
        const box = document.getElementById('lc-pass');
        if (!box) return;
        const f = box.querySelector('input, textarea');
        if (!f) return;
        const masked = (f.tagName === 'INPUT') ? (f.type === 'password') : f.classList.contains('lg-mask');
        if (f.tagName === 'INPUT') { f.type = masked ? 'text' : 'password'; }
        else { f.classList.toggle('lg-mask', !masked); }
        // 眼睛上那道斜杠：亮着 = 已显示明文，和 .lg-eye.on 的透明度挂钩
        eye.classList.toggle('on', masked);
      } catch (e) {}
    }, true);
  } catch (e) { console.warn('[login-eye] 装不上', e); }

  // -------------------------------------------------------------------------
  // 麦克风用不了时给一句中文提示（2026-09-27 补）
  //
  // 为什么必须做（报告二·问题二·4 的后半段，全篇唯一坐实的真 bug）：
  // gradio 的 AudioRecorder.startMic() 在 catch 里是
  //   throw new Error("Error accessing the microphone: " + ...)
  // —— 它**不** dispatch("error")；而 InteractiveAudio 挂载时又是不 await 不 catch
  // 地调一次 startMic()。于是权限被拒只会变成一条 window 上的 unhandledrejection，
  // 页面上什么都不显示。app 侧那句中文提示（_voice_to_text）要**转写为空**才弹，
  // 权限被拒时走的是 audio_path is None 的静默 return。整条链上没有任何人告诉
  // 游客发生了什么，表现就是「按了麦克风没反应，像死机」。
  //
  // 四条输入缺一不可（都在真 Chrome 里实测响过）：
  //   1. permissions.query 前置探测 —— 主路径，免竞态；
  //   2. 点击委托观察 #voice-audio —— 复核点击之后的状态；
  //   3. 包 navigator.mediaDevices.getUserMedia —— 拿到 err.name 的精确分档；
  //   4. unhandledrejection —— 兜底，接住挂载那一次。
  // 第 3 条必须把原始 promise **原样 return**（换成 p.then(...) 就换了身份，
  // gradio 拿到的不是它自己那个了）；第 4 条**不 preventDefault**，控制台那条
  // 错误照旧出现 —— tools/_shots/probe_spotlink.py 的 BENIGN 里就列着它，别去动。
  //
  // ⚠️ 这段必须在上面那个箭头函数的**函数体内**、且自成 try/catch。写到
  //    `let result = await ( … )()` 的括号里就是 SyntaxError，Gradio 前端挂载
  //    整个断掉 —— 比静默失效更糟（同 :3337 上面那段注释）。
  // ⚠️ 全篇不许出现反引号（成对也不行）；样式只能数组 + join(';')，不能写成
  //    多行单引号字符串（实测 node --check rc=1）。
  // -------------------------------------------------------------------------
  try {
    const MIC_MSG = {
      denied: '麦克风权限被拒：点地址栏左侧图标改「允许」后刷新',
      insecure: '当前地址不支持录音（需 https 或本机访问），请直接打字提问',
      nodevice: '没有检测到麦克风设备：请检查是否插好，或直接打字提问',
      dismissed: '麦克风被取消：再点一次麦克风图标重试即可',
      other: '麦克风打不开（原因未知）：可先试试直接打字提问'
    };
    // 兜底只补空、**不覆盖**。unhandledrejection 那记在时序上永远晚于 wrap
    // （微任务清空后才派发），少了这张表就会出现「精确的 denied 被通用的 other
    // 顶掉 → STICKY 失效 → 15 秒后浮条自己收掉」，在一体机上等于没做。
    const PRIO = { denied: 4, insecure: 4, nodevice: 3, dismissed: 2, other: 1 };
    // 来源单独排优先级：wrap 拿到的 err.name 比 permissions.query 细
    // （能分「被拒」和「没设备」），所以它能**升级**已记下的来源而不换文案。
    // 验收正是靠它区分三条输入是谁报的警。
    const SRCP = { fallback: 0, perm: 1, wrap: 2 };
    // 常驻的只有「麦克风本来就用不了」那两种；dismissed/other 15 秒后自收，
    // 不然只是碍眼（这一条是产品取舍，要改成全常驻就改这张表）。
    const STICKY = { denied: true, insecure: true };
    const AUTO_HIDE_MS = 15000;

    let reason = '';
    let source = '';
    let hideTimer = 0;

    const micHint = () => document.getElementById('mic-hint');
    // #login-overlay 的存在性**没有任何静态断言守着**（checker 只在注释里提过它），
    // 所以这里必须显式判空 —— 别照抄「它已被断言存在」那种说法。
    const overlayUp = () => {
      const ov = document.getElementById('login-overlay');
      if (!ov) return false;
      const cs = window.getComputedStyle(ov);
      return !!cs && cs.display !== 'none' && cs.visibility !== 'hidden';
    };
    const chatVisible = () => {
      const col = document.getElementById('chat-col');
      if (!col) return false;
      const cs = window.getComputedStyle(col);
      return !!cs && cs.display !== 'none';
    };

    const hide = () => {
      // reason 一起清掉：权限改回允许之后，下次再被拒必须能重新弹出来。
      reason = '';
      if (hideTimer) { clearTimeout(hideTimer); hideTimer = 0; }
      const el = micHint();
      if (el) el.style.display = 'none';
    };

    // 「显示」单独抽出来，而且**每次都要走**。
    // ⚠️ 不能只在 show() 末尾做一次 —— 这是真 Chrome 里踩到的：挂载那一刻
    //    登录遮罩还盖着，show() 在这里提前 return（reason 已经记下了）；
    //    紧接着 1 秒后的轮询再来时 reason 已有值、被文案去重挡回去，
    //    于是**浮条永远不会出现**，而 __guideMicSource 却是 'perm'
    //    （探针实测：src='perm' 但页面上一条浮条都没有，最难查的一种半截状态）。
    const render = () => {
      try {
        if (!reason) return;
        if (overlayUp() || !chatVisible()) return;
        let el = micHint();
        if (!el) {
          el = document.createElement('div');
          el.id = 'mic-hint';
          // pointer-events:none 是硬要求：浮条落在输入行**下方那条窄空带**里
          // （bottom:8px 是按 1680x1050 量出来的，再高就压药丸），万一位置失准
          // 也不许挡住药丸的点击。z-index 6 必须低于 #login-overlay 的 9999。
          el.style.cssText = [
            'position:fixed', 'left:50%', 'transform:translateX(-50%)',
            'bottom:8px', 'z-index:6', 'max-width:min(560px,92vw)',
            'padding:6px 12px', 'border-radius:8px',
            'font-size:13px', 'line-height:1.4',
            'background:rgba(33,33,33,.86)', 'color:#fff',
            'box-shadow:0 2px 10px rgba(0,0,0,.18)',
            'pointer-events:none', 'user-select:none', '-webkit-user-select:none'
          ].join(';');
          document.body.appendChild(el);
        }
        el.textContent = MIC_MSG[reason];
        el.style.display = 'block';
      } catch (e) { console.warn('[mic-hint] render', e); }
    };

    const show = (r, src) => {
      try {
        if (!MIC_MSG[r]) r = 'other';
        // 来源先记，且取最精确的那个 —— 它不受下面文案去重的影响，否则
        // 「挂载时 perm 已经报过 denied、点击后 wrap 再报一次」会被去重挡掉，
        // 验收拿到的来源永远停在 'perm'。
        if (src && (SRCP[src] || 0) >= (SRCP[source] || 0)) {
          source = src;
          window.__guideMicSource = source;
        }
        // 兜底只补空、不覆盖：低优先级既不改原因，也不碰那个 15 秒自收的计时
        // （碰了就会被每秒一次的轮询无限续命，等于常驻）。
        if (!(reason && PRIO[r] <= PRIO[reason])) {
          if (reason !== r) {
            if (hideTimer) { clearTimeout(hideTimer); hideTimer = 0; }
            if (!STICKY[r]) {
              hideTimer = setTimeout(() => { try { hide(); } catch (e) {} }, AUTO_HIDE_MS);
            }
          }
          reason = r;
        }
        render();
      } catch (e) { console.warn('[mic-hint] show', e); }
    };

    const permState = () => {
      // 目标端是桌面 Chrome。Safari 不认 name:'microphone' 会 TypeError，
      // 静默降级（剩下 wrap + unhandledrejection 两条仍然能报错，只是
      // 「挂载前就已经被拒」那一档会漏）。
      try {
        if (!navigator.permissions || !navigator.permissions.query) {
          return Promise.resolve('');
        }
        return navigator.permissions.query({ name: 'microphone' })
          .then(s => (s && s.state) || '', () => '');
      } catch (e) { return Promise.resolve(''); }
    };

    /* 1. 前置探测（主路径）。kiosk 上只查权限态，**绝不**预调 getUserMedia ——
          那是 gradio 挂载时干的事，我们跟着调只会多一条拒绝。
          prompt 态**什么都不做**：那既不代表出错，也不代表可用，乱 hide 会把
          刚刚由 wrap 报出来的 denied 抹掉。 */
    const probe = () => {
      try {
        if (!navigator.mediaDevices) { show('insecure', 'perm'); return; }
        permState().then(st => {
          try {
            if (st === 'denied') show('denied', 'perm');
            else if (st === 'granted') hide();
          } catch (e) {}
        });
      } catch (e) {}
    };

    /* 2. 点击委托：点麦克风时复核一次。denied 不在这里下结论 —— 点击后紧跟的
          那次 getUserMedia 才是权威（err.name 能区分「被拒」和「没设备」），
          抢着报会把来源写死成 'perm'。800ms 兜一记，防浏览器压根没调到它。 */
    document.addEventListener('click', (e) => {
      try {
        const t = e.target;
        if (!t || !t.closest || !t.closest('#voice-audio')) return;
        permState().then(st => {
          try {
            if (st === 'granted') { hide(); return; }
            if (st !== 'denied') return;
            setTimeout(() => {
              try { if (!reason) show('denied', 'perm'); } catch (err) {}
            }, 800);
          } catch (err) {}
        });
      } catch (err) {}
    }, true);

    /* 3. 包 getUserMedia —— err.name 的精确分档。 */
    if (navigator.mediaDevices && !navigator.mediaDevices.__guideMicHooked) {
      const md = navigator.mediaDevices;
      const orig = md.getUserMedia && md.getUserMedia.bind(md);
      if (orig) {
        md.getUserMedia = function (c) {
          const p = orig(c);
          try {
            if (p && p.catch) {
              p.catch((err) => {
                try {
                  const n = (err && err.name) || '';
                  // 排查时看它比看控制台准：p.then(null,fn) 会把原始 promise
                  // 标记成已处理，可能少一条「未处理的拒绝」报告。
                  window.__guideMicFail = n || 'Error';
                  if (n === 'NotAllowedError' || n === 'SecurityError') show('denied', 'wrap');
                  else if (n === 'NotFoundError' || n === 'DevicesNotFoundError') show('nodevice', 'wrap');
                  else show('other', 'wrap');
                } catch (e) {}
              });
            }
          } catch (e) {}
          // ⚠️ 原样返回 —— 别改成 p.then(...)
          return p;
        };
        md.__guideMicHooked = true;
      }
    }

    /* 4. 兜底：接住挂载那一次（不 preventDefault，控制台那条错误照旧出现）。 */
    window.addEventListener('unhandledrejection', (ev) => {
      try {
        const m = (ev && ev.reason && ev.reason.message) || '';
        if (!m || m.indexOf('Error accessing the microphone') < 0) return;
        permState().then(st => {
          try {
            if (st === 'granted') return;
            if (st === 'denied') { show('denied', 'fallback'); return; }
            // 查不出权限态时才补空；PRIO 保证它顶不掉上面那几条精确的。
            if (!reason) show('other', 'fallback');
          } catch (e) {}
        });
      } catch (e) {}
    });

    probe();
    // 只能轮询，不能只挂 PermissionStatus.onchange —— Chrome 在站点设置面板里
    // 改权限**不保证**派发 change，只挂 change 会出现「点了允许、提示还赖着」。
    setInterval(() => { try { probe(); } catch (e) {} }, 1000);
  } catch (e) { console.warn('[mic-hint] 装不上', e); }

  // -------------------------------------------------------------------------
  // 后台的统计图要**立刻**出图，不许等滚动（2026-09-29 补）
  //
  // 病灶是两条叠在一起：
  //   ① gradio 的 Image 把 <img> 渲染成 loading="lazy"；
  //   ② 我们那条 .dash-chart{height:100%!important} 让**盒子的高度取决于图片
  //      自身的内容高度**（父容器高度是 auto，百分比退化成 auto）。
  // 于是「图没加载 → 盒子 0 高 → 滚到跟前也不触发懒加载」互相咬死。
  // 实测（tools/_shots/_diag_rating_img.py，可复跑）：「游客反馈」最底下那张
  // 评分分布，盒子 1472x2（只剩上下两条 1px 描边）、naturalWidth 0、
  // complete=false；手动 window.scrollTo(0, 底) 之后才变成 1472x489 / 1906x631。
  // 「对话日志」那两张没这毛病，只因为它们落在首屏附近、懒加载当场就触发了。
  //
  // 后果不止是「难看一下」：整页截图走的是 CDP captureBeyondViewport（不滚动），
  // 那张图**截出来是空的** —— 做 PPT/报告时等于少一张图。
  //
  // 修法：把 .dash-chart 里的 img 改成 eager。
  //   · 只观察 childList，**不观察 attributes**：回调里自己就会改 loading 属性，
  //     观察 attributes 就是自激循环。
  //   · data-eager 做幂等标记（同一个 img 只处理一次，改属性不会反复进回调）。
  //   · 观察 documentElement 而不是 body：这段可能跑在 body 之前。
  //   · 必须 try/catch：这里抛异常会中断 gradio 的前端挂载，整页点不动
  //     （同上面 mic-hint 那条）。
  // ⚠️ 全篇不许出现反引号（成对也不行）。
  // -------------------------------------------------------------------------
  try {
    const eagerCharts = () => {
      const imgs = document.querySelectorAll(
        '.dash-chart img[loading=lazy]:not([data-eager])');
      for (const im of imgs) {
        im.dataset.eager = '1';
        im.loading = 'eager';
      }
    };
    eagerCharts();
    new MutationObserver(() => { try { eagerCharts(); } catch (e) {} })
      .observe(document.documentElement, { childList: true, subtree: true });
  } catch (e) { console.warn('[dash-chart-eager] 装不上', e); }

  // -------------------------------------------------------------------------
  // 「本次游览偏好」→ 景区地图的路线高亮。
  //
  // 后端把选中的路线 id 写进一个隐藏的 Textbox（#route-signal），这里发现它变了
  // 就调一次地图里的 highlightRoute()，把那条路线的站点在左侧列表里按站序点亮。
  //
  // **为什么要用轮询这种笨办法**（三条路都试过，两条是死的）：
  //   · gr.HTML 里塞 <script> —— 本版 gradio **永远不执行**，见上面 MOBILE_CSS
  //     那段注释里说的同一件事。「后端返回一段 <script>」这条常见做法在这里是死的。
  //   · 在 Python 里调 iframe 的函数 —— 不存在这种通道。
  //   · 剩下的只有「后端写一个 DOM 值、前端自己发现」。轮询 1 秒一次，
  //     开销可以忽略（就是读一个 input 的 value）。
  //
  // 用的是**同源 srcdoc iframe** 的 window.highlightRoute —— 与 #scenic-map-frame
  // 那条「点景点名跳到地图」用的完全是同一个函数（那边调 focusOn），只是触发方式不同。
  //
  // 信号里出现的值不止四个路线 id：空串（浮层「暂时跳过」）和 recommendation.NO_ROUTE
  // 那个哨兵（标签页「清空选择」）都表示「现在不该有高亮」——两者对推荐的效果也一样，
  // 都算「未选路线偏好」。这里**一律原样往下传**，
  // 由地图那边判「认不认得这个 id」—— 清空要顺带清掉 lastRoute，而那条去重只有地图
  // 自己知道（assets/scenic_map.html:1449 起有整段理由）。**别在这里加一张 id 名单**：
  // 那等于把「哪些算路线」抄成两份，且哨兵是 Python 侧的常量，JS 里手写会静默失配。
  //
  // ⚠️ 只有**调用成功**才记 lastVisitSignal。地图 iframe 可能还没建好（登录后第一次
  //    选择时它多半还没实例化），提前记账会让这一次选择彻底丢掉 ——
  //    表现是「选了路线、地图左边列表不亮」，而地图页本身看不出任何异常。
  // ⚠️ 全篇不许出现反引号（成对也不行），node --check 守着。
  // -------------------------------------------------------------------------
  try {
    let lastVisitSignal = '';
    setInterval(() => {
      try {
        const el = document.querySelector('#route-signal textarea')
                || document.querySelector('#route-signal input');
        if (!el) return;
        const rid = String(el.value || '');
        if (rid === lastVisitSignal) return;
        const frame = document.querySelector('#scenic-map-frame iframe');
        const win = frame && frame.contentWindow;
        if (!win || typeof win.highlightRoute !== 'function') return;
        win.highlightRoute(rid);
        lastVisitSignal = rid;
        console.log('[地图] 本次游览偏好联动:', rid || '(已清除/暂未选择)');
      } catch (e) { /* 跨文档读取失败 —— 静默降级，下一轮再试 */ }
    }, 1000);
  } catch (e) { console.warn('[route-signal] 装不上', e); }
}
"""


# Shared browser features stay in a separate asset for syntax checks and maintenance.
with open(os.path.join(_HERE, 'assets', 'mobile_experience.js'), encoding='utf-8') as _mobile_js:
    _BLOCKS_JS = _BLOCKS_JS.rstrip()[:-1] + _mobile_js.read() + '\n}'

with open(os.path.join(_HERE, 'assets', 'user_features.css'), encoding='utf-8') as _features_css:
    _USER_FEATURE_CSS = _features_css.read()
from urllib.parse import quote as _svg_quote
with open(os.path.join(_HERE, 'assets', 'personal-user.svg'), encoding='utf-8') as _personal_svg:
    # Gradio 将 SVG 文件按 octet-stream 返回，直接嵌入自带矢量图保证圆形人像可见。
    _USER_FEATURE_CSS += ('#personal-home-btn::before{content:"";display:block;width:36px;height:36px;'
                          'background:center/contain no-repeat url("data:image/svg+xml,'
                          + _svg_quote(_personal_svg.read()) + '");}')
_BLOCKS_JS = _BLOCKS_JS.rstrip()[:-1] + """
  function namePersonalHomeButton() {
    var button = document.querySelector('#personal-home-btn');
    if (button) { button.setAttribute('aria-label', '个人中心'); button.setAttribute('title', '个人中心'); }
  }
  namePersonalHomeButton();
  new MutationObserver(namePersonalHomeButton).observe(document.documentElement, {childList:true, subtree:true});
}"""

with open(os.path.join(_ASSETS_DIR, 'voice_call.js'), encoding='utf-8') as _voice_js:
    _BLOCKS_JS = _BLOCKS_JS.rstrip()[:-1] + _voice_js.read() + '\n}'
with open(os.path.join(_ASSETS_DIR, 'voice_call.css'), encoding='utf-8') as _voice_css:
    _USER_FEATURE_CSS += '\n' + _voice_css.read()


# 时间维度：加载本地 CSS 与原生交互，不引入新的组件依赖。
with open(os.path.join(_ASSETS_DIR, 'time_dimension.css'), encoding='utf-8') as _time_css:
    _USER_FEATURE_CSS += '\n' + _time_css.read()
with open(os.path.join(_ASSETS_DIR, 'time_dimension.js'), encoding='utf-8') as _time_js:
    _BLOCKS_JS = _BLOCKS_JS.rstrip()[:-1] + '\n' + _time_js.read() + '\n}'


# 志愿者专区：沿用原生 JS 与既有样式加载方式。
with open(os.path.join(_ASSETS_DIR, 'volunteer.css'), encoding='utf-8') as _volunteer_css:
    _USER_FEATURE_CSS += '\n' + _volunteer_css.read()
with open(os.path.join(_ASSETS_DIR, 'volunteer.js'), encoding='utf-8') as _volunteer_js:
    _BLOCKS_JS = _BLOCKS_JS.rstrip()[:-1] + '\n' + _volunteer_js.read() + '\n}'
for _volunteer_script in ('volunteer_events.js', 'volunteer_sandbox.js', 'volunteer_composer.js'):
    with open(os.path.join(_ASSETS_DIR, _volunteer_script), encoding='utf-8') as _volunteer_js:
        _BLOCKS_JS = _BLOCKS_JS.rstrip()[:-1] + '\n' + _volunteer_js.read() + '\n}'


# 顶层侧栏：使用原生页签，运行时样式兼容 Gradio 对 CSS 的作用域处理。
with open(os.path.join(_ASSETS_DIR, 'sidebar_navigation.css'), encoding='utf-8') as _sidebar_css:
    _SIDEBAR_CSS = _sidebar_css.read()
    _USER_FEATURE_CSS += '\n' + _SIDEBAR_CSS
with open(os.path.join(_ASSETS_DIR, 'sidebar_navigation.js'), encoding='utf-8') as _sidebar_js:
    _BLOCKS_JS = (_BLOCKS_JS.rstrip()[:-1] + '\nconst guideSidebarCss = '
                  + __import__('json').dumps(_SIDEBAR_CSS, ensure_ascii=False) + ';\n'
                  + _sidebar_js.read() + '\n}')


# 评论固定视窗：局部滚动，卡片事件继续由 Gradio 原生组件处理。
with open(os.path.join(_ASSETS_DIR, 'review_scroll.css'), encoding='utf-8') as _review_scroll_css:
    _REVIEW_SCROLL_CSS = _review_scroll_css.read()
    _USER_FEATURE_CSS += '\n' + _REVIEW_SCROLL_CSS
with open(os.path.join(_ASSETS_DIR, 'review_scroll.js'), encoding='utf-8') as _review_scroll_js:
    _BLOCKS_JS = (_BLOCKS_JS.rstrip()[:-1] + '\nconst reviewScrollCss = '
                  + __import__('json').dumps(_REVIEW_SCROLL_CSS, ensure_ascii=False) + ';\n'
                  + _review_scroll_js.read() + '\n}')


# 新个人主页：主体来源于个人主页.html，保留现有侧边栏与原生业务事件。
with open(os.path.join(_ASSETS_DIR, 'personal_dashboard.css'), encoding='utf-8') as _dashboard_css:
    _PERSONAL_DASHBOARD_CSS = _dashboard_css.read()
    _USER_FEATURE_CSS += '\n' + _PERSONAL_DASHBOARD_CSS
with open(os.path.join(_ASSETS_DIR, 'personal_dashboard.js'), encoding='utf-8') as _dashboard_js:
    _BLOCKS_JS = (_BLOCKS_JS.rstrip()[:-1] + '\nconst personalDashboardCss = '
                  + __import__('json').dumps(_PERSONAL_DASHBOARD_CSS, ensure_ascii=False) + ';\n'
                  + _dashboard_js.read() + '\n}')


with open(os.path.join(_ASSETS_DIR, 'scenic_center.css'), encoding='utf-8') as _center_css:
    _USER_FEATURE_CSS += '\n' + _center_css.read()
with open(os.path.join(_ASSETS_DIR, 'scenic_center.js'), encoding='utf-8') as _center_js:
    _BLOCKS_JS = _BLOCKS_JS.rstrip()[:-1] + '\n' + _center_js.read() + '\n}'

with open(os.path.join(_ASSETS_DIR, 'dialogue_analysis.js'), encoding='utf-8') as _analysis_js:
    _BLOCKS_JS = _BLOCKS_JS.rstrip()[:-1] + '\n' + _analysis_js.read() + '\n}'
with open(os.path.join(_ASSETS_DIR, 'operations_ai.css'), encoding='utf-8') as _ops_ai_css:
    _USER_FEATURE_CSS += '\n' + _ops_ai_css.read()
with open(os.path.join(_ASSETS_DIR, 'map_fullscreen.css'), encoding='utf-8') as _map_fullscreen_css:
    _MAP_FULLSCREEN_CSS = _map_fullscreen_css.read()
with open(os.path.join(_ASSETS_DIR, 'map_fullscreen.js'), encoding='utf-8') as _map_fullscreen_js:
    _BLOCKS_JS = (_BLOCKS_JS.rstrip()[:-1] + '\nconst mapFullscreenCss = '
                  + _json.dumps(_MAP_FULLSCREEN_CSS, ensure_ascii=False) + ';\n'
                  + _map_fullscreen_js.read() + '\n}')
with open(os.path.join(_ASSETS_DIR, 'review_events.js'), encoding='utf-8') as _review_events_js:
    _BLOCKS_JS = _BLOCKS_JS.rstrip()[:-1] + '\n' + _review_events_js.read() + '\n}'

from src.utils.ratings import build_star_rating, SCORE_KEYS, stars_text
with open(os.path.join(_ASSETS_DIR, 'star_rating.css'), encoding='utf-8') as _star_css:
    _STAR_RATING_CSS = _star_css.read()
    _USER_FEATURE_CSS += '\n' + _STAR_RATING_CSS
with open(os.path.join(_ASSETS_DIR, 'star_rating.js'), encoding='utf-8') as _star_js:
    _BLOCKS_JS = (_BLOCKS_JS.rstrip()[:-1] + '\nconst starRatingCss = '
                  + _json.dumps(_STAR_RATING_CSS, ensure_ascii=False) + ';\n'
                  + _star_js.read() + '\n}')


def sadtalker_demo(checkpoint_path='checkpoints', config_path='src/config'):
    scenic_sites.ensure_sites()
    global SADTALKER_INSTANCE, TTS_INSTANCE, LLM_INSTANCE
    voice_registry = VoiceRegistry()

    # --- 启动时预加载 ---
    print('=' * 50)
    print(f'[启动] 项目目录: {_HERE}')
    print('[评论审核] 已启用；管理入口：后台管理 → 游客评论审核')
    print('[启动] 预加载模型...')

    import torch
    print(f'[启动] CUDA: {torch.cuda.is_available()}  |  Device: {"cuda" if torch.cuda.is_available() else "CPU (慢!)"}')

    # size 必须把 PRESET 的值传进去。**漏了会静默出错**：SadTalker.__init__ 的
    # preload 分支不传 size 就按 256 建权重，而 _ensure_models_loaded 见到模型
    # 已存在就会跳过重建 —— 结果是拿 256 的权重渲染、再 cv2.resize 到 512，
    # 又糊又慢，日志里还看不出任何异常。
    SADTALKER_INSTANCE = SadTalker(checkpoint_path, config_path, preload=True,
                                   size=PRESET['size'])
    print('[启动] SadTalker 模型就绪')

    avatar_voices.ensure_defaults()
    TTS_INSTANCE = TTSTalker()
    LLM_INSTANCE = LLMTalker()

    # 景点配图表：显式调一次，把「N 张已就绪」提到启动阶段。
    # spot_images() 是**进程内缓存**，而原先只有第一位游客提问才会触发它 ——
    # 那行日志出现在第一位游客提问**之后**，看启动日志会以为配图根本没生效。
    _imgs = spot_images()
    # ⚠️ 只数**地图自带**的那 15 个：spot_images() 现在含后台新增的景点（2026-09-29），
    # 直接拿 len(_imgs) 跟 15 比会在「后台新增了一个带图的景点」时假报警 ——
    # 而这条警告的用处恰恰是「地图文件的 img 被改坏了」，报错了就没人再信它。
    _map_have = [n for n in _imgs if n in set(attraction_names())]
    if len(_map_have) != EXPECTED_SPOT_IMAGES:
        print(f'[配图] 警告：地图里的 {EXPECTED_SPOT_IMAGES} 个景点只解析到 {len(_map_have)} 张图片'
              f'—— 地图 ATTRACTIONS 里的 img 字段被改过、或 assets/spots 下的文件缺失。'
              f' 配图会静默变少，不会报错。')
    elif len(_imgs) > len(_map_have):
        print(f'[配图] 地图 {len(_map_have)} 张 + 后台新增 {len(_imgs) - len(_map_have)} 张，'
              f'共 {len(_imgs)} 张已就绪')

    # 游客上传图的归档目录：清掉超过保留期的日期目录（隐私图不无限期留）。
    _prune_uploads()

    print('=' * 50)

    # --- UI ---
    ensure_admin()
    with gr.Blocks(analytics_enabled=False, title="旗山万佛寺 · AI 数字导游",
                   css=CSS + _USER_FEATURE_CSS,
                   js=_BLOCKS_JS, theme=gr.themes.Soft()) as demo:

        user_state = gr.State(None)
        # 浏览器把「这是不是手机」报回来。服务端看不见视口，而「移动端不给管理后台」
        # 这条规矩必须在**服务端**判 —— 前端的 _admin_tab_js 是死的（见 :2955 那段
        # 注释：gradio 4.44.1 不执行 gr.HTML 里的 <script>），真正管事的是
        # handle_login 里那两个 gr.update(visible=show_ops / show_admin)。
        # 所以这里用 demo.load(None, None, device_state, js=...) 让浏览器算一次、
        # 把结果写进这个隐藏组件，登录时当参数读。
        # ⚠️ 这条 js-only load 在本版 gradio 上实测可行（探针
        #    tools/_shots/_gradio_jsload.py：390 宽读到 'mobile:390'、
        #    1400 宽读到 'desktop:1400'，并且真能经 Python 函数读出来）。
        device_state = gr.Textbox(value='', visible=False, elem_id='device-state')
        # ⚠️ 这两个 elem_id 不只是给探针用的：它们**内容为空、高度为 0**，但作为
        #    顶栏那一行 flex 的孩子，每个白占一份 16px 的 row-gap —— 两个加起来
        #    32px 的死白，全压在顶栏上方（实测顶栏被顶到 y=58，设计稿是 10px）。
        #    窄屏用 elem_id 把它们收掉，见 _BLOCKS_JS 里 MOBILE_CSS 的顶栏那节。
        #    内容虽然 display:none，里面的 <style> 照样生效（样式表不受祖先 display
        #    影响），<script> 也照样在解析时执行，所以显隐机制不受影响。
        admin_tab_hider = gr.HTML("", elem_id='admin-tab-hider')  # CSS/JS 注入：隐藏/显示管理后台标签
        login_hider = gr.HTML("", visible=True, elem_id='login-hider')        # CSS 注入：隐藏/显示登录遮罩（必须可见否则 style 标签不生效）

        # ---- 登录页（全屏固定遮罩，照设计稿 登录页.png 重建） ----
        # 版式说明见 _LOGIN_CSS 上面那段：设计稿 1672x941，所有坐标就是设计稿像素，
        # 由 --lg-u 等比缩放到屏幕上。整段样式**服务端铺进首屏**（不是运行时注入），
        # 所以背景图和标题字体不会先闪一下。
        #
        # 这里每一个 gr.HTML 都只是「一个绝对定位的块」，elem_id 前缀 lg-*；
        # 登录卡内部的那些用 lc-*，因为 _LOGIN_CSS 里 [id^="lg-"] 是通配的。
        with gr.Column(elem_id="login-overlay", elem_classes="login-overlay") as login_col:
            # 顶栏。@font-face 和背景图挂在这个块的 <style> 里 —— 它是首屏 HTML 的
            # 第一个节点，浏览器读到就开始取字体/背景，比等 JS 早得多。
            gr.HTML(
                "<style>" + _LOGIN_CSS + _APP_THEME_CSS + _VISITOR_FEATURE_CSS + "</style>"
                "<div class='lg-top-in'>"
                "<div class='lg-badge'>" + _LG_ICO_BRAND + "</div>"
                "<div class='lg-brand'>传图问导游</div>"
                "<div class='lg-sep'></div>"
                "<div class='lg-tag'>AI 让旅行更简单</div>"
                "</div>", elem_id="lg-top")
            # 主标题 + 手绘下划线 + 副标题
            scenic_login_hero = gr.HTML(
                # 逗号单独包一层：全角逗号的步进被 scaleX 放大成一道沟，见 .lg-c
                "<h1 class='lg-title'>"
                + _LOGIN_TITLE.replace('，', "<span class='lg-c'>，</span>") + "</h1>"
                + _LG_SQUIGGLE +
                "<p class='lg-sub'>" + _LOGIN_SUB + "</p>", elem_id="lg-hero")
            # 少女。assets/login/girl.png 由 tools/make_login_art.py 从设计稿里抠出来
            gr.HTML("<img src='/file=assets/login/girl.png' alt=''>", elem_id="lg-girl")
            # 三张功能卡
            scenic_login_features = gr.HTML(_login_feats_html(), elem_id="lg-feats")
            # 底部标语
            scenic_login_tag = gr.HTML("<div class='lg-tag-in'><span class='lg-rule'></span>"
                    "<span class='lg-tag-tx'>" + _LOGIN_TAGLINE + "</span>"
                    "<span class='lg-rule'></span></div>", elem_id="lg-tag")

            # -- 登录卡本体 --
            with gr.Column(elem_id="lg-card"):
                # 两个页签是真按钮（点击要走服务端切模式）；高亮条是旁边的
                # #lc-ind，由 _login_tab_js() 注入的 <style> 挪过去。
                with gr.Row(elem_id="lc-tabrow"):
                    login_tab = gr.Button("登录", elem_id="lc-tab-login")
                    reg_tab = gr.Button("注册", elem_id="lc-tab-reg")
                ind_html = gr.HTML(_login_tab_js('login'), elem_id="lc-ind")
                login_username = gr.Textbox(placeholder="账号 / 电话号码 / 邮箱",
                                            show_label=False, container=False,
                                            elem_id="lc-user")
                # ⚠️ 注册专有的两个框**必须夹在「账号」和「密码」中间**，不能像原先
                # 那样挂在密码后面。注册模式下 #lg-card 退回普通文档流（见
                # _VISITOR_FEATURE_CSS 里那条 :has(#lc-register:not(.hide))），
                # 五个框的先后完全由这里的构造顺序决定 —— 注册页要求的顺序是
                # 账号 → 手机号 → 邮箱 → 密码 → 再次输入密码，只有「账号、
                # 注册组、密码、确认密码」这个排法能拼出来。
                # 两个框都用 show_label/container 关掉标签、只留 placeholder：
                # 上面两个框就是这么写的，混着用会出现「有的框标签在上、有的框
                # 文字在里面」两种观感，那正是「排版乱」的来源。
                with gr.Column(visible=False, elem_id="lc-register") as registration_fields:
                    register_phone = gr.Textbox(placeholder="手机号（必填）", show_label=False,
                                                container=False, elem_id="lc-phone")
                    register_email = gr.Textbox(placeholder="邮箱（必填）", show_label=False,
                                                container=False, elem_id="lc-email")
                login_password = gr.Textbox(placeholder="密码", type="password",
                                            show_label=False, container=False,
                                            elem_id="lc-pass")
                # 确认密码。和手机号/邮箱一样只在注册模式露面，跟着
                # registration_fields 一起由 _switch_tab 开合 —— 两处必须同步，
                # 漏掉一处就会出现「登录页底下多一个空框」。
                register_confirm = gr.Textbox(placeholder="再次输入密码（必填）", type="password",
                                              show_label=False, container=False,
                                              visible=False, elem_id="lc-confirm")
                # 图标层（装饰 + 那个纯前端的眼睛）
                gr.HTML(
                    "<div class='lg-ico lg-ico-u'>" + _LG_ICO_USER + "</div>"
                    "<div class='lg-ico lg-ico-p'>" + _LG_ICO_LOCK + "</div>"
                    "<div class='lg-eye' title='显示密码'>" + _LG_ICO_EYE + "</div>",
                    elem_id="lc-ico")
                # 登录和注册是**同一个**提交按钮，切页签只改它的文字和行为，
                # 这样设计稿里那颗胶囊按钮就是唯一的提交入口。
                with gr.Row(elem_id="lc-submit"):
                    submit_btn = gr.Button("登录", elem_id="lc-go")
                login_msg = gr.Markdown("", elem_id="lc-msg")

            # 页签模式。服务端记住当前是登录还是注册，提交时按它分派。
            auth_mode = gr.State('login')

        # ---- 「本次游览偏好」浮层（登录后弹出，照 图1.png 的**功能**做） ----
        # 版式与理由见 _ROUTE_CSS 上面那段。三件事必须一起看：
        #
        #  ① 卡片按当前路线数量布局；超过九条时按批切换。
        #     卡槽固定，路线与页码在每个浏览器会话中独立更新。
        #  ② route_signal 是**唯一**的状态载体：它既是 chat_handler 读的「本次取向」，
        #     也是 _BLOCKS_JS 拿去点亮地图的开关（见那边 [route-signal] 那段）。
        #     用一个隐藏 Textbox 而不是 gr.State，就是因为 gr.State 不在 DOM 里，
        #     父窗口那段 JS 读不到。用 route_id 而不是下标：地图高亮认的也是 id。
        #  ③ 点卡片就**立刻**生效（写 signal），「开启本次游览」只是关掉浮层，
        #     「暂时跳过」= 撤销并关掉。这样选完马上能在「景区地图」看到那条路线
        #     被点亮，不用等一个额外的提交动作。
        from src.utils.visit_overlay import page_layout

        def _visit_card_css(layout):
            styles = [f'#rt-grid {{ --route-columns: {layout["columns"]}; }}']
            for index, pref in enumerate(layout['cards'], 1):
                if pref is None:
                    continue
                summary = pref['subtitle'] + ' → ' + visit_option_summary(pref)
                value = _json.dumps(summary, ensure_ascii=False).replace('<', r'\3c ').replace('>', r'\3e ')
                styles.append(f'#rt-card-{index} {{ --route-summary: {value}; }}')
            return '<style>' + '\n'.join(styles) + '</style>'
        # 必须可见，否则里面的 <style> 不生效 —— 同 login_hider 那条注释。
        # 初始内容为空串：隐藏态由 _ROUTE_CSS 自己那条不带 !important 的
        # display:none 负责（这样 _route_hider_js 的显示规则才压得过它）。
        route_hider = gr.HTML("", visible=True, elem_id='route-hider')
        with gr.Column(visible=False, elem_id="route-overlay", elem_classes="route-overlay"):
            gr.HTML("<style>" + _ROUTE_CSS + "</style>")
            with gr.Column(elem_id="rt-card"):
                scenic_visit_head = gr.HTML("<div class='rt-kicker'>本次游览偏好</div>"
                        "<h2 class='rt-title'>今天想怎样游万佛寺？</h2>"
                        "<p class='rt-sub'>选择一个更接近您的游览方式，"
                        "小灵会用更合适的节奏陪伴您。</p>",
                        elem_id="rt-head")
                route_btns = []
                _initial_layout = page_layout(current_preferences())
                route_page = gr.State({'page': 0, 'ids': [p['route_id'] if p else None for p in _initial_layout['cards']]})
                with gr.Column(elem_id='rt-grid'):
                    for _slot, _pref in enumerate(_initial_layout['cards']):
                        route_btns.append(gr.Button(
                            _pref['title'] if _pref else '暂无路线', interactive=bool(_pref),
                            visible=_slot < _initial_layout['capacity'], min_width=0,
                            elem_classes='rt-option', elem_id='rt-card-%d' % (_slot + 1)))
                route_card_style = gr.HTML(_visit_card_css(_initial_layout), elem_id='rt-card-style')
                route_next = gr.Button('换一批', visible=_initial_layout['pages'] > 1,
                                       size='sm', min_width=0, elem_id='rt-next-batch')
                route_pick_msg = gr.Markdown("", elem_id="rt-msg")
                # 隐藏的信号线。**不要**给它 show_label / 改 visible=True ——
                # 它只是个跨端传值的载体，画出来毫无意义。
                route_signal = gr.Textbox(value='', visible=False,
                                          elem_id='route-signal')
                with gr.Row(elem_id="rt-actions"):
                    route_skip_btn = gr.Button("暂时跳过", elem_id="rt-skip")
                    route_go_btn = gr.Button("开启本次游览", elem_id="rt-go")
                gr.HTML("<div class='rt-note'>本次选择用于导览取向，"
                        "可在个人中心保存为默认偏好</div>", elem_id="rt-foot")

        def _visit_pick_outputs(route_id, page=None):
            """Refresh the cards without tying a route's identity to its card slot."""
            pref = visit_preference(route_id) if route_id else None
            if not pref and route_id != NO_ROUTE:
                route_id = ''
            md = (f"已选：**{pref['title']}** → {visit_option_summary(pref)}"
                  if pref else ('' if current_preferences() else '当前景区暂无游览路线。'))
            layout = page_layout(current_preferences(), route_id, page)
            buttons = tuple(gr.update(
                value=card['title'] if card else '暂无路线', visible=i < layout['capacity'],
                interactive=bool(card),
                variant='primary' if card and card['route_id'] == route_id else 'secondary')
                for i, card in enumerate(layout['cards']))
            return ((route_id, md) + buttons +
                    (_visit_card_css(layout),
                     {'page': layout['page'], 'ids': [p['route_id'] if p else None for p in layout['cards']]},
                     gr.update(visible=layout['pages'] > 1)))

        def _make_visit_picker(idx):
            def _pick(page, selected):
                ids = page.get('ids', []) if isinstance(page, dict) else []
                route_id = ids[idx] if idx < len(ids) else None
                pref = visit_preference(route_id) if route_id else None
                return _visit_pick_outputs(pref['route_id'] if pref else '')
            return _pick

        VISIT_PICK_OUTPUTS = [route_signal, route_pick_msg] + route_btns + [route_card_style, route_page, route_next]
        for _i, _btn in enumerate(route_btns):
            _btn.click(fn=_make_visit_picker(_i), inputs=[route_page, route_signal],
                       outputs=VISIT_PICK_OUTPUTS, show_progress="hidden")

        def _visit_next_batch(page, selected):
            layout = page_layout(current_preferences(), selected, page)
            return _visit_pick_outputs(selected, (layout['page'] + 1) % layout['pages'])[1:]

        route_next.click(_visit_next_batch, [route_page, route_signal], VISIT_PICK_OUTPUTS[1:],
                         show_progress='hidden')

        def _visit_skip():
            """暂时跳过 = **撤销并关掉**。

            「撤销」这一半是刻意的：点卡片就已经生效了（见上面第 ③ 条），
            所以「跳过」必须把它撤回去，否则游客点了跳过、地图上还是亮着他刚选的那条，
            而他会以为跳过没生效。
            """
            return (_route_hider_js(True),) + _visit_pick_outputs('')

        route_skip_btn.click(fn=_visit_skip, inputs=[],
                             outputs=[route_hider] + VISIT_PICK_OUTPUTS,
                             show_progress="hidden")
        # 「开启本次游览」不写任何值 —— 选择在点卡片那一刻就已经落进 route_signal 了。
        # 它只负责关浮层，所以输出只有一个。多写输出反而要在这里重复一遍状态。
        route_go_btn.click(fn=lambda: _route_hider_js(True), inputs=[],
                           outputs=[route_hider], show_progress="hidden")

        def _open_visit_overlay(current_route_id):
            """重新打开浮层时刷新路线资料及选中状态；False 表示显示浮层。"""
            return (_route_hider_js(False),) + _visit_pick_outputs(current_route_id or '')

        # ---- 主界面头部（登录后可见，固定顶栏：标题+按钮） ----
        with gr.Row(visible=False, elem_classes="top-bar", elem_id="app-header") as header_row:
            scenic_header = gr.HTML("<span class='top-title'>旗山万佛寺 · AI 数字导游</span>")
            user_info = gr.Markdown("", elem_classes="status-ok")
            # 曾经是「重开本次游览偏好浮层」的顶栏入口。**2026-09-29 用户拍板撤掉**：
            # 顶栏只留「修改密码」「退出登录」两颗，所以这里是 `visible=False`。
            # ⚠️ 这一天它被改过两次，别只看一半就"修"回去：
            #    第一版原本是 `visible=False`，是因为**没人改它**而变成死按钮 ——
            #    「暂时跳过」之后再也回不去，所以上一版改成了 True。
            #    用户看过之后的选择是「顶栏不要这个选项」，于是又改回 False。
            #    这次是**有意在所有宽度都藏**，不是当初那个 bug。
            # ⚠️ 功能没丢：重开那条路交给「游览偏好」**标签页**（#visit-planner-tab，
            #    一直都在，probe_visit_tab.py 全程真鼠标地断着它）；浮层本身登录后
            #    照样自动弹（handle_login 成功分支 + probe_route_pick 第 0 步）。
            #    恢复只改这一个词，下面 .click 那一行原样留着就是为这个。
            # ⚠️ 窄屏那条 @media 640 的 `#route-open-btn{display:none}` 现在多余了，
            #    但留着无害，删了反而是无谓的改动 —— 别顺手清它。
            #    另：gradio 的监听挂在元素上、与 display 无关，所以程序化 .click()
            #    仍然能触发（探针量版面时用得上），但**游客点不到**。
            route_open_btn = gr.Button("游览偏好", visible=False, size='sm', variant='secondary',
                                       elem_classes="top-btn", elem_id="route-open-btn")
            personal_home_btn = gr.Button('',
                                          size='sm', scale=0, min_width=44,
                                          elem_id='personal-home-btn', elem_classes='top-btn')
            personal_entry = gr.HTML('', elem_id='personal-entry')

        route_open_btn.click(fn=_open_visit_overlay, inputs=[route_signal],
                             outputs=[route_hider] + VISIT_PICK_OUTPUTS,
                             show_progress="hidden")

        # 所有角色共用的个人主页，底部集中放置账号操作。
        with gr.Column(visible=False, elem_id='personal-home') as personal_page:
            with gr.Row(elem_id='personal-page-heading'):
                gr.Markdown('# 个人中心')
                personal_back_btn = gr.Button('返回应用', size='sm', scale=0, elem_id='personal-back')
            center = build_personal_center(user_state)
            personal_content = center.content
            # 产品建议统一在个人中心提交，沿用原有私有建议库。
            with gr.Accordion("产品建议", open=False, elem_id="personal-product-suggestion", elem_classes='personal-drawer') as product_suggestion_panel:
                gr.Markdown('向产品团队提出产品建议，仅供内部查看。提交记录可在上方“我的反馈”中查看。游览评价请在“游客评论区”发布。')
                fb_rating = build_star_rating("产品体验评分（必选）", elem_id="product-suggestion-rating")
                fb_comment = gr.Textbox(label="产品建议内容", lines=3, placeholder="说说您希望改进的功能或体验（可选）",
                                        elem_id="product-suggestion-comment")
                fb_submit = gr.Button("提交产品建议", variant='primary', elem_id="product-suggestion-submit")
                fb_result = gr.Markdown("", elem_id="product-suggestion-result")
            fb_submit.click(submit_feedback, [fb_rating, fb_comment, user_state],
                            [fb_result, fb_rating, fb_comment], show_progress='hidden').then(
                center.refresh_feedback, [user_state], center.feedback_outputs, show_progress='hidden')
            user_state.change(lambda: (gr.update(open=False), None, '', ''),
                              outputs=[product_suggestion_panel, fb_rating, fb_comment, fb_result], show_progress='hidden')
            with gr.Row(visible=False, elem_id='personal-password-form', elem_classes='personal-drawer') as change_pwd_row:
                with gr.Column():
                    gr.Markdown("### 修改密码")
                    pwd_old = gr.Textbox(label="旧密码", type="password")
                    pwd_new = gr.Textbox(label="新密码", type="password")
                    pwd_confirm = gr.Textbox(label="确认新密码", type="password")
                    with gr.Row():
                        pwd_submit_btn = gr.Button("确认修改", variant='primary', size='sm')
                        pwd_cancel_btn = gr.Button("取消", size='sm')
                    pwd_msg = gr.Markdown("")
            with gr.Row(elem_id='personal-actions'):
                change_pwd_btn = gr.Button('修改密码', variant='secondary', elem_id='personal-change-password')
                logout_btn = gr.Button('切换用户', variant='secondary', elem_id='personal-switch-user')

        with gr.Tabs(visible=False, elem_id="main-tabs") as tabs:

            # =================================================================
            # Tab 1: AI 数字导游
            # =================================================================
            with gr.TabItem("AI 数字导游", id='guide'):

                # 上半行：形象 + 设置（左）+ 对话（右）
                with gr.Row():
                    with gr.Column(scale=1, min_width=360):
                        gr.Markdown("### 数字人形象")
                        avatar_list = list_avatars()
                        avatar_choices = [name for name, _ in avatar_list]
                        # 默认是「导游小灵」（实时 Live2D），照片形象排在它后面。
                        # 下拉框的选择就是模式开关 —— 原来那个「实时 / 精细」的 Radio
                        # 已删除，避免两个控件各说各话。
                        avatar_dropdown = gr.Dropdown(
                            label="选择形象",
                            choices=live2d_avatars.names() + avatar_choices,
                            value=_LIVE2D_CHOICE, interactive=True
                        )
                        # 显隐一律挂在容器 Column 上而不是里面的组件上：只藏组件的话
                        # 外层会留下一条带内边距的空行（这个坑下面 video_row 也有）。
                        # elem_classes 是给 CSS 用的，见 .live2d-col 那条规则：
                        # 它让这个容器**照常涨满整列**（flex-grow:1），再让里面的
                        # .live2d-wrap 撑满它 —— 左栏一点剩余空白都不剩，「语音音色 /
                        # AI 模型」板块自然落在最底，和右栏下边界严格对齐。
                        # 反过来（关掉 flex-grow）会让板块悬在半空、下边界对不上，
                        # 2026-09-18 试过又退回来了，别改。
                        with gr.Column(visible=True, elem_classes="live2d-col") as live2d_col:
                            live2d_panel = gr.HTML(
                                _build_live2d_html(), elem_classes="live2d-wrap"
                            )
                        # 这一层是**模式开关**（visible=False = 当前是 Live2D 模式）
                        # 兼看门狗的挂点：`_BLOCKS_JS` 里那条看门狗按这个 id 找舞台、
                        # 按 offsetParent 判它可不可见、把 .guide-video-on 加在它身上。
                        # ⚠️ 它**不是**覆盖层的定位上下文（它是 flex-grow:1 撑高的，
                        # 比形象图高 189px），定位上下文是里面那层 guide-photo-stage。
                        with gr.Column(visible=False, elem_id="guide-photo-col") as photo_col:
                            # 里面**再套一层 Column**（guide-photo-stage），不是为了版式，
                            # 是为了给覆盖层一个贴身的定位上下文 —— 见下面 CSS 里
                            # #guide-photo-stage 那段，以及 tools/_shots/_photocol_geom.py。
                            with gr.Column(elem_id="guide-photo-stage"):
                                # 不设 width、只留 elem_classes：撑满整栏的事交给 CSS 的
                                # .guide-photo 那条规则（它要覆盖掉后台上传区域的 320px 上限）。
                                # 写死 width=300 会在这条 360px 的栏里左右各留一条缝，
                                # 和上下两个下拉框对不齐。
                                avatar_preview = gr.Image(
                                    label="", type="filepath", height=320,
                                    value=None, show_label=False, interactive=False,
                                    elem_classes="guide-photo"
                                )
                                # ⚠️ height= 是这块的**唯一源头**，别去 CSS 里改尺寸：
                                # 它落成 `.video-wrap` 上的内联 `style="height:360px"`，
                                # 内联样式压得过任何不带 !important 的规则，CSS 改了也不生效。
                                # 360 不是审美数字，是**照着放大倍率倒推**的：源是 256x256，
                                # 卡片高 360 -> contain 按短边铺满 -> 内容 360px -> 放大 1.41 倍。
                                # 原先 540 -> 放大 2.11 倍，是「脸糊」里**显示端那一半**的根因
                                # （另一半在生成侧，见上面 PRESET 那段注释，显示端修不了）。
                                # 判据与实测见 tools/_shots/probe_video_size.py。
                                #
                                # 2026-09-28 位置变更：原来在页面下方一个独立的 video_row
                                # 里（旁边还有那个「🎬 生成数字人视频」按钮，已删）。现在搬进
                                # 左栏、盖在静态形象图上 —— 因为需求是「回复后静态图**变成**
                                # 数字人视频」，不是「图下面多出一个视频」。
                                # **height=360 一个字没改**（改的是它的有效尺寸，靠 CSS
                                # 在 #guide-photo-stage 里把它拉成 inset:0 跟形象图同框）。
                                # 这两条数各自被 tools/check_scenic_alignment.py 的
                                # §14.4k 钉着，改之前先去看那两条断言。
                                gen_video = gr.Video(
                                    label="", format="mp4", height=360,
                                    show_label=False, elem_classes="video-wrap"
                                )
                        gr.Markdown("---")
                        voice_choices, default_voice = avatar_voices.selection(_LIVE2D_CHOICE)
                        default_language = personal_settings.voice_language(default_voice) or 'zh-CN'
                        with gr.Group(elem_id='guide-speech-settings'):
                            language_select = gr.Dropdown(personal_settings.language_choices(_LIVE2D_CHOICE),
                                                          value=default_language, label='讲解语言', elem_id='guide-language')
                            voice_select = gr.Dropdown(
                                label="语音音色",
                                choices=personal_settings.voice_choices(_LIVE2D_CHOICE, default_language),
                                value=default_voice, elem_id='guide-voice'
                            )
                            model_select = gr.Dropdown(
                                label="AI 模型",
                                choices=list(LLM_INSTANCE.models.keys()),
                                value=LLM_INSTANCE.default_model, elem_id='guide-model'
                            )
                        preference_notice = gr.Markdown('', elem_id='guide-preference-notice')
                        # 「个性化导览推荐」勾选框已去掉（改为恒定开启，见 _PERSONALIZED_MODE）。

                    # elem_id="chat-col" 只为一件事：给右上角那个「关掉 AI 语音」的
                    # 小圆钮当定位祖先（_BLOCKS_JS 里给它设 position:relative，
                    # 圆钮再绝对定位到右上角）。圆钮是运行时注入的节点、不占布局，
                    # 所以这个 id 不影响任何既有规则；CSS 里也没有规则指向它。
                    with gr.Column(scale=3, elem_id="chat-col"):
                        # elem_id 是景区地图做问答联动时的 DOM 钩子：地图页在 iframe 里
                        # 通过 parent.document.getElementById('main-chatbot') 观察游客消息。
                        # 没有它就只能在 Gradio 的内部类名上瞎猜，升级一次就废。
                        # 2026-09-26 药丸化：高度 620 → 791。这不是「顺手放大」，而是
                        # 右边那三笔账里的一笔 —— 输入行从 243 压到 72（腾出 171px），
                        # 这 171px 原样加到聊天框上，右栏总高才守住 879：
                        #     879 = 791(聊天框) + 16(间距) + 72(药丸行)
                        # 改任何一个都要重算另两个，否则左栏那张 Live2D 卡片会被
                        # 压扁或撑高（2026-09-26 实测过一次 510 → 375）。
                        #
                        # 空态（placeholder）是照参考图 `新界面排版.png` 重画的：
                        # 图标必须是**内联 `<svg>`**，不能用 `<img src="data:...">` ——
                        # 这段字符串是当 HTML 注入的，要过一遍 DOMPurify，
                        # 而 `data:` 不在它的默认白名单里，img 会被整个剥掉。
                        # svg / path / defs / linearGradient / stop(含 stop-color) 都查过，
                        # 全在白名单里（见 gradio 前端 assets 里那份 DOMPurify）。
                        # 文字颜色用 var(--body-text-color*) 而不是写死灰 —— 页面是浅色主题，
                        # 但硬编码的颜色在 Gradio 换主题时会变成看不见的字。
                        history_open = gr.Button("◷", elem_id="chat-history-open", min_width=32)
                        voice_call_open = gr.Button("电话", elem_id="voice-call-open", min_width=30)
                        with gr.Column(visible=False, elem_id="chat-history-panel") as history_panel:
                            with gr.Row():
                                gr.Markdown("### 我的历史聊天记录")
                                history_close = gr.Button("关闭", size="sm", min_width=60)
                            history_search = gr.Textbox(label="搜索历史提问或回复", placeholder="输入关键词，留空查看全部")
                            history_search_btn = gr.Button("搜索", size="sm")
                            history_choices = gr.Dropdown([], label="选择历史对话", interactive=True)
                            with gr.Row():
                                history_prev = gr.Button("上一页", size="sm")
                                history_next = gr.Button("下一页", size="sm")
                            history_page_label = gr.Markdown()
                            history_content = gr.HTML()
                            history_page_state = gr.State(0)

                        def _history_page(user, keyword, index):
                            choices, index, label = chat_history.page(user, keyword, index)
                            selected = choices[0][1] if choices else None
                            return gr.update(choices=choices, value=selected), index, label, chat_history.detail(user, selected)

                        def _open_history(user):
                            return (gr.update(visible=True), '') + _history_page(user, '', 0)

                        history_outputs = [history_choices, history_page_state, history_page_label, history_content]
                        history_open.click(_open_history, [user_state], [history_panel, history_search] + history_outputs, show_progress="hidden")
                        history_close.click(lambda: gr.update(visible=False), outputs=[history_panel], show_progress="hidden")
                        history_search_btn.click(lambda user, keyword: _history_page(user, keyword, 0),
                                                 [user_state, history_search], history_outputs, show_progress="hidden")
                        history_search.submit(lambda user, keyword: _history_page(user, keyword, 0),
                                              [user_state, history_search], history_outputs, show_progress="hidden")
                        for button, delta in ((history_prev,-1), (history_next,1)):
                            button.click(lambda user, keyword, index, delta=delta: _history_page(user, keyword, index + delta),
                                         [user_state, history_search, history_page_state], history_outputs, show_progress="hidden")
                        history_choices.change(chat_history.detail, [user_state, history_choices], [history_content], show_progress="hidden")

                        chatbot = gr.Chatbot(
                            label="", height=791, show_label=False, type="messages",
                            elem_id="main-chatbot",
                            placeholder=(
                                "<div style='display:flex;flex-direction:column;align-items:center;"
                                "justify-content:center;height:100%;text-align:center;'>"
                                "<svg width='104' height='104' viewBox='0 0 96 96' fill='none' "
                                "xmlns='http://www.w3.org/2000/svg'>"
                                "<defs><linearGradient id='pinGrad' x1='0' y1='0' x2='1' y2='1'>"
                                "<stop offset='0%' stop-color='#a78bfa'/>"
                                "<stop offset='100%' stop-color='#6d28d9'/>"
                                "</linearGradient></defs>"
                                "<path d='M48 16 L18 29 L18 78 L48 65 L78 78 L78 29 Z' "
                                "stroke='url(#pinGrad)' stroke-width='4' stroke-linejoin='round'/>"
                                "<path d='M48 16 L48 65' stroke='url(#pinGrad)' stroke-width='4'/>"
                                "<path d='M48 30 C41 30 36 35 36 42 C36 47 41 53 48 61 "
                                "C55 53 60 47 60 42 C60 35 55 30 48 30 Z' "
                                "stroke='url(#pinGrad)' stroke-width='4' stroke-linejoin='round' "
                                "fill='#fff'/>"
                                "<circle cx='48' cy='42' r='4' fill='url(#pinGrad)'/>"
                                "<path d='M11 40 L4 36 M85 40 L92 36' stroke='url(#pinGrad)' "
                                "stroke-width='4' stroke-linecap='round'/>"
                                "</svg>"
                                "<div style='font-size:22px;font-weight:700;margin-top:18px;"
                                "color:var(--body-text-color);' class='service-welcome-title'>欢迎使用 传图问导游</div>"
                                "<div style='font-size:14px;margin-top:10px;"
                                "color:var(--body-text-color-subdued);' class='service-welcome-text'>"
                                "上传图片或语音提问，开启你的旅行咨询之旅</div>"
                                "</div>"
                            ))
                        # 语音先出：约 2 秒即可听到回答，无需等待视频渲染。
                        # 2026-09-26：这个控件不再显示在页面上（CSS 里
                        # .guide-audio 把它 display:none 掉），但**组件照常挂载、
                        # 音频照常自动播** —— 数字人的口型就是靠这段音频驱动的。
                        #   ⚠️ 别改成 visible=False：那样 gradio 真的不渲染组件内部，
                        #      wavesurfer 起不来，声音和 Live2D 口型会**一起**没。
                        #   ⚠️ 别删组件：它占着 CHAT_OUTPUTS 的第 3 个位置，删它要
                        #      同步 6 元组 + _reset_chat_session 的 7 元组 +
                        #      SESSION_OUTPUTS 的 16 元组。
                        #   ⚠️ 2026-09-28 起它还是**数字人视频的声道**：照片形象下
                        #      语音不再由 chat_handler 下发，改由 render_video_handler
                        #      的第一段跟画面一起交出来（声画一起出）。删了它视频就
                        #      永远没声音。
                        #   ⚠️ 它占 134px（块高 119 + 一个 16px 间距），这 134px 已经
                        #      补给输入框了，见 CSS 里 .guide-input 那条 ——
                        #      两处是一对，动一个必须重算另一个。
                        # elem_id 留着给 live2d.html 的 findParentAudio 查（那条是
                        # 兜底路径，实测恒 null）。真正生效的是那边挂的
                        # HTMLMediaElement.prototype 钩子 —— 所以「藏掉组件」不会
                        # 因为 id 查不到而坏口型，只要音频还在播就照旧触发。
                        answer_audio = gr.Audio(label="🔊 语音回答", type="filepath",
                                                autoplay=True, elem_id="guide-audio",
                                                elem_classes="guide-audio")
                        # [改动 1] 推荐提问位于对话内容之后、输入框之前；事件绑定保持不变。
                        with gr.Column(elem_id="popular-questions"):
                            gr.Markdown("推荐提问", elem_id="popular-title")
                            popular_buttons = [gr.Button("", visible=False, elem_classes="popular-question") for _ in range(3)]

                        # elem_classes 只为一件事服务：把这一行钉成**不换行**。
                        # 见 CSS 里 .chat-input-row 那一段 —— 这一行的成员 + 各自
                        # min_width 加起来正好卡在可用宽度的边上，宽度稍有变化
                        # （实测：just 移动一下左右两栏的比例就会）第四个成员
                        # （麦克风）就被挤到第二行，整个输入行从 108px 变成 196px。
                        # 2026-09-25 换上传控件时真的触发了这一下。
                        with gr.Row(elem_classes="chat-input-row"):
                            # 上传控件是这一行的**第四个成员**，位置与麦克风对称。
                            # 加在这里不会造成任何错位：下面那两组 inputs 是按**位置**
                            # 对应函数形参的，而 user_image 只出现在 _show_user_msg 的
                            # inputs 里，那个列表是独立维护的。
                            # 2026-09-25：由 gr.Image 换成 gr.Gallery，为了「一次能传多张」。
                            # gr.Image 在 4.44.1 里**没有** file_count 参数（它的前端
                            # <input multiple> 恒为 undefined），而 Gallery 的上传端是
                            # 硬编码多选的。⚠️ Gallery 的 Python 签名里同样**没有**
                            # file_count —— 照着 Image 的习惯写上去会直接 TypeError。
                            #
                            # 沿用 elem_classes="chat-upload"：1724-1728 那条救火覆盖
                            # 挂在它上面，且输出表的位置契约完全不用动（CHAT_OUTPUTS /
                            # SESSION_OUTPUTS / _reset_chat_session / clear_btn 链都不改）。
                            #
                            # 代价（已知、接受）：Gallery 有图之后只剩缩略图网格和一个
                            # 「清空/重选整批」，**没有单张删除**；也不支持粘贴。
                            user_image = gr.Gallery(
                                label="", show_label=False, container=False,
                                height=56, columns=3, rows=1, object_fit="cover",
                                allow_preview=True, preview=None,
                                show_download_button=False,
                                show_fullscreen_button=True,
                                # 2026-09-26 药丸化：104 → 56，与麦克风/发送同属「一个圆钮」
                                # 的尺寸。空态是个圆「+」；选完图由 CSS 展开到 176px 放缩略图
                                # （运行时注入的那条 :has() 规则，见 _BLOCKS_JS）。
                                # min_width 必须跟着 height 一起改：Gradio 的 Row 会给每个
                                # 成员挂 min-width，nowrap 下这几个下限之和得卡进可用宽度。
                                # 旧版是 104+160+80+100=492（可用 497，余量只有 5px，注释里
                                # 那句「再加一点就溢出」是真的）；药丸两版之后是
                                # 56+88+56=200（2026-09-27 条里只剩三个成员），
                                # 宽裕得多 —— 但「别随手改大」这条依然成立。
                                scale=0, min_width=56,
                                elem_classes="chat-upload"
                            )
                            # elem_classes 只为一件事：CSS 里那条高度规则要挂到它身上。
                            # 用类名而不是 id：css= 串里类名选择器是**实测生效**的
                            # （.chat-upload / .top-btn / .live2d-col 都在用），
                            # 而 id 选择器在那儿没有先例。
                            #
                            # ⚠️ **lines=1 必须配 max_lines=2，两个数缺一不可** —— 这不是
                            # 样式口味，是 gradio 4.44.1 的提交门槛（从 Textbox 前端 bundle
                            # 里读出来的两条判定）：
                            #   提交：n.key==="Enter" && !n.shiftKey && lines===1 && max_lines>=1
                            #   渲染：(lines===1 && max_lines===1) ? <input> : <textarea rows=lines>
                            # 于是只有三档，没有第四种：
                            #   lines=1, max_lines 不设 → <textarea>，回车**根本不发 submit**
                            #                             （max_lines 是 undefined，max_lines>=1 为假）
                            #   lines=1, max_lines=1    → 渲染成 <input>，砸掉所有
                            #                             .guide-input textarea 选择器
                            #   lines=1, max_lines=2    → <textarea> + 回车发 ✅ 取这一档
                            # 第一档最阴：页面不报错、发送按钮照常能用，只有回车静默失灵。
                            # 想改这两个数，先把上面两行判定重读一遍。
                            #
                            # ⚠️ min_width=88 是**窄屏的收缩下限**，不是桌面尺寸 ——
                            # 桌面它伸到 270（scale=1）。gradio 会把这个数写成
                            # 「min-width: min(88px, 100%)」**内联**在组件外层上，
                            # 所以它就是这个成员缩不下去的那条线。
                            # 药丸在 360 屏上的账：可用 316（360 减容器与行的内边距），
                            # 成员至少 56+88+56 = 200（2026-09-27 条里只剩三个成员），
                            # 加 2 个 6px 间距 = 212，放得下、还剩 100px 给输入框伸张。
                            # 原来写 120 时下限顶到 336 > 316：实测 row 的
                            # scrollWidth 330 / clientWidth 316，**横向溢出 14px**
                            # （2026-09-27 探针在 360 上量到）。溢出 14px 的表现不是
                            # 「挤一挤」，是最后那个麦克风被切掉一点。
                            user_input = gr.Textbox(
                                label="", lines=1, max_lines=2, scale=1, min_width=88,
                                placeholder="请说出你的问题......",
                                show_label=False, elem_classes="guide-input"
                            )
                            # 2026-09-26 药丸化：这两个按钮原来套着一层
                            # gr.Column(scale=0, min_width=80) 上下堆叠；药丸只有 72px 高、
                            # 放不下两层，所以把那层壳去掉、两个按钮直接当 Row 的成员**横排**。
                            # 拆壳不影响任何事件绑定：点击处理挂在组件自己身上，跟在 Row 里的
                            # 位置无关；check_scenic_alignment 那条「nowrap pin 还在」查的是
                            # Row 的类名，也不是成员数。
                            #   ⚠️ size='lg' 必须去掉 —— 它带的 padding 会把按钮撑出药丸高度。
                            #   ⚠️ 文字**保留**（别改成空串）：5 个探针是按 textContent 找按钮的，
                            #      无障碍名也在里头；圆钮的图标由 CSS 的 font-size:0 + ::after 画
                            #      （同 .chat-upload 空态那套手法，见 CSS 里那段注释）。
                            # 2026-09-27 第二版（用户：条里只留 + / 输入框 / 麦克风）：
                            #   · send_btn 从 48 的三角按钮变成 **56 的圆钮、图标是向上的箭头**，
                            #     平时 display:none，输入框**有字**时才顶替麦克风出场；
                            #   · clear_btn **只藏不拆**（CSS 里一条 display:none）——
                            #     组件还在 Row 里，下面 clear_btn.click(...) 那条链
                            #     一个字都没动，按 textContent 找它的探针也照旧找得到。
                            send_btn = gr.Button("发送", variant='primary', elem_classes="pill-btn")
                            clear_btn = gr.Button("清空", elem_classes="pill-btn")
                            # elem_id 只为给那圈圆钮样式一个**隔离**槽位：answer_audio 也是
                            # 个 gr.Audio，不隔离的话通用规则会误伤它（它被 display:none 藏着，
                            # 真误伤了页面上看不出来）。
                            # min_width 56 = 药丸里那个圆钮的直径；scale=0 表示不参与伸张。
                            voice_audio = gr.Audio(
                                label="", type="filepath", sources=["microphone"],
                                show_label=False, elem_id="voice-audio",
                                scale=0, min_width=56
                            )
                        # 2026-09-18：输入框下面原本有一行提示文字（先是 .status-ok 的
                        # 「就绪，向导游小灵提问吧」，后来与语音识别反馈合成一行）。
                        # 按需求**整行删除** —— 输入框下面不再留任何提示性文字，
                        # 这段高度省出来给左右两栏对齐（该行连外距共占 16px）。
                        # 原本显示在这里的反馈各自改走别处，都不占布局，见 _chat_out。

                # 2026-09-28：这里原来是一个独立的 video_row（「🎬 生成数字人视频」
                # 按钮 + gen_video + 一行提示文字），**整块删除**。
                # 视频搬进了左栏的 photo_col 里当覆盖层，按钮按需求彻底删掉（不留兜底），
                # 提示文字跟着一起去 —— 它讲的「点击上方按钮」已经不存在了。
                # 想找那块的历史请看 git log，别在这里留半截注释。


                # 事件绑定
                chat_history_state = gr.State([])
                pending_msg = gr.State("")
                # 本轮游客上传的图片路径列表。与 pending_msg 同理，是个**交接槽**：
                # _show_user_msg 发完消息就把上传控件清空，清空后的值在紧接着的
                # .then() 里读到的就是 None —— 所以图片必须先转录进 State，
                # 不能直接拿 user_image 当 chat_handler 的输入。
                pending_images = gr.State([])
                # 待渲染载荷：{audio, image, text}，由 chat_handler 写入、链上
                # render_video_handler 读取（原来是渲染按钮读，按钮已删）
                render_payload = gr.State(None)

                # 通话状态独立于普通问答链；只有已登录回调能签发一次性凭证。
                voice_call_ticket = gr.Textbox('', show_label=False, elem_id='voice-call-ticket')
                voice_call_sync = gr.Button('同步通话记录', elem_id='voice-call-sync')

                def _start_voice_call(user, avatar, voice, language, model, route, history, previous):
                    try:
                        if model not in getattr(LLM_INSTANCE, 'models', {}):
                            model = getattr(LLM_INSTANCE, 'default_model', model)
                        voice_registry.revoke(previous)
                        return voice_registry.issue(user, avatar, voice, language, model, route, history)
                    except (PermissionError, ValueError) as exc:
                        return _json.dumps({'error': str(exc)}, ensure_ascii=False)

                voice_call_open.click(_start_voice_call,
                                      [user_state, avatar_dropdown, voice_select, language_select,
                                       model_select, route_signal, chat_history_state, voice_call_ticket], [voice_call_ticket],
                                      queue=False, show_progress='hidden').then(
                    None, [voice_call_ticket], None,
                    js="(ticket) => { if (window.GuideVoiceCall) window.GuideVoiceCall.authorize(ticket); }",
                    show_progress='hidden')

                def _sync_voice_call(user, ticket, history):
                    if not ticket:
                        return gr.update(), gr.update(), gr.update()
                    try:
                        updated, route = voice_registry.snapshot(user, ticket)
                        return _history_to_chatbot(updated), updated, route
                    except (PermissionError, ValueError, TypeError):
                        return gr.update(), gr.update(), gr.update()

                voice_call_sync.click(_sync_voice_call, [user_state, voice_call_ticket, chat_history_state],
                                      [chatbot, chat_history_state, route_signal], queue=False, show_progress='hidden')

                def _reset_voice_call(ticket):
                    voice_registry.revoke(ticket)
                    return ''

                user_state.change(_reset_voice_call, [voice_call_ticket], [voice_call_ticket], queue=False,
                                  show_progress='hidden').then(
                    None, None, None, js="() => { if (window.GuideVoiceCall) window.GuideVoiceCall.close(); }",
                    show_progress='hidden')

                def _refresh_popular(user, history):
                    questions = questions_from_history(history) if user else []
                    if user and not questions:
                        questions = [text for text, _ in top_questions()]
                    return tuple(gr.update(value=questions[i], visible=True) if i < len(questions)
                                 else gr.update(value="", visible=False) for i in range(3))

                for question_button in popular_buttons:
                    question_button.click(lambda text: text, [question_button], [user_input], show_progress="hidden")
                demo.load(_refresh_popular, [user_state, chat_history_state], popular_buttons, show_progress="hidden")
                chat_history_state.change(_refresh_popular, [user_state, chat_history_state], popular_buttons, queue=False, show_progress="hidden")
                user_state.change(_refresh_popular, [user_state, chat_history_state], popular_buttons, queue=False, show_progress="hidden")

                # 对话链路的输出顺序，只在此处定义一次，避免多处元组不同步。
                # 必须与 _chat_out() 的返回顺序严格一致。
                # 2026-09-28：第 6 项 render_video_btn 已随按钮一起删掉（7→6）。
                CHAT_OUTPUTS = [chatbot, chat_history_state, answer_audio, gen_video,
                                render_payload, user_input]

                def _show_user_msg(user_message, chat_history_state, user_image):
                    """立即将用户消息显示在对话框中（不等 AI 回复）

                    第 3 个入参 user_image、第 5/6 个返回值是新增的；
                    **前 4 个返回值的顺序与原来完全一致**。
                    """
                    text = (user_message or '').strip()
                    # ⚠️ user_image 现在是 gr.Gallery 的值 = [(路径, caption)] 列表，
                    # **不是字符串**。老写法 isinstance(user_image, str) 会判假，
                    # 图全部静默丢掉。见 _gallery_paths 的注释。
                    images = _gallery_paths(user_image)
                    if len(images) > MAX_UPLOAD_IMAGES:
                        # 条数上限在这里拦：这里是游客点「发送」后**立刻**执行的那一步，
                        # 提示来得比等完 LLM + TTS 快得多。_screen_uploads 里那道同样的
                        # 关卡留着 —— 它是纯函数，绕过界面直接调时仍然要拦得住。
                        gr.Warning(f'一次最多发送 {MAX_UPLOAD_IMAGES} 张，'
                                   f'这次先发前 {MAX_UPLOAD_IMAGES} 张')
                        images = images[:MAX_UPLOAD_IMAGES]
                    if not text and not images:
                        # 图文皆空才算空提交。原来只判文本，游客只传一张照片不打字
                        # 会被当成空提交，照片连同这一轮一起丢掉。
                        return (
                            _history_to_chatbot(chat_history_state),
                            chat_history_state,
                            gr.update(),
                            "",
                            [],
                            gr.update()
                        )
                    new_history = list(chat_history_state)
                    entry = {'role': 'user', 'content': text, 'scenic_id': scenic_sites.active_id()}
                    if images:
                        # 图进 images（给 chat_handler / 后台日志用），同时生成
                        # **仅供显示**的缩略图条进 html。纯图消息的 content 是空串，
                        # 靠 html 才显示得出来。这里写的是 gradio 临时目录里的路径，
                        # chat_handler 归档之后会把这一条换成 data/uploads 的副本。
                        entry['images'] = images
                        entry['html'] = _upload_strip_html(images)
                    new_history.append(entry)
                    return (
                        _history_to_chatbot(new_history),
                        new_history,
                        gr.update(value=""),
                        text,
                        images,
                        gr.update(value=None),   # 发完清空上传控件
                    )

                # inputs 是**按位置**对应 chat_handler 形参的，顺序不能改：
                #   pending_msg → user_message, chat_history_state → chat_history_state,
                #   avatar_dropdown → avatar_name, voice_select → voice,
                #   model_select → model, user_state → user_state,
                #   pending_images → pending_images, route_signal → visit_route
                # 原来 personalized_mode 夹在 model 和 user_state 中间，删它的勾选框时
                # 必须连形参一起删 —— 只从列表里拿掉一项的话，user_state 会前移一格落到
                # personalized_mode 的槽里，拿到的成了用户画像字典，登录态静默失效。
                # 同理，新加的 pending_images / route_signal 只能**追加在末尾**。
                send_btn.click(
                    fn=_show_user_msg,
                    inputs=[user_input, chat_history_state, user_image],
                    outputs=[chatbot, chat_history_state, user_input, pending_msg,
                             pending_images, user_image], show_progress="hidden"
                ).then(
                    fn=apply_chat_route_choice,
                    inputs=[pending_msg, route_signal], outputs=[route_signal],
                    show_progress="hidden"
                ).then(
                    fn=chat_handler,
                    inputs=[pending_msg, chat_history_state, avatar_dropdown,
                            voice_select, model_select, user_state, pending_images,
                            route_signal, language_select],
                    outputs=CHAT_OUTPUTS, show_progress="hidden"
                ).then(
                    # 自动渲染：不再等游客点「🎬 生成数字人视频」（按钮已删）。
                    # 链上挂 generator 是可行的 —— gradio 是**逐个 listener** 判
                    # 「是不是生成器」（gradio/blocks.py 用 inspect.isgeneratorfunction），
                    # 所以前一环可以是普通函数、这一环是生成器，逐段 yield 照常派发。
                    # 同一形态本项目已在跑：_show_user_msg 写 pending_msg → .then(chat_handler) 读它。
                    # 输出两个：视频盖到左栏的静态图上，音频跟第一段同时开始（声画一起出）。
                    fn=complete_video_reply,
                    inputs=[render_payload],
                    outputs=[gen_video, answer_audio, chatbot, chat_history_state],
                    show_progress="hidden"
                )
                # 回车提交：inputs 同上，与 send_btn 保持一致
                user_input.submit(
                    fn=_show_user_msg,
                    inputs=[user_input, chat_history_state, user_image],
                    outputs=[chatbot, chat_history_state, user_input, pending_msg,
                             pending_images, user_image], show_progress="hidden"
                ).then(
                    fn=apply_chat_route_choice,
                    inputs=[pending_msg, route_signal], outputs=[route_signal],
                    show_progress="hidden"
                ).then(
                    fn=chat_handler,
                    inputs=[pending_msg, chat_history_state, avatar_dropdown,
                            voice_select, model_select, user_state, pending_images,
                            route_signal, language_select],
                    outputs=CHAT_OUTPUTS, show_progress="hidden"
                ).then(
                    fn=complete_video_reply,
                    inputs=[render_payload],
                    outputs=[gen_video, answer_audio, chatbot, chat_history_state],
                    show_progress="hidden"
                )

                clear_btn.click(
                    fn=clear_chat_handler,
                    inputs=[],
                    outputs=CHAT_OUTPUTS, show_progress="hidden"
                ).then(
                    # 清空对话时连上传控件一起复位。CHAT_OUTPUTS 刻意不动（它的顺序
                    # 与 _chat_out 严格绑定，多一项就得改七八个返回点），所以这里
                    # 单独挂一个 .then()。不复位的话，游客点了「清空」之后控件里
                    # 还挂着上一张照片，下次只打字也会连那张图一起发出去。
                    fn=lambda: (gr.update(value=None), []),
                    inputs=[],
                    outputs=[user_image, pending_images]
                )
                # 语音输入转录
                def _voice_to_text(audio_path):
                    # 只输出 user_input 一个值（原来还输出一行提示文字，已按需求删除）。
                    # 失败提示改走 gr.Warning 弹 toast；成功时识别结果直接填进输入框，
                    # 本身就是最好的反馈，不需要再补一句话。
                    if audio_path is None:
                        return gr.update()
                    try:
                        text = transcribe(audio_path)
                        if text:
                            return gr.update(value=text)
                        gr.Warning("未检测到语音，请靠近麦克风再说一次")
                        return gr.update()
                    except Exception as e:
                        gr.Warning(f"语音识别失败: {str(e)[:50]}")
                        return gr.update()

                voice_audio.stop_recording(
                    fn=_voice_to_text,
                    inputs=[voice_audio],
                    outputs=[user_input]
                ).then(
                    # 2026-09-26 药丸化后补的一环：录完音，gradio 会把整个录音控件
                    # （.controls 里那排圆钮）换成**播放器**，圆钮就此消失、再也回不来 ——
                    # 药丸里只剩一个播放条，游客没法录第二次。
                    # 顺序是刻意这么排的：上一步 _voice_to_text 已经把识别结果读走、
                    # 写进了 user_input，这里再把音频值清掉，控件就回到「空闲待录」态。
                    # 反过来先清空的话，识别拿到的就是 None。
                    fn=lambda: gr.update(value=None),
                    inputs=[],
                    outputs=[voice_audio]
                )

                # 「选择形象」这一个下拉框就是**模式的唯一开关**：
                #   Live2D 形象 → 实时：左栏显示模型，藏照片（视频也跟着藏在照片里）
                #   照片形象 → 精细：反过来 —— 视频改挂左栏的覆盖层了，所以这里
                #              除了换照片，不再有「把下方视频模块放出来」这回事
                #
                # 切换实时人物时更新模型 iframe。切到照片只隐藏原 iframe，
                # live2d.html 用 ResizeObserver 处理隐藏容器的尺寸变化。
                #
                # avatar_preview 的取值仍然用 get_avatar_path：它保证「名字为空 /
                # 不是文件 / 文件不存在」一律返回 None。**绝不能返回空字符串** ——
                # '' 会被 Gradio 当成文件路径，abspath('') 解析成项目根目录，再用
                # open(目录,'rb') 去读，Windows 抛 PermissionError 把整个请求打挂。
                # 详见 src/utils/avatar_manager.py 里 get_avatar_path 的注释。
                def _on_avatar_change(name):
                    # 前四项保留原有输出位置，末尾更新所选 Live2D 的 iframe。
                    live = (not name) or live2d_avatars.is_live2d(name)
                    return (gr.update(visible=live),        # live2d_col
                            gr.update(visible=not live),    # photo_col
                            get_avatar_path(name),
                            gr.update(),
                            gr.update(value=_build_live2d_html(avatar_name=name or _LIVE2D_CHOICE)) if live else gr.update())

                avatar_dropdown.change(
                    fn=_on_avatar_change,
                    inputs=[avatar_dropdown],
                    outputs=[live2d_col, photo_col, avatar_preview, voice_select, live2d_panel], show_progress="hidden"
                )
                # .input only handles deliberate user selection; restoring saved settings
                # must not trigger a default voice overwrite through .change.
                avatar_dropdown.input(choose_avatar, [avatar_dropdown, language_select, voice_select],
                                      [language_select, voice_select], show_progress='hidden')
                language_select.input(choose_language, [avatar_dropdown, language_select, voice_select],
                                      voice_select, show_progress='hidden')

            # =================================================================
            # Tab 2: 景区地图
            #
            # 整个板块就是一个 iframe，里面是 assets/scenic_map.html。这样地图自己的
            # CSS/JS 不会和 Gradio 的页面打架，那份 HTML 还能单独双击打开调试。
            # 评分定时事件只更新独立隐藏信号，不替换 iframe，也不参与聊天输出元组。
            # =================================================================
            with gr.TabItem("景区地图", elem_id="scenic-map-tab") as scenic_tab:
                scenic_frame = gr.HTML(_build_scenic_map_html(), elem_id="scenic-map-frame")
                # 仅刷新评分信号，游客提交/管理员修改、通过、删除后通常 5～6 秒同步。
                from src.utils.map_ratings import ratings_signal_html
                map_ratings_signal = gr.HTML(ratings_signal_html(), elem_id="scenic-map-ratings")
                map_ratings_timer = gr.Timer(5, active=False)
                map_ratings_timer.tick(ratings_signal_html, inputs=[], outputs=[map_ratings_signal],
                                       queue=False, show_progress="hidden", api_name=False)
                scenic_tab.select(fn=_build_scenic_map_html, inputs=[], outputs=[scenic_frame])

            # =================================================================
            # Tab 3: 管理后台
            # =================================================================
            with gr.TabItem("游览偏好", elem_id="visit-planner-tab") as visit_tab:
                gr.Markdown("# 游览偏好与路线规划\n选择路线，了解每一站；选择当前位置，查看下一站与后续安排。")
                visit_choice = gr.Radio([(p["title"] + " · " + visit_option_summary(p), p["route_id"]) for p in current_preferences()], value=None, label="本次游览偏好", elem_id="visit-route-options")
                # 「清空选择」—— gradio 的 gr.Radio **没有**取消选中的交互（选中就点不掉），
                # 所以「不选任何路线」这个意图在界面上根本表达不出来，必须自己给一颗按钮。
                # 单独一行、紧贴单选列表下方：**不塞进** visit_current 那一行（那行已经
                # 有下拉 + 「从这里开始规划」，再添一件会把下拉挤窄）。
                with gr.Row(elem_id="visit-clear-row"):
                    visit_clear_btn = gr.Button("清空选择", elem_id="visit-clear-btn")
                location_signal = gr.Textbox(value='', elem_id="visitor-location-signal", elem_classes="location-signal", show_label=False)
                location_status = gr.Markdown(visit_planner.location_status(''), elem_id="visitor-location-status")
                gr.HTML('<button type="button" class="locate-action" data-guide-location="true">刷新我的位置</button>')
                with gr.Column(elem_id='visit-location-section'):
                    with gr.Row(elem_id='visit-location-header'):
                        gr.HTML('<span class="visit-location-title">当前位置</span>', elem_id='visit-location-heading')
                    with gr.Row(elem_id='visit-location-row'):
                        visit_current = gr.Dropdown([visit_planner.GPS_LOCATION] + [s['name'] for s in visit_planner.load_attractions()], value=visit_planner.GPS_LOCATION,
                                                   label="当前位置", show_label=False, info="默认使用实际定位，也可手动指定景点", interactive=True, elem_id='visit-current-location')
                        visit_plan_btn = gr.Button("从这里开始规划", variant="primary", scale=0, min_width=0, elem_id='visit-plan-start')
                visit_result = gr.Markdown("请选择一条路线和当前位置。", elem_id="visit-route-result")
                visit_intro = gr.Markdown(visit_planner.overview(), elem_id="visit-route-intro")

                def _select_visit_route(route_id, current, location):
                    valid_id = route_id if visit_preference(route_id) else ''
                    return visit_planner.details(valid_id), visit_planner.plan(valid_id, current, location), valid_id

                visit_choice.input(_select_visit_route, [visit_choice, visit_current, location_signal],
                                   [visit_intro, visit_result, route_signal], show_progress="hidden")

                def _sync_visit_surfaces(route_id, current, location, displayed=None):
                    valid_id = route_id if visit_preference(route_id) else ''
                    surfaces = list(_visit_pick_outputs(valid_id)[1:])
                    if displayed is not None:
                        # Selection signals can also arrive from login defaults or the
                        # route radio. They must not replace the batch being browsed.
                        ids = displayed.get('ids', []) if isinstance(displayed, dict) else []
                        for index in range(len(route_btns)):
                            surfaces[index + 1] = gr.update(
                                variant='primary' if index < len(ids) and ids[index] == valid_id else 'secondary')
                        surfaces[-3:] = [gr.update(), gr.update(), gr.update()]
                    return (tuple(surfaces) +
                            (gr.update(choices=[(p['title'] + ' · ' + visit_option_summary(p), p['route_id']) for p in current_preferences()],
                                       value=valid_id or None), visit_planner.details(valid_id),
                             visit_planner.plan(valid_id, current, location)))

                route_sync_outputs = VISIT_PICK_OUTPUTS[1:] + [visit_choice, visit_intro, visit_result]
                route_signal.change(_sync_visit_surfaces, [route_signal, visit_current, location_signal, route_page],
                                    route_sync_outputs, show_progress="hidden")
                def _refresh_route_content(route_id, current, location):
                    valid_id = route_id if visit_preference(route_id) else (NO_ROUTE if route_id else '')
                    return (_sync_visit_surfaces(valid_id, current, location) +
                            (_build_scenic_map_html(), valid_id))

                refresh_route_inputs = [route_signal, visit_current, location_signal]
                refresh_route_outputs = route_sync_outputs + [scenic_frame, route_signal]
                visit_tab.select(_refresh_route_content, refresh_route_inputs,
                                 refresh_route_outputs, show_progress="hidden")
                # 写 NO_ROUTE 哨兵而不是空串：两者对推荐的效果相同（都算「未选路线
                # 偏好」→ 个性化导览推荐照给），但哨兵是**显式**的「我没选任何一条」，
                # 与浮层「暂时跳过」留下的空串语义分开。地图侧（assets/scenic_map.html
                # 的 highlightRoute 注释）和 _BLOCKS_JS 那条轮询的注释，都已经是按
                # 「清空选择发哨兵」写的 —— 这里以前发的是空串，两边说不到一块去。
                visit_clear_btn.click(lambda: NO_ROUTE, outputs=[route_signal], show_progress="hidden")
                visit_current.change(visit_planner.plan, [visit_choice, visit_current, location_signal], [visit_result], show_progress="hidden")
                visit_plan_btn.click(visit_planner.plan, [visit_choice, visit_current, location_signal], [visit_result], show_progress="hidden")

                location_signal.input(lambda raw, rid, current: (visit_planner.location_status(raw), visit_planner.plan(rid, current, raw)),
                                      [location_signal, visit_choice, visit_current], [location_status, visit_result], show_progress="hidden")


            with gr.TabItem("游客评论区", elem_id="visitor-feedback-tab") as public_feedback_tab:
                gr.Markdown("# 游客评论区\n分享景区及景点的游览体验，查看其他游客的评论并参与讨论。昵称将隐藏部分字符，请勿发布联系方式等隐私信息。")
                from src.utils.review_discussion import build_feedback_panel, spot_summary_html
                from src.utils.review_events import build_review_activity
                from src.utils.scenic_map_data import load_all_spots
                review_activity = build_review_activity(user_state)

                # 2026-10-09 分两个子页签：全站评价是总流（景点评论也进这里），
                # 景点评论按景点收。两块共用 build_feedback_panel 那套卡片/点赞/回复。
                with gr.Tabs() as visitor_feedback_tabs:
                    with gr.TabItem("景区评价", elem_id='visitor-scenic-reviews'):
                        review_feed, review_status, review_page_label, review_page, refresh_reviews = build_feedback_panel(user_state, 10, activity_input=review_activity)
                        review_rating = build_star_rating("游览评分", elem_id='visitor-scenic-rating')
                        review_comment = gr.Textbox(label="我的评论", lines=3, placeholder="写下您的游览体验（2～500 字）")
                        review_submit = gr.Button("发表评论", variant="primary")
                        review_result = gr.Markdown("")
                        review_outputs = [review_feed, review_status, review_page_label, review_page]
                        def publish_and_refresh(user, rating, comment, request: gr.Request = None):
                            result = publish_review(user, rating, comment, request=request, llm=LLM_INSTANCE)
                            return result[:2] + refresh_reviews() + (None if result[1] == '' else gr.update(),)
                        review_submit.click(publish_and_refresh, [user_state, review_rating, review_comment],
                                            [review_result, review_comment] + review_outputs + [review_rating])

                    with gr.TabItem("景点评论", elem_id='visitor-spot-reviews'):
                        # choices 在建 Blocks 时算一次；后台新增的景点要重启才进这个下拉
                        # （与后台「景点图片与介绍」那个下拉同款行为）。
                        spot_names = [row['name'] for row in load_all_spots()]
                        spot_pick = gr.Dropdown(spot_names, value=next(iter(spot_names), None), label="选择景点",
                                                elem_id="visitor-spot-pick")
                        # 选择景点之后先展示评价汇总，再展示评论列表。
                        # ⚠️ 别在 gr.HTML 上再挂 elem_classes='spot-summary'：外层 wrapper
                        # 和里面那个 div 会一起匹配 .spot-summary，边框内边距套两层。
                        spot_summary = gr.HTML('', elem_id='visitor-spot-summary')
                        spot_feed, spot_status, spot_page_label, spot_page, spot_refresh = build_feedback_panel(user_state, 10, spot_input=spot_pick, activity_input=review_activity)

                        def refresh_spot_summary(spot):
                            # 一进一出，自成一条事件 —— 那三个「整块刷新」的元数因此
                            # 一件都不用改，用 .then 挂在它们后面即可。
                            return spot_summary_html(spot)

                        # 面板内部已经给 spot_pick 挂了一条 change(first_page)，这是**第二条
                        # 独立 change**：输出只有 spot_summary，两条不共享 output，谁先谁后
                        # 都不影响结果（gradio 不保证多 listener 的顺序，这里也不需要）。
                        spot_pick.change(refresh_spot_summary, [spot_pick], [spot_summary],
                                         show_progress='hidden')
                        review_activity.input(refresh_spot_summary, [spot_pick], [spot_summary],
                                              trigger_mode='always_last', show_progress='hidden')
                        spot_rating = build_star_rating("景点评分", elem_id='visitor-spot-rating')
                        spot_comment = gr.Textbox(label="我的评论", lines=3, placeholder="写下您对该景点的体验（2～500 字）")
                        spot_submit = gr.Button("发表评论", variant="primary")
                        spot_result = gr.Markdown("")
                        spot_outputs = [spot_feed, spot_status, spot_page_label, spot_page]
                        def publish_spot_and_refresh(user, rating, comment, spot, request: gr.Request = None):
                            result = publish_review(user, rating, comment, spot, request=request, llm=LLM_INSTANCE)
                            return result[:2] + spot_refresh(spot) + (None if result[1] == '' else gr.update(),)
                        spot_submit.click(publish_spot_and_refresh,
                                          [user_state, spot_rating, spot_comment, spot_pick],
                                          [spot_result, spot_comment] + spot_outputs + [spot_rating]
                                          ).then(refresh_spot_summary, [spot_pick], [spot_summary],
                                                 show_progress='hidden')

                # 默认选中的子页签（全站评价）不派发自己的 select，进板块第一眼全靠
                # 顶层这条填；换子页签那一下走 Tabs.select。两条输出顺序都是
                # 全站 4 件在前、景点 4 件在后。
                def _refresh_visitor_feedback(spot):
                    return refresh_reviews() + spot_refresh(spot)
                # 汇总只在「景点评论」子页签里，但两条 select 都要带上它：
                # 默认选中的子页签不派发自己的 select，进板块第一眼全靠顶层那条填。
                _VISITOR_FEEDBACK_OUTPUTS = review_outputs + spot_outputs
                public_feedback_tab.select(_refresh_visitor_feedback, [spot_pick],
                                           _VISITOR_FEEDBACK_OUTPUTS
                                           ).then(refresh_spot_summary, [spot_pick], [spot_summary],
                                                  show_progress='hidden')
                visitor_feedback_tabs.select(_refresh_visitor_feedback, [spot_pick],
                                             _VISITOR_FEEDBACK_OUTPUTS
                                             ).then(refresh_spot_summary, [spot_pick], [spot_summary],
                                                    show_progress='hidden')

            # ---- 两个后台板块的公共前置 ----
            from src.utils.scenic_admin import (load_spot, save_spot, heat_dates, heat_report,
                                                require_admin, add_spot, delete_added_spot)
            # load_all_spots = 地图上的 + 后台新增的。这里**不能**用 attraction_names()
            # ——那个只有地图上的 15 个，新增的景点会选不到、也就编辑不了。
            # （分时热度那边**继续**只用 attraction_names()：新增景点没有到访数据，
            #   不该在热力图上占一行。）
            from src.utils.scenic_map_data import load_all_spots

            # ⚠️ 2026-10-08 按用户要求把「管理后台」拆成「运营数据」+「后台管理」两个
            #    顶层页签。谁在前谁在后只决定页签顺序，真正卡人的是**子 TabItem 的
            #    with 块一结束就不能再往里塞组件** —— 所以每个顶层页签的组件必须
            #    连续摆在一起。这次一半工作量在挪位置：原来「对话日志」里夹着运营
            #    概况与多维度画像、「游客反馈」里夹着报表和评分分布，都得从原板块
            #    搬出来。搬的是**缩进所属的板块**，组件名/事件接线/CSS 一个字没动。
            with gr.TabItem("运营数据", visible=False, elem_id='ops-data-tab') as ops_tab_item:
                ops_ai_entry = gr.Button('AI智能体分析', scale=0, min_width=0, elem_id='ops-ai-open')
                with gr.Tabs(elem_id='ops-report-tabs') as ops_tabs:
                    # 时间维度入口：仅替换日期筛选，复用原有热力图和表格。
                    from src.utils.time_dimension import resolve_selection
                    from src.utils.time_dimension_ui import picker_html, build_time_dimension
                    from src.utils.admin_time_ranges import source_selection, range_pair

                    def _load_heat_panel(raw_selection, user):
                        require_section(user, 'ops')
                        try:
                            dates = heat_dates()
                            selection = resolve_selection(raw_selection, dates[0] if dates else '')
                        except ValueError as exc:
                            gr.Warning(str(exc))
                            return gr.update(), gr.update(), gr.update()
                        figure, table = heat_report(selection['start'], selection['end'])
                        return picker_html(selection), figure, table

                    with gr.TabItem("景点分时热度") as heat_tab:
                        gr.Markdown("### 景点分时热度 · 合成演示数据\n用于展示分时统计、热点识别与调度分析，不接入摄像头，也不代表真实游客轨迹。")
                        dates = heat_dates()
                        initial_time_range = resolve_selection(latest=dates[0] if dates else '')
                        heat_picker = gr.HTML(picker_html(initial_time_range), elem_id='heat-time-dimension')
                        heat_selection = gr.Textbox(value=_json.dumps(initial_time_range, ensure_ascii=False),
                                                    elem_id='heat-time-selection', show_label=False)
                        heat_plot = gr.Plot(label="十五个景点的小时热度")
                        heat_table = gr.Dataframe(headers=['景点', '模拟到访次数', '高峰小时'], interactive=False,
                                                  height=360, elem_classes='stable-dataframe')
                        heat_inputs = [heat_selection, user_state]
                        heat_outputs = [heat_picker, heat_plot, heat_table]
                        heat_selection.input(_load_heat_panel, heat_inputs, heat_outputs,
                                             trigger_mode='always_last', show_progress='hidden')
                        heat_tab.select(_load_heat_panel, heat_inputs, heat_outputs)

                    with gr.TabItem("用户对话分析", elem_id='dialogue-analysis-tab'):
                        # 原「运营数据」板块搬来的三件（2026-09-29），2026-10-08 又跟着
                        # 用户要求搬回一个叫「运营数据」的顶层页签里 —— 名字回来了，
                        # 但落点是**子** Tab，位置和取数函数都没变。
                        dash_refresh = gr.Textbox(value='', visible=False, elem_id='dialogue-analysis-refresh')
                        # 进后台会自动加载（见 _on_ops_tab_select 的两条事件注册），
                        # 这句只在加载那零点几秒里露一下，别再写成「点击刷新数据加载」
                        # ——那会让人以为必须手动点一下。
                        dash_summary = gr.Markdown("加载中…")
                        # ⚠️ format="png" 不能省：gradio 4.44.1 的 gr.Image 默认
                        # format="webp"（image.py:50），也就是**有损压缩**。
                        # 后台这几张图全是细字与细线，有损压缩的振铃正好糊在字边上。
                        # 我们这边本来就是 PNG in（_fig_to_numpy 用 savefig(format='png')），
                        # 中间那一步 webp 是纯损失。
                        # height= 这几个数是**惰性**的：.dash-chart 的 height:100%!important
                        # 已经压过它，真实高度由图片固有比例决定（见 _DASH_FIGSIZE 的注释）。
                        # 两张图**整宽纵向**排（2026-09-29 用户确认）：并排各占一半宽的话，
                        # 整张图缩到 41%，图内文字从 ≈11pt 掉到 ≈4.5pt，得不偿失。
                        dash_top = gr.Image(label="热门提问 Top 8", value=None, height=570, show_label=True, format="png", elem_classes="dash-chart")
                        dash_trend = gr.Image(label="每日对话趋势", value=None, height=550, show_label=True, format="png", elem_classes="dash-chart")
                        # 刷新事件在评分分布构造之后统一接线：outputs 里有
                        # dash_rating，而那张图挂在「反馈趋势分析」子 Tab 的最下面，
                        # 此刻还没构造出来。写在这里 = NameError: dash_rating，
                        # 应用直接起不来。见「反馈趋势分析」末尾的统一接线。

                    with gr.TabItem("多维度游客画像"):
                        profile_time = build_time_dimension('visitor-profile', '分析天数', source_selection(source='chat'))
                        profile_days = profile_time.signal
                        # 标题行 + 注单独一块（整宽），两个维度才是左右两栏 ——
                        # 2026-09-29 用户要求：景点偏好与兴趣偏好的热度表别一上一下，
                        # 那样每张表只占半屏、右边空一大片。
                        profile_head = gr.Markdown("选择时间范围后自动更新游客偏好分布。")
                        with gr.Row():
                            with gr.Column():
                                # elem_id 是给 assets/user_features.css 里那两条
                                # 加宽规则用的：两张表都按内容自动宽度渲染，
                                # 只有 id 能分别指定各自的 min-width。
                                profile_dim_a = gr.Markdown("", elem_id='profile-dim-spots')
                            with gr.Column():
                                profile_dim_b = gr.Markdown("", elem_id='profile-dim-interests')
                        def _profile_time_refresh(raw, user):
                            require_section(user, 'ops')
                            selection = source_selection(raw, 'chat')
                            return (picker_html(selection, 'visitor-profile', '分析天数'), *_refresh_profile(raw))

                        profile_days.input(_profile_time_refresh, [profile_days, user_state],
                                           [profile_time.picker, profile_head, profile_dim_a, profile_dim_b],
                                           trigger_mode='always_last', show_progress='hidden')

                    with gr.TabItem("用户画像"):
                        _profile_choices = _profile_user_choices()

                        with gr.Row():
                            # 2026-10-23 用户要求：只留选择用户的下拉框，去掉右边两个按钮。
                            # 宽度收到整行的 70% 由 CSS 控制（user_features.css 里
                            # `.form:has(> #profile-user-select)` 那条，改的是外层容器）——
                            # Row 只剩一件子组件时 scale 会被摊平成 100%，写在这里没有用。
                            # 后端 _regen_profile_summary / _clear_user_profile 仍保留，
                            # 只是页面上不再有入口。
                            profile_user_dd = gr.Dropdown(
                                label="选择用户", choices=_profile_choices,
                                value=_profile_choices[0] if _profile_choices else None,
                                interactive=True, elem_id='profile-user-select')

                        profile_stats = gr.Markdown(_profile_stats_md())
                        # 2026-10-23 用户要求：最近提问挪到兴趣分布的右边。
                        # 左栏 3 : 右栏 2 —— 左边是 12 行的三列表，右边是短句列表。
                        # 窄屏（<640px）Gradio 的 Row 会自动折成一列，顺序不变。
                        with gr.Row():
                            with gr.Column(scale=3):
                                profile_detail = gr.Markdown("加载中…", elem_id='profile-detail-main')
                            with gr.Column(scale=2):
                                profile_detail_recent = gr.Markdown("", elem_id='profile-detail-recent')
                        gr.Markdown("---")
                        profile_table = gr.Dataframe(
                            headers=['用户名', '累计提问', 'Top 兴趣', '画像总结', '最后更新'],
                            label="用户画像总览", row_count=10, interactive=False,
                            height=360, elem_classes='stable-dataframe')

                        profile_user_dd.change(
                            fn=_profile_select,
                            inputs=[profile_user_dd],
                            outputs=[profile_detail, profile_detail_recent]
                        )

                    with gr.TabItem("反馈趋势分析"):
                        with gr.Row():
                            analysis_time = build_time_dimension('feedback-analysis', '分析天数', source_selection())
                            analysis_days = analysis_time.signal
                        analysis_report = gr.HTML("选择时间范围后自动更新反馈趋势与游客诉求。", elem_classes="fb-report")

                        def _feedback_report(days, user):
                            require_section(user, 'ops')
                            """左栏显示评分统计，右栏显示游客诉求。"""
                            selection = source_selection(days)
                            data = get_feedback_analysis(days=0, date_range=range_pair(selection))
                            if data['total'] == 0:
                                return "暂无反馈数据"

                            lines = [
                                f"#### 📈 总览（{selection['label']}：{selection['start']} ~ {selection['end']}）",
                                f"| 总反馈 | 均分 | 好评率(≥4) | 差评率(≤2) |",
                                f"|--------|------|------------|------------|",
                            ]
                            total = data['total']
                            good = sum(count for score, count in data['rating_breakdown'].items() if float(score) >= 4)
                            bad = sum(count for score, count in data['rating_breakdown'].items() if float(score) <= 2)
                            lines.append(
                                f"| {total} | {data['avg_rating']}/5 | {good}/{total} ({int(good/total*100) if total else 0}%) | {bad}/{total} ({int(bad/total*100) if total else 0}%) |"
                            )

                            # 评分分布
                            lines.append("")
                            lines.append("**评分分布**")
                            dist = data['rating_breakdown']
                            lines.append('| ' + ' | '.join(key + '星' for key in SCORE_KEYS) + ' |')
                            lines.append('| ' + ' | '.join('---' for _ in SCORE_KEYS) + ' |')
                            lines.append('| ' + ' | '.join(str(dist.get(key, 0)) for key in SCORE_KEYS) + ' |')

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

                            left_lines = lines
                            lines = []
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

                            from markdown_it import MarkdownIt
                            md = MarkdownIt('commonmark', {'html': False}).enable('table')
                            return ('<div class="feedback-analysis-grid"><section aria-label="反馈评分统计">'
                                    + md.render('\n'.join(left_lines)) + '</section><section aria-label="游客关注与服务痛点">'
                                    + md.render('\n'.join(lines) or '暂无游客诉求数据') + '</section></div>')


                        # ---- 评分分布（2026-10-08 由独立子 Tab 并进本页签最下面） ----
                        # 这张图搬过三次：原「运营数据」板块 → 2026-09-29 挪到「游客反馈」
                        # 最底下 → 2026-10-08 跟着本页签回到「运营数据」板块，同日不再是
                        # 独立子 Tab，改为「反馈趋势分析」的最后一块。**组件名、事件接线、
                        # CSS 一个字没动**，只是少了一层 TabItem 包裹。
                        gr.Markdown("---")
                        gr.Markdown("### 📊 评分分布")
                        # show_label=False：标题已经由上面那行 Markdown 出了，
                        # 再让 gr.Image 自己渲一遍「评分分布」就是同一句话出现两次。
                        # ⚠️ 这一行**必须是一行**，别折行：check_scenic_alignment.py:1071
                        # 断的是「format 与 elem_classes 这两个参数**在同一行上紧挨着**」
                        # 的三张图 —— 折行会把这一张漏掉，护栏立刻报红（实测踩过）。
                        # （那个断言的原话不能在注释里复述，否则它自己会被多数一次，
                        #   正是本节自己警告过的自指陷阱。）
                        dash_rating = gr.Image(label="评分分布", value=None, height=520, show_label=False, format="png", elem_classes="dash-chart")

                        def _analysis_time_refresh(raw, user):
                            require_section(user, 'ops')
                            selection = source_selection(raw)
                            return (picker_html(selection, 'feedback-analysis', '分析天数'),
                                    _feedback_report(raw, user),
                                    _rating_chart(get_feedback_stats(date_range=range_pair(selection))))

                        def _refresh_dashboard_with_analysis(raw, user):
                            require_section(user, 'ops')
                            result = list(_refresh_dashboard())
                            selection = source_selection(raw)
                            result[1] = _rating_chart(get_feedback_stats(date_range=range_pair(selection)))
                            return tuple(result)

                        analysis_days.input(_analysis_time_refresh, [analysis_days, user_state],
                                            [analysis_time.picker, analysis_report, dash_rating],
                                            trigger_mode='always_last', show_progress='hidden')

                        # 切入页签沿用运营数据的原生 select 加载；重复点击已选标题时，
                        # 本地脚本写入隐藏信号，仍通过同一个鉴权函数更新数据。
                        dash_refresh.input(fn=_refresh_dashboard_with_analysis, inputs=[analysis_days, user_state],
                                           outputs=[dash_summary, dash_rating, dash_top, dash_trend],
                                           trigger_mode='always_last', show_progress='hidden')

                from src.utils.operations_ai import build_analysis_panel
                build_analysis_panel(user_state, tabs, ops_tabs, ops_ai_entry, lambda: LLM_INSTANCE,
                                     heat_selection, profile_days, analysis_days, profile_user_dd)

            with gr.TabItem("后台管理", visible=False) as admin_tab_item:
                with gr.Tabs() as admin_tabs:
                    # 本板块第一个子 Tab（按构造顺序数，别照抄名字 —— 这个名字
                    # 从「景点管理」到「景点热度与管理」再到「景点图片与介绍」，
                    # 已经改过三次）。
                    with gr.TabItem("景点图片与介绍") as scenic_admin_tab:
                        gr.Markdown("### 景点图片与介绍\n保存后同步用于地图图册、景点配图和后续问答。"
                                    "导览图上的景点名称与坐标保持不变；"
                                    "新增的景点**不会**出现在导览图上（它没有坐标）。")
                        with gr.Row():
                            new_spot_open = gr.Button("新增景点", variant='primary', scale=0, min_width=0,
                                                      elem_classes='scenic-editor-action', elem_id='scenic-new-open')
                        # 名单用 load_all_spots()：后台新增的景点也要能在这里选到、继续编辑。
                        # ⚠️ 这个 choices 是**建 Blocks 时**算一次的，新增完必须由
                        #    _load_spot_panel（原名 _load_admin_panel）重新下发
                        #    （否则要重启才看得到新景点）。
                        with gr.Row(elem_id='scenic-spot-choice-row'):
                            spot_choice = gr.Dropdown([r['name'] for r in load_all_spots()],
                                                      value=next((s['name'] for s in load_all_spots()), None), label="选择景点",
                                                      min_width=0, elem_id='scenic-spot-choice')
                        from src.utils.scenic_admin import image_view, delete_spot_image
                        spot_index = gr.State(0)
                        with gr.Row():
                            with gr.Column():
                                spot_current = gr.Image(label="当前景点图片", interactive=False, type="filepath")
                                with gr.Row():
                                    spot_prev = gr.Button("<", min_width=50)
                                    spot_next = gr.Button(">", min_width=50)
                                    spot_delete = gr.Button("删除图片", variant="stop")
                                spot_position = gr.Markdown()
                            spot_upload = gr.Image(label="新增图片（可选，15 MB以内）", type="filepath", sources=['upload'])
                        spot_description = gr.Textbox(label="景点介绍", lines=5, max_lines=10)
                        # 删除整个景点：只对「后台新增的」生效，地图自带的由服务端拒绝。
                        # 勾选框是这道门的唯一保险 —— 删记录不可撤销（图片文件会留在盘上）。
                        with gr.Row(elem_id='scenic-editor-actions'):
                            spot_save = gr.Button("保存景点资料", variant='primary', scale=0, min_width=0,
                                                  elem_classes='scenic-editor-action')
                            spot_delete_spot = gr.Button("删除这个景点", variant="stop", scale=0, min_width=0,
                                                         elem_classes='scenic-editor-action')
                            spot_delete_confirm = gr.Checkbox(label="我确认删除这个景点", value=False,
                                                              scale=0, min_width=180)
                        spot_message = gr.Markdown()

                        # ---- 新增景点（2026-09-29）----------------------------------
                        # 用户要的三件：命名、一次贴多张图、填介绍。落成的是**不在导览图上**
                        # 的景点：地图页一个像素都不动（_build_scenic_map_html 注入的是
                        # load_attractions()，不含这一层），但数字人认识它、聊天能配它的图。
                        with gr.Column(visible=False, elem_id='scenic-new-overlay') as new_spot_modal:
                            with gr.Column(elem_id='scenic-new-dialog'):
                                gr.Markdown("### 新增景点")
                                new_spot_name = gr.Textbox(label="景点名称（2—12 字）", max_lines=1)
                                # 多选上传通过 Gallery 提供；保存时用 _gallery_paths() 取路径。
                                new_spot_images = gr.Gallery(label="景点图片（可一次选多张）",
                                                             height=220, columns=4, object_fit="cover")
                                new_spot_desc = gr.Textbox(
                                    label="景点介绍（20—160 字，这段文字同时是数字人的知识行）",
                                    lines=4, max_lines=6)
                                with gr.Row():
                                    new_spot_save = gr.Button("新增景点", variant='primary', scale=0, min_width=0,
                                                              elem_classes='scenic-editor-action')
                                    new_spot_cancel = gr.Button("取消", scale=0, min_width=0,
                                                                elem_classes='scenic-editor-action')
                                new_spot_message = gr.Markdown()

                        def _open_new_spot(user):
                            try:
                                require_section(user, 'console')
                                return gr.update(visible=True), ''
                            except PermissionError as exc:
                                gr.Warning(str(exc))
                                return gr.update(visible=False), ''

                        new_spot_open.click(_open_new_spot, [user_state], [new_spot_modal, new_spot_message],
                                            show_progress='hidden')
                        new_spot_cancel.click(lambda: gr.update(visible=False), outputs=[new_spot_modal],
                                              queue=False, show_progress='hidden')
                        user_state.change(lambda: (gr.update(visible=False), ''),
                                          outputs=[new_spot_modal, new_spot_message], show_progress='hidden')

                        def _load_spot_editor(name):
                            image, index, position = image_view(name, 0)
                            return image, load_spot(name)[1], index, position

                        def _save_scenic(user, name, description, image):
                            try:
                                message = save_spot(user, name, description, image)
                                current, index, position = image_view(name, -1 if image else 0)
                                return message, current, gr.update(value=None), index, position
                            except (ValueError, PermissionError, OSError) as exc:
                                return str(exc), gr.update(), gr.update(), gr.update(), gr.update()

                        def _delete_spot_image(user, name, index):
                            try:
                                image, index, position = delete_spot_image(user, name, index)
                                return image, index, position, "已从当前景点删除这张图片。"
                            except (ValueError, PermissionError, OSError) as exc:
                                return gr.update(), gr.update(), gr.update(), str(exc)

                        def _choices_and_value(keep=None):
                            """下拉框的 (choices, value)：新增/删除景点之后必须重新下发一次。

                            ⚠️ `spot_choice` 的 choices 是**建 Blocks 时**算一次的，不重新下发
                            的话刚新增的景点要重启应用才出现在下拉框里 —— 与「默认选中的子 Tab
                            不发 select」同一族的坑：页面上看不出错，只是「新景点不见了」。
                            """
                            names = [r['name'] for r in load_all_spots()]
                            if keep not in names:
                                keep = names[0] if names else None
                            return names, keep

                        def _load_spot_panel(name):
                            """切进「景点图片与介绍」时要填的东西。

                            2026-10-08 由 _load_admin_panel 拆出来的后半：那个函数原本
                            同时返回热力图和景点编辑器的内容（两者曾同属一个子 Tab），
                            拆顶层板块后热力图那半归了 _load_heat_panel。
                            """
                            image, description, index, position = _load_spot_editor(name)
                            names, keep = _choices_and_value(name)
                            return (image, description, index, position,
                                    gr.update(choices=names, value=keep))

                        def _add_new_spot(user, name, description, gallery):
                            try:
                                message = add_spot(user, name, description, _gallery_paths(gallery))
                            except (ValueError, PermissionError, OSError) as exc:
                                # 出参个数必须与 click 的 outputs 一一对应，多一个少一个
                                # gradio 会直接报错；失败时保留浮层及已填内容。
                                return (str(exc),) + (gr.update(),) * 10
                            names, keep = _choices_and_value((name or '').strip())
                            image, index, position = image_view(keep, 0)
                            return (message, gr.update(choices=names, value=keep),
                                    gr.update(value=''), gr.update(value=None), gr.update(value=''),
                                    image, load_spot(keep)[1], index, position,
                                    message, gr.update(visible=False))

                        def _delete_added_spot(user, name, confirmed):
                            if not confirmed:
                                return ('请先勾上「我确认删除这个景点」再点删除。',) + (gr.update(),) * 6
                            try:
                                message = delete_added_spot(user, name)
                            except (ValueError, PermissionError, OSError) as exc:
                                return (str(exc),) + (gr.update(),) * 6
                            names, keep = _choices_and_value(name)
                            image, index, position = image_view(keep, 0) if keep else (None, 0, '')
                            return (message, gr.update(choices=names, value=keep), image,
                                    load_spot(keep)[1] if keep else '', index, position,
                                    gr.update(value=False))

                        spot_choice.change(_load_spot_editor, [spot_choice], [spot_current, spot_description, spot_index, spot_position])
                        for button, delta in ((spot_prev, -1), (spot_next, 1)):
                            button.click(lambda name, index, delta=delta: image_view(name, index + delta),
                                         [spot_choice, spot_index], [spot_current, spot_index, spot_position], show_progress="hidden")
                        spot_delete.click(_delete_spot_image, [user_state, spot_choice, spot_index],
                                          [spot_current, spot_index, spot_position, spot_message])
                        spot_delete_spot.click(_delete_added_spot, [user_state, spot_choice, spot_delete_confirm],
                                               [spot_message, spot_choice, spot_current, spot_description,
                                                spot_index, spot_position, spot_delete_confirm])
                        spot_save.click(_save_scenic, [user_state, spot_choice, spot_description, spot_upload],
                                        [spot_message, spot_current, spot_upload, spot_index, spot_position])
                        new_spot_save.click(_add_new_spot, [user_state, new_spot_name, new_spot_desc, new_spot_images],
                                            [new_spot_message, spot_choice, new_spot_name, new_spot_images,
                                             new_spot_desc, spot_current, spot_description, spot_index, spot_position,
                                             spot_message, new_spot_modal])
                        # ⚠️ 这个板块的自动加载（scenic_admin_tab.select）**不在这里** ——
                        #    拆顶层板块后它和 _load_heat_panel 分属两个顶层页签，
                        #    两条 .select 一起挪到了下面 _on_admin_tab_select 那一段。


                    from src.utils.route_admin_ui import build_route_admin
                    build_route_admin(user_state, _refresh_route_content,
                                      refresh_route_inputs, refresh_route_outputs)


                    # ---- 对话记录 ----
                    # 这里原来还挂着「运营概况」和「多维度游客画像」（2026-09-29 从撤掉的
                    # 「运营数据」板块搬进来的）；2026-10-08 按用户要求又搬进新的
                    # 「运营数据」顶层页签里。本板块现在只剩对话记录本身。
                    with gr.TabItem("对话记录"):
                        from src.utils.admin_record_ui import build_record_editor
                        log_page_state = gr.State({'page': 1})
                        with gr.Row():
                            # 2026-10-20 用户要求：去掉「查询日志」按钮，只看这个控件。
                            # 查询本来就挂在 log_days.input 上（选完即查），按钮只是重复触发；
                            # 按钮左边那块深色空块是信号框的外层 div.form（见
                            # time_dimension.css 里隐藏它的那条规则），一起清掉。
                            log_time = build_time_dimension('chat-log', '时间维度', source_selection(source='chat'))
                            log_days = log_time.signal
                        log_table = gr.Dataframe(
                            headers=['#', '时间', '用户消息', '图片', '状态', '错误信息'],
                            label="对话记录", row_count=PAGE_SIZE, interactive=False,
                            height=360, elem_classes='stable-dataframe'
                        )
                        with gr.Row(elem_id='admin-chat-pagination'):
                            log_prev_btn = gr.Button("上一页", size='sm', scale=0, min_width=0,
                                                     elem_classes='record-page-button', elem_id='admin-chat-previous')
                            log_page_label = gr.Markdown("第 0/0 页", elem_id='admin-chat-page-label')
                            log_next_btn = gr.Button("下一页", size='sm', scale=0, min_width=0,
                                                     elem_classes='record-page-button', elem_id='admin-chat-next')
                        log_status = gr.Markdown("")
                        # 点表格里的一行 → 看那一轮游客传的图。表格单元格放不下图片，
                        # 所以图片单独放在下面这个画廊里，靠 select 事件回填。
                        gr.Markdown("*选择记录可查看完整对话并进行编辑或删除；点击「图片」列的张数可展开查看完整图片*",
                                    elem_classes="hint-text")
                        log_gallery = gr.Gallery(
                            label="", show_label=False, columns=4, height=480, visible=False,
                            object_fit="contain", allow_preview=True, preview=True, selected_index=0,
                            show_download_button=True,
                            elem_classes="log-gallery", elem_id="admin-log-gallery"
                        )
                        # 三个事件的输出列表必须完全一致（查询/上一页/下一页），
                        # 少写一个 log_gallery 就会「翻页之后画廊里还是上一页选的图」。
                        _LOG_OUTPUTS = [log_table, log_status, log_page_label,
                                        log_page_state, log_gallery]
                        def _admin_log_query(days, user):
                            require_section(user, 'console')
                            return _log_query(days)

                        def _admin_log_reload(state, user):
                            require_section(user, 'console')
                            return _query_logs((state or {}).get('range', (state or {}).get('days')), state)

                        def _admin_log_prev(state, user):
                            require_section(user, 'console')
                            return _log_prev_page(state)

                        def _admin_log_next(state, user):
                            require_section(user, 'console')
                            return _log_next_page(state)

                        def _admin_log_gallery(state, user, event: gr.SelectData):
                            require_section(user, 'console')
                            return _log_pick(event, state)

                        def _sync_log_time(raw, user):
                            require_section(user, 'console')
                            return picker_html(source_selection(raw, 'chat'), 'chat-log', '时间维度')

                        log_days.input(_admin_log_query, [log_days, user_state], _LOG_OUTPUTS,
                                       trigger_mode='always_last', show_progress='hidden').then(
                            _sync_log_time, [log_days, user_state], log_time.picker)
                        log_prev_btn.click(_admin_log_prev, [log_page_state, user_state], _LOG_OUTPUTS)
                        log_next_btn.click(_admin_log_next, [log_page_state, user_state], _LOG_OUTPUTS)
                        log_table.select(_admin_log_gallery, [log_page_state, user_state], log_gallery)
                        build_record_editor(user_state, 'chat', log_page_state, log_table,
                                            _admin_log_reload, _LOG_OUTPUTS)

                    with gr.TabItem("产品建议记录", elem_id='admin-suggestion-tab'):
                        gr.Markdown('仅供内部查看的产品建议；游客评论区的景区、景点评价独立保存。')
                        fb_page_state = gr.State({'page': 1})
                        suggestion_time = build_time_dimension('suggestion-query', '产品建议查询天数', source_selection())
                        fb_days = suggestion_time.signal
                        fb_title_refresh = gr.Textbox(value='', visible=False, elem_id='admin-suggestion-refresh')
                        fb_table = gr.Dataframe(
                            headers=['#', '时间', '景点', '评分', '评论'],
                            label="反馈记录", row_count=FB_PAGE_SIZE, interactive=False,
                            height=360, elem_classes='stable-dataframe'
                        )
                        with gr.Row(elem_id='admin-suggestion-pagination'):
                            fb_prev_btn = gr.Button("上一页", size='sm', scale=0, min_width=0,
                                                    elem_classes='record-page-button', elem_id='admin-suggestion-previous')
                            fb_page_label = gr.Markdown("第 0/0 页", elem_id='admin-suggestion-page-label')
                            fb_next_btn = gr.Button("下一页", size='sm', scale=0, min_width=0,
                                                    elem_classes='record-page-button', elem_id='admin-suggestion-next')
                        fb_fb_status = gr.Markdown("")

                        def _fb_query(page_state, user):
                            """分页查询反馈"""
                            require_section(user, 'console')
                            selection = (page_state or {}).get('range') or source_selection((page_state or {}).get('days'))
                            date_range = range_pair(selection)
                            days = (page_state or {}).get('days')
                            page = page_state.get('page', 1) if page_state else 1
                            total = count_feedback(days=0, date_range=date_range)
                            total_pages = max(1, (total + FB_PAGE_SIZE - 1) // FB_PAGE_SIZE)
                            page = max(1, min(page, total_pages))
                            offset = (page - 1) * FB_PAGE_SIZE
                            items = get_feedback(days=0, offset=offset, count=FB_PAGE_SIZE, date_range=date_range)

                            new_state = {'page': page, 'days': days, 'items': items, 'offset': offset, 'range': selection}

                            if not items:
                                return (gr.update(value=[]),
                                        "暂无反馈",
                                        gr.update(value="第 0/0 页"),
                                        new_state)

                            # 五列要和上面 headers 的五个一一对上，漏一个不报错、
                            # 只是整行错位一格。
                            rows = [[offset + i + 1, f['timestamp'][:16].replace('T', ' '),
                                     f.get('spot') or '全站',
                                     stars_text(f['rating']),
                                     f.get('comment', '')[:60]]
                                    for i, f in enumerate(items)]
                            s = f"共 {total} 条产品建议 | 第 {page}/{total_pages} 页"
                            return (gr.update(value=rows), s,
                                    gr.update(value=f"第 {page}/{total_pages} 页"),
                                    new_state)

                        def _fb_refresh(user, days=None):
                            """刷新反馈（重置到第1页）"""
                            return _fb_query({'page': 1, 'days': days if type(days) is int else None, 'range': source_selection(days)}, user)

                        def _fb_prev_page(page_state, user):
                            """上一页"""
                            if page_state is None:
                                return _fb_query({'page': 1}, user)
                            page_state['page'] = max(1, page_state.get('page', 1) - 1)
                            return _fb_query(page_state, user)

                        def _fb_next_page(page_state, user):
                            state = dict(page_state or {})
                            state['page'] = state.get('page', 1) + 1
                            return _fb_query(state, user)

                        def _sync_suggestion_time(raw, user):
                            require_section(user, 'console')
                            return picker_html(source_selection(raw), 'suggestion-query', '产品建议查询天数')

                        fb_days.input(_fb_refresh, [user_state, fb_days],
                                      [fb_table, fb_fb_status, fb_page_label, fb_page_state],
                                      trigger_mode='always_last', show_progress='hidden').then(
                            _sync_suggestion_time, [fb_days, user_state], suggestion_time.picker)
                        # 切入时由 admin_tabs.select 加载；重复点击已选标题时由本地脚本发出刷新信号。
                        fb_title_refresh.input(fn=_fb_refresh, inputs=[user_state, fb_days],
                                               outputs=[fb_table, fb_fb_status, fb_page_label, fb_page_state],
                                               trigger_mode='always_last', show_progress='hidden').then(
                            _sync_suggestion_time, [fb_days, user_state], suggestion_time.picker)
                        fb_prev_btn.click(fn=_fb_prev_page, inputs=[fb_page_state, user_state],
                                          outputs=[fb_table, fb_fb_status, fb_page_label, fb_page_state])
                        fb_next_btn.click(fn=_fb_next_page, inputs=[fb_page_state, user_state],
                                          outputs=[fb_table, fb_fb_status, fb_page_label, fb_page_state])

                        build_record_editor(user_state, 'feedback', fb_page_state, fb_table,
                                            _fb_query, [fb_table, fb_fb_status, fb_page_label, fb_page_state])

                    with gr.TabItem('游客评论审核') as comment_admin_tab:
                        from src.utils.review_moderation_ui import build_review_moderation_panel
                        build_review_moderation_panel(user_state, comment_admin_tab,
                                                      parent_tab=admin_tab_item)

                    # ---- 形象与音色管理 ----
                    # 2026-09-29 由「形象管理」改名：这个板块里本来就有整套音色库
                    # （voice_avatar / voice_gender / voice_allowed / voice_default /
                    #   voice_catalog_save…），旧名字看不出来。改的是**板块名**，
                    # 组件名、事件接线、CSS 一个字都没动。
                    with gr.TabItem("形象与音色管理", elem_id='avatar-admin-tab') as avatar_admin_tab:
                        gr.Markdown("### 管理数字人形象")
                        avatars_gallery = gr.Gallery(
                            value=live2d_avatars.previews() + [(p, n) for n, p in list_avatars()],
                            label="当前形象", columns=4, height=400,
                            allow_preview=True, elem_classes="avatar-gallery"
                        )
                        avatars_label = gr.Markdown("")
                        gr.Markdown("### Live2D 实时形象\n选择形象查看实时预览，并在下方“形象音色库”中设置其声音类型、可用音色和默认音色。")
                        live2d_admin_select = gr.Dropdown(
                            choices=live2d_avatars.names(), value=_LIVE2D_CHOICE,
                            label="预览 Live2D 形象", elem_id='admin-live2d-avatar')
                        live2d_admin_preview = gr.HTML(
                            _build_live2d_html(height=360, preview=True), elem_id='admin-live2d-preview')

                        def _preview_live2d(name):
                            return _build_live2d_html(height=360, avatar_name=name, preview=True)

                        live2d_admin_select.change(_preview_live2d, live2d_admin_select, live2d_admin_preview,
                                                   show_progress='hidden')
                        with gr.Row():
                            # 左：添加形象
                            with gr.Column(scale=1):
                                gr.Markdown("**添加照片形象**")
                                add_name = gr.Textbox(label="形象名称", placeholder="给新形象起个名字...")
                                add_file = gr.File(label="上传图片", file_types=["image"])
                                add_btn = gr.Button("添加形象", variant='primary', scale=0, min_width=0,
                                                    elem_classes='avatar-admin-action')
                                add_status = gr.Markdown("")

                            # 右：编辑形象
                            with gr.Column(scale=1):
                                gr.Markdown("**编辑照片形象**")
                                edit_select = gr.Dropdown(
                                    label="选择要编辑的形象",
                                    choices=[n for n, _ in list_avatars()]
                                )
                                edit_new_name = gr.Textbox(label="重命名（可选）", placeholder="留空则不更名")
                                edit_new_file = gr.File(label="替换图片（可选）", file_types=["image"])
                                with gr.Row(elem_id='avatar-edit-actions'):
                                    edit_save_btn = gr.Button("保存修改", variant='primary', scale=0, min_width=0,
                                                             elem_classes='avatar-admin-action')
                                    edit_del_btn = gr.Button("删除形象", variant='stop', scale=0, min_width=0,
                                                            elem_classes='avatar-admin-action')
                                edit_status = gr.Markdown("")

                        # 首页和音色库包含 Live2D 与照片；图片编辑器只处理照片文件。
                        def _refresh_avatar_names():
                            return personal_settings.avatar_names()

                        def _refresh_all_avatars():
                            avatars = list_avatars()
                            paths = live2d_avatars.previews() + [(p, n) for n, p in avatars]
                            names = [n for n, _ in avatars]
                            info = f"共 {len(paths)} 个形象 · Live2D {len(live2d_avatars.names())} 个 · 照片 {len(avatars)} 个"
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
                                # ⚠️ 顺序不能反，也不能不看 add_avatar 的返回值。
                                # 2026-09-18 就是这么丢掉一个形象的：原来是先
                                # delete_avatar 再 add_avatar，一旦 add 失败
                                # （扩展名不在白名单、file.name 不是有效路径…），
                                # 旧图已经被删了，而这里照样拼出「已更新」，用户
                                # 看到的提示是成功，磁盘上却少了一个文件。
                                # 现在先 add：同名直接覆盖，异名并存；只有 add
                                # 成功之后才动手删旧文件，所以任何失败路径下旧图
                                # 都还在。
                                old_path = get_avatar_path(select_name)
                                if add_avatar(select_name, file.name):
                                    # add 成功但扩展名变了（png → jpg）时，旧文件
                                    # 还在原地，会变成同一个名字的第二张图，删掉它。
                                    if old_path and (os.path.splitext(old_path)[1].lower()
                                                     != os.path.splitext(file.name)[1].lower()):
                                        try:
                                            os.remove(old_path)
                                        except OSError:
                                            pass
                                    msg_parts.append(f"已更新「{select_name}」的图片")
                                else:
                                    msg_parts.append("图片更新失败（只支持 png / jpg / jpeg），原图已保留")
                            msg = '；'.join(msg_parts) if msg_parts else "未做任何修改"
                            return _refresh_all_avatars() + ("",) + (msg,) + (gr.update(choices=_refresh_avatar_names()),) + (gr.update(value=None),)

                        def _del_avatar(name):
                            if not name:
                                return _refresh_all_avatars() + ("",) + ("请选择要删除的形象",) + (gr.update(choices=_refresh_avatar_names()),)
                            ok = delete_avatar(name)
                            msg = f"已删除「{name}」" if ok else "删除失败"
                            return _refresh_all_avatars() + ("",) + (msg,) + (gr.update(choices=_refresh_avatar_names()),)

                        avatar_add_event = add_btn.click(
                            fn=_add_avatar,
                            inputs=[add_name, add_file],
                            outputs=[avatars_gallery, avatars_label, edit_select, add_status, avatar_dropdown, add_name, add_file]
                        )
                        avatar_edit_event = edit_save_btn.click(
                            fn=_edit_avatar,
                            inputs=[edit_select, edit_new_name, edit_new_file],
                            outputs=[avatars_gallery, avatars_label, edit_select, edit_new_name, edit_status, avatar_dropdown, edit_new_file]
                        )
                        avatar_delete_event = edit_del_btn.click(
                            fn=_del_avatar,
                            inputs=[edit_select],
                            outputs=[avatars_gallery, avatars_label, edit_select, edit_new_name, edit_status, avatar_dropdown]
                        )

                        build_voice_admin(user_state, _refresh_avatar_names, avatar_dropdown, language_select, voice_select,
                                          avatar_admin_tab, [avatar_add_event, avatar_edit_event, avatar_delete_event])

                    # ---- 用户管理 ----
                    with gr.TabItem("用户管理", elem_id='user-admin-tab'):
                        gr.Markdown("### 管理用户账号")

                        _initial_users = list_users()
                        _initial_names = [u['username'] for u in _initial_users if u['username'] != 'admin']

                        # 角色下拉：**显示中文、值是存进 users.json 的 role 键**。
                        # gradio 的 Dropdown 支持 (标签, 值) 这种元组选项，回调拿到的
                        # 就是值本身，所以 set_user_role 收到 'staff' 这类键，不必再翻一次。
                        _role_choices = [(spec['label'], key) for key, spec in ROLES.items()]

                        def _refresh_user_list():
                            users = list_users()
                            if not users:
                                return (gr.update(value=[]),
                                        "暂无用户",
                                        gr.update(choices=[]))
                            rows = [[u['username'], role_label(u.get('role')), u.get('status', 'active'),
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
                            label="用户列表", row_count=8, interactive=False,
                            height=360, elem_classes='stable-dataframe', elem_id='admin-user-table',
                            value=[[u['username'], role_label(u.get('role')), u.get('status', 'active'),
                                    u.get('last_login', '-')[:16] if u.get('last_login') else '-']
                                   for u in _initial_users]
                        )
                        user_status = gr.Markdown("")

                        with gr.Row():
                            with gr.Column(scale=1, elem_id='user-create-form'):
                                gr.Markdown("**新增用户**")
                                with gr.Row(elem_id='user-create-identity-row'):
                                    with gr.Column(scale=1, min_width=0):
                                        new_user_name = gr.Textbox(label="用户名", placeholder="输入新用户名...", min_width=0)
                                    with gr.Column(scale=1, min_width=0):
                                        new_user_role = gr.Dropdown(
                                            label="角色", choices=_role_choices, value='user', min_width=0)
                                new_user_phone = gr.Textbox(label="电话号码", placeholder="输入电话号码...")
                                new_user_email = gr.Textbox(label="邮箱", placeholder="输入邮箱...")
                                new_user_pwd = gr.Textbox(label="密码", type="password", placeholder="输入密码...")
                                new_user_btn = gr.Button("新增用户", variant='primary', size='sm', scale=0, min_width=0,
                                                         elem_classes='user-admin-action')
                                new_user_msg = gr.Markdown("")

                            with gr.Column(scale=1):
                                gr.Markdown("**封禁 / 解封 / 改角色**")
                                ban_select = gr.Dropdown(
                                    label="选择用户", choices=_initial_names,
                                    value=_initial_names[0] if _initial_names else None
                                )
                                with gr.Row(elem_id='user-ban-actions'):
                                    ban_btn = gr.Button("封禁", variant='stop', size='sm', scale=0, min_width=0,
                                                        elem_classes='user-admin-action')
                                    unban_btn = gr.Button("解封", size='sm', scale=0, min_width=0,
                                                          elem_classes='user-admin-action')
                                # 改角色复用同一个「选择用户」下拉，不另开一个 ——
                                # 两个都叫「选择用户」的下拉并排摆着，改角色时点错那个
                                # 的表现是「封禁了本该升职的人」，页面上不会报错。
                                with gr.Row(elem_id='user-role-row'):
                                    new_role = gr.Dropdown(
                                        label="新角色", choices=_role_choices, value='user', scale=1, min_width=0,
                                        info="改完立即生效，被改的人需要重新登录", elem_id='user-role-picker')
                                    role_btn = gr.Button("修改角色", variant='primary', size='sm', scale=0, min_width=0,
                                                         elem_classes='user-admin-action', elem_id='user-role-save')
                                ban_msg = gr.Markdown("")
                                role_msg = gr.Markdown("")

                                gr.Markdown("---")
                                gr.Markdown("**清理僵尸账号**", elem_id='user-cleanup-heading')
                                gr.Markdown("*删除40天未登录的普通用户*", elem_id='user-cleanup-description')
                                cleanup_btn = gr.Button("清理僵尸账号", variant='primary', size='sm', elem_id='admin-cleanup',
                                                        scale=0, min_width=0, elem_classes='user-admin-action')
                                cleanup_msg = gr.Markdown("")

                        # 事件绑定
                        def _admin_add_user(name, pwd, phone, email, role, user):
                            require_section(user, 'console')
                            if not name or not name.strip():
                                return ("", "", "❌ 请输入用户名") + _refresh_user_list()
                            if not pwd or len(pwd) < 4:
                                return (gr.update(), gr.update(), "❌ 密码至少4位") + _refresh_user_list()
                            # role 走关键字传参：add_user_by_admin 的 role 在签名末尾，
                            # 按位置写容易跟 phone 串位（见那边的注释）。
                            ok, msg = add_user_by_admin(name.strip(), pwd, phone, email, role=role)
                            prefix = "✅" if ok else "❌"
                            if ok:
                                return ("", "", f"{prefix} {msg}") + _refresh_user_list()
                            else:
                                return (gr.update(), gr.update(), f"{prefix} {msg}") + _refresh_user_list()

                        new_user_btn.click(
                            fn=_admin_add_user,
                            inputs=[new_user_name, new_user_pwd, new_user_phone, new_user_email,
                                    new_user_role, user_state],
                            outputs=[new_user_name, new_user_pwd, new_user_msg,
                                     user_table, user_status, ban_select]
                        )

                        def _admin_ban(name, user):
                            require_section(user, 'console')
                            if not name:
                                return ("❌ 请选择用户",) + _refresh_user_list()
                            ok, msg = ban_user(name)
                            return (f"{'✅' if ok else '❌'} {msg}",) + _refresh_user_list()

                        ban_btn.click(
                            fn=_admin_ban,
                            inputs=[ban_select, user_state],
                            outputs=[ban_msg, user_table, user_status, ban_select]
                        )

                        def _admin_unban(name, user):
                            require_section(user, 'console')
                            if not name:
                                return ("❌ 请选择用户",) + _refresh_user_list()
                            ok, msg = unban_user(name)
                            return (f"{'✅' if ok else '❌'} {msg}",) + _refresh_user_list()

                        unban_btn.click(
                            fn=_admin_unban,
                            inputs=[ban_select, user_state],
                            outputs=[ban_msg, user_table, user_status, ban_select]
                        )

                        def _admin_set_role(name, role, user):
                            require_section(user, 'console')
                            if not name:
                                return ("❌ 请选择用户",) + _refresh_user_list()
                            ok, msg = set_user_role(name, role)
                            return (f"{'✅' if ok else '❌'} {msg}",) + _refresh_user_list()

                        role_btn.click(
                            fn=_admin_set_role,
                            inputs=[ban_select, new_role, user_state],
                            outputs=[role_msg, user_table, user_status, ban_select]
                        )

                        def _admin_cleanup(user):
                            require_section(user, 'console')
                            count, names = cleanup_inactive(days=40)
                            if count == 0:
                                return "没有需要清理的僵尸账号", *_refresh_user_list()
                            return f"✅ 已删除 {count} 个僵尸账号：{', '.join(names)}", *_refresh_user_list()

                        cleanup_btn.click(
                            fn=_admin_cleanup,
                            inputs=[user_state],
                            outputs=[cleanup_msg, user_table, user_status, ban_select]
                        )

                # ---- 两个顶层板块各自的「切进来先加载一遍」 ----
                #
                # ⚠️ 每个板块**各写两条** .select，少一条就是「点开是空的、得手点一下
                #    刷新」：
                #
                #   ops_tab_item.select / admin_tab_item.select —— 从「AI 数字导游 /
                #     景区地图 / 隔壁板块」切进来的那一下。**这条是必须的，也是
                #     2026-09-18 用户报的那个 bug 的正解。** 切进来时排在最前的那个
                #     子 Tab 已经是选中态，而 Gradio 的 select 只在**选中项真的发生
                #     变化**时才派发（前端 store 值没变就不通知），所以「点开它」这个
                #     动作压根不产生任何事件，图自然出不来 —— 只挂 *_tabs.select
                #     盖不到这一步。
                #
                #   ops_tabs.select / admin_tabs.select —— 板块内部换子 Tab。
                #
                # 拆顶层板块之前这两件事由同一个 _on_admin_tab_select 干，21 个出参
                # 横跨全部六个子 Tab；2026-10-08 拆开后必须跟着劈成两半，否则切进
                # 「运营数据」会顺带重画后台管理的表格，反过来也一样。
                # 两条各自共用一个输出列表：它们干的是同一件事，输出必须逐个对齐，
                # 分开写两份迟早改漏一处。
                #
                # 原生 select 仅在切换页签时触发；用户对话分析的标题重复点击
                # 由 dialogue_analysis.js 补充，直接刷新该页数据。
                def _on_ops_tab_select(profile_user, user, analysis_range=None, profile_range=None):
                    """运营概况 / 多维度游客画像 / 用户画像 / 反馈趋势分析 自动加载。"""
                    # ⚠️ `_refresh_profile` 返回 3 元组，所以这里是**直接相加**，
                    # 不再给它套一层括号 —— 多套一层就会把整个元组当成一个元素塞进去，
                    # 输出个数对不上。
                    # 把 profile_user 传进来（而不是每次都传 None）是为了让管理员切到别的
                    # 子 Tab 再切回来时，选中的用户不会被重置成列表第一个。
                    require_section(user, 'ops')
                    return (_refresh_dashboard_with_analysis(analysis_range, user) + _refresh_profile(profile_range)
                            + _refresh_user_profiles(profile_user)
                            + (_feedback_report(analysis_range, user),
                               picker_html(source_selection(analysis_range), 'feedback-analysis', '分析天数'),
                               picker_html(source_selection(profile_range, 'chat'), 'visitor-profile', '分析天数')))

                # 顺序：dashboard 4 + profile 3 + user 5 + analysis 1 = 13，再加两个
                # 时间选择器的回填 = 15。user 那 5 项里详情是**左右两栏**，
                # `_refresh_user_profiles` 与它一一对应（右栏紧跟在左栏后面）。
                _OPS_TAB_OUTPUTS = [
                    dash_summary, dash_rating, dash_top, dash_trend,
                    profile_head, profile_dim_a, profile_dim_b,
                    profile_user_dd, profile_stats, profile_table, profile_detail,
                    profile_detail_recent,
                    analysis_report, analysis_time.picker, profile_time.picker]

                def _on_admin_tab_select(user, log_range=None, feedback_range=None):
                    """游客反馈记录 / 对话记录 自动加载。顺序：fb 4 + log 5 = 9。"""
                    require_section(user, 'console')
                    return (_fb_refresh(user, feedback_range) + _log_query(log_range) +
                            (picker_html(source_selection(log_range, 'chat'), 'chat-log', '时间维度'),
                             picker_html(source_selection(feedback_range), 'suggestion-query', '产品建议查询天数')))

                _ADMIN_TAB_OUTPUTS = [
                    fb_table, fb_fb_status, fb_page_label, fb_page_state,
                    log_table, log_status, log_page_label, log_page_state, log_gallery, log_time.picker, suggestion_time.picker]

                ops_tab_item.select(fn=_on_ops_tab_select, inputs=[profile_user_dd, user_state, analysis_days, profile_days],
                                    outputs=_OPS_TAB_OUTPUTS)
                ops_tabs.select(fn=_on_ops_tab_select, inputs=[profile_user_dd, user_state, analysis_days, profile_days],
                                outputs=_OPS_TAB_OUTPUTS)
                admin_tab_item.select(fn=_on_admin_tab_select, inputs=[user_state, log_days, fb_days],
                                      outputs=_ADMIN_TAB_OUTPUTS)
                admin_tabs.select(fn=_on_admin_tab_select, inputs=[user_state, log_days, fb_days],
                                  outputs=_ADMIN_TAB_OUTPUTS)

                # 还要再补两条：上面 *_tab_item.select 只在「从别的顶层页签切进来」时发，
                # 而切进来的那一刻子 Tab 选中项没变，Gradio 同样不派发 *_tabs.select ——
                # 结果就是第一眼**空的**，得先切个子 Tab 再切回来才有内容
                # （tools/_shots/_probe_admin_merge.py 的 A 组断的就是这一眼）。
                #
                # 补的是两个板块**各自第一条子 Tab** 的内容（按构造顺序数）：
                #   运营数据 →「景点分时热度」；后台管理 →「景点图片与介绍」。
                # 这两个名字都改过很多轮了，别照抄注释里的名字，去数构造顺序。
                #
                # 与上面四条互不冲突，各管一头：这管「切进来」，那管「切回来」。
                # 首次进入运营数据时，按所选时间维度加载图表。
                ops_tab_item.select(_load_heat_panel, heat_inputs, heat_outputs)
                admin_tab_item.select(_load_spot_panel, [spot_choice],
                                      [spot_current, spot_description, spot_index,
                                       spot_position, spot_choice])

            # 志愿者无需进入其他后台板块，即可独立使用专区；手机端同样可用。
            with gr.TabItem('志愿者专区', visible=False, id='volunteer-zone', elem_id='volunteer-zone') as volunteer_tab_item:
                volunteer_panel = build_volunteer_panel(user_state)
                volunteer_tab_item.select(volunteer_panel.refresh, volunteer_panel.inputs,
                                          volunteer_panel.outputs, show_progress='hidden')

            def volunteer_tab_access(user):
                try:
                    account = current_account(user)
                    return gr.update(visible=can_open(account['role'], 'volunteer'))
                except PermissionError:
                    return gr.update(visible=False)
            user_state.change(volunteer_tab_access, [user_state], volunteer_tab_item, queue=False, show_progress='hidden')

            with gr.TabItem('工作反馈', visible=False, id='work-feedback', elem_id='work-feedback-tab') as work_tab_item:
                work_workspace, work_outputs, work_query_inputs, work_selection = build_work_feedback_panel(user_state)
                work_tab_item.select(work_workspace, [user_state, *work_query_inputs], work_outputs,
                                     show_progress='hidden')

            from src.utils.scenic_sites_ui import build_site_admin
            scenic_mutation_events = build_site_admin(user_state)

        # =================================================================
        # 登录 / 注册 / 登出 事件
        # =================================================================
        def _admin_tab_js(show_ops, show_admin):
            """注入 JS 强制 隐藏/显示 两个后台板块的标签按钮

            ⚠️ 这里的 JS **根本不执行**（gr.HTML 里的 script 在 gradio 4.44.1 不会跑），
            真正管用的机制是 SESSION_HEAD_OUTPUTS 里那两个页签上的 gr.update(visible=…)。
            留着它只是因为历史上靠它，删掉会让人以为少了一道护栏；改板块名或改角色
            可见性时**必须一起改**，否则这段代码与真实机制的说法就对不上了。

            2026-10-13 之前两个页签**同一道门**（一个布尔量管俩）；用户要求细分角色后
            不再同步：景区工作者只开「运营数据」、后台管理员只开「后台管理」，
            所以这里收两个布尔量，各管各的。
            """
            def _rule(name, show):
                return ("{n:'" + name + "',d:" + ("''" if show else "'none'") + "}")
            items = ",".join([_rule('运营数据', show_ops), _rule('后台管理', show_admin)])
            return ("<script>(function(){var n=[" + items + "],b=document.querySelectorAll"
                    "('button,[role=\"tab\"]');for(var i=0;i<b.length;i++){for(var j=0;j<n.length;j++){"
                    "if(b[i].textContent.includes(n[j].n)){b[i].style.display=n[j].d;}}}})()</script>")

        def _login_hider_js(hide):
            """通过 CSS 注入强制 隐藏/显示 登录遮罩

            ⚠️ 「隐藏」那条把 id 写了**两遍**，不是笔误。它必须压过 _LOGIN_CSS
            末尾窄屏那条 `@media (max-width:1179px) #login-overlay{display:flex
            !important}`：两条都是 !important 且特异性都是 (1,0,0)，于是**谁在
            文档里靠后谁赢**，而 login_hider 这个 gr.HTML 排在 login_col 前面
            （在 Gradio 布局里搜 login_hider= 和 elem_id="login-overlay" 就能看到
            前后关系），所以单写一遍 id 的话窄屏下永远读回 flex ——
            实测就是登录成功后遮罩不退，桌面（不命中那条 media）正常。
            写成 #login-overlay#login-overlay = (2,0,0)，与文档序无关，稳赢。

            「显示」那条**故意只写一遍 id**：桌面要的是 block，窄屏要的是 flex
            （_LOGIN_CSS 末尾那条），同为 (1,0,0) 且它在后面，所以窄屏下它赢、
            退回 flex 单列版式 —— 正是想要的。这里要是也写两遍，窄屏会被钉死
            成 block，整页版式散架。
            """
            if hide:
                return """<style>#login-overlay#login-overlay{display:none!important}</style>"""
            else:
                return """<style>#login-overlay{display:block!important}</style>"""


        def _reset_chat_session():
            """换账号时清空上一位游客的对话上下文。

            gr.State 的生命周期是**整个浏览器会话**，不是登录会话。不清的话，
            alice 登出、bob 在同一台机器上登录后，chat_history_state 里仍然是
            alice 的对话：界面上会看到上一个人的问答，而且
            detect_interests(..., chat_history_state) 会把 alice 的兴趣算到 bob
            头上。景区 kiosk 就是真人轮换使用的场景，这不是理论风险。
            返回 (chatbot, chat_history_state, pending_msg, render_payload,
                  avatar_dropdown, pending_images, user_image,
                  route_signal, route_pick_msg, 四张偏好卡)

            2026-09-28：原来第 5 项是 render_video_btn（按钮已删，8 项 → 7 项）。
            2026-09-29：末尾追加「本次游览偏好」那一组（7 项 → 13 项），
            见下面那段。

            形象选择那一项。它不在 gr.State 里，但和对话状态一样是**整个浏览器
            会话级**的：不清的话，上一位游客选了照片形象、下一位登录进来看到的还是
            照片，而不是默认的导游小灵。重置它的**值**就够了，不必在这里手写显隐 ——
            Gradio 的 .change() 对服务端下发的值同样会触发，_on_avatar_change 会自动
            把 live2d_col / photo_col 一起复位。顺序必须与 SESSION_OUTPUTS 末尾严格一致。

            最后两项（pending_images / user_image）同上：上传控件里挂着上一位游客
            照片的话，下一位登录进来直接打字会把别人的照片一起发出去。

            「本次游览偏好」那一组（route_signal + 已选那行 + 四张卡）**必须**在这里
            复位，理由和形象选择一模一样：它是整个浏览器会话级的。不清的后果有两条，
            而且都不报错：
              · route_signal 还留着上一位选的路线 —— 下一位游客一进来，数字人的
                回答就带着上一位的取向，地图上还亮着上一位那条路线的序号；
              · 卡片还亮着 —— 而 _open_visit_overlay 会因为 signal 为空而让「已选」
                那行也空着，表现成「一张亮着的卡 + 下面什么都没有」。
            四张卡的 variant 用 _visit_pick_outputs('') 一次算出来，
            别在这里手写 gr.update(variant='secondary')×4 —— 那会和它重复一份。
            """
            return ([], [], "", None,
                    gr.update(value=_LIVE2D_CHOICE), [], gr.update(value=None),
                    ) + _visit_pick_outputs('')

        def handle_login(username, password, device_raw, request=None):
            agent = request.headers.get('user-agent', '') if request else ''
            ok, msg, user = login(username, password, device=device_raw, user_agent=agent)
            if ok:
                user = dict(user, service_scenic_id=scenic_sites.active_id())
                role_text = role_label(user['role'])
                # 角色 → 能看哪两块后台板块。判据全在 user_auth.ROLES 那张表里
                # （唯一定义处），这里只负责取用，不再写 if role == 'admin'：
                #   产品开发人员  运营数据 + 后台管理
                #   后台管理员    后台管理
                #   景区工作者    运营数据
                #   普通游客      两块都没有
                #
                # 手机端保留前台四板块及角色获准的工作区，不开放两个后台页签。
                # 开发人员已在认证阶段拦截；使用认证返回的综合设备检测结果。
                on_mobile = _device_is_mobile(user['client_device'])
                show_ops = can_open(user['role'], 'ops') and not on_mobile
                show_admin = can_open(user['role'], 'console') and not on_mobile
                return (
                    user,                                    # user_state
                    gr.update(visible=False),                # login_col
                    gr.update(visible=True),                 # header_row
                    gr.update(visible=True, selected='guide'), # tabs
                    f"欢迎，{_html.escape(personal_settings.mask_contact(current_account(user).get('nickname') or user['username']))}（{role_text}）", # user_info
                    gr.update(visible=show_admin),           # admin_tab_item
                    _login_msg_html(msg, True),                # login_msg
                    _admin_tab_js(show_ops, show_admin),     # admin_tab_hider
                    _login_hider_js(True),                   # login_hider
                    # 登录成功 → 弹出「本次游览偏好」。
                    # ⚠️ 这里必须是 **False**（= 让浮层显示）。曾经写成 True，
                    #    而 True 的含义是「注入 display:none!important」—— 于是注释写着
                    #    「弹出」、代码却在收，浮层**从来就没弹出来过**，一路绿灯到今天。
                    #    参数含义见 _route_hider_js（模块级，:251 起），别凭字面猜。
                    # ⚠️ 失败分支里这一项是 gr.update()（不动），**不是** True：
                    #    游客在浮层里选到一半、手滑点了登录，不该被赶出去。
                    _route_hider_js(False),                 # route_hider
                    # 「运营数据」与「后台管理」是**两个**顶层页签，各开各的：
                    # 景区工作者只开前一块、后台管理员只开后一块、产品开发人员两块都开。
                    # 显隐判据与 admin_tab_item 同一张表，别在这里另写一套。
                    gr.update(visible=show_ops),             # ops_tab_item
                    gr.update(visible=False),                # personal_page
                    gr.update(visible=can_open(user['role'], 'work')), # work_tab_item
                ) + _reset_chat_session()
            else:
                return (
                    None,                                    # user_state
                    gr.update(),                             # login_col
                    gr.update(),                             # header_row
                    gr.update(),                             # tabs
                    gr.update(),                             # user_info
                    gr.update(visible=False),                # admin_tab_item
                    _login_msg_html(f"❌ {msg}", False),      # login_msg
                    _admin_tab_js(False, False),             # admin_tab_hider
                    _login_hider_js(False),                  # login_hider
                    gr.update(),                             # route_hider（不动，见上）
                    gr.update(visible=False),                # ops_tab_item
                    gr.update(visible=False),                # personal_page
                    gr.update(visible=False),                # work_tab_item
                ) + _reset_chat_session()

        # 提交按钮在 SESSION_OUTPUTS 之后还要下发的组件个数，顺序与
        # SUBMIT_OUTPUTS 的尾部严格一致：用户名、密码、模式、按钮文字、高亮条、
        # 注册字段组、确认密码、手机号、邮箱。所有「no-op」分支都按这个数补
        # gr.update()，少一个就会**整体错位**（gradio 按位置配对，报错都不报）。
        TAB_TAIL = 9

        def _submit(username, password, device_raw, mode, phone, email, confirm, request: gr.Request = None):
            """设计稿里只有**一颗**胶囊提交按钮，登录和注册共用它 —— 按页签分派。

            返回值 = SESSION_OUTPUTS + [用户名, 密码, 模式, 按钮文字, 高亮条]。
            走 SESSION_OUTPUTS 全量下发是必须的：登录成功后遮罩要收起、顶栏要出来，
            跟原来 login_btn.click 的行为一字不差，只是入口换成了这一颗按钮。

            ⚠️ `range(len(SESSION_OUTPUTS))`、`blank[:6]` 里那个 6 都是**按位置**算的：
            6 = login_msg 在 SESSION_OUTPUTS 里的下标。往 user_state 那一头插字段要
            连它一起改，往尾部追加则不用。
            ⚠️ 尾部的 9 是 TAB_TAIL（见下面的定义），不是「数出来的」——
            加/删尾部字段只改 TAB_TAIL 和 SUBMIT_OUTPUTS 两处，这里跟着走。
            """
            if mode != 'register':
                # 登录：不改页签，尾部输出全部 no-op
                return handle_login(username, password, device_raw, request) + tuple(gr.update() for _ in range(TAB_TAIL))
            # 两次密码不一致就地拦下。放在 register() 之前：那边的报错文案是
            # 「账号已存在」这类**身份**冲突，和「你两次打的不一样」不是一回事，
            # 混在一条消息里会让人以为账号被别人占了。
            if (password or '') != (confirm or ''):
                blank = tuple(gr.update() for _ in range(len(SESSION_OUTPUTS)))
                head = blank[:6] + (_login_msg_html("❌ 两次输入的密码不一致", False),) + blank[7:]
                return head + tuple(gr.update() for _ in range(TAB_TAIL))
            ok, msg = register(username, password, phone=phone, email=email)
            # 注册不碰会话状态：只有 index 6（login_msg）有值，其余 no-op
            blank = tuple(gr.update() for _ in range(len(SESSION_OUTPUTS)))
            head = blank[:6] + (_login_msg_html(("✅ " if ok else "❌ ") + msg, ok),) + blank[7:]
            if not ok:
                return head + tuple(gr.update() for _ in range(TAB_TAIL))
            # 注册成功 -> 自动切回「登录」页签，用户名留着、密码清掉，省一步手动切。
            # 注册专用的三个框（手机号/邮箱/确认密码）一并清空并收起 ——
            # 切回登录页签时它们是隐藏的，不清的话下次点「注册」会看到上一轮的残留。
            return head + (gr.update(placeholder='账号 / 电话号码 / 邮箱'),
                           # 密码清掉、占位也换回登录页那份 —— 只清值不换占位的话，
                           # 切回登录后密码框还写着「（必填）」。
                           gr.update(value='', placeholder='密码'),
                           gr.update(value='login'),
                           gr.update(value=_LOGIN_TAB_LABEL['login']),
                           _login_tab_js('login'),
                           gr.update(visible=False), gr.update(visible=False, value=''),
                           gr.update(value=''), gr.update(value=''))

        def handle_logout():
            return (
                None,                       # user_state
                gr.update(visible=True),    # login_col
                gr.update(visible=False),   # header_row
                gr.update(visible=False),   # tabs
                '',                         # user_info
                gr.update(visible=False),   # admin_tab_item
                "",                         # login_msg
                _admin_tab_js(False, False),# admin_tab_hider
                _login_hider_js(False),     # login_hider
                _route_hider_js(True),      # route_hider：登出时把浮层也收掉，
                                            # 否则下一位游客看到的登录页上盖着一张卡
                gr.update(visible=False),   # ops_tab_item（与 admin_tab_item 同进同退）
                gr.update(visible=False),   # personal_page
                gr.update(visible=False),   # work_tab_item
            ) + _reset_chat_session() + ('', '')  # 清空上一位用户的登录账号及密码。

        # 登录/登出都要清掉上一位游客的对话上下文，见 _reset_chat_session 的注释。
        # 末尾那一截必须与 _reset_chat_session() 的返回元组一一对应 —— 下面那条
        # assert 就是守着这句话的。原来只能靠注释，错了的表现是「登录后有一项
        # 静默错位」（比如上传控件里挂着上一位游客的照片），页面上不报任何错。
        #
        # gen_video **不在**这个表里，是故意的：它是「上一位游客留下的画面」，
        # 但视频现在挂在 photo_col 里、默认形象是 Live2D，photo_col 自己就是隐藏的，
        # 而且 _reset_chat_session 会把 avatar_dropdown 复位成小灵 —— 画面跟着一起
        # 藏了。不清它的值是为了省一次大文件的状态传输。真要清的话，加在这里，
        # 别忘了同步改 _reset_chat_session 的元组。
        # ⚠️ ops_tab_item 是 2026-10-08 拆板块时**追加在末尾**的，不是插在
        #    admin_tab_item 旁边的。下面 _submit 里 `blank[:6]` / `blank[7:]` 那个
        #    6 就是 login_msg 的下标，插在中间会让「两次密码不一致」这句提示
        #    落到别的组件上 —— 页面不报错、只是提示不出现。往尾部追加不受影响。
        SESSION_HEAD_OUTPUTS = [user_state, login_col, header_row, tabs, user_info,
                                admin_tab_item, login_msg, admin_tab_hider,
                                login_hider, route_hider, ops_tab_item, personal_page, work_tab_item]
        SESSION_TAIL_OUTPUTS = [chatbot, chat_history_state, pending_msg,
                                render_payload, avatar_dropdown,
                                pending_images, user_image] + VISIT_PICK_OUTPUTS
        SESSION_OUTPUTS = SESSION_HEAD_OUTPUTS + SESSION_TAIL_OUTPUTS
        assert len(SESSION_TAIL_OUTPUTS) == len(_reset_chat_session()), (
            'SESSION_OUTPUTS 的尾部与 _reset_chat_session() 的返回值项数对不上：'
            '%d vs %d。多一项少一项都会让登录时整条链**静默错位**。'
            % (len(SESSION_TAIL_OUTPUTS), len(_reset_chat_session())))

        # 页面加载和点击登录时均重新检测设备，避免快速登录或横竖屏切换沿用旧值。
        # 手机 UA、移动设备标志、触摸版 iPad 及小屏粗指针按移动端处理；
        # 电脑缩窄窗口不影响开发人员登录，大屏触摸一体机也可使用后台。
        # 箭头函数里一个反引号都不许有（Gradio 会把整串包进模板字面量，成对也不行）。
        demo.load(
            None, None, device_state,
            js="() => " + _LOGIN_DEVICE_EXPRESSION
        )

        # 页签切换：只换模式和高亮，读都不读输入框 —— 所以切页签不会丢用户已经敲的字。
        # 输出 = 模式 / 按钮文字 / 高亮条 / 两个按钮的 variant（高亮的两条路
        # 见 _login_tab_js 的注释，哪条通都行）/ 注册专有字段的显隐 / 账号框占位。
        # ⚠️ registration_fields 和 register_confirm 必须**一起**开合。它俩是两个
        # 独立组件，只切一个就会出现「登录页底下多一个空的确认密码框」。
        def _switch_tab(mode):
            is_login = (mode == 'login')
            return (mode,
                    gr.update(value=_LOGIN_TAB_LABEL[mode]),
                    _login_tab_js(mode),
                    gr.update(variant='primary' if is_login else 'secondary'),
                    gr.update(variant='secondary' if is_login else 'primary'),
                    gr.update(visible=not is_login),
                    gr.update(visible=not is_login),
                    gr.update(placeholder='账号 / 电话号码 / 邮箱' if is_login else '账号（必填）'),
                    # 密码框的占位也要跟着换：注册页五个框都带「（必填）」，
                    # 只有密码是光秃秃的「密码」会显得漏标了一个。
                    gr.update(placeholder='密码' if is_login else '密码（必填）'))

        TAB_OUTPUTS = [auth_mode, submit_btn, ind_html, login_tab, reg_tab,
                       registration_fields, register_confirm, login_username, login_password]
        login_tab.click(fn=lambda: _switch_tab('login'), inputs=[], outputs=TAB_OUTPUTS)
        reg_tab.click(fn=lambda: _switch_tab('register'), inputs=[], outputs=TAB_OUTPUTS)

        # 提交：多一项 auth_mode 入参，多 TAB_TAIL 项页签相关出参（注册成功会顺手切回登录页）。
        # 尾部顺序必须与 _submit 里那两处长元组一字不差。
        SUBMIT_OUTPUTS = SESSION_OUTPUTS + [login_username, login_password, auth_mode,
                                            submit_btn, ind_html, registration_fields,
                                            register_confirm, register_phone, register_email]
        def _reset_frontend_panels():
            return (gr.update(visible=False), '', gr.update(choices=[], value=None), 0, '', '',
                    gr.update(value=None), gr.update(value=visit_planner.GPS_LOCATION), visit_planner.overview(), '请选择一条路线和当前位置。',
                    '', visit_planner.location_status(''), '', '', None,
                    '', '', None, '', '', gr.update(value=None))

        frontend_panel_outputs = [history_panel, history_search, history_choices, history_page_state,
                                  history_page_label, history_content, visit_choice, visit_current, visit_intro, visit_result,
                                  location_signal, location_status, review_comment, review_result, review_rating,
                                  spot_comment, spot_result, spot_rating, fb_comment, fb_result, fb_rating]

        preference_outputs = [avatar_dropdown, voice_select, language_select, route_signal, preference_notice]

        def _settings_updates(settings):
            return (gr.update(value=settings['avatar']),
                    gr.update(choices=personal_settings.voice_choices(settings['avatar'], settings['language']), value=settings['voice']),
                    gr.update(choices=personal_settings.language_choices(settings['avatar']), value=settings['language']),
                    settings['route'], '')

        def _restore_saved_preferences(user):
            try:
                settings = personal_settings.preferences(user) if user else personal_settings.default_preferences()
                return _settings_updates(settings)
            except (PermissionError, ValueError, TypeError) as exc:
                # Do not replace a saved voice when administrators have removed its configuration.
                settings = personal_settings.default_preferences()
                result = list(_settings_updates(settings))
                result[1] = gr.update(choices=personal_settings.voice_choices(settings['avatar'], settings['language']), value=None)
                result[4] = '保存的偏好暂不可用：' + str(exc) + ' 请到个人中心重新选择。'
                return tuple(result)

        def _save_personal_preferences(user, avatar, language, voice, route):
            try:
                settings = personal_settings.save_preferences(user, avatar, language, voice, route)
                return ('✅ 偏好已保存并应用，下一次讲解生效；再次登录会恢复。',) + _settings_updates(settings)
            except (PermissionError, ValueError) as exc:
                return (str(exc),) + tuple(gr.update() for _ in preference_outputs)

        center.save_preferences.click(_save_personal_preferences, center.preference_inputs,
                                      [center.pref_message] + preference_outputs, show_progress='hidden')
        def _save_personal_profile(user, nickname, image, reset):
            result = update_profile(user, nickname, image, reset)
            if result[0].startswith('✅'):
                account = current_account(user)
                name = personal_settings.mask_contact(account.get('nickname') or account['username'])
                return result + (f"欢迎，{_html.escape(name)}（{role_label(account['role'])}）",)
            return result + (gr.update(),)
        center.save_profile.click(_save_personal_profile, center.profile_inputs,
                                  center.profile_outputs + [personal_entry, user_info], show_progress='hidden')

        def _personal_entry(user):
            try:
                return personal_settings.entry_html(user)
            except PermissionError:
                return ''
        user_state.change(_personal_entry, [user_state], personal_entry, queue=False, show_progress='hidden')

        def _personal_work_entry(user):
            try:
                require_section(user, 'work')
                return gr.update(visible=False), gr.update(visible=True, selected='work-feedback'), _route_hider_js(True)
            except PermissionError as exc:
                gr.Warning(str(exc))
                return gr.update(), gr.update(), gr.update()
        center.work_button.click(_personal_work_entry, [user_state], [personal_page, tabs, route_hider], show_progress='hidden')

        def _personal_volunteer_entry(user):
            try:
                require_section(user, 'volunteer')
                return gr.update(visible=False), gr.update(visible=True, selected='volunteer-zone'), _route_hider_js(True)
            except PermissionError as exc:
                gr.Warning(str(exc))
                return gr.update(), gr.update(), gr.update()
        center.volunteer_button.click(_personal_volunteer_entry, [user_state],
                                      [personal_page, tabs, route_hider], show_progress='hidden')


        submit_btn.click(
            fn=_submit,
            inputs=[login_username, login_password, device_state, auth_mode,
                    register_phone, register_email, register_confirm],
            outputs=SUBMIT_OUTPUTS,
            js="(...args) => { args[2] = " + _LOGIN_DEVICE_EXPRESSION + "; return args; }"
        ).then(_refresh_popular, [user_state, chat_history_state], popular_buttons, show_progress="hidden").then(
            _reset_frontend_panels, outputs=frontend_panel_outputs, queue=False, show_progress="hidden").then(
            _restore_saved_preferences, [user_state], preference_outputs, queue=False, show_progress='hidden')
        logout_btn.click(
            fn=handle_logout,
            inputs=[],
            outputs=SESSION_OUTPUTS + [login_username, login_password],
        ).then(_reset_frontend_panels, outputs=frontend_panel_outputs, queue=False, show_progress="hidden").then(
            _restore_saved_preferences, [user_state], preference_outputs, queue=False, show_progress='hidden')

        def _open_personal_home(user):
            try:
                content = home_html(user)
            except PermissionError as exc:
                gr.Warning(str(exc))
                return tuple(gr.update() for _ in range(9))
            return gr.update(visible=True), gr.update(visible=False), content, gr.update(visible=False), '', '', '', '', _route_hider_js(True)

        personal_home_btn.click(_open_personal_home, [user_state],
                                [personal_page, tabs, personal_content, change_pwd_row,
                                 pwd_old, pwd_new, pwd_confirm, pwd_msg, route_hider], show_progress='hidden').then(
            center.load, [user_state, avatar_dropdown, voice_select, language_select, route_signal],
            center.load_outputs, show_progress='hidden')

        def _close_personal_home():
            return gr.update(visible=False), gr.update(visible=True), gr.update(visible=False), '', '', '', ''

        personal_back_btn.click(_close_personal_home,
                                outputs=[personal_page, tabs, change_pwd_row, pwd_old, pwd_new, pwd_confirm, pwd_msg],
                                show_progress='hidden')
        user_state.change(lambda: ('', gr.update(visible=False), '', '', '', ''),
                          outputs=[personal_content, change_pwd_row, pwd_old, pwd_new, pwd_confirm, pwd_msg],
                          show_progress='hidden')

        # 修改密码 — 表单位于个人主页，展开时保持主页。
        def _show_change_pwd():
            return (gr.update(visible=True),   # change_pwd_row
                    gr.update(),              # tabs
                    "", "", "", "")          # 清空输入和消息

        change_pwd_btn.click(
            fn=_show_change_pwd,
            inputs=[],
            outputs=[change_pwd_row, tabs, pwd_old, pwd_new, pwd_confirm, pwd_msg]
        )

        # 修改密码 — 取消
        def _cancel_change_pwd():
            return (gr.update(visible=False),   # change_pwd_row
                    gr.update(),                # tabs
                    "", "", "", "")              # 清空

        pwd_cancel_btn.click(
            fn=_cancel_change_pwd,
            inputs=[],
            outputs=[change_pwd_row, tabs, pwd_old, pwd_new, pwd_confirm, pwd_msg]
        )

        # 修改密码 — 提交
        def _submit_change_pwd(user, old_pwd, new_pwd, confirm_pwd):
            try:
                from src.utils.user_auth import current_account
                account = current_account(user)
            except PermissionError as exc:
                return (gr.update(), gr.update(), "", "", "", str(exc))
            if new_pwd != confirm_pwd:
                return (gr.update(), gr.update(),
                        gr.update(), gr.update(), gr.update(), "两次输入的新密码不一致")
            ok, msg = change_password(account['username'], old_pwd, new_pwd)
            if ok:
                return (gr.update(visible=True), gr.update(),
                        "", "", "", f"✅ {msg}")
            else:
                return (gr.update(), gr.update(),
                        gr.update(), gr.update(), gr.update(), f"❌ {msg}")

        pwd_submit_btn.click(
            fn=_submit_change_pwd,
            inputs=[user_state, pwd_old, pwd_new, pwd_confirm],
            outputs=[change_pwd_row, tabs, pwd_old, pwd_new, pwd_confirm, pwd_msg]
        )

        # Rebuild the public surfaces on every page load; Blocks itself is built
        # only once, while the globally active service area can change later.
        scenic_theme = gr.HTML('', elem_id='scenic-service-theme')

        def _service_payload():
            site = scenic_sites.get_site()
            return _json.dumps({'token': scenic_sites.active_token(), 'id': site['id'], 'name': site['name'],
                                'legacy': scenic_sites.is_legacy(),
                                'note': site.get('sidebar_note', '智游旗山，慧解万佛。' if scenic_sites.is_legacy() else '了解' + site['name']),
                                'welcome_title': site.get('welcome_title', '欢迎使用 传图问导游'),
                                'welcome_text': site.get('welcome_text', '上传图片或语音提问，开启你的旅行咨询之旅')}, ensure_ascii=False)

        scenic_watch = gr.Textbox(value=_service_payload(), visible=False, elem_id='scenic-service-watch')

        def _load_service_surfaces(current=None, selected_spot=None, review_spot=None, selected_route='', location=''):
            site = scenic_sites.editable_site()
            name = _html.escape(site['name'])
            legacy = scenic_sites.is_legacy()
            hero = ("<h1 class='lg-title'>" + _html.escape(site['login_title']) + '</h1>' + _LG_SQUIGGLE +
                    "<p class='lg-sub'>" + _html.escape(site['login_subtitle']) + '</p>')
            features = _login_feats_html().replace('轻松玩转旗山万佛寺', '了解' + name)
            tagline = _html.escape(site['login_tagline'])
            visit_head = ("<div class='rt-kicker'>本次游览偏好</div><h2 class='rt-title'>今天想怎样游" + name +
                          "？</h2><p class='rt-sub'>选择适合您的路线；资料未补齐时，可先查看景点介绍。</p>")
            background = ''
            if not legacy or site.get('content_managed') or site.get('cover'):
                picture = site.get('cover')
                value = ("linear-gradient(#16274866,#16274866),url('/file=assets/" + picture + "') center / cover" if picture else
                         'linear-gradient(135deg,#40547a,#324c65)')
                background = ('<style>#login-overlay#login-overlay{background:' + value +
                              '!important}#app-header#app-header{background:' + value +
                              '!important}#lg-hero .lg-title{font-size:clamp(28px,4vw,62px)!important}</style>')
            names = [s['name'] for s in load_all_spots()]
            current = current if current in [visit_planner.GPS_LOCATION] + names else visit_planner.GPS_LOCATION
            selected_spot = selected_spot if selected_spot in names else (names[0] if names else None)
            review_spot = review_spot if review_spot in names else (names[0] if names else None)
            return (hero, features, "<div class='lg-tag-in'><span class='lg-tag-tx'>" + tagline + '</span></div>',
                    "<span class='top-title'>" + name + ' · AI 数字导游</span>',
                    visit_head, background,
                    _build_scenic_map_html(),
                    gr.update(choices=[visit_planner.GPS_LOCATION] + names, value=current),
                    gr.update(choices=names, value=selected_spot),
                    gr.update(choices=names, value=review_spot), _service_payload()
                    ) + _sync_visit_surfaces(selected_route, current, location)

        service_outputs = [scenic_login_hero, scenic_login_features, scenic_login_tag, scenic_header,
                           scenic_visit_head, scenic_theme, scenic_frame, visit_current,
                           spot_choice, spot_pick, scenic_watch] + route_sync_outputs
        service_watch_js = """(value) => {
            // A chained update can run while its hidden input is initializing.
            // Empty/no-op payloads must not turn into a red frontend Error toast.
            if (typeof value !== 'string' || !value.trim()) return [];
            let site;
            try { site = JSON.parse(value); } catch (error) { return []; }
            if (!site || typeof site.id !== 'string' || typeof site.name !== 'string') return [];
            // Only an explicit switch of the serving area invalidates area-bound
            // sessions. Content revisions update components without navigation.
            if (window.guideServiceId && window.guideServiceId !== site.id) {
                window.location.reload();
                return [];
            }
            window.guideServiceId = site.id;
            document.title = site.name + ' · AI 数字导游';
            const brand = document.querySelector('#guide-sidebar-shell .guide-sidebar-brand strong');
            if (brand) brand.textContent = site.name;
            const note = document.querySelector('#guide-sidebar-shell .guide-sidebar-note strong');
            if (note) note.textContent = site.note;
            const welcomeTitle = document.querySelector('.service-welcome-title');
            const welcomeText = document.querySelector('.service-welcome-text');
            if (welcomeTitle) welcomeTitle.textContent = site.welcome_title;
            if (welcomeText) welcomeText.textContent = site.welcome_text;
            return [];
        }"""
        demo.load(_load_service_surfaces, inputs=[], outputs=service_outputs, show_progress='hidden').then(
            fn=None, inputs=[scenic_watch], outputs=[], js=service_watch_js)

        def _refresh_service_surfaces(previous, current, selected_spot, review_spot, selected_route, location):
            try:
                payload = _json.loads(previous or '{}')
                previous_token = payload.get('token') if isinstance(payload, dict) else None
            except (TypeError, ValueError):
                previous_token = None
            if previous_token == scenic_sites.active_token():
                return tuple(gr.update() for _ in service_outputs)
            # No auth, navigation or developer form outputs: preserve the login,
            # selected tab, unsaved fields and the marker editor's current view.
            return _load_service_surfaces(current, selected_spot, review_spot, selected_route, location)

        # Update on deliberate edits/navigation, never on an idle-page timer.
        service_inputs = [scenic_watch, visit_current, spot_choice, spot_pick, route_signal, location_signal]
        for saved_event in scenic_mutation_events:
            saved_event.then(_refresh_service_surfaces, service_inputs, service_outputs, show_progress='hidden').then(
                fn=None, inputs=[scenic_watch], outputs=[], js=service_watch_js)

        def _service_tab_selected(evt: gr.SelectData, previous, current, selected_spot, review_spot, selected_route, location):
            if evt.value not in ('AI 数字导游', '景区地图', '游览偏好', '游客评论区'):
                return tuple(gr.update() for _ in service_outputs)
            return _refresh_service_surfaces(previous, current, selected_spot, review_spot, selected_route, location)

        tabs.select(_service_tab_selected, service_inputs, service_outputs, show_progress='hidden').then(
            fn=None, inputs=[scenic_watch], outputs=[], js=service_watch_js)

        def _section_timer_activity(evt: gr.SelectData):
            return (gr.update(active=bool(evt.selected and evt.value == '景区地图')),)

        tabs.select(_section_timer_activity, inputs=[], outputs=[map_ratings_timer], show_progress='hidden')

    install_voice_routes(demo, voice_registry, lambda: VoiceEngine(LLM_INSTANCE))
    from src.utils.volunteer_events import install_activity_routes
    install_activity_routes(demo)
    from src.utils.review_events import HUB as review_hub
    install_activity_routes(demo, review_hub, '/guide-reviews/events')
    from src.utils.miniprogram_api import install_miniprogram_routes
    install_miniprogram_routes(demo, lambda: LLM_INSTANCE)
    # One login fans out into more than ten initialization events. A queue of
    # ten rejects valid requests, including role visibility, before they run.
    # Configure every launcher consistently; expensive jobs retain their normal
    # Gradio concurrency limits. Access updates bypass the work queue, while
    # login/logout retain SSE so Gradio 4 emits their State.change events.
    demo.queue(max_size=None)
    return demo


def launch_web(server_name, server_port):
    demo = sadtalker_demo()
    # 监听地址同样可用环境变量覆盖，**默认仍然是 127.0.0.1**（保持原状）。
    # 想让手机连（同一 Wi-Fi / Windows 移动热点 / USB 端口转发）就设
    # 手机局域网访问时可将 SADTALKER_HOST 设为 0.0.0.0。
    # ⚠️ 打开它会让上面 allowed_paths 里那条安全论证**失效**：那条论证的前提正是
    #    「只在 localhost 监听，同机能访问这个端口的人本来就直接读得到 %TEMP%」。
    #    改成 0.0.0.0 之后，**同一网段上任何人都能**通过 /gradio_api/file=…
    #    读到 %TEMP%\gradio 里那些上传缓存（以及 assets/ 与 data/uploads/）。
    #    所以只在可信网络上开：自家路由器、或 Windows 移动热点（那样只有你的
    #    手机在这张网里）。展厅/学校这类公共 Wi-Fi 上别开。
    # allowed_paths：三条 —— assets/（景区地图的导览图、景点照片走
    # /file=assets/… 取）、data/uploads/（游客上传图的归档副本，聊天气泡与
    # 后台日志里的缩略图都指向它）、以及 %TEMP%\gradio（gradio 自己的上传缓存：
    # 「已发送、还在等回答」那十几秒里气泡上显示的就是它）。不加会 403
    # （gradio/routes.py:598-605），表现为「图明明有、路径也对，就是加载不出来」。
    # 它只是往白名单里追加目录，头像和生成视频走的是 temp_file_sets
    # （created_by_app）那条路，不受影响。
    # ⚠️ 这个入参不为 None 时，GRADIO_ALLOWED_PATHS 环境变量会被**整个顶掉**
    # （gradio/blocks.py:2303-2312），所以这里必须与 _allow_dir 那三处调用同步。
    #
    # max_file_size：4.44.1 里它只在 launch() 上（Blocks.__init__ 没有这个参数）。
    # 刻意设成应用上限的 4 倍而不是等于 MAX_UPLOAD_BYTES —— gradio 超限时弹的是
    # **英文** toast（"File size exceeds the maximum allowed size of N bytes"），
    # 中文界面里很突兀。设高之后，8~32MB 这段常见的「手机原图」由服务端那道
    # 关卡接住、给人话提示；只有大到离谱的（>32MB）才落到英文 toast 上，
    # 而它的作用是别让几百 MB 的文件真被传上来、占满 %TEMP%。
    demo.launch(server_name=server_name, server_port=server_port,
                allowed_paths=[_ASSETS_DIR, _UPLOAD_DIR, _TEMP_GRADIO_DIR],
                max_file_size=f'{MAX_UPLOAD_BYTES * 4}b')


if __name__ == "__main__":
    launch_web(os.environ.get('SADTALKER_HOST', '127.0.0.1'),
               int(os.environ.get('SADTALKER_PORT', '7861')))
