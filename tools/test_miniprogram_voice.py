"""Real native call HTTP/WebSocket protocol, fake ASR/LLM/PCM, isolated records."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from src.utils import user_auth as auth, data_store as store, user_profile, avatar_voices
from src.utils.miniprogram_api import MiniService, api_router


class Recognizer:
    def __init__(self, loop, events):
        self.events=events;self.stopped=False;self.count=0
    def start(self):pass
    def stop(self):self.stopped=True
    def feed(self, data):
        self.count+=1
        self.events.put_nowait(dict(type='recognition',text='请介绍山门',final=True,key=str(self.count)))


class Engine:
    def __init__(self):self.recognizers=[]
    def recognizer(self, loop, events):
        instance=Recognizer(loop,events);self.recognizers.append(instance);return instance
    def answer(self,entry,question,cancelled):
        yield '山门采用仿宋建筑风格。'
    async def speech(self,text,voice):
        yield b'\x01\x00'*2400


class MiniVoiceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        for module,name,value in [(auth,'AUTH_FILE',str(Path(self.temp.name)/'users.json')),
                (store,'DATA_DIR',self.temp.name),(user_profile,'DATA_DIR',self.temp.name),
                (avatar_voices,'FILE',Path(self.temp.name)/'voices.json')]:
            mocked=patch.object(module,name,value);mocked.start();self.addCleanup(mocked.stop)
        self.engine=Engine()
        self.service=MiniService(lambda:SimpleNamespace(default_model='test-qwen'),voice_engine_factory=lambda:self.engine)
        app=FastAPI();app.include_router(api_router(self.service));self.client=TestClient(app)
        self.addCleanup(self.client.close)
        self.tokens=[]
        for index in range(2):
            name='mini_voice_'+str(index)
            auth.register(name,'test1234',phone=str(13800000300+index),email=name+'@example.com')
            self.tokens.append(self.service.login(name,'test1234','test-'+str(index))['token'])

    def post(self,path,data=None,index=0):
        return self.client.post('/mini-api'+path,json=data or {},headers={'Authorization':'Bearer '+self.tokens[index]})

    def ticket(self):
        response=self.post('/voice/calls');self.assertEqual(response.status_code,200)
        return response.json()['token']

    def ready(self,ws,ticket):
        ws.send_json({'type':'authenticate','token':ticket})
        self.assertEqual(ws.receive_json()['type'],'ready')
        self.assertEqual(ws.receive_json()['type'],'status')

    def turn(self,ws):
        ws.send_bytes(b'\x00\x00'*2048);events=[]
        for _ in range(20):
            event=ws.receive_json();events.append(event)
            if event['type']=='turn_done':break
        self.assertTrue(any(event['type']=='audio' and event['rate']==24000 for event in events))
        return events

    def test_streamed_answer_sync_and_explicit_hangup_cleanup(self):
        ticket=self.ticket()
        with self.client.websocket_connect('/mini-api/voice/ws') as ws:
            self.ready(ws,ticket);self.turn(ws)
            sync=self.post('/voice/sync',{'token':ticket})
            self.assertEqual(sync.status_code,200)
            self.assertEqual([row['role'] for row in sync.json()['items']],['user','assistant'])
            end=self.post('/voice/end',{'token':ticket})
            self.assertEqual(end.status_code,200);self.assertTrue(end.json()['closed'])
        self.assertTrue(self.engine.recognizers[0].stopped)
        self.assertEqual(len(store._load_json('chat_logs.json')),1)

    def test_owner_bound_and_one_use_ticket(self):
        ticket=self.ticket()
        self.assertEqual(self.post('/voice/sync',{'token':ticket},index=1).status_code,404)
        self.assertEqual(self.post('/voice/end',{'token':ticket},index=1).status_code,404)
        with self.client.websocket_connect('/mini-api/voice/ws') as ws:
            self.ready(ws,ticket)
            with self.client.websocket_connect('/mini-api/voice/ws') as replay:
                replay.send_json({'token':ticket});self.assertEqual(replay.receive_json()['type'],'error')
            ws.send_json({'type':'end'})

    def test_logout_revokes_pending_call_and_private_sync(self):
        ticket=self.ticket();self.post('/auth/logout')
        with self.client.websocket_connect('/mini-api/voice/ws') as ws:
            ws.send_json({'token':ticket});self.assertEqual(ws.receive_json()['type'],'error')
        self.assertEqual(self.post('/voice/sync',{'token':ticket}).status_code,401)

    def test_pending_call_blocks_text_and_clear_revokes_ticket(self):
        ticket=self.ticket()
        self.assertEqual(self.post('/chat',{'message':'另一条问题'}).status_code,409)
        response=self.client.delete('/mini-api/chat',headers={'Authorization':'Bearer '+self.tokens[0]})
        self.assertEqual(response.status_code,200)
        with self.client.websocket_connect('/mini-api/voice/ws') as ws:
            ws.send_json({'token':ticket});self.assertEqual(ws.receive_json()['type'],'error')

    def test_new_ticket_replaces_old_pending_ticket(self):
        old=self.ticket();new=self.ticket()
        with self.client.websocket_connect('/mini-api/voice/ws') as ws:
            ws.send_json({'token':old});self.assertEqual(ws.receive_json()['type'],'error')
        with self.client.websocket_connect('/mini-api/voice/ws') as ws:
            self.ready(ws,new)
            self.assertTrue(self.post('/voice/end', {'token': new}).json()['closed'])

    def test_cancelled_connection_releases_text_chat_immediately(self):
        ticket=self.ticket()
        self.assertEqual(self.post('/voice/end',{'token':ticket}).status_code,200)
        self.service.engine_factory=lambda:SimpleNamespace(default_model='test-qwen',test=lambda *args,**kwargs:'可以继续文字提问。')
        self.assertEqual(self.post('/chat',{'message':'继续提问'}).status_code,200)
        with self.client.websocket_connect('/mini-api/voice/ws') as ws:
            ws.send_json({'token':ticket});self.assertEqual(ws.receive_json()['type'],'error')


if __name__=='__main__':unittest.main()
