"""个人中心：资料、本人记录及真实生效的偏好。"""
import base64
import re
import uuid
import warnings
from html import escape
from pathlib import Path
from PIL import Image, ImageOps
from src.utils import data_store as store, user_auth as auth, avatar_voices, chat_history
from src.utils.avatar_manager import list_avatars
from src.utils.recommendation import VISIT_PREFERENCES, NO_ROUTE

LIVE = '导游小灵（Live2D 实时）'
LANGUAGES = {'zh-CN': '普通话', 'zh-HK': '粤语', 'zh-TW': '台湾普通话'}
LANGUAGE_PROMPTS = {
    'zh-CN': '本轮讲解语言为普通话：使用简体中文、自然的普通话表达回答。',
    'zh-HK': '本轮讲解语言为粤语：使用繁體中文和自然的香港粵語口語回答，例如「係」「嘅」「可以喺」。保留景点专名及事实，不要改用普通话表达。',
    'zh-TW': '本轮讲解语言为台湾普通话：使用繁體中文及自然的臺灣華語表达回答。保留景点专名及事实。',
}
SCOPE = '记录保存在当前平台部署中，按登录账号查询；可跨登录查看，不提供云端同步。历史讲解仅支持文字查看。'


def mask_contact(value):
    value = str(value or '')
    if '@' in value:
        local, domain = value.rsplit('@', 1)
        return (local[:1] or '*') + '***@' + domain
    if re.fullmatch(r'\+?[\d\s-]{7,}', value):
        return value[:3] + '****' + value[-4:]
    return value


def avatar_names():
    return [LIVE] + [name for name, _ in list_avatars()]


def voice_language(voice):
    return next((key for key in LANGUAGES if str(voice or '').startswith(key + '-')), None)


def language_choices(avatar):
    ids = {voice_language(v) for _, v in avatar_voices.selection(avatar)[0]}
    return [(label, key) for key, label in LANGUAGES.items() if key in ids]


def voice_choices(avatar, language):
    return [(label, voice) for label, voice in avatar_voices.selection(avatar)[0]
            if voice_language(voice) == language]


def validate_preferences(avatar, language, voice, route):
    if avatar not in avatar_names():
        raise ValueError('所选数字人形象已不可用，请重新选择。')
    if language not in LANGUAGES or voice not in {v for _, v in voice_choices(avatar, language)}:
        raise ValueError('请选择与讲解语言、数字人形象匹配的音色；不会自动替换所选声音。')
    if route not in [NO_ROUTE] + [p['route_id'] for p in VISIT_PREFERENCES]:
        raise ValueError('请选择有效的游览偏好。')
    return dict(avatar=avatar, language=language, voice=voice, route=route)


def default_preferences():
    _, voice = avatar_voices.selection(LIVE)
    return dict(avatar=LIVE, language=voice_language(voice) or 'zh-CN', voice=voice, route=NO_ROUTE)


def preferences(user):
    return validate_preferences(**(auth.current_account(user)['preferences'] or default_preferences()))


def save_preferences(user, avatar, language, voice, route):
    settings = validate_preferences(avatar, language, voice, route)
    with auth._auth_lock:
        account = auth.current_account(user)
        users = auth._load()
        users[account['username']]['preferences'] = settings
        auth._save(users)
    return settings


def _avatar_dir():
    return Path(auth.AUTH_FILE).resolve().parent / 'profile_avatars'


def avatar_data(account):
    name = account.get('avatar_file') or ''
    if not re.fullmatch(r'[a-f0-9]{32}\.jpg', name):
        return ''
    path = _avatar_dir() / name
    if not path.is_file() or path.stat().st_size > 2 * 1024 * 1024:
        return ''
    return 'data:image/jpeg;base64,' + base64.b64encode(path.read_bytes()).decode('ascii')


