"""独立通话会话、一次性凭证、流式识别/播放；不依赖主界面的全局对话 ID。"""
from src.utils.scenic_sites import active_name
import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
from functools import wraps
import json
import logging
import os
import re
import secrets
import threading
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from src.utils import user_auth, data_store, avatar_voices
from src.utils import personal_home as settings
from src.utils.followup_questions import split_reply
from src.utils.recommendation import (apply_chat_route_choice, build_visit_preference_prompt,
                                     detect_routes, resolve_route_hits, build_route_prompt)
from src.utils.scenic_facts import get_scenic_facts_prompt, SCENIC_TAIL_GUARD, get_scenic_tail_guard
from src.utils import scenic_sites
from src.utils.user_profile import record_question, build_profile_prompt

_LOG = logging.getLogger(__name__)


def recognition_failure(result):
    """只向浏览器返回可操作的说明，不转发 SDK 原始报文或凭证。"""
    code = re.sub(r'[^A-Za-z0-9_.-]', '', str(getattr(result, 'code', '') or 'Unknown'))[:80]
    reason = (code + ' ' + str(getattr(result, 'message', '') or '')).lower()
    if 'arrearage' in reason or 'good standing' in reason:
        text = '语音识别服务因阿里云账号欠费或计费状态异常被拒绝（Arrearage）。请管理员检查 API Key 所属账号的费用状态，恢复后重新拨打。'
    elif any(value in reason for value in ('invalidapikey', 'invalid_api_key', 'unauthorized', 'authentication')):
        text = '语音识别服务鉴权失败，请管理员检查 API Key 是否有效。'
    elif any(value in reason for value in ('throttl', 'rate limit', 'quota', 'too many')):
        text = '语音识别服务的调用额度或并发达到限制，请管理员检查配额后重试。'
    elif any(value in reason for value in ('no_valid_audio', 'no valid audio', 'decode audio', 'unsupported_format')):
        text = '语音识别服务未收到有效音频，请检查麦克风输入后重新拨打。'
    else:
        text = '语音识别连接中断，请结束通话后重新拨打。'
    return dict(type='asr_error', code=code, text=text,
                request_id=re.sub(r'[^A-Za-z0-9_-]', '', str(getattr(result, 'request_id', '') or ''))[:80])


class VoiceRegistry:
    def __init__(self):
        self.entries = {}
        self.lock = threading.RLock()

    def issue(self, user, avatar, voice, language, model, route, history):
        account = user_auth.current_account(user)
        avatar = avatar or settings.LIVE
        _, actual_voice = avatar_voices.selection(avatar, voice)
        if not voice or actual_voice != voice or settings.voice_language(voice) != language:
            raise ValueError('请先选择有效的讲解语言和音色，再开始通话。')
        now = time.monotonic()
        with self.lock:
            for key, entry in list(self.entries.items()):
                session = entry.get('session')
                if ((not session and now - entry['created'] > 45)
                        or (session and session.closed and now - entry['touched'] > 600)
                        or now - entry['touched'] > 1800):
                    if entry.get('session'):
                        entry['session'].request_close()
                    del self.entries[key]
            if len(self.entries) >= 256:
                raise ValueError('通话请求较多，请稍后重试。')
            token = secrets.token_urlsafe(32)
            self.entries[token] = dict(user=account, avatar=avatar, voice=voice, language=language,
                                       model=model, route=route, history=deepcopy(history or []), scenic_id=scenic_sites.active_id(),
                                       created=now, touched=now, claimed=False, session=None)
        return json.dumps({'token': token, 'avatar': avatar, 'language': language}, ensure_ascii=False)

    def claim(self, token):
        with self.lock:
            if not isinstance(token, str):
                raise PermissionError('通话凭证格式错误。')
            entry = self.entries.get(token)
            if not entry or entry['claimed'] or time.monotonic() - entry['created'] > 45:
                raise PermissionError('通话凭证已失效，请重新点击电话按钮。')
            user_auth.current_account(entry['user'])
            active = sum(bool(e.get('session') and not e['session'].closed) for e in self.entries.values())
            if active >= 8:
                raise ValueError('当前通话较多，请稍后重试。')
            entry['claimed'] = True
            entry['touched'] = time.monotonic()
            return entry

    def snapshot(self, user, ticket):
        account = user_auth.current_account(user)
        token = json.loads(ticket or '{}').get('token', '')
        with self.lock:
            entry = self.entries.get(token)
            if not entry or (entry['user']['id'], entry['user']['username']) != (account['id'], account['username']):
                raise PermissionError('通话记录不属于当前账号。')
            return deepcopy(entry['history']), entry['route']

    def revoke(self, ticket):
        try:
            token = json.loads(ticket or '{}').get('token', '')
        except (TypeError, ValueError):
            return
        with self.lock:
            entry = self.entries.get(token)
            if entry:
                entry['claimed'] = True
                if entry.get('session'):
                    entry['session'].request_close()


