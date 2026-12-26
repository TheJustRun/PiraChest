from __future__ import annotations

import os
from typing import Optional
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from qfluentwidgets import FluentIcon

from .registry import _FONT_ROLES, _read_json, _themes_dir, _write_json

class _Debounced:

    def __init__(self, fn, ms: int = 500):
        self._fn, self._ms, self._timer, self._dirty = fn, ms, None, False

    def poke(self) -> None:
        self._dirty = True
        app = QApplication.instance()
        if app is None:
            return self.flush()
        if self._timer is None:
            self._timer = QTimer()
            self._timer.setSingleShot(True)
            self._timer.setInterval(self._ms)
            self._timer.timeout.connect(self.flush)
            app.aboutToQuit.connect(self.flush)
        if not self._timer.isActive():
            self._timer.start()

    def cancel(self) -> None:
        self._dirty = False

    def flush(self) -> None:
        if self._dirty:
            self._dirty = False
            self._fn()


class OverrideStore:

    def __init__(self) -> None:
        self._font: dict = {}
        self._tr_text: dict = {}
        self._tr_icon: dict = {}
        self._font_save = _Debounced(lambda: _write_json(self._font_path(), self._font))
        self._tr_save = _Debounced(lambda: _write_json(self._tr_path(), {"text": self._tr_text, "icon": self._tr_icon}))
        valid = _FONT_ROLES
        data = _read_json(self._font_path())
        if isinstance(data, dict):
            self._font.update({k: v for k, v in data.items() if k in valid and isinstance(v, str)})
        data = _read_json(self._tr_path())
        if isinstance(data, dict):
            for key, table in (("text", self._tr_text), ("icon", self._tr_icon)):
                sub = data.get(key)
                if isinstance(sub, dict):
                    table.update({k: v for k, v in sub.items() if isinstance(k, str) and isinstance(v, str)})

    @staticmethod
    def _font_path() -> str:
        return os.path.join(_themes_dir(), "_font_colors.json")

    @staticmethod
    def _tr_path() -> str:
        return os.path.join(_themes_dir(), "_tr_colors.json")

    @staticmethod
    def _set(table: dict, key: str, value: Optional[str]) -> bool:
        if value in (None, ""):
            return table.pop(key, None) is not None
        if table.get(key) == value:
            return False
        table[key] = value
        return True

    def set_font(self, role, color) -> bool:
        if role not in _FONT_ROLES or not self._set(self._font, role, color):
            return False
        self._font_save.poke()
        return True

    def clear_font(self) -> bool:
        if not self._font:
            return False
        self._font.clear()
        self._font_save.poke()
        return True

    def set_text_for_id(self, tr_id, color) -> bool:
        changed = self._set(self._tr_text, tr_id, color)
        if changed:
            self._tr_save.poke()
        return changed

    def set_icon_for_id(self, tr_id, color) -> bool:
        changed = self._set(self._tr_icon, tr_id, color)
        if changed:
            self._tr_save.poke()
        return changed

    def clear_tr(self) -> bool:
        if not self._tr_text and not self._tr_icon:
            return False
        self._tr_text.clear()
        self._tr_icon.clear()
        self._tr_save.poke()
        return True

    def apply_font_overrides(self, base: dict) -> None:
        for role, color in self._font.items():
            if role in base:
                base[role] = color

    def resolve_text(self, pal: dict, role: str, tr_id: Optional[str]) -> str:
        return (self._tr_text.get(tr_id) if tr_id is not None else None) or self._font.get(role) \
            or pal.get(role, pal.get("primary_text"))

    def resolve_icon(self, pal: dict, role: str, tr_id: Optional[str]) -> str:
        return (self._tr_icon.get(tr_id) if tr_id is not None else None) or self._font.get(role) \
            or pal.get(role, pal.get("icon_color"))


