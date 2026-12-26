import os
import time
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication


class PageSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _process(self, ms=80):
        end = time.monotonic() + ms / 1000.0
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)

    def test_theme_package_and_lazy_maker(self):
        import src.core.theme as theme
        from src.core.theme import palette, manager, open_theme_maker, to_color, LAYOUT
        self.assertTrue(callable(palette))
        self.assertIsNotNone(manager)
        self.assertIn('card_padding', LAYOUT)
        self.assertIsInstance(to_color('#ffffff'), object)
        self.assertIn('page_bg', palette())
        maker = open_theme_maker()
        self.assertEqual(type(maker).__name__, 'ThemeMaker')
        maker.close()

    def test_lazy_tab_and_after_paint(self):
        from src.gui.design import LazyTab, after_paint
        from PySide6.QtWidgets import QWidget
        calls = []
        tab = LazyTab(lambda: QWidget())
        self.assertFalse(tab.built)
        tab.ensure()
        tab.ensure()
        self.assertTrue(tab.built)
        self.assertEqual(tab.count(), 1)
        after_paint(lambda: calls.append('a'))
        after_paint(lambda: calls.append('b'))
        self._process(40)
        self.assertEqual(calls, ['a', 'b'])

    def test_lan_bridge_pair_downloads_theme_and_devices(self):
        import json
        import tempfile
        import types
        import urllib.error
        import urllib.request
        from src.core.lan_bridge import LanBridge

        class Item:
            def __init__(self, item_id):
                self.id, self.game_name, self.category, self.source = item_id, 'Some Game', 'minerva', 'Minerva'
                self.progress, self.total_bytes, self.downloaded_bytes = 12.5, 1000, 125
                self.speed_down_kbps, self.error, self.note, self.file_name = 55.5, '', '', ''
                self.state = types.SimpleNamespace(value='Downloading')

        class Manager:
            def __init__(self):
                self.items = [Item('item1')]
                self.calls = []
            def items_in_order(self):
                return self.items
            def get(self, item_id):
                return next((i for i in self.items if i.id == item_id), None)
            def add(self, *args, **kwargs):
                self.calls.append(('add', args, kwargs))
                return 'added'
            def add_http(self, *args, **kwargs):
                self.calls.append(('http', args, kwargs))
                return 'http'
            def pause(self, item_id):
                self.calls.append(('pause', item_id))

        theme = {'preset': 'ocean', 'mode': 'Dark'}
        manager = Manager()
        bridge = LanBridge(
            manager,
            get_theme=lambda: {'theme_preset': theme['preset'], 'theme_mode': theme['mode']},
            set_theme=lambda preset, mode: (theme.update(preset=preset, mode=mode) or True),
            host='127.0.0.1', port=0, discovery_port=0, config_dir=tempfile.mkdtemp(),
        )
        self.assertTrue(bridge.start())
        base = f'http://127.0.0.1:{bridge._server.server_address[1]}'

        def call(path, method='GET', body=None, token=None):
            headers = {'Content-Type': 'application/json'}
            if token:
                headers['X-Pira-Token'] = token
            data = json.dumps(body).encode() if body is not None else None
            req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=5) as resp:
                    return resp.status, json.loads(resp.read())
            except urllib.error.HTTPError as exc:
                return exc.code, json.loads(exc.read())

        try:
            self.assertEqual(call('/api/downloads')[0], 401)
            self.assertTrue(call('/api/ping')[1]['ok'])
            status, paired = call('/api/pair', 'POST', {
                'code': bridge.state.current_code(), 'device_id': 'dev1', 'device_name': 'Pixel',
            })
            self.assertEqual(status, 200)
            token = paired['token']
            self.assertEqual(call('/api/downloads', token=token)[1]['items'][0]['kind'], 'Minerva ROM')
            self.assertEqual(call('/api/downloads', 'POST', {
                'title': 'ROM', 'torrent_file': 'Some.torrent', 'source': 'Minerva Myrient',
                'category': 'minerva', 'console': 'NES', 'file_id': 7,
            }, token)[1]['id'], 'added')
            self.assertEqual(call('/api/downloads', 'POST', {'title': 'Clip', 'url': 'https://example.com/a.mp3'}, token)[1]['id'], 'http')
            self.assertEqual(call('/api/downloads/item1/pause', 'POST', {}, token), (200, {'ok': True}))
            self.assertEqual(call('/api/settings/theme', 'POST', {'theme_preset': 'XMB', 'theme_mode': 'light'}, token), (200, {'ok': True}))
            self.assertEqual(call('/api/settings', token=token)[1]['theme_preset'], 'XMB')
            self.assertEqual(call('/api/devices', token=token)[1]['devices'], [{'id': 'dev1', 'name': 'Pixel'}])
            self.assertEqual(manager.calls[-1], ('pause', 'item1'))
        finally:
            bridge.shutdown()

    def test_provider_kit_helpers(self):
        from src.core.tv.anime.providers import provider_kit as kit
        series = {'mode': 'offset', 'offset': 2}
        self.assertEqual(kit.provider_episode(3, series), 5)
        self.assertEqual(kit.provider_episode(3, {'mode': 'standard', 'offset': 1}), 3)
        payload = kit.watch_payload(12, 3, 'sub', 5, [{'url': 'x'}], title='T')
        self.assertEqual(payload['providerEpisode'], 5)
        self.assertEqual(payload['title'], 'T')
        eps = kit.build_episode_lists_all(12, [{'number': 1, 'title': 'One'}, {'number': 2}], {}, 'demo')
        self.assertEqual([e['id'] for e in eps['sub']], ['watch/demo/12/sub/demo-1', 'watch/demo/12/sub/demo-2'])
        self.assertEqual(len(eps['dub']), 2)

    def test_main_window_pages_theme_locale_and_shutdown(self):
        import src.core.worker as worker
        from src.core.config import settings
        from src.core.translations import locale_signal
        from src.core.theme import manager
        with patch.object(worker, 'submit', lambda *a, **k: 0), \
                patch.object(worker, 'spawn', lambda *a, **k: None):
            import src.gui.main_window as mw
            flags = [(flag, getattr(settings, flag)) for _attr, flag, *_rest in mw.MainWindow._OPTIONAL_PAGES]
            window = None
            try:
                for _attr, flag, *_rest in mw.MainWindow._OPTIONAL_PAGES:
                    setattr(settings, flag, True)
                window = mw.MainWindow()
                window._sync_optional_pages()
                mw._PageOpQueue._GAP_MS = 0
                pages = window._ordered_pages()
                self.assertGreaterEqual(len(pages), 8)
                for page in pages:
                    window.switchTo(page)
                    for _ in range(30):
                        self.app.processEvents()
                        if not isinstance(page, mw.LazyPage) or page.page is not None:
                            break
                        time.sleep(0.005)
                    if isinstance(page, mw.LazyPage):
                        self.assertIsNotNone(page.page, f'{page.objectName()} did not build')
                manager.set_text_color_for_id('__smoke__', '#ffffff')
                manager.clear_tr_color_overrides()
                locale_signal.request()
                self._process(120)
                manager.notify_accent_changed()
                self._process(120)
            finally:
                if window is not None:
                    window._force_quit = True
                    window.close()
                    self._process(120)
                    window.deleteLater()
                    self.app.processEvents()
                for flag, value in flags:
                    setattr(settings, flag, value)


if __name__ == '__main__':
    unittest.main()
