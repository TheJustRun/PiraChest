import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import yaml

from src.core import servers, updater
from src.core.config import Settings, _BACKUP_LOCAL_ONLY
from src.core.models import MediaItem, MusicItem
from src.core.music import player
from src.core.tv import streams

_ROOT = Path(__file__).resolve().parents[1]


def _response(payload):
    response = MagicMock()
    response.json.return_value = payload
    response.raise_for_status.return_value = None
    return response


class PluginAddonTests(unittest.IsolatedAsyncioTestCase):
    async def test_stremio_and_nuvio_lists_are_queried_as_stremio_addons(self):
        with (
            patch.object(streams.settings, "tv_stream_addon_base", "https://torrentio.example/"),
            patch.object(
                streams.settings,
                "tv_stream_addons",
                "https://stremio.example/manifest.json https://shared.example",
            ),
            patch.object(
                streams.settings,
                "tv_nuvio_addons",
                "https://nuvio.example/manifest.json, https://shared.example/",
            ),
            patch.object(streams, "_stremio_addon", new_callable=AsyncMock) as addon,
            patch.object(streams, "_apibay", new_callable=AsyncMock, return_value=[]),
        ):
            await streams.find_streams("tt123", "movie")

        self.assertEqual(
            {
                "https://torrentio.example",
                "https://stremio.example",
                "https://shared.example",
                "https://nuvio.example",
            },
            {call.args[0] for call in addon.await_args_list},
        )
        self.assertEqual(4, addon.await_count)

    def test_stremio_parse_direct_and_torrent(self):
        payload = {'streams': [
            {'infoHash': 'abc123', 'title': 'Movie 1080p\nSeeders: 12\nSize: 1.5 GB', 'fileIdx': 1,
             'behaviorHints': {'filename': 'Movie.2024.1080p.mkv'}, 'sources': ['tracker:udp://x']},
            {'url': 'https://cdn.example/movie.mkv', 'name': 'Direct', 'title': 'Movie 4K',
             'behaviorHints': {'proxyHeaders': {'request': {'Referer': 'https://ref.example'}}}},
        ]}
        sources = streams._parse_stremio(payload, source_name='addon', default_indexer='host')
        self.assertEqual(2, len(sources))
        self.assertEqual('abc123', sources[0].info_hash)
        self.assertEqual('host', sources[0].indexer)
        self.assertEqual('https://cdn.example/movie.mkv', sources[1].url)
        self.assertEqual('https://ref.example', sources[1].referer)

    async def test_server_parsers_and_search(self):
        auth = {'u': 'u', 't': 't', 's': 's', 'v': '1.16.1', 'c': 'PiraChest', 'f': 'json'}
        nav = servers.subsonic_songs({'subsonic-response': {'status': 'ok', 'searchResult3': {'song': [
            {'id': '1', 'title': 'Song', 'artist': 'Artist', 'album': 'Album', 'duration': 200,
             'suffix': 'flac', 'bitRate': 900, 'size': 1234, 'coverArt': 'c1'}]}}},
            'https://nav.example', auth)[0]
        self.assertEqual(('Song', 'Artist', 'Album'), (nav.title, nav.artist, nav.album))
        self.assertEqual('stream.view', nav.download_url.split('?')[0].split('/')[-1])
        self.assertTrue(nav.download_url.startswith('https://nav.example/rest/stream.view?id=1&'))

        jelly = {'Items': [{'Id': 'j1', 'Name': 'Track', 'Artists': ['A', 'B'], 'Album': 'Alb',
                            'RunTimeTicks': 3000000000, 'Container': 'mp3', 'BitRate': 320000,
                            'MediaSources': [{'Size': 999}]}]}
        song = servers.jellyfin_songs(jelly, 'https://jf.example', 'key')[0]
        self.assertEqual(('Track', 'A, B'), (song.title, song.artist))
        self.assertEqual(300, song.duration_s)
        self.assertEqual(320, song.bitrate)
        self.assertIn('static=true', song.download_url)
        self.assertEqual('key', song.download_headers.get('X-Emby-Token'))

        video = servers.jellyfin_videos({'Items': [{'Id': 'm1', 'Name': 'Film', 'Type': 'Movie'}]},
                                        'https://jf.example', 'key')[0]
        self.assertEqual('Film', video.title)
        self.assertIn('/Videos/m1/stream', video.metadata['stream_url'])

        item = MediaItem(provider='jellyfin', id='m1', title='Film', metadata={
            'kind': 'movie', 'year': 2024, 'stream_url': 'https://jf.example/Videos/m1/stream',
            'headers': {'X-Emby-Token': 'key'}})
        with (
            patch.object(servers, 'configured', return_value=[('jellyfin', ('https://jf.example', '', 'key'))]),
            patch.object(servers, 'search_videos', return_value=[item]),
        ):
            direct = await streams._jellyfin_videos('Film', 'movie', '2024')
        self.assertEqual(1, len(direct))
        self.assertEqual('https://jf.example/Videos/m1/stream', direct[0].url)
        self.assertEqual('key', direct[0].headers['X-Emby-Token'])
        with (
            patch.object(servers, 'configured', return_value=[('jellyfin', ('https://jf.example', '', 'key'))]),
            patch.object(servers, 'search_videos', return_value=[item]),
        ):
            self.assertEqual([], await streams._jellyfin_videos('Film', 'tv', '2024'))

        self.assertEqual('j1', song.key.split(':')[-1])

    def test_config_stores_server_fields_but_excludes_secrets_from_backup(self):
        loaded = Settings.from_dict({
            'navidrome_url': 'https://nav.example',
            'navidrome_user': 'user',
            'navidrome_password': 'secret',
            'jellyfin_url': 'https://jf.example',
            'jellyfin_user': 'uid',
            'jellyfin_api_key': 'key',
        })
        self.assertEqual('https://nav.example', loaded.navidrome_url)
        self.assertEqual('secret', loaded.navidrome_password)
        self.assertEqual('https://jf.example', loaded.jellyfin_url)
        self.assertEqual('key', loaded.jellyfin_api_key)
        self.assertIn('navidrome_password', _BACKUP_LOCAL_ONLY)
        self.assertIn('jellyfin_api_key', _BACKUP_LOCAL_ONLY)

    def test_server_search_and_video_http(self):
        cfg = SimpleNamespace(
            navidrome_url='https://nav.example/', navidrome_user='u', navidrome_password='p',
            jellyfin_url='https://jf.example/', jellyfin_user='', jellyfin_api_key='key',
        )
        with patch.object(servers, '_settings', return_value=cfg):
            self.assertEqual(
                [('navidrome', ('https://nav.example/', 'u', 'p')),
                 ('jellyfin', ('https://jf.example/', '', 'key'))],
                servers.configured(),
            )

        client = MagicMock()
        client.__enter__.return_value = client
        nav = _response({'subsonic-response': {'status': 'ok', 'searchResult3': {'song': [
            {'id': 'n1', 'title': 'Night', 'artist': 'Artist', 'duration': 61, 'suffix': 'flac'}]}}})
        jelly = _response({'Items': [{'Id': 'j1', 'Name': 'Night', 'Artists': ['Artist'],
                                      'RunTimeTicks': 610000000, 'Container': 'flac'}]})
        client.get.side_effect = [nav, jelly]
        with (
            patch.object(servers, '_settings', return_value=cfg),
            patch.object(servers, '_client', return_value=client),
        ):
            songs = servers.search_music('night', 5)
        self.assertEqual({'n1', 'j1'}, {song.id for song in songs})
        nav_call, jelly_call = client.get.call_args_list
        self.assertEqual('https://nav.example/rest/search3.view', nav_call.args[0])
        self.assertEqual('night', nav_call.kwargs['params']['query'])
        self.assertIn('t', nav_call.kwargs['params'])
        self.assertIn('s', nav_call.kwargs['params'])
        self.assertEqual('https://jf.example/Items', jelly_call.args[0])
        self.assertEqual('Audio', jelly_call.kwargs['params']['IncludeItemTypes'])
        self.assertEqual({'X-Emby-Token': 'key'}, jelly_call.kwargs['headers'])

        video_client = MagicMock()
        video_client.__enter__.return_value = video_client
        video_client.get.return_value = _response({'Items': [
            {'Id': 'm1', 'Name': 'Film', 'Type': 'Movie', 'ProductionYear': 2024}]})
        with (
            patch.object(servers, '_settings', return_value=cfg),
            patch.object(servers, '_client', return_value=video_client),
        ):
            videos = servers.search_videos('Film', 4)
        self.assertEqual(['m1'], [video.id for video in videos])
        self.assertEqual('Movie', video_client.get.call_args.kwargs['params']['IncludeItemTypes'])

    def test_music_search_includes_server_and_ytmusic_results(self):
        server_song = MusicItem(provider='navidrome', id='n1', title='Night', source='Navidrome')
        yt_song = MusicItem(provider='ytmusic', id='y1', title='Night', source='YouTube Music')
        with (
            patch.object(player.servers, 'search_music', return_value=[server_song]) as server_search,
            patch.object(player.ytmusic, 'search_songs', return_value=[yt_song]),
            patch.object(player.stream, 'warm'),
            patch.object(player.settings, 'quality_filters', []),
            patch.object(player.settings, 'search_size_per_source', 10),
        ):
            batches = []
            result = player.search_streaming('night', batches.append)
        self.assertEqual([server_song, yt_song], result)
        self.assertEqual([[server_song], [yt_song]], batches)
        server_search.assert_called_once_with('night', 10)

    def test_flatpak_is_package_managed_and_skips_in_app_update(self):
        with (
            patch.object(updater.sys, 'frozen', True, create=True),
            patch.object(updater.host, 'WINDOWS', False),
            patch.object(updater.host, 'LINUX', True),
            patch.dict(updater.os.environ, {'FLATPAK_ID': 'io.github.thejustrun.pirachest'}),
            patch.object(updater, '_newest') as newest,
        ):
            self.assertTrue(updater._is_package_managed())
            self.assertIsNone(updater.check_for_update())
            newest.assert_not_called()
        with (
            patch.object(updater.sys, 'frozen', True, create=True),
            patch.object(updater.host, 'WINDOWS', False),
            patch.object(updater.host, 'LINUX', True),
            patch.object(updater, '_install_root', return_value='/var/lib/flatpak/app/x/current/files/bin'),
            patch.object(updater.os.path, 'realpath', side_effect=lambda path: path),
            patch.dict(updater.os.environ, {}, clear=True),
        ):
            self.assertTrue(updater._is_package_managed())

    def test_flatpak_manifest_and_workflows(self):
        manifest = yaml.safe_load((_ROOT / 'io.github.thejustrun.pirachest.yml').read_text(encoding='utf-8'))
        self.assertEqual('io.github.thejustrun.pirachest', manifest['app-id'])
        self.assertEqual('pirachest', manifest['command'])
        self.assertIn('--share=network', manifest['finish-args'])
        self.assertEqual('flatpak-app', manifest['modules'][0]['sources'][0]['path'])
        linux_text = (_ROOT / '.github/workflows/build-linux.yml').read_text(encoding='utf-8')
        build_text = (_ROOT / '.github/workflows/build.yml').read_text(encoding='utf-8')
        self.assertIsNotNone(yaml.safe_load(linux_text))
        self.assertIsNotNone(yaml.safe_load(build_text))
        self.assertIn('flatpak-builder --user', linux_text)
        self.assertIn('flatpak build-bundle', linux_text)
        self.assertIn('${{ matrix.arch }}.flatpak', linux_text)
        self.assertIn('Linux-x64.flatpak', build_text)
        self.assertIn('Linux-arm64.flatpak', build_text)
        self.assertIn('self-update', build_text)


if __name__ == "__main__":
    unittest.main()
