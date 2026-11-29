from __future__ import annotations

import base64
import json
import logging
import math
import os
import pickle
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import types
import uuid
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import timedelta
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from functools import partial

import httpx
from PySide6.QtCore import (QByteArray, QEasingCurve, QEvent, QObject, QPoint, QPropertyAnimation, QRect,
                            QRectF, QRunnable, QSize, Qt, QUrl, QThreadPool, QTimer, QVariantAnimation, Signal)
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QFontMetrics, QImage, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QRadialGradient)
from PySide6.QtMultimedia import QAudioOutput, QMediaMetaData, QMediaPlayer
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QHBoxLayout, QLabel,
                               QListWidgetItem, QProxyStyle, QTreeWidgetItem, QScrollArea, QSizePolicy, QSlider,
                               QStackedWidget, QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout,
                               QWidget)
from qfluentwidgets import (Action, CaptionLabel, CardWidget, CheckBox, FluentIcon, IconWidget,
                            ComboBox, IndeterminateProgressBar, IndeterminateProgressRing, TreeWidget, InfoBar, InfoBarPosition, LineEdit, ListWidget,
                            MessageBox, MessageBoxBase, PasswordLineEdit, Pivot, PrimaryPushButton, PushButton,
                            RoundMenu, SearchLineEdit, Slider, StrongBodyLabel,
                            SmoothScrollArea, SubtitleLabel, Theme, TransparentToolButton, isDarkTheme, themeColor)

from src.core.artwork import images
from .stuff.grid import PosterGrid, _peek
from .repacks_page import ToolCluster
from .stuff.image_view import TiltMixin, open_image
from src.core import credentials, system
from src.core.music import metadata, soulseek as sls, stream, ytmusic
from src.core.yt import provider
from src.core.config import continue_store, paths as app_paths, settings as app_settings
from src.core.models import MusicItem as Song
from src.core.net import LazyHttpClient
from src.core.translations import register_locale_refresh, tr
from src.core.worker import Priority, cancel, submit, wrap_callback
from src.core.theme import LAYOUT, ThemedSlider, fade_in, palette, register_theme_refresh, to_color

import re as _tm_re
import unicodedata as _tm_ud

_TM_ROMAN = {'ii': '2', 'iii': '3', 'iv': '4', 'v': '5', 'vi': '6', 'vii': '7', 'viii': '8', 'ix': '9', 'x': '10', 'xi': '11', 'xii': '12'}
_TM_CACHE: dict[str, str] = {}


def _clean_query(text: str) -> str:
    value = _tm_re.sub(r'\s+', ' ', str(text or '')).strip()
    return value.strip('"\'.,;:!?()[]{}<>')


def _tm_fold(text: str) -> str:
    text = str(text or '')
    hit = _TM_CACHE.get(text)
    if hit is not None:
        return hit
    plain = _tm_ud.normalize('NFKD', _tm_ud.normalize('NFKC', text).casefold())
    plain = ''.join(c for c in plain if not _tm_ud.combining(c))
    plain = plain.replace('&', ' and ').replace('+', ' and ').replace("'", '').replace('\u2019', '').replace('`', '')
    plain = _tm_re.sub(r'[^0-9a-z\u0400-\u04ff\u3040-\u30ff\u4e00-\u9fff]+', ' ', plain)
    out = ' '.join(_TM_ROMAN.get(w, w) for w in plain.split())
    if len(_TM_CACHE) > 6000:
        _TM_CACHE.clear()
    _TM_CACHE[text] = out
    return out


def _tm_contains(query: str, text: str) -> bool:
    q = _tm_fold(query)
    if not q:
        return True
    t = _tm_fold(text)
    qc, tc = q.replace(' ', ''), t.replace(' ', '')
    if q in t or (len(qc) >= 3 and qc in tc):
        return True
    words = t.split()
    for term in q.split():
        if term in ('the', 'a', 'an', 'of', 'and'):
            continue
        if not (term in words or any(w.startswith(term) for w in words if len(term) >= 2)):
            return False
    return True


logger = logging.getLogger(__name__)

_ROW_H, _BAR_H, _CARD_W, _CARD_H, _COVER = 54, 96, 180, 244, 168
_ROW_COVER = _ROW_H - 14
_DCARD, _DGAP = 160, 18
_SS_ICON = os.path.join(os.path.dirname(__file__), 'photos', 'ss.png')
_PLAYLISTS_DIR = os.path.join(app_paths.config_dir, 'music')
_PLAYLISTS_FILE = os.path.join(_PLAYLISTS_DIR, 'music_playlists.json')
_LRCLIB_HEADERS = {'Lrclib-Client': 'PiraChest v1.0 (https://github.com)'}
_RAW_KEEP = {'bitrate', 'bit_rate', 'br', 'sample_rate', 'samplerate', 'sr', 'sampling_rate', 'channels', 'channel',
             'nchannels'}
_UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
       'Chrome/124.0.0.0 Safari/537.36')
_LRC_RE = re.compile(r'\[(\d+):(\d+(?:\.\d+)?)\]')
_http = LazyHttpClient(timeout=30, follow_redirects=True, headers={'User-Agent': _UA},
                       limits=httpx.Limits(max_connections=8, max_keepalive_connections=8))


_SVG = {
    'Play': '<svg xmlns="http://www.w3.org/2000/svg" height="23" width="23" viewBox="0 0 23 23"><g><path transform="rotate(0,11.5,11.5) translate(-1,-0.5) scale(0.04791,0.04791) " fill="#FFFFFF" d="M160,93.5L160,418.5 392.25,256 160,93.5z M128,32L448,256 128,480 128,32z" /></g></svg>',
    'Pause': '<svg xmlns="http://www.w3.org/2000/svg" height="19" width="19" viewBox="0 0 19 19"><g><path transform="rotate(0,9.5,9.5) translate(-2,-1) scale(0.04241,0.04241) " fill="#FFFFFF" d="M320,64L352,64 352,448 320,448 320,64z M160,64L192,64 192,448 160,448 160,64z" /></g></svg>',
    'Next': '<svg xmlns="http://www.w3.org/2000/svg" height="20" width="20" viewBox="0 0 20 20"><g><path transform="rotate(0,10,10) translate(-1.5,-1.5) scale(0.04464,0.04464) " fill="#FFFFFF" d="M96,125.75L96,386.25 280.5,256 96,125.75z M416,64L448,64 448,448 416,448 416,64z M64,64L336,256 64,448 64,64z" /></g></svg>',
    'Previous': '<svg xmlns="http://www.w3.org/2000/svg" height="20" width="20" viewBox="0 0 20 20"><g><path transform="rotate(0,10,10) translate(-1.5,-1.5) scale(0.04464,0.04464) " fill="#FFFFFF" d="M416,125.75L231.5,256 416,386.25 416,125.75z M448,64L448,448 176,256 448,64z M64,64L96,64 96,448 64,448 64,64z" /></g></svg>',
    'Shuffle': '<svg xmlns="http://www.w3.org/2000/svg" height="26" width="26" viewBox="0 0 26 26"><g><path transform="rotate(0,13,13) translate(0,0) scale(0.05171,0.05171) " fill="#FFFFFF" d="M268.25,278.75L277.375,286.79687 286.75,294.4375 296.375,301.67187 306.25,308.5 316.36718,314.89062 326.71875,320.8125 337.30468,326.26562 348.125,331.25 359.15625,335.73437 370.375,339.6875 381.78125,343.10937 393.375,346 405.13281,348.34375 417.03125,350.125 429.07031,351.34375 441.25,352 404.75,315.25 427.25,292.75 502.75,368 427.25,443.25 404.75,420.75 441.5,384 427.82028,383.3125 414.28121,382 400.88281,380.0625 387.625,377.5 374.55468,374.33593 361.71875,370.59375 349.11718,366.27343 336.75,361.375 324.61718,355.91406 312.71875,349.90625 301.05468,343.35156 289.625,336.25 278.46093,328.64062 267.59375,320.5625 257.02343,312.01562 246.75,303 257.375,290.875 268.25,278.75z M-2.84217E-14,128L14.21484,128.33398 28.23437,129.33593 42.05859,131.00585 55.6875,133.34375 69.12109,136.34960 82.35937,140.02343 95.40234,144.36523 108.25,149.375 120.85937,154.98242 133.1875,161.11718 145.23437,167.77929 157,174.96875 168.48437,182.68554 179.6875,190.92968 190.60937,199.70117 201.25,209 190.625,221.125 179.75,233.25 170.35156,224.96095 160.65625,217.09376 150.66406,209.64843 140.375,202.625 129.82031,196.07032 119.03125,190.03126 108.00781,184.50781 96.75,179.5 85.28125,175.03126 73.625,171.12501 61.78125,167.78125 49.75000,165 37.54687,162.81251 25.1875,161.25 12.67187,160.3125 -2.84217E-14,160 -2.84217E-14,128z M427.25,68.75L502.75,144 427.25,219.25 404.75,196.75 441.25,160 425.58593,160.92970 410.34371,162.71875 395.52340,165.36718 381.125,168.875 367.125,173.1875 353.5,178.25 340.25,184.0625 327.375,190.625 314.85156,197.89843 302.65625,205.84375 290.78906,214.46095 279.25,223.75 268.03125,233.625 257.125,244 246.53123,254.875 236.25,266.25 219.25,285.25 210.49998,294.375 201.25,303.25 190.60937,312.54687 179.6875,321.3125 168.48437,329.54687 157,337.25 145.23437,344.42187 133.1875,351.0625 120.85937,357.17187 108.25,362.75 95.40234,367.73046 82.35937,372.04687 69.12109,375.69921 55.6875,378.6875 42.05859,381.01171 28.23437,382.67187 14.21484,383.66796 -2.84217E-14,384 -2.84217E-14,352 16.16406,351.52343 31.90625,350.09375 47.22656,347.71093 62.12500,344.375 76.61718,340.17187 90.71875,335.1875 104.42968,329.42187 117.75,322.875 130.69531,315.57812 143.28125,307.5625 155.50781,298.82812 167.375,289.375 178.91406,279.28906 190.15625,268.65625 201.10156,257.47656 211.75,245.75 229.375,226 238.53125,216.625 248.25,207.5 258.50781,198.71875 269.03125,190.375 279.82031,182.46876 290.875,175 302.1875,168.01562 313.75,161.5625 325.5625,155.64062 337.625,150.25 349.92187,145.41407 362.4375,141.15625 375.17187,137.47656 388.125,134.375 401.25781,131.86718 414.53125,129.96875 427.94531,128.67968 441.5,128 404.75,91.25 427.25,68.75z" /></g></svg>',
    'RepeatAll': '<svg xmlns="http://www.w3.org/2000/svg" height="26" width="26" viewBox="0 0 26 26"><g><path transform="rotate(0,13,13) translate(0,0.01904) scale(0.05078,0.05078) " fill="#FFFFFF" d="M446.75,112.5L454.28906,119.42968 461.40625,126.71875 468.10156,134.36718 474.375,142.375 480.20312,150.68751 485.5625,159.25 490.45312,168.0625 494.875,177.125 498.8125,186.41406 502.25,195.90625 505.1875,205.60157 507.625,215.5 509.53906,225.53125 510.90625,235.625 511.72656,245.78125 512,256 511.57031,269.125 510.28125,282 508.13281,294.625 505.125,307 501.33593,319.05468 496.84375,330.71875 491.64843,341.99218 485.75,352.875 479.18746,363.32031 471.99996,373.28125 464.18746,382.75781 455.75,391.75 446.75781,400.1875 437.28125,408 427.32031,415.1875 416.875,421.75 405.99218,427.64843 394.71875,432.84375 383.05468,437.33593 371,441.125 358.625,444.13281 346,446.28125 333.125,447.57031 320,448 158.5,448 199.25,488.75 176.75,511.25 97.5,432 176.75,352.75 199.25,375.25 158.5,416 320,416 330.90625,415.64062 341.625,414.5625 352.15625,412.76562 362.5,410.25 372.57812,407.08593 382.3125,403.34375 391.70312,399.02343 400.75,394.125 409.42968,388.67187 417.71871,382.6875 425.61715,376.17187 433.125,369.125 440.17184,361.61718 446.68746,353.71875 452.67187,345.42968 458.125,336.75 463.02343,327.70312 467.34375,318.3125 471.08593,308.57812 474.25,298.5 476.76562,288.15625 478.56246,277.625 479.64059,266.90625 480,256 479.76559,247.28906 479.06246,238.65625 477.89059,230.10156 476.25,221.625 474.16403,213.27343 471.65621,205.09375 468.72653,197.08593 465.375,189.25 461.60934,181.60157 457.43746,174.15625 452.85934,166.91406 447.875,159.875 436.78125,146.65625 424.25,134.75 446.75,112.5z M335.25,0.75L414.5,80 335.25,159.25 312.75,136.75 353.5,96 192,96 181.09375,96.35937 170.375,97.43750 159.84375,99.23438 149.5,101.75 139.42187,104.91407 129.6875,108.65625 120.29687,112.97657 111.25,117.875 102.57031,123.32813 94.28125,129.3125 86.38281,135.82812 78.875,142.875 71.82812,150.38281 65.3125,158.28125 59.32812,166.57032 53.875,175.25 48.97656,184.29687 44.65625,193.6875 40.91406,203.42187 37.75,213.5 35.23437,223.84376 33.4375,234.37501 32.35937,245.09375 32,256 32.24218,264.60156 32.96875,273.15625 34.17968,281.66406 35.875,290.125 38.01562,298.48437 40.5625,306.6875 43.51562,314.73437 46.875,322.625 50.64062,330.32031 54.81249,337.78125 59.39062,345.00781 64.375,352 75.46875,365.125 88,377 65.25,399.75 57.71875,392.71093 50.625,385.34375 43.96875,377.64843 37.75,369.625 31.96875,361.3125 26.625,352.75 21.71875,343.9375 17.25,334.875 13.25781,325.59375 9.78125,316.125 6.82031,306.46875 4.375,296.625 2.46093,286.63281 1.09375,276.53125 0.27343,266.32031 0,256 0.42968,242.875 1.71875,230 3.86718,217.375 6.875,205 10.66406,192.94532 15.15625,181.28125 20.35156,170.00781 26.25,159.125 32.8125,148.67968 40,138.71875 47.8125,129.24220 56.25,120.25 65.24218,111.81250 74.71875,104.00000 84.67968,96.81250 95.125,90.25 106.00781,84.35157 117.28125,79.15627 128.94531,74.66408 141,70.875 153.375,67.86719 166,65.71875 178.875,64.42968 192,64 353.5,64 312.75,23.25 335.25,0.75z" /></g></svg>',
    'Volume0': '<svg xmlns="http://www.w3.org/2000/svg" height="26" width="26" viewBox="0 0 26 26"><g><path transform="rotate(0,13,13) translate(0,0) scale(0.05078,0.05078) " fill="#FFFFFF" d="M160,118.75L86.75,192 32,192 32,320 86.75,320 160,393.25 160,118.75z M169.25,64L192,64 192,448 169.5,448 73.25,352 0,352 0,160 73.25,160 169.25,64z" /></g></svg>',
    'Volume1': '<svg xmlns="http://www.w3.org/2000/svg" height="26" width="26" viewBox="0 0 26 26"><g><path transform="rotate(0,13,13) translate(0,0) scale(0.05078,0.05078) " fill="#FFFFFF" d="M282.5,165.5L291.08593,174.93751 298.59375,185 305.02343,195.6875 310.375,207 314.58593,218.78125 317.59375,230.875 319.39843,243.28125 320,256 319.39843,268.71875 317.59375,281.125 314.58593,293.21875 310.375,305 305.02343,316.3125 298.59375,327 291.08593,337.0625 282.5,346.5 260,324 266.35937,316.99218 271.9375,309.46875 276.73437,301.42968 280.75,292.875 283.92187,283.96093 286.1875,274.84375 287.54687,265.52343 288,256 287.54687,246.47657 286.1875,237.15625 283.92187,228.03906 280.75,219.125 276.73437,210.57031 271.9375,202.53125 266.35937,195.00781 260,188 282.5,165.5z M160,118.75L86.75,192 32,192 32,320 86.75,320 160,393.25 160,118.75z M169.25,64L192,64 192,448 169.5,448 73.25,352 0,352 0,160 73.25,160 169.25,64z" /></g></svg>',
    'Volume2': '<svg xmlns="http://www.w3.org/2000/svg" height="26" width="26" viewBox="0 0 26 26"><g><path transform="rotate(0,13,13) translate(0,0) scale(0.05078,0.05078) " fill="#FFFFFF" d="M282.5,165.5L291.08593,174.93751 298.59375,185 305.02343,195.6875 310.375,207 314.58593,218.78125 317.59375,230.875 319.39843,243.28125 320,256 319.39843,268.71875 317.59375,281.125 314.58593,293.21875 310.375,305 305.02343,316.3125 298.59375,327 291.08593,337.0625 282.5,346.5 260,324 266.35937,316.99218 271.9375,309.46875 276.73437,301.42968 280.75,292.875 283.92187,283.96093 286.1875,274.84375 287.54687,265.52343 288,256 287.54687,246.47657 286.1875,237.15625 283.92187,228.03906 280.75,219.125 276.73437,210.57031 271.9375,202.53125 266.35937,195.00781 260,188 282.5,165.5z M160,118.75L86.75,192 32,192 32,320 86.75,320 160,393.25 160,118.75z M350.5,97.5L358.14843,105.63671 365.34375,114.04688 372.08593,122.73047 378.375,131.6875 384.21093,140.91796 389.59375,150.42187 394.52343,160.19921 399,170.25 402.98437,180.50390 406.4375,190.89064 409.35937,201.41017 411.75,212.0625 413.60937,222.84765 414.9375,233.76562 415.73437,244.81640 416,256 415.73437,267.18359 414.9375,278.23437 413.60937,289.15234 411.75,299.9375 409.35937,310.58984 406.4375,321.10937 402.98437,331.49609 399,341.75 394.52343,351.80078 389.59375,361.57812 384.21093,371.08203 378.375,380.3125 372.08593,389.26953 365.34375,397.95312 358.14843,406.36328 350.5,414.5 327.75,391.75 334.36328,384.81640 340.57812,377.64062 346.39453,370.22265 351.8125,362.5625 356.83203,354.66015 361.45312,346.51562 365.67578,338.12890 369.5,329.5 372.89843,320.69531 375.84375,311.78125 378.33593,302.75781 380.375,293.625 381.96093,284.38281 383.09375,275.03125 383.77343,265.57031 384,256 383.77343,246.42968 383.09375,236.96875 381.96093,227.61718 380.375,218.375 378.33593,209.24218 375.84375,200.21875 372.89843,191.30468 369.5,182.5 365.67578,173.87109 361.45312,165.48439 356.83203,157.33985 351.8125,149.43751 346.39453,141.77735 340.57812,134.35939 334.36328,127.18360 327.75,120.25 350.5,97.5z M169.25,64L192,64 192,448 169.5,448 73.25,352 0,352 0,160 73.25,160 169.25,64z" /></g></svg>',
    'Volume3': '<svg xmlns="http://www.w3.org/2000/svg" height="26" width="26" viewBox="0 0 26 26"><g><path transform="rotate(0,13,13) translate(0,0) scale(0.05078,0.05078) " fill="#FFFFFF" d="M282.5,165.5L291.08593,174.93751 298.59375,185 305.02343,195.6875 310.375,207 314.58593,218.78125 317.59375,230.875 319.39843,243.28125 320,256 319.39843,268.71875 317.59375,281.125 314.58593,293.21875 310.375,305 305.02343,316.3125 298.59375,327 291.08593,337.0625 282.5,346.5 260,324 266.35937,316.99218 271.9375,309.46875 276.73437,301.42968 280.75,292.875 283.92187,283.96093 286.1875,274.84375 287.54687,265.52343 288,256 287.54687,246.47657 286.1875,237.15625 283.92187,228.03906 280.75,219.125 276.73437,210.57031 271.9375,202.53125 266.35937,195.00781 260,188 282.5,165.5z M160,118.75L86.75,192 32,192 32,320 86.75,320 160,393.25 160,118.75z M350.5,97.5L358.14843,105.63671 365.34375,114.04688 372.08593,122.73047 378.375,131.6875 384.21093,140.91796 389.59375,150.42187 394.52343,160.19921 399,170.25 402.98437,180.50390 406.4375,190.89064 409.35937,201.41017 411.75,212.0625 413.60937,222.84765 414.9375,233.76562 415.73437,244.81640 416,256 415.73437,267.18359 414.9375,278.23437 413.60937,289.15234 411.75,299.9375 409.35937,310.58984 406.4375,321.10937 402.98437,331.49609 399,341.75 394.52343,351.80078 389.59375,361.57812 384.21093,371.08203 378.375,380.3125 372.08593,389.26953 365.34375,397.95312 358.14843,406.36328 350.5,414.5 327.75,391.75 334.36328,384.81640 340.57812,377.64062 346.39453,370.22265 351.8125,362.5625 356.83203,354.66015 361.45312,346.51562 365.67578,338.12890 369.5,329.5 372.89843,320.69531 375.84375,311.78125 378.33593,302.75781 380.375,293.625 381.96093,284.38281 383.09375,275.03125 383.77343,265.57031 384,256 383.77343,246.42968 383.09375,236.96875 381.96093,227.61718 380.375,218.375 378.33593,209.24218 375.84375,200.21875 372.89843,191.30468 369.5,182.5 365.67578,173.87109 361.45312,165.48439 356.83203,157.33985 351.8125,149.43751 346.39453,141.77735 340.57812,134.35939 334.36328,127.18360 327.75,120.25 350.5,97.5z M169.25,64L192,64 192,448 169.5,448 73.25,352 0,352 0,160 73.25,160 169.25,64z M418.25,29.75L429.1875,41.23439 439.5,53.18752 449.1875,65.60939 458.25,78.5 466.64843,91.78126 474.34375,105.37503 481.33593,119.28127 487.625,133.5 493.21090,148.01564 498.09371,162.81251 502.27343,177.89062 505.75,193.25 508.48437,208.79689 510.4375,224.43751 511.60937,240.17187 512,256 511.60937,271.92968 510.4375,287.71875 508.48437,303.36718 505.75,318.875 502.27343,334.17968 498.09371,349.21875 493.21090,363.99218 487.625,378.5 481.33593,392.71875 474.34375,406.625 466.64843,420.21875 458.25,433.5 449.1875,446.39062 439.5,458.8125 429.1875,470.76562 418.25,482.25 395.5,459.5 405.34375,449.16406 414.625,438.40625 423.34375,427.22656 431.5,415.625 439.0625,403.67187 446,391.4375 452.3125,378.92187 458,366.125 463.04684,353.07031 467.43746,339.78125 471.17187,326.25781 474.25,312.5 476.65625,298.5625 478.375,284.5 479.40625,270.3125 479.75,256 479.40625,241.6875 478.375,227.5 476.65625,213.4375 474.25,199.5 471.17187,185.74218 467.43746,172.21875 463.04684,158.92968 458,145.875 452.3125,133.07812 446,120.5625 439.0625,108.32812 431.5,96.375 423.34375,84.77343 414.625,73.59375 405.34375,62.83593 395.5,52.5 418.25,29.75z" /></g></svg>',
    'Volumex': '<svg xmlns="http://www.w3.org/2000/svg" height="26" width="26" viewBox="0 0 26 26"><g><path transform="rotate(0,11.5,11.5) translate(0.12193,0) scale(0.05133,0.05133) " fill="#ffffff" d="M283.25,164.75L352,233.25 420.75,164.75 443.25,187.25 374.75,256 443.25,324.75 420.75,347.25 352,278.75 283.25,347.25 260.75,324.75 329.25,256 260.75,187.25 283.25,164.75z M160,118.75L86.75,192 32,192 32,320 86.75,320 160,393.25 160,118.75z M169.25,63.99999L192,63.99999 192,448 169.25,448 73.25,352 2.84217E-14,352 2.84217E-14,160 73.25,160 169.25,63.99999z" /></g></svg>',
    'ChevronUp': '<svg xmlns="http://www.w3.org/2000/svg" height="16" width="16" viewBox="0 0 16 16"><g><path transform="rotate(0,8,8) translate(0,2.02471) scale(0.16872,0.16872) " fill="#FFFFFF" d="M48,18.32812L94.82812,65.15625 89.15625,70.82812 48,29.67187 6.84374,70.82812 1.17187,65.15625 48,18.32812z" /></g></svg>',
    'Playlist': '<svg xmlns="http://www.w3.org/2000/svg" height="26" width="26" viewBox="0 0 26 26"><g><path transform="rotate(0,13,13) translate(0,-1) scale(0.05078,0.05078) " fill="#FFFFFF" d="M0,416L512,416 512,448 0,448 0,416z M0,320L512,320 512,352 0,352 0,320z M160,224L512,224 512,256 112,256 160,224z M26.5,147.25L26.5,236.75 89,192 26.5,147.25z M112,128L512,128 512,160 160,160 112,128z M0,96L134.5,192 0,288 0,96z" /></g></svg>',
    'l_play': '<svg xmlns="http://www.w3.org/2000/svg" height="19" width="19" viewBox="0 0 19 19"><g><path transform="rotate(0,9.5,9.5) translate(-0.63333,0) scale(0.03958,0.03958) " fill="#FFFFFF" d="M160,93.5L160,418.5 392.25,256 160,93.5z M128,32L448,256 128,480 128,32z" /></g></svg>',
    'l_add': '<svg xmlns="http://www.w3.org/2000/svg" height="19" width="19" viewBox="0 0 19 19"><g><path transform="rotate(0,9.5,9.5) translate(0,0) scale(0.03958,0.03958) " fill="#FFFFFF" d="M224,0L256,0 256,224 480,224 480,256 256,256 256,480 224,480 224,256 0,256 0,224 224,224 224,0z" /></g></svg>',
    'l_dl': '<svg xmlns="http://www.w3.org/2000/svg" height="20" width="20" viewBox="0 0 20 20"><g><path transform="rotate(0,10,10) translate(1,0) scale(0.03906,0.03906) " fill="#FFFFFF" d="M96,480L384,480 384,512 96,512 96,480z M224,0L256,0 256,362.25 372.75,244.75 395.25,267.25 240,423.75 84.75,267.25 107.25,244.75 224,362.25 224,0z" /></g></svg>',
    'l_rm': '<svg xmlns="http://www.w3.org/2000/svg" height="20" width="20" viewBox="0 0 20 20"><g><path transform="rotate(0,10,10) translate(0,0) scale(0.04166,0.04166) " fill="#FFFFFF" d="M0,224L480,224 480,256 0,256 0,224z" /></g></svg>',
}

