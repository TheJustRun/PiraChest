from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from src.core import casting
from src.core.models import MusicItem
from src.core.music import player as music_player
from src.core.music import library as music_library
from src.gui.stuff import cast_ui
from src.gui.pages import music_page

_APP = QApplication.instance() or QApplication([])


def _song(key, name='Song', artist='Artist', url='https://example.test/a.mp3', provider='ytmusic'):
    s = MusicItem(provider=provider, id=key, title=name)
    s.song_name = name
    s.singers = artist
    s.download_url = url
    s.source = provider
    return s


class CastCoreTests(unittest.TestCase):
    def test_time_and_mime_helpers(self):
        self.assertEqual(casting._hms_to_ms('01:02:03'), 3723000)
        self.assertEqual(casting._ms_to_hms(3723000), '01:02:03')
        self.assertEqual(casting._mime_for('http://x/y.flac?token=1'), 'audio/flac')
        self.assertIn('A &amp; B', casting._didl('A & B', 'http://x/y.mp3', 'audio/mpeg'))

    def test_parse_device_description(self):
        xml = '''<root xmlns="urn:schemas-upnp-org:device-1-0">
          <device><friendlyName>Living Room TV</friendlyName><modelName>TV 1</modelName>
          <UDN>uuid:abc</UDN>
          <serviceList><service><serviceType>urn:schemas-upnp-org:service:AVTransport:1</serviceType>
          <controlURL>/upnp/control/av</controlURL></service>
          <service><serviceType>urn:schemas-upnp-org:service:RenderingControl:1</serviceType>
          <controlURL>rc</controlURL></service></serviceList></device></root>'''
        info = casting.parse_device_description(xml, 'http://192.168.1.5:1400/desc.xml')
        self.assertIsNotNone(info)
        self.assertEqual(info['name'], 'Living Room TV')
        self.assertEqual(info['avtransport'], 'http://192.168.1.5:1400/upnp/control/av')
        self.assertEqual(info['rendering'], 'http://192.168.1.5:1400/rc')
        self.assertEqual(info['udn'], 'uuid:abc')
        self.assertIsNone(casting.parse_device_description('<bad', 'http://x'))
        self.assertIsNone(casting.parse_device_description('<root><device/></root>', 'http://x'))

    def test_cast_client_play_status_and_volume(self):
        calls = []

        def soap(url, service, action, args, timeout=8.0):
            calls.append((url, service, action, dict(args)))
            if action == 'GetTransportInfo':
                return {'CurrentTransportState': 'PLAYING'}
            if action == 'GetPositionInfo':
                return {'RelTime': '00:01:05', 'TrackDuration': '00:03:20', 'TrackURI': 'http://x/a.mp3'}
            if action == 'GetVolume':
                return {'CurrentVolume': '42'}
            return {}

        device = {'name': 'Speaker', 'avtransport': 'http://dev/av', 'rendering': 'http://dev/rc', 'services': {}}
        client = casting.CastClient(device)
        with patch.object(casting, '_soap', side_effect=soap):
            client.play_media('http://host/a.mp3', title='A & B', mime='audio/mpeg')
            st = client.status()
            client.set_volume(150)
            self.assertEqual(client.get_volume(), 42)
        self.assertEqual(calls[0][2], 'SetAVTransportURI')
        self.assertEqual(calls[0][3]['CurrentURI'], 'http://host/a.mp3')
        self.assertIn('A &amp; B', calls[0][3]['CurrentURIMetaData'])
        self.assertEqual(calls[1][2], 'Play')
        self.assertEqual(st['state_name'], 'playing')
        self.assertEqual(st['position'], 65000)
        self.assertEqual(st['duration'], 200000)
        self.assertEqual(calls[-2][3]['DesiredVolume'], 100)

    def test_cast_server_file_range_and_remote_proxy(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'track.mp3')
            Path(path).write_bytes(b'0123456789')
            server = casting.CastServer('127.0.0.1', advertise_ip='127.0.0.1')
            seen = {}

            class Source(BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass

                def do_GET(self):
                    seen['range'] = self.headers.get('Range')
                    seen['test'] = self.headers.get('X-Test')
                    self.send_response(206)
                    self.send_header('Content-Type', 'video/mp4')
                    self.send_header('Content-Range', 'bytes 2-5/10')
                    self.send_header('Content-Length', '4')
                    self.end_headers()
                    self.wfile.write(b'2345')

            source = ThreadingHTTPServer(('127.0.0.1', 0), Source)
            threading.Thread(target=source.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True).start()
            try:
                url = server.add_file(path)
                req = urllib.request.Request(url, headers={'Range': 'bytes=2-5'})
                with urllib.request.urlopen(req, timeout=5) as resp:
                    self.assertEqual(resp.status, 206)
                    self.assertEqual(resp.headers.get('Content-Range'), 'bytes 2-5/10')
                    self.assertEqual(resp.read(), b'2345')

                remote = server.add_remote(
                    f'http://127.0.0.1:{source.server_address[1]}/live.mp4',
                    headers={'X-Test': 'yes'}, mime='video/mp4', title='Live',
                )
                req = urllib.request.Request(remote, headers={'Range': 'bytes=2-5'})
                with urllib.request.urlopen(req, timeout=5) as resp:
                    self.assertEqual(resp.status, 206)
                    self.assertEqual(resp.headers.get('Content-Type'), 'video/mp4')
                    self.assertEqual(resp.read(), b'2345')
                self.assertEqual(seen['range'], 'bytes=2-5')
                self.assertEqual(seen['test'], 'yes')
                with self.assertRaises(casting.CastError):
                    server.add_file(os.path.join(tmp, 'missing.mp3'))
            finally:
                source.shutdown()
                source.server_close()
                server.close()

    def test_cast_controller_lifecycle(self):
        media = {'kind': 'remote', 'url': 'http://source/a.mp4', 'title': 'Movie', 'headers': {'A': '1'}}
        fake_server = MagicMock()
        fake_server.add_remote.return_value = 'http://pc/media/tok/stream.mp4'
        fake_client = MagicMock()
        fake_client.name = 'TV'
        fake_client.status.return_value = {'state_name': 'playing'}

        controller = cast_ui.CastController(
            discover=lambda timeout=2.5: [{'name': 'TV'}],
            server_cls=MagicMock(return_value=fake_server),
            client_cls=MagicMock(return_value=fake_client),
        )
        states = []
        controller.state_changed.connect(lambda active, msg: states.append((active, msg)))
        ok = controller.cast({'name': 'TV'}, media)
        self.assertTrue(ok)
        self.assertTrue(controller.active)
        fake_server.add_remote.assert_called_once()
        fake_client.play_media.assert_called_once()
        self.assertEqual(fake_client.play_media.call_args.args[0], 'http://pc/media/tok/stream.mp4')
        self.assertEqual(controller.toggle_pause(), 'paused')
        fake_client.pause.assert_called_once()
        self.assertTrue(controller.set_volume(140))
        fake_client.set_volume.assert_called_with(100)
        self.assertTrue(controller.set_volume(40))
        fake_client.set_volume.assert_called_with(40)
        controller.stop()
        fake_client.stop.assert_called_once()
        fake_server.close.assert_called_once()
        self.assertFalse(controller.active)
        self.assertTrue(states[-1][0] is False)

        failing = MagicMock()
        failing.play_media.side_effect = casting.CastError('nope')
        bad_server = MagicMock()
        bad_server.add_remote.return_value = 'http://pc/x'
        c2 = cast_ui.CastController(discover=lambda **_: [], server_cls=MagicMock(return_value=bad_server),
                                    client_cls=MagicMock(return_value=failing))
        self.assertFalse(c2.cast({'name': 'TV'}, media))
        self.assertFalse(c2.active)
        bad_server.close.assert_called_once()

    def test_cast_dialog_smoke(self):
        class FakeController(cast_ui.CastController):
            def __init__(self):
                super().__init__(discover=lambda **_: [])
                self.refreshed = 0
                self.cast_calls = []

            def refresh(self, timeout=2.5):
                self.refreshed += 1

            def cast(self, device, media):
                self.cast_calls.append((device, media))
                self._set_state(True, 'Casting to ' + device['name'])
                return True

        ctrl = FakeController()
        ctrl._on_discovered(0, [{'name': 'Living Room TV', 'model': 'TV', 'host': '192.168.1.2'}])
        dlg = cast_ui.CastDialog({'kind': 'remote', 'url': 'http://x/a.mp4', 'title': 'Film'}, controller=ctrl)
        self.assertEqual(ctrl.refreshed, 1)
        self.assertEqual(dlg._list.count(), 1)
        item = dlg._list.item(0)
        dlg._on_item(item)
        self.assertEqual(len(ctrl.cast_calls), 1)
        self.assertFalse(dlg._stop_btn.isHidden())
        dlg._stop()
        self.assertTrue(dlg._pause_btn.isHidden())
        dlg.close()


class PlaylistAndSelectionTests(unittest.TestCase):
    def tearDown(self):
        music_page._clear_sel()

    def test_playlist_store_remove_songs_is_batched(self):
        with tempfile.TemporaryDirectory() as tmp:
            pl_file = os.path.join(tmp, 'playlists.json')
            with patch.object(music_player, '_PLAYLISTS_FILE', pl_file), \
                 patch.object(music_player, '_PLAYLISTS_DIR', tmp):
                store = music_player.PlaylistStore()
                pl = store.create('Mix')
                store.add_songs(pl.id, [_song('a'), _song('b'), _song('c')])
                emitted = []
                store.playlists_changed.connect(lambda: emitted.append(1))
                removed = store.remove_songs(pl.id, [_song('a'), _song('c')])
                self.assertEqual(removed, 2)
                self.assertEqual([s.key for s in store.get(pl.id).songs], [_song('b').key])
                self.assertEqual(len(emitted), 1)
                self.assertEqual(store.remove_songs(pl.id, ['missing']), 0)
                self.assertEqual(len(emitted), 1)
                self.assertEqual(store.remove_songs('nope', ['x']), 0)
                with open(pl_file, encoding='utf-8') as fh:
                    self.assertEqual(len(json.load(fh)['playlists'][0]['songs']), 1)

    def test_shift_range_and_ctrl_toggle(self):
        songs = [_song(str(i), name=f'Song {i}') for i in range(5)]
        view = SimpleNamespace(songs=lambda: songs, _sel_anchor_key=songs[2].key)
        key = 'ytmusic:2'
        self.assertTrue(music_page._sel_range(view, songs[4]))
        self.assertEqual(set(music_page._SEL), {f'ytmusic:{i}' for i in range(2, 5)})
        self.assertTrue(music_page._sel_range(view, songs[0]))
        self.assertEqual(set(music_page._SEL), {f'ytmusic:{i}' for i in range(0, 3)})
        music_page._clear_sel()
        ev = SimpleNamespace(modifiers=lambda: Qt.KeyboardModifier.ControlModifier)
        view._sel_anchor_key = '4'
        self.assertTrue(music_page._sel_click(songs[1], ev, view))
        self.assertEqual(set(music_page._SEL), {'ytmusic:1'})
        self.assertTrue(music_page._sel_click(songs[3], ev, view))
        self.assertEqual(set(music_page._SEL), {'ytmusic:1', 'ytmusic:3'})
        self.assertTrue(music_page._sel_click(songs[1], ev, view))
        self.assertEqual(set(music_page._SEL), {'ytmusic:3'})
        shift = SimpleNamespace(modifiers=lambda: Qt.KeyboardModifier.ShiftModifier)
        view._sel_anchor_key = songs[4].key
        self.assertTrue(music_page._sel_click(songs[2], shift, view))
        self.assertEqual(set(music_page._SEL), {'ytmusic:2', 'ytmusic:3', 'ytmusic:4'})

    def test_dedupe_downloads(self):
        with tempfile.TemporaryDirectory() as tmp:
            local_path = os.path.join(tmp, 'local.mp3')
            Path(local_path).write_bytes(b'x')
            songs = [
                _song('1', name='Same', artist='Artist'),
                _song('2', name='same', artist=' artist '),
                _song('3', name='Done', artist='Other'),
                _song('4', name='Active', artist='Other'),
                _song('5', name='Local file', artist='Other', url=local_path, provider='local'),
                _song('6', name='Not playable', artist='Other', url=''),
                _song('7', name='New', artist='Other'),
            ]
            keys = {music_library._match_key(s) for s in songs}
            local_keys = {music_library._match_key(_song('x', name='Done', artist='Other'))}
            active_keys = {music_library._match_key(_song('y', name='Active', artist='Other'))}
            ok, dup, have = music_page._dedupe_downloads(songs, local_keys, active_keys)
            self.assertEqual([s.id for s in ok], ['1', '7'])
            self.assertEqual(dup, 2)
            self.assertEqual(have, 1)
            self.assertTrue(keys)

    def test_dl_done_and_adopt(self):
        class Fake:
            def __init__(self):
                self._dl_speed = {9: (0, 0)}
                self._dl_active = {'k': object()}
                self._dl_local = set()
                self._dl_adopted = set()
                self._local_songs = []
                self._cur_key = None
                self.adopted = []
                self.toasts = []
                self._dl_manager = MagicMock()

            def _dl_adopt(self, path, mkey):
                self.adopted.append((path, mkey))

            def _toast(self, *args):
                self.toasts.append(args)

            def _update_local_empty(self):
                pass

        fake = Fake()
        music_page.MusicPage._dl_done(fake, 9, False, '', 'Cancelled', 'k')
        self.assertNotIn('k', fake._dl_active)
        self.assertNotIn(9, fake._dl_speed)
        fake._dl_manager.fail_external.assert_not_called()

        fake._dl_active['k'] = object()
        music_page.MusicPage._dl_done(fake, 9, False, '', 'boom', 'k')
        fake._dl_manager.fail_external.assert_called_once()

        fake._dl_active['k'] = object()
        fake._dl_manager.reset_mock()
        music_page.MusicPage._dl_done(fake, 9, True, '/tmp/a.mp3', '', 'k')
        self.assertEqual(fake.adopted, [('/tmp/a.mp3', 'k')])
        self.assertNotIn('k', fake._dl_active)
        fake._dl_manager.complete_external.assert_called_once_with(9, '/tmp/a.mp3')

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'download.mp3')
            Path(path).write_bytes(b'audio')
            song = _song('new', name='Fresh', artist='Singer', url=path, provider='local')
            with patch.object(music_page, '_local_song', return_value=song), \
                 patch.object(music_page, '_local_save'), \
                 patch.object(music_page, '_local_sort', side_effect=lambda xs: xs):
                f2 = Fake()
                f2._local_songs = [_song('old', name='Old', artist='A', url=os.path.join(tmp, 'old.mp3'))]
                key = music_library._match_key(_song('x', name='Fresh', artist='Singer'))
                music_page.MusicPage._dl_adopt(f2, path, key)
                self.assertIn(key, f2._dl_local)
                self.assertIn(music_library._match_key(song), f2._dl_local)
                self.assertIn(os.path.abspath(path), f2._dl_adopted)
                self.assertEqual(len(f2._local_songs), 2)

    def test_lazy_local_build(self):
        class Fake:
            _grid_mode = True
            _cur_key = 'k1'
            _local_songs = []

            def __init__(self):
                self._local_holder = MagicMock()
                self.builds = 0

            def _build_local(self):
                self.builds += 1
                sw = MagicMock()
                self.local_songs = sw
                return 'page'

            def _on_play_song(self, *args):
                pass

            def _on_download(self, *args):
                pass

            def _on_add_to_playlist(self, *args):
                pass

            def _hover_song(self, *args):
                pass

        fake = Fake()
        music_page.MusicPage._ensure_local(fake)
        self.assertEqual(fake.builds, 1)
        fake._local_holder.addWidget.assert_called_once_with('page')
        fake.local_songs.set_grid.assert_called_once_with(True)
        fake.local_songs.play.connect.assert_called_once()
        fake.local_songs.set_songs.assert_called_once_with([])
        music_page.MusicPage._ensure_local(fake)
        self.assertEqual(fake.builds, 1)


if __name__ == '__main__':
    unittest.main()
