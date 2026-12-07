"""Operations analysis: real report data, permission checks and Qwen contract."""
import json
import copy
import unittest
from unittest.mock import Mock

from tools import test_scenic_sites as fixtures
from src.utils import operations_ai as ai, scenic_sites as sites, scenic_admin
from src.utils import data_store as store, user_auth as auth, user_profile


class OperationsAITests(unittest.TestCase):
    setUp = fixtures.ScenicSitesTests.setUp

    def llm(self, answer='建议结合高峰小时安排现场引导。'):
        return Mock(default_model='qwen-flash', test=Mock(return_value=answer))

    def heat(self):
        scenic_admin.HEAT_FILE.write_text(json.dumps([
            dict(date='2026-10-01', spot='山门', hour=8, visits=3),
            dict(date='2026-10-02', spot='山门', hour=9, visits=7),
            dict(date='2026-10-02', spot='山门', hour=22, visits=99),
            dict(date='2026-10-02', spot='未知地点', hour=9, visits=99),
        ]), encoding='utf-8')

    def test_heat_matches_report_range_spots_and_hours(self):
        self.heat()
        snapshot = ai.report_snapshot(ai.REPORTS[0], dict(preset='自定义', start='2026-10-02', end='2026-10-02'))
        self.assertEqual(snapshot['samples'], 7)
        self.assertEqual(snapshot['hourly_totals'], {'9:00': 7})
        self.assertIn('合成', snapshot['source'])

    def test_existing_qwen_model_receives_report_and_simulated_label(self):
        self.heat()
        llm = self.llm()
        result = ai.analyze_report(self.users['staff'], ai.REPORTS[0], llm)
        self.assertIn(ai.REPORTS[0], result)
        kwargs = llm.test.call_args.kwargs
        self.assertEqual(kwargs['model'], 'qwen-flash')
        snapshot = json.loads(kwargs['messages'][0]['content'])
        self.assertEqual(snapshot['samples'], 10)
        self.assertIn('合成', snapshot['source'])

    def test_empty_report_does_not_request_model_or_invent_analysis(self):
        llm = self.llm()
        result = ai.analyze_report(self.users['staff'], ai.REPORTS[0], llm)
        self.assertIn('暂无', result)
        llm.test.assert_not_called()

    def test_unauthorized_forged_and_banned_accounts_cannot_analyze(self):
        self.heat()
        llm = self.llm()
        for user in (None, self.users['admin'], dict(self.users['user'], role='developer')):
            with self.assertRaises(PermissionError):
                ai.analyze_report(user, ai.REPORTS[0], llm)
        auth.ban_user(self.users['staff']['username'])
        with self.assertRaises(PermissionError):
            ai.analyze_report(self.users['staff'], ai.REPORTS[0], llm)
        llm.test.assert_not_called()

    def test_revocation_while_model_is_running_discards_result(self):
        self.heat()
        llm = self.llm()
        def revoke(**kwargs):
            auth.ban_user(self.users['staff']['username'])
            return 'stale result'
        llm.test.side_effect = revoke
        with self.assertRaises(PermissionError):
            ai.analyze_report(self.users['staff'], ai.REPORTS[0], llm)

    def test_service_switch_while_model_is_running_discards_result(self):
        self.heat()
        llm = self.llm()
        def switch(**kwargs):
            sites.activate_site(self.users['developer'], sites.CAMPUS_ID)
            return 'old scenic report'
        llm.test.side_effect = switch
        with self.assertRaises(PermissionError):
            ai.analyze_report(self.users['staff'], ai.REPORTS[0], llm)

    def test_another_scenic_area_does_not_receive_temple_heat_data(self):
        self.heat()
        sites.activate_site(self.users['developer'], sites.CAMPUS_ID)
        llm = self.llm()
        self.assertIn('暂无', ai.analyze_report(self.users['staff'], ai.REPORTS[0], llm))
        llm.test.assert_not_called()

    def test_feedback_range_and_excerpts_exclude_account_identifiers(self):
        store._save_json('feedback.json', [
            dict(id='secret-id', username='private-user', rating=1, comment='定位使用不方便', timestamp='2026-10-01 10:00:00'),
            dict(id='later', username='another-user', rating=5, comment='很好', timestamp='2026-10-02 10:00:00'),
        ])
        snapshot = ai.report_snapshot(ai.REPORTS[4], feedback_range=dict(preset='自定义', start='2026-10-01', end='2026-10-01'))
        self.assertEqual(snapshot['samples'], 1)
        self.assertNotIn('private-user', json.dumps(snapshot))
        self.assertNotIn('secret-id', json.dumps(snapshot))
        self.assertEqual(snapshot['stats']['pain_points'][0]['comment'], '定位使用不方便')

    def test_selected_user_summary_is_scoped_and_excludes_account_name(self):
        user_profile._save_all({'first': dict(question_count=3, category_counts={'建筑': 3}, summary='建筑爱好者'),
                                'second': dict(question_count=9, category_counts={'摄影': 9})})
        snapshot = ai.report_snapshot(ai.REPORTS[3], selected_user='first')
        self.assertEqual(snapshot['samples'], 3)
        self.assertEqual(snapshot['category_counts'], {'建筑': 3})
        self.assertNotIn('first', json.dumps(snapshot))

    def test_global_profile_follows_selected_dates(self):
        store._save_json('chat_logs.json', [
            dict(date='2026-10-01', timestamp='2026-10-01 10:00:00', user_message='山门建筑', username='first'),
            dict(date='2026-10-02', timestamp='2026-10-02 10:00:00', user_message='天王殿', username='second'),
        ])
        snapshot = ai.report_snapshot(ai.REPORTS[2], profile_range=dict(preset='自定义', start='2026-10-01', end='2026-10-01'))
        self.assertEqual(snapshot['samples'], 1)

    def test_chat_analysis_uses_the_unfiltered_dashboard_scope(self):
        store._save_json('chat_logs.json', [dict(date='2026-10-01', user_message='山门', status='ok')])
        snapshot = ai.report_snapshot(ai.REPORTS[1])
        self.assertEqual(snapshot['samples'], 1)
        self.assertEqual(snapshot['stats']['top_questions'][0]['n'], 1)

    def test_invalid_report_and_empty_model_response_are_not_success(self):
        with self.assertRaises(ValueError):
            ai.analyze_report(self.users['staff'], 'not a report', self.llm())
        self.heat()
        with self.assertRaises(RuntimeError):
            ai.analyze_report(self.users['staff'], ai.REPORTS[0], self.llm(''))

    def test_followup_sends_original_report_and_previous_conversation(self):
        self.heat()
        session = ai.new_conversation(self.users['staff'], ai.REPORTS[0])
        session = ai.initial_analysis(self.users['staff'], session, self.llm('第一轮分析'))
        llm = self.llm('安排两名引导人员，先小规模验证。')
        updated = ai.follow_up(self.users['staff'], session, '刚才说的高峰怎么安排人手？', llm)
        sent = llm.test.call_args.kwargs['messages']
        self.assertEqual(json.loads(sent[0]['content'])['samples'], 10)
        self.assertIn('第一轮分析', sent[1]['content'])
        self.assertEqual(sent[-1]['content'], '刚才说的高峰怎么安排人手？')
        self.assertEqual([row['role'] for row in updated['messages']], ['assistant', 'user', 'assistant'])
        self.assertEqual(len(session['messages']), 1)

    def test_followup_keeps_the_snapshot_that_was_actually_analyzed(self):
        self.heat()
        session = ai.new_conversation(self.users['staff'], ai.REPORTS[0])
        scenic_admin.HEAT_FILE.write_text('[]', encoding='utf-8')
        llm = self.llm()
        ai.follow_up(self.users['staff'], session, '统计口径是什么？', llm)
        sent = json.loads(llm.test.call_args.kwargs['messages'][0]['content'])
        self.assertEqual(sent['samples'], 10)

    def test_followup_cannot_reuse_another_accounts_session(self):
        self.heat()
        session = ai.new_conversation(self.users['staff'], ai.REPORTS[0])
        llm = self.llm()
        with self.assertRaises(PermissionError):
            ai.follow_up(self.users['developer'], session, '继续解释', llm)
        llm.test.assert_not_called()

    def test_followup_rejects_empty_and_oversized_questions_before_api_call(self):
        session = ai.new_conversation(self.users['staff'], ai.REPORTS[0])
        llm = self.llm()
        for text in ('', '   ', '字' * (ai.MAX_QUESTION + 1)):
            with self.assertRaises(ValueError):
                ai.follow_up(self.users['staff'], session, text, llm)
        llm.test.assert_not_called()

    def test_failed_followup_leaves_successful_history_intact_for_retry(self):
        session = ai.new_conversation(self.users['staff'], ai.REPORTS[0])
        session = ai.initial_analysis(self.users['staff'], session, self.llm())
        original = copy.deepcopy(session)
        llm = self.llm()
        llm.test.side_effect = RuntimeError('temporary network failure')
        with self.assertRaises(RuntimeError):
            ai.follow_up(self.users['staff'], session, '请继续解释', llm)
        self.assertEqual(session, original)

    def test_empty_report_can_still_answer_methodology_questions(self):
        session = ai.new_conversation(self.users['staff'], ai.REPORTS[0])
        llm = self.llm('可以先收集合规的匿名小时统计。')
        session = ai.initial_analysis(self.users['staff'], session, llm)
        llm.test.assert_not_called()
        updated = ai.follow_up(self.users['staff'], session, '以后应该怎样收集统计？', llm)
        self.assertEqual(updated['messages'][-1]['content'], '可以先收集合规的匿名小时统计。')

    def test_followup_revalidates_permission_after_request(self):
        session = ai.new_conversation(self.users['staff'], ai.REPORTS[0])
        llm = self.llm()
        def revoke(**kwargs):
            auth.ban_user(self.users['staff']['username'])
            return 'result after revocation'
        llm.test.side_effect = revoke
        with self.assertRaises(PermissionError):
            ai.follow_up(self.users['staff'], session, '继续分析', llm)

    def test_long_conversation_has_bounded_model_context(self):
        session = ai.new_conversation(self.users['staff'], ai.REPORTS[0])
        session['messages'] = [dict(role=role, content=str(i)) for i in range(30)
                               for role in ('user', 'assistant')]
        llm = self.llm()
        updated = ai.follow_up(self.users['staff'], session, '当前问题', llm)
        self.assertEqual(len(llm.test.call_args.kwargs['messages']), ai.MODEL_HISTORY + 2)
        self.assertEqual(len(updated['messages']), ai.DISPLAY_HISTORY)


if __name__ == '__main__':
    unittest.main()