class StreamingRecognizer:
    def __init__(self, loop, events):
        self.loop, self.events, self.recognizer = loop, events, None
        self.stopping = threading.Event()
        self.failed = threading.Event()

    def _put(self, event):
        event['source'] = self
        def put():
            if self.stopping.is_set():
                return
            if self.events.full():
                if event['type'] == 'recognition' and not event.get('final'):
                    return
                self.events.get_nowait()
            self.events.put_nowait(event)
        try:
            self.loop.call_soon_threadsafe(put)
        except RuntimeError:
            pass

    def _failure(self, result=None):
        if self.stopping.is_set() or self.failed.is_set():
            return
        self.failed.set()
        self._put(recognition_failure(result))

    def start(self):
        import dashscope
        from dashscope.audio.asr import Recognition, RecognitionCallback
        key = os.environ.get('DASHSCOPE_API_KEY')
        if not key:
            raise ValueError('语音服务尚未配置，请联系管理员。')
        dashscope.api_key = key
        owner = self
        class Callback(RecognitionCallback):
            def on_event(self, result):
                if owner.stopping.is_set() or owner.failed.is_set():
                    return
                sentences = result.get_sentence()
                for sentence in sentences if isinstance(sentences, list) else [sentences]:
                    if sentence and sentence.get('text'):
                        owner._put({'type': 'recognition', 'text': sentence['text'],
                                    'final': result.is_sentence_end(sentence),
                                    'key': str(sentence.get('begin_time', ''))})
            def on_error(self, result):
                owner._failure(result)
            def on_complete(self):
                owner._failure()
            def on_close(self):
                owner._failure()
        self.recognizer = Recognition(model='paraformer-realtime-v2', callback=Callback(),
                                      format='pcm', sample_rate=16000,
                                      semantic_punctuation_enabled=False, max_sentence_silence=800,
                                      heartbeat=True)
        self.recognizer.start()

    def feed(self, pcm):
        if self.recognizer and not self.failed.is_set() and not self.stopping.is_set():
            from dashscope.common.error import InvalidParameter
            try:
                self.recognizer.send_audio_frame(pcm)
            except InvalidParameter:
                # SDK 先置为已停止，再回调具体错误；让回调先报告 Arrearage 等原因。
                self.loop.call_later(.1, self._failure)

    def stop(self):
        self.stopping.set()
        recognizer, self.recognizer = self.recognizer, None
        if recognizer:
            from dashscope.common.error import InvalidParameter
            try:
                recognizer.stop()
            except InvalidParameter as exc:
                if 'has stopped' not in str(exc):
                    raise
            finally:
                # DashScope 1.26.4 在 on_error 后 stop() 提前抛出，遗留 23 秒定时器。
                timer = getattr(recognizer, '_silence_timer', None)
                if timer:
                    timer.cancel()


