import unittest
from unittest.mock import AsyncMock, patch

from src.core.tv import streams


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


if __name__ == "__main__":
    unittest.main()
