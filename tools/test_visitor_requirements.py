"""Run in the sadtalker environment; --serve starts an isolated UI fixture on 7863."""
import sys, tempfile, unittest, re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from src.utils import user_auth as auth, data_store as store, recommendation as rec

# 角色 → 桌面上两个后台顶层页签该不该出现。**独立于 src 写在这里**：从
# user_auth.ROLES 反推的话，把某个角色的 ops 从 False 改成 True 这类错误会跟着
# 一起变，用例永远是绿的。
WANTED_TABS = {
    'developer': {'运营数据': True,  '后台管理': True},   # 全部板块
    'admin':     {'运营数据': False, '后台管理': True},   # 前台四板块 + 后台管理
    'staff':     {'运营数据': True,  '后台管理': False},  # 前台四板块 + 运营数据
    'user':      {'运营数据': False, '后台管理': False},  # 前台四板块
}

class RequirementsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import app_sadtalker as app
        from src.utils import user_profile, avatar_voices
        cls.app=app
        cls.temp=tempfile.TemporaryDirectory(prefix='visitor-test-')
        cls.addClassCleanup(cls.temp.cleanup)
        replacements=[(auth,'AUTH_FILE',str(Path(cls.temp.name)/'users.json')),
                      (store,'DATA_DIR',cls.temp.name), (user_profile,'DATA_DIR',cls.temp.name),
                      (avatar_voices,'FILE',Path(cls.temp.name)/'voices.json'),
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
        for pref in rec.VISIT_PREFERENCES:
            rid=pref['route_id']
            result=sync.fn(rid,'山门','')
            self.assertEqual(len(result),len(sync.outputs))
            self.assertEqual(result[5]['value'],rid)
            self.assertIn(pref['title'],result[0])
            self.assertEqual(select.fn(rid,'山门','')[2],rid)
        self.assertIsNone(sync.fn('','山门','')[5]['value'])
        self.assertEqual(select.fn(None,'山门','')[2],'')
        # 「清空选择」发的是 NO_ROUTE 哨兵。两个界面都要回到「什么都没选」，
        # 但哨兵本身不能被当成一条路线写回单选列表。
        cleared=sync.fn(rec.NO_ROUTE,'山门','')
        self.assertIsNone(cleared[5]['value'])
        self.assertEqual(cleared[0],'')
        for card in cleared[1:5]:
            self.assertEqual(card['variant'],'secondary')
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

    def test_preference_surfaces_are_identical(self):
        """浮层四张卡 / 标签页单选 / 那张卡的 ::after 文案，三者必须逐项一致。

        这是「登录后的浮层与第三板块完全统一（顺序、内容、用户选择）」的机器判据。
        三份数据分别落在：gr.Button 的构造顺序、gr.Radio 的 choices、_ROUTE_CSS 里
        **手写死**的 #rt-card-N::after —— 前两份由 VISIT_PREFERENCES 现算，第三份
        是硬编码，任何一边单独改了都只有一条测试会响，页面上一律看不出来。
        """
        import re
        components=self.demo.config['components']
        by_id={c['props'].get('elem_id'):c for c in components}
        prefs=rec.VISIT_PREFERENCES
        self.assertEqual([by_id['rt-card-%d'%i]['props']['value'] for i in range(1,5)],
                         [p['title'] for p in prefs], '浮层卡片顺序/文案与 VISIT_PREFERENCES 不一致')
        self.assertEqual([tuple(c) for c in by_id['visit-route-options']['props']['choices']],
                         [(p['title']+' · '+rec.visit_option_summary(p), p['route_id']) for p in prefs],
                         '游览偏好标签页的选项与 VISIT_PREFERENCES 不一致')
        css=dict(re.findall(r'#rt-card-(\d)::after \{ content: "(.*?)"; \}',
                            self.app._ROUTE_CSS, re.S))
        self.assertEqual(sorted(css), ['1','2','3','4'], '四张卡的 ::after 没能在 _ROUTE_CSS 里全部定位到')
        for i,pref in enumerate(prefs,1):
            self.assertEqual(css[str(i)],
                             '%s → %s' % (pref['subtitle'], rec.visit_option_summary(pref)),
                             '第 %d 张卡的副标题与 VISIT_PREFERENCES 漂移了' % i)
        # 「已选」那行与标签页选中的那条必须指向同一路线。
        picked=self.event('_sync_visit_surfaces').fn(prefs[0]['route_id'],'山门','')
        self.assertIn(prefs[0]['title'],picked[0])
        self.assertIn(rec.visit_option_summary(prefs[0]),picked[0])
        self.assertEqual(picked[5]['value'],prefs[0]['route_id'])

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
                         ['景点图片与介绍','对话记录','使用建议记录','形象与音色管理','用户管理'])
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
                         ['admin', 'developer', 'staff'])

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
                                     '%s 在手机上登录拿到了后台页签（%s）—— 手机版只有'
                                     '「AI 数字导游」和「景区地图」' % (role, got))
                else:
                    self.assertEqual(got, WANTED_TABS[role],
                                     '%s 登录后后台页签显隐不对：期望 %s，实际 %s'
                                     % (role, WANTED_TABS[role], got))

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
                                               ('developer', 'admin', 'staff', 'user'))]
        for label in ('角色', '新角色'):
            self.assertIn(label, dropdowns, '「用户管理」里少了「%s」下拉' % label)
            self.assertEqual([c[0] for c in dropdowns[label]['props']['choices']],
                             wanted_choices,
                             '「%s」的选项不是四档角色 —— 少一档就有人选不出来' % label)
        # 建账号那条事件真的把「角色」当输入收下了
        add = self.event('_admin_add_user')
        self.assertEqual([getattr(c, 'label', None) for c in add.inputs],
                         ['用户名', '密码', '电话号码（必填）', '邮箱（必填）', '角色', None])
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
        self.assertEqual(top[:6],['AI 数字导游','景区地图','游览偏好','游客评论区','工作反馈','运营数据'])
        self.assertIn('后台管理',top)
        self.assertEqual(self._tabs_with('景区评价'),['景区评价','景点评论'])
        from src.utils.public_reviews import publish_review, public_feedback_page
        store.save_feedback('private',3,'old private comment')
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
        """景点评分仅来自评论区，数字人使用建议独立保存。"""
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

    def test_spot_summary_events_and_arity(self):
        """四个刷新口都在，且三个整块刷新事件的元数**一件没动**。

        汇总走 .then 自成一条一进一出的事件，正是为了不改那些元数 ——
        本项目多一件是静默丢弃/错位，少一件才报错，所以这里两句都要钉。
        """
        from src.utils.review_discussion import spot_summary_html
        events=[e for e in self.demo.fns.values()
                if e.fn is not None and e.fn.__name__=='refresh_spot_summary']
        self.assertEqual(len(events),4,'汇总刷新口应有 4 个：切景点 + 发表 + 两条 select')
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
            self.assertEqual(event.inputs[-1].label, '讲解语言（文字与语音）')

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
                self.assertEqual(result[work_index]['visible'], role != 'user')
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
        result = submit.fn(users['staff'], '定位按钮体验', '使用体验', '希望增加清晰说明。', '全部')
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

    def test_usage_feedback_callbacks_reject_visitors_reading_internal_data(self):
        user = auth.login('fixture', 'test1234')[2]
        for name, args in [('_fb_refresh', (user,)), ('_feedback_report', (30, user)),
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

    def test_digital_guide_suggestion_is_saved_privately(self):
        user = auth.login('fixture', 'test1234')[2]
        marker = '使用建议验证：不能公开出现在评论区。'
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

if __name__=='__main__':
    if '--serve' in sys.argv:
        RequirementsTest.setUpClass()
        RequirementsTest.demo.queue().launch(server_name='127.0.0.1',server_port=7863,
            allowed_paths=[str(ROOT/'assets')])
    else:
        unittest.main(verbosity=2)

