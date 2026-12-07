"""Native WeChat visitor API, mounted in the existing Gradio process.

No client-supplied identity or model keys are trusted. Sessions are ephemeral;
the existing account/content/review stores remain the authoritative data source.
"""
import hashlib
import asyncio
import json
import math
import os
import secrets
import tempfile
import threading
import time
from contextlib import asynccontextmanager, contextmanager
from functools import wraps
from pathlib import Path
from typing import Optional, Union
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field, StrictFloat, StrictInt
from PIL import Image, ImageOps
from starlette.background import BackgroundTask

from src.utils import data_store as store, scenic_sites as sites, user_auth as auth
from src.utils.ratings import normalize_rating

PREFIX = '/mini-api'


def gcj02(point):
    """Convert the website's WGS84 pins to the native map's GCJ02 coordinates."""
    lat, lon = map(float, point)
    if os.getenv('MINIPROGRAM_SOURCE_COORDS', 'wgs84') == 'gcj02' or not (72.004 <= lon <= 137.8347 and .8293 <= lat <= 55.8271):
        return dict(latitude=lat, longitude=lon)
    x, y = lon - 105, lat - 35
    a = -100 + 2*x + 3*y + .2*y*y + .1*x*y + .2*math.sqrt(abs(x))
    b = 300 + x + 2*y + .1*x*x + .1*x*y + .1*math.sqrt(abs(x))
    common = (20*math.sin(6*x*math.pi) + 20*math.sin(2*x*math.pi)) * 2/3
    a += common + (20*math.sin(y*math.pi) + 40*math.sin(y/3*math.pi))*2/3 + (160*math.sin(y/12*math.pi) + 320*math.sin(y*math.pi/30))*2/3
    b += common + (20*math.sin(x*math.pi) + 40*math.sin(x/3*math.pi))*2/3 + (150*math.sin(x/12*math.pi) + 300*math.sin(x/30*math.pi))*2/3
    rad = lat*math.pi/180
    magic = 1 - .006693421622965943*math.sin(rad)**2
    a = a*180 / ((6378245*(1-.006693421622965943)/(magic*math.sqrt(magic)))*math.pi)
    b = b*180 / (6378245/math.sqrt(magic)*math.cos(rad)*math.pi)
    return dict(latitude=lat+a, longitude=lon+b)


def media_url(path):
    return PREFIX + '/assets/' + quote(str(path), safe='/') if path else ''


def public_review(row, username=''):
    from src.utils.review_discussion import masked_name
    votes = row.get('votes', {})
    return dict(id=row['id'], author=masked_name(row.get('username')), rating=row.get('rating'),
                comment=row.get('comment', ''), timestamp=row.get('timestamp', ''), spot=row.get('spot', ''),
                up=sum(v == 'up' for v in votes.values()), down=sum(v == 'down' for v in votes.values()),
                my_vote=votes.get(username, ''), is_demo=bool(row.get('is_demo') or row.get('demo_batch')), has_image=bool(row.get('has_image')), replies=[dict(id=r.get('id', ''), author=masked_name(r.get('username')),
                comment=r.get('comment', ''), timestamp=r.get('timestamp', '')) for r in row.get('replies', [])])