_SVG.update({
    'm_play': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M8 5v14l11-7z"/></svg>',
    'm_pause': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M6 19h4V5H6v14zm8-14v14h4V5h-4z"/></svg>',
    'm_next': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M6 18l8.5-6L6 6v12zM16 6v12h2V6h-2z"/></svg>',
    'm_prev': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M6 6h2v12H6zm3.5 6l8.5 6V6z"/></svg>',
    'm_shuffle': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M10.59 9.17L5.41 4 4 5.41l5.17 5.17 1.42-1.41zM14.5 4l2.04 2.04L4 18.59 5.41 20 17.96 7.46 20 9.5V4h-5.5zm.33 9.41l-1.41 1.41 3.13 3.13L14.5 20H20v-5.5l-2.04 2.04-3.13-3.13z"/></svg>',
    'm_repeat': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M7 7h10v3l4-4-4-4v3H5v6h2V7zm10 10H7v-3l-4 4 4 4v-3h12v-6h-2v4z"/></svg>',
    'm_repeat_one': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M7 7h10v3l4-4-4-4v3H5v6h2V7zm10 10H7v-3l-4 4 4 4v-3h12v-6h-2v4zm-4-2V9h-1l-2 1v1h1.5v4H13z"/></svg>',
    'm_volup': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M3 9v6h4l5 5V4L7 9H3zm13.5 3c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z"/></svg>',
    'm_voldown': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M18.5 12c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM5 9v6h4l5 5V4L9 9H5z"/></svg>',
    'm_vol0': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M7 9v6h4l5 5V4l-5 5H7z"/></svg>',
    'm_volx': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M16.5 12c0-1.77-1.02-3.29-2.5-4.03v2.21l2.45 2.45c.03-.2.05-.41.05-.63zm2.5 0c0 .94-.2 1.82-.54 2.64l1.51 1.51C20.63 14.91 21 13.5 21 12c0-4.28-2.99-7.86-7-8.77v2.06c2.89.86 5 3.54 5 6.71zM4.27 3L3 4.27 7.73 9H3v6h4l5 5v-6.73l4.25 4.25c-.67.52-1.42.93-2.25 1.18v2.06c1.38-.31 2.63-.95 3.69-1.81L19.73 21 21 19.73l-9-9L4.27 3zM12 4L9.91 6.09 12 8.18V4z"/></svg>',
    'm_queue': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M15 6H3v2h12V6zm0 4H3v2h12v-2zM3 16h8v-2H3v2zM17 6v8.18c-.31-.11-.65-.18-1-.18-1.66 0-3 1.34-3 3s1.34 3 3 3 3-1.34 3-3V8h3V6h-5z"/></svg>',
    'm_pladd': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M14 10H2v2h12v-2zm0-4H2v2h12V6zm4 8v-4h-2v4h-4v2h4v4h2v-4h4v-2h-4zM2 16h8v-2H2v2z"/></svg>',
    'm_lyrics': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M20 2H4c-1.1 0-2 .9-2 2v18l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2zm-2 12H6v-2h12v2zm0-3H6V9h12v2zm0-3H6V6h12v2z"/></svg>',
})


_SVG.update({
    'm_align_left': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M3 5h18v2H3V5zm0 4h12v2H3V9zm0 4h18v2H3v-2zm0 4h12v2H3v-2z"/></svg>',
    'm_align_center': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M3 5h18v2H3V5zm3 4h12v2H6V9zm-3 4h18v2H3v-2zm3 4h12v2H6v-2z"/></svg>',
    'm_align_right': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M3 5h18v2H3V5zm6 4h12v2H9V9zm-6 4h18v2H3v-2zm6 4h12v2H9v-2z"/></svg>',
    'm_fontsize': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M9 4v3h5v12h3V7h5V4H9zm-6 8h3v7h3v-7h3V9H3v3z"/></svg>',
    'm_font': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><g fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 19L8.5 5l5 14M5.4 14.2h6.2"/><circle cx="17.5" cy="15.5" r="2.5"/><path d="M20 13v6"/></g></svg>',
})

_ALIGN_ICON = {'left': 'm_align_left', 'center': 'm_align_center', 'right': 'm_align_right'}


_MUSIC_CFG_DIR = os.path.join(app_paths.config_dir, 'music')
_MUSIC_SETTINGS_FILE = os.path.join(_MUSIC_CFG_DIR, 'music_settings.json')
DEFAULT_SOURCES = [ytmusic.SOURCE]
MAX_SEARCH_SIZE = 50
SLOW_OR_GATED_SOURCES = ()
QUALITY_TIERS = ['lossless', 'mp3', 'aac', 'other']

@dataclass
class MusicSettings:
    download_dir: str = field(default_factory=lambda: os.path.join(app_paths.download_root, 'music'))
    preferred_sources: list[str] = field(default_factory=lambda: list(DEFAULT_SOURCES))
    quality_filters: list[str] = field(default_factory=lambda: list(QUALITY_TIERS))
    search_size_per_source: int = MAX_SEARCH_SIZE
    max_concurrent_searches: int = 16
    lyrics_font_family: str = ''
    lyrics_custom_font_path: str = ''
    lyrics_font_scale: float = 1.0
    lyrics_align: str = 'center'
    reduce_motion: bool = False
    sls_autologin: bool = True

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}

    @classmethod
    def from_dict(cls, data: dict) -> 'MusicSettings':
        data = dict(data)
        data['preferred_sources'] = list(DEFAULT_SOURCES)  # legacy musicdl client names no longer exist
        size = data.get('search_size_per_source')
        if not isinstance(size, int) or size < MAX_SEARCH_SIZE:
            data['search_size_per_source'] = MAX_SEARCH_SIZE
        if not isinstance(data.get('max_concurrent_searches'), int) or data['max_concurrent_searches'] < 16:
            data['max_concurrent_searches'] = 16
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})

def load_settings() -> MusicSettings:
    if os.path.isfile(_MUSIC_SETTINGS_FILE):
        try:
            with open(_MUSIC_SETTINGS_FILE, 'r', encoding='utf-8') as fh:
                data = json.load(fh)
            return MusicSettings.from_dict(data)
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning('Failed to load music settings: %s — using defaults', exc)
    return MusicSettings()

def save_settings(s: MusicSettings) -> None:
    os.makedirs(_MUSIC_CFG_DIR, exist_ok=True)
    try:
        with open(_MUSIC_SETTINGS_FILE, 'w', encoding='utf-8') as fh:
            json.dump(s.to_dict(), fh, indent=2)
    except OSError as exc:
        logger.error('Failed to save music settings: %s', exc)
settings = load_settings()

def apply_settings(**kwargs) -> None:
    for key, value in kwargs.items():
        if hasattr(settings, key):
            setattr(settings, key, value)
    save_settings(settings)

music_settings, apply_music_settings = settings, apply_settings


def available_sources() -> list[str]:
    return [ytmusic.SOURCE]


def _filter_by_quality(songs: list[Song]) -> list[Song]:
    allowed = set(settings.quality_filters)
    if not allowed or allowed >= set(('lossless', 'mp3', 'aac', 'other')):
        return songs
    return [s for s in songs if getattr(s, 'quality_tier', None) in allowed]


def search_streaming(query: str, on_source_done, sources=None, use_cache: bool=True, is_cancelled=None,
                     per_source_timeout=None) -> list[Song]:
    songs = _filter_by_quality(ytmusic.search_songs(query, settings.search_size_per_source))
    if songs and not (is_cancelled and is_cancelled()):
        on_source_done(songs)
    return songs


def fetch_fallback_cover_url(song: Song) -> str | None:
    if not song.cover_url:
        metadata.enrich(song)
    return song.cover_url


music_service = types.SimpleNamespace(available_sources=available_sources, search_streaming=search_streaming,
                                      fetch_fallback_cover_url=fetch_fallback_cover_url)


try:
    if sys.platform != 'win32':
        raise ImportError('Windows only')
    from winrt.windows.foundation import Uri
    from winrt.windows.media import MediaPlaybackStatus, MediaPlaybackType, SystemMediaTransportControlsButton as Button, SystemMediaTransportControlsTimelineProperties
    from winrt.windows.media.playback import MediaPlayer
    from winrt.windows.storage.streams import RandomAccessStreamReference
except ImportError as exc:
    MediaPlayer = None
    if sys.platform == 'win32':
        logger.warning('Media overlay disabled, missing winrt package: %s', exc)


class MediaControls(QObject):
    _pressed = Signal(object)
    _seek_requested = Signal(int)

    def __init__(self, player):
        super().__init__(player)
        self._p = player
        self._ref_pos, self._ref_t = 0, time.monotonic()

        self._mp = MediaPlayer()
        self._mp.command_manager.is_enabled = False
        self._c = self._mp.system_media_transport_controls
        self._c.is_enabled = True
        self._c.is_play_enabled = self._c.is_pause_enabled = True
        self._c.add_button_pressed(lambda s, a: self._pressed.emit(a.button))
        self._c.add_playback_position_change_requested(lambda s, a: self._seek_requested.emit(int(a.requested_playback_position.total_seconds() * 1000)))
        self._actions = {Button.PLAY: player.resume, Button.PAUSE: player.pause, Button.NEXT: player.next, Button.PREVIOUS: player.previous, Button.STOP: player.stop}
        self._status = {'playing': MediaPlaybackStatus.PLAYING, 'paused': MediaPlaybackStatus.PAUSED, 'stopped': MediaPlaybackStatus.STOPPED}
        self._pressed.connect(lambda b: self._actions.get(b, lambda: None)())
        self._seek_requested.connect(player.seek)
        player.song_changed.connect(self._on_song)
        player.state_changed.connect(self._on_state)
        player.queue_changed.connect(self._sync_buttons)
        player.duration_changed.connect(lambda _: self._sync_timeline())
        player.position_changed.connect(self._on_position)

    def _on_song(self, song) -> None:
        u = self._c.display_updater
        u.type = MediaPlaybackType.MUSIC
        m = u.music_properties
        m.title, m.artist, m.album_title = song.song_name or '', song.singers or '', song.album or ''
        try:
            u.thumbnail = RandomAccessStreamReference.create_from_uri(Uri(song.cover_url)) if song.cover_url else None
        except Exception:
            logger.debug('Media overlay cover failed for %r', song.cover_url)
        u.update()
        self._sync_buttons()

    def _on_state(self, state: str) -> None:
        self._c.playback_status = self._status.get(state, MediaPlaybackStatus.STOPPED)
        self._sync_buttons()
        self._sync_timeline()

    def _sync_buttons(self) -> None:
        self._c.is_next_enabled = self._p.has_next
        self._c.is_previous_enabled = self._p.has_previous

    def _sync_timeline(self) -> None:
        dur = self._p.duration
        if dur <= 0:
            return
        self._ref_pos, self._ref_t = self._p.position, time.monotonic()
        t = SystemMediaTransportControlsTimelineProperties()
        t.start_time = t.min_seek_time = timedelta(0)
        t.end_time = t.max_seek_time = timedelta(milliseconds=dur)
        t.position = timedelta(milliseconds=self._ref_pos)
        self._c.update_timeline_properties(t)

    def _on_position(self, pos: int) -> None:
        expected = self._ref_pos + (time.monotonic() - self._ref_t) * 1000 * self._p.is_playing
        if abs(pos - expected) > 1500:
            self._sync_timeline()


def _attach_media_controls(player):
    if MediaPlayer is None:
        return None
    try:
        return MediaControls(player)
    except Exception:
        logger.warning('Media overlay init failed', exc_info=True)
        return None


_PLAYBACK_STATE_LABELS = {QMediaPlayer.PlaybackState.PlayingState: 'playing', QMediaPlayer.PlaybackState.PausedState: 'paused', QMediaPlayer.PlaybackState.StoppedState: 'stopped'}

class MusicPreviewPlayer(QObject):
    state_changed = Signal(str)
    position_changed = Signal(int)
    duration_changed = Signal(int)
    song_changed = Signal(object)
    queue_changed = Signal()
    error = Signal(str)
    repeat_changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._player = QMediaPlayer(self)
        self._audio_output = QAudioOutput(self)
        self._player.setAudioOutput(self._audio_output)
        self._player.playbackStateChanged.connect(self._on_state_changed)
        self._player.positionChanged.connect(self._on_position_changed)
        self._player.durationChanged.connect(self.duration_changed.emit)
        self._player.errorOccurred.connect(self._on_error)
        self._player.mediaStatusChanged.connect(self._on_media_status_changed)
        self._current_song: Song | None = None
        self._queue: list[Song] = []
        self._pos_of: dict[str, int] = {}
        self._urls: dict[str, str] = {}
        self._order: list[int] = []
        self._index = -1
        self._pending_seek = 0
        self._last_pos = 0
        self._generation = 0
        self._failed = True
        self._repeat = 0
        self._shuffle = False
        self._media_controls = _attach_media_controls(self)

    def set_queue(self, songs: list[Song], urls: dict[str, str]) -> None:
        current = self._current_song
        if len(songs) == len(self._queue) and all(a.key == b.key for a, b in zip(songs, self._queue)):
            self._urls.update(urls)
            return
        self._queue = list(songs)
        self._pos_of = {x.key: i for i, x in enumerate(self._queue)}
        self._urls.update(urls)
        self._rebuild_order(current)
        self.queue_changed.emit()

    def _rebuild_order(self, keep_song: Song | None=None) -> None:
        n = len(self._queue)
        self._order = list(range(n))
        if self._shuffle:
            random.shuffle(self._order)
        song_idx = self._pos_of.get(keep_song.key) if keep_song is not None else None
        if song_idx is not None:
            if self._shuffle:
                j = self._order.index(song_idx)
                self._order[0], self._order[j] = self._order[j], self._order[0]
            self._index = self._order.index(song_idx)
        else:
            self._index = -1

    def set_repeat(self, mode: int) -> None:
        mode = max(0, min(2, int(mode)))
        if mode != self._repeat:
            self._repeat = mode
            self.repeat_changed.emit(mode)

    def cycle_repeat(self) -> None:
        self.set_repeat((self._repeat + 1) % 3)

    @property
    def repeat(self) -> int:
        return self._repeat

    def set_shuffle(self, enabled: bool) -> None:
        self._shuffle = enabled
        self._rebuild_order(self._current_song)

    @property
    def shuffle(self) -> bool:
        return self._shuffle

    def play_song(self, song: Song, url: str, queue: list[Song] | None=None, urls: dict[str, str] | None=None,
                  start_ms: int=0) -> None:
        self._pending_seek = max(0, int(start_ms or 0))
        if queue is not None:
            self.set_queue(queue, urls or {})
        elif song.key not in self._pos_of:
            self._pos_of[song.key] = len(self._queue)
            self._queue.append(song)
            self._rebuild_order(self._current_song)
        song_idx = self._pos_of.get(song.key)
        if song_idx is not None:
            self._index = self._order.index(song_idx)
        self._urls[song.key] = url
        self._play_current()

    def _play_current(self) -> None:
        if not 0 <= self._index < len(self._order):
            return
        song = self._queue[self._order[self._index]]
        url = self._urls.get(song.key)
        if not url:
            self.error.emit(tr('music.no_preview_content'))
            return
        self._current_song = song
        self._generation += 1
        self._failed = True
        self._last_pos = self._pending_seek
        self._player.stop()
        self._player.setSource(QUrl())
        self.song_changed.emit(song)
        if stream.is_sentinel(url):
            submit(stream.prepare, args=(song,), on_done=partial(self._resolved, self._generation),
                   on_error=partial(self._resolve_failed, self._generation))
        else:
            self._open(url)

    def _open(self, url: str) -> None:
        self._failed = False
        self._player.setSource(QUrl(url))
        self._player.play()
        self._prefetch_next()

    def _prefetch_next(self) -> None:
        nxt = self._index + 1
        if nxt >= len(self._order):
            if not self._repeat:
                return
            nxt = 0
        if not 0 <= nxt < len(self._order):
            return
        song = self._queue[self._order[nxt]]
        if song is not self._current_song and stream.is_sentinel(self._urls.get(song.key)):
            submit(stream.prepare, args=(song,), on_error=lambda err: logger.debug('Prefetch failed: %s', err))

    def _resolved(self, generation: int, url: str) -> None:
        if generation == self._generation and self._current_song is not None:
            self._open(url)

    def _resolve_failed(self, generation: int, err) -> None:
        if generation == self._generation and self._current_song is not None:
            self.error.emit(str(err)[:120])

    def _on_position_changed(self, position: int) -> None:
        if position > 0 and not self._failed and not self._pending_seek:
            self._last_pos = position
        self.position_changed.emit(position)

    @property
    def resume_position(self) -> int:
        return self._last_pos

    def next(self) -> None:
        if not self._order:
            return
        nxt = self._index + 1
        if nxt >= len(self._order):
            if not self._repeat:
                return
            nxt = 0
        self._index = nxt
        self._play_current()

    def previous(self) -> None:
        if not self._order:
            return
        prv = self._index - 1
        if prv < 0:
            if not self._repeat:
                prv = 0
            else:
                prv = len(self._order) - 1
        self._index = prv
        self._play_current()

    @property
    def has_next(self) -> bool:
        return self._index + 1 < len(self._order) or self._repeat

    @property
    def has_previous(self) -> bool:
        return self._index > 0 or self._repeat

    def pause(self) -> None:
        self._player.pause()

    def resume(self) -> None:
        self._player.play()

    def toggle_play_pause(self) -> None:
        if self.is_playing:
            self.pause()
        else:
            self.resume()

    def stop(self) -> None:
        self._generation += 1
        self._failed = True
        self._player.stop()
        self._current_song = None

    def seek(self, position_ms: int) -> None:
        self._last_pos = max(0, position_ms)
        self._player.setPosition(position_ms)

    def set_volume(self, volume: float) -> None:
        self._audio_output.setMuted(False)
        self._audio_output.setVolume(max(0.0, min(1.0, volume)))

    def set_muted(self, muted: bool) -> None:
        self._audio_output.setMuted(muted)

    @property
    def is_muted(self) -> bool:
        return self._audio_output.isMuted()

    @property
    def volume(self) -> float:
        return self._audio_output.volume()

    @property
    def position(self) -> int:
        return self._player.position()

    @property
    def duration(self) -> int:
        return self._player.duration()

    @property
    def current_song(self) -> Song | None:
        return self._current_song

    @property
    def is_playing(self) -> bool:
        return self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState

    def _on_state_changed(self, state) -> None:
        self.state_changed.emit(_PLAYBACK_STATE_LABELS.get(state, 'stopped'))

        try:
            from src.gui.settings_page import get_sound_manager
            get_sound_manager().set_media_playing('music', state == QMediaPlayer.PlaybackState.PlayingState, owner=self)
        except Exception:
            logger.debug('Ambiance ducking update failed', exc_info=True)

    def _on_media_status_changed(self, status) -> None:
        ready = (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia)
        if status in ready and self._pending_seek and self._player.isSeekable():
            position, self._pending_seek = self._pending_seek, 0
            self._player.setPosition(position)
        if status == QMediaPlayer.MediaStatus.EndOfMedia and not self._failed:
            duration = self._player.duration()
            if duration > 0 and self._last_pos < duration - 5000:
                self._on_error(None, 'Stream ended early')
                return
            if self._repeat == 2 and self._current_song is not None:
                self._player.setPosition(0)
                self._player.play()
            elif self.has_next:
                self.next()
            else:
                self.stop()

    def _on_error(self, error, error_string: str) -> None:
        if self._failed:
            return
        self._failed = True
        logger.warning('Music preview player error: %s', error_string)
        self.error.emit(error_string)


def close_http_client() -> None:
    try:
        _http.close()
    except Exception:
        pass


def _format_ms(ms: int) -> str:
    s = max(0, ms) // 1000
    return f'{s // 60}:{s % 60:02d}'


def _format_source(src: str) -> str:
    for suf in ('MusicClient', 'Client'):
        if src and src.endswith(suf):
            return src[:-len(suf)] or src
    return src or ''


def _first_artist(song) -> str:
    return (song.singers or '').split(',')[0].strip()


def _playable(song) -> bool:
    return isinstance(song.download_url, str) and bool(song.download_url)


_RECENT_LIMIT = 100
_RECENT_FILE = os.path.join(app_paths.config_dir, 'pirachest_music_recent.json')


def _load_recent() -> list:
    try:
        with open(_RECENT_FILE, 'r', encoding='utf-8') as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return []
    if not isinstance(raw, list):
        return []
    songs = []
    for item in raw[:_RECENT_LIMIT]:
        if not isinstance(item, dict):
            continue
        try:
            songs.append(Song.from_dict(item))
        except Exception:
            continue
    return songs


def _save_recent(songs: list) -> None:
    payload = []
    for song in songs[:_RECENT_LIMIT]:
        try:
            data = song.to_dict()
        except Exception:
            continue
        for key in ('raw', 'download_headers', 'download_cookies'):
            data.pop(key, None)
        payload.append(data)
    try:
        os.makedirs(app_paths.config_dir, exist_ok=True)
        tmp = _RECENT_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(payload, fh, ensure_ascii=False)
        os.replace(tmp, _RECENT_FILE)
    except OSError as exc:
        logger.debug('Failed to save recent music: %s', exc)


def _parse_lrc(text: str | None) -> list[tuple[int, str]]:
    out = []
    for line in (text or '').splitlines():
        ms = list(_LRC_RE.finditer(line))
        if ms:
            body = _LRC_RE.sub('', line).strip()
            out += [(int((int(m.group(1)) * 60 + float(m.group(2))) * 1000), body) for m in ms]
    out.sort(key=lambda x: x[0])
    return out


_LRC_NOISE = re.compile(
    r'[\(\[\uff08\u3010][^\)\]\uff09\u3011]*[\)\]\uff09\u3011]|feat\.?.*$|ft\.?.*$|'
    r'karaoke|instrumental|tribute version|originally performed by.*|\u4f34\u594f|\u9ad8\u97f3\u8d28|\u5e26\u526f\u6b4c|'
    r'\u5e26\u7537\u58f0|remix|version', re.I)


def _lrc_clean(text: str) -> str:
    return re.sub(r'\s+', ' ', _LRC_NOISE.sub(' ', text or '')).strip(' -_.')


def _lrc_candidates(song) -> list[tuple[str, str]]:
    title, artist = (song.song_name or '').strip(), _first_artist(song)
    out: list[tuple[str, str]] = []

    def add(t: str, a: str) -> None:
        t, a = t.strip(), a.strip()
        if t and (t, a) not in out:
            out.append((t, a))

    add(title, artist)
    if ' - ' in title:
        left, right = (x.strip() for x in title.split(' - ', 1))
        add(_lrc_clean(right), left)
        add(_lrc_clean(right), artist)
        add(_lrc_clean(left), artist)
    add(_lrc_clean(title), artist)
    add(_lrc_clean(title), '')
    return out[:5]


def _lrc_get(path: str, params: dict):
    for _ in range(2):
        try:
            r = _http.get('https://lrclib.net/api/' + path, params=params, timeout=10, headers=_LRCLIB_HEADERS)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                return None
        except Exception as exc:
            logger.debug('LRCLIB request failed: %s', exc)
    return None


def _lrc_pick(results, duration: int) -> str:
    if not isinstance(results, list):
        results = [results] if results else []
    synced = [r for r in results if isinstance(r, dict) and r.get('syncedLyrics')]
    if synced and duration:
        synced.sort(key=lambda r: abs((r.get('duration') or 0) - duration))
        if abs((synced[0].get('duration') or 0) - duration) > 12:
            synced = []
    if synced:
        return synced[0]['syncedLyrics']
    return ''


def _fetch_lrc_text(song) -> str:
    duration = int(song.duration_s or 0)
    plain = ''
    try:
        for title, artist in _lrc_candidates(song):
            params = {'track_name': title, 'artist_name': artist}
            if song.album:
                params['album_name'] = song.album
            if duration:
                params['duration'] = duration
            if artist:
                data = _lrc_get('get', params)
                if isinstance(data, dict) and data.get('syncedLyrics'):
                    return data['syncedLyrics']
                plain = plain or (data or {}).get('plainLyrics') or ''
            for q in ({'q': f'{title} {artist}'.strip()}, {'track_name': title, 'artist_name': artist} if artist else None):
                if not q:
                    continue
                res = _lrc_get('search', q)
                text = _lrc_pick(res, duration)
                if text:
                    return text
                if not plain and isinstance(res, list):
                    plain = next((r.get('plainLyrics') for r in res if isinstance(r, dict) and r.get('plainLyrics')), '')
    except Exception as exc:
        logger.warning('Lyrics fetch failed for %r: %s', song.song_name, exc)
    if not plain:
        logger.info('No LRCLIB lyrics found for %r', song.song_name)
    return plain


class _LrcSignals(QObject):
    finished = Signal(str, str)


class _LrcTask(QRunnable):
    def __init__(self, song, signals):
        super().__init__()
        self.song, self.signals = song, signals

    def run(self) -> None:
        try:
            text = _fetch_lrc_text(self.song)
        except Exception:
            logger.warning('Lyrics task failed', exc_info=True)
            text = ''
        self.signals.finished.emit(self.song.key, text)


def _unique_path(directory: str, base: str, ext: str) -> str:
    path, n = os.path.join(directory, base + ext), 1
    while os.path.exists(path):
        path = os.path.join(directory, f'{base} ({n}){ext}')
        n += 1
    return path


_CONVERT_EXT = {'.m4a', '.mp4', '.aac', '.webm', '.opus', '.ogg'}


def _ffmpeg() -> str:
    with suppress(Exception):
        from src.core.yt import provider
        path = provider._tool('ffmpeg')
        if os.path.isfile(path):
            return path
    for name in ('ffmpeg_path', 'ffmpeg_exe', 'ffmpeg'):
        with suppress(Exception):
            attr = getattr(stream, name, None)
            path = attr() if callable(attr) else attr
            if isinstance(path, str) and os.path.isfile(path):
                return path
    return shutil.which('ffmpeg') or ''


def _to_mp3(path: str) -> str:
    if os.path.splitext(path)[1].lower() not in _CONVERT_EXT:
        return path
    exe = _ffmpeg()
    if not exe:
        logger.warning('ffmpeg not found, keeping %s', path)
        return path
    base = os.path.splitext(os.path.basename(path))[0]
    out = _unique_path(os.path.dirname(path), base, '.mp3')
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        subprocess.run([exe, '-y', '-v', 'error', '-i', path, '-vn', '-map_metadata', '-1',
                        '-codec:a', 'libmp3lame', '-q:a', '2', out],
                       check=True, capture_output=True, timeout=300, creationflags=flags)
        if not os.path.getsize(out):
            raise OSError('empty output')
    except Exception as exc:
        logger.warning('MP3 conversion failed for %s: %s', path, getattr(exc, 'stderr', None) or exc)
        with suppress(OSError):
            os.remove(out)
        return path
    with suppress(OSError):
        os.remove(path)
    return out


def _fetch_cover(song) -> tuple[bytes | None, str]:
    if not getattr(song, 'cover_url', None):
        return None, ''
    try:
        r = _http.get(song.cover_url, timeout=10)
        r.raise_for_status()
        return r.content, 'image/png' if r.content[:8] == b'\x89PNG\r\n\x1a\n' else 'image/jpeg'
    except Exception:
        return None, ''


def _embed_metadata(path: str, song, lrc: str) -> None:
    ext = os.path.splitext(path)[1].lower()
    title, artist, album = song.song_name or '', song.singers or '', song.album or ''
    cover, mime = _fetch_cover(song)
    try:
        if ext == '.mp3':
            from mutagen.id3 import APIC, ID3, ID3NoHeaderError, SYLT, TALB, TIT2, TPE1, USLT
            try:
                tags = ID3(path)
            except ID3NoHeaderError:
                tags = ID3()
            for cls, v in ((TIT2, title), (TPE1, artist), (TALB, album)):
                if v:
                    tags.setall(cls.__name__, [cls(encoding=3, text=v)])
            if lrc:
                tags.delall('USLT')
                tags.add(USLT(encoding=3, lang='eng', desc='', text=lrc))
                synced = [(line, ms) for ms, line in _parse_lrc(lrc)]
                tags.delall('SYLT')
                if synced:
                    tags.add(SYLT(encoding=3, lang='eng', format=2, type=1, desc='', text=synced))
            if cover:
                tags.delall('APIC')
                tags.add(APIC(encoding=3, mime=mime, type=3, desc='Cover', data=cover))
            tags.save(path)
        elif ext in ('.flac', '.ogg'):
            from mutagen.flac import FLAC, Picture
            from mutagen.oggvorbis import OggVorbis
            audio = FLAC(path) if ext == '.flac' else OggVorbis(path)
            for k, v in (('title', title), ('artist', artist), ('album', album), ('LYRICS', lrc)):
                if v:
                    audio[k] = v
            if cover:
                pic = Picture()
                pic.data, pic.type, pic.mime, pic.desc = cover, 3, mime, 'Cover'
                if ext == '.flac':
                    audio.clear_pictures()
                    audio.add_picture(pic)
                else:
                    audio['metadata_block_picture'] = [base64.b64encode(pic.write()).decode('ascii')]
            audio.save()
        elif ext in ('.m4a', '.mp4', '.aac'):
            from mutagen.mp4 import MP4, MP4Cover
            audio = MP4(path)
            for k, v in (('©nam', title), ('©ART', artist), ('©alb', album), ('©lyr', lrc)):
                if v:
                    audio[k] = [v]
            if cover:
                fmt = MP4Cover.FORMAT_PNG if mime == 'image/png' else MP4Cover.FORMAT_JPEG
                audio['covr'] = [MP4Cover(cover, imageformat=fmt)]
            audio.save()
    except Exception:
        logger.exception('Failed to embed metadata into %s', path)


