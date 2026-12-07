import ast
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from src.utils import scenic_admin as scenic, avatar_voices as voices, popular_questions as popular
from src.utils.scenic_map_data import load_attractions

class ExperienceTests(unittest.TestCase):
    def test_gallery_append_cycle_delete_last(self):
        with tempfile.TemporaryDirectory() as td, patch.object(scenic,'CONTENT_FILE',Path(td)/'content.json'), patch.object(scenic,'ROOT',Path(td)), patch.object(scenic,'require_admin'):
            image=Path(td)/'new.png'; Image.new('RGB',(20,20),'blue').save(image)
            name=load_attractions()[0]['name']; original=scenic.spot_images(name)
            scenic.save_spot({'username':'fixture'},name,'多图测试景点介绍',str(image))
            scenic.save_spot({'username':'fixture'},name,'多图测试景点介绍',str(image))
            self.assertEqual(len(scenic.spot_images(name)),len(original)+2)
            self.assertEqual(scenic.image_view(name,-1)[1],len(original)+1)
            while scenic.spot_images(name): scenic.delete_spot_image({'username':'fixture'},name,0)
            self.assertIsNone(scenic.image_view(name)[0])
            self.assertIsNone(load_attractions()[0]['img'])
            self.assertTrue((Path(td)/'assets/spots/managed').exists())

    def test_voice_defaults_and_gender_validation(self):
        with tempfile.TemporaryDirectory() as td, patch.object(voices,'FILE',Path(td)/'voices.json'), patch.object(scenic,'require_admin'):
            choices,default=voices.selection('导游小翌','zh-CN-XiaoxiaoNeural')
            self.assertEqual(default,'zh-CN-YunxiNeural')
            self.assertTrue(all('男声' in label for label,_ in choices))
            with self.assertRaises(ValueError): voices.save_config({},'导游小翌','男声',['zh-CN-XiaoxiaoNeural'],'zh-CN-XiaoxiaoNeural')
            voices.save_config({},'导游小翌','男声',['zh-CN-YunjianNeural'],'zh-CN-YunjianNeural')
            self.assertEqual(voices.selection('导游小翌')[1],'zh-CN-YunjianNeural')
            voices.save_voice({},'zh-CN-YunjianNeural','zh-CN-YunyangNeural','新男声','男声')
            self.assertEqual(voices.selection('导游小翌')[1],'zh-CN-YunyangNeural')
            voices.rename_config('导游小翌','改名测试')
            self.assertEqual(voices.selection('改名测试')[1],'zh-CN-YunyangNeural')
            self.assertIsNone(voices.selection('尚未配置的新形象')[1])

    def test_popularity_is_actual_frequency(self):
        rows=[{'user_message':q} for q in ['路线怎么走？']*4+['建筑有什么特点？']*3+['素斋在哪里？']*2+['单条问题','  ', '[图片]']]
        with patch.object(popular,'_load_json',return_value=rows):
            self.assertEqual([n for _,n in popular.top_questions()],[4,3,2])

    def test_answer_published_with_video(self):
        src=(ROOT/'app_sadtalker.py').read_text(encoding='utf-8-sig')
        tree=ast.parse(src)
        fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='complete_video_reply')
        ns={'render_video_handler':lambda p:iter([({'value':'ready.mp4'},{'value':None})])}
        exec(compile(ast.Module(body=[fn],type_ignores=[]),'<fixture>','exec'),ns)
        result=list(ns['complete_video_reply']({'display':['answer'],'history':['full history']}))
        self.assertEqual(result,[({'value':'ready.mp4'},{'value':None},['answer'],['full history'])])
        self.assertIn('return _chat_out(gr.update(), chat_history_state, video=None, payload=payload)',src)
        # 板块的**构造顺序**就是页签顺序，同时决定每个板块里哪个子 Tab 是「默认选中
        # 项」—— 默认选中项不派发 select，所以必须额外挂一条自动加载（见
        # app_sadtalker.py 末尾的 ops_tab_item.select(_load_heat_panel) 与
        # admin_tab_item.select(_load_spot_panel)）。2026-10-08 把「管理后台」拆成
        # 「运营数据 + 后台管理」两个顶层页签，这七条是新的顺序；动顺序就得回头
        # 核对那两条自动加载挂对了没有，否则打开板块第一眼是空的。
        # 标记不带右括号：两个顶层页签写成 gr.TabItem("运营数据", visible=False)。
        order=['gr.TabItem("运营数据"','gr.TabItem("景点分时热度"',
               'gr.TabItem("用户画像"','gr.TabItem("后台管理"',
               'gr.TabItem("景点图片与介绍"','gr.TabItem("对话记录"',
               'gr.TabItem("产品建议记录"']
        positions=[src.index(mark) for mark in order]
        self.assertEqual(positions,sorted(positions),
                         '后台两个板块的页签顺序变了：%s'%order)

if __name__=='__main__': unittest.main(verbosity=2)