class MiniService:
    def __init__(self, engine_factory, ttl=86400, voice_engine_factory=None):
        from src.utils.voice_call import VoiceRegistry, VoiceEngine
        self.engine_factory, self.ttl = engine_factory, ttl
        self.sessions, self.limits = {}, {}
        self.lock = threading.RLock()
        self.voice_registry = VoiceRegistry()
        self.voice_engine_factory = voice_engine_factory or (lambda: VoiceEngine(self.engine_factory()))
        from src.utils.miniprogram_wechat import WeChatClient, QRLogins
        self.wechat = WeChatClient()
        self.qr_logins = QRLogins(self, self.wechat)

    def throttle(self, key, maximum=30, period=60):
        now = time.monotonic()
        with self.lock:
            if len(self.limits) > 10000:
                self.limits = {k: v for k, v in self.limits.items() if v and now-v[-1] < 300}
            rows = [t for t in self.limits.get(key, []) if now-t < period]
            if len(rows) >= maximum:
                raise HTTPException(429, '操作过于频繁，请稍后重试。')
            self.limits[key] = rows + [now]

    def login(self, identifier, password, ip):
        self.throttle('login:'+ip, 12)
        ok, message, user = auth.login(identifier, password, device='mobile')
        if not ok:
            raise HTTPException(401, message)
        return self.issue_session(user)

    def issue_session(self, user):
        user = dict(user)
        user['service_scenic_id'] = sites.current_service_id()
        token = secrets.token_urlsafe(32)
        with self.lock:
            for session in self.sessions.values():
                if session['expires'] <= time.time():
                    self.discard_uploads(session)
            self.sessions = {k: s for k, s in self.sessions.items() if s['expires'] > time.time()}
            if len(self.sessions) >= 5000:
                raise HTTPException(503, '当前在线会话较多，请稍后重试。')
            self.sessions[self.key(token)] = dict(user=user, expires=time.time()+self.ttl,
                                                 credential=self.credential(user['username']), history=[], uploads={}, lock=threading.Lock())
        return dict(token=token, expires_in=self.ttl, user=dict(username=user['username'], role=user['role']))

    def wechat_login(self, code, ip, identifier='', password=''):
        from src.utils.miniprogram_wechat import account_for_identity
        self.throttle('wechat:'+ip, 12)
        identity = self.wechat.identity(code)
        return self.issue_session(account_for_identity(identity, identifier, password))

    @staticmethod
    def key(token):
        return hashlib.sha256(token.encode()).hexdigest()

    @staticmethod
    def credential(username):
        with auth._auth_lock:
            return hashlib.sha256(str(auth._load().get(username, {}).get('password', '')).encode()).hexdigest()

    @staticmethod
    def discard_uploads(session):
        # Consumed files belong to the existing chat log; only unused uploads
        # remain here, so logout/expiry can safely remove them.
        for upload in session['uploads'].values():
            Path(upload['path']).unlink(missing_ok=True)
        session['uploads'].clear()

    @contextmanager
    def authorized(self, token):
        with self.authorized_key(self.key(token)) as identity:
            yield identity

    @contextmanager
    def authorized_key(self, key):
        with self.lock:
            session = self.sessions.get(key)
        if not session or session['expires'] <= time.time():
            raise HTTPException(401, '登录状态已失效，请重新登录。')
        if session['credential'] != self.credential(session['user']['username']):
            raise HTTPException(401, '账号密码已变更，请重新登录。')
        if session['user']['service_scenic_id'] != sites.current_service_id():
            raise HTTPException(401, '服务景区已切换，请重新登录。')
        with sites.site_scope(session['user']['service_scenic_id']):
            try:
                account = auth.current_account(session['user'])
            except PermissionError as exc:
                raise HTTPException(401, str(exc)) from exc
            yield account, session

    def revoke_voice(self, key):
        with self.voice_registry.lock:
            entries = [(ticket, entry) for ticket, entry in self.voice_registry.entries.items()
                       if entry.get('mini_session_key') == key]
            for ticket, entry in entries:
                entry['mini_revoked'] = True
                self.voice_registry.revoke(json.dumps(dict(token=ticket)))

    def voice_ticket(self, access):
        from src.utils.personal_home import preferences
        with self.authorized(access) as (user, session):
            self.throttle('voice:'+user['id'], 6)
            if not session['lock'].acquire(blocking=False):
                raise HTTPException(409, '上一条提问正在处理中，请稍后拨打。')
            try:
                self.revoke_voice(self.key(access))
                settings = preferences(user)
                model = self.engine_factory().default_model
                ticket = json.loads(self.voice_registry.issue(user, settings['avatar'], settings['voice'],
                    settings['language'], model, settings['route'], session['history']))
                with self.voice_registry.lock:
                    self.voice_registry.entries[ticket['token']]['mini_session_key'] = self.key(access)
                return dict(**ticket, expires_in=45, input_rate=16000, output_rate=24000)
            finally:
                session['lock'].release()

    def owned_voice(self, access, ticket):
        with self.voice_registry.lock:
            entry = self.voice_registry.entries.get(ticket)
            if (not entry or entry.get('mini_session_key') != self.key(access) or entry.get('mini_revoked')):
                raise HTTPException(404, '通话记录不存在或不属于当前账号。')
            return entry

    def sync_voice(self, access, ticket):
        with self.authorized(access) as (_, session):
            entry = self.owned_voice(access, ticket)
            if not session['lock'].acquire(blocking=False):
                raise HTTPException(409, '当前对话正在处理中，请稍后同步。')
            try:
                from copy import deepcopy
                session['history'] = deepcopy(entry['history'][-32:])
                return dict(items=session['history'])
            finally:
                session['lock'].release()

    def bootstrap(self):
        from src.utils.scenic_flow import flow_model
        from src.utils.map_ratings import spot_ratings
        from src.utils.route_store import list_routes
        from src.utils.scenic_point_editor import initial_view
        with sites.site_scope():
            site, ratings = sites.editable_site(), spot_ratings()
            spots = []
            for row in site['spots']:
                images = row.get('images') or ([row['img']] if row.get('img') else [])
                spots.append(dict(id=row['id'], name=row['name'], desc=row.get('desc', ''),
                    images=[media_url(p) for p in images], geo=gcj02(row['geo']) if row.get('geo') else None,
                    px=row.get('px'), rating=ratings.get(row['name'])))
            mapped = [s['geo'] for s in spots if s['geo']]
            initial = initial_view(site)
            center = (dict(latitude=sum(p['latitude'] for p in mapped)/len(mapped), longitude=sum(p['longitude'] for p in mapped)/len(mapped))
                      if mapped else gcj02(initial['center']) if initial else None)
            keys = ('id', 'name', 'intro', 'address', 'opening', 'tickets', 'transport', 'contact', 'rules', 'welcome_title', 'welcome_text')
            public_site = {k: site.get(k, '') for k in keys}
            public_site.update(cover=media_url(site.get('cover')), guide_image=media_url(site.get('guide_image')), guide_size=site.get('guide_size', []))
            return dict(site=public_site, spots=spots, routes=list_routes(), center=center, flow_model=flow_model(site),
                        revision=sites.active_token(), features=dict(image=True, asr=True, tts=True, voice_call=True, live_avatar=False))

    def asset(self, path):
        with sites.site_scope():
            site = sites.editable_site()
            allowed = {site.get('cover'), site.get('guide_image')}
            for spot in site['spots']:
                allowed.update(spot.get('images') or [])
                allowed.add(spot.get('img'))
            root = (sites.ROOT / 'assets').resolve()
            target = (root / path).resolve()
            if path not in allowed or not target.is_relative_to(root) or target.suffix.lower() not in ('.jpg', '.jpeg', '.png', '.webp') or not target.is_file():
                raise HTTPException(404, '图片不存在。')
            return target

    def me(self, token):
        from src.utils import personal_home as home, chat_history
        with self.authorized(token) as (user, _):
            with auth._auth_lock:
                password_enabled = not auth._load()[user['username']].get('password_login_disabled', False)
            return dict(username=user['username'], nickname=user.get('nickname') or user['username'],
                password_login_enabled=password_enabled,
                role=user['role'], phone=home.mask_contact(user.get('phone')), email=home.mask_contact(user.get('email')),
                preferences=home.preferences(user), history_count=len(chat_history.records(user)),
                feedback_count=len(home.feedback_records(user)))

    def records(self, token, kind, page):
        from src.utils import personal_home as home, chat_history
        with self.authorized(token) as (user, _):
            rows = chat_history.records(user) if kind == 'history' else home.feedback_records(user)
            keys = ('id', 'timestamp', 'user_message', 'assistant_reply', 'spot', 'scenic_name') if kind == 'history' else ('id', 'timestamp', 'category', 'rating', 'comment', 'spot', 'scenic_name')
            return dict(items=[{k: r.get(k, '') for k in keys} for r in rows[(page-1)*10:page*10]], total=len(rows), page=page)

    def reviews(self, spot, page, token=''):
        user = ''
        if token:
            with self.authorized(token) as (account, _):
                user = account['username']
        with sites.site_scope():
            rows = store.get_public_feedback(spot)
            return dict(items=[public_review(r, user) for r in rows[(page-1)*10:page*10]], total=len(rows), page=page,
                        average=round(sum(r['rating'] for r in rows)/len(rows), 2) if rows else 0)

    def publish(self, token, rating, comment, spot, request, upload_id=''):
        from src.utils.review_moderation import submit_comment
        with self.authorized(token) as (user, session):
            if not upload_id:
                return submit_comment(user, rating, comment, spot, request=request, llm=self.engine_factory())
            with session['lock']:
                upload = session['uploads'].get(upload_id)
                if not upload or upload['expires'] <= time.time():
                    raise ValueError('评论图片已失效，请重新选择。')
                result = submit_comment(user, rating, comment, spot, request=request, llm=self.engine_factory(),
                                        image_path=upload['path'])
                if result.get('clear'):
                    Path(session['uploads'].pop(upload_id)['path']).unlink(missing_ok=True)
                return result

    def chat(self, token, message, upload_id=''):
        from src.utils import personal_home as home
        from src.utils.scenic_facts import get_scenic_facts_prompt
        from src.utils.route_store import list_routes
        with self.authorized(token) as (user, session):
            with self.voice_registry.lock:
                if any(entry.get('mini_session_key') == self.key(token) and not entry.get('mini_revoked')
                       and ((entry.get('session') and not entry['session'].closed)
                            or (not entry.get('session') and not entry.get('mini_ended')
                                and time.monotonic()-entry['created']<45))
                       for entry in self.voice_registry.entries.values()):
                    raise HTTPException(409, '请先结束语音通话，再发送文字或图片。')
            self.throttle('chat:'+user['id'], 12)
            if not session['lock'].acquire(blocking=False):
                raise HTTPException(409, '上一条提问仍在处理中。')
            try:
                settings = home.preferences(user)
                image = session['uploads'].get(upload_id) if upload_id else None
                if upload_id and (not image or image['expires'] < time.time()):
                    raise ValueError('图片已失效，请重新上传。')
                text = message.strip() or ('请介绍图片中的景点。' if image else '')
                if not text:
                    raise ValueError('请填写问题或选择图片。')
                prompt = ('你是景区数字导游。只依据景区资料回答，不虚构开放时间、道路、票务与未录入的信息。'
                          '未知内容请说明并建议以现场公告为准。回复简洁，最多400字。\n' +
                          home.LANGUAGE_PROMPTS.get(settings['language'], '') + '\n' + get_scenic_facts_prompt())
                route = next((r for r in list_routes() if r['id'] == settings['route']), None)
                if route:
                    prompt += '\n用户游览偏好：' + route['name'] + '；顺序：' + ' → '.join(s['spot'] for s in route['stops'])
                messages = session['history'][-12:] + [dict(role='user', content=text)]
                engine, start = self.engine_factory(), time.monotonic()
                if image:
                    reply, model = engine.test_vl(messages, [image['path']], system_prompt=prompt, max_tokens=600)
                else:
                    model = engine.default_model
                    reply = engine.test(messages, system_prompt=prompt, max_tokens=600)
                if not isinstance(reply, str) or not reply.strip():
                    raise RuntimeError('智能体暂未返回回答，请重试。')
                session['history'] = (messages + [dict(role='assistant', content=reply)])[-14:]
                key = store.log_chat(text, reply, model=model, voice=settings['voice'],
                    llm_ms=round((time.monotonic()-start)*1000), username=user['username'], user_id=user['id'],
                    scenic_name=sites.active_name(), images=[image['path']] if image else [])
                if upload_id:
                    session['uploads'].pop(upload_id, None)
                return dict(reply=reply, id=key, generated_by_ai=True)
            finally:
                session['lock'].release()


