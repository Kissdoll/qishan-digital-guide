"""验证候选问题解析、当前兴趣切换、正文隔离与已有建议迁移。"""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.utils.followup_questions import split_reply, questions_from_history
from tools.clean_demo_feedback import clean


class FollowupQuestionTests(unittest.TestCase):
    def test_model_questions_are_separate_and_do_not_repeat_asked_questions(self):
        question = '山门有哪些建筑特点？'
        payload = {'interest': '仿宋建筑', 'questions': [question, '山门的榫卯有什么特点？', '山门的榫卯有什么特点？', '大雄宝殿的龙柱有哪些细节？']}
        answer, followup = split_reply('山门采用仿宋建筑风格。\n<recommended_questions>' + json.dumps(payload, ensure_ascii=False) + '</recommended_questions>', question)
        self.assertEqual(answer, '山门采用仿宋建筑风格。')
        self.assertEqual(followup['interest'], '仿宋建筑')
        self.assertEqual(len(followup['questions']), 3)
        self.assertNotIn(question, followup['questions'])
        self.assertEqual(len(set(followup['questions'])), 3)
        self.assertEqual(followup['questions'][0], '山门的榫卯有什么特点？')

    def test_missing_or_malformed_metadata_keeps_answer_and_uses_current_interest(self):
        old = [{'role': 'user', 'content': '我想了解寺院的历史文化'}]
        for response in ('五观堂有素斋。', '五观堂有素斋。<recommended_questions>{bad}', '五观堂有素斋。<recommended_questions>null</recommended_questions>'):
            answer, followup = split_reply(response, '寺里素斋有哪些特色？', old)
            self.assertEqual(answer, '五观堂有素斋。')
            self.assertEqual(followup['interest'], '美食餐饮')
            self.assertIn('五观堂和万缘斋在哪里？', followup['questions'])
            self.assertNotIn('石松古寺与万佛寺的历史有什么联系？', followup['questions'])

    def test_short_followup_uses_same_session_context(self):
        _, followup = split_reply('可以在用斋前确认安排。', '还有呢？', [{'role': 'user', 'content': '寺院素斋有哪些特色？'}])
        self.assertEqual(followup['interest'], '美食餐饮')
        self.assertNotIn('寺院素斋有哪些特色？', followup['questions'])

    def test_refresh_keeps_latest_completed_answer_and_never_reuses_an_older_one(self):
        payload = {'interest': '建筑', 'questions': ['山门的斗拱有哪些特点？']}
        history = [{'role': 'assistant', 'content': '讲解', 'followup_questions': payload},
                   {'role': 'assistant', 'kind': 'recommendations', 'content': '景点推荐'},
                   {'role': 'user', 'content': '寺院素斋在哪里？'}]
        self.assertEqual(questions_from_history(history), payload['questions'])
        history.append({'role': 'assistant', 'content': '失败'})
        self.assertEqual(questions_from_history(history), [])
        self.assertEqual(questions_from_history([]), [])
        self.assertEqual(questions_from_history([{'role': 'assistant', 'followup_questions': {'questions': None}}]), [])

    def test_prefix_migration_preserves_records_and_backs_up_original(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'feedback.json'
            original = [{'id': 'old', 'comment': '【演示反馈】希望回复更清楚', 'timestamp': '2026-10-14', 'rating': 4},
                        {'id': 'real', 'comment': '保留正文里引用的【演示反馈】文字', 'rating': 3}]
            path.write_text(json.dumps(original, ensure_ascii=False), encoding='utf-8')
            self.assertEqual(clean(directory), 1)
            expected = [dict(original[0], comment='希望回复更清楚'), original[1]]
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), expected)
            backup = next((Path(directory) / 'backups').glob('*/feedback.json'))
            self.assertEqual(json.loads(backup.read_text(encoding='utf-8')), original)
            self.assertEqual(clean(directory), 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
