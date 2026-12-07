"""Wi-Fi address selection and native-only API surface, without opening ports."""
import unittest
from unittest.mock import patch, Mock
from fastapi.testclient import TestClient
from tools.start_miniprogram_lan import choose_address, create_api


class LanTests(unittest.TestCase):
    def test_wifi_is_selected_before_ethernet_and_virtual_adapters_are_excluded(self):
        rows = [dict(IPAddress='192.168.75.1', InterfaceAlias='VMware Network Adapter'),
                dict(IPAddress='28.0.0.1', InterfaceAlias='FlClash'),
                dict(IPAddress='192.168.0.9', InterfaceAlias='Ethernet'),
                dict(IPAddress='192.168.0.200', InterfaceAlias='WLAN')]
        self.assertEqual(choose_address(rows), '192.168.0.200')

    def test_public_loopback_and_ambiguous_wifi_addresses_are_not_selected(self):
        for rows in ([dict(IPAddress='127.0.0.1', InterfaceAlias='WLAN')],
                     [dict(IPAddress='8.8.8.8', InterfaceAlias='WLAN')],
                     [dict(IPAddress='192.168.0.1', InterfaceAlias='WLAN'),
                      dict(IPAddress='192.168.0.2', InterfaceAlias='Wi-Fi')]):
            with self.assertRaises(ValueError):
                choose_address(rows)

    def test_lan_server_exposes_native_api_without_gradio_file_or_admin_routes(self):
        guide = Mock(LLM_INSTANCE=None)
        with patch.dict('sys.modules', {'app_sadtalker': guide}):
            app = create_api()
        guide.sadtalker_demo.assert_called_once()
        with TestClient(app) as client:
            self.assertEqual(client.get('/mini-api/health').json()['status'], 'ok')
            for path in ('/', '/docs', '/openapi.json', '/file=assets/scenic_map.jpg',
                         '/queue/join', '/startup-events'):
                self.assertEqual(client.get(path).status_code, 404, path)
            self.assertEqual(client.get('/mini-api/me').status_code, 401)


if __name__ == '__main__':
    unittest.main()