class VoiceEngine:
    def __init__(self, llm):
        self.llm = llm

    def recognizer(self, loop, events):
        return StreamingRecognizer(loop, events)

    def answer(self, entry, question, cancelled):
        account = user_auth.current_account(entry['user'])
        if entry.get('scenic_id', scenic_sites.LEGACY_ID) != scenic_sites.current_service_id():
            raise RuntimeError('服务景区已切换，请刷新页面后重新开始通话。')
        profile = record_question(account['username'], question)
        entry['route'] = apply_chat_route_choice(question, entry['route'])
        prompt = (f'你是{scenic_sites.active_name()}的语音导游。请自然地回答游客最近的问题，通常用2至4句话，'
                  '150字以内，适合直接朗读。不要输出Markdown、JSON或推荐问题标记。')
        prompt += get_scenic_facts_prompt() + '\n' + build_profile_prompt(profile)
        prompt += '\n' + build_visit_preference_prompt(entry['route'])
        hits = resolve_route_hits(detect_routes(question), entry['route'])
        if hits:
            prompt += '\n' + build_route_prompt(hits)
        prompt += '\n' + get_scenic_tail_guard() + '\n' + settings.LANGUAGE_PROMPTS[entry['language']]
        messages = [{'role': 'system', 'content': prompt}]
        history = entry['history']
        if history and history[-1].get('role') == 'user' and history[-1].get('content') == question:
            history = history[:-1]
        for message in history[-16:]:
            if message.get('kind') == 'recommendations':
                continue
            if message.get('role') in ('user', 'assistant'):
                content = message.get('content', '')
                if message.get('interrupted'):
                    content = '（上一轮回答被游客打断，未必已听完）' + content
                messages.append({'role': message['role'], 'content': content})
        messages.append({'role': 'user', 'content': question})
        yield from self.llm.stream(messages, model=entry['model'], cancelled=cancelled)

    async def speech(self, text, voice):
        for attempt in range(3):
            emitted = False
            try:
                async for chunk in self._speech_once(text, voice):
                    emitted = True
                    yield chunk
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                status = getattr(exc, 'status', None)
                if emitted or attempt == 2 or status in (400, 401, 403, 404):
                    raise RuntimeError('当前音色的语音服务暂时不可用，请结束通话后重试。') from None
                await asyncio.sleep(1.5 * (attempt + 1))

    async def _speech_once(self, text, voice):
        """沿用所选 Edge 音色，持续解码 MP3 为 PCM，不等待完整 WAV 文件。"""
        from src.utils.edge_tts_compat import configure_edge_tts
        import imageio_ffmpeg
        edge = configure_edge_tts()
        import subprocess
        process = subprocess.Popen([
            imageio_ffmpeg.get_ffmpeg_exe(), '-hide_banner', '-loglevel', 'error',
            '-probesize', '2048', '-analyzeduration', '0', '-f', 'mp3', '-i', 'pipe:0',
            '-f', 's16le', '-ar', '24000', '-ac', '1', 'pipe:1'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        def write_pcm(data):
            view = memoryview(data)
            while view:
                count = process.stdin.write(view)
                if not count:
                    raise BrokenPipeError('音频解码进程已结束。')
                view = view[count:]
        async def write_audio():
            try:
                communicate = edge.Communicate(text, voice, connect_timeout=10, receive_timeout=20)
                async for chunk in communicate.stream():
                    if chunk['type'] == 'audio':
                        await asyncio.to_thread(write_pcm, chunk['data'])
            finally:
                await asyncio.to_thread(process.stdin.close)
        writer = asyncio.create_task(write_audio())
        try:
            total = 0
            while True:
                chunk = await asyncio.to_thread(process.stdout.read, 4096)
                if not chunk:
                    break
                total += len(chunk)
                yield chunk
            await writer
            if await asyncio.to_thread(process.wait) != 0 or not total:
                raise RuntimeError('当前音色未能生成可播放语音，请结束通话后重试。')
        finally:
            writer.cancel()
            if process.poll() is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
            await asyncio.gather(writer, return_exceptions=True)
            await asyncio.to_thread(process.wait)
            process.stdout.close()
            process.stdin.close()


class VoiceSession:
    def __init__(self, websocket, entry, engine):
        self.ws, self.entry, self.engine = websocket, entry, engine
        self.loop = asyncio.get_running_loop()
        self.events = asyncio.Queue(maxsize=512)
        self.send_lock = asyncio.Lock()
        self.recognizer = None
        self.task = None
        self.cancelled = threading.Event()
        self.turn = 0
        self.muted = False
        self.closed = False
        self.socket_closed = False
        self.input_bytes = 0
        self.seen = set()
        self.flow = asyncio.Event()
        self.flow.set()
        self.call_id = secrets.token_hex(8)
        self.finished = asyncio.Event()
        self.shutdown = asyncio.Event()

    async def send(self, kind, **values):
        async with self.send_lock:
            if not self.closed and not self.socket_closed:
                await self.ws.send_json(dict(type=kind, **values))

    def request_close(self):
        self.cancelled.set()
        if self.closed:
            return
        try:
            def shutdown():
                self.shutdown.set()
                asyncio.create_task(self.close_socket())
            self.loop.call_soon_threadsafe(shutdown)
        except RuntimeError:
            pass

    async def close_socket(self):
        async with self.send_lock:
            if self.socket_closed:
                return
            self.socket_closed = True
            try:
                await self.ws.close(code=1000)
            except (RuntimeError, WebSocketDisconnect, OSError):
                pass

    async def stop_recognizer(self):
        old, self.recognizer = self.recognizer, None
        if old:
            try:
                await asyncio.to_thread(old.stop)
            except Exception as exc:
                _LOG.warning('ASR cleanup failed: %s', type(exc).__name__)

    async def set_microphone(self, enabled):
        self.muted = not enabled
        if not enabled and self.recognizer:
            await self.stop_recognizer()
        elif enabled and not self.recognizer:
            self.seen.clear()
            self.recognizer = self.engine.recognizer(self.loop, self.events)
            await asyncio.to_thread(self.recognizer.start)

    async def interrupt(self):
        self.cancelled.set()
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        await self.send('interrupted', turn=self.turn)

    async def respond(self, question, turn):
        site_id = self.entry.get('scenic_id', scenic_sites.LEGACY_ID)
        if site_id != scenic_sites.current_service_id():
            await self.send('error', text='服务景区已切换，请刷新页面后重新开始通话。')
            return
        with scenic_sites.site_scope(site_id):
            await self._respond(question, turn)

    async def _respond(self, question, turn):
        cancelled = self.cancelled
        text_queue = asyncio.Queue(maxsize=64)
        speech_queue = asyncio.Queue(maxsize=24)
        full = []
        started = time.monotonic()
        timings = {'llm_ms': 0, 'tts_ms': 0}
        log_id = ''
        interrupted = False
        failed = False
        def produce():
            try:
                for text in self.engine.answer(self.entry, question, cancelled):
                    if cancelled.is_set():
                        break
                    asyncio.run_coroutine_threadsafe(text_queue.put(('text', text)), self.loop).result(timeout=15)
            except Exception as exc:
                if not cancelled.is_set():
                    asyncio.run_coroutine_threadsafe(text_queue.put(('error', str(exc))), self.loop).result(timeout=5)
            finally:
                timings['llm_ms'] = int((time.monotonic() - started) * 1000)
                if not cancelled.is_set():
                    asyncio.run_coroutine_threadsafe(text_queue.put(('done', '')), self.loop).result(timeout=5)
        producer = asyncio.create_task(asyncio.to_thread(produce))
        async def speak():
            while True:
                sentence = await speech_queue.get()
                if sentence is None:
                    return
                await self.send('status', text='正在回答')
                await self.send('audio_start', turn=turn)
                speech_started = time.monotonic()
                try:
                    async for pcm in self.engine.speech(sentence, self.entry['voice']):
                        if cancelled.is_set():
                            return
                        await asyncio.wait_for(self.flow.wait(), timeout=25)
                        import base64
                        await self.send('audio', turn=turn, data=base64.b64encode(pcm).decode('ascii'), rate=24000)
                finally:
                    timings['tts_ms'] += int((time.monotonic() - speech_started) * 1000)
        speaker = asyncio.create_task(speak())
        self.entry['history'].append({'role': 'user', 'content': question})
        try:
            await self.send('user', text=question, turn=turn)
            await self.send('status', text='正在思考')
            buffer = ''
            while True:
                item = asyncio.create_task(text_queue.get())
                done, _ = await asyncio.wait([item, speaker], return_when=asyncio.FIRST_COMPLETED)
                if speaker in done:
                    item.cancel()
                    await asyncio.gather(item, return_exceptions=True)
                    await speaker
                    break
                kind, text = item.result()
                if kind == 'error':
                    raise RuntimeError('AI 服务暂时无法回复，请稍后重试。')
                if kind == 'done':
                    break
                # 即使模型意外返回旧的推荐元数据，也不送入字幕和语音。
                if '<' in text:
                    text = text.split('<')[0]
                    if text:
                        full.append(text)
                        buffer += text
                    break
                full.append(text)
                buffer += text
                await self.send('assistant', text=''.join(full), turn=turn)
                if buffer.endswith(('。', '！', '？', '；', '\n')) or (len(buffer) >= 45 and buffer.endswith(('，', '、'))):
                    await speech_queue.put(buffer)
                    buffer = ''
            if buffer.strip():
                await speech_queue.put(buffer)
            await speech_queue.put(None)
            await speaker
        except asyncio.CancelledError:
            interrupted = True
            raise
        except Exception as exc:
            failed = True
            await self.send('error', text=str(exc) if isinstance(exc, RuntimeError) else '语音服务暂时不可用，请结束通话后重试。')
        finally:
            cancelled.set()
            producer.cancel()
            speaker.cancel()
            await asyncio.gather(producer, speaker, return_exceptions=True)
            answer = ''.join(full).strip()
            if answer:
                _, followup = split_reply(answer, question, self.entry['history'])
                self.entry['history'].append(dict(role='assistant', content=answer,
                                                   followup_questions=followup, interrupted=interrupted))
            log_id = data_store.log_chat(question, answer, model=self.entry['model'], voice=self.entry['voice'],
                                          status='partial' if interrupted or (answer and failed) else ('ok' if answer else 'error'),
                                          username=self.entry['user']['username'], user_id=self.entry['user']['id'],
                                          scenic_name=active_name(), **timings)
            data_store.update_chat_log(log_id, channel='voice_call', call_id=self.call_id,
                                      turn_id=turn, interrupted=interrupted,
                                      voice_elapsed_ms=int((time.monotonic() - started) * 1000))
            self.entry['touched'] = time.monotonic()
            await self.send('turn_done', turn=turn)

    async def receive(self):
        while not self.closed:
            message = await asyncio.wait_for(self.ws.receive(), timeout=45)
            if message['type'] == 'websocket.disconnect':
                return
            if message.get('bytes') is not None:
                pcm = message['bytes']
                if len(pcm) > 32000 or len(pcm) % 2:
                    raise ValueError('音频数据格式错误。')
                if self.recognizer and not self.muted:
                    self.input_bytes += len(pcm)
                    self.recognizer.feed(pcm)
                continue
            raw = message.get('text') or '{}'
            if len(raw) > 4096:
                raise ValueError('通话消息过长。')
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError('通话消息格式错误。')
            kind = payload.get('type')
            if kind == 'end':
                return
            if kind == 'ping':
                user_auth.current_account(self.entry['user'])
                await self.send('pong')
            elif kind == 'mute':
                await self.set_microphone(not bool(payload.get('muted')))
                await self.send('microphone', muted=self.muted)
            elif kind == 'interrupt':
                await self.interrupt()
            elif kind == 'playback':
                if float(payload.get('queued', 0)) >= 8:
                    self.flow.clear()
                else:
                    self.flow.set()

    async def recognize(self):
        while not self.closed:
            event = await self.events.get()
            if event.get('source') is not None and event['source'] is not self.recognizer:
                continue
            if event['type'] == 'asr_error':
                _LOG.warning('ASR rejected call: code=%s request_id=%s input_bytes=%d',
                             event.get('code', 'Unknown'), event.get('request_id', ''), self.input_bytes)
                await self.send('error', text=event.get('text') or '语音识别连接中断，请结束后重新拨打。',
                                code=event.get('code', 'Unknown'))
                return
            if self.muted:
                continue
            text = event['text'].strip()[:1000]
            if not text:
                continue
            if not event['final']:
                await self.send('hearing', text=text)
                continue
            key = (event['key'], text)
            if key in self.seen:
                continue
            self.seen.add(key)
            await self.interrupt()
            self.turn += 1
            self.cancelled = threading.Event()
            self.task = asyncio.create_task(self.respond(text, self.turn))

    async def run(self):
        listener = receiver = closer = None
        try:
            await self.set_microphone(True)
            await self.send('ready', call_id=self.call_id)
            await self.send('status', text='正在聆听')
            listener = asyncio.create_task(self.recognize())
            receiver = asyncio.create_task(asyncio.wait_for(self.receive(), timeout=1200))
            closer = asyncio.create_task(self.shutdown.wait())
            done, _ = await asyncio.wait([listener, receiver, closer], return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                await task
        except (WebSocketDisconnect, RuntimeError, ValueError, TimeoutError, asyncio.TimeoutError) as exc:
            try:
                await self.send('error', text=str(exc) if isinstance(exc, ValueError) else '通话连接已断开，请结束后重新拨打。')
            except Exception:
                pass
        finally:
            self.closed = True
            for task in (listener, receiver, closer):
                if task:
                    task.cancel()
            await asyncio.gather(*(task for task in (listener, receiver, closer) if task), return_exceptions=True)
            await self.interrupt_safely()
            await self.stop_recognizer()
            await self.close_socket()
            self.finished.set()

    async def interrupt_safely(self):
        self.cancelled.set()
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)


def voice_router(registry, engine_factory):
    router = APIRouter()
    @router.websocket('/guide-voice/ws')
    async def voice_socket(websocket: WebSocket):
        origin = urlsplit(websocket.headers.get('origin', ''))
        if origin.netloc.lower() != websocket.headers.get('host', '').lower() or origin.scheme not in ('http', 'https'):
            await websocket.close(code=4403)
            return
        await websocket.accept()
        try:
            auth = await asyncio.wait_for(websocket.receive_json(), timeout=10)
            if not isinstance(auth, dict):
                raise ValueError('通话授权格式错误。')
            entry = registry.claim(auth.get('token', ''))
        except (PermissionError, ValueError, asyncio.TimeoutError):
            await websocket.send_json({'type': 'error', 'text': '通话授权已失效，请重新拨打。'})
            await websocket.close(code=4401)
            return
        session = VoiceSession(websocket, entry, engine_factory())
        entry['session'] = session
        await session.run()
    return router


def install_voice_routes(blocks, registry, engine_factory):
    """Gradio.launch 会重建 ASGI app，故在其正式 lifespan 中安装路由。"""
    original = blocks.launch
    @wraps(original)
    def launch(*args, **kwargs):
        options = dict(kwargs.pop('app_kwargs', None) or {})
        previous = options.get('lifespan')
        @asynccontextmanager
        async def lifespan(app):
            app.include_router(voice_router(registry, lambda: blocks.voice_engine_factory()))
            if previous:
                async with previous(app):
                    yield
            else:
                yield
        options['lifespan'] = lifespan
        return original(*args, app_kwargs=options, **kwargs)
    blocks.launch = launch
    blocks.voice_registry = registry
    blocks.voice_engine_factory = engine_factory
