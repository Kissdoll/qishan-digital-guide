"""Run in the sadtalker environment; --serve starts an isolated UI fixture on 7863."""
import sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from src.utils import user_auth as auth, data_store as store, recommendation as rec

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
                         ['景点分时热度','运营概况','多维度游客画像','用户画像','反馈趋势分析'])
        self.assertEqual(subsections('后台管理'),
                         ['景点图片与介绍','对话记录','游客反馈记录','形象与音色管理','用户管理'])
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
        self.assertIn(fid,ids(store.get_public_feedback()))
        self.assertIn(fid,ids(store.get_public_feedback('')))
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
        self.assertEqual(top[:5],['AI 数字导游','景区地图','游览偏好','游客反馈','运营数据'])
        self.assertIn('后台管理',top)
        self.assertEqual(self._tabs_with('全站评价'),['全站评价','景点评论'])
        from src.utils.public_reviews import publish_review, public_feedback_page
        store.save_feedback('private',3,'old private comment')
        publish_review({'username':'fixture'},5,'<script>test</script>')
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

    def test_spot_summary_merges_both_sources(self):
        """汇总 = 公开评论 + 聊天里打的星，两路合并算均分与分布。"""
        spot='测试汇总景点'
        store.save_feedback('',5,'很好',username='fixture',public=True,spot=spot)
        lid=store.log_chat('问','答',spot=spot)
        store.save_feedback(lid,4,'')
        data=store.get_spot_feedback_summary(spot)
        self.assertEqual(data['review_count'],1)
        self.assertEqual(data['rating_count'],1)
        self.assertEqual(data['total'],2)
        self.assertEqual(data['avg'],4.5)
        self.assertEqual(data['distribution']['5'],1)
        self.assertEqual(data['distribution']['4'],1)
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
        self.assertEqual(store.get_spot_feedback_summary(spot)['rating_count'],1)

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
        self.assertNotIn('visitor-spot-summary',elem_ids('全站评价'))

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

if __name__=='__main__':
    if '--serve' in sys.argv:
        RequirementsTest.setUpClass()
        RequirementsTest.demo.queue().launch(server_name='127.0.0.1',server_port=7863,
            allowed_paths=[str(ROOT/'assets')])
    else:
        unittest.main(verbosity=2)