class LoginBody(BaseModel):
    identifier: str = Field(..., min_length=1, max_length=200)
    password: str = Field(..., min_length=1, max_length=200)


class RegisterBody(LoginBody):
    phone: str = Field(..., max_length=30)
    email: str = Field(..., max_length=200)


class WeChatBody(BaseModel):
    code: str = Field(..., min_length=1, max_length=256)
    identifier: str = Field('', max_length=200)
    password: str = Field('', max_length=200)


class QRPollBody(BaseModel):
    request_id: str = Field(..., min_length=24, max_length=24, pattern=r'^[A-Za-z0-9_-]+$')
    poll_token: str = Field(..., min_length=32, max_length=128)


class QRApprovalBody(BaseModel):
    approved: bool


class CommentBody(BaseModel):
    rating: Optional[Union[StrictInt, StrictFloat]] = None
    comment: str = Field('', max_length=500)
    spot: str = Field('', max_length=100)


class ReviewBody(CommentBody):
    upload_id: str = Field('', max_length=64)


class ChatBody(BaseModel):
    message: str = Field('', max_length=2000)
    upload_id: str = Field('', max_length=64)


class InteractionBody(BaseModel):
    vote: str = Field('', max_length=4)
    comment: str = Field('', max_length=500)


class PreferenceBody(BaseModel):
    avatar: str
    language: str
    voice: str
    route: str


