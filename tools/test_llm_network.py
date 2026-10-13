"""Regression checks for network failures, separate from model API failures."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# Use the application's existing Windows certificate compatibility bootstrap.
bootstrap = (Path(__file__).resolve().parents[1] / 'app_sadtalker.py').read_text(encoding='utf-8-sig')
exec(compile(bootstrap.split('# 2. 修复 torchvision')[0], '<ssl-bootstrap>', 'exec'))
from requests.exceptions import SSLError, ReadTimeout
from src.utils.llm_talker import LLMTalker, LLMNetworkError, _call_with_network_retry


class NetworkTests(unittest.TestCase):
    @patch('src.utils.llm_talker.time.sleep')
    @patch('src.utils.llm_talker.Generation.call')
    def test_tls_failure_does_not_try_other_models(self, call, sleep):
        call.side_effect = SSLError('TLS connection closed (EOF)')
        with self.assertRaisesRegex(LLMNetworkError, '网络'):
            LLMTalker(api_key='test-only').test([{'role': 'user', 'content': 'hello'}])
        self.assertEqual(call.call_count, 2)
        self.assertEqual([c.kwargs['model'] for c in call.call_args_list], ['qwen-flash'] * 2)

    @patch('src.utils.llm_talker.time.sleep')
    def test_transient_connection_recovers(self, sleep):
        with patch('src.utils.llm_talker.Generation.call', side_effect=[SSLError('EOF'), 'ok']) as call:
            self.assertEqual(_call_with_network_retry(call, model='qwen-flash'), 'ok')
            self.assertEqual(call.call_count, 2)

    def test_read_timeout_is_not_replayed(self):
        with patch('src.utils.llm_talker.Generation.call', side_effect=ReadTimeout()) as call:
            with self.assertRaisesRegex(LLMNetworkError, '超时'):
                _call_with_network_retry(call)
            self.assertEqual(call.call_count, 1)

    @patch('src.utils.llm_talker.MultiModalConversation.call', side_effect=SSLError('EOF'))
    @patch('src.utils.llm_talker.time.sleep')
    def test_vl_uses_same_network_guard(self, sleep, call):
        with self.assertRaises(LLMNetworkError):
            LLMTalker(api_key='test-only').test_vl([{'role': 'user', 'content': 'hello'}], [])
        self.assertEqual(call.call_count, 2)

    @patch('src.utils.llm_talker.Generation.call')
    def test_model_error_still_uses_fallback(self, call):
        call.side_effect = [
            SimpleNamespace(status_code=404, code='ModelNotFound', message='missing'),
            SimpleNamespace(status_code=200, output=SimpleNamespace(choices=[
                SimpleNamespace(message=SimpleNamespace(content='hello'))]))]
        result = LLMTalker(api_key='test-only').test([{'role': 'user', 'content': 'hello'}])
        self.assertEqual(result, 'hello')
        self.assertEqual([c.kwargs['model'] for c in call.call_args_list], ['qwen-flash', 'qwen-plus'])


if __name__ == '__main__':
    unittest.main()