def _match_key(song) -> tuple[str, str]:
    norm = lambda s: re.sub(r'\s+', ' ', s.strip().lower())
    return norm(song.song_name or ''), norm(_first_artist(song))


class _DlSignals(QObject):
    progress = Signal(int, int)
    finished = Signal(bool, str, str)


def _is_legacy(song) -> bool:
    url = song.download_url
    return not (stream.is_sentinel(url) or sls.is_sentinel(url)) and song.source not in (ytmusic.SOURCE, sls.SOURCE)


def _rematch(song) -> None:
    """Point a legacy (musicdl-era) track at its YouTube Music equivalent; saved user data is untouched."""
    name = song.song_name or ''
    hit = next((r for r in ytmusic.search_songs(f'{name} {_first_artist(song)}'.strip(), 5)
                if _tm_contains(name, r.title)), None)
    if hit is None:
        raise RuntimeError('No YouTube Music match for this track')
    song.download_url, song.raw = hit.download_url, hit.raw


def _refresh_url(song) -> str:
    if _is_legacy(song):
        _rematch(song)
    stream.discard(song)
    return song.download_url


class _DownloadTask(QRunnable):
    def __init__(self, songs: list, dest: str):
        super().__init__()
        self.songs, self.dest, self.signals, self._cancelled = songs, dest, _DlSignals(), False

    def cancel(self) -> None:
        self._cancelled = True

    def _fetch(self, song) -> str:
        def progress(done, total, *_):
            self.signals.progress.emit(int(done), int(total or 0))
        if sls.is_sentinel(song.download_url):
            return sls.soulseek.download_song(song, self.dest, progress, lambda: self._cancelled)
        if _is_legacy(song):
            _rematch(song)
        return stream.download(song, self.dest, progress, lambda: self._cancelled)

    def run(self) -> None:
        cands = [s for s in self.songs if _playable(s)]
        if not cands:
            self.signals.finished.emit(False, '', 'No download URL available for this track.')
            return
        err = ''
        for song in cands:
            if self._cancelled:
                break
            try:
                final = self._fetch(song)
            except Exception as exc:
                if self._cancelled:
                    break
                err = str(exc)[:300]
                logger.warning('Download failed for %r via %s (%s)', song.song_name, song.source, err)
                continue
            if not sls.is_sentinel(song.download_url):  # Soulseek files keep their own tags
                final = _to_mp3(final)
                if not song.cover_url or not song.album:
                    metadata.enrich(song)
                _embed_metadata(final, song, _fetch_lrc_text(song))
            self.signals.finished.emit(True, final, '')
            return
        self.signals.finished.emit(False, '', 'Cancelled' if self._cancelled else err or 'All sources failed.')


def _music_dir() -> str:
    return getattr(app_settings, 'download_dir_music', None) or os.path.join(app_settings.download_dir, 'music')


def _tools_job() -> None:
    stream.ensure_tools()
    provider.update_ytdlp_if_stale()


_DISCOVER_CACHE = os.path.join(app_paths.config_dir, 'pirachest_music_discover.pkl')
_WISH_FILE = os.path.join(app_paths.config_dir, 'pirachest_soulseek_wishlist.json')
_SUB_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _discover_job(seed) -> dict:
    with ThreadPoolExecutor(2) as pool:
        radio = pool.submit(ytmusic.radio, stream.video_id(seed)) if seed is not None else None
        data = ytmusic.discover()
        try:
            data['radio'] = radio.result() if radio else []
        except Exception:
            data['radio'] = []
    data['because'] = seed.song_name if seed is not None else ''
    with suppress(Exception):
        os.makedirs(app_paths.config_dir, exist_ok=True)
        with open(_DISCOVER_CACHE + '.tmp', 'wb') as fh:
            pickle.dump(data, fh)
        os.replace(_DISCOVER_CACHE + '.tmp', _DISCOVER_CACHE)
    return data


def _load_discover() -> dict | None:
    try:
        with open(_DISCOVER_CACHE, 'rb') as fh:
            data = pickle.load(fh)
        return data if isinstance(data, dict) and {'radio', 'songs', 'albums', 'artists', 'because'} <= data.keys() else None
    except Exception:
        return None


def _load_wishes() -> list:
    try:
        with open(_WISH_FILE, 'r', encoding='utf-8') as fh:
            raw = json.load(fh)
        return [w for w in raw if isinstance(w, dict) and w.get('q')]
    except (OSError, ValueError, TypeError):
        return []


def _save_wishes(wishes: list) -> None:
    with suppress(OSError):
        os.makedirs(app_paths.config_dir, exist_ok=True)
        with open(_WISH_FILE, 'w', encoding='utf-8') as fh:
            json.dump(wishes, fh, ensure_ascii=False)


def _n_songs(n: int) -> str:
    if n == 1:
        return tr('music.one_song').format(n=n)
    return tr('music.n_songs').format(n=n)


class Playlist:
    __slots__ = ('id', 'name', 'songs')

    def __init__(self, id: str, name: str, songs: list | None = None):
        self.id, self.name, self.songs = id, name, songs if songs is not None else []


class PlaylistStore(QObject):
    playlists_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pl: dict[str, Playlist] = {}
        try:
            with open(_PLAYLISTS_FILE, 'r', encoding='utf-8') as fh:
                entries = json.load(fh).get('playlists', [])
        except (OSError, json.JSONDecodeError):
            entries = []
        for e in entries:
            try:
                pid = e.get('id') or uuid.uuid4().hex
                self._pl[pid] = Playlist(pid, e.get('name') or tr('music.untitled'),
                                         [Song.from_dict(d) for d in e.get('songs', [])])
            except Exception:
                logger.exception('Failed to parse a saved playlist entry')

    def _commit(self) -> None:
        try:
            os.makedirs(_PLAYLISTS_DIR, exist_ok=True)
            payload = {'playlists': [{'id': p.id, 'name': p.name, 'songs': [s.to_dict() for s in p.songs]}
                                     for p in self._pl.values()]}
            with open(_PLAYLISTS_FILE + '.tmp', 'w', encoding='utf-8') as fh:
                json.dump(payload, fh)
            os.replace(_PLAYLISTS_FILE + '.tmp', _PLAYLISTS_FILE)
        except OSError as exc:
            logger.error('Failed to save music playlists: %s', exc)
        self.playlists_changed.emit()

    def all_playlists(self) -> list[Playlist]:
        return list(self._pl.values())

    def get(self, pid) -> Playlist | None:
        return self._pl.get(pid)

    def create(self, name: str) -> Playlist:
        pl = Playlist(uuid.uuid4().hex, (name or '').strip() or tr('music.untitled_playlist'))
        self._pl[pl.id] = pl
        self._commit()
        return pl

    def rename(self, pid: str, name: str) -> None:
        if pid in self._pl and name.strip():
            self._pl[pid].name = name.strip()
            self._commit()

    def delete(self, pid: str) -> None:
        if self._pl.pop(pid, None) is not None:
            self._commit()

    def add_song(self, pid: str, song) -> bool:
        pl = self._pl.get(pid)
        if pl is None or any(s.key == song.key for s in pl.songs):
            return False
        pl.songs.append(song)
        self._commit()
        return True

    def remove_song(self, pid: str, key: str) -> None:
        pl = self._pl.get(pid)
        if pl is not None:
            pl.songs = [s for s in pl.songs if s.key != key]
            self._commit()


_icon_cache: dict = {}


def icon_pm(name: str, color: str = '#FFFFFF', size: int = 20) -> QPixmap:
    key = (name, color, size)
    pm = _icon_cache.get(key)
    if pm is None:
        pm = QPixmap(size * 2, size * 2)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        QSvgRenderer(QByteArray(_SVG[name].encode())).render(p)
        p.setCompositionMode(QPainter.CompositionMode_SourceIn)
        p.fillRect(pm.rect(), QColor(color))
        p.end()
        pm.setDevicePixelRatio(2)
        _icon_cache[key] = pm
    return pm


def _fg() -> QColor:
    return QColor(255, 255, 255) if isDarkTheme() else QColor(0, 0, 0)


def _dim(alpha: float = 0.62) -> QColor:
    c = _fg()
    c.setAlphaF(alpha)
    return c


def _tone(c: QColor) -> QColor:
    h, s, l, _ = c.getHsl()
    return QColor.fromHsl(max(h, 0), min(s, 210), min(l, 84))


def _vivid(colors: list) -> QColor:
    return max(colors, key=lambda c: c.getHsv()[1] * c.getHsv()[2]) if colors else QColor('#3a2a4a')


def _placeholder(size: int) -> QPixmap:
    pm = QPixmap(size, size)
    g = QLinearGradient(0, 0, size, size)
    g.setColorAt(0, QColor('#4a3a63'))
    g.setColorAt(1, QColor('#2a2038'))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.fillRect(pm.rect(), g)
    f = QFont()
    f.setPixelSize(size // 2)
    p.setFont(f)
    p.setPen(QColor(255, 255, 255, 110))
    p.drawText(pm.rect(), Qt.AlignCenter, '♪')
    p.end()
    return pm


def _font(px: int, weight=QFont.Normal, family: str = '') -> QFont:
    f = QFont(family) if family else QFont()
    f.setPixelSize(px)
    f.setWeight(weight)
    return f


_ph_cache: dict = {}


def _ph(size: int) -> QPixmap:
    return _ph_cache.setdefault(size, _placeholder(size))


def _draw_scroll(p: QPainter, rect: QRect, text: str, font: QFont, color: QColor, tick: int) -> None:
    fm = QFontMetrics(font)
    over = fm.horizontalAdvance(text) - rect.width()
    p.setFont(font)
    p.setPen(color)
    if tick < 0 or over <= 0:
        p.drawText(rect, int(Qt.AlignVCenter | Qt.AlignLeft), fm.elidedText(text, Qt.ElideRight, rect.width()))
        return
    t = tick % ((over + 6) // 2 + 80)
    off = min(max(0, (t - 25) * 2), over + 6)
    p.save()
    p.setClipRect(rect)
    p.drawText(QRect(rect.x() - off, rect.y(), rect.width() + over + 8, rect.height()), int(Qt.AlignVCenter | Qt.AlignLeft), text)
    p.restore()


class _Ticker:
    def _tick_init(self) -> None:
        self._tick, self._tick_key = 0, None
        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(33)
        self._tick_timer.timeout.connect(self._tick_step)

    def tick_for(self, key) -> int:
        if self._tick_key != key:
            self._tick_key, self._tick = key, 0
        if not self._tick_timer.isActive():
            self._tick_timer.start()
        return self._tick

    def _tick_step(self) -> None:
        if self.underMouse():
            self._tick += 1
        else:
            self._tick_timer.stop()
            self._tick, self._tick_key = 0, None
        self.viewport().update()


class ElidedLabel(QLabel):
    def __init__(self, px=14, weight=QFont.Normal, color=None, parent=None):
        super().__init__(parent)
        self._text, self._color = '', QColor('white' if color is None else color)
        self._font = QFont(self.font())
        self._font.setPixelSize(px)
        self._font.setWeight(weight)
        self.setFixedHeight(QFontMetrics(self._font).height() + 2)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self._tick = -1
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._step)

    def setText(self, t: str) -> None:
        self._text = t or ''
        self.update()

    def _step(self) -> None:
        self._tick += 1
        self.update()

    def enterEvent(self, e):
        self._tick = 0
        self._timer.start()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._timer.stop()
        self._tick = -1
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        _draw_scroll(p, self.rect(), self._text, self._font, self._color, self._tick)


class ClickWidget(QWidget):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()


class IconButton(QToolButton):
    def __init__(self, name: str, size=40, px=20, rotate=0, parent=None):
        super().__init__(parent)
        self._name, self._px, self._rot = name, px, rotate
        self._hover = self._down = False
        self.tint, self.fill, self.accent = QColor('white'), None, QColor('white')
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)

    def setIconName(self, name: str) -> None:
        if name != self._name:
            self._name = name
            self.update()

    def set_colors(self, tint, fill=None, accent=None) -> None:
        self.tint, self.fill = QColor(tint), QColor(fill) if fill else None
        if accent is not None:
            self.accent = QColor(accent)
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = self._down = False
        self.update()

    def mousePressEvent(self, e):
        self._down = True
        self.update()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        self._down = False
        self.update()
        super().mouseReleaseEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.NoPen)
        if self.fill is not None:
            c = self.fill.lighter(108) if self._hover else QColor(self.fill)
            p.setBrush(c.darker(108) if self._down else c)
            p.drawEllipse(r)
        elif self._hover or self._down:
            p.setBrush(QColor(255, 255, 255, 46 if self._down else 28))
            p.drawEllipse(r)
        checked = self.isCheckable() and self.isChecked()
        if not self.isEnabled():
            p.setOpacity(0.35)
        elif self.isCheckable() and not checked:
            p.setOpacity(0.55)
        if self._rot:
            p.translate(self.width() / 2, self.height() / 2)
            p.rotate(self._rot)
            p.translate(-self.width() / 2, -self.height() / 2)
        color = self.accent if checked else self.tint
        p.drawPixmap((self.width() - self._px) // 2, (self.height() - self._px) // 2,
                     icon_pm(self._name, color.name(), self._px))


def _pc(token: str, alpha: int | None = None) -> QColor:
    c = QColor(to_color(palette().get(token, '#888888'), '#888888'))
    if alpha is not None:
        c.setAlpha(alpha)
    return c


def _rgba(c: QColor) -> str:
    return f'rgba({c.red()},{c.green()},{c.blue()},{c.alpha()})'


def _radius(key: str = 'dialog_radius', default: int = 12) -> int:
    try:
        return int(float(str(LAYOUT.get(key, default)).replace('px', '')))
    except ValueError:
        return default


class _ToolButton(IconButton):
    def __init__(self, name: str, size: int = 36, px: int = 20, parent=None):
        super().__init__(name, size, px, parent=parent)
        self._on = False
        register_theme_refresh(self, self.update)

    def setActive(self, on: bool) -> None:
        if on != self._on:
            self._on = on
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        active = self._on or (self.isCheckable() and self.isChecked())
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        rad = min(_radius('btn_radius', 6) + 4, r.height() / 2)
        p.setPen(Qt.NoPen)
        if active:
            c = _pc('accent')
            if self._hover:
                c = c.lighter(110)
            p.setBrush(c.darker(110) if self._down else c)
            p.drawRoundedRect(r, rad, rad)
        elif self._hover or self._down:
            p.setBrush(QColor(255, 255, 255, 48 if self._down else 30))
            p.drawRoundedRect(r, rad, rad)
        if not self.isEnabled():
            p.setOpacity(0.35)
        color = _pc('on_accent') if active else self.tint
        p.drawPixmap((self.width() - self._px) // 2, (self.height() - self._px) // 2,
                     icon_pm(self._name, color.name(), self._px))


class _HollowStyle(QProxyStyle):
    def __init__(self):
        super().__init__()
        self.h = 4
        self.size = QSize(16, 16)

    def subControlRect(self, cc, opt, sc, widget):
        if cc != QStyle.CC_Slider or sc == QStyle.SC_SliderTickmarks:
            return super().subControlRect(cc, opt, sc, widget)
        rect = opt.rect
        if sc == QStyle.SC_SliderGroove:
            return QRect(0, (rect.height() - self.h) // 2, rect.width(), self.h)
        if sc == QStyle.SC_SliderHandle:
            x = QStyle.sliderPositionFromValue(opt.minimum, opt.maximum, opt.sliderPosition, rect.width())
            x = int(x * (rect.width() - self.size.width()) / max(1, rect.width()))
            return QRect(x, (rect.height() - self.size.height()) // 2, self.size.width(), self.size.height())
        return super().subControlRect(cc, opt, sc, widget)

    def drawComplexControl(self, cc, opt, painter, widget):
        if cc != QStyle.CC_Slider:
            return super().drawComplexControl(cc, opt, painter, widget)
        g = self.subControlRect(cc, opt, QStyle.SC_SliderGroove, widget)
        hd = self.subControlRect(cc, opt, QStyle.SC_SliderHandle, widget)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        cx = hd.center().x()
        accent = getattr(widget, 'accent', QColor('white'))
        painter.setBrush(accent)
        painter.drawRoundedRect(QRectF(g.x(), g.y(), max(0, cx - g.x()), self.h), 2, 2)
        painter.setBrush(QColor(255, 255, 255, 70))
        painter.drawRoundedRect(QRectF(cx, g.y(), max(0, g.right() - cx), self.h), 2, 2)
        painter.setBrush(accent)
        painter.drawEllipse(QPoint(cx, hd.center().y()), 8 if widget.isSliderDown() else 7, 8 if widget.isSliderDown() else 7)


_HOLLOW = _HollowStyle()


class HollowSlider(QSlider):
    seeked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.accent = QColor('white')
        self.setStyle(_HOLLOW)
        self.setFixedHeight(22)
        self.setCursor(Qt.PointingHandCursor)

    def _val(self, e) -> int:
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(e.position().x()), max(1, self.width()))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.setSliderDown(True)
            self.setValue(self._val(e))
            self.sliderMoved.emit(self.value())

    def mouseMoveEvent(self, e):
        if self.isSliderDown():
            self.setValue(self._val(e))
            self.sliderMoved.emit(self.value())

    def mouseReleaseEvent(self, e):
        if self.isSliderDown():
            self.setSliderDown(False)
            self.seeked.emit(self.value())


class Cover(TiltMixin, QWidget):
    loaded = Signal()
    clicked = Signal(str)

    def __init__(self, size: int, radius: int = 6, parent=None):
        super().__init__(parent)
        self._r, self._url, self._token, self.pm = radius, None, 0, QPixmap()
        self._previewable, self._pressed = False, False
        self._tilt_init()
        self.setFixedSize(size, size)

    def set_previewable(self, on: bool = True) -> None:
        self._previewable = on
        self._tilt_set_enabled(on)
        self.setCursor(Qt.PointingHandCursor if on else Qt.ArrowCursor)

    def mouseMoveEvent(self, e):
        self._tilt_target(e.position())
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self._tilt_release()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        self._pressed = self._previewable and bool(self._url) and e.button() == Qt.LeftButton
        if self._previewable:
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MiddleButton and self._url and self.rect().contains(e.position().toPoint()):
            _preview_cover(self, self._url)
            e.accept()
            return
        if self._pressed and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self._url)
        self._pressed = False
        if self._previewable:
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def hideEvent(self, e):
        self._tilt_hide()
        super().hideEvent(e)

    def set_song(self, song) -> None:
        self._token += 1
        self.set_url(None)
        if song is None:
            return
        if song.cover_url:
            self.set_url(song.cover_url)
        else:
            tok = self._token
            submit(music_service.fetch_fallback_cover_url, args=(song,),
                   on_done=lambda url, s=song, t=tok: self._fallback(s, url, t))

    def _fallback(self, song, url, tok) -> None:
        if url:
            song.cover_url = url
            if tok == self._token:
                self.set_url(url)

    def set_url(self, url) -> None:
        self._url = url
        if url:
            images.get(url, (self.width(), self.height()), partial(self._got, url), owner=self, hq=True)
        else:
            self.pm = QPixmap()
            self.update()

    def _got(self, url, pm) -> None:
        if url == self._url and not pm.isNull():
            self.pm = pm
            self.update()
            self.loaded.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        if self._previewable and not self._tilt_at_rest() and not self.pm.isNull():
            self._tilt_paint(p, self.pm, self._r)
            return
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), self._r, self._r)
        p.setClipPath(path)
        p.drawPixmap(self.rect(), self.pm if not self.pm.isNull() else _ph(self.width()))


def _columns(w: int) -> tuple:
    pad, dur, meta = 20, 60, (120 if w >= 640 else 0)
    rest, wide = w - 2 * pad - dur - meta, w >= 760
    nw, aw = int(rest * (0.42 if wide else 0.6)), int(rest * (0.29 if wide else 0.4))
    alw = rest - nw - aw if wide else 0
    ax, alx = pad + nw, pad + nw + aw
    mx = alx + alw
    lead = _ROW_COVER + 14
    return (pad + lead, max(0, nw - lead)), (ax, aw), (alx, alw), (mx, meta), (mx + meta, dur)


class _Delegate(QStyledItemDelegate):
    def setHoverRow(self, *_): pass
    def setPressedRow(self, *_): pass
    def setSelectedRows(self, *_): pass


_ICON = {'play': 'l_play', 'add': 'l_add', 'dl': 'l_dl', 'rm': 'l_rm'}


class SongDelegate(_Delegate):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self._title, self._body, self._pill = _font(14, QFont.DemiBold), _font(13), _font(11)

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), _ROW_H)

    def paint(self, p, opt, idx):
        song = idx.data(Qt.UserRole)
        r = opt.rect
        hover = bool(opt.state & QStyle.State_MouseOver)
        playing = song.key == self.view.playing_key
        cols = _columns(r.width())
        accent = themeColor()
        p.save()
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.setPen(Qt.NoPen)
        if hover:
            p.setBrush(QColor(255, 255, 255, 14) if isDarkTheme() else QColor(0, 0, 0, 10))
            p.drawRoundedRect(QRectF(r).adjusted(4, 2, -4, -2), 6, 6)
        if playing:
            p.setBrush(accent)
            p.drawRoundedRect(QRectF(r.x() + 5, r.y() + 14, 3, r.height() - 28), 1.5, 1.5)

        def cell(i, text, font, color, align=Qt.AlignLeft, shrink=0):
            x, w = cols[i]
            rect = QRect(r.x() + x, r.y(), max(0, w - 12 - shrink), r.height())
            if hover and i < 3:
                return _draw_scroll(p, rect, text, font, color, self.view.tick_for((idx.row(), i)))
            p.setFont(font)
            p.setPen(color)
            p.drawText(rect, Qt.AlignVCenter | align, QFontMetrics(font).elidedText(text, Qt.ElideRight, rect.width()))

        art = QRect(r.x() + cols[0][0] - _ROW_COVER - 14, r.center().y() - _ROW_COVER // 2, _ROW_COVER, _ROW_COVER)
        src = song.cover_url
        pm = images.peek(src, _ROW_COVER) if src else None
        if src and pm is None:
            images.get(src, _ROW_COVER, lambda got: got.isNull() or self.view.viewport().update(), owner=self.view)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(art), 5, 5)
        p.setClipPath(clip)
        p.drawPixmap(art, pm if pm is not None and not pm.isNull() else _ph(_ROW_COVER))
        p.setClipping(False)
        btns = self.view.button_rects(r, hover)
        shrink = cols[0][1] - (min(b.x() for b in btns.values()) - r.x() - cols[0][0]) if btns else 0
        cell(0, song.song_name or '', self._title, accent if playing else _fg(), shrink=shrink)
        cell(1, song.singers or '', self._body, _dim())
        if cols[2][1]:
            cell(2, song.album or '', self._body, _dim())
        if cols[3][1]:
            mx, end = r.x() + cols[3][0], r.x() + cols[3][0] + cols[3][1]
            fm = QFontMetrics(self._pill)
            p.setFont(self._pill)
            if song.quality_label:
                tw = fm.horizontalAdvance(song.quality_label) + 12
                box = QRectF(mx, r.center().y() - 9, tw, 18)
                p.setPen(_dim(0.4))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(box, 9, 9)
                p.setPen(_dim(0.8))
                p.drawText(box, Qt.AlignCenter, song.quality_label)
                mx += tw + 6
            p.setPen(_dim(0.5))
            p.drawText(QRect(mx, r.y(), max(0, end - mx), r.height()), Qt.AlignVCenter,
                       fm.elidedText(_format_source(song.source), Qt.ElideRight, max(0, end - mx)))
        cell(4, song.duration or '', self._body, _dim(), Qt.AlignRight)
        for name, br in btns.items():
            col = accent.name() if name == 'play' and playing else _fg().name()
            p.drawPixmap(br.x() + (br.width() - 16) // 2, br.y() + (br.height() - 16) // 2, icon_pm(_ICON[name], col, 16))
        p.restore()


def _preview_cover(anchor, url, title: str = '') -> None:
    open_image(url, anchor.window(), title)


def _song_title(song) -> str:
    return ' - '.join(x for x in (song.singers, song.song_name) if x)


def _yt_url(song) -> str:
    if song.source != ytmusic.SOURCE:
        return ''
    with suppress(Exception):
        return f'https://music.youtube.com/watch?v={stream.video_id(song)}'
    return ''


def _open_url(url: str) -> None:
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    QDesktopServices.openUrl(QUrl(url))


def _copy_text(text: str) -> None:
    from PySide6.QtGui import QGuiApplication
    QGuiApplication.clipboard().setText(text)


def _extra_actions(m, anchor, song) -> None:
    url = _yt_url(song)
    if url:
        m.addAction(Action(FluentIcon.LINK, tr('music.open_ytm'), triggered=lambda: _open_url(url)))
    m.addAction(Action(FluentIcon.COPY, tr('music.copy_title'), triggered=lambda: _copy_text(_song_title(song))))
    if song.cover_url:
        m.addAction(Action(FluentIcon.ZOOM_IN, tr('music.view_cover'),
                           triggered=lambda: _preview_cover(anchor, song.cover_url, _song_title(song))))


def _song_menu(view, song, global_pos) -> None:
    m = RoundMenu(parent=view)
    m.addAction(Action(FluentIcon.PLAY, tr('music.play'), triggered=lambda: view.play.emit(song)))
    if view.removable:
        m.addAction(Action(FluentIcon.DELETE, tr('music.remove'), triggered=lambda: view.remove.emit(song)))
    else:
        m.addAction(Action(FluentIcon.ADD_TO, tr('music.save_to_playlist'), triggered=lambda: view.add.emit(song)))
    m.addAction(Action(FluentIcon.DOWNLOAD, tr('music.download'), triggered=lambda: view.download.emit(song)))
    _extra_actions(m, view, song)
    m.exec(global_pos)


class _SongView(_Ticker):
    def _init_view(self, removable: bool) -> None:
        self._tick_init()
        self.removable, self.playing_key = removable, None
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.NoFocus)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setStyleSheet('QListWidget{background:transparent;border:none;}')

    def songs(self) -> list:
        return [self.item(i).data(Qt.UserRole) for i in range(self.count())]

    def set_songs(self, songs: list) -> None:
        self.clear()
        self.add_songs(songs)

    def add_songs(self, songs: list) -> None:
        self.setUpdatesEnabled(False)
        for s in songs:
            it = QListWidgetItem()
            it.setData(Qt.UserRole, s)
            self.addItem(it)
        self.setUpdatesEnabled(True)

    def set_playing(self, key) -> None:
        self.playing_key = key
        self.viewport().update()

    def _hit(self, pos):
        it = self.itemAt(pos)
        if it is None:
            return None, None
        for n, r in self.button_rects(self.visualItemRect(it), True).items():
            if r.contains(pos):
                return it.data(Qt.UserRole), n
        return it.data(Qt.UserRole), None

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MiddleButton:
            song, _ = self._hit(e.position().toPoint())
            if song is not None and song.cover_url:
                _preview_cover(self, song.cover_url, _song_title(song))
            return
        if e.button() == Qt.LeftButton:
            song, name = self._hit(e.position().toPoint())
            if name:
                {'play': self.play, 'add': self.add, 'dl': self.download, 'rm': self.remove}[name].emit(song)
                return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        song, _ = self._hit(e.position().toPoint())
        if song is not None:
            self.play.emit(song)

    def contextMenuEvent(self, e):
        it = self.itemAt(e.pos())
        if it is None:
            return
        _song_menu(self, it.data(Qt.UserRole), e.globalPos())