ICON_SLOTS: dict[str, tuple[str, str]] = {
    "nav.toggle": ("MENU", "settings.icon_slot_nav_toggle"),
    "nav.home": ("HOME", "settings.icon_slot_nav_home"),
    "nav.downloads": ("DOWNLOAD", "settings.icon_slot_nav_downloads"),
    "nav.settings": ("SETTING", "settings.icon_slot_nav_settings"),
    "nav.about": ("INFO", "settings.icon_slot_nav_about"),
    "nav.open_data_folder": ("FOLDER", "settings.icon_slot_nav_open_data_folder"),
    "nav.minerva": ("APPLICATION", "settings.icon_slot_nav_minerva"),
    "nav.pc_games": ("GAME", "settings.icon_slot_nav_pc_games"),
    "nav.music": ("MUSIC", "settings.icon_slot_nav_music"),
    "nav.books": ("BOOK_SHELF", "settings.icon_slot_nav_books"),
    "nav.youtube": ("PLAY", "settings.icon_slot_nav_youtube"),
    "nav.tv": ("PROJECTOR", "settings.icon_slot_nav_tv"),
    "nav.tbhb": ("SEARCH", "settings.icon_slot_nav_tbhb"),


    "home.category_repacks": ("GAME", "settings.icon_slot_home_category_repacks"),
    "home.category_music": ("MUSIC", "settings.icon_slot_home_category_music"),
    "home.category_anime": ("VIDEO", "settings.icon_slot_home_category_anime"),
    "home.category_youtube": ("PLAY", "settings.icon_slot_home_category_youtube"),
    "home.category_manga": ("BOOK_SHELF", "settings.icon_slot_home_category_manga"),
    "home.category_tbhb": ("SEARCH", "settings.icon_slot_home_category_tbhb"),
    "home.poster_placeholder": ("PHOTO", "settings.icon_slot_home_poster_placeholder"),
    "home.playlist_tile": ("MUSIC", "settings.icon_slot_home_playlist_tile"),
    "home.see_all_chevron": ("RIGHT_ARROW", "settings.icon_slot_home_see_all_chevron"),
    "home.card_chevron": ("RIGHT_ARROW", "settings.icon_slot_home_card_chevron"),


    "download.drop_zone": ("DOWNLOAD", "settings.icon_slot_download_drop_zone"),
    "download.donate_copy_address": ("COPY", "settings.icon_slot_download_donate_copy"),
    "download.item_pause": ("PAUSE", "settings.icon_slot_download_item_pause"),
    "download.item_resume": ("PLAY", "settings.icon_slot_download_item_resume"),
    "download.item_retry": ("SYNC", "settings.icon_slot_download_item_retry"),
    "download.item_open_file": ("DOCUMENT", "settings.icon_slot_download_item_open_file"),
    "download.item_install": ("PLAY", "settings.icon_slot_download_item_install"),
    "download.item_open_folder": ("FOLDER", "settings.icon_slot_download_item_open_folder"),
    "download.item_settings": ("SETTING", "settings.icon_slot_download_item_settings"),
    "download.item_cancel": ("CLOSE", "settings.icon_slot_download_item_cancel"),
    "download.item_remove": ("DELETE", "settings.icon_slot_download_item_remove"),
    "download.stat_active": ("SPEED_HIGH", "settings.icon_slot_download_stat_active"),
    "download.stat_download": ("DOWNLOAD", "settings.icon_slot_download_stat_download"),
    "download.stat_upload": ("SHARE", "settings.icon_slot_download_stat_upload"),
    "download.stat_queued": ("PAUSE_BOLD", "settings.icon_slot_download_stat_queued"),
    "download.stat_completed": ("ACCEPT", "settings.icon_slot_download_stat_completed"),
    "download.add_torrent": ("ADD", "settings.icon_slot_download_add_torrent"),
    "download.pause_all": ("PAUSE", "settings.icon_slot_download_pause_all"),
    "download.resume_all": ("PLAY", "settings.icon_slot_download_resume_all"),
    "download.delete_all": ("DELETE", "settings.icon_slot_download_delete_all"),
    "download.open_downloads_root": ("FOLDER", "settings.icon_slot_download_open_root"),
    "download.empty_state": ("DOWNLOAD", "settings.icon_slot_download_empty_state"),


    "minerva.tile_download": ("DOWNLOAD", "settings.icon_slot_minerva_tile_download"),
    "minerva.detail_download": ("DOWNLOAD", "settings.icon_slot_minerva_detail_download"),
    "minerva.download_selected": ("DOWNLOAD", "settings.icon_slot_minerva_download_selected"),
    "minerva.sync": ("SYNC", "settings.icon_slot_minerva_sync"),


    "repacks.card_fallback": ("GAME", "settings.icon_slot_repacks_card_fallback"),
    "repacks.latest_prev": ("LEFT_ARROW", "settings.icon_slot_repacks_latest_prev"),
    "repacks.latest_next": ("RIGHT_ARROW", "settings.icon_slot_repacks_latest_next"),
    "repacks.detail_back": ("RETURN", "settings.icon_slot_repacks_detail_back"),
    "repacks.detail_cover_fallback": ("GAME", "settings.icon_slot_repacks_detail_cover_fallback"),
    "repacks.site_link": ("LINK", "settings.icon_slot_repacks_site_link"),
    "repacks.donate": ("HEART", "settings.icon_slot_repacks_donate"),
    "repacks.upcoming": ("CALENDAR", "settings.icon_slot_repacks_upcoming"),
    "repacks.refresh": ("SYNC", "settings.icon_slot_repacks_refresh"),
    "repacks.discord": ("CHAT", "settings.icon_slot_repacks_discord"),
    "repacks.tab_fitgirl": ("GAME", "settings.tab_fitgirl_title"),
    "repacks.tab_gog": ("GAME", "settings.tab_gog_title"),
    "repacks.tab_gogsquid": ("GAME", "settings.tab_gogsquid_title"),
    "repacks.tab_gamebounty": ("GAME", "settings.tab_gamebounty_title"),
    "repacks.tab_tbhb": ("SEARCH", "nav.tbhb"),
    "repacks.browse_folder": ("FOLDER", "settings.icon_slot_repacks_browse_folder"),
    "badge.pink_paw": ("HEART", "settings.icon_slot_badge_pink_paw"),
    "badge.hypervisor": ("IOT", "settings.icon_slot_badge_hypervisor"),
    "badge.switch": ("GAME", "settings.icon_slot_badge_switch"),
    "badge.ns2": ("GAME", "settings.icon_slot_badge_ns2"),
    "badge.ps3": ("GAME", "settings.icon_slot_badge_ps3"),


    "music.lyrics_back": ("RETURN", "settings.icon_slot_music_lyrics_back"),
    "music.lyrics_align": ("ALIGNMENT", "settings.icon_slot_music_lyrics_align"),
    "music.lyrics_font_size": ("FONT_SIZE", "settings.icon_slot_music_lyrics_font_size"),
    "music.card_play": ("PLAY", "settings.icon_slot_music_card_play"),
    "music.card_download": ("DOWNLOAD", "settings.icon_slot_music_card_download"),
    "music.card_add_to_playlist": ("ADD_TO", "settings.icon_slot_music_card_add_to_playlist"),
    "music.card_more": ("MORE", "settings.icon_slot_music_card_more"),
    "music.bar_shuffle": ("ROTATE", "settings.icon_slot_music_bar_shuffle"),
    "music.bar_play": ("PLAY", "settings.icon_slot_music_bar_play"),
    "music.bar_pause": ("PAUSE", "settings.icon_slot_music_bar_pause"),
    "music.bar_repeat": ("SYNC", "settings.icon_slot_music_bar_repeat"),
    "music.bar_lyrics": ("LABEL", "settings.icon_slot_music_bar_lyrics"),
    "music.bar_volume": ("VOLUME", "settings.icon_slot_music_bar_volume"),
    "music.bar_mute": ("MUTE", "settings.icon_slot_music_bar_mute"),
    "music.album_fallback": ("ALBUM", "settings.icon_slot_music_album_fallback"),
    "music.row_play": ("PLAY", "settings.icon_slot_music_row_play"),
    "music.row_download": ("DOWNLOAD", "settings.icon_slot_music_row_download"),
    "music.row_remove": ("DELETE", "settings.icon_slot_music_row_remove"),
    "music.playlists_header": ("MENU", "settings.icon_slot_music_playlists_header"),
    "music.playlist_new": ("ADD", "settings.icon_slot_music_playlist_new"),
    "music.playlist_detail_back": ("RETURN", "settings.icon_slot_music_playlist_detail_back"),
    "music.playlist_play_all": ("PLAY", "settings.icon_slot_music_playlist_play_all"),
    "music.playlist_download_all": ("DOWNLOAD", "settings.icon_slot_music_playlist_download_all"),
    "music.playlist_rename": ("EDIT", "settings.icon_slot_music_playlist_rename"),
    "music.playlist_delete": ("DELETE", "settings.icon_slot_music_playlist_delete"),
    "music.playlist_chevron": ("RIGHT_ARROW", "settings.icon_slot_music_playlist_chevron"),
    "music.search_filters": ("FILTER", "settings.icon_slot_music_search_filters"),
    "music.search_playlists": ("MENU", "settings.icon_slot_music_search_playlists"),
    "music.search_cancel": ("CLOSE", "settings.icon_slot_music_search_cancel"),
    "music.search_prev_page": ("LEFT_ARROW", "settings.icon_slot_music_search_prev_page"),
    "music.search_next_page": ("RIGHT_ARROW", "settings.icon_slot_music_search_next_page"),


    "books.detail_back": ("RETURN", "settings.icon_slot_books_detail_back"),
    "books.chapter_download": ("DOWNLOAD", "settings.icon_slot_books_chapter_download"),


    "tbhb.results_prev_page": ("LEFT_ARROW", "settings.icon_slot_tbhb_results_prev_page"),
    "tbhb.results_next_page": ("RIGHT_ARROW", "settings.icon_slot_tbhb_results_next_page"),
    "tbhb.detail_back": ("RETURN", "settings.icon_slot_tbhb_detail_back"),
    "tbhb.stat_category": ("TAG", "settings.icon_slot_tbhb_stat_category"),
    "tbhb.stat_size": ("DOCUMENT", "settings.icon_slot_tbhb_stat_size"),
    "tbhb.stat_seeders": ("UP", "settings.icon_slot_tbhb_stat_seeders"),
    "tbhb.stat_leechers": ("DOWN", "settings.icon_slot_tbhb_stat_leechers"),
    "tbhb.stat_uploader": ("PEOPLE", "settings.icon_slot_tbhb_stat_uploader"),
    "tbhb.stat_format": ("ALBUM", "settings.icon_slot_tbhb_stat_format"),
    "tbhb.new_search": ("RETURN", "settings.icon_slot_tbhb_new_search"),


    "yt.ffmpeg_gate": ("DOWNLOAD", "settings.icon_slot_yt_ffmpeg_gate"),
    "yt.empty_state": ("LINK", "settings.icon_slot_yt_empty_state"),
    "yt.download": ("PLAY", "settings.icon_slot_yt_download"),


    "tv.channels_add": ("ADD", "settings.icon_slot_tv_channels_add"),
    "tv.channels_manage": ("SETTING", "settings.icon_slot_tv_channels_manage"),
    "tv.channels_filter": ("FILTER", "settings.icon_slot_tv_channels_filter"),
    "tv.channels_refresh": ("SYNC", "settings.icon_slot_tv_channels_refresh"),
    "tv.channels_prev": ("LEFT_ARROW", "settings.icon_slot_tv_channels_prev"),
    "tv.channels_next": ("RIGHT_ARROW", "settings.icon_slot_tv_channels_next"),
    "tv.media_back": ("LEFT_ARROW", "settings.icon_slot_tv_media_back"),
    "tv.player_skip_back": ("LEFT_ARROW", "settings.icon_slot_tv_player_skip_back"),
    "tv.player_play": ("PLAY", "settings.icon_slot_tv_player_play"),
    "tv.player_pause": ("PAUSE", "settings.icon_slot_tv_player_pause"),
    "tv.player_skip_forward": ("RIGHT_ARROW", "settings.icon_slot_tv_player_skip_forward"),
    "tv.player_volume": ("VOLUME", "settings.icon_slot_tv_player_volume"),
    "tv.player_mute": ("MUTE", "settings.icon_slot_tv_player_mute"),
    "tv.player_fullscreen": ("VIEW", "settings.icon_slot_tv_player_fullscreen"),
    "tv.player_fullscreen_exit": ("CLOSE", "settings.icon_slot_tv_player_fullscreen_exit"),
    "tv.anime_back": ("LEFT_ARROW", "settings.icon_slot_tv_anime_back"),
    "tv.anime_download": ("DOWNLOAD", "settings.icon_slot_tv_anime_download"),
    "tv.tab_movies": ("MOVIE", "settings.icon_slot_tv_tab_movies"),
    "tv.tab_series": ("VIDEO", "settings.icon_slot_tv_tab_series"),
    "tv.tab_anime": ("VIDEO", "settings.icon_slot_tv_tab_anime"),
    "tv.tab_channels": ("TILES", "settings.icon_slot_tv_tab_channels"),


    "settings.theme_mode": ("BRUSH", "settings.icon_slot_settings_theme_mode"),
    "settings.accent_color": ("PALETTE", "settings.icon_slot_settings_accent_color"),
    "settings.background": ("PHOTO", "settings.icon_slot_settings_background"),
    "settings.background_blur": ("FILTER", "settings.icon_slot_settings_background_blur"),
    "settings.background_darken": ("QUIET_HOURS", "settings.icon_slot_settings_background_darken"),
    "settings.language": ("LANGUAGE", "settings.icon_slot_settings_language"),
    "settings.launch_at_startup": ("SPEED_HIGH", "settings.icon_slot_settings_launch_at_startup"),
    "settings.console_structure": ("IOT", "settings.icon_slot_settings_console_structure"),
    "settings.auto_download": ("MEDIA", "settings.icon_slot_settings_auto_download"),
    "settings.delete_torrent": ("DELETE", "settings.icon_slot_settings_delete_torrent"),
    "settings.download_limit": ("SPEED_HIGH", "settings.icon_slot_settings_download_limit"),
    "settings.upload_limit": ("SPEED_HIGH", "settings.icon_slot_settings_upload_limit"),
    "settings.seed_time": ("HISTORY", "settings.icon_slot_settings_seed_time"),
    "settings.on_finish": ("POWER_BUTTON", "settings.icon_slot_settings_on_finish"),
    "settings.close_to_tray": ("MINIMIZE", "settings.icon_slot_settings_close_to_tray"),
    "settings.folder_minerva": ("FOLDER", "settings.icon_slot_settings_folder_minerva"),
    "settings.folder_repacks": ("FOLDER", "settings.icon_slot_settings_folder_repacks"),
    "settings.folder_music": ("FOLDER", "settings.icon_slot_settings_folder_music"),
    "settings.folder_manga": ("DOCUMENT", "settings.icon_slot_settings_folder_manga"),
    "settings.folder_youtube": ("FOLDER", "settings.icon_slot_settings_folder_youtube"),
    "settings.folder_anime": ("VIDEO", "settings.icon_slot_settings_folder_anime"),
    "settings.folder_tbhb": ("FOLDER", "settings.icon_slot_settings_folder_tbhb"),
    "settings.tab_manga": ("DICTIONARY", "settings.icon_slot_settings_tab_manga"),
    "settings.notify_download": ("RINGER", "settings.icon_slot_settings_notify_download"),
    "settings.sfx_volume": ("VOLUME", "settings.icon_slot_settings_sfx_volume"),
    "settings.ambiance_volume": ("MUSIC", "settings.icon_slot_settings_ambiance_volume"),
    "settings.external_client": ("SEND", "settings.icon_slot_settings_external_client"),
    "settings.make_default": ("RINGER", "settings.icon_slot_settings_make_default"),
    "settings.repair_associations": ("SYNC", "settings.icon_slot_settings_repair_associations"),
    "settings.admin_mode": ("DEVELOPER_TOOLS", "settings.icon_slot_settings_admin_mode"),
    "settings.show_console": ("CODE", "settings.icon_slot_settings_show_console"),
    "settings.log_to_file": ("SAVE", "settings.icon_slot_settings_log_to_file"),
    "settings.software_updates": ("SYNC", "settings.icon_slot_settings_software_updates"),
    "settings.theme_maker": ("BRUSH", "settings.icon_slot_settings_theme_maker"),
    "settings.clear_cache": ("BROOM", "settings.icon_slot_settings_clear_cache"),
    "settings.wipe_all": ("DELETE", "settings.icon_slot_settings_wipe_all"),


    "about.github": ("GITHUB", "settings.icon_slot_about_github"),
    "about.discord": ("CHAT", "settings.icon_slot_about_discord"),
    "about.thanks": ("HEART", "settings.icon_slot_about_thanks"),


    "app.donate_heart": ("HEART", "settings.icon_slot_app_donate_heart"),
    "app.discord_chip": ("CHAT", "settings.icon_slot_app_discord_chip"),
    "app.sync_prompt_info": ("INFO", "settings.icon_slot_app_sync_prompt_info"),
    "app.sync_prompt_close": ("CLOSE", "settings.icon_slot_app_sync_prompt_close"),
}