def save_profile(user, nickname, image_path=None, reset_avatar=False):
    nickname = (nickname or '').strip()
    if not 1 <= len(nickname) <= 20 or any(ord(c) < 32 for c in nickname):
        raise ValueError('昵称请输入 1～20 个字符，不含换行或控制字符。')
    if reset_avatar and image_path:
        raise ValueError('请只选择上传新头像或恢复默认头像中的一项。')
    auth.current_account(user)
    filename = None
    if image_path:
        path = Path(image_path)
        if not path.is_file() or path.stat().st_size > 5 * 1024 * 1024:
            raise ValueError('头像图片请控制在 5 MB 以内。')
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error', Image.DecompressionBombWarning)
                with Image.open(path) as source:
                    if source.format not in ('PNG', 'JPEG', 'WEBP'):
                        raise ValueError('头像仅支持 PNG、JPG 或 WEBP 图片。')
                    if source.width * source.height > 16000000:
                        raise ValueError('头像图片尺寸过大，请使用不超过 1600 万像素的图片。')
                    source.load()
                    image = ImageOps.fit(ImageOps.exif_transpose(source).convert('RGB'), (256, 256))
            filename = uuid.uuid4().hex + '.jpg'
            _avatar_dir().mkdir(parents=True, exist_ok=True)
            image.save(_avatar_dir() / filename, format='JPEG', quality=88)
        except (OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
            raise ValueError('无法读取头像，请上传有效的 PNG、JPG 或 WEBP 图片。') from exc
    try:
        with auth._auth_lock:
            account = auth.current_account(user)
            users = auth._load()
            users[account['username']]['nickname'] = nickname
            if filename or reset_avatar:
                users[account['username']]['avatar_file'] = filename or ''
            auth._save(users)
    except Exception:
        if filename:
            (_avatar_dir() / filename).unlink(missing_ok=True)
        raise
    return auth.current_account(user)


def entry_html(user):
    if not user:
        return ''
    data = avatar_data(auth.current_account(user))
    return ('<style>#personal-home-btn::before{background-image:url("' + data + '")!important;'
            'background-size:cover!important;border-radius:50%;}</style>') if data else ''


def feedback_records(user):
    account = auth.current_account(user)
    own_logs = {r['id']: r for r in chat_history.records(user)}
    result = []
    for filename, kind in [('feedback.json', '使用建议'), ('visitor_reviews.json', '游客评论')]:
        for row in store._load_json(filename):
            if filename == 'visitor_reviews.json' and row.get('source') != 'visitor_comment_area':
                continue
            owned = row.get('username') == account['username'] and (not row.get('user_id') or row['user_id'] == account['id'])
            if not row.get('username'):
                owned = row.get('chat_log_id') in own_logs
            if not owned:
                continue
            item = dict(row, category=kind, record_key=filename + ':' + row['id'])
            parent = own_logs.get(row.get('chat_log_id'), {})
            item['scenic_name'] = row.get('scenic_name') or parent.get('scenic_name') or ''
            result.append(item)
    return sorted(result, key=lambda r: (r.get('timestamp', ''), r['record_key']), reverse=True)


def record_page(user, kind='history', index=0):
    rows = chat_history.records(user) if kind == 'history' else feedback_records(user)
    pages = max(1, (len(rows) + 9) // 10)
    index = max(0, min(int(index or 0), pages - 1))
    selected = rows[index * 10:(index + 1) * 10]
    ids, values = [], []
    for row in selected:
        ids.append(row['id'] if kind == 'history' else row['record_key'])
        scope = row.get('scenic_name') or '未记录景区'
        if row.get('spot'):
            scope += ' · ' + row['spot']
        text = str(row.get('user_message') or '图片提问') if kind == 'history' else str(row.get('comment') or '仅评分')
        value = [text[:45], row.get('timestamp', ''), scope]
        if kind != 'history':
            value = [row['category']] + value + [f"{row.get('rating', '—')} / 5"]
        values.append(value)
    return values, ids, index, f'共 {len(rows)} 条 · 第 {index + 1}/{pages} 页'


def feedback_detail(user, key):
    row = next((r for r in feedback_records(user) if r['record_key'] == key), None)
    if not row:
        return '<p>暂无可查看的反馈。</p>'
    e = lambda v: escape(str(v or ''))
    result = (f'<article class="personal-review"><h3>{e(row["category"])}</h3>'
              f'<p>{e(row.get("timestamp"))} · {e(row.get("scenic_name") or "未记录景区")} '
              f'· {e(row.get("spot") or "未记录景点")} · 评分 {e(row.get("rating"))} / 5</p>'
              f'<p>{e(row.get("comment") or "仅提交评分")}</p>')
    if row['category'] == '使用建议':
        result += '<small>此建议仅用于产品改进，不在游客评论区公开。当前没有处理状态和工作人员回复记录。</small>'
    else:
        result += '<small>发布在游客评论区。以下为该评论的真实讨论回复。</small>'
        for reply in row.get('replies') or []:
            result += (f'<p>{e(mask_contact(reply.get("username")))} · {e(reply.get("timestamp"))}'
                       f'<br>{e(reply.get("comment") or reply.get("content"))}</p>')
    return result + '</article>'


def home_html(user):
    account = auth.current_account(user)
    e = lambda v: escape(str(v or ''))
    image = avatar_data(account)
    avatar = f'<img src="{image}" alt="我的头像">' if image else '<span aria-hidden="true">👤</span>'
    nickname = account.get('nickname') or mask_contact(account['username'])
    parts = [f'<div class="personal-card"><div class="personal-profile"><div class="personal-avatar">{avatar}</div>'
             f'<div><h2>{e(nickname)}</h2><p class="personal-role">{e(auth.role_label(account["role"]))}</p></div></div>'
             '<dl class="personal-fields">']
    for label, key in [('账号', 'username'), ('手机号', 'phone'), ('邮箱', 'email')]:
        if account.get(key):
            parts.append(f'<dt>{label}</dt><dd>{e(mask_contact(account[key]))}</dd>')
    parts.append('</dl><div class="personal-counts">我的讲解 ' + str(len(chat_history.records(user)))
                 + ' 条 · 我的反馈 ' + str(len(feedback_records(user))) + ' 条</div></div>')
    return ''.join(parts)


def role_html(user):
    account = auth.current_account(user)
    if account['role'] == 'user':
        return '', False
    from src.utils.work_feedback import list_tickets
    tickets = list_tickets(user)
    title = '工作反馈收件' if account['role'] == 'developer' else '我的工作反馈'
    counts = ' · '.join(f'{s} {sum(r["status"] == s for r in tickets)}' for s in ('未接收', '处理中', '已处理'))
    return f'<div class="personal-card"><h3>{title}</h3><p>{counts}</p></div>', True