class SongList(_SongView, ListWidget):
    play, add, download, remove = Signal(object), Signal(object), Signal(object), Signal(object)

    def __init__(self, removable=False, parent=None):
        ListWidget.__init__(self, parent)
        self.setItemDelegate(SongDelegate(self))
        self._init_view(removable)

    def button_rects(self, row: QRect, hover: bool) -> dict:
        if not hover:
            return {}
        nx, nw = _columns(row.width())[0]
        names = ['play', 'rm' if self.removable else 'add', 'dl']
        x0 = row.x() + nx + nw - 12 - 28 * len(names)
        return {n: QRect(x0 + 28 * i, row.center().y() - 14, 28, 28) for i, n in enumerate(names)}


class _CoverGrid(PosterGrid):
    MIN_W = 190
    _HOVER_CURSOR = Qt.CursorShape.ArrowCursor

    def __init__(self, key_attr: str, title_attr: str, parent=None):
        super().__init__(parent, cell_w=_CARD_W, poster_h=_COVER, cover_attrs=('cover_url',), key_attr=key_attr,
                         title_attr=title_attr, tooltip_fn=lambda _entry: '', img_size=(240, 240),
                         cell_h=_COVER + 76, side=0, top=0)
        self.card_w, self.cover_px = _CARD_W, _COVER

    def _grid_metrics(self, avail: int) -> tuple:
        w = max(self.MIN_W, avail - 2)
        cols = max(1, w // self.MIN_W)
        self.card_w = w // cols
        self.cover_px = self.card_w - 12
        return cols, 0, 0, self.card_w, self.cover_px + 76, self.cover_px + 76

    def _target(self, pos: int) -> float:
        return 0.0

    def _paint_art(self, p: QPainter, pos: int, cell: QRect, shade: int, hover: bool) -> QRectF:
        cover = QRectF(cell.x() + 6, cell.y() + 6, self.cover_px, self.cover_px)
        src = self._src(pos)
        pixmap = _peek(src, self._img_size()) if src else None
        path = QPainterPath()
        path.addRoundedRect(cover, 8, 8)
        p.setClipPath(path)
        if pixmap is not None and not pixmap.isNull():
            p.drawPixmap(cover.toRect(), self._cover(pixmap, cover.width(), cover.height()))
        else:
            p.drawPixmap(cover.toRect(), _ph(240))
        if hover:
            p.fillRect(cover, QColor(0, 0, 0, shade))
        p.setClipping(False)
        return cover


class SongGrid(_Ticker, _CoverGrid):
    play, add, download, remove = Signal(object), Signal(object), Signal(object), Signal(object)
    removable = False

    def __init__(self, parent=None):
        super().__init__('key', 'song_name', parent)
        self.playing_key = None
        self._tick_init()
        self._btn = self._btn_press = None
        self._tooltip_fn = lambda s: ' – '.join(x for x in (s.song_name, s.singers) if x)
        self._title_font, self._sub_font = _font(14, QFont.DemiBold), _font(12)
        self.context_requested.connect(lambda song, pos: _song_menu(self, song, pos))

    def songs(self) -> list:
        return list(self._entries)

    def set_songs(self, songs: list) -> None:
        self.set_entries(songs)

    add_songs = _CoverGrid.append_entries
    count = _CoverGrid.count_entries

    def set_playing(self, key) -> None:
        self.playing_key = key
        self.viewport().update()

    def button_rects(self, row: QRect, hover: bool) -> dict:
        if not hover:
            return {}
        d, gap, cp = 38, 8, self.cover_px
        x0 = row.x() + 6 + (cp - 3 * d - 2 * gap) // 2
        y = row.y() + 6 + (cp - d) // 2
        return {n: QRect(x0 + i * (d + gap), y, d, d) for i, n in enumerate(('play', 'add', 'dl'))}

    def _btn_at(self, point):
        pos = self._hit(point)
        if pos is None:
            return None
        for name, r in self.button_rects(self._cell_rect(pos), True).items():
            if r.contains(point):
                return pos, name
        return None

    def _set_btn(self, btn) -> None:
        if btn != self._btn:
            self._btn = btn
            self.viewport().update()

    def mouseMoveEvent(self, e) -> None:
        super().mouseMoveEvent(e)
        self._set_btn(None if self.is_scrolling else self._btn_at(e.position().toPoint()))

    def leaveEvent(self, e) -> None:
        super().leaveEvent(e)
        self._btn_press = None
        self._set_btn(None)

    def mousePressEvent(self, e) -> None:
        btn = self._btn_at(e.position().toPoint()) if e.button() == Qt.LeftButton else None
        if btn is None:
            super().mousePressEvent(e)
            return
        self._btn_press = btn
        self._set_btn(btn)
        self.viewport().update()

    def mouseReleaseEvent(self, e) -> None:
        press, self._btn_press = self._btn_press, None
        if press is None:
            super().mouseReleaseEvent(e)
            return
        self.viewport().update()
        if e.button() == Qt.LeftButton and self._btn_at(e.position().toPoint()) == press:
            {'play': self.play, 'add': self.add, 'dl': self.download}[press[1]].emit(self._entry(press[0]))

    def _paint_card(self, p: QPainter, pos: int, cell: QRect) -> None:
        song = self._entry(pos)
        hover = pos == self._hover
        playing = song.key == self.playing_key
        accent = themeColor()
        cp = self.cover_px
        p.save()
        cover = self._paint_art(p, pos, cell, 100, hover)
        if playing:
            p.setPen(QPen(accent, 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(cover.adjusted(1, 1, -1, -1), 8, 8)
        for name, br in self.button_rects(cell, hover).items():
            over = self._btn == (pos, name)
            down = over and self._btn_press == self._btn
            filled = name == 'play'
            br = br.adjusted(1, 1, -1, -1) if down else br.adjusted(-2, -2, 2, 2) if over else br
            p.setPen(Qt.NoPen if filled else QPen(QColor(255, 255, 255, 255 if over else 200), 1.5))
            p.setBrush(QColor(255, 255, 255, 215 if down else 255) if filled
                       else QColor(255, 255, 255, 70) if down else QColor(40, 40, 40, 235) if over else QColor(0, 0, 0, 140))
            p.drawEllipse(br)
            icon, px = ('Play', 20) if filled else (_ICON[name], 16)
            p.drawPixmap(br.x() + (br.width() - px) // 2, br.y() + (br.height() - px) // 2,
                         icon_pm(icon, '#111111' if filled else '#FFFFFF', px))
        y = cell.y() + cp + 14
        for text, font, color, dy in (
                (song.song_name or '', self._title_font, accent if playing else _fg(), 0),
                (song.singers or '', self._sub_font, _dim(0.6), 22),
                (' · '.join(x for x in (song.quality_label, song.duration, _format_source(song.source)) if x),
                 self._sub_font, _dim(0.4), 40)):
            _draw_scroll(p, QRect(cell.x() + 6, y + dy, cp, 22 if dy == 0 else 18), text, font, color,
                         self.tick_for((pos, dy)) if hover and dy < 40 else -1)
        p.restore()

    def mouseDoubleClickEvent(self, e) -> None:
        if self._btn_at(e.position().toPoint()) is not None:
            self.mousePressEvent(e)
            return
        pos = self._hit(e.position().toPoint())
        if pos is not None:
            self.play.emit(self._entry(pos))


class ListHeader(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(30)

    def paintEvent(self, _):
        p = QPainter(self)
        f = QFont(self.font())
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(_dim(0.5))
        heads = [tr('music.col_title'), tr('music.col_artist'), tr('music.col_album'),
                 tr('music.col_quality'), tr('music.col_time')]
        for i, ((x, w), t) in enumerate(zip(_columns(self.width()), heads, strict=True)):
            if w:
                p.drawText(QRect(x, 0, w - 12, self.height()),
                           Qt.AlignVCenter | (Qt.AlignRight if i == 4 else Qt.AlignLeft), t)
        p.setPen(_dim(0.12))
        p.drawLine(16, self.height() - 1, self.width() - 16, self.height() - 1)


class PlaylistGrid(_CoverGrid):
    open, play, rename, delete = Signal(str), Signal(str), Signal(str), Signal(str)
    _HOVER_CURSOR = Qt.CursorShape.PointingHandCursor

    def __init__(self, parent=None):
        super().__init__('id', 'name', parent)
        self._tooltip_fn = lambda pl: f'{pl.name} · {_n_songs(len(pl.songs))}'
        self.context_requested.connect(self._menu)

    def set_playlists(self, pls: list) -> None:
        self.set_entries(pls)

    def _on_play_button(self, pos: int, point: QPoint) -> bool:
        return pos == self._hover and self.play_rect(self._cell_rect(pos)).contains(point)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            pt = e.position().toPoint()
            pos = self._hit(pt)
            if pos is not None and self._on_play_button(pos, pt):
                self._pressed = None
                self.play.emit(self._entry(pos).id)
                return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        if e.button() != Qt.LeftButton:
            return
        pt = e.position().toPoint()
        pos = self._hit(pt)
        if pos is None or self._on_play_button(pos, pt):
            return
        self.open.emit(self._entry(pos).id)

    def play_rect(self, r: QRect) -> QRect:
        return QRect(r.x() + 6 + (self.cover_px - 44) // 2, r.y() + 6 + (self.cover_px - 44) // 2, 44, 44)

    def _src(self, pos: int) -> str:
        return next((s.cover_url for s in self._entry(pos).songs if s.cover_url), '')

    def _paint_card(self, p: QPainter, pos: int, cell: QRect) -> None:
        pl = self._entry(pos)
        hover = pos == self._hover
        cp = self.cover_px
        p.save()
        self._paint_art(p, pos, cell, 90, hover)
        if hover:
            c = self.play_rect(cell)
            p.setPen(QColor(255, 255, 255, 230))
            p.setBrush(themeColor())
            p.drawEllipse(c)
            p.drawPixmap(c.x() + 11, c.y() + 11, icon_pm('Play', '#FFFFFF', 22))
        f = _font(14, QFont.DemiBold)
        p.setFont(f)
        p.setPen(themeColor() if hover else _fg())
        p.drawText(QRect(cell.x() + 6, cell.y() + cp + 14, cp, 22), Qt.AlignVCenter,
                   QFontMetrics(f).elidedText(pl.name, Qt.ElideRight, cp))
        p.setFont(_font(12))
        p.setPen(_dim(0.55))
        p.drawText(QRect(cell.x() + 6, cell.y() + cp + 36, cp, 20), Qt.AlignVCenter,
                   _n_songs(len(pl.songs)))
        p.restore()

    def _menu(self, playlist, global_pos) -> None:
        m = RoundMenu(parent=self)
        m.addAction(Action(FluentIcon.PLAY, tr('music.play'), triggered=lambda: self.play.emit(playlist.id)))
        m.addAction(Action(FluentIcon.EDIT, tr('music.rename'), triggered=lambda: self.rename.emit(playlist.id)))
        m.addAction(Action(FluentIcon.DELETE, tr('music.delete'), triggered=lambda: self.delete.emit(playlist.id)))
        url = next((s.cover_url for s in playlist.songs if s.cover_url), '')
        if url:
            m.addAction(Action(FluentIcon.ZOOM_IN, tr('music.view_cover'),
                               triggered=lambda: _preview_cover(self, url, playlist.name)))
        m.exec(global_pos)


class NameDialog(MessageBoxBase):
    def __init__(self, title: str, text: str = '', parent=None):
        super().__init__(parent)
        self.viewLayout.addWidget(SubtitleLabel(title, self))
        self.edit = LineEdit(self)
        self.edit.setPlaceholderText(tr('music.playlist_name_placeholder'))
        self.edit.setText(text)
        self.edit.setClearButtonEnabled(True)
        self.edit.returnPressed.connect(self.yesButton.click)
        self.viewLayout.addWidget(self.edit)
        self.widget.setMinimumWidth(340)

    def text(self) -> str:
        return self.edit.text().strip()


class SaveToPlaylistDialog(MessageBoxBase):
    def __init__(self, store: PlaylistStore, parent=None):
        super().__init__(parent)
        self.store = store
        self.viewLayout.addWidget(SubtitleLabel(tr('music.save_to_playlist'), self))
        self.list = ListWidget(self)
        self.list.setFixedHeight(220)
        self.list.itemDoubleClicked.connect(lambda _: self.yesButton.click())
        self.viewLayout.addWidget(self.list)
        row = QHBoxLayout()
        self.new_edit = LineEdit(self)
        self.new_edit.setPlaceholderText(tr('music.playlist_name_placeholder'))
        self.new_edit.returnPressed.connect(self._create)
        btn = PushButton(FluentIcon.ADD, tr('music.new_playlist'), self)
        btn.clicked.connect(self._create)
        row.addWidget(self.new_edit, 1)
        row.addWidget(btn)
        self.viewLayout.addLayout(row)
        self.widget.setMinimumWidth(380)
        self._fill()

    def _fill(self, select=None) -> None:
        self.list.clear()
        for pl in self.store.all_playlists():
            it = QListWidgetItem(f'{pl.name}  ·  {len(pl.songs)}')
            it.setData(Qt.UserRole, pl.id)
            self.list.addItem(it)
            if pl.id == select:
                self.list.setCurrentItem(it)

    def _create(self) -> None:
        name = self.new_edit.text().strip()
        if name:
            self._fill(self.store.create(name).id)
            self.new_edit.clear()

    def selected_playlist_id(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None


class FilterDialog(MessageBoxBase):
    def __init__(self, sources: list, sel_sources: list, sel_quality: list, parent=None):
        super().__init__(parent)
        self.viewLayout.addWidget(SubtitleLabel(tr('music.search_filters'), self))
        self.viewLayout.addWidget(StrongBodyLabel(tr('music.quality'), self))
        labels = {'lossless': tr('music.quality_lossless'), 'mp3': 'MP3', 'aac': 'AAC / M4A',
                  'other': tr('music.quality_other')}
        self._q = {}
        for t in QUALITY_TIERS:
            cb = CheckBox(labels.get(t, t), self)
            cb.setChecked(t in sel_quality)
            self._q[t] = cb
            self.viewLayout.addWidget(cb)
        self.viewLayout.addWidget(StrongBodyLabel(tr('music.sources'), self))
        sc = SmoothScrollArea(self)
        sc.setFixedHeight(220)
        sc.setWidgetResizable(True)
        sc.setStyleSheet('background:transparent;border:none;')
        box = QWidget(sc)
        box.setStyleSheet('background:transparent;')
        lay = QVBoxLayout(box)
        lay.setSpacing(4)
        self._s = {}
        for s in sorted(sources, key=lambda s: (s in SLOW_OR_GATED_SOURCES, s)):
            cb = CheckBox(tr('music.source_slow_setup', source=s) if s in SLOW_OR_GATED_SOURCES else s, box)
            cb.setChecked(s in sel_sources)
            self._s[s] = cb
            lay.addWidget(cb)
        lay.addStretch(1)
        sc.setWidget(box)
        self.viewLayout.addWidget(sc)
        self.yesButton.setText(tr('music.apply'))
        self.cancelButton.setText(tr('music.cancel'))
        self.widget.setMinimumWidth(360)

    def selected_sources(self) -> list:
        return [s for s, c in self._s.items() if c.isChecked()]

    def selected_quality(self) -> list:
        return [t for t, c in self._q.items() if c.isChecked()]


def _audio_info(song, meta_kbps: int = 0) -> str:
    raw = getattr(song, 'raw', None) or {}

    def num(*keys):
        for k in keys:
            try:
                v = float(raw.get(k))
                if v > 0:
                    return v
            except (TypeError, ValueError):
                pass
        return 0

    ext = (getattr(song, 'ext', '') or os.path.splitext((song.download_url or '').split('?')[0])[1]).lstrip('.').upper()
    parts = [ext or getattr(song, 'quality_label', '')]
    br = num('bitrate', 'bit_rate', 'br')
    kbps = (br / 1000 if br > 3000 else br) or meta_kbps
    if kbps:
        parts.append(f'{kbps:.0f} kb/s')
    sr = num('sample_rate', 'samplerate', 'sr', 'sampling_rate')
    if sr:
        parts.append(f'{sr / 1000 if sr > 1000 else sr:g} kHz')
    ch = int(num('channels', 'channel', 'nchannels'))
    if ch:
        parts.append({1: 'Mono', 2: 'Stereo'}.get(ch, f'{ch} ch'))
    return ' • '.join(p for p in parts if p)


class PlayBar(QWidget):
    open_playing = Signal(int)
    add_requested = Signal()

    def __init__(self, player: MusicPreviewPlayer, parent=None):
        super().__init__(parent)
        self.player, self._song, self._meta_kbps = player, None, 0
        self._color, self._dark = QColor('#1e2a3a'), QColor('#1e2a3a')
        self._ani = QVariantAnimation(self, duration=250, valueChanged=self._set_color)
        self.setFixedHeight(_BAR_H)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 24, 0)
        lay.setSpacing(0)

        left = ClickWidget(self)
        left.clicked.connect(lambda: self.open_playing.emit(0))
        ll = QHBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(16)
        self.cover = Cover(_BAR_H, 0, left)
        ll.addWidget(self.cover)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.title = ElidedLabel(16, QFont.DemiBold, parent=left)
        self.artist = ElidedLabel(14, color=QColor(255, 255, 255, 240), parent=left)
        self.detail = ElidedLabel(13, color=QColor(255, 255, 255, 225), parent=left)
        col.addStretch(1)
        for w in (self.title, self.artist, self.detail):
            col.addWidget(w)
        col.addStretch(1)
        ll.addLayout(col, 1)
        lay.addWidget(left, 3)

        mid = QVBoxLayout()
        mid.setContentsMargins(0, 10, 0, 6)
        mid.setSpacing(0)
        row = QHBoxLayout()
        row.setSpacing(18)
        row.addStretch(1)
        self.b_shuffle = IconButton('m_shuffle', 38, 22)
        self.b_prev = IconButton('m_prev', 40, 24)
        self.b_play = IconButton('m_play', 54, 30)
        self.b_next = IconButton('m_next', 40, 24)
        self.b_repeat = IconButton('m_repeat', 38, 22)
        for b in (self.b_shuffle, self.b_repeat):
            b.setCheckable(True)
        self.b_shuffle.setChecked(player.shuffle)
        self._sync_repeat(player.repeat)
        for b in (self.b_shuffle, self.b_prev, self.b_play, self.b_next, self.b_repeat):
            row.addWidget(b)
        row.addStretch(1)
        mid.addLayout(row)
        prog = QHBoxLayout()
        prog.setSpacing(12)
        self.t_cur, self.t_tot = CaptionLabel('0:00', self), CaptionLabel('0:00', self)
        for t in (self.t_cur, self.t_tot):
            t.setStyleSheet('color:rgba(255,255,255,240);background:transparent;font-size:13px;')
            t.setFixedWidth(46)
        self.t_cur.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.seek = HollowSlider(self)
        self.seek.setRange(0, 0)
        prog.addWidget(self.t_cur)
        prog.addWidget(self.seek, 1)
        prog.addWidget(self.t_tot)
        mid.addLayout(prog)
        lay.addLayout(mid, 5)

        right = QHBoxLayout()
        right.setSpacing(4)
        right.addStretch(1)
        self.b_add = IconButton('m_pladd', 42, 24)
        self.b_queue = IconButton('m_queue', 42, 24)
        self.b_vol = IconButton('m_volup', 42, 24)
        self.vol = HollowSlider(self)
        self.vol.setRange(0, 100)
        self.vol.setValue(int(player.volume * 100))
        self.vol.setFixedWidth(110)
        self.b_lyrics = IconButton('m_lyrics', 42, 24)
        for w in (self.b_add, self.b_queue, self.b_vol, self.vol):
            right.addWidget(w)
        right.addSpacing(10)
        right.addWidget(self.b_lyrics)
        lay.addLayout(right, 3)

        self._btns = [self.b_shuffle, self.b_prev, self.b_next, self.b_repeat, self.b_add, self.b_queue,
                      self.b_vol, self.b_lyrics]
        self.b_play.clicked.connect(player.toggle_play_pause)
        self.b_prev.clicked.connect(player.previous)
        self.b_next.clicked.connect(player.next)
        self.b_shuffle.toggled.connect(player.set_shuffle)
        self.b_repeat.clicked.connect(player.cycle_repeat)
        player.repeat_changed.connect(self._sync_repeat)
        self.b_add.clicked.connect(self.add_requested)
        self.b_queue.clicked.connect(lambda: self.open_playing.emit(1))
        self.b_lyrics.clicked.connect(lambda: self.open_playing.emit(0))
        self.b_vol.clicked.connect(self._mute)
        self.vol.valueChanged.connect(self._volume)
        self.seek.sliderMoved.connect(lambda v: self.t_cur.setText(_format_ms(v)))
        self.seek.seeked.connect(player.seek)
        player.state_changed.connect(lambda s: self.b_play.setIconName('m_pause' if s == 'playing' else 'm_play'))
        player.position_changed.connect(self._pos)
        player.duration_changed.connect(self._dur)
        qp = getattr(player, '_player', None)
        if qp is not None:
            qp.metaDataChanged.connect(lambda: self._on_meta(qp))
        self._apply_accent(self._color)
        self.set_song(None)

    def _on_meta(self, qp) -> None:
        try:
            br = int(qp.metaData().value(QMediaMetaData.Key.AudioBitRate) or 0)
        except (TypeError, ValueError):
            br = 0
        if br and self._song is not None and br // 1000 != self._meta_kbps:
            self._meta_kbps = br // 1000
            self.detail.setText(_audio_info(self._song, self._meta_kbps))

    def set_song(self, song) -> None:
        self._song, self._meta_kbps = song, 0
        has = song is not None
        self.title.setText((song.song_name or tr('download.unknown')) if has else '')
        self.artist.setText((song.singers or tr('music.unknown_artist')) if has else '')
        self.detail.setText(_audio_info(song) if has else '')
        self.cover.set_song(song)

    def _apply_accent(self, c: QColor) -> None:
        self._dark, white = _tone(c).darker(135), QColor('white')
        self.b_play.set_colors(self._dark, white)
        for b in self._btns:
            b.accent = white
            b.update()
        for sl in (self.seek, self.vol):
            sl.accent = white
            sl.update()

    def set_color(self, c: QColor) -> None:
        self._apply_accent(c)
        self._ani.stop()
        self._ani.setStartValue(self._color)
        self._ani.setEndValue(self._dark)
        self._ani.start()

    def _set_color(self, c) -> None:
        self._color = QColor(c)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        g = QLinearGradient(0, 0, 0, self.height())
        g.setColorAt(0, self._color.lighter(118))
        g.setColorAt(1, self._color.darker(130))
        p.fillRect(self.rect(), g)
        p.fillRect(0, 0, self.width(), 1, QColor(255, 255, 255, 60))

    def _pos(self, ms: int) -> None:
        if not self.seek.isSliderDown():
            self.seek.setValue(ms)
            t = _format_ms(ms)
            if t != self.t_cur.text():
                self.t_cur.setText(t)

    def _dur(self, ms: int) -> None:
        self.seek.setRange(0, max(0, ms))
        self.t_tot.setText(_format_ms(ms))

    def _volume(self, v: int) -> None:
        self.player.set_volume(v / 100)
        self._vol_icon(v, False)
        try:
            from src.gui.settings_page import get_sound_manager
            get_sound_manager().set_muted(False)
        except Exception:
            logger.debug('Could not unmute the app sounds', exc_info=True)

    def _sync_repeat(self, mode: int) -> None:
        b = self.b_repeat
        b.blockSignals(True)
        b.setChecked(mode > 0)
        b.blockSignals(False)
        b.setIconName('m_repeat_one' if mode == 2 else 'm_repeat')
        b.setToolTip(('Repeat: off', 'Repeat: all', 'Repeat: one track')[mode])

    def _mute(self) -> None:
        m = not self.player.is_muted
        self.player.set_muted(m)
        self._vol_icon(self.vol.value(), m)
        try:
            from src.gui.settings_page import get_sound_manager
            get_sound_manager().set_muted(m)
        except Exception:
            logger.debug('Could not mute the app sounds', exc_info=True)

    def _vol_icon(self, v: int, muted: bool) -> None:
        self.b_vol.setIconName('m_volx' if muted else 'm_vol0' if v == 0 else 'm_voldown' if v < 50 else 'm_volup')


_ALIGN = {'center': Qt.AlignCenter, 'left': Qt.AlignLeft | Qt.AlignVCenter, 'right': Qt.AlignRight | Qt.AlignVCenter}
_LINE_STYLE = ((52, 800, 255), (36, 650, 215), (32, 600, 160), (28, 600, 115))
_FONT_EXT = ('.ttf', '.otf', '.ttc')


class LyricLine(QLabel):
    clicked = Signal(int)
    hovered = Signal(object)

    def __init__(self, text: str, ms: int, parent=None):
        super().__init__(text, parent)
        self.ms, self.dist, self.hover = ms, 9, False
        self._alpha = 0.0
        self.view = None
        self._ani = QVariantAnimation(self, duration=260, valueChanged=self._set_alpha)
        self._ani.setEasingCurve(QEasingCurve.OutCubic)
        self.setWordWrap(True)
        self.setCursor(Qt.PointingHandCursor)

    def _set_alpha(self, a) -> None:
        self._alpha = float(a)
        self.update()

    def paintEvent(self, e):
        edge = 1.0
        if self.view is not None:
            vh = max(1, self.view.viewport().height())
            c = self.mapTo(self.view.viewport(), QPoint(0, self.height() // 2)).y()
            t = max(0.0, min(1.0, min(c, vh - c) / (vh * 0.14)))
            edge = t * t * (3 - 2 * t)
        if edge <= 0.0:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.setOpacity(edge)
        p.setFont(self.font())
        p.setPen(QColor(255, 255, 255, int(self._alpha)))
        p.drawText(self.contentsRect(), int(self.alignment()) | Qt.TextWordWrap, self.text())
        p.end()

    def fade_to(self, a: int, animate: bool = True) -> None:
        self._ani.stop()
        if not animate or not self.isVisible():
            self._set_alpha(a)
            return
        self._ani.setStartValue(self._alpha)
        self._ani.setEndValue(float(a))
        self._ani.start()

    def enterEvent(self, e):
        self.hover = True
        self.hovered.emit(self)

    def leaveEvent(self, e):
        self.hover = False
        self.hovered.emit(self)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self.ms)


class LyricView(QScrollArea):
    seek = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.family = ''
        self.scale = max(0.7, min(1.5, music_settings.lyrics_font_scale or 1.0))
        self.align = music_settings.lyrics_align if music_settings.lyrics_align in _ALIGN else 'center'
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStyleSheet('QScrollArea,QScrollArea>QWidget>QWidget{background:transparent;}')
        self._box = QWidget()
        self._lay = QVBoxLayout(self._box)
        self._lay.setSpacing(30)
        self.setWidget(self._box)
        self._labels: list = []
        self._times: list = []
        self._active = -1
        self._free_until = 0.0
        self._ani = QPropertyAnimation(self.verticalScrollBar(), b'value', self)
        self.verticalScrollBar().valueChanged.connect(self._refade)
        self.status = QLabel('', self)
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.status.setStyleSheet('color:rgba(255,255,255,150);font-size:14px;background:transparent;')

    def resizeEvent(self, e):
        super().resizeEvent(e)
        m = self.height() // 2
        self._lay.setContentsMargins(56, m, 56, m)
        self.status.setGeometry(0, 0, self.width(), self.height())
        self._refade()

    def _refade(self, *_) -> None:
        top = self.verticalScrollBar().value()
        bottom = top + self.height()
        for l in self._labels:
            if l.y() + l.height() >= top and l.y() <= bottom:
                l.update()

    def wheelEvent(self, e):
        sb = self.verticalScrollBar()
        self._free_until = time.monotonic() + 3
        base = self._ani.endValue() if self._ani.state() == QPropertyAnimation.Running else sb.value()
        self._animate(max(sb.minimum(), min(sb.maximum(), int(base) - e.angleDelta().y())), 170, QEasingCurve.OutCubic)
        e.accept()

    def _animate(self, target: int, ms: int, curve) -> None:
        self._ani.stop()
        self._ani.setDuration(ms)
        self._ani.setEasingCurve(curve)
        self._ani.setStartValue(self.verticalScrollBar().value())
        self._ani.setEndValue(target)
        self._ani.start()

    def clear(self, msg: str = '') -> None:
        for l in self._labels:
            self._lay.removeWidget(l)
            l.deleteLater()
        self._labels, self._times, self._active, self._free_until = [], [], -1, 0.0
        self.status.setText(msg)
        self.verticalScrollBar().setValue(0)

    def set_lines(self, lines: list) -> None:
        self.clear('' if lines else tr('music.no_lyrics_found'))
        for ms, text in lines:
            l = LyricLine(text or '♪', ms, self._box)
            l.view = self
            l.setAlignment(_ALIGN[self.align])
            l.clicked.connect(self._on_click)
            l.hovered.connect(lambda lab: self._style(lab, lab.dist))
            self._style(l, 9)
            self._lay.addWidget(l)
            self._labels.append(l)
            self._times.append(ms)

    def _on_click(self, ms: int) -> None:
        self._free_until = 0.0
        self.seek.emit(ms)
        self.set_position(ms)

    def _style(self, l: LyricLine, dist: int) -> None:
        l.dist = dist
        size, weight, alpha = _LINE_STYLE[min(dist, 3)]
        l.setFont(_font(max(8, int(size * self.scale)), QFont.Weight(weight), self.family))
        l.fade_to(max(alpha, 235) if l.hover else alpha, animate=dist < 9)

    def restyle(self) -> None:
        for i, l in enumerate(self._labels):
            self._style(l, abs(i - self._active) if self._active >= 0 else 9)
        self._center(self._active, animate=False, force=True)

    def set_align(self, align: str) -> None:
        self.align = align
        for l in self._labels:
            l.setAlignment(_ALIGN[align])

    def set_position(self, ms: int) -> None:
        if not self._times:
            return
        i = bisect_right(self._times, ms) - 1
        if i == self._active:
            return
        prev, self._active = self._active, i
        touched = {j for k in (prev, i) if k >= 0 for j in range(k - 3, k + 4) if 0 <= j < len(self._labels)}
        for j in touched:
            self._style(self._labels[j], abs(j - i) if i >= 0 else 9)
        self._center(i)

    def _center(self, i: int, animate: bool = True, force: bool = False) -> None:
        if not 0 <= i < len(self._labels) or (not force and time.monotonic() < self._free_until):
            return
        self._box.adjustSize()
        l = self._labels[i]
        target = l.y() + l.height() // 2 - self.height() // 2
        if animate:
            self._animate(target, 380, QEasingCurve.OutCubic)
        else:
            self._ani.stop()
            self.verticalScrollBar().setValue(target)


class _Surface(QWidget):
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rad = _radius()
        p.setBrush(_pc('dialog_bg', 246))
        p.setPen(QPen(_pc('dialog_border'), 1))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), rad, rad)


class _DropHint(QWidget):
    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self._text = text
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hide()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rad = _radius()
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.NoPen)
        p.setBrush(_pc('dialog_bg', 238))
        p.drawRoundedRect(r, rad, rad)
        p.setPen(QPen(_pc('accent'), 1.5, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r.adjusted(8, 8, -8, -8), rad - 2, rad - 2)
        p.setPen(_pc('primary_text'))
        p.drawText(self.rect(), Qt.AlignCenter, self._text)


class _FontDelegate(_Delegate):
    _ROW = 34

    def __init__(self, parent=None):
        super().__init__(parent)
        self._fonts: dict[str, QFont] = {}
        self._ui = QFont()
        self._ui.setPixelSize(14)
        self._tag = QFont()
        self._tag.setPixelSize(11)
        self._tag_text = tr('music.font_custom')

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), self._ROW)

    def _font_for(self, fam: str) -> QFont:
        f = self._fonts.get(fam)
        if f is None:
            if QFontDatabase.WritingSystem.Latin in QFontDatabase.writingSystems(fam):
                f = QFont(fam)
                f.setPixelSize(16)
            else:
                f = QFont(self._ui)
            self._fonts[fam] = f
        return f

    def paint(self, p, option, index):
        fam = index.data(Qt.UserRole) or ''
        custom = bool(index.data(Qt.UserRole + 1))
        sel = bool(option.state & QStyle.State_Selected)
        hov = bool(option.state & QStyle.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(option.rect).adjusted(4, 1, -4, -1)
        p.setPen(Qt.NoPen)
        if sel or hov:
            p.setBrush(_pc('nav_selected_bg') if sel else _pc('hover_tint'))
            p.drawRoundedRect(r, 6, 6)
        if sel:
            p.setBrush(_pc('accent'))
            p.drawRoundedRect(QRectF(r.left() + 3, r.center().y() - 8, 3, 16), 1.5, 1.5)
        tr = r.adjusted(16, 0, -10, 0)
        if custom:
            p.setFont(self._tag)
            p.setPen(_pc('muted'))
            tw = QFontMetrics(self._tag).horizontalAdvance(self._tag_text)
            p.drawText(tr, Qt.AlignVCenter | Qt.AlignRight, self._tag_text)
            tr = tr.adjusted(0, 0, -(tw + 10), 0)
        font = self._font_for(fam)
        p.setFont(font)
        p.setPen(_pc('primary_text'))
        p.drawText(tr, Qt.AlignVCenter | Qt.AlignLeft, QFontMetrics(font).elidedText(fam, Qt.ElideRight, int(tr.width())))
        p.restore()


class FontPopup(_Surface):
    chosen = Signal(str, str)
    reset = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(300, 380)
        self.setAcceptDrops(True)
        self._custom: list[tuple[str, str]] = []
        self._filled = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._apply_filter)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.setContentsMargins(4, 0, 0, 0)
        rst = TransparentToolButton(FluentIcon.CANCEL, self)
        rst.setFixedSize(28, 28)
        rst.setIconSize(QSize(12, 12))
        rst.setToolTip(tr('music.reset_font'))
        rst.clicked.connect(self.reset)
        head.addWidget(StrongBodyLabel(tr('music.font_family'), self))
        head.addStretch(1)
        head.addWidget(rst)
        self.search = SearchLineEdit(self)
        self.search.setPlaceholderText(tr('music.search_fonts_placeholder'))
        self.search.textChanged.connect(lambda _: self._timer.start())
        self.preview = QLabel('AaBbCc 123', self)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setFixedHeight(44)
        self.list = ListWidget(self)
        self.list.setItemDelegate(_FontDelegate(self.list))
        self.list.setStyleSheet('QListWidget{background:transparent;border:none;outline:none;}')
        self.list.setUniformItemSizes(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setMouseTracking(True)
        self.list.viewport().setMouseTracking(True)
        self.list.itemClicked.connect(lambda it: self.chosen.emit(it.data(Qt.UserRole), it.data(Qt.UserRole + 1) or ''))
        self.list.currentItemChanged.connect(self._on_current)
        self._none = CaptionLabel(tr('music.no_fonts_found'), self)
        self._none.setAlignment(Qt.AlignCenter)
        self._none.hide()
        btn = PushButton(FluentIcon.FOLDER_ADD, tr('music.load_font_file'), self)
        btn.setToolTip(tr('music.drop_font_hint'))
        btn.clicked.connect(self._browse)
        lay.addLayout(head)
        lay.addWidget(self.search)
        lay.addWidget(self.preview)
        lay.addWidget(self.list, 1)
        lay.addWidget(self._none, 1)
        lay.addWidget(btn)
        self._drop = _DropHint(tr('music.drop_font_hint'), self)
        self._drop.setGeometry(self.rect())
        register_theme_refresh(self, self._on_theme)

    def _on_theme(self) -> None:
        self.preview.setStyleSheet(
            f'color:{_rgba(_pc("primary_text"))};background:{_rgba(_pc("surface_tint_strong"))};'
            f'border-radius:{_radius("input_radius", 6) + 2}px;font-size:16px;')
        self.update()

    def _on_current(self, cur, _prev) -> None:
        if cur is None:
            self.preview.setFont(self.font())
            return
        f = QFont(cur.data(Qt.UserRole))
        f.setPixelSize(20)
        self.preview.setFont(f)

    def fill(self) -> None:
        if not self._filled:
            self._filled = True
            self.list.setUpdatesEnabled(False)
            for fam, path in self._custom:
                self.list.addItem(self._item(fam, path))
            for fam in sorted(QFontDatabase.families()):
                self.list.addItem(self._item(fam))
            self.list.setUpdatesEnabled(True)

    def prepare(self, family: str) -> None:
        self.fill()
        self._timer.stop()
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._apply_filter()
        self.select(family)

    @staticmethod
    def _item(fam: str, path: str = '') -> QListWidgetItem:
        it = QListWidgetItem(fam)
        it.setData(Qt.UserRole, fam)
        it.setData(Qt.UserRole + 1, path)
        return it

    def select(self, family: str) -> None:
        self.fill()
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == family:
                self.list.setCurrentRow(i)
                self.list.scrollToItem(self.list.item(i), QAbstractItemView.PositionAtCenter)
                return
        self.list.setCurrentRow(-1)

    def _apply_filter(self) -> None:
        q = self.search.text().strip()
        shown = 0
        self.list.setUpdatesEnabled(False)
        for i in range(self.list.count()):
            it = self.list.item(i)
            hide = bool(q) and not _tm_contains(q, it.text())
            it.setHidden(hide)
            shown += not hide
        self.list.setUpdatesEnabled(True)
        self.list.setVisible(shown > 0)
        self._none.setVisible(shown == 0)

    def register(self, path: str) -> str | None:
        fid = QFontDatabase.addApplicationFont(path)
        fams = QFontDatabase.applicationFontFamilies(fid) if fid != -1 else []
        if not fams:
            return None
        if all(f != fams[0] for f, _ in self._custom):
            self._custom.insert(0, (fams[0], path))
            if self._filled:
                self.list.insertItem(0, self._item(fams[0], path))
        return fams[0]

    def load(self, path: str) -> bool:
        fam = self.register(path)
        if fam:
            self.chosen.emit(fam, path)
        return bool(fam)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr('music.load_font_file'), '',
                                              'Fonts (*.ttf *.otf *.ttc)')
        if path and not self.load(path):
            InfoBar.warning(tr('music.font_load_failed_title'),
                            tr('music.font_load_failed_content'),
                            position=InfoBarPosition.TOP_RIGHT, parent=self.window())

    def dragEnterEvent(self, e):
        if any(u.toLocalFile().lower().endswith(_FONT_EXT) for u in e.mimeData().urls()):
            self._drop.raise_()
            self._drop.show()
            e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self._drop.hide()

    def dropEvent(self, e):
        self._drop.hide()
        for u in e.mimeData().urls():
            if u.toLocalFile().lower().endswith(_FONT_EXT):
                self.load(u.toLocalFile())
                break
        e.acceptProposedAction()


class SizePopup(_Surface):
    changed = Signal(int)

    def __init__(self, value: int, parent=None):
        super().__init__(parent)
        self.setFixedSize(240, 44)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 0, 14, 0)
        lay.setSpacing(10)
        self.slider = ThemedSlider(Qt.Horizontal, self, groove_length=100)
        self.slider.setRange(70, 150)
        self.slider.setValue(value)
        self._pct = CaptionLabel(f'{value}%', self)
        self._pct.setFixedWidth(38)
        self._pct.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(CaptionLabel('A', self))
        lay.addWidget(self.slider, 1)
        lay.addWidget(StrongBodyLabel('A', self))
        lay.addWidget(self._pct)
        self.slider.valueChanged.connect(self._on_value)
        register_theme_refresh(self, self.update)

    def _on_value(self, v: int) -> None:
        self._pct.setText(f'{v}%')
        self.changed.emit(v)


_MESH_WIDTH = 192
_MESH_FALLBACK = ('#8a2a4a', '#2a4a9a', '#9a4a1a', '#4a2a8a', '#1a6a6a')
_MESH_GLOW = ((0.0, 255), (0.3, 205), (0.6, 80), (1.0, 0))
_MESH_POINTS = (
    (0.85, 0.35, 0.30, 0.35, 0.31, 0.23, 1.1, 5.0, 0.50),
    (0.15, 0.20, 0.25, 0.30, 0.27, 0.37, 0.0, 1.3, 0.45),
    (0.60, 0.90, 0.35, 0.25, 0.35, 0.29, 2.1, 0.4, 0.50),
    (0.25, 0.85, 0.25, 0.25, 0.29, 0.41, 4.0, 2.2, 0.42),
    (0.95, 0.95, 0.25, 0.30, 0.39, 0.33, 5.2, 3.1, 0.42),
)


def _reduced_motion() -> bool:
    if music_settings.reduce_motion:
        return True
    if sys.platform == 'win32':
        import ctypes
        flag = ctypes.c_int(1)
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(flag), 0):
            return not flag.value
    return False