class ProfileBody(BaseModel):
    nickname: str = Field(..., min_length=1, max_length=20)


class VoiceTicketBody(BaseModel):
    token: str = Field(..., min_length=20, max_length=128)


class PasswordBody(BaseModel):
    old_password: str = Field('', max_length=200)
    new_password: str = Field(..., min_length=4, max_length=200)


class MiniRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()
        async def handle(request):
            from fastapi.responses import JSONResponse
            try:
                response = await original(request)
                if '/assets/' not in request.url.path:
                    response.headers['Cache-Control'] = 'no-store'
                return response
            except PermissionError as exc:
                return JSONResponse({'detail': str(exc)}, status_code=403)
            except ValueError as exc:
                return JSONResponse({'detail': str(exc)}, status_code=400)
            except (RuntimeError, OSError):
                return JSONResponse({'detail': '服务暂不可用，请稍后重试或联系景区管理员。'}, status_code=503)
        return handle


def api_router(service):
    router = APIRouter(prefix=PREFIX, route_class=MiniRoute)

    def token(authorization: str = Header('')):
        return authorization[7:].strip() if authorization.startswith('Bearer ') else ''

    @router.get('/health')
    def health():
        return dict(status='ok', api_version=1)

    @router.get('/bootstrap')
    def bootstrap():
        return service.bootstrap()

    @router.get('/demo-visits')
    def demo_visits():
        from src.utils.miniprogram_demo_data import demo_visits as read_demo_visits
        with sites.site_scope():
            return read_demo_visits()

    @router.get('/assets/{path:path}')
    def asset(path: str):
        return FileResponse(service.asset(path), headers={'Cache-Control': 'public, max-age=300'})

    @router.post('/auth/login')
    def login(body: LoginBody, request: Request):
        return service.login(body.identifier, body.password, request.client.host if request.client else '')

    @router.post('/auth/register')
    def register(body: RegisterBody, request: Request):
        service.throttle('register:'+(request.client.host if request.client else ''), 5, 300)
        ok, message = auth.register(body.identifier, body.password, role='user', phone=body.phone, email=body.email)
        if not ok:
            raise HTTPException(400, message)
        return dict(message=message)

    @router.post('/auth/wechat')
    def wechat_login(body: WeChatBody, request: Request):
        return service.wechat_login(body.code, request.client.host if request.client else '',
                                    body.identifier, body.password)

    @router.post('/auth/qr/create')
    def qr_create(request: Request):
        from src.utils.miniprogram_wechat import device_label
        service.throttle('qr-create:'+(request.client.host if request.client else ''), 5, 300)
        return service.qr_logins.create(device_label(request.headers.get('user-agent', '')))

    @router.get('/auth/qr/{request_id}/image')
    def qr_image(request_id: str):
        with service.qr_logins.lock:
            image = service.qr_logins.get(request_id)['image']
        return Response(image, media_type='image/png' if image.startswith(b'\x89PNG') else 'image/jpeg')

    @router.get('/auth/qr/{request_id}/preview')
    def qr_preview(request_id: str, access: str = Depends(token)):
        with service.authorized(access):
            return service.qr_logins.preview(request_id)

    @router.post('/auth/qr/{request_id}/approve')
    def qr_approve(request_id: str, body: QRApprovalBody, access: str = Depends(token)):
        return service.qr_logins.approve(request_id, access, body.approved)

    @router.post('/auth/qr/poll')
    def qr_poll(body: QRPollBody, request: Request):
        service.throttle('qr-poll:'+(request.client.host if request.client else ''), 120)
        return service.qr_logins.poll(body.request_id, body.poll_token)

    @router.post('/auth/qr/cancel')
    def qr_cancel(body: QRPollBody):
        return service.qr_logins.cancel(body.request_id, body.poll_token)

    @router.post('/auth/logout')
    def logout(access: str = Depends(token)):
        service.revoke_voice(service.key(access))
        with service.lock:
            session = service.sessions.pop(service.key(access), None)
        if session:
            with session['lock']:
                service.discard_uploads(session)
        return dict(message='已退出登录。')

    @router.get('/me')
    def me(access: str = Depends(token)):
        return service.me(access)

    @router.put('/me')
    def edit_profile(body: ProfileBody, access: str = Depends(token)):
        from src.utils.personal_home import save_profile
        with service.authorized(access) as (user, _):
            save_profile(user, body.nickname)
        return service.me(access)

    @router.post('/auth/password')
    def password(body: PasswordBody, access: str = Depends(token)):
        with service.authorized(access) as (user, _):
            service.throttle('password:'+user['id'], 5)
            with auth._auth_lock:
                users = auth._load()
                if users[user['username']].get('password_login_disabled'):
                    users[user['username']].update(password=auth._hash(body.new_password), password_login_disabled=False)
                    auth._save(users)
                    ok, message = True, '密码设置成功'
                else:
                    ok, message = auth.change_password(user['username'], body.old_password, body.new_password)
            if not ok:
                raise ValueError(message)
            with service.lock:
                revoked = [key for key, session in service.sessions.items() if session['user']['id'] == user['id']]
                service.sessions = {key: value for key, value in service.sessions.items() if value['user']['id'] != user['id']}
            for key in revoked:
                service.revoke_voice(key)
            return dict(message=message+'，请重新登录。')

    @router.get('/me/records')
    def records(kind: str = Query('history', pattern='^(history|feedback)$'), page: int = Query(1, ge=1), access: str = Depends(token)):
        return service.records(access, kind, page)

    @router.get('/preferences')
    def preferences(access: str = Depends(token)):
        from src.utils import personal_home as home
        with service.authorized(access) as (user, _):
            options = []
            for avatar in home.avatar_names():
                options.append(dict(avatar=avatar, languages=[dict(label=label, value=lang,
                    voices=[dict(label=a, value=b) for a, b in home.voice_choices(avatar, lang)])
                    for label, lang in home.language_choices(avatar)]))
            return dict(settings=home.preferences(user), options=options)

    @router.put('/preferences')
    def save_preferences(body: PreferenceBody, access: str = Depends(token)):
        from src.utils.personal_home import save_preferences
        with service.authorized(access) as (user, _):
            return save_preferences(user, body.avatar, body.language, body.voice, body.route)

    @router.get('/reviews')
    def reviews(spot: str = '', page: int = Query(1, ge=1), access: str = Depends(token)):
        return service.reviews(spot, page, access)

    @router.post('/reviews')
    def publish(body: ReviewBody, request: Request, access: str = Depends(token)):
        return service.publish(access, body.rating, body.comment, body.spot, request, body.upload_id)

    @router.get('/reviews/{key}/image')
    def review_image(key: str):
        from src.utils.review_moderation import review_image_path
        with sites.site_scope():
            row = store.get_feedback_detail(key)
            if not row or not row.get('has_image'):
                raise HTTPException(404, '图片不存在。')
            target = review_image_path(key)
            if not target.is_file():
                raise HTTPException(404, '图片不存在。')
            return FileResponse(target, media_type='image/jpeg', headers={'Cache-Control': 'no-store'})

    @router.post('/reviews/{key}/interaction')
    def interact(key: str, body: InteractionBody, access: str = Depends(token)):
        with service.authorized(access) as (user, _):
            service.throttle('interact:'+user['id'])
            row = (store.vote_feedback(key, user['username'], body.vote) if body.vote else
                   store.reply_feedback(key, user['username'], body.comment))
            return public_review(row, user['username'])

    @router.post('/feedback')
    def feedback(body: CommentBody, access: str = Depends(token)):
        with service.authorized(access) as (user, _):
            service.throttle('feedback:'+user['id'], 6)
            key = store.save_feedback('', normalize_rating(body.rating), body.comment, username=user['username'],
                user_id=user['id'], scenic_name=sites.active_name())
            return dict(id=key, message='感谢您的产品建议！')

    @router.post('/chat')
    def chat(body: ChatBody, access: str = Depends(token)):
        return service.chat(access, body.message, body.upload_id)

    @router.delete('/chat')
    def clear_chat(access: str = Depends(token)):
        with service.authorized(access) as (_, session):
            service.revoke_voice(service.key(access))
            with session['lock']:
                session['history'] = []
        return dict(message='已开启新对话。')

    @router.get('/chat')
    def current_chat(access: str = Depends(token)):
        with service.authorized(access) as (_, session):
            return dict(items=[dict(role=m['role'], content=m['content']) for m in session['history']])

    @router.post('/uploads/image')
    async def upload_image(file: UploadFile = File(...), access: str = Depends(token)):
        import io
        with service.authorized(access) as (user, session):
            service.throttle('upload:'+user['id'], 10)
            raw = await file.read(8*1024*1024+1)
            if len(raw) > 8*1024*1024:
                raise HTTPException(413, '图片请控制在8MB以内。')
            try:
                with Image.open(io.BytesIO(raw)) as original:
                    if original.format not in ('JPEG', 'PNG', 'WEBP') or original.width*original.height > 20000000:
                        raise ValueError()
                    image = ImageOps.exif_transpose(original).convert('RGB')
                    image.thumbnail((1800, 1800))
            except (OSError, ValueError, Image.DecompressionBombError) as exc:
                raise HTTPException(400, '请上传有效的JPG、PNG或WEBP图片，不超过2000万像素。') from exc
            folder = Path(store.DATA_DIR) / 'uploads' / 'miniprogram' / user['id']
            folder.mkdir(parents=True, exist_ok=True)
            key = secrets.token_hex(16)
            path = folder / (key + '.jpg')
            image.save(path, 'JPEG', quality=88)
            for old_key, old in list(session['uploads'].items()):
                if old['expires'] < time.time():
                    Path(old['path']).unlink(missing_ok=True)
                    session['uploads'].pop(old_key, None)
            if len(session['uploads']) >= 20:
                path.unlink(missing_ok=True)
                raise HTTPException(429, '尚未使用的图片较多，请先完成问答或重新登录。')
            session['uploads'][key] = dict(path=str(path.resolve()), expires=time.time()+3600)
            return dict(upload_id=key)

    @router.post('/asr')
    async def asr(file: UploadFile = File(...), access: str = Depends(token)):
        from starlette.concurrency import run_in_threadpool
        from src.utils.asr_engine import transcribe
        with service.authorized(access) as (user, _):
            service.throttle('asr:'+user['id'], 6)
            data = await file.read(3*1024*1024+1)
            if len(data) > 3*1024*1024 or not data:
                raise HTTPException(413, '录音为空或过大，请控制在60秒以内。')
            with tempfile.TemporaryDirectory(prefix='mini-asr-') as directory:
                path = Path(directory)/'voice.mp3'
                path.write_bytes(data)
                text = await run_in_threadpool(transcribe, str(path))
            if not text:
                raise HTTPException(503, '未识别到语音，请检查录音或语音服务配置。')
            return dict(text=text)

    @router.post('/speech')
    def speech(body: ChatBody, access: str = Depends(token)):
        from src.utils.personal_home import preferences
        from src.utils.text2speech import TTSTalker
        with service.authorized(access) as (user, _):
            service.throttle('tts:'+user['id'], 6)
            if not body.message.strip() or len(body.message) > 800:
                raise HTTPException(400, '朗读文字请控制在1～800字。')
            folder = Path(tempfile.mkdtemp(prefix='mini-tts-'))
            path = folder/'speech.wav'
            def cleanup():
                import shutil
                shutil.rmtree(folder, ignore_errors=True)
            try:
                TTSTalker().test(body.message, voice=preferences(user)['voice'], output_file=str(path))
            except Exception:
                cleanup()
                raise HTTPException(503, '语音合成暂不可用，请稍后重试。') from None
            return FileResponse(path, media_type='audio/wav', background=BackgroundTask(cleanup))

    @router.post('/voice/calls')
    def start_voice(access: str = Depends(token)):
        return service.voice_ticket(access)

    @router.post('/voice/sync')
    def sync_voice(body: VoiceTicketBody, access: str = Depends(token)):
        return service.sync_voice(access, body.token)

    @router.post('/voice/end')
    async def end_voice(body: VoiceTicketBody, access: str = Depends(token)):
        with service.authorized(access):
            entry = service.owned_voice(access, body.token)
            with service.voice_registry.lock:
                entry['mini_ended'] = True
                service.voice_registry.revoke(json.dumps(dict(token=body.token)))
        session = entry.get('session')
        if session and not session.finished.is_set():
            try:
                if asyncio.get_running_loop() is session.loop:
                    await asyncio.wait_for(session.finished.wait(), timeout=5)
                else:
                    stopped=asyncio.run_coroutine_threadsafe(session.finished.wait(),session.loop)
                    await asyncio.wait_for(asyncio.wrap_future(stopped),timeout=5)
            except asyncio.TimeoutError:
                return dict(closed=False)
        return dict(closed=True)

    @router.websocket('/voice/ws')
    async def voice_socket(websocket: WebSocket):
        from src.utils.voice_call import VoiceSession
        await websocket.accept()
        try:
            payload = await asyncio.wait_for(websocket.receive_json(), timeout=10)
            if not isinstance(payload, dict):
                raise ValueError('invalid authentication')
            ticket = payload.get('token', '')
            if not isinstance(ticket, str) or len(ticket) > 128:
                raise ValueError('invalid ticket')
            with service.voice_registry.lock:
                entry = service.voice_registry.entries.get(ticket)
                key = entry.get('mini_session_key') if entry else None
                if not key or entry.get('mini_revoked'):
                    raise ValueError('invalid ticket')
                with service.authorized_key(key):
                    entry = service.voice_registry.claim(ticket)
        except (HTTPException, ValueError, PermissionError, asyncio.TimeoutError, WebSocketDisconnect):
            try:
                await websocket.send_json(dict(type='error', text='通话授权已失效，请重新登录或拨打。'))
                await websocket.close(code=4401)
            except (RuntimeError, WebSocketDisconnect):
                pass
            return

        class BoundSocket:
            async def receive(self):
                message = await websocket.receive()
                if message['type'] == 'websocket.receive':
                    try:
                        if entry.get('mini_revoked'):
                            raise ValueError('通话已结束。')
                        with service.authorized_key(key):
                            pass
                    except HTTPException:
                        raise ValueError('登录或景区状态已变化，请重新登录后拨打。') from None
                return message

            async def send_json(self, data):
                await websocket.send_json(data)

            async def close(self, **kwargs):
                await websocket.close(**kwargs)

        session = VoiceSession(BoundSocket(), entry, service.voice_engine_factory())
        entry['session'] = session
        try:
            await session.run()
        except Exception:
            # SDK internals and credentials never enter the client error message.
            try:
                await session.send('error', text='语音服务暂时不可用，请结束后重试。')
            except (RuntimeError, WebSocketDisconnect):
                pass
        finally:
            session.finished.set()

    return router


def install_miniprogram_routes(blocks, engine_factory):
    """Opt-in deployment: same process, same JSON locks as the website."""
    android_enabled = os.getenv('GUIDE_ANDROID_ENABLED') == '1'
    if not android_enabled and os.getenv('GUIDE_MINIPROGRAM_ENABLED') != '1':
        return
    original = blocks.launch
    service = MiniService(engine_factory)

    @wraps(original)
    def launch(*args, **kwargs):
        options = dict(kwargs.pop('app_kwargs', None) or {})
        previous = options.get('lifespan')
        @asynccontextmanager
        async def lifespan(app):
            app.include_router(api_router(service))
            if android_enabled:
                from src.utils.android_api import mobile_router
                app.include_router(mobile_router(service))
            if previous:
                async with previous(app):
                    yield
            else:
                yield
        options['lifespan'] = lifespan
        return original(*args, app_kwargs=options, **kwargs)
    blocks.launch = launch
    blocks.miniprogram_service = service
