"""Run in the sadtalker environment; --serve starts an isolated UI fixture on 7863."""
import sys, tempfile, unittest, re, json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from src.utils import user_auth as auth, data_store as store, recommendation as rec, route_store, scenic_sites

# 角色 → 桌面上两个后台顶层页签该不该出现。**独立于 src 写在这里**：从
# user_auth.ROLES 反推的话，把某个角色的 ops 从 False 改成 True 这类错误会跟着
# 一起变，用例永远是绿的。
WANTED_TABS = {
    'developer': {'运营数据': True,  '后台管理': True},   # 全部板块
    'admin':     {'运营数据': False, '后台管理': True},   # 前台四板块 + 后台管理
    'staff':     {'运营数据': True,  '后台管理': False},  # 前台四板块 + 运营数据
    'volunteer': {'运营数据': False, '后台管理': False},   # 前台四板块 + 志愿者专区
    'user':      {'运营数据': False, '后台管理': False},  # 前台四板块
}

class RequirementsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import app_sadtalker as app
        from src.utils import user_profile, avatar_voices, scenic_admin
        cls.app=app
        cls.temp=tempfile.TemporaryDirectory(prefix='visitor-test-')
        cls.addClassCleanup(cls.temp.cleanup)
        import json
        heat_file = Path(cls.temp.name) / 'spot_visits.json'
        heat_file.write_text(json.dumps([
            {'date': '2026-10-13', 'spot': '山门', 'hour': 8, 'visits': 12},
            {'date': '2026-10-14', 'spot': '山门', 'hour': 9, 'visits': 20},
        ], ensure_ascii=False), encoding='utf-8')
        replacements=[(auth,'AUTH_FILE',str(Path(cls.temp.name)/'users.json')),
                      (route_store, 'FILE', Path(cls.temp.name)/'tour_routes.json'),
                      (scenic_sites, 'FILE', Path(cls.temp.name)/'scenic_sites.json'),
                      (store,'DATA_DIR',cls.temp.name), (user_profile,'DATA_DIR',cls.temp.name),
                      (avatar_voices,'FILE',Path(cls.temp.name)/'voices.json'),
                      (scenic_admin,'HEAT_FILE',heat_file),
                      (app,'SadTalker',lambda *a,**kw:None),
                      (app,'TTSTalker',lambda:SimpleNamespace(test=lambda *a,**kw:str(Path(cls.temp.name)/'voice.wav'))),
                      (app,'_prune_uploads',lambda:None),
                      (app,'LLMTalker',lambda:SimpleNamespace(models={'qwen-turbo':'test'},default_model='qwen-turbo'))]
        for module,name,value in replacements:
            mock=patch.object(module,name,value); mock.start(); cls.addClassCleanup(mock.stop)
        cls.demo=app.sadtalker_demo()
        cls.addClassCleanup(cls.demo.close)
        auth.register('fixture','test1234',phone='13800000991',email='fixture@example.com')

    def event(self,name):
        return next(e for e in self.demo.fns.values() if e.fn is not None and e.fn.__name__==name)

    def test_voice_call_mint_sync_and_logout_revoke(self):
        import json
        from src.utils import personal_home
        user = auth.login('fixture', 'test1234')[2]
        prefs = personal_home.default_preferences()
        history = [{'role': 'user', 'content': '介绍山门'}]
        start = self.event('_start_voice_call')
        ticket = start.fn(user, prefs['avatar'], prefs['voice'], prefs['language'],
                          'qwen-turbo', prefs['route'], history, '')
        token = json.loads(ticket)['token']
        entry = self.demo.voice_registry.entries[token]
        entry['history'].append({'role': 'assistant', 'content': '山门采用仿宋风格。'})
        result = self.event('_sync_voice_call').fn(user, ticket, [])
        self.assertEqual(len(result), 3)
        self.assertEqual(result[1][-1]['content'], '山门采用仿宋风格。')
        self.assertEqual(history, [{'role': 'user', 'content': '介绍山门'}])
        self.assertEqual(self.event('_reset_voice_call').fn(ticket), '')
        with self.assertRaises(PermissionError): self.demo.voice_registry.claim(token)

    def test_voice_call_rejects_logged_out_and_wrong_voice(self):
        import json
        from src.utils import personal_home
        prefs = personal_home.default_preferences()
        start = self.event('_start_voice_call')
        result = start.fn(None, prefs['avatar'], prefs['voice'], prefs['language'],
                          'qwen-turbo', prefs['route'], [], '')
        self.assertIn('error', json.loads(result))
        user = auth.login('fixture', 'test1234')[2]
        result = start.fn(user, prefs['avatar'], 'unavailable-voice', prefs['language'],
                          'qwen-turbo', prefs['route'], [], '')
        self.assertIn('error', json.loads(result))

    def test_admin_voice_language_callbacks_and_frontend_do_not_mix_languages(self):
        from src.utils import avatar_voices, personal_home
        admin = auth.login('admin', 'admin123')[2]
        load = self.event('_load_voice_language')
        values = load.fn(personal_home.LIVE, 'zh-HK', '女声')
        self.assertEqual(values[0]['value'], ['zh-HK-HiuMaanNeural'])
        catalogue = self.event('_load_voice_catalogue').fn('zh-TW')
        self.assertEqual([key for _, key in catalogue[0]['choices']], ['zh-TW-HsiaoChenNeural'])
        self.assertIsNone(catalogue[0]['value'])
        save = self.event('_save_voice_config')
        with patch.object(avatar_voices, 'FILE', Path(self.temp.name) / 'admin-language-voices.json'):
            avatar_voices.ensure_defaults()
            result = save.fn(admin, personal_home.LIVE, '女声', 'zh-HK', ['zh-HK-HiuMaanNeural'],
                             'zh-HK-HiuMaanNeural', personal_home.LIVE, 'zh-CN', 'zh-CN-XiaoyiNeural')
            self.assertEqual(len(result), len(save.outputs))
            self.assertIn('已保存', result[0])
            self.assertEqual(result[1]['value'], 'zh-CN')
            self.assertEqual(result[2]['value'], 'zh-CN-XiaoyiNeural')
            self.assertTrue(all(key.startswith('zh-CN-') for _, key in result[2]['choices']))
    def test_three_identifiers_required_and_unique(self):
        for identifier in ['fixture','13800000991','FIXTURE@EXAMPLE.COM']:
            self.assertEqual(auth.login(identifier,'test1234')[2]['username'],'fixture')
        self.assertFalse(auth.register('missing','1234')[0])
        self.assertFalse(auth.register('other','1234',phone='13800000991',email='other@example.com')[0])

    def test_registration_and_login_output_contracts(self):
        event=self.event('_submit')
        for device in ['desktop','mobile']:
            for mode in ['login','register']:
                result=event.fn('fixture','test1234',device,mode,'','','')
                self.assertEqual(len(result),len(event.outputs))
        result=event.fn('newfixture','test1234','mobile','register','13800000992','new@example.com','test1234')
        self.assertEqual(len(result),len(event.outputs))
        self.assertIn('注册成功',result[6])

    def test_register_form_field_order(self):
        """注册页字段顺序：账号 → 手机号 → 邮箱 → 密码 → 再次输入密码。

        顺序**只**由构造顺序决定 —— 注册模式下 #lg-card 退回普通文档流，
        绝对定位那套坐标全部失效（见 _VISITOR_FEATURE_CSS）。所以把 gr.Textbox
        挪个位置就会改版式，而且页面上看不出来是谁挪的，得有条测试钉着。
        """
        order=[c['props'].get('elem_id') for c in self.demo.config['components']]
        wanted=['lc-user','lc-phone','lc-email','lc-pass','lc-confirm']
        seen=[e for e in order if e in wanted]
        self.assertEqual(seen,wanted,'注册页字段顺序不是 账号→手机号→邮箱→密码→再次输入密码')
        # 手机号/邮箱在 #lc-register 这个 Column 里，确认密码不在 ——
        # 三者都由 _switch_tab 开合，分组错了会出现「登录页多一个空框」。
        self.assertEqual([c['props'].get('elem_id') for c in self.demo.config['components']
                          if c['props'].get('elem_id') in ('lc-register','lc-confirm')],
                         ['lc-register','lc-confirm'])
        # 切页签必须同时开合注册字段组和确认密码。_switch_tab 挂在 lambda 上
        # （fn.__name__ 是 '<lambda>'），所以按输出的 elem_id 找那两条事件。
        def ids(event):
            return [getattr(c,'elem_id',None) for c in (event.outputs or [])]
        # 还要滤掉提交按钮那条：_submit 的输出尾部同样带着 lc-register，
        # 区别只在于切页签是**无入参**的（它读都不读输入框，见 _switch_tab 的注释）。
        switchers=[e for e in self.demo.fns.values()
                   if e.fn is not None and not (e.inputs or []) and 'lc-register' in ids(e)]
        self.assertEqual(len(switchers),2,'应该正好有两个切页签的事件（登录/注册）')
        for event in switchers:
            self.assertIn('lc-confirm',ids(event),
                          '切页签的输出里没有确认密码 —— 切到登录后会多出一个空的确认密码框')

    def test_register_rejects_password_mismatch(self):
        event=self.event('_submit')
        result=event.fn('mismatch','test1234','desktop','register','13800000993','m@example.com','test9999')
        self.assertIn('两次输入的密码不一致',result[6])
        # 拦在前端分支里：根本没走到 register()，账号库不该出现这个名字。
        self.assertNotIn('mismatch',Path(auth.AUTH_FILE).read_text(encoding='utf-8'))

    # 2026-10-13 BUG：注册成功却显示成失败。
    #
    # 现象（用户原话）：「想注册 song 却失败了，再次注册却显示用户已存在」。
    # 数据里 song **确实建出来了**（role=user、created_at 有值、last_login 空），
    # 也就是说第一次「失败」是一次真的校验失败、什么都没写；第二次是注册成功，
    # 但成功率几乎看不见 —— 两个叠加的原因：
    #   1. `.lg-ok` / `.lg-err` 这两个类**全项目没有一处写出来**（只在 CSS 里定义），
    #      于是成功和失败天生没有颜色之分；
    #   2. `_VISITOR_FEATURE_CSS` 里那条 `:has(#lc-register:not(.hide)) #lc-msg
    #      { color:#912c39 }` 又按错误红染**所有**注册模式的消息 —— 连
    #      「✅ 注册成功，请登录」也是红的；
    #   3. 注册成功会把卡片切回登录布局，#lc-msg 随之从白卡里挪到**卡外面的背景
    #      照片**上（实测 1440x805：卡底 y=583，提示语在 y=591），白字 16px 压在
    #      亮照片上读不出来，用户只看到表单自己复位了。
    # 下面几条钉死「成败各自带自己的类」，以及「照片上那层深色胶囊还在」。
    def test_register_success_message_is_marked_success(self):
        event=self.event('_submit')
        ok=event.fn('msguser','test1234','desktop','register','13800000994','msg@example.com','test1234')
        self.assertIn('lg-ok',ok[6])
        self.assertNotIn('lg-err',ok[6],'注册成功的提示语不能被标成失败')
        self.assertIn('注册成功',ok[6])
        # 成功会切回登录页签：模式回到 login、注册字段组收起、按钮文字换回「登录」。
        self.assertEqual(ok[-7]['value'],'login')
        self.assertIs(ok[-4]['visible'],False)
        self.assertEqual(ok[-6]['value'],self.app._LOGIN_TAB_LABEL['login'])
        # 同名再注册一次（手机号/邮箱换成合法的新值，好让流程走到身份冲突那一句）
        dup=event.fn('msguser','test1234','desktop','register','13800000995','m2@example.com','test1234')
        self.assertIn('lg-err',dup[6])
        self.assertNotIn('lg-ok',dup[6])
        self.assertIn('已存在',dup[6])
        # 失败不许动布局：尾部全是 no-op，模式那一项连 value 键都不该有。
        self.assertNotIn('value',dup[-7],'注册失败不该把卡片切回登录布局')

    def test_login_failure_message_is_marked_failure(self):
        """登录失败那句也走同一套记号 —— 它同样落在卡外面的照片上。"""
        event=self.event('_submit')
        # 用 setUpClass 建好的 fixture，别依赖别的用例先跑过：unittest 按名字的
        # 字母序执行，test_login_* 排在 test_register_* 前面，用 msguser 的话这里
        # 拿到的是「账号不存在」而不是「密码错误」。
        bad=event.fn('fixture','wrongpass','desktop','login','','','')
        self.assertIn('lg-err',bad[6])
        self.assertNotIn('lg-ok',bad[6])
        self.assertIn('密码错误',bad[6])
        mismatch=event.fn('another','test1234','desktop','register','13800000996','m3@example.com','test9999')
        self.assertIn('lg-err',mismatch[6])
        self.assertIn('两次输入的密码不一致',mismatch[6])

    def test_login_msg_helper_escapes_and_stays_empty_when_empty(self):
        helper=self.app._login_msg_html
        # 空消息必须**什么都不剩**：否则照片上会挂着一只空胶囊。
        self.assertEqual(helper(''),'')
        self.assertEqual(helper(None),'')
        self.assertEqual(helper('   '),'')
        # 猜走向：带 ✅ 算成功，带 ❌ 算失败，两样都没有按失败算。
        self.assertIn('lg-ok',helper('✅ 注册成功，请登录'))
        self.assertIn('lg-err',helper('❌ 密码错误'))
        self.assertIn('lg-err',helper('中性文案'))
        # 文案里有用户名/邮箱，是用户可控输入，必须转义。
        self.assertNotIn('<b>',helper('<b>用户</b>'))
        self.assertIn('&lt;b&gt;',helper('<b>用户</b>'))

    def test_message_css_keeps_success_and_failure_apart(self):
        login_css,feature_css=self.app._LOGIN_CSS,self.app._VISITOR_FEATURE_CSS
        # 两个类都有颜色，且**颜色不同** —— 只定义类名不定义颜色等于没修。
        # 匹配体里必须有 color：.lg-ok 和 .lg-err 共用一条胶囊规则
        # （`#lc-msg .lg-ok, #lc-msg .lg-err { background: … }`），不加这个条件
        # 会先命中那条、取不到 color。
        def colour(css,cls):
            m=re.search(r'#lc-msg\s+\.%s\s*\{([^}]*color[^}]*)\}'%cls,css)
            self.assertIsNotNone(m,'#lc-msg .%s 的颜色规则丢了'%cls)
            return re.search(r'color:\s*([^;]+)',m.group(1)).group(1).strip()
        self.assertNotEqual(colour(login_css,'lg-ok'),colour(login_css,'lg-err'))
        # 登录模式：#lc-msg 在卡外面的背景照片上，字要自带一层深色底。
        pill=re.search(r'#lc-msg\s+\.lg-ok,\s*#lc-msg\s+\.lg-err\s*\{([^}]*)\}',login_css)
        self.assertIsNotNone(pill,'提示语的深色胶囊底丢了')
        self.assertIn('background',pill.group(1))
        # 注册模式：白卡上成败两种颜色各有一条覆盖规则。原来是**一条**不分成败的
        # color:#912c39!important，那就是「成功也显示成红字」的出处。
        for cls in ('lg-ok','lg-err'):
            # 同样要限定匹配体里有 color：两个类共用一条「去掉胶囊」的规则
            # （padding/background），不限定的话 .lg-err 会先命中它。
            m=re.search(r':has\(#lc-register:not\(\.hide\)\)\s*#lc-msg\s+\.%s\s*\{([^}]*color[^}]*)\}'%cls,feature_css)
            self.assertIsNotNone(m,'注册模式下 .%s 没有颜色覆盖规则，会沿用登录模式那套浅色'%cls)
            self.assertIn('color',m.group(1))

    def test_both_preference_surfaces(self):
        sync=self.event('_sync_visit_surfaces')
        select=self.event('_select_visit_route')
        choice_index=next(i for i,c in enumerate(sync.outputs) if c.elem_id=='visit-route-options')
        for pref in rec.VISIT_PREFERENCES:
            rid=pref['route_id']
            result=sync.fn(rid,'山门','')
            self.assertEqual(len(result),len(sync.outputs))
            self.assertEqual(result[choice_index]['value'],rid)
            self.assertIn(pref['title'],result[0])
            self.assertEqual(select.fn(rid,'山门','')[2],rid)
        self.assertIsNone(sync.fn('','山门','')[choice_index]['value'])
        self.assertEqual(select.fn(None,'山门','')[2],'')
        # 「清空选择」发的是 NO_ROUTE 哨兵。两个界面都要回到「什么都没选」，
        # 但哨兵本身不能被当成一条路线写回单选列表。
        cleared=sync.fn(rec.NO_ROUTE,'山门','')
        self.assertIsNone(cleared[choice_index]['value'])
        self.assertEqual(cleared[0],'')
        for card in cleared[1:5]:
            self.assertEqual(card['variant'],'secondary')
    def test_service_switch_refreshes_surfaces_and_developer_gate(self):
        from src.utils import scenic_sites as sites
        with tempfile.TemporaryDirectory() as directory, patch.object(sites, 'FILE', Path(directory)/'sites.json'):
            auth.register('site_builder','test1234',role='developer',phone='13800987655',email='site-builder@example.com')
            developer=auth.login('site_builder','test1234')[2]
            visitor=auth.login('fixture','test1234')[2]
            load=self.event('load_site')
            loaded=load.fn(developer,sites.CAMPUS_ID)
            self.assertEqual(len(loaded),len(load.outputs))
            self.assertEqual(loaded[0],sites.CAMPUS_ID)
            refused=load.fn(visitor,sites.CAMPUS_ID)
            self.assertTrue(all(v.get('__type__')=='update' for v in refused if isinstance(v,dict)))
            access=next(e for e in self.demo.fns.values() if e.fn is not None and
                        any(c.elem_id=='scenic-sites-tab' for c in e.outputs))
            self.assertFalse(access.fn(visitor)['visible'])
            self.assertTrue(access.fn(developer)['visible'])
            self.assertFalse(access.fn(None)['visible'])
            for index, role in enumerate(('admin', 'staff', 'volunteer')):
                username = 'site_center_' + role
                auth.register(username, 'test1234', role=role, phone=str(13800987700 + index),
                              email=username + '@example.com')
                account = auth.login(username, 'test1234')[2]
                self.assertFalse(access.fn(account)['visible'])
                self.assertFalse(access.fn(dict(account, role='developer'))['visible'])
            sites.activate_site(developer,sites.CAMPUS_ID)
            refresh=self.event('_load_service_surfaces')
            values=refresh.fn()
            self.assertEqual(len(values),len(refresh.outputs))
            by_id={c.elem_id:v for c,v in zip(refresh.outputs,values) if c.elem_id}
            self.assertIn('福建师范大学旗山校区',by_id['lg-hero'])
            self.assertNotIn('慧解万佛',by_id['lg-hero'])
            self.assertIn('地图资料待补充',by_id['scenic-map-frame'])
            self.assertNotIn('山门',by_id['scenic-map-frame'])
            self.assertEqual(by_id['visit-route-options']['choices'],[])
            self.assertIn('暂无游览路线',by_id['visit-route-intro'])
            self.assertIn('fjnu_qishan',by_id['scenic-service-watch'])
            sites.activate_site(developer,sites.LEGACY_ID)
            restored=refresh.fn()
            by_id={c.elem_id:v for c,v in zip(refresh.outputs,restored) if c.elem_id}
            self.assertIn('慧解万佛',by_id['lg-hero'])
            self.assertEqual(len(by_id['visit-route-options']['choices']),4)

    def test_campus_chat_uses_only_campus_knowledge_and_discards_previous_area_history(self):
        from src.utils import scenic_sites as sites
        with tempfile.TemporaryDirectory() as directory, patch.object(sites, 'FILE', Path(directory)/'sites.json'):
            auth.register('campus_builder','test1234',role='developer',phone='13800987656',email='campus-builder@example.com')
            developer=auth.login('campus_builder','test1234')[2]
            sites.activate_site(developer,sites.CAMPUS_ID)
            captured=[]
            def answer(**kwargs):
                captured.append(kwargs['messages'])
                return '又玄图书馆是福建师范大学旗山校区的图书馆。'
            old=[dict(role='assistant',content='万佛寺的山门讲解',scenic_id=sites.LEGACY_ID)]
            with patch.object(self.app,'LLM_INSTANCE',SimpleNamespace(test=answer)):
                result=self.app.chat_handler('介绍又玄图书馆',old,None,'zh-CN-XiaoxiaoNeural','test',visit_route='ROUTE_002')
            self.assertTrue(captured)
            messages='\n'.join(str(m['content']) for m in captured[0])
            self.assertIn('福建师范大学旗山校区',messages)
            self.assertIn('2006年5月8日',messages)
            self.assertNotIn('万佛寺',messages)
            self.assertTrue(result[1])
            self.assertTrue(all(m.get('scenic_id')==sites.CAMPUS_ID for m in result[1]))

    def test_unselected_restores_recommendations(self):
        hits=rec.detect_routes('怎么逛')
        self.assertTrue(hits)
        self.assertEqual(rec.resolve_route_hits(hits,rec.NO_ROUTE),hits)
        for pref in rec.VISIT_PREFERENCES:
            rid=pref['route_id']
            self.assertEqual(rec.resolve_route_hits(hits,rid)[0][0]['id'],rid)
            self.assertFalse(rec.strip_route_recommendations(rec.route_recommendations()))

    def test_empty_avatar_name_still_answers(self):
        """空形象名不能把整轮提问吞掉。

        空值会落到 avatar_voices.selection(None, ...)：那里算出的性别是「未设置」，
        音色库为空 —— chat_handler 原来直接 _chat_nop 掉，游客打了字却只收到一句
        「请管理员先为这个形象配置音色库」，问题一个字都没发给模型。
        下拉框在登录/复位那一瞬间确实是空的，这条有真实触发路径。
        """
        for name in ('', None):
            captured=[]
            def answer(**kwargs):
                captured.append(kwargs); return '您好。'
            with patch.object(self.app, 'LLM_INSTANCE', SimpleNamespace(test=answer)):
                self.app.chat_handler('你好', [], name, 'zh-CN-XiaoxiaoNeural', 'test',
                                      user_state=None, visit_route='')
            self.assertTrue(captured, '形象名为 %r 时提问没有送到模型' % (name,))

    def test_chitose_routes_to_its_live_model_and_is_present_in_admin(self):
        import html
        from src.utils import live2d_avatars
        change = self.event('_on_avatar_change')
        result = change.fn(live2d_avatars.CHITOSE)
        self.assertEqual(len(result), len(change.outputs))
        self.assertTrue(result[0]['visible'])
        self.assertFalse(result[1]['visible'])
        self.assertIsNone(result[2])
        rendered = html.unescape(result[4]['value'])
        self.assertIn('const MODELS = ["Chitose"];', rendered)
        self.assertIn('const CHAR_NAME = "千岁";', rendered)
        self.assertNotIn('const MODELS = ["Hiyori"];', rendered)
        restored = html.unescape(change.fn(live2d_avatars.DEFAULT)[4]['value'])
        self.assertIn('const MODELS = ["Hiyori"];', restored)
        preview = html.unescape(self.event('_preview_live2d').fn(live2d_avatars.CHITOSE))
        self.assertTrue(preview.startswith('<iframe title="实时数字人" data-live2d-preview '))
        self.assertIn('const MODELS = ["Chitose"];', preview)
        components = {c['props'].get('elem_id'): c for c in self.demo.config['components']}
        for component_id in ('admin-live2d-avatar', 'admin-voice-avatar'):
            choices = [value for _, value in components[component_id]['props']['choices']]
            self.assertIn(live2d_avatars.CHITOSE, choices)
            self.assertIn(live2d_avatars.DEFAULT, choices)
        refreshed = self.event('_add_avatar').fn('', None)
        self.assertIn(live2d_avatars.CHITOSE, [name for _, name in refreshed[0]['value']])
        self.assertNotIn(live2d_avatars.CHITOSE, refreshed[2]['choices'])
        self.assertIn(live2d_avatars.CHITOSE, refreshed[4]['choices'])

    def test_chitose_answers_without_a_photo(self):
        from src.utils import live2d_avatars
        captured = []
        def answer(**kwargs):
            captured.append(kwargs)
            return '您好。'
        with patch.object(self.app, 'LLM_INSTANCE', SimpleNamespace(test=answer)):
            self.app.chat_handler('你好', [], live2d_avatars.CHITOSE, 'zh-CN-YunxiNeural', 'test',
                                  user_state=None, visit_route='')
        self.assertTrue(captured)

    def test_preference_surfaces_are_identical(self):
        """浮层四张卡 / 标签页单选 / 那张卡的 ::after 文案，三者必须逐项一致。

        这是「登录后的浮层与第三板块完全统一（顺序、内容、用户选择）」的机器判据。
        按钮、单选列表和卡片副标题都应读取当前保存的路线资料。
        """
        import re
        components=self.demo.config['components']
        by_id={c['props'].get('elem_id'):c for c in components}
        prefs=rec.current_preferences()
        self.assertEqual([by_id['rt-card-%d'%i]['props']['value'] for i in range(1,5)],
                         [p['title'] for p in prefs], '浮层卡片顺序/文案与 VISIT_PREFERENCES 不一致')
        self.assertEqual([tuple(c) for c in by_id['visit-route-options']['props']['choices']],
                         [(p['title']+' · '+rec.visit_option_summary(p), p['route_id']) for p in prefs],
                         '游览偏好标签页的选项与 VISIT_PREFERENCES 不一致')
        css=dict(re.findall(r'#rt-card-(\d) \{ --route-summary: (".*?"); \}',
                            by_id['rt-card-style']['props']['value'], re.S))
        self.assertIn('content: var(--route-summary', self.app._ROUTE_CSS)
        self.assertEqual(sorted(css), ['1','2','3','4'], '四张卡没有取得当前路线的副标题')
        for i,pref in enumerate(prefs,1):
            self.assertEqual(json.loads(css[str(i)]),
                             '%s → %s' % (pref['subtitle'], rec.visit_option_summary(pref)),
                             '第 %d 张卡的副标题与 VISIT_PREFERENCES 漂移了' % i)
        # 「已选」那行与标签页选中的那条必须指向同一路线。
        sync=self.event('_sync_visit_surfaces')
        picked=sync.fn(prefs[0]['route_id'],'山门','')
        self.assertIn(prefs[0]['title'],picked[0])
        self.assertIn(rec.visit_option_summary(prefs[0]),picked[0])
        choice_index=next(i for i,c in enumerate(sync.outputs) if c.elem_id=='visit-route-options')
        self.assertEqual(picked[choice_index]['value'],prefs[0]['route_id'])

    def test_preference_card_batches_preserve_selection_and_match_callbacks(self):
        original = rec.current_preferences()[0]
        prefs = [dict(original, route_id='batch_%d' % i, title='路线%d' % i) for i in range(19)]
        next_batch = self.event('_visit_next_batch')
        self.assertFalse(any(control.elem_id == 'route-signal' for control in next_batch.outputs))
        pickers = [event for event in self.demo.fns.values() if event.fn and event.fn.__name__ == '_pick']
        self.assertEqual(len(pickers), 9)
        self.assertFalse(any(c['props'].get('elem_id') == 'rt-all-routes' for c in self.demo.config['components']))
        with patch.object(self.app, 'current_preferences', return_value=prefs), \
             patch.object(self.app, 'visit_preference', side_effect=lambda rid: next((p for p in prefs if p['route_id'] == rid), None)):
            values = next_batch.fn(0, 'batch_0')
            self.assertEqual(len(values), len(next_batch.outputs))
            self.assertIn('路线0', values[0])
            self.assertEqual(values[-2]['page'], 1)
            self.assertEqual(values[1]['value'], '路线9')
            picked = pickers[0].fn(values[-2], 'batch_0')
            self.assertEqual(len(picked), len(pickers[0].outputs))
            self.assertEqual(picked[0], 'batch_9')
            self.assertEqual(picked[2]['variant'], 'primary')
            last = next_batch.fn(1, 'batch_9')
            self.assertEqual(last[1]['value'], '路线18')
            self.assertFalse(last[2]['interactive'])
            wrapped = next_batch.fn(2, 'batch_9')
            self.assertEqual(wrapped[-2]['page'], 0)
            self.assertIn('路线9', wrapped[0])
            synced = self.event('_sync_visit_surfaces').fn('batch_0', '山门', '', values[-2])
            for unchanged in synced[10:13]:
                self.assertEqual(unchanged, {'__type__': 'update'})
            self.assertNotIn('value', synced[1])

    def test_route_admin_changes_refresh_frontend_and_clear_deleted_selection(self):
        from src.utils.route_admin_ui import station_rows
        with tempfile.TemporaryDirectory() as directory, patch.object(route_store, 'FILE', Path(directory)/'routes.json'):
            auth.register('route_manager', 'test1234', role='admin', phone='13800987654', email='route-manager@example.com')
            user=auth.login('route_manager', 'test1234')[2]
            original=route_store.list_routes()[0]
            fields=dict(original, name='后台新建体验路线', intro='这条路线用于验证后台管理与前台游览偏好同步。',
                        preference_title='体验漫游', aliases=['体验漫游路线'])
            save=self.event('save_route')
            result=save.fn(user, '', None, fields['name'], fields['hours'], fields['target'],
                           fields['headline'], fields['intro'], fields['advice'], '\n'.join(fields['aliases']),
                           fields['preference_title'], fields['preference_subtitle'], station_rows(fields))
            self.assertEqual(len(result),len(save.outputs))
            rid,version=result[:2]
            refresh=self.event('_refresh_route_content')
            updated=refresh.fn(rid,'山门','')
            self.assertEqual(len(updated),len(refresh.outputs))
            by_id={c.elem_id:value for c,value in zip(refresh.outputs,updated) if c.elem_id}
            self.assertEqual(by_id['visit-route-options']['value'],rid)
            self.assertIn(rid,[value for _,value in by_id['visit-route-options']['choices']])
            self.assertEqual(by_id['rt-card-5']['value'], fields['preference_title'])
            self.assertEqual(by_id['rt-card-5']['variant'], 'primary')
            card_state = next(value for control, value in zip(refresh.outputs, updated) if type(control).__name__ == 'State')
            self.assertIn(fields['intro'],by_id['visit-route-intro'])
            self.assertIn(fields['name'],by_id['scenic-map-frame'])
            self.assertEqual(by_id['route-signal'],rid)
            deletion=self.event('delete_route')
            removed=deletion.fn(user,rid,version,True)
            self.assertEqual(len(removed),len(deletion.outputs))
            refreshed=dict((c.elem_id,v) for c,v in zip(refresh.outputs,refresh.fn(rid,'山门','')) if c.elem_id)
            self.assertIsNone(refreshed['visit-route-options']['value'])
            self.assertEqual(refreshed['route-signal'],rec.NO_ROUTE)
            family=rec.find_route('ROUTE_002')
            route_store.delete_route(user,family['id'],family['version'])
            # An already-rendered quick card must never change its identity when another route is removed.
            self.assertEqual(self.event('_pick').fn(card_state, '')[0],'')
            self.assertEqual(self.event('_select_visit_route').fn(rid,'山门','')[2],'')
            # Empty collections keep four disabled placeholders and no stale routes.
            for route in route_store.list_routes():
                route_store.delete_route(user,route['id'],route['version'])
            empty=self.event('_sync_visit_surfaces').fn(rid,'山门','')
            for button in empty[1:5]:
                self.assertTrue(button['visible'])
                self.assertFalse(button['interactive'])
            for button in empty[5:10]:
                self.assertFalse(button['visible'])
            self.assertIn('暂无游览路线',empty[-2])

    def test_chat_handler_route_recommendation_gate(self):
        for route, expected in [('', True), (rec.NO_ROUTE, True), ('ROUTE_002', False)]:
            captured=[]
            def answer(**kwargs):
                captured.append(kwargs['messages'][0]['content'])
                return '您好，欢迎游览万佛寺。'
            with patch.object(self.app, 'LLM_INSTANCE', SimpleNamespace(test=answer)):
                result=self.app.chat_handler('你好', [], None, 'zh-CN-XiaoxiaoNeural', 'test',
                                             user_state=None, visit_route=route)
            content='\n'.join(item.get('content','') for item in result[1])
            self.assertEqual('🧭' in content, expected)
            self.assertTrue(captured)
            if route=='ROUTE_002':
                self.assertIn('不要主动推荐其它路线',captured[0])

    def test_chat_choice_updates_both_submit_chains(self):
        events = [event for event in self.demo.fns.values()
                  if event.fn is rec.apply_chat_route_choice]
        self.assertEqual(len(events), 2, '发送和回车都必须先更新路线状态')
        for event in events:
            self.assertEqual(event.outputs[0].elem_id, 'route-signal')
            self.assertEqual(event.fn('我选择亲子休闲游路线', ''), 'ROUTE_002')
            self.assertEqual(event.fn('你好', 'ROUTE_002'), 'ROUTE_002')

    def test_explicit_voice_reaches_tts_without_substitution(self):
        with patch.object(self.app, 'LLM_INSTANCE', SimpleNamespace(test=lambda **kw: '欢迎游览。')), \
                patch.object(self.app.TTS_INSTANCE, 'test', return_value=str(Path(self.temp.name) / 'voice.wav')) as tts:
            self.app.chat_handler('你好', [], None, 'zh-CN-XiaoyiNeural', 'test')
            self.assertEqual(tts.call_count, 1)
            self.assertEqual(tts.call_args.kwargs['voice'], 'zh-CN-XiaoyiNeural')

    def test_generated_next_questions_update_buttons_without_entering_tts_or_logs(self):
        import json
        from src.utils.followup_questions import questions_from_history
        user = auth.login('fixture', 'test1234')[2]
        next_questions = ['山门的榫卯有什么特点？', '大雄宝殿的龙柱有哪些细节？', '天王殿的建筑有哪些特点？']
        response = '山门采用仿宋建筑风格。<recommended_questions>' + json.dumps({'interest': '建筑艺术', 'questions': next_questions}, ensure_ascii=False) + '</recommended_questions>'
        old = [{'role': 'user', 'content': '山门有哪些建筑特点？'}]
        with patch.object(self.app, 'LLM_INSTANCE', SimpleNamespace(test=lambda **kw: response)), \
                patch.object(self.app.TTS_INSTANCE, 'test', return_value=str(Path(self.temp.name) / 'voice.wav')) as tts, \
                patch.object(self.app, 'maybe_summarize'):
            result = self.app.chat_handler(old[0]['content'], old, None, 'zh-CN-XiaoyiNeural', 'test', user_state=user)
        self.assertEqual(questions_from_history(result[1]), next_questions)
        self.assertEqual(tts.call_args.args[0], '山门采用仿宋建筑风格。')
        saved = next(row for row in store._load_json('chat_logs.json') if row['id'] == self.app._LAST_CHAT_LOG_ID)
        self.assertEqual(saved['assistant_reply'], '山门采用仿宋建筑风格。')
        refresh = self.event('_refresh_popular')
        self.assertEqual([update['value'] for update in refresh.fn(user, result[1])], next_questions)
        self.assertTrue(all(not update['visible'] for update in refresh.fn(None, result[1])))
        # 每次会话历史改变时刷新，覆盖发送、回车、视频完成及清空对话。
        self.assertTrue(any(any(tuple(target) == (refresh.inputs[1]._id, 'change') for target in dependency['targets'])
                            for dependency in self.demo.config['dependencies']))
        title = next(c for c in self.demo.config['components'] if c['props'].get('elem_id') == 'popular-title')
        self.assertEqual(title['props']['value'], '推荐提问')


    def test_time_dimension_replaces_old_date_controls(self):
        import json
        from datetime import date, timedelta
        from src.utils.scenic_admin import heat_dates
        by_elem = {c['props'].get('elem_id'): c for c in self.demo.config['components']}
        self.assertNotIn('heat-start-date', by_elem)
        self.assertNotIn('heat-end-date', by_elem)
        self.assertFalse(any(c['type'] == 'datetime' for c in self.demo.config['components']))
        initial = json.loads(by_elem['heat-time-selection']['props']['value'])
        latest = heat_dates()[0]
        self.assertEqual(initial['preset'], '近30天')
        self.assertEqual(initial['end'], latest)
        self.assertEqual(initial['start'], (date.fromisoformat(latest) - timedelta(days=29)).isoformat())
        self.assertIn('时间维度', by_elem['heat-time-dimension']['props']['value'])
        signal_id = by_elem['heat-time-selection']['id']
        self.assertTrue(any(any(tuple(t) == (signal_id, 'input') for t in d['targets'])
                            for d in self.demo.config['dependencies']))

    def test_time_dimension_refresh_and_validation(self):
        import json
        auth.register('time_staff', 'test1234', role='staff', phone='13800910098', email='time_staff@example.com')
        staff = auth.login('time_staff', 'test1234')[2]
        event = self.event('_load_heat_panel')
        self.assertEqual(len(event.outputs), 3)
        result = event.fn(json.dumps({'preset': '近7天'}), staff)
        self.assertIn('近7天', result[0])
        self.assertGreater(sum(row[1] for row in result[2]), 0)
        result = event.fn(json.dumps({'preset': '自定义', 'start': '2026-10-13', 'end': '2026-10-13'}), staff)
        self.assertIn('2026-10-13 ~ 2026-10-13', result[0])
        self.assertEqual(sum(row[1] for row in result[2]), 12)
        bad = event.fn(json.dumps({'preset': '自定义', 'start': '2026-10-14', 'end': '2026-10-01'}), staff)
        self.assertTrue(all(value.get('__type__') == 'update' and 'value' not in value for value in bad))
        with self.assertRaises(PermissionError):
            event.fn(json.dumps({'preset': '近30天'}), auth.login('fixture', 'test1234')[2])


    def test_next_questions_are_between_chatbot_and_input(self):
        components = self.demo.config['components']
        by_id = {c['id']: c for c in components}
        order = [c['id'] for c in components]
        chatbot = next(c['id'] for c in components if c['props'].get('elem_id') == 'main-chatbot')
        recommendations = next(c['id'] for c in components if c['props'].get('elem_id') == 'popular-questions')
        input_component = next(c['id'] for c in components if 'guide-input' in (c['props'].get('elem_classes') or []))
        self.assertLess(order.index(chatbot), order.index(recommendations))
        self.assertLess(order.index(recommendations), order.index(input_component))
        def find_chat_column(node):
            if by_id.get(node.get('id'), {}).get('props', {}).get('elem_id') == 'chat-col':
                return node
            for child in node.get('children', []):
                result = find_chat_column(child)
                if result:
                    return result
        column = find_chat_column(self.demo.config['layout'])
        direct_ids = [child['id'] for child in column['children']]
        self.assertLess(direct_ids.index(chatbot), direct_ids.index(recommendations))

    def test_unavailable_selection_is_not_silently_reset(self):
        with patch.object(self.app.TTS_INSTANCE, 'test') as tts, \
                patch.object(self.app.gr, 'Warning') as warning:
            self.app.chat_handler('你好', [], None, 'zh-CN-MissingNeural', 'test')
            tts.assert_not_called()
            self.assertIn('未自动替换声音', warning.call_args.args[0])

    def test_text_choice_does_not_append_routes_or_reuse_old_recommendations(self):
        captured = []
        def answer(**kwargs):
            captured.append(kwargs['messages'])
            return '好的，已选择亲子休闲游。'
        old = [{'role': 'assistant', 'content': '🎯 为您推荐：\n- 🧭 摄影打卡路线'}]
        with patch.object(self.app, 'LLM_INSTANCE', SimpleNamespace(test=answer)), \
                patch.object(self.app, 'TTS_INSTANCE', SimpleNamespace(test=lambda *a, **kw: str(Path(self.temp.name)/'test.wav'))):
            result = self.app.chat_handler('我选择亲子休闲游路线', old, None,
                                          'zh-CN-XiaoxiaoNeural', 'test', visit_route='')
        new_messages = result[1][len(old):]
        self.assertFalse(any('为您推荐' in m.get('content', '') for m in new_messages))
        self.assertIn('ROUTE_002', rec.apply_chat_route_choice('我选择亲子休闲游路线', ''))
        self.assertIn('简短确认已生效', captured[0][0]['content'])
        self.assertNotIn('【本轮路线任务', captured[0][0]['content'])
        self.assertFalse(any(m.get('content', '').startswith('🎯 为您推荐') for m in captured[0]))

    def test_admin_split_into_ops_and_admin_tabs(self):
        """后台拆成「运营数据」+「后台管理」两个顶层页签（2026-10-08 用户要求）。

        判据走 demo.config['layout'] 那棵树，而不是扁平顺序 —— 扁平顺序只能证明
        「这两个页签存在」，证明不了「哪几件在哪个板块里」，而这次改动要的正是后者。
        """
        by_id={c['id']:c for c in self.demo.config['components']}
        def find_section(label):
            def find(node):
                for child in node.get('children') or []:
                    component=by_id.get(child.get('id'))
                    if (component and component['type']=='tabitem'
                            and component['props']['label']==label):
                        return child
                    hit=find(child)
                    if hit:
                        return hit
                return None
            node=find(self.demo.config['layout'])
            self.assertIsNotNone(node,'页签里没有「%s」'%label)
            return node
        def subsections(label):
            node=find_section(label)
            # 子页签挂在 TabItem 里那层 gr.Tabs 上，不是 TabItem 的直接子节点。
            inner=next(c for c in node.get('children') or []
                       if by_id.get(c.get('id'),{}).get('type')=='tabs')
            return [by_id[c['id']]['props']['label'] for c in inner.get('children') or []
                    if by_id.get(c['id'],{}).get('type')=='tabitem']
        def descendants(label):
            """label 那个子页签**子树里**全部组件的 id（构造顺序）。"""
            ids=[]
            def walk(node):
                for child in node.get('children') or []:
                    if child.get('id') in by_id:
                        ids.append(child['id'])
                    walk(child)
            walk(find_section(label))
            return ids
        # 「评分分布」2026-10-08 按用户要求并进了「反馈趋势分析」最下面，
        # 不再单开子页签 —— 图表本身还在，只是少了那层 TabItem 包裹。
        self.assertEqual(subsections('运营数据'),
                         ['景点分时热度','用户对话分析','多维度游客画像','用户画像','反馈趋势分析'])
        self.assertEqual(subsections('后台管理'),
                         ['景点图片与介绍','游览路线管理','对话记录','产品建议记录','游客评论审核','形象与音色管理','用户管理'])
        # 并块最容易犯的错是连图一起删掉 —— 页面上只是少一张图，不会报任何错。
        # 所以这里既断「图还在」，也断「它是那个子页签里的最后一件」，两句缺一不可。
        inside=descendants('反馈趋势分析')
        rating=[i for i in inside if by_id[i]['type']=='image'
                and by_id[i]['props'].get('label')=='评分分布']
        self.assertEqual(len(rating),1,'「评分分布」那张图没并进「反馈趋势分析」')
        self.assertEqual(inside[-1],rating[0],'评分分布不是「反馈趋势分析」里的最后一件')
        headings=[str(by_id[i]['props'].get('value') or '')
                  for i in inside if by_id[i]['type']=='markdown']
        self.assertTrue(any('评分分布' in h for h in headings),
                        '「反馈趋势分析」里少了「### 📊 评分分布」那行标题')
        # 两个板块都是管理入口，默认必须对游客关着 —— 漏一个 visible=False
        # 就是「没登录也能点进后台」，页面上完全看不出异常。
        for label in ('运营数据','后台管理'):
            self.assertFalse(by_id[[i for i in by_id
                                    if by_id[i]['type']=='tabitem'
                                    and by_id[i]['props']['label']==label][0]]['props']['visible'],
                             '「%s」对游客可见了 —— 管理入口没关'%label)

    def test_profile_tab_keeps_only_user_selector(self):
        """「运营数据 → 用户画像」只剩选择用户下拉框（2026-10-23 用户要求）。

        删两个按钮时最容易连**唯一入口**一起删掉：下拉框的 change 必须仍然绑着
        _profile_select，否则选中用户后详情区不再刷新，页面上看不到任何报错。
        宽度那条也一起钉住 —— 比例要落在外层 div.form 上；写在下拉框自己身上
        会在右边留一条边框色空带，静态读 CSS 看不出来。
        """
        by_id = {c['id']: c for c in self.demo.config['components']}

        def find(node):
            for child in node.get('children') or []:
                comp = by_id.get(child.get('id'))
                if comp and comp['type'] == 'tabitem' and comp['props'].get('label') == '用户画像':
                    return child
                hit = find(child)
                if hit:
                    return hit
            return None

        node = find(self.demo.config['layout'])
        self.assertIsNotNone(node, '没有「用户画像」子页签')
        inside = []

        def walk(n):
            for child in n.get('children') or []:
                if child.get('id') in by_id:
                    inside.append(by_id[child['id']])
                walk(child)

        walk(node)
        ids = [c['props'].get('elem_id') for c in inside]
        self.assertIn('profile-user-select', ids)
        buttons = [c['props'].get('value') for c in inside if c['type'] == 'button']
        self.assertNotIn('重新生成总结', buttons)
        self.assertNotIn('清除该用户画像', buttons)
        events = [e for e in self.demo.fns.values()
                  if e.fn is not None and e.fn.__name__ == '_profile_select']
        self.assertEqual(len(events), 1)
        target, event_name = events[0].targets[0]
        self.assertEqual(by_id[target]['props']['elem_id'], 'profile-user-select')
        self.assertEqual(event_name, 'change')
        # 70% → 当时的 20% = 整行 14%（2026-10-23 第二次调整）。
        self.assertIn('.form:has(> #profile-user-select) {flex:0 0 14%', self.app._USER_FEATURE_CSS)

    def test_profile_detail_uses_two_columns_with_recent_on_the_right(self):
        """「最近提问」挪到兴趣分布右边 → 详情拆成两个组件（2026-10-23）。

        这是本文件反复提醒的那类改动：`_profile_detail` 从 1 个返回值变成 2 个，
        输出列表少接一个不会报错，只会**静默错位** —— 右栏显示上一项的内容。
        所以这里同时钉住：事件输出恰好是两个、顺序是左→右、布局里也在同一行。
        """
        by_id = {c['id']: c for c in self.demo.config['components']}
        events = [e for e in self.demo.fns.values()
                  if e.fn is not None and e.fn.__name__ == '_profile_select']
        self.assertEqual(len(events), 1)
        outputs = [getattr(c, 'elem_id', None) for c in events[0].outputs]
        self.assertEqual(outputs, ['profile-detail-main', 'profile-detail-recent'],
                         '下拉框的输出不再是「左栏 + 右栏」，或顺序反了')
        # 布局里两个组件都在「用户画像」子树内，且左栏在前（视觉顺序）。
        def find(node):
            for child in node.get('children') or []:
                comp = by_id.get(child.get('id'))
                if comp and comp['type'] == 'tabitem' and comp['props'].get('label') == '用户画像':
                    return child
                hit = find(child)
                if hit:
                    return hit
            return None
        order = []
        def walk(node):
            for child in node.get('children') or []:
                comp = by_id.get(child.get('id'))
                if comp and comp['props'].get('elem_id') in ('profile-detail-main',
                                                             'profile-detail-recent'):
                    order.append(comp['props']['elem_id'])
                walk(child)
        walk(find(self.demo.config['layout']))
        self.assertEqual(order, ['profile-detail-main', 'profile-detail-recent'])
        # 5 元组：下拉 + 汇总 + 总览表 + 左栏 + 右栏。
        values = self.app._refresh_user_profiles(None)
        self.assertEqual(len(values), 5)
        self.assertTrue(all(isinstance(v, str) for v in values[3:]),
                        '详情两个输出都必须是字符串（Markdown 值）')
        # 「多维度游客画像」两张表 +30%（343px / 312px × 1.3 ≈ 32em / 29em），
        # 并且用 min(…, 100%) 夹住，窄屏不许溢出。
        self.assertIn('#profile-dim-spots table {min-width:min(32em, 100%)!important;}',
                      self.app._USER_FEATURE_CSS)
        self.assertIn('#profile-dim-interests table {min-width:min(29em, 100%)!important;}',
                      self.app._USER_FEATURE_CSS)

    def test_profile_detail_lists_zero_interest_keywords(self):
        """兴趣分布要列出**全部**关键词，包含一次都没命中的 0%（2026-10-23）。

        以前只遍历 interest_weights 的返回值，而它**只含命中过的类别**
        （语义是为推荐服务、和为 1，不能动），于是只问过一类的用户看到的表
        只有一行，页面上完全看不出「别的方向一次都没问」。
        """
        from src.utils import user_profile
        name = 'profile-split-fixture'
        try:
            user_profile.record_question(name, '介绍一下北宋的历史与古刹渊源')
            left, right = self.app._profile_detail(name)
            self.assertIn('**兴趣分布**', left)
            self.assertIn('**千问画像总结**', left)
            self.assertNotIn('**最近提问**', left)
            self.assertIn('**最近提问**', right)
            self.assertIn('北宋的历史', right)
            rows = user_profile.interest_breakdown(user_profile.get_profile(name))
            self.assertEqual(len(rows), len(rec.INTEREST_KEYWORDS))
            self.assertEqual({c for c, _, _ in rows}, set(rec.INTEREST_KEYWORDS))
            self.assertEqual(rows[0][0], '历史文化')
            zeros = [c for c, _, n in rows if n == 0]
            self.assertTrue(zeros, '样本里应该有没命中的类别')
            for cat in zeros:
                self.assertIn(f'| {cat} |', left, f'{cat} 0% 没出现在表里')
            self.assertRegex(left, r'\| %s \| [░]{10} \| 0 \|' % re.escape(zeros[0]))
        finally:
            user_profile.clear_profile(name)

    def test_ops_tab_outputs_line_up_after_detail_split(self):
        """详情拆成两栏后，运营数据那条刷新事件的元数必须跟着变（2026-10-23）。

        Gradio 按位置配对 outputs：**多给一个值不报错，只会静默错位**，少给才报错。
        详情由 1 项变 2 项正是这种「页面看着有内容、其实是上一项的值」的高危改动，
        所以这里既钉总元数，也钉详情那两个位置各自接对了组件。
        """
        auth.register('ops_split_staff', 'test1234', role='staff',
                      phone='13800910431', email='ops_split_staff@example.com')
        staff = auth.login('ops_split_staff', 'test1234')[2]
        event = self.event('_on_ops_tab_select')
        out_ids = [getattr(c, 'elem_id', None) for c in event.outputs]
        self.assertEqual(out_ids[10:12], ['profile-detail-main', 'profile-detail-recent'])
        values = event.fn(None, staff)
        self.assertEqual(len(values), len(event.outputs))
        self.assertIsInstance(values[10], str)
        self.assertIsInstance(values[11], str)

    # ── 角色细分（2026-10-13 用户要求）──────────────────────────────────
    #
    # 四档：产品开发人员=全部板块 / 后台管理员=前台四板块+后台管理 /
    #       景区工作者=前台四板块+运营数据 / 普通游客=前台四板块。
    # 判据只有一张表（user_auth.ROLES），下面几条用例钉着「各处都从那张表取」。

    def _tab_updates(self, result):
        """从 _submit 的返回值里取出两个后台顶层页签下发的显隐。

        按组件**标签**认（顶层页签没有 elem_id），不按下标 —— 下标正是本文件
        别处反复提醒会静默错位的东西。
        """
        event = self.event('_submit')
        out = {}
        for component, value in zip(event.outputs, result):
            # 按**类名 + 标签**认那两个页签。为什么不走 get_config()['type']：
            # 布局类组件（Column/Row/Tabs/Tab）的 config 里根本没有 type 键，
            # 照 flat components 那套 `type == 'tabitem'` 写会一个都匹配不上。
            # 类名要同时收 'Tab' 和 'TabItem' —— gradio 4.44 里 gr.TabItem 的
            # Python 类实际叫 Tab，'TabItem' 只是个别名写法。
            if type(component).__name__ in ('Tab', 'TabItem'):
                label = getattr(component, 'label', None)
                if label in ('运营数据', '后台管理'):
                    out[label] = (value or {}).get('visible')
        self.assertEqual(sorted(out), ['后台管理', '运营数据'],
                         '_submit 的输出里找不到那两个后台顶层页签')
        return out

    def test_role_table_defines_four_tiers(self):
        """四档角色的可见板块。期望值**独立**写在用例里，不从 ROLES 反推。

        反推的话，把某个角色的 ops 从 False 改成 True 这类错误会跟着一起变，
        用例永远是绿的。
        """
        got = {role: (auth.can_open(role, 'ops'), auth.can_open(role, 'console'))
               for role in WANTED_TABS}
        wanted = {role: (t['运营数据'], t['后台管理']) for role, t in WANTED_TABS.items()}
        self.assertEqual(got, wanted)
        # 认不出的角色必须**全部为假**：旧 users.json 或手改过的文件里冒出一个没见过的
        # role 时，失败方向要落在「什么都看不见」，不能是「放行」。
        for bad in ('root', '', None, 'ADMIN'):
            self.assertFalse(auth.can_open(bad, 'ops'), '未知角色 %r 拿到了运营数据' % bad)
            self.assertFalse(auth.can_open(bad, 'console'), '未知角色 %r 拿到了后台管理' % bad)
        self.assertEqual(auth.role_label('staff'), '景区工作人员')
        self.assertEqual(auth.role_label('nonsense'), '普通游客')
        # 「后台账号」这条界：清理僵尸账号只删界外的普通游客，界内的一律跳过。
        self.assertEqual(sorted(r for r in WANTED_TABS if auth.is_backstage(r)),
                         ['admin', 'developer', 'staff', 'volunteer'])

    def test_login_gates_backstage_tabs_by_role(self):
        """登录后下发哪两块后台板块按角色分；**手机端两块都不下发**。

        这是本次改动的主判定：顶层页签的显隐只由 handle_login 里那两个
        gr.update(visible=…) 决定。写错一个的表现是「点得进一个空板块」或者
        「该看见的人看不见」，页面上都不报错。
        """
        for i, role in enumerate(sorted(WANTED_TABS)):
            name = 'role_%s' % role
            ok, msg = auth.register(name, 'test1234', role=role,
                                    phone='1390000%04d' % i, email='%s@example.com' % name)
            self.assertTrue(ok, '造 %s 账号失败：%s' % (role, msg))
            for device in ('desktop', 'mobile'):
                result = self.event('_submit').fn(name, 'test1234', device, 'login', '', '', '')
                got = self._tab_updates(result)
                if device == 'mobile':
                    expected = {'运营数据': False, '后台管理': False}
                    self.assertEqual(got, expected,
                                     '%s 在手机上登录拿到了后台页签（%s）' % (role, got))
                    if role == 'developer':
                        self.assertIsNone(result[0])
                        self.assertIn('仅支持电脑端登录', result[6])
                    else:
                        self.assertEqual(result[0]['role'], role)
                else:
                    self.assertEqual(got, WANTED_TABS[role],
                                     '%s 登录后后台页签显隐不对：期望 %s，实际 %s'
                                     % (role, WANTED_TABS[role], got))

    def test_phone_request_headers_gate_login_even_with_desktop_signal(self):
        for index, role in enumerate(('developer', 'admin', 'staff')):
            name = 'request_device_' + role
            auth.register(name, 'test1234', role, f'1990000020{index}', name+'@example.invalid')
            result = self.event('_submit').fn(name, 'test1234', 'desktop', 'login', '', '', '',
                request=SimpleNamespace(headers={'user-agent': 'Mozilla/5.0 (iPhone) Mobile'}))
            self.assertEqual(len(result), len(self.event('_submit').outputs))
            if role == 'developer':
                self.assertIsNone(result[0])
                self.assertIn('仅支持电脑端登录', result[6])
            else:
                self.assertEqual(result[0]['client_device'], 'mobile')
            self.assertEqual(self._tab_updates(result), {'运营数据': False, '后台管理': False})

    def test_backstage_write_gate_follows_role_table(self):
        """景点资料的写入口卫跟着角色表走，而且**只认库里的账号**。

        改前这里写死 `role == 'admin'`：产品开发人员点得进「后台管理」，
        一保存却报「需要管理员登录」，页面上看不出是权限配置的问题。
        后半段钉的是「伪造一个 user dict 没用」—— require_admin 会回查 list_users()。
        """
        from src.utils import scenic_admin
        for i, (role, allowed) in enumerate((('developer', True), ('admin', True),
                                             ('staff', False), ('user', False))):
            name = 'gate_%s' % role
            ok, msg = auth.register(name, 'test1234', role=role,
                                    phone='1390001%04d' % i, email='%s@example.com' % name)
            self.assertTrue(ok, '造 %s 账号失败：%s' % (role, msg))
            user = {'username': name, 'role': role}
            if allowed:
                scenic_admin.require_admin(user)
            else:
                self.assertRaises(PermissionError, scenic_admin.require_admin, user)
        # 用户名根本不在库里：传什么 role 都不放行
        self.assertRaises(PermissionError, scenic_admin.require_admin,
                          {'username': 'ghost', 'role': 'developer'})
        # 封禁中的后台账号也不行
        ok, msg = auth.register('banned_dev', 'test1234', role='developer',
                                phone='13900010009', email='banned_dev@example.com')
        self.assertTrue(ok, msg)
        auth.ban_user('banned_dev')
        self.assertRaises(PermissionError, scenic_admin.require_admin,
                          {'username': 'banned_dev', 'role': 'developer'})

    def test_set_user_role_roundtrip_and_last_key_guard(self):
        """后台「用户管理」改角色：能升能降，但**不许把最后一把钥匙改掉**。

        最后一个能进后台管理的账号被降级之后，界面上再没有任何入口能把角色改回来
        （改角色这件事本身就要先进后台），现场只能手改 users.json 才能救 ——
        这条护栏值得单独钉一遍。护栏那一小段用**独立的 users 文件**，
        不动同类用例共用的那份。
        """
        ok, msg = auth.register('promote_me', 'test1234',
                                phone='13900020001', email='promote@example.com')
        self.assertTrue(ok, msg)
        self.assertFalse(auth.set_user_role('promote_me', 'nonsense')[0], '改名了的角色该被拒')
        self.assertFalse(auth.set_user_role('ghost', 'staff')[0])
        self.assertFalse(auth.set_user_role('', 'staff')[0])
        ok, msg = auth.set_user_role('admin', 'user')
        self.assertFalse(ok)
        self.assertIn('主管理员', msg, '主管理员的角色被改掉了')
        self.assertTrue(auth.set_user_role('promote_me', 'staff')[0])
        self.assertEqual([u['role'] for u in auth.list_users() if u['username'] == 'promote_me'],
                         ['staff'])
        self.assertFalse(auth.set_user_role('promote_me', 'staff')[0], '改成同一个角色该被拒')

        with patch.object(auth, 'AUTH_FILE', str(Path(self.temp.name) / 'guard-users.json')):
            self.assertTrue(auth.register('solo_dev', 'test1234', role='developer',
                                          phone='13900020002', email='solo_dev@example.com')[0])
            ok, msg = auth.set_user_role('solo_dev', 'user')
            self.assertFalse(ok, '唯一的后台管理账号被降级了 —— 之后再没人能改角色')
            self.assertIn('最后一个', msg)
            self.assertTrue(auth.register('solo_admin', 'test1234', role='admin',
                                          phone='13900020003', email='solo_admin@example.com')[0])
            self.assertTrue(auth.set_user_role('solo_dev', 'user')[0],
                            '已经有第二个后台管理账号了，降级该放行')

    def test_cleanup_spares_backstage_accounts(self):
        """清理僵尸账号只删普通游客，后台账号一个都不动。

        这一档叫「清理**普通游客**的僵尸账号」。把景区工作者一起删掉的表现是
        「账号某天自己没了」，而且删的偏偏是后台账号，没人会往清理任务上想。
        days=-1 ⇒ 截止时间落在明天，所有账号都算超期，于是唯一还在起作用的
        就只剩角色那道过滤（用 days=0 不行：刚建的账号恰好等于 0 天，一条都删不掉）。
        """
        with patch.object(auth, 'AUTH_FILE', str(Path(self.temp.name) / 'cleanup-users.json')):
            for i, role in enumerate(('user', 'staff', 'developer', 'admin')):
                ok, msg = auth.register('zombie_%s' % role, 'test1234', role=role,
                                        phone='1390003%04d' % i,
                                        email='zombie_%s@example.com' % role)
                self.assertTrue(ok, msg)
            count, names = auth.cleanup_inactive(days=-1)
            self.assertEqual(names, ['zombie_user'],
                             '清理僵尸账号动到了后台账号：%s' % names)
            self.assertEqual(count, 1)

    def test_user_admin_tab_exposes_role_pickers(self):
        """「用户管理」里两个角色下拉 + 改角色按钮，都要真的接上事件。

        下拉摆在那儿但没绑事件，页面上完全看不出来 —— 点一下什么都不发生。
        """
        inside = self._tab_descendants('用户管理')
        dropdowns = {c['props'].get('label'): c for c in inside if c['type'] == 'dropdown'}
        wanted_choices = [t['label'] for t in (auth.ROLES[k] for k in
                                               ('developer', 'admin', 'staff', 'volunteer', 'user'))]
        for label in ('角色', '新角色'):
            self.assertIn(label, dropdowns, '「用户管理」里少了「%s」下拉' % label)
            self.assertEqual([c[0] for c in dropdowns[label]['props']['choices']],
                             wanted_choices,
                             '「%s」的选项不是四档角色 —— 少一档就有人选不出来' % label)
        # 建账号那条事件真的把「角色」当输入收下了
        add = self.event('_admin_add_user')
        self.assertEqual([getattr(c, 'label', None) for c in add.inputs],
                         ['用户名', '密码', '电话号码', '邮箱', '角色', None])
        # 改角色那条事件：输入是「选择用户 + 新角色」，输出固定四项
        event = self.event('_admin_set_role')
        self.assertEqual([getattr(c, 'label', None) for c in event.inputs], ['选择用户', '新角色', None])
        self.assertEqual([getattr(c, 'label', None) for c in event.outputs],
                         [None, '用户列表', None, '选择用户'],
                         '改角色那条事件的输出顺序对不上（role_msg / 用户列表 / 状态 / 选择用户）')
        # 走一遍真实回调：造个景区工作者，用「修改角色」把它升成产品开发人员 ——
        # 顺带验证列表里那一列显示的是中文名，不是 developer/staff 这类原始值。
        ok, msg = auth.register('ui_role_probe', 'test1234', role='staff',
                                phone='13900030001', email='ui_role_probe@example.com')
        self.assertTrue(ok, msg)
        admin = auth.login('admin', 'admin123')[2]
        self.assertEqual(event.fn('', 'developer', admin)[0], '❌ 请选择用户')
        result = event.fn('ui_role_probe', 'developer', admin)
        self.assertEqual(len(result), len(event.outputs))
        self.assertIn('产品开发者', result[0])
        rows = {row[0]: row[1] for row in result[1]['value']}
        self.assertEqual(rows.get('ui_role_probe'), '产品开发者',
                         '用户列表的「角色」列显示的不是中文名')

    def _tabs_with(self,want_label):
        """返回「直接子 tabitem 里含 want_label」的那个 tabs 组件的子页签标签。

        扁平 components 列表里子页签紧跟父页签，那里没有「顶层页签」这个概念 ——
        只有走 layout 树，根 Tabs 的直接子节点才是顶层页签。
        """
        by_id={c['id']:c for c in self.demo.config['components']}
        def walk(node):
            if by_id.get(node.get('id'),{}).get('type')=='tabs':
                labels=[by_id[c['id']]['props']['label'] for c in node.get('children') or []
                        if by_id.get(c['id'],{}).get('type')=='tabitem']
                if want_label in labels:
                    return labels
            for child in node.get('children') or []:
                hit=walk(child)
                if hit is not None:
                    return hit
            return None
        return walk(self.demo.config['layout'])

    def test_feedback_spot_filtering_roundtrip(self):
        """景点评论按 spot 归档；「全站」那条是总流，含景点评论。

        2026-10-08 之前的记录没有 spot 键（.get 拿到 None），必须只落进全站那条，
        不能被任何景点误收 —— 写成 .get('spot','') 之类的形式就会在
        「拿空串去比」时把旧记录倒进某个景点里，而且页面上看不出来。
        """
        fid=store.save_feedback('',5,'天王殿专属评论',username='fixture',public=True,spot='天王殿')
        ids=lambda items:{i['id'] for i in items}
        self.assertIn(fid,ids(store.get_public_feedback('天王殿')))
        self.assertNotIn(fid,ids(store.get_public_feedback('大雄宝殿')))
        self.assertNotIn(fid,ids(store.get_public_feedback()))
        self.assertNotIn(fid,ids(store.get_public_feedback('')))
        old=store.save_feedback('',4,'历史评论',username='fixture',public=True)
        self.assertNotIn(old,ids(store.get_public_feedback('天王殿')))
        self.assertIn(old,ids(store.get_public_feedback()))

    def test_unused_feedback_cards_really_hide(self):
        """卡片池里没用到的空卡片必须真的藏起来。

        _VISITOR_FEATURE_CSS 给 .feedback-card 上了 display:flex!important，它会盖掉
        gradio 给隐藏组件打的 .hide{display:none} —— 本页没填满 page_size 时，多出来
        的卡片就露成一条空栏加三个点赞按钮。演示数据每页正好 10 条（2400/10）所以一直
        没露馅；景点评论区一开始是空的，这个必现。
        """
        import re
        css=self.app._VISITOR_FEATURE_CSS
        self.assertIsNotNone(
            re.search(r'#visitor-feedback-tab \.feedback-card \{[^}]*display:flex\s*!important',css),
            '.feedback-card 的 flex 规则变了？下面那条覆盖规则的来历要重新核对')
        self.assertIsNotNone(
            re.search(r'#visitor-feedback-tab \.feedback-card\.hide \{[^}]*display:none\s*!important',css),
            '缺少 .feedback-card.hide{display:none!important} —— 空卡片会露成空栏')

    def test_visitor_spot_review_panel(self):
        """「景点评论」的下拉框就是 load_all_spots() 的名单，顺序即展示顺序。"""
        from src.utils.scenic_map_data import load_all_spots
        names=[row['name'] for row in load_all_spots()]
        drop=next(c for c in self.demo.config['components']
                  if c['props'].get('elem_id')=='visitor-spot-pick')
        choices=[c if isinstance(c,str) else c[0] for c in drop['props']['choices']]
        self.assertEqual(choices,names)
        self.assertEqual(drop['props']['value'],names[0])

    def test_public_reviews_and_tab_order(self):
        # 2026-10-09「游客反馈」里嵌了「全站评价 + 景点评论」两个子页签，扁平顺序的
        # tabs[:5] 从此不再等于五个顶层页签，改走 layout 树。
        top=self._tabs_with('AI 数字导游')
        self.assertEqual(top[:6],['AI 数字导游','景区地图','游览偏好','游客评论区','运营数据','后台管理'])
        self.assertEqual(top[-2:], ['工作反馈', '景区管理中心'])
        self.assertEqual(self._tabs_with('景区评价'),['景区评价','景点评论'])
        from src.utils.public_reviews import publish_review, public_feedback_page
        store.save_feedback('private',3,'old private comment')
        with patch('src.utils.review_moderation.classify_comment', return_value='正常'):
            publish_review(auth.login('fixture','test1234')[2],5,'<script>test</script>')
        rendered=public_feedback_page()[0]
        self.assertIn('&lt;script&gt;',rendered)
        self.assertNotIn('<script>',rendered)
        self.assertNotIn('old private comment',rendered)
        # 计数断言改成按内容：同类里别的用例也在往同一个临时 DATA_DIR 写公开评论，
        # 按方法名字母序先跑，len(...)==1 会变成一个随执行顺序漂移的假警报。
        public=[i['comment'] for i in store.get_public_feedback()]
        self.assertIn('<script>test</script>',public)
        self.assertNotIn('old private comment',public)

    # ---- 景点评价汇总（评论列表下方那块） --------------------------------
    #
    # 每个用例都用**独占的假景点名**：同类共用同一个临时 DATA_DIR，计数断言用它
    # 之间才不会互相污染（既有的 test_public_reviews_and_tab_order 吃过这个亏）。

    def _tab_descendants(self,label):
        """label 那个子页签子树里的组件 config 列表（构造顺序）。"""
        by_id={c['id']:c for c in self.demo.config['components']}
        def find(node):
            for child in node.get('children') or []:
                comp=by_id.get(child.get('id'))
                if comp and comp['type']=='tabitem' and comp['props']['label']==label:
                    return child
                hit=find(child)
                if hit:
                    return hit
            return None
        node=find(self.demo.config['layout'])
        self.assertIsNotNone(node,'页签里没有「%s」'%label)
        ids=[]
        def walk(n):
            for child in n.get('children') or []:
                if child.get('id') in by_id:
                    ids.append(child['id'])
                walk(child)
        walk(node)
        return [by_id[i] for i in ids]

    def test_spot_summary_excludes_guide_usage_feedback(self):
        """景点评分仅来自评论区，数字人产品建议独立保存。"""
        spot='测试汇总景点'
        store.save_feedback('',5,'很好',username='fixture',public=True,spot=spot)
        lid=store.log_chat('问','答',spot=spot)
        store.save_feedback(lid,4,'')
        data=store.get_spot_feedback_summary(spot)
        self.assertEqual(data['review_count'],1)
        self.assertEqual(data['rating_count'],0)
        self.assertEqual(data['total'],1)
        self.assertEqual(data['avg'],5.0)
        self.assertEqual(data['distribution']['5'],1)
        self.assertEqual(data['distribution']['4'],0)
        # 空值与没有数据的景点都不能抛
        self.assertIsNone(store.get_spot_feedback_summary(''))
        self.assertIsNone(store.get_spot_feedback_summary(None))
        empty=store.get_spot_feedback_summary('测试没有评价的景点')
        self.assertEqual((empty['total'],empty['avg']), (0,0.0))

    def test_spot_summary_tolerates_records_without_public_key(self):
        """老记录**连 'public' 键都没有**，不能写成 `f.get('public') == False`。

        真实数据里那两条聊天评分记录的键只有
        chat_log_id / comment / id / rating / timestamp。写成 `== False` 筛出 0 条，
        聊天那一路恒为 0 —— 页面上完全看不出来，只有这条测试会响。
        """
        spot='测试缺键景点'
        lid=store.log_chat('问','答',spot=spot)
        fid=store.save_feedback(lid,3,'')
        items=store._load_json('feedback.json')
        for f in items:
            if f['id']==fid:
                f.pop('public')          # 退回成老记录的形状
        store._save_json('feedback.json',items)
        self.assertEqual(store.get_spot_feedback_summary(spot)['rating_count'],0)

    def test_spot_summary_ignores_unattributable(self):
        """归不到任何景点上的评分不能算进某个景点。"""
        spot='测试孤立景点'
        store.log_chat('问','答',spot=spot)
        for log_id in ['anonymous','','不存在的logid']:
            store.save_feedback(log_id,1,'')
        self.assertEqual(store.get_spot_feedback_summary(spot)['rating_count'],0)
        self.assertEqual(store.get_spot_feedback_summary(spot)['total'],0)

    def test_spot_summary_html_escapes_and_empty(self):
        from src.utils.review_discussion import spot_summary_html
        self.assertEqual(spot_summary_html(''),'')
        self.assertEqual(spot_summary_html(None),'')
        self.assertIn('暂无评价',spot_summary_html('测试没有评价的景点'))
        store.save_feedback('',5,'怪',username='fixture',public=True,spot='<b>怪</b>')
        rendered=spot_summary_html('<b>怪</b>')
        self.assertIn('&lt;b&gt;',rendered)
        self.assertNotIn('<b>怪',rendered)

    def test_spot_summary_only_in_spot_tab(self):
        """汇总只在「景点评论」子页签里，「全站评价」那块不能有。"""
        def elem_ids(label):
            return [c['props'].get('elem_id') for c in self._tab_descendants(label)]
        self.assertIn('visitor-spot-summary',elem_ids('景点评论'))
        self.assertNotIn('visitor-spot-summary',elem_ids('景区评价'))

    def test_spot_summary_precedes_comment_list_after_picker(self):
        inside = self._tab_descendants('景点评论')
        picker = next(i for i,c in enumerate(inside) if c['props'].get('elem_id') == 'visitor-spot-pick')
        summary = next(i for i,c in enumerate(inside) if c['props'].get('elem_id') == 'visitor-spot-summary')
        first_comment = next(i for i,c in enumerate(inside) if 'feedback-comment' in (c['props'].get('elem_classes') or []))
        self.assertLess(picker, summary)
        self.assertLess(summary, first_comment)

    def test_comment_cards_omit_reply_hint_and_keep_discussion_events(self):
        renderers = [e for e in self.demo.fns.values() if e.fn is not None
                     and e.fn.__name__ == 'render' and e.fn.__code__.co_filename.endswith('review_discussion.py')]
        renderers = list({e.fn: e for e in renderers}.values())
        self.assertEqual(len(renderers), 2)
        row = dict(id='sample', username='fixture', timestamp='2026-10-14 09:00:00',
                   rating=5, comment='用户评论正文', replies=[{'comment':'已有回复'}], votes={})
        for event in renderers:
            result = event.fn([row], {'username':'fixture'})
            self.assertEqual(len(result), len(event.outputs))
            self.assertIn('用户评论正文', result[2]['value'])
            self.assertNotIn('条回复', result[2]['value'])
            self.assertNotIn('点击查看', result[2]['value'])
        details = [e for e in self.demo.fns.values() if e.fn is not None and e.fn.__name__ == 'open_detail']
        self.assertEqual(len(details), 20, '每条评论都有独立的展开或收起事件')
        reply_openers = [e for e in self.demo.fns.values() if e.fn is not None and e.fn.__name__ == 'open_reply']
        self.assertEqual(len(reply_openers), 0, '回复通过点击评论展开，不再提供单独的回复按钮')
        self.assertFalse(any(c['type'] == 'button' and c['props'].get('value') == '💬'
                             for c in self.demo.config['components']))

    def test_inline_comment_reply_toggle_and_target_isolation(self):
        from src.utils import review_discussion as review
        user = auth.login('fixture', 'test1234')[2]
        first = store.save_feedback('', 5, '父评论A的独立正文', username='fixture', public=True)
        second = store.save_feedback('', 4, '父评论B的独立正文', username='fixture', public=True)
        store.reply_feedback(first, 'fixture', '已有的内联回复')
        opener = next(e for e in self.demo.fns.values() if e.fn is not None and e.fn.__name__ == 'open_detail')
        opened = opener.fn(first, False)
        self.assertTrue(opened[0])
        self.assertTrue(opened[1]['visible'])
        self.assertIn('已有的内联回复', opened[2])
        self.assertNotIn('父评论A的独立正文', opened[2])
        closed = opener.fn(first, True)
        self.assertFalse(closed[0])
        self.assertFalse(closed[1]['visible'])
        self.assertTrue(opener.fn(first, False)[1]['visible'])
        renderer = next(e for e in self.demo.fns.values() if e.fn is not None and e.fn.__name__ == 'render' and e.fn.__code__.co_filename.endswith('review_discussion.py'))
        record = store.get_feedback_detail(first)
        initial = renderer.fn([record], user)
        self.assertFalse(initial[5])
        self.assertFalse(initial[6]['visible'])
        refreshed = renderer.fn([record], user, first, True)
        self.assertTrue(refreshed[5])
        self.assertIn('已有的内联回复', refreshed[7])
        self.assertNotIn('value', refreshed[8], '刷新同一条评论不能清掉草稿')
        paged = renderer.fn([store.get_feedback_detail(second)], user, first, True)
        self.assertFalse(paged[5])
        self.assertEqual(paged[8], '')
        sender = next(e for e in self.demo.fns.values() if e.fn is not None and e.fn.__name__ == 'submit' and e.fn.__code__.co_filename.endswith('review_discussion.py'))
        result = sender.fn(first, user, '内联回复发布验证', {'page': 1})
        self.assertEqual(len(result), len(sender.outputs))
        self.assertIn('回复已发布', result[2])
        self.assertEqual(store.get_feedback_detail(first)['replies'][-1]['comment'], '内联回复发布验证')
        self.assertEqual(store.get_feedback_detail(second).get('replies', []), [])
        # 每个输入框都属于当前评论的折叠区，不存在列表底部的共享输入框。
        by_id = {c['id']: c for c in self.demo.config['components']}
        found = []
        def walk(node, in_thread=False, in_discussion=False):
            component = by_id.get(node.get('id'), {})
            classes = component.get('props', {}).get('elem_classes') or []
            in_thread = in_thread or 'feedback-thread' in classes
            in_discussion = in_discussion or 'feedback-inline-discussion' in classes
            if 'feedback-inline-input' in classes:
                self.assertTrue(in_thread and in_discussion)
                found.append(node['id'])
            for child in node.get('children', []):
                walk(child, in_thread, in_discussion)
        walk(self.demo.config['layout'])
        self.assertEqual(len(found), 20)

    def test_all_management_tables_keep_a_bounded_readonly_viewport(self):
        tables = [c for c in self.demo.config['components'] if c['type'] == 'dataframe']
        editor = [c for c in tables if c['props'].get('elem_id') in
                  ('route-admin-stops', 'center-route-admin-stops')]
        self.assertEqual(len(editor), 2)
        for table in editor:
            self.assertTrue(table['props']['interactive'])
            self.assertEqual(table['props']['height'], 360)
        tables = [c for c in tables if c not in editor]
        # 六处记录表格保持只读；路线站点表单允许编辑。
        self.assertEqual(len(tables), 6)
        for table in tables:
            self.assertFalse(table['props']['interactive'])
            self.assertEqual(table['props']['height'], 360)
            self.assertIn('stable-dataframe', table['props']['elem_classes'])

    def test_spot_summary_events_and_arity(self):
        """汇总增加活动推送入口，既有整块刷新事件的输出契约保持不变。

        汇总走 .then 自成一条一进一出的事件，正是为了不改那些元数 ——
        本项目多一件是静默丢弃/错位，少一件才报错，所以这里两句都要钉。
        """
        from src.utils.review_discussion import spot_summary_html
        events=[e for e in self.demo.fns.values()
                if e.fn is not None and e.fn.__name__=='refresh_spot_summary']
        self.assertEqual(len(events),5,'汇总刷新口应有 5 个：切景点 + 发表 + 两条 select + 活动通知')
        activity = [event for event in events if event.targets[0][1] == 'input']
        self.assertEqual(len(activity), 1)
        self.assertEqual(self.demo.blocks[activity[0].targets[0][0]].elem_id, 'review-activity-signal')
        for event in events:
            self.assertEqual([getattr(c,'elem_id',None) for c in event.outputs],
                             ['visitor-spot-summary'])
            self.assertEqual([getattr(c,'elem_id',None) for c in event.inputs],
                             ['visitor-spot-pick'])
            for spot in ['天王殿','','放生池·观音岛',None]:
                self.assertIsInstance(event.fn(spot),str)
                self.assertIsInstance(spot_summary_html(spot),str)
        # 未登录时发表链走的还是那条分支，元数不受登录状态影响。
        publish=self.event('publish_spot_and_refresh')
        self.assertEqual(len(publish.fn({},5,'测试','山门')),len(publish.outputs))
        self.assertEqual(len(publish.fn(None,5,'测试','山门')),len(publish.outputs))
        refresh=self.event('_refresh_visitor_feedback')
        self.assertEqual(len(refresh.fn('山门')),len(refresh.outputs))
        # 汇总没有被并进那两条返回值里 —— 并进去就得改元数，而它该自成一条事件。
        for event in (publish,refresh):
            self.assertNotIn('visitor-spot-summary',
                             [getattr(c,'elem_id',None) for c in event.outputs])

    def test_spot_summary_css_present(self):
        import re
        css=self.app._VISITOR_FEATURE_CSS
        self.assertIsNotNone(
            re.search(r'#visitor-feedback-tab \.spot-summary \{[^}]*\}',css),
            '缺少 .spot-summary 的样式规则')
        self.assertIsNotNone(
            re.search(r'#visitor-feedback-tab \.spot-summary-bar i \{[^}]*\}',css),
            '缺少分布条的填充样式')

    def test_personal_home_is_available_to_every_role_and_account_buttons_are_inside(self):
        controls = {c['props'].get('elem_id'): c for c in self.demo.config['components'] if c['props'].get('elem_id')}
        self.assertIn('personal-home-btn', controls)
        self.assertEqual(controls['personal-home-btn']['props']['value'], '')
        self.assertEqual(controls['personal-switch-user']['props']['value'], '切换用户')
        open_event = self.event('_open_personal_home')
        user = auth.login('fixture', 'test1234')[2]
        result = open_event.fn(user)
        self.assertEqual(len(result), len(open_event.outputs))
        self.assertTrue(result[0]['visible'])
        self.assertFalse(result[1]['visible'])
        self.assertIn('f***@example.com', result[2])
        self.assertNotIn('fixture@example.com', result[2])
        self.assertNotIn(auth._hash('test1234'), result[2])
        for name in ('_show_change_pwd', '_cancel_change_pwd'):
            event = self.event(name)
            self.assertEqual(len(event.fn()), len(event.outputs))

    def test_personal_preferences_save_restore_apply_and_switch_identity(self):
        from src.utils import personal_home as home
        user = auth.login('fixture', 'test1234')[2]
        save = self.event('_save_personal_preferences')
        restore = self.event('_restore_saved_preferences')
        result = save.fn(user, home.LIVE, 'zh-HK', 'zh-HK-HiuMaanNeural', 'ROUTE_002')
        self.assertEqual(len(result), len(save.outputs))
        self.assertEqual(result[2]['value'], 'zh-HK-HiuMaanNeural')
        restored = restore.fn(auth.login('fixture', 'test1234')[2])
        self.assertEqual(len(restored), len(restore.outputs))
        self.assertEqual(restored[1]['value'], 'zh-HK-HiuMaanNeural')
        self.assertEqual(restored[2]['value'], 'zh-HK')
        self.assertEqual(restored[3], 'ROUTE_002')
        self.assertIsNone(self.event('_on_avatar_change').fn(home.LIVE)[3].get('value'))
        reset = restore.fn(None)
        self.assertEqual(reset[1]['value'], 'zh-CN-XiaoxiaoNeural')
        self.assertEqual(reset[3], home.NO_ROUTE)
        rejected = save.fn(user, home.LIVE, 'zh-TW', 'zh-HK-HiuMaanNeural', home.NO_ROUTE)
        self.assertNotIn('已保存', rejected[0])
        self.assertEqual(home.preferences(user)['voice'], 'zh-HK-HiuMaanNeural')
        home.save_preferences(user, **home.default_preferences())

    def test_all_three_languages_reach_prompt_and_exact_tts_voice(self):
        for language, voice, marker in [('zh-CN', 'zh-CN-XiaoyiNeural', '简体中文'),
                                        ('zh-HK', 'zh-HK-HiuMaanNeural', '香港粵語口語'),
                                        ('zh-TW', 'zh-TW-HsiaoChenNeural', '臺灣華語')]:
            captured = []
            def answer(**kw):
                captured.append(kw['messages'][0]['content']); return '測試講解。'
            with patch.object(self.app, 'LLM_INSTANCE', SimpleNamespace(test=answer)), \
                    patch.object(self.app.TTS_INSTANCE, 'test', return_value=str(Path(self.temp.name) / 'voice.wav')) as tts:
                self.app.chat_handler('你好', [], None, voice, 'test', language=language)
            self.assertIn(marker, captured[0])
            self.assertEqual(tts.call_args.kwargs['voice'], voice)
        with patch.object(self.app, 'LLM_INSTANCE') as llm, patch.object(self.app.TTS_INSTANCE, 'test') as tts, patch.object(self.app.gr, 'Warning'):
            self.app.chat_handler('问题', [], None, 'zh-CN-XiaoyiNeural', 'test', language='zh-HK')
            self.app.chat_handler('问题', [], None, None, 'test', language='zh-CN')
            llm.test.assert_not_called(); tts.assert_not_called()

    def test_both_chat_chains_receive_language_after_existing_arguments(self):
        events = [e for e in self.demo.fns.values() if e.fn is self.app.chat_handler]
        self.assertEqual(len(events), 2)
        for event in events:
            self.assertEqual(len(event.inputs), 9)
            self.assertEqual(event.inputs[-2].elem_id, 'route-signal')
            self.assertEqual(event.inputs[-1].label, '讲解语言')

    def test_center_load_lists_only_own_persisted_records(self):
        from src.utils import personal_home as home
        user = auth.login('fixture', 'test1234')[2]
        lid = store.log_chat('个人中心完整问题', '个人中心完整讲解', username='fixture', user_id=user['id'], scenic_name='旗山万佛寺')
        store.log_chat('管理员全量内容', '不能进入本人历史', username='different')
        load = self.event('load_center')
        result = load.fn(user, home.LIVE, 'zh-CN-XiaoxiaoNeural', 'zh-CN', home.NO_ROUTE)
        self.assertEqual(len(result), len(load.outputs))
        self.assertIn(lid, result[8])
        self.assertNotIn('管理员全量内容', str(result[7]))
        self.assertFalse(result[6]['visible'])
        clear = self.event('clear_center')
        reset = clear.fn()
        self.assertEqual(len(reset), len(clear.outputs))
        self.assertEqual(reset[8], [])
        self.assertEqual(reset[13], [])

    def test_saved_voice_removed_is_reported_and_not_replaced(self):
        from src.utils import personal_home as home, avatar_voices
        user = auth.login('fixture', 'test1234')[2]
        home.save_preferences(user, home.LIVE, 'zh-CN', 'zh-CN-XiaoyiNeural', home.NO_ROUTE)
        with patch.object(home, 'voice_choices', return_value=[('晓晓', 'zh-CN-XiaoxiaoNeural')]):
            result = self.event('_restore_saved_preferences').fn(user)
        self.assertIsNone(result[1]['value'])
        self.assertIn('保存的偏好暂不可用', result[4])
        home.save_preferences(user, **home.default_preferences())

    def test_work_feedback_visibility_on_desktop_and_mobile(self):
        event = self.event('_submit')
        work_index = next(i for i, c in enumerate(event.outputs) if getattr(c, 'elem_id', None) == 'work-feedback-tab')
        for index, role in enumerate(('user', 'staff', 'admin', 'developer')):
            name = 'work_visibility_' + role
            auth.register(name, 'test1234', role=role, phone=str(13800110000 + index), email=name + '@example.com')
            for device in ('desktop', 'mobile'):
                result = event.fn(name, 'test1234', device, 'login', '', '', '')
                self.assertEqual(len(result), len(event.outputs))
                self.assertEqual(result[work_index]['visible'], role != 'user' and not (role == 'developer' and device == 'mobile'))
        logout = self.event('handle_logout')
        self.assertEqual(len(logout.fn()), len(logout.outputs))
        self.assertFalse(logout.fn()[work_index]['visible'])

    def test_work_feedback_callback_flow_and_output_contracts(self):
        users = {}
        for index, role in enumerate(('staff', 'developer')):
            name = 'work_flow_' + role
            auth.register(name, 'test1234', role=role, phone=str(13800120000 + index), email=name + '@example.com')
            users[role] = auth.login(name, 'test1234')[2]
        from src.utils import work_feedback as work
        submit = self.event('submit_ticket')
        result = submit.fn(users['staff'], '定位按钮体验', '使用体验', '希望增加清晰说明。', '全部', users['developer']['id'])
        self.assertEqual(len(result), len(submit.outputs))
        self.assertIn('已提交', result[0])
        ticket_id = work.list_tickets(users['staff'])[0]['id']
        for name, status in [('accept_ticket', '处理中'), ('resolve_ticket', '已处理')]:
            event = self.event(name)
            out = event.fn(users['developer'], ticket_id, '全部')
            self.assertEqual(len(out), len(event.outputs))
            self.assertEqual(work.get_ticket(users['staff'], ticket_id)['status'], status)
        reply = self.event('reply_ticket')
        out = reply.fn(users['staff'], ticket_id, '感谢处理。', '全部')
        self.assertEqual(len(out), len(reply.outputs))
        self.assertEqual(work.get_ticket(users['developer'], ticket_id)['messages'][-1]['content'], '感谢处理。')

    def test_work_combined_query_selection_and_clear_contracts(self):
        users = {}
        for index, role in enumerate(('staff', 'developer')):
            name = 'query_test_' + role
            auth.register(name, 'test1234', role=role, phone=str(13800130000 + index), email=name + '@example.com')
            users[role] = auth.login(name, 'test1234')[2]
        from src.utils import work_feedback as work
        ticket = work.create_ticket(users['staff'], '详情筛选测试', '使用体验', '完整反馈正文', users['developer']['id'])
        query = self.event('workspace')
        result = query.fn(users['developer'], '未接收', ticket, '使用体验', '全部时间', users['staff']['username'])
        self.assertEqual(len(result), len(query.outputs))
        self.assertEqual([r['id'] for r in result[3]], [ticket])
        self.assertIn('完整反馈正文', result[6])
        open_event = self.event('open_ticket')
        detail = open_event.fn(users['developer'], ticket)
        self.assertEqual(len(detail), len(open_event.outputs))
        self.assertTrue(detail[0]['visible'])
        self.assertIn('完整反馈正文', detail[1])
        self.assertTrue(detail[5]['interactive'])
        self.assertFalse(detail[6]['interactive'])
        excluded = query.fn(users['developer'], '已处理', ticket)
        self.assertIsNone(excluded[4]['value'])
        self.assertFalse(excluded[5]['visible'])
        self.assertEqual(excluded[6], '')
        invalid_date = query.fn(users['developer'], '全部', ticket, '全部', '自定义时间', '全部', 'bad', '')
        self.assertEqual(len(invalid_date), len(query.outputs))
        self.assertIn('YYYY-MM-DD', invalid_date[2])
        self.assertFalse(invalid_date[5]['visible'])
        # 被指向开发者的反馈，其他账号不能通过详情入口读取。
        visitor = auth.login('fixture', 'test1234')[2]
        denied = open_event.fn(visitor, ticket)
        self.assertFalse(denied[0]['visible'])
        self.assertEqual(denied[1], '')
        reset = self.event('reset_workspace')
        self.assertEqual(len(reset.fn(users['staff'])), len(reset.outputs))
        self.assertFalse(reset.fn(users['staff'])[9]['visible'])
        row_event = self.event('select_work_card')
        chosen = row_event.fn(users['developer'], ticket, [ticket])
        self.assertEqual(chosen['value'], ticket)

    def test_admin_log_images_expand_only_for_image_cells_and_clear_on_query(self):
        admin = auth.login('admin', 'admin123')[2]
        gallery = self.event('_admin_log_gallery')
        image = Path(self.temp.name) / 'log-image.png'
        image.write_bytes(b'fixture')
        state = dict(offset=20, logs=[dict(images=[str(image)]), dict(images=[])])
        for index in ([0, 2], [1, 3], [9, 3]):
            hidden = gallery.fn(state, admin, SimpleNamespace(index=index))
            self.assertFalse(hidden['visible'])
            self.assertIsNone(hidden['value'])
        # Virtualized rows report a local row index; use the displayed record number.
        shown = gallery.fn(state, admin, SimpleNamespace(index=[8, 3], row_value=[21]))
        self.assertTrue(shown['visible'])
        self.assertEqual(shown['value'], [str(image)])
        self.assertEqual(shown['selected_index'], 0)
        refreshed = self.event('_admin_log_query').fn(None, admin)
        self.assertFalse(refreshed[-1]['visible'])
        self.assertIsNone(refreshed[-1]['value'])
        component = next(c for c in self.demo.config['components']
                         if c['props'].get('elem_id') == 'admin-log-gallery')
        self.assertFalse(component['props']['visible'])
        self.assertEqual(component['props']['object_fit'], 'contain')

    def test_admin_record_edit_delete_callbacks_and_all_time_queries(self):
        from src.utils import admin_records as records
        admin = auth.login('admin', 'admin123')[2]
        visitor = auth.login('fixture', 'test1234')[2]
        chat = store.log_chat('后台编辑验证问题', '后台编辑验证回复', username='fixture', user_id=visitor['id'])
        suggestion = store.save_feedback(chat, 4, '后台产品建议维护验证', username='fixture')
        chat_query = self.event('_admin_log_query')
        with self.assertRaises(PermissionError): chat_query.fn(7, visitor)
        logs = chat_query.fn(0, admin)
        self.assertEqual(logs[3]['days'], 0)
        original = records.get_record(admin, 'chat', chat)
        save = self.event('save_chat')
        result = save.fn(admin, chat, records.revision(original), logs[3], '修改后的完整提问', '修改后的完整回答', 'ok', '')
        self.assertEqual(len(result), len(save.outputs))
        self.assertIn('保存修改', result[0])
        updated = records.get_record(admin, 'chat', chat)
        self.assertEqual(updated['assistant_reply'], '修改后的完整回答')
        picker = next(e for e in self.demo.fns.values() if e.fn is not None and e.fn.__name__ == 'refresh_choices' and e.outputs[0].elem_id == 'admin-chat-select')
        refreshed = picker.fn(admin, result[4], chat)
        self.assertEqual(refreshed[0]['value'], chat)
        self.assertTrue(refreshed[1]['visible'])
        self.assertIn('修改后的完整回答', refreshed[5])
        row_picker = next(e for e in self.demo.fns.values() if e.fn is not None and e.fn.__name__ == 'pick_record' and e.outputs[0].elem_id == 'admin-chat-select')
        sorted_state = dict(logs=[dict(id='first'), dict(id=chat)], offset=15)
        picked = row_picker.fn(admin, sorted_state, SimpleNamespace(index=(0, 2), row_value=[17, 'sorted row']))
        self.assertEqual(picked['value'], chat)
        remove = self.event('delete_chat')
        result = remove.fn(admin, chat, records.revision(updated), result[4])
        self.assertEqual(len(result), len(remove.outputs))
        self.assertIn('删除', result[0])
        self.assertFalse(any(r['id'] == chat for r in result[4]['logs']))
        self.assertEqual(picker.fn(admin, result[4], chat)[0]['value'], '')
        feedback_query = self.event('_fb_refresh')
        state = feedback_query.fn(admin, 0)[3]
        self.assertEqual(state['days'], 0)
        row = records.get_record(admin, 'feedback', suggestion)
        save = self.event('save_suggestion')
        result = save.fn(admin, suggestion, records.revision(row), state, 2, '完整修改后的产品建议')
        self.assertEqual(len(result), len(save.outputs))
        self.assertEqual(records.get_record(admin, 'feedback', suggestion)['rating'], 2)
        row = records.get_record(admin, 'feedback', suggestion)
        remove = self.event('delete_suggestion')
        result = remove.fn(admin, suggestion, records.revision(row), result[4])
        self.assertEqual(len(result), len(remove.outputs))
        self.assertIn('删除', result[0])
        self.assertFalse(any(r['id'] == suggestion for r in result[4]['items']))

    def test_usage_feedback_callbacks_reject_visitors_reading_internal_data(self):
        user = auth.login('fixture', 'test1234')[2]
        for name, args in [('_fb_refresh', (user,)), ('_analysis_time_refresh', (30, user)),
                           ('_on_admin_tab_select', (user,)), ('_on_ops_tab_select', (None, user))]:
            with self.assertRaises(PermissionError, msg=name):
                self.event(name).fn(*args)

    def test_switch_user_clears_credentials_and_comment_drafts(self):
        event = self.event('handle_logout')
        result = event.fn()
        self.assertEqual(len(result), len(event.outputs))
        self.assertEqual(result[-2:], ('', ''))
        reset = self.event('_reset_frontend_panels')
        self.assertEqual(len(reset.fn()), len(reset.outputs))

    def test_password_change_returns_to_personal_home_and_updates_only_own_account(self):
        user = auth.login('fixture', 'test1234')[2]
        event = self.event('_submit_change_pwd')
        result = event.fn(user, 'test1234', 'test5678', 'test5678')
        self.assertEqual(len(result), len(event.outputs))
        self.assertIn('密码修改成功', result[-1])
        self.assertTrue(auth.login('fixture', 'test5678')[0])
        self.assertFalse(auth.login('fixture', 'test1234')[0])
        self.assertTrue(auth.change_password('fixture', 'test5678', 'test1234')[0])


    def test_product_suggestion_form_is_only_inside_personal_center(self):
        controls = {c['id']: c for c in self.demo.config['components']}
        paths = {}
        def walk(node, ancestors):
            component = controls.get(node.get('id'), {})
            elem_id = component.get('props', {}).get('elem_id')
            if elem_id:
                paths[elem_id] = ancestors
            for child in node.get('children', []):
                walk(child, ancestors + ([elem_id] if elem_id else []))
        walk(self.demo.config['layout'], [])
        for key in ('personal-product-suggestion', 'product-suggestion-rating',
                    'product-suggestion-comment', 'product-suggestion-submit', 'product-suggestion-result'):
            self.assertIn('personal-home', paths[key])
            self.assertNotIn('main-tabs', paths[key])
        self.assertNotIn('guide-feedback', paths)
        for component in controls.values():
            for key in ('label', 'value', 'info', 'placeholder'):
                self.assertNotIn('使用' + '建议', str(component.get('props', {}).get(key, '')))
        clear = next(e for e in self.demo.fns.values() if e.fn and
                     [getattr(o, 'elem_id', None) for o in e.outputs] ==
                     ['personal-product-suggestion', 'product-suggestion-rating',
                      'product-suggestion-comment', 'product-suggestion-result'])
        reset = clear.fn()
        self.assertEqual(reset[1:], (None, '', ''))
        self.assertFalse(reset[0]['open'])

    def test_product_suggestion_submission_refreshes_own_records(self):
        from src.utils import personal_home as home
        user = auth.login('fixture', 'test1234')[2]
        marker = '个人中心产品建议测试：希望增加字体大小设置。'
        event = self.event('submit_feedback')
        saved = event.fn(4, marker, user)
        self.assertEqual(len(saved), len(event.outputs))
        self.assertIn('感谢您的产品建议', saved[0])
        self.assertEqual([o.elem_id for o in event.outputs],
                         ['product-suggestion-result', 'product-suggestion-rating', 'product-suggestion-comment'])
        refresh = self.event('refresh_product_suggestions')
        result = refresh.fn(user)
        self.assertEqual(len(result), len(refresh.outputs))
        self.assertIn(marker[:45], str(result[0]))
        owned = next(r for r in home.feedback_records(user) if r.get('comment') == marker)
        self.assertEqual(owned['category'], '产品建议')
        self.assertFalse(owned['public'])
        self.assertIn('产品建议', home.feedback_detail(user, owned['record_key']))
        self.assertFalse(any(r.get('comment') == marker for r in store.get_public_feedback()))

    def test_digital_guide_suggestion_is_saved_privately(self):
        user = auth.login('fixture', 'test1234')[2]
        marker = '产品建议验证：不能公开出现在评论区。'
        result = self.app.submit_feedback(2, marker, user)
        self.assertIn('感谢', result[0])
        self.assertTrue(any(r.get('comment') == marker and not r.get('public') for r in store._load_json('feedback.json')))
        self.assertFalse(any(r.get('comment') == marker for r in store.get_public_feedback()))

    def test_visitors_cannot_promote_themselves_or_create_backstage_accounts(self):
        visitor = auth.login('fixture', 'test1234')[2]
        for name, args in [('_admin_set_role', ('fixture', 'developer', visitor)),
                           ('_admin_add_user', ('illegal_dev', 'test1234', '13800880000', 'illegal@example.com', 'developer', visitor)),
                           ('_admin_ban', ('admin', visitor)), ('_admin_unban', ('admin', visitor)),
                           ('_admin_cleanup', (visitor,))]:
            with self.assertRaises(PermissionError, msg=name):
                self.event(name).fn(*args)
        self.assertEqual(auth._load()['fixture']['role'], 'user')
        self.assertNotIn('illegal_dev', auth._load())

    def test_comment_moderation_callbacks_and_authorization(self):
        from src.utils import review_moderation as moderation
        auth.register('moderation_user', 'test1234', phone='13800000871', email='moderation_user@example.com')
        auth.register('moderation_admin', 'test1234', role='admin', phone='13800000872', email='moderation_admin@example.com')
        visitor = auth.login('moderation_user', 'test1234')[2]
        admin = auth.login('moderation_admin', 'test1234')[2]
        request = SimpleNamespace(client=SimpleNamespace(host='203.0.113.44'))
        fake_llm = SimpleNamespace(test=lambda **kwargs: '广告导流')
        publish = self.event('publish_and_refresh')
        self.assertEqual(len(publish.inputs), 3)  # request 由 Gradio 注入，不是浏览器自报 IP 输入框。
        with patch.object(self.app, 'LLM_INSTANCE', fake_llm):
            result = publish.fn(visitor, 4, '天王殿附近的服务体验需要改善。', request)
        self.assertEqual(len(result), len(publish.outputs))
        self.assertEqual(result[0], moderation.PENDING_MESSAGE)
        record = next(r for r in moderation.list_records(admin) if r['username'] == 'moderation_user')
        self.assertEqual(record['ip'], '203.0.113.44')
        self.assertIsNone(store.get_feedback_detail(record['id']))
        load = self.event('moderation_load')
        shown = load.fn(admin, '待审核', 1, record['id'])
        self.assertEqual(len(shown), len(load.outputs))
        self.assertTrue(shown[0]['visible'])
        self.assertIn(record['id'], str(shown[2]))
        for name, expected in [('moderation_approve', 'approved'), ('moderation_delete', 'deleted')]:
            event = self.event(name)
            result = event.fn(admin, record['id'], '待审核', 1)
            self.assertEqual(len(result), len(event.outputs))
            self.assertEqual(moderation.get_record(admin, record['id'])['status'], expected)
        result = self.event('moderation_ban').fn(admin, record['id'], '全部', 1)
        self.assertIn('封禁', result[0])
        self.assertFalse(auth.login('moderation_user', 'test1234')[0])
        for name in ('fixture', 'moderation_admin'):
            user = auth.login(name, 'test1234')[2]
            if name == 'moderation_admin':
                users = auth._load()
                users[name]['role'] = 'staff'
                auth._save(users)  # 会话仍声称 admin，服务端要以实时账号为准。
            cleared = load.fn(user, '全部', 1, record['id'])
            self.assertFalse(cleared[0]['visible'])
            self.assertEqual(cleared[2], [])
            self.assertEqual(cleared[4], '')
            reset = self.event('moderation_reset')
            self.assertEqual(len(reset.fn(user)), len(reset.outputs))

    def test_comment_moderation_is_an_independent_admin_tab(self):
        admin_ids = {c['props'].get('elem_id') for c in self._tab_descendants('游客评论审核')}
        suggestion_ids = {c['props'].get('elem_id') for c in self._tab_descendants('产品建议记录')}
        work_ids = {c['props'].get('elem_id') for c in self._tab_descendants('工作反馈')}
        self.assertIn('comment-moderation-panel', admin_ids)
        self.assertNotIn('comment-moderation-panel', suggestion_ids)
        self.assertNotIn('comment-moderation-panel', work_ids)
        self.assertIn('comment-moderation-approve', admin_ids)
        self.assertIn('comment-moderation-delete', admin_ids)
        self.assertIn('comment-moderation-ban', admin_ids)
        self.assertIn('comment-new-submit', admin_ids)
        self.assertIn('comment-edit-save', admin_ids)

    def test_spot_publication_injects_shared_model_and_request_without_changing_outputs(self):
        from src.utils import review_moderation as moderation
        auth.register('spot_moderation_user', 'test1234', phone='13800000873', email='spot_moderation_user@example.com')
        user = auth.login('spot_moderation_user', 'test1234')[2]
        request = SimpleNamespace(client=SimpleNamespace(host='203.0.113.45'))
        calls = []
        def classify(**kwargs):
            calls.append(kwargs)
            return '正常'
        event = self.event('publish_spot_and_refresh')
        self.assertEqual(len(event.inputs), 4)
        with patch.object(self.app, 'LLM_INSTANCE', SimpleNamespace(test=classify)):
            result = event.fn(user, 5, '天王殿的建筑很有特色，参观环境安静。', '天王殿', request)
        self.assertEqual(len(result), len(event.outputs))
        self.assertIn('评论已发布', result[0])
        payload = __import__('json').loads(calls[0]['messages'][0]['content'])
        self.assertEqual(payload['spot'], '天王殿')
        record = next(r for r in moderation.list_records(self._moderation_test_admin(), '全部')
                      if r['username'] == 'spot_moderation_user')
        self.assertEqual(record['ip'], '203.0.113.45')

    def _moderation_test_admin(self):
        auth.register('moderation_reader', 'test1234', role='admin', phone='13800000874', email='moderation_reader@example.com')
        return auth.login('moderation_reader', 'test1234')[2]

    def test_comment_management_callbacks_cover_legacy_crud(self):
        from src.utils import review_management as management
        auth.register('comment_crud_manager', 'test1234', role='admin', phone='13800000875', email='comment_crud_manager@example.com')
        admin = auth.login('comment_crud_manager', 'test1234')[2]
        legacy = store.save_feedback('', 4, '后台管理历史评论验证', username='fixture', public=True)
        load = self.event('moderation_load')
        listing = load.fn(admin, '全部', 1, legacy, '全部', '', legacy)
        self.assertEqual(len(listing), len(load.outputs))
        self.assertIn(legacy, str(listing[2]))
        opened = self.event('moderation_open').fn(admin, legacy)
        self.assertTrue(opened[0]['visible'])
        self.assertEqual(opened[6], '后台管理历史评论验证')
        save = self.event('management_save')
        result = save.fn(admin, legacy, opened[2], 2, '历史评论已经更新', '景点评论', '天王殿', '全部', 1)
        self.assertEqual(len(result), len(save.outputs))
        self.assertEqual(store.get_feedback_detail(legacy)['spot'], '天王殿')
        create = self.event('management_create')
        result = create.fn(admin, 5, '后台新增景区评价验证', '景区评价', None)
        self.assertEqual(len(result), len(create.outputs))
        created = next(r for r in management.list_reviews(admin) if r['comment'] == '后台新增景区评价验证')
        self.assertEqual(created['username'], 'comment_crud_manager')
        delete = self.event('moderation_delete')
        self.assertEqual(len(delete.fn(admin, legacy, '全部', 1)), len(delete.outputs))
        self.assertIsNone(store.get_feedback_detail(legacy))


if __name__=='__main__':
    if '--serve' in sys.argv:
        RequirementsTest.setUpClass()
        RequirementsTest.demo.queue().launch(server_name='127.0.0.1',server_port=7863,
            allowed_paths=[str(ROOT/'assets')])
    else:
        unittest.main(verbosity=2)