def _mesh_palette(colors: list) -> list:
    src = [c for c in colors if c.isValid()] or [QColor(c) for c in _MESH_FALLBACK]
    src.sort(key=lambda c: c.getHsv()[1] * c.getHsv()[2], reverse=True)
    out = []
    for i in range(len(_MESH_POINTS)):
        h, s, l, _ = src[i % len(src)].getHsl()
        c = QColor.fromHsl(max(h, 0), min(max(int(s * 1.25), 140), 255), min(max(l, 70), 108))
        out.append([float(c.red()), float(c.green()), float(c.blue())])
    h, s, l, _ = src[0].getHsl()
    c = QColor.fromHsl(max(h, 0), min(max(s, 60), 200), 16)
    out.append([float(c.red()), float(c.green()), float(c.blue())])
    return out


class _Mesh(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._cur = _mesh_palette([])
        self._tgt = [list(c) for c in self._cur]
        self._img = QImage(_MESH_WIDTH, _MESH_WIDTH * 9 // 16, QImage.Format_RGB32)
        self._time, self._last, self._still = 0.0, 0.0, False
        self._speed = self._goal = 0.0
        self._timer = QTimer(self, interval=16, timeout=self._tick)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._render()

    def set_colors(self, colors: list) -> None:
        self._tgt = _mesh_palette(colors)
        if self._still or not self.isVisible():
            self._cur = [list(c) for c in self._tgt]
            self._render()
            self.update()
        else:
            self._sync()

    def set_playing(self, on: bool) -> None:
        self._goal = 1.0 if on else 0.0
        self._sync()

    def _idle(self) -> bool:
        return self._speed == self._goal == 0.0 and self._tgt == self._cur

    def _sync(self) -> None:
        live = self.isVisible() and not self.window().isMinimized() and not self._still and not self._idle()
        if live and not self._timer.isActive():
            self._last = time.monotonic()
            self._timer.start()
        elif not live:
            self._timer.stop()

    def _tick(self) -> None:
        now = time.monotonic()
        dt, self._last = min(now - self._last, 0.1), now
        self._speed += (self._goal - self._speed) * (1.0 - math.exp(-dt / 0.5))
        if self._goal == 0.0 and self._speed < 0.003:
            self._speed = 0.0
        self._time += dt * self._speed
        k = 1.0 - math.exp(-dt / 0.9)
        for cur, tgt in zip(self._cur, self._tgt):
            for j in range(3):
                d = tgt[j] - cur[j]
                cur[j] = tgt[j] if abs(d) < 0.25 else cur[j] + d * k
        self._render()
        self.update()
        if self._idle():
            self._timer.stop()

    def _render(self) -> None:
        w, h, t = self._img.width(), self._img.height(), self._time
        big = max(w, h)
        p = QPainter(self._img)
        rect = self._img.rect()
        base = self._cur[-1]
        p.fillRect(rect, QColor(round(base[0]), round(base[1]), round(base[2])))
        glows = []
        for (cx, cy, ax, ay, fx, fy, px, py, rad), col in zip(_MESH_POINTS, self._cur):
            x = w * (cx + ax * math.sin(fx * t + px) + 0.08 * math.sin(2.3 * fx * t + py))
            y = h * (cy + ay * math.sin(fy * t + py) + 0.08 * math.sin(1.9 * fy * t + px))
            c = QColor(round(col[0]), round(col[1]), round(col[2]))
            hue, sat, lig, _ = c.getHsl()
            if hue >= 0:
                c.setHsl((hue + round(14 * math.sin(0.21 * t + px))) % 360, sat, lig)
            r = big * rad * (1 + 0.12 * math.sin(0.37 * t + px))
            g = QRadialGradient(x, y, r)
            for pos, a in _MESH_GLOW:
                c.setAlpha(a)
                g.setColorAt(pos, c)
            p.fillRect(rect, g)
            glows.append((x, y, r, c.lighter(165)))
        for k, (idx, ph) in enumerate(((1, 0.0), (3, 2.4))):
            col = self._cur[idx]
            p.save()
            p.translate(w / 2, h / 2)
            p.rotate(28 - 56 * k + 18 * math.sin(0.13 * t + ph))
            off = 0.35 * w * math.sin(0.17 * t + ph)
            g = QLinearGradient(off - 0.28 * w, 0, off + 0.28 * w, 0)
            lit = QColor(round(col[0]), round(col[1]), round(col[2])).lighter(150)
            for pos, a in ((0.0, 0), (0.5, 46), (1.0, 0)):
                lit.setAlpha(a)
                g.setColorAt(pos, lit)
            p.fillRect(QRectF(-2 * big, -2 * big, 4 * big, 4 * big), g)
            p.restore()
        p.setCompositionMode(QPainter.CompositionMode_Plus)
        for x, y, r, c in glows:
            g = QRadialGradient(x, y, r * 0.38)
            c.setAlpha(70)
            g.setColorAt(0.0, c)
            c.setAlpha(0)
            g.setColorAt(1.0, c)
            p.fillRect(rect, g)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        swell = round(28 + 14 * math.sin(0.29 * t))
        p.fillRect(rect, QColor(0, 0, 0, swell + 46))
        v = QRadialGradient(w / 2, h / 2, big * 0.8)
        v.setColorAt(0.0, QColor(0, 0, 0, 0))
        v.setColorAt(0.6, QColor(0, 0, 0, 0))
        v.setColorAt(1.0, QColor(0, 0, 0, 140))
        p.fillRect(rect, v)
        p.end()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.width() > 0 and self.height() > 0:
            size = (_MESH_WIDTH, max(1, round(_MESH_WIDTH * self.height() / self.width())))
            if (self._img.width(), self._img.height()) != size:
                self._img = QImage(size[0], size[1], QImage.Format_RGB32)
                self._render()

    def showEvent(self, e):
        super().showEvent(e)
        self._still = _reduced_motion()
        self.window().installEventFilter(self)
        if self._still:
            self._cur = [list(c) for c in self._tgt]
            self._render()
        self._sync()

    def hideEvent(self, e):
        self._timer.stop()
        super().hideEvent(e)

    def eventFilter(self, o, e):
        if e.type() == QEvent.WindowStateChange:
            self._sync()
        return False

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(self.rect(), self._img)


class PlayingView(QWidget):
    back = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._bg = _Mesh(self)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 14, 24, 8)

        top = QHBoxLayout()
        top.setSpacing(4)
        self.b_back = IconButton('ChevronUp', 36, 18, rotate=180)
        self.b_back.clicked.connect(self.back)
        self.b_align = _ToolButton(_ALIGN_ICON.get(music_settings.lyrics_align, 'm_align_center'), 36, 20)
        self.b_size = _ToolButton('m_fontsize', 36, 20)
        self.b_font = _ToolButton('m_font', 36, 20)
        self.b_queue = _ToolButton('m_queue', 36, 20)
        self.b_queue.setCheckable(True)
        self.b_queue.toggled.connect(lambda on: self.stack.setCurrentIndex(1 if on else 0))
        for b, tip in ((self.b_align, 'music.text_alignment'), (self.b_size, 'music.font_size'),
                       (self.b_font, 'music.font_family')):
            b.setToolTip(tr(tip))
        top.addWidget(self.b_back)
        top.addStretch(1)
        for b in (self.b_align, self.b_size, self.b_font):
            top.addWidget(b)
        top.addSpacing(8)
        top.addWidget(self.b_queue)
        root.addLayout(top)

        self.stack = QStackedWidget()
        self.lyrics = LyricView()
        self.queue = SongList()
        self.queue.setStyleSheet('QListWidget{background:rgba(0,0,0,70);border:none;border-radius:10px;}')
        qwrap = QWidget()
        ql = QHBoxLayout(qwrap)
        ql.setContentsMargins(0, 0, 0, 0)
        ql.addStretch(1)
        ql.addWidget(self.queue, 5)
        ql.addStretch(1)
        self.stack.addWidget(self.lyrics)
        self.stack.addWidget(qwrap)
        root.addWidget(self.stack, 1)


        self._size_pop = SizePopup(int(self.lyrics.scale * 100), self)
        self._size_pop.changed.connect(self._on_scale)
        self._font_pop = FontPopup(self)
        self._font_pop.chosen.connect(self._on_font)
        self._font_pop.reset.connect(lambda: self._on_font('', ''))
        self._size_pop.hide()
        self._font_pop.hide()
        self.b_align.clicked.connect(self._cycle_align)
        self.b_size.clicked.connect(lambda: self._toggle(self._size_pop, self.b_size))
        self.b_font.clicked.connect(lambda: self._toggle(self._font_pop, self.b_font))
        self._restore_font()

    def show_tab(self, i: int) -> None:
        self.b_queue.setChecked(i == 1)

    def _toggle(self, pop: QWidget, anchor: QWidget) -> None:
        other = self._font_pop if pop is self._size_pop else self._size_pop
        other.hide()
        if pop.isVisible():
            pop.hide()
            self._sync_pops()
            return
        if pop is self._font_pop:
            pop.prepare(self.lyrics.family)
        pt = anchor.mapTo(self, anchor.rect().bottomRight())
        pop.move(max(8, min(pt.x() - pop.width(), self.width() - pop.width() - 8)), pt.y() + 6)
        pop.raise_()
        pop.show()
        fade_in(pop, 120)
        self._sync_pops()

    def _sync_pops(self) -> None:
        self.b_size.setActive(self._size_pop.isVisible())
        self.b_font.setActive(self._font_pop.isVisible())

    def mousePressEvent(self, e):
        if self._size_pop.isVisible() or self._font_pop.isVisible():
            self._size_pop.hide()
            self._font_pop.hide()
            self._sync_pops()
        super().mousePressEvent(e)

    def _cycle_align(self) -> None:
        order = list(_ALIGN)
        a = order[(order.index(self.lyrics.align) + 1) % 3]
        self.lyrics.set_align(a)
        self.b_align.setIconName(_ALIGN_ICON[a])
        apply_music_settings(lyrics_align=a)

    def _on_scale(self, v: int) -> None:
        self.lyrics.scale = v / 100
        self.lyrics.restyle()
        apply_music_settings(lyrics_font_scale=self.lyrics.scale)

    def _on_font(self, family: str, path: str) -> None:
        self.lyrics.family = family
        self.lyrics.restyle()
        self._font_pop.select(family) if family else self._font_pop.list.setCurrentRow(-1)
        apply_music_settings(lyrics_font_family=family, lyrics_custom_font_path=path)

    def _restore_font(self) -> None:
        path, fam = music_settings.lyrics_custom_font_path, music_settings.lyrics_font_family
        if path and fam and os.path.isfile(path):
            fam = self._font_pop.register(path) or ''
        elif fam and fam not in QFontDatabase.families():
            fam = ''
        self.lyrics.family = fam

    def hideEvent(self, e):
        self._size_pop.hide()
        self._font_pop.hide()
        self._sync_pops()
        super().hideEvent(e)

    def set_colors(self, colors: list) -> None:
        self._bg.set_colors(colors)

    def set_playing(self, on: bool) -> None:
        self._bg.set_playing(on)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._bg.setGeometry(self.rect())


class SlideStack(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.base = self.over = None
        self._p, self.is_open = 0.0, False
        self._ani = QVariantAnimation(self, valueChanged=self._set)

    def set_base(self, w: QWidget) -> None:
        self.base = w
        w.setParent(self)
        w.setGeometry(self.rect())
        w.show()

    def set_over(self, w: QWidget) -> None:
        self.over = w
        w.setParent(self)
        w.hide()

    def set_open(self, on: bool, animate: bool = True) -> None:
        self.is_open = on
        self._ani.stop()
        if on:
            self.over.show()
            self.over.raise_()
        end = 1.0 if on else 0.0
        if not animate or not self.isVisible():
            self._set(end)
            return
        self._ani.setDuration(260 if on else 280)
        self._ani.setEasingCurve(QEasingCurve.OutQuart if on else QEasingCurve.InOutCubic)
        self._ani.setStartValue(self._p)
        self._ani.setEndValue(end)
        self._ani.start()

    def _set(self, p) -> None:
        self._p = float(p)
        if self.over is None:
            return
        y = int((1 - self._p) * self.height())
        if self.over.size() == self.size():
            self.over.move(0, y)
        else:
            self.over.setGeometry(0, y, self.width(), self.height())
        if self._p <= 0 and not self.is_open:
            self.over.hide()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.base is not None:
            self.base.setGeometry(self.rect())
        self._set(self._p)


class _EmptyState(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.setSpacing(8)
        self.icon = IconWidget(FluentIcon.MUSIC, self)
        self.icon.setFixedSize(44, 44)
        self.ring = IndeterminateProgressRing(self)
        self.ring.setFixedSize(40, 40)
        self.ring.hide()
        self.title = StrongBodyLabel('')
        self.body = CaptionLabel('')
        self.body.setWordWrap(True)
        for w in (self.title, self.body):
            w.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(self.ring, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(self.title)
        lay.addWidget(self.body)

    def set_loading(self, on: bool) -> None:
        self.ring.setVisible(on)
        for w in (self.icon, self.title, self.body):
            w.setVisible(not on)

    def set_state(self, icon, title: str, hint: str) -> None:
        self.set_loading(False)
        self.icon.setIcon(icon)
        self.title.setText(title)
        self.body.setText(hint)


class _CardActions(QWidget):
    _SIZE, _GAP = 34, 8

    def __init__(self, actions: dict, parent):
        super().__init__(parent)
        self._actions, self._over = actions, None
        self.setMouseTracking(True)

    def _rects(self) -> dict:
        n, s = len(self._actions), self._SIZE
        x = (self.width() - n * s - (n - 1) * self._GAP) // 2
        return {k: QRect(x + i * (s + self._GAP), (self.height() - s) // 2, s, s) for i, k in enumerate(self._actions)}

    def _hit(self, pos):
        return next((k for k, r in self._rects().items() if r.contains(pos)), None)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(self.rect()), 8, 8)
        p.setClipPath(clip)
        p.fillRect(self.rect(), QColor(0, 0, 0, 90))
        for name, r in self._rects().items():
            over, filled = name == self._over, name == 'play'
            r = r.adjusted(-2, -2, 2, 2) if over else r
            p.setPen(Qt.NoPen if filled else QPen(QColor(255, 255, 255, 255 if over else 200), 1.5))
            p.setBrush(QColor(255, 255, 255, 255) if filled else QColor(40, 40, 40, 235) if over else QColor(0, 0, 0, 140))
            p.drawEllipse(r)
            icon, px = ('Play', 20) if filled else (_ICON[name], 16)
            p.drawPixmap(r.x() + (r.width() - px) // 2, r.y() + (r.height() - px) // 2,
                         icon_pm(icon, '#111111' if filled else '#FFFFFF', px))

    def mouseMoveEvent(self, e):
        hit = self._hit(e.position().toPoint())
        if hit != self._over:
            self._over = hit
            self.setCursor(Qt.PointingHandCursor if hit else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, e):
        self._over = None
        self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        e.accept() if self._hit(e.position().toPoint()) else e.ignore()

    def mouseReleaseEvent(self, e):
        hit = self._hit(e.position().toPoint())
        if hit and e.button() == Qt.LeftButton:
            self._actions[hit]()
            e.accept()
        else:
            e.ignore()


class _Card(ClickWidget):
    def __init__(self, title: str, sub: str, url, round_cover: bool, on_click, menu=None, actions=None):
        super().__init__()
        self._url, self._art, self._title, self._menu = url, url, title, menu
        self.setFixedWidth(_DCARD)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        self.cover = Cover(_DCARD, _DCARD // 2 if round_cover else 8, self)
        name = ElidedLabel(14, QFont.DemiBold, _fg(), self)
        info = ElidedLabel(12, color=_dim(0.6), parent=self)
        name.setText(title)
        info.setText(sub)
        lay.addWidget(self.cover)
        lay.addSpacing(5)
        lay.addWidget(name)
        lay.addWidget(info)
        self.clicked.connect(on_click)
        self._ov = None
        if actions:
            self._ov = _CardActions(actions, self.cover)
            self._ov.setGeometry(0, 0, _DCARD, _DCARD)
            self._ov.hide()

    def enterEvent(self, e):
        super().enterEvent(e)
        if self._ov is not None:
            self._ov.show()
            self._ov.raise_()

    def leaveEvent(self, e):
        super().leaveEvent(e)
        if self._ov is not None:
            self._ov.hide()

    def showEvent(self, e):
        super().showEvent(e)
        if self._url:
            self.cover.set_url(self._url)
            self._url = None

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MiddleButton:
            if self._art and self.rect().contains(e.position().toPoint()):
                _preview_cover(self, self._art, self._title)
            return
        super().mouseReleaseEvent(e)

    def contextMenuEvent(self, e):
        if self._menu is not None:
            self._menu(self, e.globalPos())


class _Shelf(QWidget):
    def __init__(self, cards: list, parent=None):
        super().__init__(parent)
        self._cards = cards
        for c in cards:
            c.setParent(self)
        self.setFixedHeight(cards[0].sizeHint().height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        fit = max(1, (self.width() + _DGAP) // (_DCARD + _DGAP))
        for i, c in enumerate(self._cards):
            c.move(i * (_DCARD + _DGAP), 0)
            c.setVisible(i < fit)


class DiscoverView(SmoothScrollArea):
    song = Signal(object, object)
    collection = Signal(str, str)
    add = Signal(object)
    download = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.filled = False
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.enableTransparentBackground()
        self._box = QWidget()
        self._box.setStyleSheet('background:transparent;')
        self._lay = QVBoxLayout(self._box)
        self._lay.setContentsMargins(0, 8, 0, 16)
        self._lay.setSpacing(10)
        self.setWidget(self._box)

    def _song_menu(self, song, items, card, pos) -> None:
        m = RoundMenu(parent=card)
        m.addAction(Action(FluentIcon.PLAY, tr('music.play'), triggered=lambda: self.song.emit(song, items)))
        m.addAction(Action(FluentIcon.ADD_TO, tr('music.save_to_playlist'), triggered=lambda: self.add.emit(song)))
        m.addAction(Action(FluentIcon.DOWNLOAD, tr('music.download'), triggered=lambda: self.download.emit(song)))
        _extra_actions(m, card, song)
        m.exec(pos)

    def _collection_menu(self, kind: str, cid: str, url, title: str, card, pos) -> None:
        m = RoundMenu(parent=card)
        m.addAction(Action(FluentIcon.FOLDER, tr('music.open'), triggered=lambda: self.collection.emit(kind, cid)))
        if url:
            m.addAction(Action(FluentIcon.ZOOM_IN, tr('music.view_cover'),
                               triggered=lambda: _preview_cover(card, url, title)))
        m.exec(pos)

    def _add(self, title: str, cards: list) -> None:
        if cards:
            self.filled = True
            self._lay.addWidget(SubtitleLabel(title, self._box))
            self._lay.addWidget(_Shelf(cards, self._box))
            self._lay.addSpacing(10)

    def fill(self, data: dict) -> None:
        while self._lay.count():
            w = self._lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.filled = False
        for title, items in ((tr('music.because').format(t=data['because']), data['radio']),
                             (tr('music.trending'), data['songs'])):
            self._add(title, [_Card(s.song_name, s.singers, s.cover_url, False, partial(self.song.emit, s, items),
                                    partial(self._song_menu, s, items),
                                    {'play': partial(self.song.emit, s, items), 'add': partial(self.add.emit, s),
                                     'dl': partial(self.download.emit, s)}) for s in items])
        self._add(tr('music.new_albums'),
                  [_Card(a['title'], a['artist'], a['cover_url'], False, partial(self.collection.emit, 'Album', a['id']),
                         partial(self._collection_menu, 'Album', a['id'], a['cover_url'], a['title']))
                   for a in data['albums']])
        self._add(tr('music.top_artists'),
                  [_Card(a['name'], tr('music.artist'), a['cover_url'], True,
                         partial(self.collection.emit, 'Artist', a['id']),
                         partial(self._collection_menu, 'Artist', a['id'], a['cover_url'], a['name']))
                   for a in data['artists']])
        self._lay.addStretch(1)


_SLS_ROW = 46
_SLS_PAGE = 100
_SLS_LOSSLESS = {'flac', 'wav', 'alac', 'aiff', 'ape'}
_SLS_FORMATS = ('All formats', 'Lossless', 'MP3', 'Other')
_SLS_PEERS = (('Any peers', 1), ('2+ peers', 2), ('3+ peers', 3), ('5+ peers', 5), ('10+ peers', 10))
_SLS_BITRATES = (('Any bitrate', 0), ('192+ kbps', 192), ('256+ kbps', 256), ('320 kbps', 320))
_SLS_SORTS = (('status', 'Best availability'), ('peers', 'Most peers'), ('speed', 'Fastest upload'),
              ('quality', 'Best quality'), ('size', 'Largest'), ('time', 'Longest'), ('title', 'Title'))
_SLS_COLS = (('quality', 'Quality', 112), ('size', 'Size', 76), ('time', 'Time', 52), ('peers', 'Peers', 52),
             ('speed', 'Upload speed', 92), ('status', 'Availability', 104))
_SLS_SORT = {
    'title': lambda s: s.title.casefold(),
    'quality': lambda s: ((s.ext or '').lower() not in _SLS_LOSSLESS, -(s.bitrate or 0)),
    'size': lambda s: -(s.file_size_bytes or 0),
    'time': lambda s: -(s.duration_s or 0),
    'peers': lambda s: -len(_sls_info(s).get('sources', [])),
    'speed': lambda s: -_sls_info(s).get('speed', 0),
    'status': lambda s: (not _sls_info(s).get('free'), _sls_info(s).get('queue', 0),
                         -len(_sls_info(s).get('sources', [])), -_sls_info(s).get('speed', 0)),
}


def _sls_columns(width: int) -> dict:
    cols, x = {}, width - 82
    for key, _label, w in reversed(_SLS_COLS):
        if width < 900 and key in ('size', 'speed'):
            continue
        x -= w
        cols[key] = (x, w)
    cols['title'] = (54, max(80, x - 66))
    return cols


def _sls_size(n) -> str:
    n = float(n or 0)
    for unit in ('B', 'KB', 'MB'):
        if n < 1024:
            return f'{n:.0f} {unit}' if unit != 'MB' else f'{n:.1f} MB'
        n /= 1024
    return f'{n:.2f} GB'


def _sls_info(song) -> dict:
    return song.raw or {}


def _sls_art_key(song) -> tuple:
    raw = _sls_info(song)
    return raw.get('artist', ''), song.album or '', '' if song.album else song.title


class _SlsDelegate(_Delegate):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self._title, self._sub, self._cell = _font(13, QFont.DemiBold), _font(11), _font(12)

    def sizeHint(self, option, index):
        return QSize(0, _SLS_ROW)

    @staticmethod
    def button(row: QRect) -> QRect:
        return QRect(row.right() - 40, row.center().y() - 14, 28, 28)

    @staticmethod
    def album_button(row: QRect) -> QRect:
        return QRect(row.right() - 72, row.center().y() - 14, 28, 28)

    def paint(self, p, option, index):
        song = index.data(Qt.UserRole)
        raw, r = _sls_info(song), option.rect
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        p.save()
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.setPen(Qt.NoPen)
        if selected or hover:
            tint = QColor(themeColor()) if selected else _fg()
            tint.setAlpha(40 if selected else 12)
            p.setBrush(tint)
            p.drawRoundedRect(QRectF(r).adjusted(2, 1, -2, -1), 7, 7)
        art = QRect(r.x() + 10, r.center().y() - 16, 34, 34)
        url = song.cover_url
        pm = images.peek(url, 34) if url else None
        if url and pm is None:
            images.get(url, 34, lambda got: got.isNull() or self.view.viewport().update(), owner=self.view)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(art), 5, 5)
        p.setClipPath(clip)
        p.drawPixmap(art, pm if pm is not None and not pm.isNull() else _ph(34))
        p.setClipping(False)
        cols = _sls_columns(r.width())

        def text(key, value, font, color, y=r.y(), h=r.height()):
            x, w = cols[key]
            if hover and key == 'title':
                return _draw_scroll(p, QRect(r.x() + x, y, w - 8, h), value, font, color,
                                    self.view.tick_for((index.row(), y)))
            p.setFont(font)
            p.setPen(color)
            p.drawText(QRect(r.x() + x, y, w - 8, h), Qt.AlignVCenter | Qt.AlignLeft,
                       QFontMetrics(font).elidedText(value, Qt.ElideRight, w - 8))

        sub = ' \u00b7 '.join(v for v in (raw.get('artist'), (song.album or '').replace('_', ' ')) if v)
        text('title', song.title, self._title, _fg(), r.y() + 5, 19)
        text('title', sub or raw.get('username', ''), self._sub, _dim(0.5), r.y() + 23, 17)
        ext = (song.ext or '').lower()
        quality = ext.upper() + (f' {song.bitrate}' if song.bitrate and ext not in _SLS_LOSSLESS else '')
        x, _w = cols['quality']
        p.setFont(self._sub)
        color = QColor('#6fd3a0') if ext in _SLS_LOSSLESS else _dim(0.75)
        pill = QRectF(r.x() + x, r.center().y() - 9, QFontMetrics(self._sub).horizontalAdvance(quality) + 14, 18)
        fill = QColor(color)
        fill.setAlpha(28)
        p.setPen(Qt.NoPen)
        p.setBrush(fill)
        p.drawRoundedRect(pill, 5, 5)
        p.setPen(color)
        p.drawText(pill, Qt.AlignCenter, quality)
        for key, value in (('size', _sls_size(song.file_size_bytes)), ('time', song.duration or '\u2013'),
                           ('peers', str(len(raw.get('sources') or [1]))),
                           ('speed', f"{_sls_size(raw.get('speed'))}/s")):
            if key in cols:
                text(key, value, self._cell, _dim(0.6))
        free = raw.get('free')
        text('status', '\u25cf Ready' if free else f"\u25cf {raw.get('queue', 0)} queued", self._cell,
             QColor('#6fd3a0' if free else '#f0b45a'))
        br = self.button(r)
        if hover:
            p.setPen(Qt.NoPen)
            p.setBrush(themeColor())
            p.drawEllipse(br)
        p.drawPixmap(br.x() + 6, br.y() + 6, icon_pm('l_dl', '#FFFFFF' if hover else _dim(1).name(), 16))
        ar = self.album_button(r)
        if hover:
            p.setBrush(QColor(255, 255, 255, 28))
            p.setPen(Qt.NoPen)
            p.drawEllipse(ar)
        p.setOpacity(1.0 if hover else 0.6)
        p.drawPixmap(ar.x() + 5, ar.y() + 5, icon_pm('m_queue', _fg().name(), 18))
        p.restore()


class _SlsHeader(QWidget):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(26)
        self.setCursor(Qt.PointingHandCursor)
        self.key, self.reverse, self.count = 'status', False, ''

    def paintEvent(self, _):
        p = QPainter(self)
        cols = _sls_columns(self.width())
        for key, label, _w in (('title', 'Title', 0), *_SLS_COLS):
            if key not in cols:
                continue
            x, w = cols[key]
            if key == 'title':
                x = 10
                label = f'Title  {self.count}'.strip()
            active = key == self.key
            if active:
                label += ' \u2191' if self.reverse else ' \u2193'
            p.setFont(_font(11, QFont.DemiBold))
            p.setPen(themeColor() if active else _dim(0.45))
            p.drawText(QRect(x, 0, w + (40 if key == 'title' else 0), self.height()), Qt.AlignVCenter, label)
        p.setPen(_dim(0.1))
        p.drawLine(4, self.height() - 1, self.width() - 4, self.height() - 1)

    def mouseReleaseEvent(self, e):
        pos = e.position().x()
        cols = _sls_columns(self.width())
        key = next((k for k, (x, w) in cols.items() if k != 'title' and x <= pos < x + w), None)
        if key is None:
            if pos >= cols['title'][0] + cols['title'][1]:
                return
            key = 'title'
        self.reverse = not self.reverse if key == self.key else False
        self.key = key
        self.update()
        self.changed.emit()


class _SlsResults(_Ticker, ListWidget):
    album = Signal(object)
    download = Signal(object)
    menu = Signal(object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tick_init()
        self.setItemDelegate(_SlsDelegate(self))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setStyleSheet('QListWidget{background:transparent;border:none;}')

    def selected(self) -> list:
        return [i.data(Qt.UserRole) for i in self.selectedItems()]

    def mouseReleaseEvent(self, e):
        point = e.position().toPoint()
        item = self.itemAt(point)
        if e.button() == Qt.MiddleButton:
            song = item.data(Qt.UserRole) if item is not None else None
            if song is not None and song.cover_url:
                _preview_cover(self, song.cover_url, song.title)
            return
        if (e.button() == Qt.LeftButton and item is not None
                and _SlsDelegate.album_button(self.visualItemRect(item)).contains(point)):
            self.album.emit(item.data(Qt.UserRole))
        if (e.button() == Qt.LeftButton and item is not None
                and _SlsDelegate.button(self.visualItemRect(item)).contains(point)):
            self.download.emit(item.data(Qt.UserRole))
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        point = e.position().toPoint()
        item = self.itemAt(point)
        if item is not None and not _SlsDelegate.album_button(self.visualItemRect(item)).contains(point):
            self.download.emit(item.data(Qt.UserRole))

    def contextMenuEvent(self, e):
        item = self.itemAt(e.pos())
        if item is not None:
            self.menu.emit(item.data(Qt.UserRole), e.globalPos())


class _SlsSignals(QObject):
    progress = Signal(str, object, object, float)
    status = Signal(str, str)
    finished = Signal(str, bool, str)
    count = Signal(int, int)
    art = Signal(object, str)


class _SlsJob(QRunnable):
    def __init__(self, jid, song, dest, signals, sub=''):
        super().__init__()
        self.setAutoDelete(False)
        self.jid, self.song, self.dest, self.signals, self.sub = jid, song, dest, signals, sub
        self.cancelled = threading.Event()

    def run(self):
        last = [0.0]

        def progress(done, total, speed):
            now = time.monotonic()
            if now - last[0] >= 0.4 or done >= total:
                last[0] = now
                self.signals.progress.emit(self.jid, done, total, speed)

        try:
            if self.cancelled.is_set():
                raise RuntimeError('Cancelled')
            path = sls.soulseek.download_song(self.song, self.dest, progress, self.cancelled.is_set,
                                              lambda t: self.signals.status.emit(self.jid, t))
            if self.sub:
                target = os.path.join(self.dest, self.sub)
                os.makedirs(target, exist_ok=True)
                path = shutil.move(path, os.path.join(target, os.path.basename(path)))
            self.signals.finished.emit(self.jid, True, path)
        except Exception as exc:
            error = 'Cancelled' if self.cancelled.is_set() else str(exc)[:200] or 'Download failed'
            self.signals.finished.emit(self.jid, False, error)


class _SlsTask:
    def __init__(self, song, sub=''):
        self.song, self.sub, self.job, self.iid, self.active = song, sub, None, None, False


def _sls_leaf(path: str) -> str:
    return path.replace('\\', '/').rstrip('/').rpartition('/')[2]


def _sls_detail(song) -> str:
    return ' \u00b7 '.join(v for v in (song.duration, _sls_size(song.file_size_bytes)) if v)


class _SlsAlbumDialog(MessageBoxBase):
    def __init__(self, title: str, note: str, songs: list, parent=None, loading: bool = False):
        super().__init__(parent)
        self.alive = True
        self.finished.connect(lambda *_: setattr(self, 'alive', False))
        heading = SubtitleLabel(title, self)
        heading.setWordWrap(True)
        self.viewLayout.addWidget(heading)
        self._note = CaptionLabel(note, self)
        self.viewLayout.addWidget(self._note)
        self._bar = IndeterminateProgressBar(self, start=loading)
        self._bar.setFixedHeight(3)
        self._bar.setVisible(loading)
        self.viewLayout.addWidget(self._bar)
        row = QHBoxLayout()
        for label, state in (('Select all', True), ('Unselect all', False)):
            button = PushButton(label, self)
            button.clicked.connect(partial(self._set_all, state))
            row.addWidget(button)
        row.addStretch(1)
        self.viewLayout.addLayout(row)
        area = SmoothScrollArea(self)
        area.setFixedHeight(340)
        area.setWidgetResizable(True)
        area.enableTransparentBackground()
        box = QWidget()
        box.setStyleSheet('background:transparent;')
        self._layout = QVBoxLayout(box)
        self._layout.setContentsMargins(4, 4, 12, 4)
        self._layout.setSpacing(6)
        area.setWidget(box)
        self.viewLayout.addWidget(area)
        self.cancelButton.setText('Cancel')
        self.widget.setMinimumWidth(560)
        self._boxes = []
        self.set_songs(songs, note, loading)

    def set_songs(self, songs: list, note: str, loading: bool = False) -> None:
        while self._layout.count():
            w = self._layout.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self._boxes = []
        self._note.setText(note)
        self._bar.setVisible(loading)
        self._bar.start() if loading else self._bar.stop()
        for song in songs:
            name = _sls_leaf(_sls_info(song).get('filename', song.title))
            check = CheckBox(f'{name[:70]}   ({_sls_detail(song)})', self)
            check.setToolTip(name)
            check.setChecked(True)
            check.stateChanged.connect(lambda _: self._sync())
            self._layout.addWidget(check)
            self._boxes.append((check, song))
        self._layout.addStretch(1)
        self._sync()

    def _set_all(self, state: bool, *_) -> None:
        for check, _song in self._boxes:
            check.setChecked(state)

    def selected(self) -> list:
        return [song for check, song in self._boxes if check.isChecked()]

    def _sync(self) -> None:
        count = len(self.selected())
        self.yesButton.setText(f'Download {count}')
        self.yesButton.setEnabled(count > 0)


class _SlsBrowseDialog(MessageBoxBase):
    _FLAGS = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable

    def __init__(self, user: str, parent=None):
        super().__init__(parent)
        self.alive = True
        self.finished.connect(lambda *_: setattr(self, 'alive', False))
        self.viewLayout.addWidget(SubtitleLabel(f"{user}'s shares", self))
        self._note = CaptionLabel('Loading shared files\u2026', self)
        self.viewLayout.addWidget(self._note)
        self._bar = IndeterminateProgressBar(self)
        self._bar.setFixedHeight(3)
        self.viewLayout.addWidget(self._bar)
        self.filter = SearchLineEdit(self)
        self.filter.setPlaceholderText('Filter folders and files')
        self.filter.textChanged.connect(self._apply_filter)
        self.viewLayout.addWidget(self.filter)
        self.tree = TreeWidget(self)
        self.tree.setHeaderHidden(True)
        self.tree.setFixedHeight(340)
        self.tree.itemChanged.connect(lambda *_: self._sync())
        self.viewLayout.addWidget(self.tree)
        self.cancelButton.setText('Close')
        self.widget.setMinimumWidth(640)
        self._sync()

    def fail(self, text: str) -> None:
        self._bar.stop()
        self._bar.hide()
        self._note.setText(text[:160])

    def set_tree(self, tree: dict) -> None:
        self._bar.stop()
        self._bar.hide()
        self._note.setText(f'{len(tree)} folders with music' if tree else 'No shared music found (the user may share nothing or be offline).')
        self.tree.blockSignals(True)
        self.tree.setUpdatesEnabled(False)
        for folder, songs in tree.items():
            top = QTreeWidgetItem([f'{_sls_leaf(folder) or folder}  ({len(songs)})'])
            top.setToolTip(0, folder)
            top.setData(0, Qt.UserRole, folder)
            top.setFlags(self._FLAGS | Qt.ItemFlag.ItemIsAutoTristate)
            top.setCheckState(0, Qt.CheckState.Unchecked)
            for song in songs:
                child = QTreeWidgetItem([f'{_sls_leaf(_sls_info(song)["filename"])}  ({_sls_detail(song)})'])
                child.setFlags(self._FLAGS)
                child.setCheckState(0, Qt.CheckState.Unchecked)
                child.setData(0, Qt.UserRole, song)
                top.addChild(child)
            self.tree.addTopLevelItem(top)
        self.tree.setUpdatesEnabled(True)
        self.tree.blockSignals(False)
        self._sync()

    def _apply_filter(self, text: str) -> None:
        words = text.casefold().split()
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            head = top.toolTip(0).casefold()
            shown = 0
            for j in range(top.childCount()):
                child = top.child(j)
                hit = all(w in f'{head} {child.text(0).casefold()}' for w in words)
                child.setHidden(not hit)
                shown += hit
            top.setHidden(bool(words) and not shown)

    def selection(self) -> list:
        out = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            songs = [top.child(j).data(0, Qt.UserRole) for j in range(top.childCount())
                     if not top.child(j).isHidden() and top.child(j).checkState(0) == Qt.CheckState.Checked]
            if songs:
                out.append((_sls_leaf(top.data(0, Qt.UserRole)), songs))
        return out

    def _sync(self) -> None:
        count = sum(len(songs) for _f, songs in self.selection())
        self.yesButton.setText(f'Download {count}')
        self.yesButton.setEnabled(count > 0)


class SoulseekView(QWidget):
    logout = Signal()

    def __init__(self, manager, toast, parent=None):
        super().__init__(parent)
        self._manager, self._toast = manager, toast
        self._songs: list = []
        self._shown: list = []
        self._tasks: dict[str, _SlsTask] = {}
        self._sid = 0
        self._user = ''
        self._stop_search = threading.Event()
        self._closed = False
        self._art: dict = {}
        self._signals = _SlsSignals(self)
        self._signals.progress.connect(self._on_progress)
        self._signals.status.connect(self._on_status)
        self._signals.finished.connect(self._on_finished)
        self._signals.count.connect(self._on_count)
        self._signals.art.connect(self._on_art)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(6)
        self._art_pool = QThreadPool(self)
        self._art_pool.setMaxThreadCount(3)

        self.toolbar = QWidget()
        bar = QHBoxLayout(self.toolbar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(10)
        self.search = SearchLineEdit(self.toolbar)
        self.search.setPlaceholderText('Search Soulseek, ...')
        self.search.setToolTip('Tip: -word excludes, user:name searches one user')
        self.search.setFixedHeight(36)
        self.search.setMinimumWidth(160)
        self.search.setMaximumWidth(340)
        self.search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.search.returnPressed.connect(self.do_search)
        self.search.searchSignal.connect(lambda _q: self.do_search())
        self.b_stop = TransparentToolButton(FluentIcon.CLOSE, self.toolbar)
        self.b_stop.setToolTip('Stop searching')
        self.b_stop.clicked.connect(lambda: self._stop_search.set())
        self.b_stop.hide()
        self.b_selected = PrimaryPushButton(FluentIcon.DOWNLOAD, '', self.toolbar)
        self.b_selected.clicked.connect(lambda: self.download(self.results.selected()))
        self.b_selected.hide()
        self.filters = QWidget(self)
        self.format = ComboBox(self.filters)
        self.format.addItems(list(_SLS_FORMATS))
        self.peers = ComboBox(self.filters)
        self.peers.addItems([label for label, _n in _SLS_PEERS])
        self.bitrate = ComboBox(self.filters)
        self.bitrate.addItems([label for label, _n in _SLS_BITRATES])
        self.order = ComboBox(self.filters)
        self.order.addItems([label for _key, label in _SLS_SORTS])
        self.free = CheckBox('Ready only', self.filters)
        self.within = LineEdit(self.filters)
        self.within.setPlaceholderText('Filter results')
        self.within.setClearButtonEnabled(True)
        self.within.setMaximumWidth(260)
        row = QHBoxLayout(self.filters)
        row.setContentsMargins(0, 0, 0, 4)
        row.setSpacing(6)
        for w, width in ((self.format, 130), (self.peers, 122), (self.bitrate, 118), (self.order, 164)):
            w.setFixedWidth(width)
            row.addWidget(w)
        row.addSpacing(6)
        row.addWidget(self.free)
        row.addStretch(1)
        row.addWidget(self.within, 1)
        self.format.currentIndexChanged.connect(lambda _: self._render())
        self.peers.currentIndexChanged.connect(lambda _: self._render())
        self.bitrate.currentIndexChanged.connect(lambda _: self._render())
        self.order.currentIndexChanged.connect(self._on_order)
        self.free.stateChanged.connect(lambda _: self._render())
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(150)
        self._debounce.timeout.connect(self._render)
        self.within.textChanged.connect(lambda _: self._debounce.start())
        account = TransparentToolButton(FluentIcon.PEOPLE, self.toolbar)
        account.setToolTip('Soulseek account')
        account.clicked.connect(lambda: self._account_menu(account))
        wish = TransparentToolButton(FluentIcon.HEART, self.toolbar)
        wish.setToolTip('Wishlist')
        wish.clicked.connect(lambda: self._wish_menu(wish))
        self._wishes = _load_wishes()
        self._wish_busy = False
        self._wish_timer = QTimer(self)
        self._wish_timer.setInterval(300000)
        self._wish_timer.timeout.connect(self._check_wishes)
        self._wish_timer.start()
        bar.addStretch(1)
        bar.addWidget(self.b_selected)
        bar.addWidget(self.b_stop)
        bar.addWidget(self.search)
        cluster = ToolCluster(self.toolbar)
        for b in (wish, account):
            b.setFixedSize(32, 32)
            cluster.addWidget(b)
        bar.addWidget(cluster)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.loading = IndeterminateProgressBar(self, start=False)
        self.loading.setFixedHeight(2)
        root.addWidget(self.loading)
        root.addWidget(self.filters)
        self.header = _SlsHeader(self)
        self.header.changed.connect(self._on_header)
        root.addWidget(self.header)
        self.results = _SlsResults(self)
        self.results.download.connect(lambda s: self.download([s]))
        self.results.menu.connect(self._menu)
        self.results.album.connect(self._open_album)
        self.results.itemSelectionChanged.connect(self._on_selection)
        self.results.verticalScrollBar().valueChanged.connect(self._on_scroll)
        root.addWidget(self.results, 1)
        self.empty = _EmptyState(self)
        root.addWidget(self.empty, 1)
        self._show_message('Search Soulseek', 'Lossless and rare releases, shared by other users.')

    def _show_message(self, title: str, hint: str = '') -> None:
        self.empty.set_state(FluentIcon.SEARCH, title, hint)
        self.empty.show()
        self.header.hide()
        self.results.hide()
        self.filters.setVisible(title == 'Nothing matches')

    def _on_order(self, index: int) -> None:
        self.header.key, self.header.reverse = _SLS_SORTS[index][0], False
        self.header.update()
        self._render()

    def _on_header(self) -> None:
        self.order.blockSignals(True)
        self.order.setCurrentIndex([key for key, _label in _SLS_SORTS].index(self.header.key))
        self.order.blockSignals(False)
        self._render()

    def _account_menu(self, anchor) -> None:
        m = RoundMenu(parent=self)
        who = Action(FluentIcon.PEOPLE, self._user)
        who.setEnabled(False)
        m.addAction(who)
        m.addAction(Action(FluentIcon.FOLDER, 'Open downloads folder', triggered=self._open_folder))
        m.addAction(Action(FluentIcon.POWER_BUTTON, 'Log out', triggered=lambda: self.logout.emit()))
        m.exec(anchor.mapToGlobal(QPoint(0, anchor.height())))

    def set_user(self, name: str) -> None:
        self._user = name

    def reset(self) -> None:
        self._sid += 1
        self._stop_search.set()
        manager = self._manager()
        for jid, task in list(self._tasks.items()):
            if task.active and manager is not None and task.iid and manager.get(task.iid) is not None:
                manager.cancel(task.iid)
            else:
                self._cancel(jid)
        self._songs, self._shown = [], []
        self.results.clear()
        self.loading.stop()
        self.b_stop.hide()
        self._show_message('Search Soulseek', 'Lossless and rare releases, shared by other users.')

    def shutdown(self) -> None:
        self._closed = True
        self._wish_timer.stop()
        self._stop_search.set()
        self._art_pool.clear()
        for task in self._tasks.values():
            if task.job is not None:
                task.job.cancelled.set()

    def do_search(self) -> None:
        query, user = _clean_query(self.search.text()), ''
        if query.lower().startswith('user:'):
            head, _, query = query.partition(' ')
            user, query = head[5:], query.strip()
        if not query or not sls.soulseek.online:
            return
        self._stop_search.set()
        self._stop_search = stop = threading.Event()
        self._sid = sid = self._sid + 1
        self._songs, self._shown = [], []
        self._art_pool.clear()
        self._art = {k: v for k, v in self._art.items() if v}
        self.results.clear()
        self.loading.start()
        self.b_stop.show()
        self._show_message('Searching\u2026')
        signals = self._signals
        submit(sls.soulseek.search, args=(query,),
               kwargs={'on_count': lambda n: signals.count.emit(sid, n), 'is_cancelled': stop.is_set, 'user': user},
               on_done=lambda songs: self._found(sid, songs), on_error=lambda err: self._failed(sid, err))

    def _on_count(self, sid: int, n: int) -> None:
        if sid == self._sid and self.b_stop.isVisible():
            self.empty.body.setText(f'{n} files found')

    def _found(self, sid: int, songs: list) -> None:
        if sid != self._sid:
            return
        self.loading.stop()
        self.b_stop.hide()
        self._songs = songs
        self._render()

    def _failed(self, sid: int, err) -> None:
        if sid != self._sid:
            return
        self.loading.stop()
        self.b_stop.hide()
        self._show_message('Search failed', 'Try again in a moment.')
        self._toast('error', 'Soulseek', str(err)[:120], 4000)

    def _visible(self) -> list:
        kind = self.format.currentIndex()
        minimum = _SLS_PEERS[max(0, self.peers.currentIndex())][1]
        min_rate = _SLS_BITRATES[max(0, self.bitrate.currentIndex())][1]
        words = self.within.text().casefold().split()
        out = []
        for song in self._songs:
            ext = (song.ext or '').lower()
            group = 1 if ext in _SLS_LOSSLESS else 2 if ext == 'mp3' else 3
            if (kind and group != kind) or len(_sls_info(song).get('sources') or [1]) < minimum:
                continue
            if min_rate and group != 1 and (song.bitrate or 0) < min_rate:
                continue
            raw = _sls_info(song)
            name = raw.get('_n') or raw.setdefault('_n', raw.get('filename', '').casefold().replace('_', ' '))
            if any((w[1:] in name) if w.startswith('-') and len(w) > 1 else (w not in name) for w in words):
                continue
            if self.free.isChecked() and not _sls_info(song).get('free'):
                continue
            out.append(song)
        out.sort(key=_SLS_SORT[self.header.key], reverse=self.header.reverse)
        return out

    def _render(self) -> None:
        if self.b_stop.isVisible() or not self._sid:
            return
        songs = self._shown = self._visible()
        self.results.setUpdatesEnabled(False)
        self.results.clear()
        self._more()
        self.results.setUpdatesEnabled(True)
        if songs:
            self.empty.hide()
            self.filters.show()
            self.header.count = f'\u00b7 {len(songs)}'
            self.header.show()
            self.header.update()
            self.results.show()
        elif self._songs:
            self._show_message('Nothing matches', 'Loosen the filters above.')
        else:
            self._show_message('No results', 'Try fewer words.')
        self._on_selection()

    def _more(self) -> None:
        batch = self._shown[self.results.count():self.results.count() + _SLS_PAGE]
        for song in batch:
            if not song.cover_url and self._art.get(_sls_art_key(song)):
                song.cover_url = self._art[_sls_art_key(song)]
            item = QListWidgetItem()
            item.setData(Qt.UserRole, song)
            self.results.addItem(item)
        self._load_art(batch)

    def _on_scroll(self, value: int) -> None:
        if self.results.count() < len(self._shown) and value >= self.results.verticalScrollBar().maximum() - 300:
            self._more()

    def _load_art(self, songs: list) -> None:
        for song in songs:
            key = _sls_art_key(song)
            if key in self._art or song.cover_url:
                continue
            if len(self._art) > 600:
                break
            self._art[key] = ''
            args = (key[0], key[1], song.title)
            self._art_pool.start(lambda k=key, a=args: self._fetch_art(k, a))

    def _fetch_art(self, key, args) -> None:
        if self._closed:
            return
        try:
            url = metadata.find_art(*args)
            if url:
                self._signals.art.emit(key, url)
        except Exception:
            logger.warning('Artwork lookup failed', exc_info=True)

    def _on_art(self, key, url: str) -> None:
        key = tuple(key)
        self._art[key] = url
        for song in self._songs:
            if not song.cover_url and _sls_art_key(song) == key:
                song.cover_url = url
        self.results.viewport().update()

    def _on_selection(self) -> None:
        n = len(self.results.selectedItems())
        self.b_selected.setVisible(n > 1)
        self.b_selected.setText(f'Download {n}')

    def _menu(self, song, pos) -> None:
        chosen = self.results.selected()
        if song not in chosen:
            chosen = [song]
        m = RoundMenu(parent=self)
        m.addAction(Action(FluentIcon.DOWNLOAD, f'Download ({len(chosen)})', triggered=lambda: self.download(chosen)))
        m.addAction(Action(FluentIcon.ALBUM, 'Download album\u2026', triggered=lambda: self._open_album(song)))
        user = _sls_info(song).get('username')
        if user:
            m.addAction(Action(FluentIcon.PEOPLE, f"Browse {user}'s shares", triggered=lambda: self._browse(user)))
        if song.album:
            m.addAction(Action(FluentIcon.SEARCH, 'Search for this album', triggered=lambda: self._search_for(song.album)))
        m.addAction(Action(FluentIcon.COPY, 'Copy filename',
                           triggered=lambda: self._copy(_sls_info(song).get('filename', ''))))
        m.exec(pos)

    def _open_album(self, song) -> None:
        user = _sls_info(song).get('username')
        folder = sls.dir_of(_sls_info(song).get('filename', ''))
        found = {path: other for other in self._songs for name, path in _sls_info(other).get('sources', [])
                 if name == user and sls.dir_of(path) == folder}
        seed = list({s.download_url: s for s in found.values()}.values()) or [song]
        title = (song.album or 'Album').replace('_', ' ')
        dialog = _SlsAlbumDialog(title, 'Loading the full folder\u2026', self._album_tracks(song, found, seed),
                                 self.window(), loading=True)

        def done(songs):
            if not dialog.alive:
                return
            note = f'Complete folder shared by {user}' if songs else f"Could not load {user}'s folder. Showing only the tracks found by your search."
            tracks = self._album_tracks(song, found, songs or seed)
            dialog.set_songs(tracks, f'{note} \u00b7 {len(tracks)} tracks')

        submit(sls.soulseek.folder, args=(song,), priority=Priority.HIGH, on_done=done, on_error=lambda _e: done([]))
        if dialog.exec():
            self.download(dialog.selected(), title)

    @staticmethod
    def _album_tracks(song, found: dict, songs: list) -> list:
        user = _sls_info(song).get('username')
        for track in songs:
            match = found.get(_sls_info(track).get('filename'))
            if match is not None and match.file_size_bytes == track.file_size_bytes:
                first = [user, _sls_info(track)['filename']]
                others = [s for s in _sls_info(match).get('sources', []) if s[0] != user]
                track.raw = {**_sls_info(track), 'sources': [first, *others]}
            track.cover_url = track.cover_url or song.cover_url
        return sorted(songs, key=lambda s: _sls_info(s).get('filename', '').casefold())

    def _browse(self, user: str) -> None:
        dialog = _SlsBrowseDialog(user, self.window())
        submit(sls.soulseek.browse, args=(user,), priority=Priority.HIGH,
               on_done=lambda tree: dialog.alive and dialog.set_tree(tree),
               on_error=lambda err: dialog.alive and dialog.fail(str(err)))
        if dialog.exec():
            for folder, songs in dialog.selection():
                self.download(songs, folder)

    def _wish_menu(self, anchor) -> None:
        m = RoundMenu(parent=self)
        query = _clean_query(self.search.text())
        if query and not query.lower().startswith('user:') and all(w['q'] != query for w in self._wishes):
            m.addAction(Action(FluentIcon.ADD, f'Add "{query}"', triggered=lambda: self._wish_add(query)))
        for wish in self._wishes:
            label = wish['q'] + (f"  ({wish['new']} new)" if wish.get('new') else '')
            m.addAction(Action(FluentIcon.SEARCH, label, triggered=partial(self._wish_open, wish['q'])))
        if self._wishes:
            sub = RoundMenu('Remove', self)
            for wish in self._wishes:
                sub.addAction(Action(FluentIcon.DELETE, wish['q'], triggered=partial(self._wish_remove, wish['q'])))
            m.addMenu(sub)
        if not m.actions():
            hint = Action(FluentIcon.HEART, 'Search for something, then add it here')
            hint.setEnabled(False)
            m.addAction(hint)
        m.exec(anchor.mapToGlobal(QPoint(0, anchor.height())))

    def _wish_add(self, query: str) -> None:
        self._wishes.append({'q': query, 'n': len(self._songs), 'new': 0, 'at': time.time()})
        _save_wishes(self._wishes)
        self._toast('success', 'Soulseek', tr('music.sls_wish_added', q=query), 3000)

    def _wish_remove(self, query: str) -> None:
        self._wishes = [w for w in self._wishes if w['q'] != query]
        _save_wishes(self._wishes)

    def _wish_open(self, query: str) -> None:
        for wish in self._wishes:
            if wish['q'] == query:
                wish['new'] = 0
        _save_wishes(self._wishes)
        self._search_for(query)

    def _check_wishes(self) -> None:
        if self._wish_busy or self._closed or not self._wishes or not sls.soulseek.online:
            return
        self._wish_busy = True
        wish = min(self._wishes, key=lambda w: w.get('at', 0))
        wish['at'] = time.time()
        submit(sls.soulseek.search, args=(wish['q'],), kwargs={'timeout': 15},
               on_done=lambda songs: self._wish_done(wish, len(songs)),
               on_error=lambda _e: setattr(self, '_wish_busy', False))

    def _wish_done(self, wish: dict, count: int) -> None:
        self._wish_busy = False
        if count > wish.get('n', 0) and wish in self._wishes:
            wish['new'] = wish.get('new', 0) + count - wish.get('n', 0)
            self._toast('info', tr('music.sls_wishlist'), tr('music.sls_wish_hits', count=count, q=wish['q']), 6000)
        wish['n'] = count
        _save_wishes(self._wishes)

    def _search_for(self, text: str) -> None:
        self.search.setText(text.replace('_', ' '))
        self.do_search()

    @staticmethod
    def _copy(text: str) -> None:
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(text)

    def _open_folder(self) -> None:
        path = _music_dir()
        os.makedirs(path, exist_ok=True)
        system.open_path(path)

    def download(self, songs: list, folder: str = '') -> None:
        sub = _SUB_BAD.sub('_', folder.replace('_', ' ')).strip(' .')[:80]
        busy = {t.song.download_url for t in self._tasks.values() if t.active}
        added = 0
        for song in songs:
            if song.download_url in busy:
                continue
            busy.add(song.download_url)
            self._add(song, sub)
            added += 1
        if added:
            self._toast('success', 'Soulseek', tr('music.sls_added', n=added), 2000)
        elif songs:
            self._toast('info', 'Soulseek', tr('music.sls_downloading'), 2000)

    def _add(self, song, sub: str = '') -> None:
        jid = uuid.uuid4().hex
        task = self._tasks[jid] = _SlsTask(song, sub)
        manager = self._manager()
        if manager is not None:
            task.iid = manager.add_external(game_name=song.title, console=_sls_info(song).get('username', ''),
                                            source='Soulseek', category='music',
                                            total_bytes=song.file_size_bytes or 0)
            manager.register_external_cancel(task.iid, lambda: self._cancel(jid), lambda: self._start(jid))
        self._start(jid)

    def _start(self, jid: str) -> None:
        task = self._tasks.get(jid)
        if task is None:
            return
        task.active = True
        task.job = _SlsJob(jid, task.song, _music_dir(), self._signals, task.sub)
        self._update(task, note='Waiting to start')
        self._pool.start(task.job)

    def _cancel(self, jid: str) -> None:
        task = self._tasks.get(jid)
        if task is None:
            return
        if task.job is not None:
            task.job.cancelled.set()
            if task.active and not self._pool.tryTake(task.job):
                return
        self._tasks.pop(jid, None)

    def _update(self, task, **values) -> None:
        manager = self._manager()
        if manager is not None and task.iid:
            manager.update_external(task.iid, **values)

    def _on_status(self, jid: str, text: str) -> None:
        task = self._tasks.get(jid)
        if task is not None and task.active:
            self._update(task, note='' if text == 'Downloading' else text)

    def _on_progress(self, jid: str, done, total, speed: float) -> None:
        task = self._tasks.get(jid)
        if task is not None and task.active:
            self._update(task, downloaded_bytes=done, total_bytes=total or task.song.file_size_bytes or 0,
                         speed_down_kbps=speed / 1024)

    def _on_finished(self, jid: str, ok: bool, result: str) -> None:
        task = self._tasks.get(jid)
        if task is None:
            return
        task.active = False
        manager = self._manager()
        if ok or result == 'Cancelled':
            self._tasks.pop(jid, None)
        if manager is not None and task.iid:
            if ok:
                manager.complete_external(task.iid, result)
            elif result != 'Cancelled':
                manager.fail_external(task.iid, result)
        elif not ok and result != 'Cancelled':
            self._toast('error', 'Soulseek', result[:120], 4000)


class MusicPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._player = MusicPreviewPlayer(self)
        self._store = PlaylistStore(self)
        self._dl_manager = None
        self._dl_speed: dict = {}
        self._songs: list = []
        self._keys: set = set()
        self._queue: list = []
        self._queue_src, self._queue_len = None, -1
        self._recent_save = QTimer(self)
        self._recent_save.setSingleShot(True)
        self._recent_save.setInterval(1500)
        self._recent_save.timeout.connect(lambda: submit(_save_recent, args=(list(self._recent_songs),)))
        self._recent_songs: list = _load_recent()
        self._refresh_tried: dict = {}
        self._token = None
        self._cur_pl = None
        self._cur_key = None
        self._continue_key = None
        self._continue_payload = None
        self._continue_at = 0.0
        self._lrc: dict = {}
        self._lrc_pending: set = set()
        self._lrc_signals = _LrcSignals(self)
        self._lrc_signals.finished.connect(self._on_lrc)
        self._lrc_shown = None
        self._cancel_ev = threading.Event()
        self._sid = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._main = SlideStack(self)
        root.addWidget(self._main, 1)
        self.bar = PlayBar(self._player, self)
        root.addWidget(self.bar)

        lib = QWidget()
        ll = QVBoxLayout(lib)
        ll.setContentsMargins(24, 12, 24, 0)
        ll.setSpacing(8)
        top = QHBoxLayout()
        self._pivot = Pivot(lib)
        self._pivot.addItem('songs', tr('music.songs'), lambda: self._tabs.setCurrentIndex(0))
        self._pivot.addItem('recent', tr('music.recent'), lambda: self._tabs.setCurrentIndex(1))
        self._pivot.addItem('playlists', tr('music.playlists'), lambda: self._tabs.setCurrentIndex(2))
        self._pivot.addItem('soulseek', 'Soulseek', lambda: self._tabs.setCurrentIndex(3))
        self._pivot.setCurrentItem('songs')
        self._search = SearchLineEdit(lib)
        self._search.setPlaceholderText(tr('music.search_placeholder'))
        self._search.setMinimumWidth(160)
        self._search.setMaximumWidth(340)
        self._search.setFixedHeight(36)
        self._search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._search.returnPressed.connect(self._on_search)
        self._search.searchSignal.connect(lambda _q: self._on_search())
        from src.gui.stuff.search_history import attach as attach_search_history
        attach_search_history(self._search, 'music', lambda _text: self._on_search())
        self._search.setToolTip('Tip: artist:name, album:name or playlist:name')
        self._b_filter = TransparentToolButton(FluentIcon.FILTER, lib)
        self._b_filter.setToolTip(tr('music.filter'))
        self._b_filter.clicked.connect(self._on_filters)
        self._b_view = TransparentToolButton(getattr(FluentIcon, 'APPLICATION', FluentIcon.MENU), lib)
        self._b_view.setToolTip(tr('music.grid_view'))
        self._b_view.clicked.connect(self._toggle_view)
        self._b_home = TransparentToolButton(FluentIcon.HOME, lib)
        self._b_home.setToolTip(tr('music.discover'))
        self._b_home.clicked.connect(self._go_home)
        self._b_home.hide()
        self._b_cancel = TransparentToolButton(FluentIcon.CLOSE, lib)
        self._b_cancel.hide()
        self._b_cancel.clicked.connect(self._on_cancel)
        top.addWidget(self._pivot)
        top.addStretch(1)
        cluster = self._cluster = ToolCluster(lib)
        for b in (self._b_home, self._b_filter, self._b_view):
            b.setFixedSize(32, 32)
            cluster.addWidget(b)
        top.setSpacing(10)
        for w in (self._b_cancel, self._search, cluster):
            top.addWidget(w)
        ll.addLayout(top)
        self._loading = IndeterminateProgressBar(lib, start=False)
        self._loading.setFixedHeight(3)
        ll.addWidget(self._loading)
        self._tabs = QStackedWidget(lib)
        ll.addWidget(self._tabs, 1)

        st = QWidget()
        sl = QVBoxLayout(st)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)
        self._res_stack = QStackedWidget(st)
        lw = QWidget()
        lv = QVBoxLayout(lw)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(0)
        lv.addWidget(ListHeader(lw))
        self.results = SongList(parent=lw)
        lv.addWidget(self.results, 1)
        self.grid_songs = SongGrid()
        self._res_stack.addWidget(lw)
        self._res_stack.addWidget(self.grid_songs)
        self._grid_mode = False
        sl.addWidget(self._res_stack, 1)
        self._empty = _EmptyState(st)
        sl.addWidget(self._empty, 1)
        self._discover = DiscoverView(st)
        sl.addWidget(self._discover, 1)
        self._discover.hide()
        self._discover_done = False
        self._show_empty('start')
        self._tabs.addWidget(st)

        recent = QWidget()
        rl = QVBoxLayout(recent)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        self._recent_content = QWidget(recent)
        rc = QVBoxLayout(self._recent_content)
        rc.setContentsMargins(0, 0, 0, 0)
        rc.setSpacing(8)
        rrow = QHBoxLayout()
        self._b_clear_recent = PushButton(FluentIcon.DELETE, tr('music.clear_recent'), self._recent_content)
        self._b_clear_recent.clicked.connect(self._clear_recent)
        rrow.addStretch(1)
        rrow.addWidget(self._b_clear_recent)
        rc.addLayout(rrow)
        rc.addWidget(ListHeader(self._recent_content))
        self.recent = SongList(parent=self._recent_content)
        rc.addWidget(self.recent, 1)
        rl.addWidget(self._recent_content, 1)
        self._recent_empty = _EmptyState(recent)
        rl.addWidget(self._recent_empty, 1)
        self._update_recent_empty()
        self._tabs.addWidget(recent)

        pt = QStackedWidget()
        self.grid = PlaylistGrid()
        home = QWidget()
        hl = QVBoxLayout(home)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)
        hrow = QHBoxLayout()
        self._b_new = PrimaryPushButton(FluentIcon.ADD, tr('music.new_playlist'), home)
        self._b_new.clicked.connect(self._new_playlist)
        hrow.addStretch(1)
        hrow.addWidget(self._b_new)
        hl.addLayout(hrow)
        hl.addWidget(self.grid, 1)
        self._pl_empty = _EmptyState(home)
        hl.addWidget(self._pl_empty, 1)
        pt.addWidget(home)
        detail = QWidget()
        dl = QVBoxLayout(detail)
        dl.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        head.setSpacing(18)
        b_back = TransparentToolButton(FluentIcon.RETURN, detail)
        b_back.clicked.connect(self._close_playlist)
        self._pl_cover = Cover(120, 8, detail)
        self._pl_cover.set_previewable(True)
        self._pl_cover.clicked.connect(lambda url: _preview_cover(self, url, self._pl_name.text()))
        info = QVBoxLayout()
        self._pl_name = SubtitleLabel('', detail)
        self._pl_count = CaptionLabel('', detail)
        brow = QHBoxLayout()
        b_play = PrimaryPushButton(FluentIcon.PLAY, tr('music.play_all'), detail)
        b_shuf = PushButton(getattr(FluentIcon, 'SHUFFLE', FluentIcon.SYNC), tr('music.shuffle'), detail)
        b_dlall = PushButton(FluentIcon.DOWNLOAD, tr('music.download_all'), detail)
        b_ren = TransparentToolButton(FluentIcon.EDIT, detail)
        b_del = TransparentToolButton(FluentIcon.DELETE, detail)
        for w in (b_play, b_shuf, b_dlall, b_ren, b_del):
            brow.addWidget(w)
        brow.addStretch(1)
        info.addStretch(1)
        info.addWidget(self._pl_name)
        info.addWidget(self._pl_count)
        info.addSpacing(6)
        info.addLayout(brow)
        info.addStretch(1)
        head.addWidget(b_back, 0, Qt.AlignTop)
        head.addWidget(self._pl_cover)
        head.addLayout(info, 1)
        dl.addLayout(head)
        dl.addSpacing(8)
        dl.addWidget(ListHeader(detail))
        self.pl_songs = SongList(removable=True, parent=detail)
        dl.addWidget(self.pl_songs, 1)
        pt.addWidget(detail)
        self._pl_stack = pt
        self._tabs.addWidget(pt)
        self._tabs.addWidget(self._build_soulseek())
        top.addWidget(self._sls_view.toolbar, 1)
        self._shown_tabs, self._sls_saved = {0}, None
        self._tabs.currentChanged.connect(self._sync_toolbars)
        self._tabs.currentChanged.connect(self._on_tab_shown)
        self._sync_toolbars()

        self._main.set_base(lib)
        self.view = PlayingView()
        self._main.set_over(self.view)

        for name, lst in (('results', self.results), ('results', self.grid_songs), ('pl', self.pl_songs),
                          ('queue', self.view.queue), ('recent', self.recent)):
            lst.play.connect(partial(self._on_play_song, name))
            lst.download.connect(self._on_download)
            lst.add.connect(self._on_add_to_playlist)
        self.pl_songs.remove.connect(lambda s: self._store.remove_song(self._cur_pl, s.key))
        self.grid.open.connect(self._open_playlist)
        self.grid.play.connect(self._play_playlist)
        self.grid.rename.connect(self._rename_playlist)
        self.grid.delete.connect(self._delete_playlist)
        b_play.clicked.connect(lambda: self._play_playlist(self._cur_pl))
        b_shuf.clicked.connect(lambda: self._play_playlist(self._cur_pl, True))
        b_dlall.clicked.connect(lambda: self._download_all(self._pl_songs_now()))
        b_ren.clicked.connect(lambda: self._rename_playlist(self._cur_pl))
        b_del.clicked.connect(lambda: self._delete_playlist(self._cur_pl))
        self._store.playlists_changed.connect(self._refresh_playlists)
        self.bar.open_playing.connect(self._open_playing)
        self.bar.cover.loaded.connect(self._extract_colors)
        self.bar.add_requested.connect(self._add_current)
        self.bar.hide()
        self._player.state_changed.connect(lambda _s: QTimer.singleShot(0, self._check_idle))
        self._player.state_changed.connect(lambda st: self.view.set_playing(st == 'playing'))
        self.view.set_playing(self._player.is_playing)
        self.view.back.connect(lambda: self._main.set_open(False))
        self.view.lyrics.seek.connect(self._player.seek)
        self._discover.song.connect(self._play)
        self._discover.collection.connect(self._open_collection)
        self._discover.add.connect(self._on_add_to_playlist)
        self._discover.download.connect(self._on_download)
        self._player.song_changed.connect(self._on_song_changed)
        self._player.position_changed.connect(self._on_position)
        self._player.position_changed.connect(self._on_continue_tick)
        self._player.error.connect(self._on_playback_error)
        submit(credentials.load, args=('soulseek',), on_done=self._sls_restore)
        submit(_tools_job)
        for area in self.findChildren(SmoothScrollArea):
            area.verticalScrollBar().setSingleStep(60)
        seed = next((x for x in self._recent_songs if stream.is_sentinel(x.download_url)), None)
        cached = _load_discover()
        if cached:
            self._on_discover(cached)
        submit(_discover_job, args=(seed,), on_done=self._on_discover, on_error=self._on_discover_failed)
        register_locale_refresh(self, self._apply_locale)
        self._update_recent_empty()

    def _remember(self, song) -> None:
        key = song.key
        if self._recent_songs and self._recent_songs[0].key == key:
            return
        self._recent_songs = [s for s in self._recent_songs if s.key != key]
        self._recent_songs.insert(0, song)
        del self._recent_songs[_RECENT_LIMIT:]
        self.recent.set_songs(self._recent_songs)
        self.recent.set_playing(self._cur_key)
        self._update_recent_empty()
        self._recent_save.start()

    def _update_recent_empty(self) -> None:
        empty = not self._recent_songs
        self._recent_empty.set_state(FluentIcon.HISTORY, tr('music.no_recent_title'),
                                     tr('music.no_recent_hint'))
        self._recent_empty.setVisible(empty)
        self._recent_content.setVisible(not empty)

    def _clear_recent(self) -> None:
        self._recent_songs = []
        self.recent.set_songs([])
        self._update_recent_empty()
        _save_recent(self._recent_songs)

    def _add_current(self) -> None:
        song = self._player.current_song
        if song is not None:
            self._on_add_to_playlist(song)

    def _check_idle(self) -> None:
        if self._player.current_song is None and not self._player.is_playing:
            self.bar.hide()
            self._main.set_open(False, animate=False)
            self._on_song_changed(None)

    def _open_playing(self, tab: int = 0) -> None:
        if self._main.is_open and self.view.b_queue.isChecked() == bool(tab):
            self._main.set_open(False)
            return
        self.view.show_tab(tab)
        self._main.set_open(True)
        self._want_lyrics()


    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key_Escape:
            if self._main.is_open:
                self._main.set_open(False)
                return
            if self._cur_pl is not None:
                self._close_playlist()
                return
        super().keyPressEvent(e)

    def _render_empty(self) -> None:
        if self._empty_kind == 'none':
            self._empty.set_state(FluentIcon.SEARCH, tr('music.no_results_title'), tr('music.no_results_hint'))
        elif not self._discover_done:
            self._empty.set_loading(True)
        else:
            self._empty.set_state(FluentIcon.MUSIC, tr('music.search_empty_title'), tr('music.search_hint'))

    def _show_empty(self, kind: str) -> None:
        self._empty_kind = kind
        self._b_home.setVisible(kind != 'start')
        self._render_empty()
        home = kind == 'start' and self._discover.filled
        self._discover.setVisible(home)
        self._empty.setVisible(not home)
        self._res_stack.hide()

    def _hide_empty(self) -> None:
        self._b_home.show()
        self._empty.hide()
        self._discover.hide()
        self._res_stack.show()

    def _apply_locale(self, *_):
        self._b_new.setText(tr('music.new_playlist'))
        self._update_playlists_empty()
        self._update_recent_empty()
        self._search.setPlaceholderText(tr('music.search_placeholder'))
        self._pivot.setItemText('playlists', tr('music.playlists'))
        self._pivot.setItemText('recent', tr('music.recent'))
        self._render_empty()

    def _on_tab_shown(self, i: int) -> None:
        if i in self._shown_tabs:
            return
        self._shown_tabs.add(i)
        if i == 1:
            self.recent.set_songs(self._recent_songs)
            self.recent.set_playing(self._cur_key)
            self._update_recent_empty()
        elif i == 2:
            self._refresh_playlists()
        elif i == 3 and self._sls_saved:
            saved, self._sls_saved = self._sls_saved, None
            self._sls_connect(*saved, save=False)

    def _sync_toolbars(self, *_) -> None:
        tab = self._tabs.currentIndex()
        for w in (self._search, self._cluster):
            w.setVisible(tab != 3)
        self._sls_view.toolbar.setVisible(tab == 3 and sls.soulseek.state == 'online')

    def _build_soulseek(self) -> QWidget:
        self._sls_stack = QStackedWidget()
        self._sls_stack.addWidget(self._build_sls_login())
        self._sls_stack.addWidget(self._build_sls_main())
        self._sls_refresh()
        return self._sls_stack

    def _build_sls_login(self) -> QWidget:
        page = QWidget()
        form = QWidget(page)
        form.setFixedWidth(280)
        v = QVBoxLayout(form)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        logo = QLabel(form)
        logo.setPixmap(QPixmap(_SS_ICON).scaledToWidth(96, Qt.SmoothTransformation))
        logo.setAlignment(Qt.AlignCenter)
        self._sls_user = LineEdit(form)
        self._sls_user.setPlaceholderText(tr('music.sls_username'))
        self._sls_pass = PasswordLineEdit(form)
        self._sls_pass.setPlaceholderText(tr('music.sls_password'))
        for e in (self._sls_user, self._sls_pass):
            e.setFixedHeight(36)
            e.returnPressed.connect(self._sls_connect)
        self._sls_login = PrimaryPushButton(tr('music.sls_login'), form)
        self._sls_login.clicked.connect(lambda: self._sls_connect())
        self._sls_register = PushButton(tr('music.sls_register'), form)
        self._sls_register.setToolTip(tr('music.sls_register_tip'))
        self._sls_register.clicked.connect(lambda: self._sls_connect(new=True))
        self._sls_forgot = PushButton(tr('music.sls_forgot'), form)
        self._sls_forgot.clicked.connect(self._sls_recover)
        self._sls_status = CaptionLabel(form)
        self._sls_status.setAlignment(Qt.AlignCenter)
        self._sls_status.setWordWrap(True)
        self._sls_form = (self._sls_user, self._sls_pass, self._sls_login, self._sls_register, self._sls_forgot)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self._sls_register)
        row.addWidget(self._sls_forgot)
        for w in (logo, self._sls_user, self._sls_pass, self._sls_login):
            v.addWidget(w)
        v.addLayout(row)
        v.addWidget(self._sls_status)
        outer = QVBoxLayout(page)
        outer.addStretch(1)
        outer.addWidget(form, 0, Qt.AlignHCenter)
        outer.addStretch(1)
        return page

    def _build_sls_main(self) -> QWidget:
        self._sls_view = SoulseekView(lambda: self._dl_manager, self._toast)
        self._sls_view.logout.connect(self._sls_signout)
        return self._sls_view

    def _sls_recover(self) -> None:
        submit(credentials.load, args=('soulseek',), on_done=self._sls_show_saved,
               on_error=lambda _e: self._sls_show_saved(None))

    def _sls_show_saved(self, saved) -> None:
        if not saved:
            MessageBox(tr('music.sls_recover'),
                       tr('music.sls_no_saved'), self.window()).exec()
            return
        self._sls_user.setText(saved[0])
        self._sls_pass.setText(saved[1])
        box = MessageBox(tr('music.sls_recover'),
                         tr('music.sls_found_saved').format(u=saved[0]), self.window())
        if box.exec():
            _copy_text(saved[1])
            self._toast('success', 'Soulseek', tr('music.sls_copied'), 2000)

    def _sls_refresh(self) -> None:
        svc = sls.soulseek
        busy = svc.state == 'connecting'
        self._sls_stack.setCurrentIndex(int(svc.state == 'online'))
        self._sls_view.set_user(svc.username)
        if hasattr(self, '_tabs') and self._sls_view.toolbar.parent() is not None:
            self._sync_toolbars()
        self._sls_status.setText(tr('music.sls_connecting') if busy else svc.error)
        for x in self._sls_form:
            x.setEnabled(not busy)

    def _search_collection(self, kind: str, name: str) -> None:
        fn = {'Album': ytmusic.search_albums, 'Artist': ytmusic.search_artists, 'Playlist': ytmusic.search_playlists}[kind]
        self._loading.start()
        submit(fn, args=(name, 6), on_done=partial(self._pick_collection, kind),
               on_error=lambda e: (self._loading.stop(), self._toast('error', 'YouTube Music', str(e)[:120], 4000)))

    def _pick_collection(self, kind: str, hits: list) -> None:
        self._loading.stop()
        if not hits:
            return self._toast('info', 'YouTube Music', tr('music.sls_none'))
        if len(hits) == 1:
            return self._open_collection(kind, hits[0]['id'])
        m = RoundMenu(parent=self)
        for hit in hits:
            label = hit.get('title') or hit.get('name') or ''
            if hit.get('artist'):
                label += f" \u00b7 {hit['artist']}"
            m.addAction(Action(label, triggered=partial(self._open_collection, kind, hit['id'])))
        m.exec(self._search.mapToGlobal(QPoint(0, self._search.height())))

    def _go_home(self) -> None:
        self._cancel_ev.set()
        if self._token is not None:
            cancel(self._token)
            self._token = None
        self._sid += 1
        self._songs, self._keys = [], set()
        self.results.clear()
        self.grid_songs.clear()
        self._loading.stop()
        self._b_cancel.hide()
        self._search.clear()
        self._show_empty('start')

    def _open_collection(self, kind: str, cid: str) -> None:
        fn = {'Album': ytmusic.album_songs, 'Artist': ytmusic.artist_songs, 'Playlist': ytmusic.playlist_songs}[kind]
        self._loading.start()
        submit(fn, args=(cid,), on_done=self._on_collection,
               on_error=lambda e: (self._loading.stop(), self._toast('error', 'YouTube Music', str(e)[:120], 4000)))

    def _on_collection(self, songs: list) -> None:
        self._loading.stop()
        if not songs:
            return self._toast('info', 'YouTube Music', tr('music.sls_none'))
        self._sid += 1
        self._songs, self._keys = list(songs), {s.key for s in songs}
        self.results.set_songs(self._songs)
        self.grid_songs.set_songs(self._songs)
        self._pivot.setCurrentItem('songs')
        self._tabs.setCurrentIndex(0)
        self._hide_empty()
        submit(stream.warm, args=(self._songs[:3],))

    def _on_discover_failed(self, _err) -> None:
        self._discover_done = True
        if self._empty_kind == 'start' and not self._empty.isHidden():
            self._render_empty()

    def _on_discover(self, data: dict) -> None:
        self._discover_done = True
        sig = (tuple(s.key for s in data['radio'] + data['songs']), tuple(a['id'] for a in data['albums']),
               tuple(a['id'] for a in data['artists']))
        if sig == getattr(self, '_discover_sig', None):
            return
        self._discover_sig = sig
        self._discover.fill(data)
        if self._empty_kind == 'start' and not self._empty.isHidden():
            self._show_empty('start')

    def _sls_restore(self, saved) -> None:
        if saved:
            self._sls_user.setText(saved[0])
            if music_settings.sls_autologin:
                if 3 in self._shown_tabs:
                    self._sls_connect(*saved, save=False)
                else:
                    self._sls_saved = saved
            else:
                self._sls_pass.setText(saved[1])

    def _sls_connect(self, user=None, pwd=None, save: bool = True, new: bool = False) -> None:
        user = (user or self._sls_user.text()).strip()
        pwd = pwd if pwd is not None else self._sls_pass.text()
        if not user or not pwd:
            self._toast('warning', 'Soulseek', tr('music.sls_need_login'))
            return
        for x in self._sls_form:
            x.setEnabled(False)
        self._sls_status.setText(tr('music.sls_connecting'))
        submit(sls.soulseek.login, args=(user, pwd, _music_dir()),
               on_done=lambda _: self._sls_connected(user, pwd, save), on_error=partial(self._sls_failed, new))

    def _sls_connected(self, user: str, pwd: str, save: bool) -> None:
        self._sls_pass.clear()
        apply_music_settings(sls_autologin=True)
        if save:
            try:
                credentials.save('soulseek', user, pwd)
            except credentials.CredentialError as exc:
                self._toast('warning', 'Soulseek', f'{exc}. ' + tr('music.sls_not_saved'), 5000)
        self._sls_refresh()

    def _sls_failed(self, new: bool, err) -> None:
        taken = new and 'pass' in str(err).lower()
        self._toast('error', 'Soulseek', tr('music.sls_taken')
                    if taken else str(err)[:120], 4000)
        self._sls_refresh()

    def _sls_signout(self) -> None:
        self._sls_view.reset()
        apply_music_settings(sls_autologin=False)
        submit(sls.soulseek.logout, on_done=self._sls_signed_out)

    def _sls_signed_out(self, _=None) -> None:
        self._sls_refresh()
        self._sls_status.setText('')
        submit(credentials.load, args=('soulseek',), on_done=self._sls_restore)

    def _toast(self, kind: str, title: str, content: str = '', ms: int = 3000) -> None:
        getattr(InfoBar, kind)(title=title, content=content, orient=Qt.Horizontal, isClosable=True,
                               position=InfoBarPosition.TOP_RIGHT, duration=ms, parent=self.window())

    def set_download_manager(self, manager) -> None:
        self._dl_manager = manager

    def shutdown(self) -> None:
        self._cancel_ev.set()
        self._sls_view.shutdown()
        stream.shutdown()
        if sls.soulseek.state != 'offline':
            threading.Thread(target=sls.soulseek.logout, daemon=True).start()
        close_http_client()
        if self._token is not None:
            cancel(self._token)
            self._token = None
        try:
            self._player.stop()
        except RuntimeError:
            pass
        images.release(self)


    def _on_search(self) -> None:
        q = _clean_query(self._search.text())
        if not q:
            return
        kind, _, rest = q.partition(':')
        if kind.strip().lower() in ('album', 'artist', 'playlist') and rest.strip():
            return self._search_collection(kind.strip().title(), rest.strip())
        if self._token is not None:
            cancel(self._token)
        self._cancel_ev.set()
        self._cancel_ev = ev = threading.Event()
        self._sid = sid = self._sid + 1
        self._songs, self._keys = [], set()
        self.results.clear()
        self.grid_songs.clear()
        self._pivot.setCurrentItem('songs')
        self._tabs.setCurrentIndex(0)
        self._loading.start()
        self._b_cancel.show()
        self._hide_empty()
        self._token = submit(music_service.search_streaming, args=(q,),
                             kwargs={'on_source_done': wrap_callback(partial(self._on_batch, sid)),
                                     'sources': music_settings.preferred_sources, 'use_cache': True,
                                     'is_cancelled': ev.is_set},
                             on_done=partial(self._on_done, sid), on_error=partial(self._on_error, sid))

    def _on_batch(self, sid: int, songs) -> None:
        if sid != self._sid:
            return
        new = [s for s in songs if s.key not in self._keys]
        self._keys.update(s.key for s in new)
        for s in new:
            try:
                if isinstance(s.raw, dict) and s.raw:
                    s.raw = {k: v for k, v in s.raw.items() if k in _RAW_KEEP}
            except Exception:
                pass
        self._songs.extend(new)
        (self.grid_songs if self._grid_mode else self.results).add_songs(new)

    def _toggle_view(self) -> None:
        self._grid_mode = not self._grid_mode
        view = self.grid_songs if self._grid_mode else self.results
        if view.count() != len(self._songs):
            view.set_songs(self._songs)
        view.set_playing(self._cur_key)
        self._res_stack.setCurrentIndex(1 if self._grid_mode else 0)
        self._b_view.setIcon(FluentIcon.MENU if self._grid_mode else getattr(FluentIcon, 'APPLICATION', FluentIcon.MENU))
        self._b_view.setToolTip(tr('music.list_view') if self._grid_mode else tr('music.grid_view'))

    def _end_search(self) -> None:
        self._token = None
        self._loading.stop()
        self._b_cancel.hide()

    def _on_done(self, sid: int, _songs) -> None:
        if sid != self._sid:
            return
        self._end_search()
        if not self._songs:
            self._show_empty('none')
        else:
            submit(stream.warm, args=(self._songs[:3],))

    def _on_error(self, sid: int, error: str) -> None:
        if sid != self._sid:
            return
        self._end_search()
        self._toast('error', tr('music.search_failed_title'), str(error)[:120], 4000)

    def _on_cancel(self) -> None:
        self._cancel_ev.set()
        if self._token is not None:
            cancel(self._token)
        self._end_search()

    def _on_filters(self) -> None:
        dlg = FilterDialog(music_service.available_sources(), music_settings.preferred_sources,
                           music_settings.quality_filters, self.window())
        if not dlg.exec():
            return
        src, qual = dlg.selected_sources(), dlg.selected_quality()
        if not src or not qual:
            self._toast('warning', tr('music.filters_not_applied_title'), tr('music.filters_not_applied_content'))
            return
        apply_music_settings(preferred_sources=src, quality_filters=qual)
        if self._search.text().strip():
            self._on_search()


    def _on_playback_error(self, message: str) -> None:
        song = self._player.current_song
        if song is None or not _playable(song):
            self._toast('error', tr('music.playback_error_title'), message[:120], 4000)
            return
        now, position = time.monotonic(), self._player.resume_position
        count, at, last = self._refresh_tried.get(song.key, (0, 0.0, 0))
        if now - at > 60 or position > last + 10000:
            count = 0
        if count >= 3:
            self._playback_failed(song, message)
            return
        self._refresh_tried[song.key] = (count + 1, now, position)
        if count:
            self._toast('info', tr('music.refreshing_link'),
                        tr('music.refreshing_link_content'), 2500)
        submit(_refresh_url, args=(song,),
               on_done=lambda url, s=song, p=position: self._retry_play(s, url, p),
               on_error=lambda err, s=song: self._playback_failed(s, err))

    def _retry_play(self, song, url: str | None, position: int = 0) -> None:
        if self._player.current_song is not song:
            return
        if not url:
            self._playback_failed(song, '')
            return
        self._player.play_song(song, url, queue=self._queue, start_ms=position)

    def _playback_failed(self, song, error: str) -> None:
        if self._player.current_song is not song:
            return
        self._toast('error', tr('music.playback_error_title'),
                    str(error or tr('music.playback_error_content'))[:120], 4000)

    def _play(self, song, queue: list, start_ms: int = 0) -> None:
        if not _playable(song):
            self._toast('warning', tr('music.no_preview_title'), tr('music.no_preview_content'))
            return
        same = queue is self._queue_src and len(queue) == self._queue_len
        if same:
            q = self._queue
        else:
            q = [s for s in queue if _playable(s)]
            self._queue, self._queue_src, self._queue_len = q, queue, len(queue)
            self.view.queue.set_songs(q)
        self._player.play_song(song, song.download_url, queue=q,
                               urls=None if same else {s.key: s.download_url for s in q}, start_ms=start_ms)

    def resume_song(self, payload: dict, position_ms: int = 0) -> None:
        try:
            song = Song.from_dict(dict(payload or {}))
        except Exception:
            logger.warning('Could not restore a continue track', exc_info=True)
            return
        current = self._player.current_song
        if current is not None and current.key == song.key:
            self._player.seek(position_ms)
            self._player.resume()
            return
        self._play(song, [song], start_ms=position_ms)

    def _on_continue_tick(self, position_ms: int) -> None:
        song = self._player.current_song
        if song is None:
            return
        now = time.monotonic()
        if song.key == self._continue_key:
            if now - self._continue_at < 5.0:
                return
            payload = self._continue_payload
        else:
            payload = self._continue_payload = song.to_dict()
        self._continue_key, self._continue_at = song.key, now
        duration = self._player.duration
        if duration <= 0:
            duration = int(getattr(song, 'duration_s', 0) or 0) * 1000
        try:
            continue_store().record(
                'music', song.key, getattr(song, 'song_name', '') or song.key,
                subtitle=getattr(song, 'singers', '') or '', poster=getattr(song, 'cover_url', '') or '',
                position_ms=position_ms, duration_ms=duration, payload=payload)
        except Exception:
            logger.debug('Could not record continue progress', exc_info=True)

    def _on_play_song(self, src: str, song) -> None:
        self._play(song, {'results': self._songs, 'pl': self.pl_songs.songs(), 'queue': self._queue,
                          'recent': self._recent_songs}[src])

    def _on_song_changed(self, song) -> None:
        key = song.key if song else None
        self._cur_key = key
        if song is not None:
            self._remember(song)
        for lst in (self.results, self.grid_songs, self.pl_songs, self.view.queue, self.recent):
            lst.playing_key = key
            if lst.isVisible():
                lst.viewport().update()
        self.bar.set_song(song)
        self.bar.setVisible(song is not None)
        self._lrc_shown = None
        self.view.lyrics.clear()
        if song is None:
            return
        self._extract_colors()
        self._want_lyrics()

    def _want_lyrics(self) -> None:
        song = self._player.current_song
        if song is None or not self._main.is_open or self._lrc_shown == song.key:
            return
        if song.key in self._lrc:
            self._apply_lrc(song.key, self._lrc[song.key])
        elif song.key not in self._lrc_pending:
            self._lrc_pending.add(song.key)
            self.view.lyrics.clear(tr('music.searching_lyrics'))
            QThreadPool.globalInstance().start(_LrcTask(song, self._lrc_signals))

    def _extract_colors(self) -> None:
        song = self._player.current_song
        if song is not None and song.cover_url:
            images.dominant(song.cover_url, partial(self._on_colors, song.key), count=5, owner=self)

    def _on_colors(self, key, colors) -> None:
        if key == self._cur_key and colors:
            self.bar.set_color(_vivid(colors))
            self.view.set_colors(colors)

    def _on_lrc(self, key: str, text: str) -> None:
        self._lrc_pending.discard(key)
        cur = self._player.current_song
        if not _parse_lrc(text) and cur is not None and cur.key == key:
            fb = getattr(cur, 'lyric', None)
            if fb and _parse_lrc(fb):
                text = fb
        self._lrc[key] = text
        if len(self._lrc) > 50:
            self._lrc.pop(next(iter(self._lrc)))
        self._want_lyrics()

    def _apply_lrc(self, key: str, text: str) -> None:
        self._lrc_shown = key
        self.view.lyrics.set_lines(_parse_lrc(text))
        self.view.lyrics.set_position(self._player.position)

    def _on_position(self, ms: int) -> None:
        if self._main.is_open and self.view.stack.currentIndex() == 0:
            self.view.lyrics.set_position(ms)


    def _refresh_playlists(self) -> None:
        pls = self._store.all_playlists()
        self.grid.set_playlists(pls)
        self._update_playlists_empty()
        if self._cur_pl:
            pl = self._store.get(self._cur_pl)
            if pl is None:
                self._close_playlist()
            else:
                self._fill_detail(pl)

    def _update_playlists_empty(self) -> None:
        empty = not self._store.all_playlists()
        self._pl_empty.set_state(FluentIcon.ALBUM, tr('music.no_playlists_title'),
                                 tr('music.no_playlists'))
        self._pl_empty.setVisible(empty)
        self.grid.setVisible(not empty)

    def _fill_detail(self, pl) -> None:
        self._pl_name.setText(pl.name)
        self._pl_count.setText(_n_songs(len(pl.songs)))
        self._pl_cover.set_url(next((s.cover_url for s in pl.songs if s.cover_url), None))
        self.pl_songs.set_songs(pl.songs)
        self.pl_songs.set_playing(self._cur_key)

    def _pl_songs_now(self) -> list:
        pl = self._store.get(self._cur_pl) if self._cur_pl else None
        return pl.songs if pl else []

    def _open_playlist(self, pid: str) -> None:
        pl = self._store.get(pid)
        if pl is not None:
            self._cur_pl = pid
            self._fill_detail(pl)
            self._pl_stack.setCurrentIndex(1)

    def _close_playlist(self) -> None:
        self._cur_pl = None
        self._pl_stack.setCurrentIndex(0)

    def _play_playlist(self, pid, shuffle: bool = False) -> None:
        pl = self._store.get(pid) if pid else None
        if pl is None or not pl.songs:
            return
        songs = [s for s in pl.songs if _playable(s)]
        if not songs:
            self._toast('warning', tr('music.no_preview_title'), tr('music.no_preview_in_playlist_content'))
            return
        if shuffle:
            random.shuffle(songs)
        self._play(songs[0], songs)

    def _new_playlist(self) -> None:
        dlg = NameDialog(tr('music.new_playlist'), '', self.window())
        if dlg.exec() and dlg.text():
            pl = self._store.create(dlg.text())
            self._toast('success', tr('music.saved_title'), pl.name, 2000)

    def _rename_playlist(self, pid) -> None:
        pl = self._store.get(pid) if pid else None
        if pl is None:
            return
        dlg = NameDialog(tr('music.rename_playlist'), pl.name, self.window())
        if dlg.exec() and dlg.text() and dlg.text() != pl.name:
            self._store.rename(pid, dlg.text())

    def _delete_playlist(self, pid) -> None:
        pl = self._store.get(pid) if pid else None
        if pl is not None and MessageBox(tr('music.delete_playlist'),
                                         tr('music.delete_playlist_confirm').format(name=pl.name),
                                         self.window()).exec():
            self._store.delete(pid)

    def _on_add_to_playlist(self, song) -> None:
        if not self._store.all_playlists():
            dlg = NameDialog(tr('music.new_playlist'), '', self.window())
            if not (dlg.exec() and dlg.text()):
                return
            pid = self._store.create(dlg.text()).id
        else:
            dlg = SaveToPlaylistDialog(self._store, self.window())
            if not dlg.exec():
                return
            pid = dlg.selected_playlist_id()
            if not pid:
                self._toast('warning', tr('music.no_playlist_selected_title'), tr('music.no_playlist_selected_content'))
                return
        target = self._store.get(pid)
        if target is None:
            return
        name = target.name
        if self._store.add_song(pid, song):
            self._toast('success', tr('music.saved_title'), tr('music.added_to_playlist', name=name), 2500)
        else:
            self._toast('info', tr('music.already_saved_title'), tr('music.already_in_playlist', name=name), 2500)


    def _on_download(self, song, fallback: bool = True) -> None:
        if not _playable(song):
            self._toast('warning', tr('music.no_download_title'), tr('music.no_download_content'))
            return
        dest = _music_dir()
        iid = None
        if self._dl_manager is not None:
            iid = self._dl_manager.add_external(game_name=song.song_name or tr('download.unknown'),
                                                console=song.singers or '', source='Music', category='music')
            self._dl_speed[iid] = (time.monotonic(), 0)
        key = _match_key(song)
        alts = [s for s in self._songs if s is not song and _playable(s) and _match_key(s) == key] if fallback else []
        task = _DownloadTask([song] + alts, dest)
        task.signals.progress.connect(lambda d, t, i=iid: self._dl_progress(i, d, t))
        task.signals.finished.connect(lambda ok, path, err, i=iid: self._dl_done(i, ok, path, err))
        if iid is not None and self._dl_manager is not None:
            self._dl_manager.register_external_cancel(iid, task.cancel)
        QThreadPool.globalInstance().start(task)

    def _download_all(self, songs: list) -> None:
        ok = [s for s in songs if _playable(s)]
        if not ok:
            self._toast('warning', tr('music.no_downloads_title'), tr('music.no_downloads_content'))
        for s in ok:
            self._on_download(s)

    def _dl_progress(self, iid, done: int, total: int) -> None:
        if iid is None or self._dl_manager is None:
            return
        kw = {'downloaded_bytes': done, 'total_bytes': total}
        prev, now = self._dl_speed.get(iid), time.monotonic()
        if prev and now - prev[0] >= 0.2:
            kw['speed_down_kbps'] = max(0.0, (done - prev[1]) / (now - prev[0]) / 1024)
            self._dl_speed[iid] = (now, done)
        self._dl_manager.update_external(iid, **kw)

    def _dl_done(self, iid, ok: bool, path: str, err: str) -> None:
        self._dl_speed.pop(iid, None)
        managed = iid is not None and self._dl_manager is not None
        if ok:
            if managed:
                self._dl_manager.complete_external(iid, path)
            return
        if err == 'Cancelled':
            return
        if managed:
            self._dl_manager.fail_external(iid, err or tr('music.download_failed_generic'))
        self._toast('error', tr('music.download_error_title'), (err or tr('music.status_failed'))[:120], 4000)
