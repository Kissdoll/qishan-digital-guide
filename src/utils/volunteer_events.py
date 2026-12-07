"""志愿活动通知：只推送变化信号，业务数据仍经 Gradio 会话鉴权后读取。"""
import asyncio
import secrets
import threading
from contextlib import asynccontextmanager
from functools import wraps
from urllib.parse import urlsplit

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from src.utils import user_auth as auth, scenic_sites


class ActivityHub:
    def __init__(self, roles=('staff', 'volunteer'), event_filter=None):
        self.lock = threading.RLock()
        self.tickets = {}
        self.listeners = {}
        self.roles = roles
        self.event_filter = event_filter

    def issue(self, user):
        account = auth.current_account(user, self.roles)
        token = secrets.token_urlsafe(32)
        with self.lock:
            self.tickets[token] = dict(user, role=account['role'], service_scenic_id=scenic_sites.active_id())
        return token

    def revoke(self, token):
        with self.lock:
            self.tickets.pop(token, None)
            listeners = list(self.listeners.get(token, ()))
        for loop, queue in listeners:
            self._offer(loop, queue, {'type': 'revoked'})

    def account(self, token):
        if not isinstance(token, str):
            raise PermissionError('无效的活动同步授权。')
        with self.lock:
            user = self.tickets.get(token)
        if not user:
            raise PermissionError('活动同步授权已失效，请重新进入专区。')
        account = auth.current_account(user, self.roles)
        return user, account

    def subscribe(self, token):
        self.account(token)
        listener = (asyncio.get_running_loop(), asyncio.Queue(maxsize=1))
        with self.lock:
            self.listeners.setdefault(token, []).append(listener)
        return listener

    def unsubscribe(self, token, listener):
        with self.lock:
            values = self.listeners.get(token, [])
            if listener in values:
                values.remove(listener)
            if not values:
                self.listeners.pop(token, None)

    @staticmethod
    def _offer(loop, queue, event):
        def put():
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(event)
        if not loop.is_closed():
            try:
                loop.call_soon_threadsafe(put)
            except RuntimeError:
                # 页面断开的瞬间事件循环可能已关闭，不影响已成功落盘的业务操作。
                pass

    def publish(self, kind, participants=()):
        area = scenic_sites.active_id()
        with self.lock:
            subscriptions = [(token, list(rows)) for token, rows in self.listeners.items()]
        for token, listeners in subscriptions:
            try:
                user, account = self.account(token)
            except PermissionError:
                self.revoke(token)
                continue
            if user['service_scenic_id'] != area:
                continue
            relevant = (kind in ('check_in', 'check_out') and account['role'] == 'staff') or account['id'] in participants
            if self.event_filter is not None:
                relevant = self.event_filter(kind)
            if relevant:
                for loop, queue in listeners:
                    self._offer(loop, queue, {'type': 'activity', 'kind': kind})


HUB = ActivityHub()


def activity_router(hub, path='/guide-volunteer/events'):
    router = APIRouter()

    @router.websocket(path)
    async def activity_socket(websocket: WebSocket):
        origin = urlsplit(websocket.headers.get('origin', ''))
        if origin.netloc.lower() != websocket.headers.get('host', '').lower() or origin.scheme not in ('http', 'https'):
            await websocket.close(code=4403)
            return
        await websocket.accept()
        listener = None
        token = ''
        tasks = []
        try:
            payload = await asyncio.wait_for(websocket.receive_json(), timeout=10)
            token = payload.get('token', '') if isinstance(payload, dict) else ''
            listener = hub.subscribe(token)
            await websocket.send_json({'type': 'ready'})
            # receive 只用于检测断线；更新只来自业务写入后的队列通知。
            disconnected = asyncio.create_task(websocket.receive())
            tasks.append(disconnected)
            while True:
                activity = asyncio.create_task(listener[1].get())
                tasks.append(activity)
                done, _ = await asyncio.wait((activity, disconnected), return_when=asyncio.FIRST_COMPLETED)
                if disconnected in done:
                    break
                event = activity.result()
                tasks.remove(activity)
                if event['type'] == 'revoked':
                    break
                hub.account(token)
                await websocket.send_json(event)
        except (PermissionError, ValueError, asyncio.TimeoutError, WebSocketDisconnect):
            pass
        finally:
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            if listener:
                hub.unsubscribe(token, listener)
            try:
                await websocket.close(code=4401)
            except RuntimeError:
                pass
    return router


def install_activity_routes(blocks, hub=HUB, path='/guide-volunteer/events'):
    original = blocks.launch

    @wraps(original)
    def launch(*args, **kwargs):
        options = dict(kwargs.pop('app_kwargs', None) or {})
        previous = options.get('lifespan')

        @asynccontextmanager
        async def lifespan(app):
            app.include_router(activity_router(hub, path))
            if previous:
                async with previous(app):
                    yield
            else:
                yield
        options['lifespan'] = lifespan
        return original(*args, app_kwargs=options, **kwargs)
    blocks.launch = launch
