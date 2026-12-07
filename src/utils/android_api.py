"""Android role workflows using the same authoritative services and permission table."""
import copy
import hashlib
import json
import time
import tempfile
import shutil
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field

from src.utils import user_auth as auth, data_store as store, scenic_sites as sites
from src.utils.miniprogram_api import MiniRoute, LoginBody


class Command(BaseModel):
    action: str = Field('', max_length=40)
    id: str = Field('', max_length=200)
    revision: str = Field('', max_length=100)
    values: dict[str, Any] = Field(default_factory=dict)


class Message(BaseModel):
    content: str = Field('', max_length=2000)
    uploads: list[str] = Field(default_factory=list, max_length=4)


class RouteLocation(BaseModel):
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    accuracy: float = Field(0, ge=0, le=100000)


class RouteStart(BaseModel):
    route: str = Field(..., min_length=1, max_length=100)
    current: str = Field(..., min_length=1, max_length=100)
    location: Optional[RouteLocation] = None


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def paginate(rows, page, size=10):
    return dict(items=rows[(page-1)*size:page*size], total=len(rows), page=page)


def mobile_router(service, video_renderer=None):
    from src.utils import work_feedback as work, volunteer_service as volunteer
    from src.utils import review_management as reviews, scenic_admin, route_store, avatar_manager, avatar_voices
    from src.utils import admin_records, personal_home, live2d_avatars, user_profile, operations_ai

    router = APIRouter(prefix='/mini-api/mobile', route_class=MiniRoute)

    def access(authorization: str = Header('')):
        return authorization[7:].strip() if authorization.startswith('Bearer ') else ''

    def native(user):
        if user.get('client_device') != 'android':
            raise PermissionError('请在 Android 客户端重新登录后使用工作台。')
        return user

    @router.post('/auth/login')
    def login(body: LoginBody, request: Request):
        service.throttle('login:' + (request.client.host if request.client else ''), 12)
        ok, message, user = auth.login(body.identifier, body.password, device='android')
        if not ok:
            raise HTTPException(401, message)
        return service.issue_session(user)

    from src.utils.miniprogram_api import QRPollBody

    @router.post('/auth/qr/poll')
    def poll(payload: QRPollBody, request: Request):
        service.throttle('qr-poll:' + (request.client.host if request.client else ''), 120)
        result = service.qr_logins.poll(payload.request_id, payload.poll_token)
        if result.get('token'):
            with service.authorized(result['token']) as (user, session):
                if user['role'] == 'developer':
                    raise PermissionError('开发人员账号仅支持电脑端登录。')
                session['user']['client_device'] = 'android'
        return result

    @router.get('/capabilities')
    def capabilities(token: str = Depends(access)):
        with service.authorized(token) as (user, _):
            native(user)
            return dict(id=user['id'], role=user['role'], label=auth.role_label(user['role']),
                        sections={key: auth.can_open(user['role'], key) for key in ('work', 'volunteer', 'ops', 'console')})

    @router.post('/route-plan')
    def route_plan(body: RouteStart, request: Request):
        from src.utils.visit_planner import plan_data
        service.throttle('route-plan:' + (request.client.host if request.client else ''), 40)
        with sites.site_scope():
            location = body.location.model_dump() if body.location is not None else None
            return plan_data(body.route, body.current, location)

    @router.get('/account/avatar')
    def profile_image(token: str = Depends(access)):
        with service.authorized(token) as (user, _):
            native(user)
            return dict(image=personal_home.avatar_data(user))

    @router.post('/account/avatar')
    def save_profile_image(body: Command, token: str = Depends(access)):
        with service.authorized(token) as (user, session):
            native(user)
            with session['lock']:
                if body.action == 'reset':
                    personal_home.save_profile(user, user.get('nickname') or user['username'], reset_avatar=True)
                elif body.action == 'save':
                    key = body.values.get('upload', '')
                    entry = session['uploads'].get(key)
                    if not entry or entry['expires'] <= time.time():
                        raise ValueError('照片已失效，请重新上传。')
                    personal_home.save_profile(user, user.get('nickname') or user['username'], image_path=entry['path'])
                    Path(session['uploads'].pop(key)['path']).unlink(missing_ok=True)
                else:
                    raise ValueError('请选择上传头像或恢复默认头像。')
            return dict(message='头像已保存。')

    @router.get('/work')
    def tickets(status: str = '全部', category: str = '全部', start: str = '', end: str = '',
                page: int = Query(1, ge=1), token: str = Depends(access)):
        with service.authorized(token) as (user, _):
            native(user)
            rows = work.filter_tickets(work.list_tickets(user), status=status, category=category,
                                       period='自定义时间' if start or end else '全部时间', start=start, end=end)
            result = paginate(rows, page)
            result.update(contacts=[dict(label=label, id=value) for label, value in work.contact_choices(user)],
                          categories=work.CATEGORIES)
            return result

    @router.get('/work/{ticket_id}')
    def ticket(ticket_id: str, token: str = Depends(access)):
        with service.authorized(token) as (user, _):
            native(user)
            record = copy.deepcopy(work.get_ticket(user, ticket_id))
            record['can_process'] = work.can_process(user, record)
            return record

    @router.post('/work')
    def create_work(body: Command, token: str = Depends(access)):
        with service.authorized(token) as (user, _):
            native(user)
            service.throttle('work:' + user['id'], 12)
            values = body.values
            key = work.create_ticket(user, values.get('title'), values.get('category'), values.get('content'), values.get('recipient_id') or None)
            return dict(id=key, message='工作反馈已提交。')

    @router.post('/work/{ticket_id}')
    def update_work(ticket_id: str, body: Command, token: str = Depends(access)):
        with service.authorized(token) as (user, _):
            native(user)
            service.throttle('work:' + user['id'], 30)
            if body.action == 'message':
                work.send_message(user, ticket_id, body.values.get('content'))
            elif body.action == 'status':
                work.change_status(user, ticket_id, body.values.get('status'))
            else:
                raise ValueError('请选择有效的反馈操作。')
            return dict(message='已保存。')

    @router.get('/volunteer')
    def attendance(page: int = Query(1, ge=1), token: str = Depends(access)):
        with service.authorized(token) as (user, _):
            native(user)
            auth.require_section(user, 'volunteer')
            rows = volunteer.attendance_records(user) if user['role'] == 'staff' else volunteer.own_sessions(user)
            result = paginate(rows, page)
            result.update(role=user['role'], account_id=user['id'], now=time.time(), contacts=volunteer.contacts(user),
                          duty=volunteer.on_duty(user) if user['role'] == 'staff' else [],
                          active=next((row for row in rows if row.get('ended_at') is None and row.get('user_id') == user['id']), None))
            return result

    @router.post('/volunteer')
    def mark_attendance(body: Command, token: str = Depends(access)):
        with service.authorized(token) as (user, _):
            native(user)
            service.throttle('attendance:' + user['id'], 12)
            if body.action == 'in':
                return volunteer.check_in(user, body.values)
            if body.action == 'out':
                return volunteer.check_out(user)
            raise ValueError('请选择签到或签退。')

    @router.get('/dispatch/{contact}')
    def conversation(contact: str, page: int = Query(1, ge=1), token: str = Depends(access)):
        from src.utils import volunteer_media
        with service.authorized(token) as (user, _):
            native(user)
            rows = list(reversed(volunteer.conversation(user, contact)))
            result = paginate(rows, page)
            result['items'] = [dict(row, images=[volunteer_media.data_uri(image) for image in row.get('images', [])]) for row in result['items']]
            return result

    @router.post('/dispatch/{contact}')
    def send_dispatch(contact: str, body: Message, token: str = Depends(access)):
        with service.authorized(token) as (user, session):
            native(user)
            service.throttle('dispatch:' + user['id'], 30)
            with session['lock']:
                paths = []
                for key in body.uploads:
                    entry = session['uploads'].get(key)
                    if not entry or entry['expires'] <= time.time():
                        raise ValueError('附图已失效，请重新选择。')
                    paths.append(entry['path'])
                volunteer.send_message(user, contact, body.content, paths)
                for key in body.uploads:
                    Path(session['uploads'].pop(key)['path']).unlink(missing_ok=True)
            return dict(message='消息已发送。')

    @router.get('/operations')
    def report(report: str = '用户对话分析', preset: str = '近30天', start: str = '', end: str = '',
               username: str = '', token: str = Depends(access)):
        with service.authorized(token) as (user, _):
            native(user)
            auth.require_section(user, 'ops')
            selection = dict(preset=preset, start=start, end=end)
            snapshot = operations_ai.report_snapshot(report, selection, selection, selection, username)
            return dict(snapshot=snapshot, reports=operations_ai.REPORTS,
                        profiles=user_profile.list_profiles([row['username'] for row in auth.list_users()]))

    @router.post('/operations/analyze')
    def analyze(body: Command, token: str = Depends(access)):
        with service.authorized(token) as (user, session):
            native(user)
            auth.require_section(user, 'ops')
            service.throttle('ops-ai:' + user['id'], 8)
            with session['lock']:
                if body.action == 'start':
                    values = body.values
                    selection = values.get('selection')
                    conversation = operations_ai.new_conversation(user, values.get('report'), selection, selection, selection, values.get('username'))
                    conversation = operations_ai.initial_analysis(user, conversation, service.engine_factory())
                elif body.action == 'follow':
                    conversation = operations_ai.follow_up(user, session.get('operations'), body.values.get('question'), service.engine_factory())
                else:
                    raise ValueError('请选择有效的分析操作。')
                session['operations'] = conversation
                return dict(items=conversation['messages'])

    @router.get('/avatars/image')
    def avatar_image(name: str):
        path = avatar_manager.get_avatar_path(name)
        if not path:
            raise HTTPException(404, '形象不存在。')
        return FileResponse(path, headers={'Cache-Control': 'public, max-age=300'})

    @router.post('/avatar/video')
    def avatar_video(body: Message, token: str = Depends(access)):
        with service.authorized(token) as (user, session):
            native(user)
            service.throttle('avatar-video:' + user['id'], 4, 300)
            settings = personal_home.preferences(user)
            if live2d_avatars.is_live2d(settings['avatar']):
                raise ValueError('当前为实时形象，请使用语音朗读。')
            # Render only a reply from this authenticated conversation.
            text = body.content.strip()
            if not text or len(text) > 800 or not any(message.get('role') == 'assistant' and message.get('content') == text for message in session['history']):
                raise ValueError('请选择当前对话中的导游回答生成视频。')
            folder = Path(tempfile.mkdtemp(prefix='android-avatar-'))
            try:
                if video_renderer is not None:
                    output = video_renderer(user, text, folder)
                else:
                    import app_sadtalker as guide
                    source = avatar_manager.get_avatar_path(settings['avatar'])
                    if not source or guide.SADTALKER_INSTANCE is None:
                        raise RuntimeError('照片数字人模型尚未就绪。')
                    from src.utils.text2speech import TTSTalker
                    with guide._RENDER_LOCK:
                        audio = folder / 'answer.wav'
                        portrait = folder / 'portrait.jpg'
                        shutil.copy2(source, portrait)
                        TTSTalker().test(text, voice=settings['voice'], output_file=str(audio))
                        result = guide.SADTALKER_INSTANCE.test(source_image=str(portrait), driven_audio=str(audio),
                            preprocess=guide.PRESET['preprocess'], still_mode=guide.PRESET['still_mode'],
                            use_enhancer=guide.PRESET['enhancer'], batch_size=guide.PRESET['batch_size'], size=guide.PRESET['size'],
                            pose_style=guide.PRESET['pose_style'], exp_scale=guide.PRESET['exp_scale'], result_dir=str(folder / 'results'))
                        output = folder / 'guide.mp4'
                        shutil.copy2(result, output)
                with service.authorized(token):
                    pass
                if not Path(output).is_file():
                    raise RuntimeError('数字人视频生成失败。')
                return FileResponse(output, media_type='video/mp4', background=BackgroundTask(shutil.rmtree, folder, ignore_errors=True),
                                    headers={'Cache-Control': 'no-store'})
            except Exception:
                shutil.rmtree(folder, ignore_errors=True)
                raise

    @router.get('/console/chat/{record_id}/images/{index}')
    def chat_image(record_id: str, index: int, token: str = Depends(access)):
        with service.authorized(token) as (user, _):
            native(user)
            record = admin_records.get_record(user, 'chat', record_id)
            images = record.get('images') or []
            if not 0 <= index < len(images):
                raise HTTPException(404, '图片不存在。')
            path = Path(images[index]).resolve()
            if not path.is_file() or path.suffix.lower() not in ('.jpg', '.jpeg', '.png', '.webp'):
                raise HTTPException(404, '图片不可用。')
            return FileResponse(path, headers={'Cache-Control': 'no-store'})

    @router.get('/console/reviews/{record_id}/image')
    def review_image(record_id: str, token: str = Depends(access)):
        from src.utils.review_moderation import review_image_path
        with service.authorized(token) as (user, _):
            native(user)
            row = reviews.get_review(user, record_id)
            if not row or not row.get('has_image'):
                raise HTTPException(404, '图片不存在。')
            target = review_image_path(record_id)
            if not target.is_file():
                raise HTTPException(404, '图片不存在。')
            return FileResponse(target, media_type='image/jpeg', headers={'Cache-Control': 'no-store'})

    @router.get('/console/{kind}')
    def console(kind: str, keyword: str = '', status: str = '全部', start: str = '', end: str = '',
                page: int = Query(1, ge=1), token: str = Depends(access)):
        with service.authorized(token) as (user, _):
            native(user)
            auth.require_section(user, 'console')
            if kind == 'users':
                with auth._auth_lock:
                    rows = [dict(row, revision=digest(auth._load()[row['username']])) for row in auth.list_users()]
                rows = [dict(row, id=row['username'], title=row['username'], summary=auth.role_label(row['role']) + ' · ' + row['status']) for row in rows]
            elif kind == 'spots':
                rows = [dict(id=row['name'], title=row['name'], summary=row.get('desc', ''), revision=digest(row), record=row)
                        for row in sites.editable_site()['spots']]
            elif kind == 'routes':
                rows = [dict(id=row['id'], title=row['name'], summary=str(row['hours']) + '小时 · ' + row['target'], revision=str(row['version']), record=row)
                        for row in route_store.list_routes()]
            elif kind == 'reviews':
                rows = [dict(id=row['id'], title=row.get('username', '') + ' · ' + str(row['rating']) + '分',
                             summary=row['comment'], revision=row['revision'], record=row)
                        for row in reviews.list_reviews(user, status=status, keyword=keyword)]
            elif kind in ('chat', 'feedback'):
                records = list(reversed(admin_records._records(kind)))
                if start or end:
                    from src.utils.time_dimension import resolve_selection, iso_day
                    selection = resolve_selection(dict(preset='自定义', start=start, end=end))
                    records = [row for row in records if selection['start'] <= iso_day(row.get('timestamp') or row.get('date')) <= selection['end']]
                rows = [dict(id=row['id'], title=row.get('username', '') + ' · ' + row.get('timestamp', ''),
                             summary=row.get('user_message') if kind == 'chat' else row.get('comment', ''),
                             revision=admin_records.revision(row), record={k: v for k, v in row.items() if k != 'images'},
                             image_count=len(row.get('images') or []))
                        for row in records]
            elif kind == 'avatars':
                rows = [dict(id=name, title=name, summary=avatar_voices.config(name)['gender'],
                             live=live2d_avatars.is_live2d(name), revision=digest(avatar_voices.config(name)),
                             record=avatar_voices.config(name)) for name in personal_home.avatar_names()]
            elif kind == 'voices':
                rows = [dict(id=key, title=value['label'], summary=key + ' · ' + value['gender'], record=value, revision=digest(value))
                        for key, value in avatar_voices.read()['voices'].items()]
            else:
                raise ValueError('请选择有效的管理板块。')
            if keyword and kind != 'reviews':
                rows = [row for row in rows if keyword.casefold() in (row['title'] + str(row.get('summary', ''))).casefold()]
            result = paginate(rows, page)
            result.update(roles=[dict(value=key, label=auth.role_label(key)) for key in auth.ROLES],
                          voices=[dict(value=key, **value) for key, value in avatar_voices.read()['voices'].items()])
            if kind == 'routes':
                from src.utils.scenic_map_data import load_attractions
                result['route_spots'] = [row['name'] for row in load_attractions()]
            return result

    def checked_user(user, body):
        with auth._auth_lock:
            row = auth._load().get(body.id)
            if row is None or digest(row) != body.revision:
                raise ValueError('账号已更新，请刷新后重试。')
            if body.id == user['username'] and body.action in ('delete', 'ban', 'role'):
                raise ValueError('请使用其他管理员账号处理当前账号。')
            return row

    def ensure_revision(kind, body):
        if not body.id:
            return
        if kind == 'spots':
            row = next((row for row in sites.editable_site()['spots'] if row['name'] == body.id), None)
        elif kind == 'voices':
            row = avatar_voices.read()['voices'].get(body.id)
        elif kind == 'avatars':
            row = avatar_voices.config(body.id)
        else:
            return
        if row is None or digest(row) != body.revision:
            raise ValueError('资料已更新，请刷新后重试。')

    @router.post('/console/{kind}')
    def mutate(kind: str, body: Command, token: str = Depends(access)):
        with service.authorized(token) as (user, session):
            native(user)
            auth.require_section(user, 'console')
            service.throttle('console:' + user['id'], 60)
            values = body.values
            # Locks are shared with desktop writes. Expected revisions reject stale edits.
            if kind == 'users':
                with auth._auth_lock:
                    if body.action == 'create':
                        ok, message = auth.add_user_by_admin(values.get('username'), values.get('password'), values.get('phone'), values.get('email'), values.get('role', 'user'))
                    elif body.action == 'cleanup':
                        days = int(values.get('days', 40))
                        if not 1 <= days <= 3650:
                            raise ValueError('清理天数须在 1 到 3650 之间。')
                        count, _ = auth.cleanup_inactive(days)
                        return dict(message='已清理 ' + str(count) + ' 个长期未登录的普通游客账号。')
                    else:
                        checked_user(user, body)
                        if body.action == 'ban':
                            ok, message = auth.ban_user(body.id)
                        elif body.action == 'unban':
                            ok, message = auth.unban_user(body.id)
                        elif body.action == 'role':
                            ok, message = auth.set_user_role(body.id, values.get('role'))
                        elif body.action == 'delete':
                            ok, message = auth.delete_user(body.id), '账号已删除。'
                        else:
                            raise ValueError('请选择有效的账号操作。')
                    if not ok:
                        raise ValueError(message)
                    return dict(message=message)
            if kind == 'routes':
                version = int(body.revision) if body.revision else None
                if body.action == 'save':
                    route_store.save_route(user, body.id, values, version)
                elif body.action == 'delete':
                    route_store.delete_route(user, body.id, version)
                else:
                    raise ValueError('请选择保存或删除。')
            elif kind == 'reviews':
                if body.action == 'save':
                    arguments = dict(rating=values.get('rating'), comment=values.get('comment'), kind=values.get('kind', '景区评价'), spot=values.get('spot', ''))
                    if body.id:
                        reviews.edit_review(user, body.id, body.revision, **arguments)
                    else:
                        reviews.create_review(user, **arguments)
                else:
                    reviews.act_review(user, body.id, body.action, body.revision)
            elif kind in ('chat', 'feedback'):
                if body.action == 'save':
                    admin_records.edit_record(user, kind, body.id, body.revision, **values)
                elif body.action == 'delete':
                    admin_records.delete_record(user, kind, body.id, body.revision)
                else:
                    raise ValueError('请选择保存或删除。')
            elif kind == 'spots':
                with sites._lock, scenic_admin._lock:
                    ensure_revision(kind, body)
                    keys = values.get('uploads', [])
                    if not isinstance(keys, list) or len(keys) > 4:
                        raise ValueError('每次最多上传四张图片。')
                    paths = []
                    with session['lock']:
                        for key in keys:
                            upload = session['uploads'].get(key)
                            if not upload or upload['expires'] <= time.time():
                                raise ValueError('图片已过期，请重新上传。')
                            paths.append(upload['path'])
                        if body.action == 'save':
                            scenic_admin.save_spot(user, body.id, values.get('description'), image_paths=paths)
                        elif body.action == 'create':
                            scenic_admin.add_spot(user, values.get('name'), values.get('description'), paths)
                        elif body.action == 'delete':
                            scenic_admin.delete_added_spot(user, body.id)
                        elif body.action == 'delete_image':
                            scenic_admin.delete_spot_image(user, body.id, int(values.get('index', -1)))
                        else:
                            raise ValueError('请选择有效的景点操作。')
                        for key in keys:
                            Path(session['uploads'].pop(key)['path']).unlink(missing_ok=True)
            elif kind == 'voices':
                with avatar_voices.LOCK:
                    ensure_revision(kind, body)
                    if body.action != 'save':
                        raise ValueError('请选择音色保存操作。')
                    avatar_voices.save_voice(user, body.id, values.get('voice_id'), values.get('label'), values.get('gender'), language=values.get('language'))
            elif kind == 'avatars':
                with session['lock'], avatar_voices.LOCK:
                    if body.action == 'create':
                        entry = session['uploads'].get(values.get('upload'))
                        name = str(values.get('name', '')).strip()
                        if not entry or entry['expires'] < time.time():
                            raise ValueError('请先上传形象照片。')
                        if not name or len(name) > 30 or any(c in name for c in '/\\<>') or name in personal_home.avatar_names():
                            raise ValueError('形象名称无效或已存在。')
                        if not avatar_manager.add_avatar(name, entry['path']):
                            raise ValueError('形象上传失败。')
                        Path(session['uploads'].pop(values['upload'])['path']).unlink(missing_ok=True)
                    else:
                        ensure_revision(kind, body)
                        if body.action == 'config':
                            avatar_voices.save_language_config(user, body.id, values.get('gender'), values.get('language'), values.get('voices'), values.get('default'))
                        elif body.action == 'rename':
                            name = str(values.get('name', '')).strip()
                            if not name or name in personal_home.avatar_names() or any(c in name for c in '/\\<>'):
                                raise ValueError('形象名称无效或已存在。')
                            if not avatar_manager.rename_avatar(body.id, name):
                                raise ValueError('形象重命名失败。')
                        elif body.action == 'delete':
                            if live2d_avatars.is_live2d(body.id) or not avatar_manager.delete_avatar(body.id):
                                raise ValueError('该形象无法删除。')
                        else:
                            raise ValueError('请选择有效的形象操作。')
            else:
                raise ValueError('请选择有效的管理板块。')
            return dict(message='已保存。')

    return router