def icon_slot_default_name(slot_id: str) -> Optional[str]:
    entry = ICON_SLOTS.get(slot_id)
    return entry[0] if entry else None


_FLUENT_ICON_BY_NAME: dict[str, "FluentIcon"] = {}


def _fluent_icon_by_name(name: str):
    if not _FLUENT_ICON_BY_NAME:
        for member in FluentIcon:
            _FLUENT_ICON_BY_NAME[member.name.upper()] = member
    return _FLUENT_ICON_BY_NAME.get(name.strip().upper())


class IconOverrideStore:


    def __init__(self) -> None:
        self._data: dict[str, dict] = {}
        self._load()

    def get(self, slot_id: str) -> Optional[dict]:
        return self._data.get(slot_id)

    def set_fluent(self, slot_id: str, fluent_name: str) -> bool:
        return self._set(slot_id, {"type": "fluent", "value": fluent_name.strip().upper()})

    def set_image(self, slot_id: str, path: str, crop: bool = True) -> bool:
        if not path or not os.path.isfile(path):
            return False
        return self._set(slot_id, {"type": "image", "value": path, "crop": bool(crop)})

    def clear(self, slot_id: str) -> bool:
        if slot_id not in self._data:
            return False
        del self._data[slot_id]
        self._save()
        return True

    def clear_all(self) -> bool:
        if not self._data:
            return False
        self._data.clear()
        self._save()
        return True

    def all(self) -> dict[str, dict]:
        return dict(self._data)

    def _set(self, slot_id: str, value: dict) -> bool:
        if self._data.get(slot_id) == value:
            return False
        self._data[slot_id] = value
        self._save()
        return True

    @staticmethod
    def _path() -> str:
        return os.path.join(_themes_dir(), "_icon_overrides.json")

    def _load(self) -> None:
        data = _read_json(self._path())
        if not isinstance(data, dict):
            return
        for slot_id, spec in data.items():
            if not isinstance(slot_id, str) or not isinstance(spec, dict):
                continue
            kind = spec.get("type")
            value = spec.get("value")
            if kind in ("fluent", "image") and isinstance(value, str) and value:
                entry = {"type": kind, "value": value}
                if kind == "image":
                    entry["crop"] = bool(spec.get("crop", True))
                self._data[slot_id] = entry

    def _save(self) -> None:
        _write_json(self._path(), self._data)
