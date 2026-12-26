from __future__ import annotations
from PySide6.QtGui import QCursor
from qfluentwidgets import Action, CaptionLabel, FluentIconBase, CheckBox, FluentIcon, IconWidget, ComboBox, IndeterminateProgressBar, IndeterminateProgressRing, TreeWidget, InfoBar, InfoBarIcon, InfoBarPosition, LineEdit, ListWidget, MessageBox, MessageBoxBase, PasswordLineEdit, Pivot, PrimaryPushButton, PushButton, RoundMenu, SearchLineEdit, StrongBodyLabel, ToolButton, TransparentPushButton, SmoothScrollArea, SubtitleLabel, Theme, TransparentToolButton, isDarkTheme, themeColor
from src.core.worker import CPU, DL, Priority, cancel, spawn, submit, wrap_callback
from src.core.theme import LAYOUT, animations_enabled, fade_in, register_theme_refresh
from src.gui.design import (
    cap_luma as _cap_luma, dim as _dim, fg as _fg, ink_tint as _ink, live_tip as _live_tip,
    luma as _luma, mix as _mix, pal as _pal, toast, LazyTab, after_paint as _after_paint,
)
from src.core.music.backdrop import create_backdrop
from ..stuff.grid import PosterGrid, Wave, _matches as _tm_contains, _peek
from PySide6.QtWidgets import QAbstractScrollArea, QBoxLayout, QGridLayout, QGraphicsOpacityEffect, QLayout, QAbstractItemView, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QProxyStyle, QTreeWidgetItem, QScrollArea, QSizePolicy, QSlider, QStackedWidget, QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QFontDatabase, QFontMetrics, QFontMetricsF, QImage, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRegion, QShortcut
from PySide6.QtCore import QByteArray, QEasingCurve, QEvent, QObject, QPoint, QPointF, QRect, QRectF, QRunnable, QSize, Qt, QUrl, QThreadPool, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QCursor, QStaticText
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QToolTip
from shiboken6 import isValid as _alive
from src.core.models import MusicItem as Song
from ..stuff.image_view import TiltMixin, open_image
from src.core.config import continue_store, paths as _paths, settings as app_settings
from bisect import bisect_right
from src.core import credentials, system
from src.core.artwork import images
import sys
import json
import math
try:
    import numpy as _np
except ImportError:
    _np = None
from concurrent.futures import ThreadPoolExecutor
from src.core.music import metadata, soulseek as sls, playlist_import as pli, stream, ytmusic
import os
from functools import partial
import random
from src.core.translations import register_locale_refresh, tr
import shutil
from contextlib import suppress
import threading
import time
import uuid
import weakref
from src.core.music.library import _DownloadTask, _LOCAL_FILTER, _SUB_BAD, _artist_hits, _disc_flags, _discover_job, _load_discover, _load_taste, _load_wishes, _local_load, _local_save, _local_scan, _local_song, _local_sort, _match_key, _music_dir, _n_songs, _refresh_url, _save_taste, _save_wishes, _artist_hit, _artist_rank, _curious_artists, _taste_artists, _taste_note, _tools_job
from src.core.music.lyrics import _LrcSignals, _LrcTask, _RECENT_LIMIT, _load_recent, _local_lrc, _parse_lrc, _plain_lrc, _prefer_online, _save_recent
from src.core.music.player import MusicPreviewPlayer, PlaylistStore, QUALITY_TIERS, SLOW_OR_GATED_SOURCES, _BAR_H, _CARD_W, _COVER, _DCARD, _DGAP, _RAW_KEEP, _ROW_COVER, _ROW_H, _artist_all, _clean_query, _first_artist, _format_ms, _format_source, _playable, _reduced_motion, apply_music_settings, apply_settings, close_http_client, logger, music_service, music_settings, save_settings, settings


_SVG = {'Play': '<svg xmlns="http://www.w3.org/2000/svg" height="23" width="23" viewBox="0 0 23 23"><g><path transform="rotate(0,11.5,11.5) translate(-1,-0.5) scale(0.04791,0.04791) " fill="#FFFFFF" d="M160,93.5L160,418.5 392.25,256 160,93.5z M128,32L448,256 128,480 128,32z" /></g></svg>', 'Pause': '<svg xmlns="http://www.w3.org/2000/svg" height="19" width="19" viewBox="0 0 19 19"><g><path transform="rotate(0,9.5,9.5) translate(-2,-1) scale(0.04241,0.04241) " fill="#FFFFFF" d="M320,64L352,64 352,448 320,448 320,64z M160,64L192,64 192,448 160,448 160,64z" /></g></svg>', 'Next': '<svg xmlns="http://www.w3.org/2000/svg" height="20" width="20" viewBox="0 0 20 20"><g><path transform="rotate(0,10,10) translate(-1.5,-1.5) scale(0.04464,0.04464) " fill="#FFFFFF" d="M96,125.75L96,386.25 280.5,256 96,125.75z M416,64L448,64 448,448 416,448 416,64z M64,64L336,256 64,448 64,64z" /></g></svg>', 'Previous': '<svg xmlns="http://www.w3.org/2000/svg" height="20" width="20" viewBox="0 0 20 20"><g><path transform="rotate(0,10,10) translate(-1.5,-1.5) scale(0.04464,0.04464) " fill="#FFFFFF" d="M416,125.75L231.5,256 416,386.25 416,125.75z M448,64L448,448 176,256 448,64z M64,64L96,64 96,448 64,448 64,64z" /></g></svg>', 'Shuffle': '<svg xmlns="http://www.w3.org/2000/svg" height="26" width="26" viewBox="0 0 26 26"><g><path transform="rotate(0,13,13) translate(0,0) scale(0.05171,0.05171) " fill="#FFFFFF" d="M268.25,278.75L277.375,286.79687 286.75,294.4375 296.375,301.67187 306.25,308.5 316.36718,314.89062 326.71875,320.8125 337.30468,326.26562 348.125,331.25 359.15625,335.73437 370.375,339.6875 381.78125,343.10937 393.375,346 405.13281,348.34375 417.03125,350.125 429.07031,351.34375 441.25,352 404.75,315.25 427.25,292.75 502.75,368 427.25,443.25 404.75,420.75 441.5,384 427.82028,383.3125 414.28121,382 400.88281,380.0625 387.625,377.5 374.55468,374.33593 361.71875,370.59375 349.11718,366.27343 336.75,361.375 324.61718,355.91406 312.71875,349.90625 301.05468,343.35156 289.625,336.25 278.46093,328.64062 267.59375,320.5625 257.02343,312.01562 246.75,303 257.375,290.875 268.25,278.75z M-2.84217E-14,128L14.21484,128.33398 28.23437,129.33593 42.05859,131.00585 55.6875,133.34375 69.12109,136.34960 82.35937,140.02343 95.40234,144.36523 108.25,149.375 120.85937,154.98242 133.1875,161.11718 145.23437,167.77929 157,174.96875 168.48437,182.68554 179.6875,190.92968 190.60937,199.70117 201.25,209 190.625,221.125 179.75,233.25 170.35156,224.96095 160.65625,217.09376 150.66406,209.64843 140.375,202.625 129.82031,196.07032 119.03125,190.03126 108.00781,184.50781 96.75,179.5 85.28125,175.03126 73.625,171.12501 61.78125,167.78125 49.75000,165 37.54687,162.81251 25.1875,161.25 12.67187,160.3125 -2.84217E-14,160 -2.84217E-14,128z M427.25,68.75L502.75,144 427.25,219.25 404.75,196.75 441.25,160 425.58593,160.92970 410.34371,162.71875 395.52340,165.36718 381.125,168.875 367.125,173.1875 353.5,178.25 340.25,184.0625 327.375,190.625 314.85156,197.89843 302.65625,205.84375 290.78906,214.46095 279.25,223.75 268.03125,233.625 257.125,244 246.53123,254.875 236.25,266.25 219.25,285.25 210.49998,294.375 201.25,303.25 190.60937,312.54687 179.6875,321.3125 168.48437,329.54687 157,337.25 145.23437,344.42187 133.1875,351.0625 120.85937,357.17187 108.25,362.75 95.40234,367.73046 82.35937,372.04687 69.12109,375.69921 55.6875,378.6875 42.05859,381.01171 28.23437,382.67187 14.21484,383.66796 -2.84217E-14,384 -2.84217E-14,352 16.16406,351.52343 31.90625,350.09375 47.22656,347.71093 62.12500,344.375 76.61718,340.17187 90.71875,335.1875 104.42968,329.42187 117.75,322.875 130.69531,315.57812 143.28125,307.5625 155.50781,298.82812 167.375,289.375 178.91406,279.28906 190.15625,268.65625 201.10156,257.47656 211.75,245.75 229.375,226 238.53125,216.625 248.25,207.5 258.50781,198.71875 269.03125,190.375 279.82031,182.46876 290.875,175 302.1875,168.01562 313.75,161.5625 325.5625,155.64062 337.625,150.25 349.92187,145.41407 362.4375,141.15625 375.17187,137.47656 388.125,134.375 401.25781,131.86718 414.53125,129.96875 427.94531,128.67968 441.5,128 404.75,91.25 427.25,68.75z" /></g></svg>', 'RepeatAll': '<svg xmlns="http://www.w3.org/2000/svg" height="26" width="26" viewBox="0 0 26 26"><g><path transform="rotate(0,13,13) translate(0,0.01904) scale(0.05078,0.05078) " fill="#FFFFFF" d="M446.75,112.5L454.28906,119.42968 461.40625,126.71875 468.10156,134.36718 474.375,142.375 480.20312,150.68751 485.5625,159.25 490.45312,168.0625 494.875,177.125 498.8125,186.41406 502.25,195.90625 505.1875,205.60157 507.625,215.5 509.53906,225.53125 510.90625,235.625 511.72656,245.78125 512,256 511.57031,269.125 510.28125,282 508.13281,294.625 505.125,307 501.33593,319.05468 496.84375,330.71875 491.64843,341.99218 485.75,352.875 479.18746,363.32031 471.99996,373.28125 464.18746,382.75781 455.75,391.75 446.75781,400.1875 437.28125,408 427.32031,415.1875 416.875,421.75 405.99218,427.64843 394.71875,432.84375 383.05468,437.33593 371,441.125 358.625,444.13281 346,446.28125 333.125,447.57031 320,448 158.5,448 199.25,488.75 176.75,511.25 97.5,432 176.75,352.75 199.25,375.25 158.5,416 320,416 330.90625,415.64062 341.625,414.5625 352.15625,412.76562 362.5,410.25 372.57812,407.08593 382.3125,403.34375 391.70312,399.02343 400.75,394.125 409.42968,388.67187 417.71871,382.6875 425.61715,376.17187 433.125,369.125 440.17184,361.61718 446.68746,353.71875 452.67187,345.42968 458.125,336.75 463.02343,327.70312 467.34375,318.3125 471.08593,308.57812 474.25,298.5 476.76562,288.15625 478.56246,277.625 479.64059,266.90625 480,256 479.76559,247.28906 479.06246,238.65625 477.89059,230.10156 476.25,221.625 474.16403,213.27343 471.65621,205.09375 468.72653,197.08593 465.375,189.25 461.60934,181.60157 457.43746,174.15625 452.85934,166.91406 447.875,159.875 436.78125,146.65625 424.25,134.75 446.75,112.5z M335.25,0.75L414.5,80 335.25,159.25 312.75,136.75 353.5,96 192,96 181.09375,96.35937 170.375,97.43750 159.84375,99.23438 149.5,101.75 139.42187,104.91407 129.6875,108.65625 120.29687,112.97657 111.25,117.875 102.57031,123.32813 94.28125,129.3125 86.38281,135.82812 78.875,142.875 71.82812,150.38281 65.3125,158.28125 59.32812,166.57032 53.875,175.25 48.97656,184.29687 44.65625,193.6875 40.91406,203.42187 37.75,213.5 35.23437,223.84376 33.4375,234.37501 32.35937,245.09375 32,256 32.24218,264.60156 32.96875,273.15625 34.17968,281.66406 35.875,290.125 38.01562,298.48437 40.5625,306.6875 43.51562,314.73437 46.875,322.625 50.64062,330.32031 54.81249,337.78125 59.39062,345.00781 64.375,352 75.46875,365.125 88,377 65.25,399.75 57.71875,392.71093 50.625,385.34375 43.96875,377.64843 37.75,369.625 31.96875,361.3125 26.625,352.75 21.71875,343.9375 17.25,334.875 13.25781,325.59375 9.78125,316.125 6.82031,306.46875 4.375,296.625 2.46093,286.63281 1.09375,276.53125 0.27343,266.32031 0,256 0.42968,242.875 1.71875,230 3.86718,217.375 6.875,205 10.66406,192.94532 15.15625,181.28125 20.35156,170.00781 26.25,159.125 32.8125,148.67968 40,138.71875 47.8125,129.24220 56.25,120.25 65.24218,111.81250 74.71875,104.00000 84.67968,96.81250 95.125,90.25 106.00781,84.35157 117.28125,79.15627 128.94531,74.66408 141,70.875 153.375,67.86719 166,65.71875 178.875,64.42968 192,64 353.5,64 312.75,23.25 335.25,0.75z" /></g></svg>', 'Volume0': '<svg xmlns="http://www.w3.org/2000/svg" height="26" width="26" viewBox="0 0 26 26"><g><path transform="rotate(0,13,13) translate(0,0) scale(0.05078,0.05078) " fill="#FFFFFF" d="M160,118.75L86.75,192 32,192 32,320 86.75,320 160,393.25 160,118.75z M169.25,64L192,64 192,448 169.5,448 73.25,352 0,352 0,160 73.25,160 169.25,64z" /></g></svg>', 'Volume1': '<svg xmlns="http://www.w3.org/2000/svg" height="26" width="26" viewBox="0 0 26 26"><g><path transform="rotate(0,13,13) translate(0,0) scale(0.05078,0.05078) " fill="#FFFFFF" d="M282.5,165.5L291.08593,174.93751 298.59375,185 305.02343,195.6875 310.375,207 314.58593,218.78125 317.59375,230.875 319.39843,243.28125 320,256 319.39843,268.71875 317.59375,281.125 314.58593,293.21875 310.375,305 305.02343,316.3125 298.59375,327 291.08593,337.0625 282.5,346.5 260,324 266.35937,316.99218 271.9375,309.46875 276.73437,301.42968 280.75,292.875 283.92187,283.96093 286.1875,274.84375 287.54687,265.52343 288,256 287.54687,246.47657 286.1875,237.15625 283.92187,228.03906 280.75,219.125 276.73437,210.57031 271.9375,202.53125 266.35937,195.00781 260,188 282.5,165.5z M160,118.75L86.75,192 32,192 32,320 86.75,320 160,393.25 160,118.75z M169.25,64L192,64 192,448 169.5,448 73.25,352 0,352 0,160 73.25,160 169.25,64z" /></g></svg>', 'Volume2': '<svg xmlns="http://www.w3.org/2000/svg" height="26" width="26" viewBox="0 0 26 26"><g><path transform="rotate(0,13,13) translate(0,0) scale(0.05078,0.05078) " fill="#FFFFFF" d="M282.5,165.5L291.08593,174.93751 298.59375,185 305.02343,195.6875 310.375,207 314.58593,218.78125 317.59375,230.875 319.39843,243.28125 320,256 319.39843,268.71875 317.59375,281.125 314.58593,293.21875 310.375,305 305.02343,316.3125 298.59375,327 291.08593,337.0625 282.5,346.5 260,324 266.35937,316.99218 271.9375,309.46875 276.73437,301.42968 280.75,292.875 283.92187,283.96093 286.1875,274.84375 287.54687,265.52343 288,256 287.54687,246.47657 286.1875,237.15625 283.92187,228.03906 280.75,219.125 276.73437,210.57031 271.9375,202.53125 266.35937,195.00781 260,188 282.5,165.5z M160,118.75L86.75,192 32,192 32,320 86.75,320 160,393.25 160,118.75z M350.5,97.5L358.14843,105.63671 365.34375,114.04688 372.08593,122.73047 378.375,131.6875 384.21093,140.91796 389.59375,150.42187 394.52343,160.19921 399,170.25 402.98437,180.50390 406.4375,190.89064 409.35937,201.41017 411.75,212.0625 413.60937,222.84765 414.9375,233.76562 415.73437,244.81640 416,256 415.73437,267.18359 414.9375,278.23437 413.60937,289.15234 411.75,299.9375 409.35937,310.58984 406.4375,321.10937 402.98437,331.49609 399,341.75 394.52343,351.80078 389.59375,361.57812 384.21093,371.08203 378.375,380.3125 372.08593,389.26953 365.34375,397.95312 358.14843,406.36328 350.5,414.5 327.75,391.75 334.36328,384.81640 340.57812,377.64062 346.39453,370.22265 351.8125,362.5625 356.83203,354.66015 361.45312,346.51562 365.67578,338.12890 369.5,329.5 372.89843,320.69531 375.84375,311.78125 378.33593,302.75781 380.375,293.625 381.96093,284.38281 383.09375,275.03125 383.77343,265.57031 384,256 383.77343,246.42968 383.09375,236.96875 381.96093,227.61718 380.375,218.375 378.33593,209.24218 375.84375,200.21875 372.89843,191.30468 369.5,182.5 365.67578,173.87109 361.45312,165.48439 356.83203,157.33985 351.8125,149.43751 346.39453,141.77735 340.57812,134.35939 334.36328,127.18360 327.75,120.25 350.5,97.5z M169.25,64L192,64 192,448 169.5,448 73.25,352 0,352 0,160 73.25,160 169.25,64z" /></g></svg>', 'Volume3': '<svg xmlns="http://www.w3.org/2000/svg" height="26" width="26" viewBox="0 0 26 26"><g><path transform="rotate(0,13,13) translate(0,0) scale(0.05078,0.05078) " fill="#FFFFFF" d="M282.5,165.5L291.08593,174.93751 298.59375,185 305.02343,195.6875 310.375,207 314.58593,218.78125 317.59375,230.875 319.39843,243.28125 320,256 319.39843,268.71875 317.59375,281.125 314.58593,293.21875 310.375,305 305.02343,316.3125 298.59375,327 291.08593,337.0625 282.5,346.5 260,324 266.35937,316.99218 271.9375,309.46875 276.73437,301.42968 280.75,292.875 283.92187,283.96093 286.1875,274.84375 287.54687,265.52343 288,256 287.54687,246.47657 286.1875,237.15625 283.92187,228.03906 280.75,219.125 276.73437,210.57031 271.9375,202.53125 266.35937,195.00781 260,188 282.5,165.5z M160,118.75L86.75,192 32,192 32,320 86.75,320 160,393.25 160,118.75z M350.5,97.5L358.14843,105.63671 365.34375,114.04688 372.08593,122.73047 378.375,131.6875 384.21093,140.91796 389.59375,150.42187 394.52343,160.19921 399,170.25 402.98437,180.50390 406.4375,190.89064 409.35937,201.41017 411.75,212.0625 413.60937,222.84765 414.9375,233.76562 415.73437,244.81640 416,256 415.73437,267.18359 414.9375,278.23437 413.60937,289.15234 411.75,299.9375 409.35937,310.58984 406.4375,321.10937 402.98437,331.49609 399,341.75 394.52343,351.80078 389.59375,361.57812 384.21093,371.08203 378.375,380.3125 372.08593,389.26953 365.34375,397.95312 358.14843,406.36328 350.5,414.5 327.75,391.75 334.36328,384.81640 340.57812,377.64062 346.39453,370.22265 351.8125,362.5625 356.83203,354.66015 361.45312,346.51562 365.67578,338.12890 369.5,329.5 372.89843,320.69531 375.84375,311.78125 378.33593,302.75781 380.375,293.625 381.96093,284.38281 383.09375,275.03125 383.77343,265.57031 384,256 383.77343,246.42968 383.09375,236.96875 381.96093,227.61718 380.375,218.375 378.33593,209.24218 375.84375,200.21875 372.89843,191.30468 369.5,182.5 365.67578,173.87109 361.45312,165.48439 356.83203,157.33985 351.8125,149.43751 346.39453,141.77735 340.57812,134.35939 334.36328,127.18360 327.75,120.25 350.5,97.5z M169.25,64L192,64 192,448 169.5,448 73.25,352 0,352 0,160 73.25,160 169.25,64z M418.25,29.75L429.1875,41.23439 439.5,53.18752 449.1875,65.60939 458.25,78.5 466.64843,91.78126 474.34375,105.37503 481.33593,119.28127 487.625,133.5 493.21090,148.01564 498.09371,162.81251 502.27343,177.89062 505.75,193.25 508.48437,208.79689 510.4375,224.43751 511.60937,240.17187 512,256 511.60937,271.92968 510.4375,287.71875 508.48437,303.36718 505.75,318.875 502.27343,334.17968 498.09371,349.21875 493.21090,363.99218 487.625,378.5 481.33593,392.71875 474.34375,406.625 466.64843,420.21875 458.25,433.5 449.1875,446.39062 439.5,458.8125 429.1875,470.76562 418.25,482.25 395.5,459.5 405.34375,449.16406 414.625,438.40625 423.34375,427.22656 431.5,415.625 439.0625,403.67187 446,391.4375 452.3125,378.92187 458,366.125 463.04684,353.07031 467.43746,339.78125 471.17187,326.25781 474.25,312.5 476.65625,298.5625 478.375,284.5 479.40625,270.3125 479.75,256 479.40625,241.6875 478.375,227.5 476.65625,213.4375 474.25,199.5 471.17187,185.74218 467.43746,172.21875 463.04684,158.92968 458,145.875 452.3125,133.07812 446,120.5625 439.0625,108.32812 431.5,96.375 423.34375,84.77343 414.625,73.59375 405.34375,62.83593 395.5,52.5 418.25,29.75z" /></g></svg>', 'Volumex': '<svg xmlns="http://www.w3.org/2000/svg" height="26" width="26" viewBox="0 0 26 26"><g><path transform="rotate(0,11.5,11.5) translate(0.12193,0) scale(0.05133,0.05133) " fill="#ffffff" d="M283.25,164.75L352,233.25 420.75,164.75 443.25,187.25 374.75,256 443.25,324.75 420.75,347.25 352,278.75 283.25,347.25 260.75,324.75 329.25,256 260.75,187.25 283.25,164.75z M160,118.75L86.75,192 32,192 32,320 86.75,320 160,393.25 160,118.75z M169.25,63.99999L192,63.99999 192,448 169.25,448 73.25,352 2.84217E-14,352 2.84217E-14,160 73.25,160 169.25,63.99999z" /></g></svg>', 'Playlist': '<svg xmlns="http://www.w3.org/2000/svg" height="26" width="26" viewBox="0 0 26 26"><g><path transform="rotate(0,13,13) translate(0,-1) scale(0.05078,0.05078) " fill="#FFFFFF" d="M0,416L512,416 512,448 0,448 0,416z M0,320L512,320 512,352 0,352 0,320z M160,224L512,224 512,256 112,256 160,224z M26.5,147.25L26.5,236.75 89,192 26.5,147.25z M112,128L512,128 512,160 160,160 112,128z M0,96L134.5,192 0,288 0,96z" /></g></svg>', 'l_play': '<svg xmlns="http://www.w3.org/2000/svg" height="19" width="19" viewBox="0 0 19 19"><g><path transform="rotate(0,9.5,9.5) translate(-0.63333,0) scale(0.03958,0.03958) " fill="#FFFFFF" d="M160,93.5L160,418.5 392.25,256 160,93.5z M128,32L448,256 128,480 128,32z" /></g></svg>', 'l_add': '<svg xmlns="http://www.w3.org/2000/svg" height="19" width="19" viewBox="0 0 19 19"><g><path transform="rotate(0,9.5,9.5) translate(0,0) scale(0.03958,0.03958) " fill="#FFFFFF" d="M224,0L256,0 256,224 480,224 480,256 256,256 256,480 224,480 224,256 0,256 0,224 224,224 224,0z" /></g></svg>', 'l_dl': '<svg xmlns="http://www.w3.org/2000/svg" height="20" width="20" viewBox="0 0 20 20"><g><path transform="rotate(0,10,10) translate(1,0) scale(0.03906,0.03906) " fill="#FFFFFF" d="M96,480L384,480 384,512 96,512 96,480z M224,0L256,0 256,362.25 372.75,244.75 395.25,267.25 240,423.75 84.75,267.25 107.25,244.75 224,362.25 224,0z" /></g></svg>', 'l_rm': '<svg xmlns="http://www.w3.org/2000/svg" height="20" width="20" viewBox="0 0 20 20"><g><path transform="rotate(0,10,10) translate(0,0) scale(0.04166,0.04166) " fill="#FFFFFF" d="M0,224L480,224 480,256 0,256 0,224z" /></g></svg>'}

_SVG.update({'m_play': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M8 5v14l11-7z"/></svg>', 'm_pause': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M6 19h4V5H6v14zm8-14v14h4V5h-4z"/></svg>', 'm_next': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M6 18l8.5-6L6 6v12zM16 6v12h2V6h-2z"/></svg>', 'm_prev': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M6 6h2v12H6zm3.5 6l8.5 6V6z"/></svg>', 'm_shuffle': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M10.59 9.17L5.41 4 4 5.41l5.17 5.17 1.42-1.41zM14.5 4l2.04 2.04L4 18.59 5.41 20 17.96 7.46 20 9.5V4h-5.5zm.33 9.41l-1.41 1.41 3.13 3.13L14.5 20H20v-5.5l-2.04 2.04-3.13-3.13z"/></svg>', 'm_repeat': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M7 7h10v3l4-4-4-4v3H5v6h2V7zm10 10H7v-3l-4 4 4 4v-3h12v-6h-2v4z"/></svg>', 'm_repeat_one': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M7 7h10v3l4-4-4-4v3H5v6h2V7zm10 10H7v-3l-4 4 4 4v-3h12v-6h-2v4zm-4-2V9h-1l-2 1v1h1.5v4H13z"/></svg>', 'm_volup': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M3 9v6h4l5 5V4L7 9H3zm13.5 3c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z"/></svg>', 'm_voldown': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M18.5 12c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM5 9v6h4l5 5V4L9 9H5z"/></svg>', 'm_vol0': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M7 9v6h4l5 5V4l-5 5H7z"/></svg>', 'm_volx': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M16.5 12c0-1.77-1.02-3.29-2.5-4.03v2.21l2.45 2.45c.03-.2.05-.41.05-.63zm2.5 0c0 .94-.2 1.82-.54 2.64l1.51 1.51C20.63 14.91 21 13.5 21 12c0-4.28-2.99-7.86-7-8.77v2.06c2.89.86 5 3.54 5 6.71zM4.27 3L3 4.27 7.73 9H3v6h4l5 5v-6.73l4.25 4.25c-.67.52-1.42.93-2.25 1.18v2.06c1.38-.31 2.63-.95 3.69-1.81L19.73 21 21 19.73l-9-9L4.27 3zM12 4L9.91 6.09 12 8.18V4z"/></svg>', 'm_queue': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M15 6H3v2h12V6zm0 4H3v2h12v-2zM3 16h8v-2H3v2zM17 6v8.18c-.31-.11-.65-.18-1-.18-1.66 0-3 1.34-3 3s1.34 3 3 3 3-1.34 3-3V8h3V6h-5z"/></svg>', 'm_pladd': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M14 10H2v2h12v-2zm0-4H2v2h12V6zm4 8v-4h-2v4h-4v2h4v4h2v-4h4v-2h-4zM2 16h8v-2H2v2z"/></svg>', 'm_speed': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M20.38 8.57l-1.23 1.85a8 8 0 0 1-.22 7.58H5.07A8 8 0 0 1 15.58 6.85l1.85-1.23A10 10 0 0 0 3.35 19a2 2 0 0 0 1.72 1h13.85a2 2 0 0 0 1.74-1 10 10 0 0 0-.27-10.44zm-9.79 6.84a2 2 0 0 0 2.83 0l5.66-8.49-8.49 5.66a2 2 0 0 0 0 2.83z"/></svg>', 'm_lyrics': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M20 2H4c-1.1 0-2 .9-2 2v18l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2zm-2 12H6v-2h12v2zm0-3H6V9h12v2zm0-3H6V6h12v2z"/></svg>'})

_SVG.update({'m_align_left': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M3 5h18v2H3V5zm0 4h12v2H3V9zm0 4h18v2H3v-2zm0 4h12v2H3v-2z"/></svg>', 'm_align_center': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M3 5h18v2H3V5zm3 4h12v2H6V9zm-3 4h18v2H3v-2zm3 4h12v2H6v-2z"/></svg>', 'm_align_right': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M3 5h18v2H3V5zm6 4h12v2H9V9zm-6 4h18v2H3v-2zm6 4h12v2H9v-2z"/></svg>', 'm_fontsize': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M9 4v3h5v12h3V7h5V4H9zm-6 8h3v7h3v-7h3V9H3v3z"/></svg>', 'm_font': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><g fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 19L8.5 5l5 14M5.4 14.2h6.2"/><circle cx="17.5" cy="15.5" r="2.5"/><path d="M20 13v6"/></g></svg>'})

_SVG.update({'m_pitch': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M7 18h2V6H7v12zm4 4h2V2h-2v20zm-8-8h2v-4H3v4zm12 4h2V6h-2v12zm4-8v4h2v-4h-2z"/></svg>', 'm_xfade': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><g fill="none" stroke="#fff" stroke-width="2"><circle cx="9" cy="12" r="6"/><circle cx="15" cy="12" r="6"/></g></svg>'})

_SVG['m_cloud'] = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M19.35 10.04A7.49 7.49 0 0 0 12 4C9.11 4 6.6 5.64 5.35 8.04A5.994 5.994 0 0 0 0 14c0 3.31 2.69 6 6 6h13c2.76 0 5-2.24 5-5 0-2.64-2.05-4.78-4.65-4.96z"/></svg>'
_SVG['m_mini'] = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M19 11h-8v6h8v-6zm2-7H3v16h18V4zm-2 14H5V6h14v12z"/></svg>'
_SVG['m_pin'] = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M16 9V4h1c.55 0 1-.45 1-1s-.45-1-1-1H7c-.55 0-1 .45-1 1s.45 1 1 1h1v5c0 1.66-1.34 3-3 3v2h5.97v7l1 1 1-1v-7H19v-2c-1.66 0-3-1.34-3-3z"/></svg>'
_SVG['m_close'] = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M18.3 5.71L12 12l6.3 6.29-1.41 1.42L10.59 13.4 4.29 19.7 2.88 18.29 9.17 12 2.88 5.71 4.29 4.3l6.3 6.29 6.3-6.29z"/></svg>'
_SVG['m_cast'] = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M1 18v3h3c0-1.66-1.34-3-3-3zm0-4v2c2.76 0 5 2.24 5 5h2c0-3.87-3.13-7-7-7zm0-4v2c4.97 0 9 4.03 9 9h2c0-6.08-4.93-11-11-11zm20-7H3c-1.66 0-3 1.34-3 3v3h2V5h18v14h-7v2h7c1.66 0 3-1.34 3-3V5c0-1.66-1.34-3-3-3z"/></svg>'

_SVG.update({'m_fullscreen': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M7 14H5v5h5v-2H7v-3zm-2-4h2V7h3V5H5v5zm12 7h-3v2h5v-5h-2v3zM14 5v2h3v3h2V5h-5z"/></svg>', 'm_fullscreen_exit': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#fff" d="M5 16h3v3h2v-5H5v2zm3-8H5v2h5V5H8v3zm6 11h2v-3h3v-2h-5v5zm2-11V5h-2v5h5V8h-3z"/></svg>'})
_ALIGN_ICON = {'left': 'm_align_left', 'center': 'm_align_center', 'right': 'm_align_right'}

_icon_cache: dict = {}


_SS_ICON = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'photos', 'ss.png')


def icon_pm(name: str, color: str='#FFFFFF', size: int=20) -> QPixmap:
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


class _SvgIcon(FluentIconBase):
    def __init__(self, name: str):
        super().__init__()
        self._name = name

    def path(self, theme=Theme.AUTO) -> str:
        return ''

    def _pm(self, theme=Theme.AUTO, color=None):
        ink = QColor(color) if color else QColor('#FFFFFF') if theme == Theme.DARK else QColor('#000000') if theme == Theme.LIGHT else _fg()
        return icon_pm(self._name, ink.name(), 24)

    def icon(self, theme=Theme.AUTO, color=None) -> QIcon:
        return QIcon(self._pm(theme, color))

    def render(self, painter, rect, theme=Theme.AUTO, indexes=None, **attributes) -> None:
        painter.drawPixmap(QRectF(rect).toRect(), self._pm(theme, attributes.get('fill')))


def _is_dark() -> bool:
    c = _pal('page_bg', QColor(32, 32, 32) if isDarkTheme() else QColor(245, 245, 245))
    return _luma(c) < 140


def _vivid(colors: list) -> QColor:
    return max(colors, key=lambda e: e[1] ** 0.5 * (e[0].hsvSaturationF() + 0.15) * (1.0 if e[0].valueF() > 0.15 else 0.2))[0]

_PALETTE_CACHE: dict = {}


def _dominant(pm: QPixmap, limit: int=5) -> list:
    img = pm.toImage().scaled(48, 48, Qt.IgnoreAspectRatio, Qt.FastTransformation)
    img = img.convertToFormat(QImage.Format_RGB32)
    data = bytes(img.constBits())
    buckets: dict = {}
    for b, g, r in zip(data[0::4], data[1::4], data[2::4]):
        key = r >> 4 << 8 | g >> 4 << 4 | b >> 4
        e = buckets.get(key)
        if e is None:
            buckets[key] = [1, r, g, b]
        else:
            e[0] += 1
            e[1] += r
            e[2] += g
            e[3] += b
    clusters: list = []
    for n, sr, sg, sb in sorted(buckets.values(), reverse=True):
        r, g, b = (sr / n, sg / n, sb / n)
        best, dist = (None, 1000000000000.0)
        for c in clusters:
            rm = (r + c[0]) / 2
            d = (2 + rm / 256) * (r - c[0]) ** 2 + 4 * (g - c[1]) ** 2 + (2 + (255 - rm) / 256) * (b - c[2]) ** 2
            if d < dist:
                best, dist = (c, d)
        if best is None or (dist > 17000 and len(clusters) < 16):
            clusters.append([r, g, b, n, sr, sg, sb])
        else:
            best[3] += n
            best[4] += sr
            best[5] += sg
            best[6] += sb
    clusters.sort(key=lambda c: c[3], reverse=True)
    top = [c for i, c in enumerate(clusters[:limit]) if i == 0 or c[3] >= 0.03 * len(data) / 4]
    total = sum((c[3] for c in top)) or 1
    return [(QColor(round(c[4] / c[3]), round(c[5] / c[3]), round(c[6] / c[3])), c[3] / total) for c in top]


class _PlayerTint(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.color = QColor('#1e2a3a')

    def set(self, c: QColor) -> None:
        if c != self.color:
            self.color = QColor(c)
            self.changed.emit()

    def raised(self, amount: float) -> QColor:
        return _mix(self.color, QColor(255, 255, 255), amount)

_TINT = _PlayerTint()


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


def _font(px: int, weight=QFont.Normal, family: str='') -> QFont:
    f = QFont(family) if family else QFont()
    f.setPixelSize(px)
    f.setWeight(weight)
    return f

_ph_cache: dict = {}


def _ph(size: int) -> QPixmap:
    return _ph_cache.setdefault(size, _placeholder(size))


_adv_cache: dict = {}
_scroll_pm: dict = {}


def _adv(font: QFont, text: str, width: int) -> tuple:
    key = (font.key(), text, width)
    hit = _adv_cache.get(key)
    if hit is None:
        if len(_adv_cache) > 1024:
            _adv_cache.clear()
        fm = QFontMetrics(font)
        adv = fm.horizontalAdvance(text)
        hit = _adv_cache[key] = (adv, fm.elidedText(text, Qt.ElideRight, width) if adv > width else text)
    return hit


_AL_L = int(Qt.AlignVCenter | Qt.AlignLeft)
_AL_R = int(Qt.AlignVCenter | Qt.AlignRight)
_TXT_CAP = 400


def _text_pm(font: QFont, text: str, color: QColor, h: int, dpr: float, w: int) -> QPixmap:
    key = (font.key(), text, color.rgba(), h, dpr, w)
    pm = _scroll_pm.get(key)
    if pm is None:
        if len(_scroll_pm) > _TXT_CAP:
            _scroll_pm.clear()
        pm = QPixmap(max(1, int(w * dpr)), max(1, int(h * dpr)))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        q = QPainter(pm)
        q.setFont(font)
        q.setPen(color)
        q.drawText(QRect(0, 0, w, h), _AL_L, text)
        q.end()
        _scroll_pm[key] = pm
    return pm


def _draw_scroll(p: QPainter, rect: QRect, text: str, font: QFont, color: QColor, tick: int, right: bool=False) -> None:
    adv, elided = _adv(font, text, rect.width())
    over = adv - rect.width()
    dpr = p.device().devicePixelRatioF()
    if tick < 0 or over <= 0:
        if right:
            p.setFont(font)
            p.setPen(color)
            p.drawText(rect, _AL_R, elided)
            return
        pm = _text_pm(font, elided, color, rect.height(), dpr, rect.width())
        p.drawPixmap(rect.x(), rect.y(), pm)
        return
    t = tick % ((over + 6) // 2 + 80)
    off = min(max(0, (t - 25) * 2), over + 6)
    pm = _text_pm(font, text, color, rect.height(), dpr, adv + 8)
    w = min(rect.width(), adv + 8 - off)
    if w > 0:
        p.drawPixmap(QPoint(rect.x(), rect.y()), pm, QRect(int(off * dpr), 0, int(w * dpr), pm.height()))


from ..stuff import install_icon_cache as _install_icon_cache
_install_icon_cache()


class _Ticker:
    def _tick_init(self) -> None:
        self._tick, self._tick_key = (0, None)
        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(33)
        self._tick_timer.setTimerType(Qt.TimerType.CoarseTimer)
        self._tick_timer.timeout.connect(self._tick_step)

    def tick_for(self, key) -> int:
        if _reduced_motion():
            return -1
        if self._tick_key != key:
            self._tick_key, self._tick = (key, 0)
        if not self._tick_timer.isActive():
            self._tick_timer.start()
        return self._tick

    def _tick_step(self) -> None:
        if self.underMouse():
            self._tick += 1
        else:
            self._tick_timer.stop()
            self._tick, self._tick_key = (0, None)
        self.viewport().update()


def _dedupe_downloads(songs, local_keys=(), active_keys=()):
    local = set(local_keys or ())
    active = set(active_keys or ())
    ok, seen, dup, have = [], set(), 0, 0
    for s in songs:
        if not _playable(s) or getattr(s, 'provider', '') == 'local':
            continue
        path = getattr(s, 'download_url', '')
        if isinstance(path, str) and path and os.path.isfile(path):
            continue
        mkey = _match_key(s)
        if mkey in local:
            have += 1
            continue
        if mkey in active or mkey in seen:
            dup += 1
            continue
        seen.add(mkey)
        ok.append(s)
    return ok, dup, have


class _SelBus(QObject):
    changed = Signal()
    batch = Signal(str)
    enqueue = Signal(list, bool)


_SEL: dict = {}
_ALB: set = set()
_SEL_BUS = _SelBus()


def _toggle_sel(*songs, on=None) -> None:
    for s in songs:
        if s.key in _SEL if on is None else not on:
            _SEL.pop(s.key, None)
        else:
            _SEL[s.key] = s
    _SEL_BUS.changed.emit()


def _clear_sel() -> None:
    _SEL.clear()
    _ALB.clear()
    _SEL_BUS.changed.emit()


def _sel_range(view, song, ctrl: bool=False) -> bool:
    try:
        songs = view.songs()
    except Exception:
        return False
    keys = [s.key for s in songs]
    if song.key not in keys:
        return False
    anchor = getattr(view, '_sel_anchor_key', None)
    if anchor not in keys:
        anchor = song.key
    a, b = sorted((keys.index(anchor), keys.index(song.key)))
    if not ctrl:
        _SEL.clear()
        _ALB.clear()
    for s in songs[a:b + 1]:
        _SEL[s.key] = s
    _SEL_BUS.changed.emit()
    return True


def _sel_click(song, e, view=None) -> bool:
    mods = e.modifiers()
    ctrl = bool(mods & Qt.ControlModifier)
    shift = bool(mods & Qt.ShiftModifier)
    if not (_SEL or ctrl or shift):
        return False
    if shift and view is not None and _sel_range(view, song, ctrl):
        return True
    _toggle_sel(song)
    if view is not None:
        with suppress(Exception):
            view._sel_anchor_key = song.key
    return True


def _hold_start(view, song) -> None:
    token, start = object(), QCursor.pos()
    view._hold, view._held = token, False

    def fire():
        if view._hold is token and QApplication.mouseButtons() & Qt.LeftButton and (QCursor.pos() - start).manhattanLength() < 10:
            view._held = True
            view._sel_anchor_key = song.key
            _toggle_sel(song, on=True)
    QTimer.singleShot(450, view, fire)


def _hold_end(view) -> bool:
    held, view._hold, view._held = getattr(view, '_held', False), None, False
    return held


def _hold_start_sls(view, song) -> None:
    token, start = object(), QCursor.pos()
    view._hold, view._held = token, False

    def fire():
        if view._hold is token and QApplication.mouseButtons() & Qt.LeftButton and (QCursor.pos() - start).manhattanLength() < 10:
            view._held = True
            view.pick(song, on=True)
    QTimer.singleShot(450, view, fire)


def _draw_check(p: QPainter, x: int, y: int, on: bool) -> None:
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    r = QRectF(x + 1, y + 1, 22, 22)
    if on:
        p.setPen(Qt.NoPen)
        p.setBrush(themeColor())
        p.drawEllipse(r)
        p.setPen(QPen(QColor(255, 255, 255), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPolyline([QPointF(x + 7, y + 12.5), QPointF(x + 10.5, y + 16), QPointF(x + 17, y + 8.5)])
    else:
        p.setPen(QPen(QColor(255, 255, 255, 210), 1.6))
        p.setBrush(QColor(0, 0, 0, 110))
        p.drawEllipse(r.adjusted(0.8, 0.8, -0.8, -0.8))
    p.restore()


def _selection_card(parent, actions) -> tuple:
    bar = QWidget(parent)
    outer = QHBoxLayout(bar)
    outer.setContentsMargins(20, 4, 20, 14)
    card = QWidget(bar)
    card.setObjectName('selCard')

    def style() -> None:
        d = _is_dark()
        card.setStyleSheet(f"#selCard{{background:{'rgba(255,255,255,0.07)' if d else 'rgba(0,0,0,0.05)'};border:1px solid {'rgba(255,255,255,0.1)' if d else 'rgba(0,0,0,0.09)'};border-radius:12px;}}")
    style()
    register_theme_refresh(bar, style)
    outer.addWidget(card)
    row = QHBoxLayout(card)
    row.setContentsMargins(16, 8, 8, 8)
    row.setSpacing(8)
    count = StrongBodyLabel('', card)
    row.addWidget(count)
    row.addStretch(1)
    buttons = []
    for kind, icon, text, slot in actions:
        btn = kind(icon, text(), card)
        btn.clicked.connect(slot)
        row.addWidget(btn)
        buttons.append((btn, text))

    def relabel() -> None:
        for btn, text in buttons:
            btn.setText(text())
        count.setText(f"{count.property('n') or 0} " + tr('music.selected', 'selected'))
    register_locale_refresh(bar, relabel)
    bar._buttons = [btn for btn, _ in buttons]
    bar.hide()
    return bar, count


def _plays_word(n: int) -> str:
    if n == 1:
        return tr('music.plays_one', 'play')
    if n == 2:
        return tr('music.plays_two', 'plays')
    if 3 <= n % 100 <= 10:
        return tr('music.plays', 'plays')
    if n % 100 >= 11:
        return tr('music.plays_many', 'plays')
    return tr('music.plays_hundred', 'plays')


def _check_rect(row: QRect) -> QRect:
    return QRect(row.x() + 8, row.center().y() - 12, 24, 24)


def _sel_action(m, song) -> None:
    m.addAction(Action(FluentIcon.CHECKBOX, tr('music.deselect', 'Deselect') if song.key in _SEL else tr('music.select', 'Select'), triggered=lambda: _toggle_sel(song)))


_E_W = 22
_E_FONT = []


def _draw_explicit(p: QPainter, x: float, cy: float, base: QColor) -> QRect:
    if not _E_FONT:
        f = QFont()
        f.setPixelSize(10)
        f.setWeight(QFont.Bold)
        _E_FONT.append(f)
    box = QRectF(x, cy - 7.5, 15, 15)
    light = base.lightness() > 140
    grad = QLinearGradient(box.topLeft(), box.bottomLeft())
    top, bottom = QColor(base), QColor(base)
    top.setAlphaF(0.74)
    bottom.setAlphaF(0.52)
    grad.setColorAt(0, top)
    grad.setColorAt(1, bottom)
    ink = QColor(18, 18, 22, 235) if light else QColor(255, 255, 255, 245)
    p.save()
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(grad)
    p.drawRoundedRect(box, 4, 4)
    p.setFont(_E_FONT[0])
    p.setPen(ink)
    p.drawText(box.adjusted(0, -0.5, 0, 0), int(Qt.AlignCenter), 'E')
    p.restore()
    return QRect(int(x), int(cy - 7.5), 15, 15)


def _explicit_tip() -> str:
    return tr('music.explicit')

_tip_owner = None
_tip_pending = ('', None)
_tip_timer = None
_tip_filter = None
_tip_filter_on = False
_tip_shown = False


def _set_tip_filter(on):
    global _tip_filter_on
    on = bool(on)
    if on == _tip_filter_on:
        return
    app = QApplication.instance()
    if app is None or _tip_filter is None or not _alive(_tip_filter):
        return
    if on:
        app.installEventFilter(_tip_filter)
    else:
        app.removeEventFilter(_tip_filter)
    _tip_filter_on = on


def _place_tip():
    global _tip_shown
    text, owner = _tip_pending
    if not text or owner is None or not _alive(owner) or not owner.underMouse():
        _hide_tip()
        return
    QToolTip.hideText()
    from ..main_window import show_global_tooltip
    show_global_tooltip(text, owner)
    _tip_shown = True


def _show_tip(text, pos, widget, delay=500):
    global _tip_owner, _tip_pending, _tip_timer
    if not text:
        return _hide_tip()
    if _tip_timer is None:
        _tip_timer = QTimer()
        _tip_timer.setSingleShot(True)
        _tip_timer.timeout.connect(_place_tip)
    if _tip_pending == (text, widget) and (_tip_timer.isActive() or _tip_shown):
        return
    QToolTip.hideText()
    _hide_tip()
    _tip_owner, _tip_pending = widget, (text, widget)
    _set_tip_filter(True)
    if delay:
        _tip_timer.start(delay)
    else:
        _place_tip()


def _hide_tip():
    global _tip_pending, _tip_shown
    if _tip_pending[1] is None and not _tip_shown:
        return
    _tip_pending = ('', None)
    _tip_shown = False
    if _tip_timer is not None:
        _tip_timer.stop()
    _set_tip_filter(False)
    try:
        from ..main_window import hide_global_tooltip
        hide_global_tooltip()
    except Exception:
        QToolTip.hideText()


_NAV = {}


def _seg_at(text, fm, dx):
    parts, x = text.split(', '), 0
    for i, s in enumerate(parts):
        w = fm.horizontalAdvance(s)
        if x <= dx <= x + w:
            return s
        x += w + fm.horizontalAdvance(', ')
    return None


def _row_nav(song, col, dx, fm):
    if col == 1:
        s = _seg_at(song.singers or '', fm, dx)
        return s and (lambda: _NAV['artist'](s))
    t = song.album or ''
    return t and 0 <= dx <= fm.horizontalAdvance(t) and (lambda: _NAV['album'](t, _first_artist(song)))


def _paint_nav(vp, r):
    if r:
        p = QPainter(vp)
        c = themeColor()
        p.setRenderHint(QPainter.Antialiasing)
        c.setAlpha(46)
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(QRectF(r).adjusted(-3, -1, 3, 1), 4, 4)
        c.setAlpha(255)
        p.setPen(QPen(c, 1.5))
        p.drawLine(r.bottomLeft() + QPoint(0, 1), r.bottomRight() + QPoint(0, 1))


class _TipFilter(QObject):
    _HIDE = frozenset((QEvent.Type.MouseButtonPress, QEvent.Type.Wheel,
                       QEvent.Type.KeyPress, QEvent.Type.WindowDeactivate))

    def __init__(self, page):
        super().__init__(page)
        self._page = page

    def eventFilter(self, o, e):
        t = e.type()
        if t == QEvent.Type.Leave:
            if o is _tip_owner:
                _hide_tip()
        elif t in self._HIDE and _tip_pending[1] is not None:
            _hide_tip()
        return False


class ElidedLabel(QLabel):
    def __init__(self, px=14, weight=QFont.Normal, color=None, parent=None):
        super().__init__(parent)
        self._text, self._color_src = ('', 'white' if color is None else color)
        self._font = QFont(self.font())
        self._font.setPixelSize(px)
        self._font.setWeight(weight)
        self.setFixedHeight(QFontMetrics(self._font).height() + 2)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self._tick = -1
        self._explicit = False
        self._erect = QRect()
        self._tip = False
        self.setMouseTracking(True)
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.setTimerType(Qt.TimerType.CoarseTimer)
        self._timer.timeout.connect(self._step)

    @property
    def _color(self) -> QColor:
        src = self._color_src
        return QColor(src() if callable(src) else src)

    @_color.setter
    def _color(self, value) -> None:
        self._color_src = value

    def setText(self, t: str) -> None:
        self._text = t or ''
        self.update()

    def setExplicit(self, on: bool) -> None:
        if bool(on) != self._explicit:
            self._explicit = bool(on)
            self.update()

    def _step(self) -> None:
        self._tick += 1
        if QFontMetrics(self._font).horizontalAdvance(self._text) > self.width() - (_E_W if self._explicit else 0):
            self.update()

    def event(self, e):
        if e.type() == QEvent.Type.ToolTip and self._explicit:
            if self._erect.contains(e.pos()):
                _show_tip(_explicit_tip(), e.globalPos(), self, 0)
            else:
                _hide_tip()
            return True
        return super().event(e)

    def mouseMoveEvent(self, e):
        over = self._explicit and self._erect.contains(e.position().toPoint())
        if over and not self._tip:
            _show_tip(_explicit_tip(), e.globalPosition().toPoint() + QPoint(0, 18), self)
        elif not over and self._tip:
            _hide_tip()
        self._tip = over
        super().mouseMoveEvent(e)

    def enterEvent(self, e):
        if not _reduced_motion():
            self._tick = 0
            self._timer.start()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._timer.stop()
        self._tick = -1
        if self._tip:
            self._tip = False
            _hide_tip()
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        rect = self.rect()
        if self._explicit and self._text:
            rect.setWidth(max(0, rect.width() - _E_W))
            _draw_scroll(p, rect, self._text, self._font, self._color, self._tick)
            self._erect = _draw_explicit(p, rect.x() + min(QFontMetrics(self._font).horizontalAdvance(self._text), rect.width()) + 6, rect.center().y() + 1, self._color)
            return
        _draw_scroll(p, rect, self._text, self._font, self._color, self._tick)


class ArtistLabel(ElidedLabel):
    clicked = Signal(str)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self._text:
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._text and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self._text.split(',')[0].strip())
            e.accept()
            return
        super().mouseReleaseEvent(e)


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
        self._name, self._px, self._rot = (name, px, rotate)
        self._hover = self._down = False
        self._tip_text = ''
        self.tint, self.fill, self.accent = (QColor('white'), None, QColor('white'))
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)

    def setIconName(self, name: str) -> None:
        if name != self._name:
            self._name = name
            self.update()

    def set_colors(self, tint, fill=None, accent=None) -> None:
        self.tint, self.fill = (QColor(tint), QColor(fill) if fill else None)
        if accent is not None:
            self.accent = QColor(accent)
        self.update()

    def setToolTip(self, text: str) -> None:
        self._tip_text = text or ''

    def enterEvent(self, e):
        self._hover = True
        self.update()
        if self._tip_text:
            _show_tip(self._tip_text, None, self)

    def leaveEvent(self, e):
        self._hover = self._down = False
        self.update()
        if _tip_pending[1] is self:
            _hide_tip()

    def hideEvent(self, e):
        if _tip_pending[1] is self:
            _hide_tip()
        super().hideEvent(e)

    def mousePressEvent(self, e):
        self._down = True
        self.update()
        if _tip_pending[1] is self:
            _hide_tip()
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
        elif self.isCheckable() and (not checked):
            p.setOpacity(0.55)
        if self._rot:
            p.translate(self.width() / 2, self.height() / 2)
            p.rotate(self._rot)
            p.translate(-self.width() / 2, -self.height() / 2)
        color = self.accent if checked else self.tint
        p.drawPixmap((self.width() - self._px) // 2, (self.height() - self._px) // 2, icon_pm(self._name, color.name(), self._px))


def _radius(key: str='dialog_radius', default: int=12) -> int:
    try:
        return int(float(str(LAYOUT.get(key, default)).replace('px', '')))
    except ValueError:
        return default


class _ToolButton(IconButton):
    def __init__(self, name: str, size: int=36, px: int=20, parent=None):
        super().__init__(name, size, px, parent=parent)
        self._on = False
        register_theme_refresh(self, self.update)
        _TINT.changed.connect(self.update)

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
            p.setBrush(QColor(255, 255, 255, 205 if self._down else 235 if self._hover else 255))
            p.drawRoundedRect(r, rad, rad)
        elif self._hover or self._down:
            p.setBrush(QColor(255, 255, 255, 48 if self._down else 30))
            p.drawRoundedRect(r, rad, rad)
        if not self.isEnabled():
            p.setOpacity(0.35)
        color = _TINT.color if active else self.tint
        p.drawPixmap((self.width() - self._px) // 2, (self.height() - self._px) // 2, icon_pm(self._name, color.name(), self._px))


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

    def __init__(self, size: int, radius: int=6, parent=None):
        super().__init__(parent)
        self._r, self._url, self._token, self.pm = (radius, None, 0, QPixmap())
        self._previewable, self._pressed = (False, False)
        self._tilt_init()
        self.setFixedSize(size, size)

    def set_previewable(self, on: bool=True) -> None:
        self._previewable = on
        self._tilt_set_enabled(on)
        self.setCursor(Qt.PointingHandCursor if on else Qt.ArrowCursor)

    def mouseMoveEvent(self, e):
        if not _reduced_motion():
            self._tilt_target(e.position())
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self._tilt_release()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        self._pressed = self._previewable and bool(self._url) and (e.button() == Qt.LeftButton)
        if self._previewable:
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MiddleButton and self._url and getattr(self.parent(), '_song', None) is None and self.rect().contains(e.position().toPoint()):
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
            submit(music_service.fetch_fallback_cover_url, args=(song,), on_done=lambda url, s=song, t=tok: self._fallback(s, url, t))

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
        if url == self._url and (not pm.isNull()):
            self.pm = pm
            self.update()
            self.loaded.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        if self._previewable and (not self._tilt_at_rest()) and (not self.pm.isNull()):
            self._tilt_paint(p, self.pm, self._r)
            return
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), self._r, self._r)
        p.setClipPath(path)
        p.drawPixmap(self.rect(), self.pm if not self.pm.isNull() else _ph(self.width()))

_COL_PAD, _COL_DUR, _COL_LEAD = (20, 60, _ROW_COVER + 14)

_COL_MIN = (_COL_LEAD + 90, 70, 70, 70)

_HEADERS: weakref.WeakSet = weakref.WeakSet()

_SONGLISTS: weakref.WeakSet = weakref.WeakSet()


def _valid_fracs(value) -> list | None:
    try:
        out = [float(x) for x in value]
    except (TypeError, ValueError):
        return None
    return out if len(out) == 4 and all((x > 0 for x in out)) else None


def _default_widths(w: int) -> list:
    meta = 120 if w >= 640 else 0
    rest, wide = (w - 2 * _COL_PAD - _COL_DUR - meta, w >= 760)
    nw, aw = (int(rest * (0.42 if wide else 0.6)), int(rest * (0.29 if wide else 0.4)))
    alw = rest - nw - aw if wide else 0
    return [nw, aw, alw, meta]

_DEFAULT_FRACS = [x / sum(_default_widths(1100)) for x in _default_widths(1100)]

_COL_FRAC: list | None = _valid_fracs(getattr(settings, 'column_fracs', None))


def _geometry(w: int) -> tuple:
    if _COL_FRAC is None:
        widths = _default_widths(w)
    else:
        avail = max(0, w - 2 * _COL_PAD - _COL_DUR)
        visible = (True, True, w >= 760, w >= 640)
        weights = [f if v else 0.0 for f, v in zip(_COL_FRAC, visible)]
        total = sum(weights) or 1.0
        widths = [int(avail * x / total) for x in weights]
        last = max((i for i, x in enumerate(weights) if x > 0))
        widths[last] += avail - sum(widths)
    lefts, x = ([], _COL_PAD)
    for width in widths:
        lefts.append(x)
        x += width
    return (widths, lefts)


def _columns(w: int) -> tuple:
    widths, lefts = _geometry(w)
    return ((lefts[0] + _COL_LEAD, max(0, widths[0] - _COL_LEAD)), (lefts[1], widths[1]), (lefts[2], widths[2]), (lefts[3], widths[3]), (lefts[3] + widths[3], _COL_DUR))


def _refresh_columns() -> None:
    for widget in list(_HEADERS):
        with suppress(RuntimeError):
            widget.update()
    for view in list(_SONGLISTS):
        with suppress(RuntimeError):
            view.viewport().update()


def _set_col_fracs(fracs: list | None, persist: bool=False) -> None:
    global _COL_FRAC
    _COL_FRAC = _valid_fracs(fracs) if fracs is not None else None
    _refresh_columns()
    if persist:
        apply_settings(column_fracs=list(_COL_FRAC) if _COL_FRAC else None)


class _Delegate(QStyledItemDelegate):
    def setHoverRow(self, *_):
        pass

    def setPressedRow(self, *_):
        pass

    def setSelectedRows(self, *_):
        pass

_ICON = {'play': 'l_play', 'add': 'l_add', 'dl': 'l_dl', 'rm': 'l_rm'}


class SongDelegate(_Delegate):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self._title, self._body, self._pill = (_font(14, QFont.DemiBold), _font(13), _font(11))

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), _ROW_H)

    def paint(self, p, opt, idx):
        look = self.view.wave_look(idx.row() - self.view.indexAt(QPoint(0, 0)).row())
        if look is None:
            return self._paint(p, opt, idx)
        p.save()
        p.setOpacity(look[0])
        p.translate(0, look[1])
        self._paint(p, opt, idx)
        p.restore()

    def _paint(self, p, opt, idx):
        song = idx.data(Qt.UserRole)
        r = opt.rect
        hover = bool(opt.state & QStyle.State_MouseOver)
        playing = song.key == self.view.playing_key
        cols = _columns(r.width())
        on_player = getattr(self.view, 'on_player', False)
        accent = QColor('white') if on_player else themeColor()
        fg = QColor('white') if on_player else _fg()

        def dim(alpha: float=0.62) -> QColor:
            c = QColor(fg)
            c.setAlphaF(alpha)
            return c
        p.save()
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.setPen(Qt.NoPen)
        if hover or (on_player and playing):
            light = on_player or _is_dark()
            p.setBrush(QColor(255, 255, 255, 22 if on_player else 14) if light else QColor(0, 0, 0, 10))
            p.drawRoundedRect(QRectF(r).adjusted(4, 2, -4, -2), 6, 6)
        if song.key in _SEL:
            sel = QColor(themeColor())
            sel.setAlpha(70)
            p.setPen(Qt.NoPen)
            p.setBrush(sel)
            p.drawRoundedRect(QRectF(r).adjusted(4, 2, -4, -2), 6, 6)
        if playing:
            p.setBrush(accent)
            p.drawRoundedRect(QRectF(r.x() + 5, r.y() + 14, 3, r.height() - 28), 1.5, 1.5)

        def cell(i, text, font, color, align=Qt.AlignLeft, shrink=0):
            x, w = cols[i]
            rect = QRect(r.x() + x, r.y(), max(0, w - 12 - shrink), r.height())
            if hover and i < 3:
                return _draw_scroll(p, rect, text, font, color, self.view.tick_for((idx.row(), i)))
            _draw_scroll(p, rect, text, font, color, -1, align == Qt.AlignRight)
        art = QRect(r.x() + cols[0][0] - _ROW_COVER - 14, r.center().y() - _ROW_COVER // 2, _ROW_COVER, _ROW_COVER)
        src = song.cover_url
        pm = images.peek(src, _ROW_COVER) if src else None
        if src and pm is None:
            images.get(src, _ROW_COVER, lambda got: got.isNull() or self.view.viewport().update(), owner=self.view)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(art), 5, 5)
        p.setClipPath(clip)
        p.drawPixmap(art, pm if pm is not None and (not pm.isNull()) else _ph(_ROW_COVER))
        p.setClipping(False)
        btns = self.view.button_rects(r, hover)
        shrink = cols[0][1] - (min((b.x() for b in btns.values())) - r.x() - cols[0][0]) if btns else 0
        exp = ytmusic.is_explicit(song)
        cell(0, song.song_name or '', self._title, accent if playing else fg, shrink=shrink + (_E_W if exp else 0))
        if exp:
            avail = max(0, cols[0][1] - 12 - shrink - _E_W)
            er = _draw_explicit(p, r.x() + cols[0][0] + min(QFontMetrics(self._title).horizontalAdvance(song.song_name or ''), avail) + 6, r.center().y(), accent if playing else fg)
            self.view._erel[idx.row()] = er.translated(-r.x(), -r.y())
        cell(1, song.singers or '', self._body, dim())
        if cols[2][1]:
            cell(2, song.album or '', self._body, dim())
        if cols[3][1]:
            mx, end = (r.x() + cols[3][0], r.x() + cols[3][0] + cols[3][1])
            fm = QFontMetrics(self._pill)
            p.setFont(self._pill)
            tw = fm.horizontalAdvance(song.quality_label) + 12 if song.quality_label else 0
            if tw and mx + tw <= end:
                box = QRectF(mx, r.center().y() - 9, tw, 18)
                p.setPen(dim(0.4))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(box, 9, 9)
                p.setPen(dim(0.8))
                p.drawText(box, Qt.AlignCenter, song.quality_label)
                mx += tw + 6
            elif tw:
                mx = end
            p.setPen(dim(0.5))
            p.drawText(QRect(mx, r.y(), max(0, end - mx), r.height()), Qt.AlignVCenter, fm.elidedText(_format_source(song.source), Qt.ElideRight, max(0, end - mx)))
        cell(4, song.duration or '', self._body, dim(), Qt.AlignRight)
        for name, br in btns.items():
            col = accent.name() if name == 'play' and playing else fg.name()
            p.drawPixmap(br.x() + (br.width() - 16) // 2, br.y() + (br.height() - 16) // 2, icon_pm(_ICON[name], col, 16))
        if _SEL or hover:
            box = _check_rect(r)
            _draw_check(p, box.x(), box.y(), song.key in _SEL)
        p.restore()


def _preview_cover(anchor, url, title: str='') -> None:
    open_image(ytmusic.sized(url, 0), anchor.window(), title)


def _song_title(song) -> str:
    return ' - '.join((x for x in (song.singers, song.song_name) if x))


def _yt_url(song) -> str:
    if song.source != ytmusic.SOURCE:
        return ''
    with suppress(Exception):
        return f'https://music.youtube.com/watch?v={stream.video_id(song)}'
    return ''


def _open_url(url: str) -> None:
    from PySide6.QtGui import QDesktopServices
    QDesktopServices.openUrl(QUrl(url))


def _copy_text(text: str) -> None:
    from PySide6.QtGui import QGuiApplication
    QGuiApplication.clipboard().setText(text)


# The player glyphs have wide padding in their 24px box; menus need them cropped to match Fluent icons.
for _name, _box in (('m_next', '5 5 14 14'), ('m_queue', '2 3.5 19 19')):
    _SVG[_name + '_menu'] = _SVG[_name].replace('viewBox="0 0 24 24"', f'viewBox="{_box}"')


def _queue_actions(m, song) -> None:
    songs = list(_SEL.values()) if song.key in _SEL else [song]
    m.addAction(Action(_SvgIcon('m_next_menu').icon(), _t('music.play_next', 'Play next'), triggered=lambda: _SEL_BUS.enqueue.emit(songs, True)))
    m.addAction(Action(_SvgIcon('m_queue_menu').icon(), _t('music.add_to_queue', 'Add to queue'), triggered=lambda: _SEL_BUS.enqueue.emit(songs, False)))


def _extra_actions(m, anchor, song) -> None:
    url = _yt_url(song)
    if url:
        m.addAction(Action(FluentIcon.LINK, tr('music.open_ytm'), triggered=lambda: _open_url(url)))
    m.addAction(Action(FluentIcon.COPY, tr('music.copy_title'), triggered=lambda: _copy_text(_song_title(song))))
    if song.cover_url:
        m.addAction(Action(FluentIcon.ZOOM_IN, tr('music.view_cover'), triggered=lambda: _preview_cover(anchor, song.cover_url, _song_title(song))))


def _song_menu(view, song, global_pos) -> None:
    m = RoundMenu(parent=view)
    m.addAction(Action(FluentIcon.PLAY, tr('music.play'), triggered=lambda: view.play.emit(song)))
    _queue_actions(m, song)
    m.addAction(Action(FluentIcon.ADD_TO, tr('music.save_to_playlist'), triggered=lambda: view.add.emit(song)))
    _sel_action(m, song)
    if _SEL:
        n = len(_SEL)
        if view.removable and hasattr(view, 'remove_many'):
            m.addAction(Action(FluentIcon.DELETE, tr('music.remove_selected', 'Remove selected ({n})').format(n=n),
                               triggered=lambda: view.remove_many.emit(list(_SEL.values()))))
        m.addAction(Action(FluentIcon.ACCEPT, tr('music.select_all'), triggered=lambda: (setattr(view, '_sel_anchor_key', song.key), _toggle_sel(*view.songs(), on=True))))
        m.addAction(Action(FluentIcon.CANCEL, tr('music.unselect_all'), triggered=_clear_sel))
    else:
        m.addAction(Action(FluentIcon.ACCEPT, tr('music.select_all'), triggered=lambda: (setattr(view, '_sel_anchor_key', song.key), _toggle_sel(*view.songs(), on=True))))
    if view.removable:
        m.addAction(Action(FluentIcon.DELETE, tr('music.remove'), triggered=lambda: view.remove.emit(song)))
    local = getattr(song, 'provider', '') == 'local' or (isinstance(song.download_url, str) and os.path.isfile(song.download_url))
    if not local:
        if _SEL:
            m.addAction(Action(FluentIcon.DOWNLOAD, tr('music.download_selected', 'Download selected ({n})').format(n=len(_SEL)), triggered=lambda: _SEL_BUS.batch.emit('download')))
        m.addAction(Action(FluentIcon.DOWNLOAD, tr('music.download'), triggered=lambda: view.download.emit(song)))
    _extra_actions(m, view, song)
    m.exec(global_pos)


class _SongView(_Ticker):
    _nav = None

    def _nav_at(self, pt):
        it = self.itemAt(pt)
        if it is None or not _NAV:
            return None
        row, song = self.visualItemRect(it), it.data(Qt.UserRole)
        fm = QFontMetrics(self.itemDelegate()._body)
        for i, (x, w) in enumerate(_columns(row.width())[1:3], 1):
            if not w or not QRect(row.x() + x, row.y(), max(0, w - 12), row.height()).contains(pt):
                continue
            t = (song.singers if i == 1 else song.album) or ''
            s = _seg_at(t, fm, pt.x() - row.x() - x) if i == 1 else (t if 0 <= pt.x() - row.x() - x <= fm.horizontalAdvance(t) else None)
            if s:
                act = _row_nav(song, i, pt.x() - row.x() - x, fm)
                off = fm.horizontalAdvance(t[:t.find(s)]) if i == 1 else 0
                return QRect(row.x() + x + off, row.center().y() - fm.height() // 2, fm.horizontalAdvance(s), fm.height()), act
        return None

    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        hit = self._nav_at(e.position().toPoint())
        if (hit and hit[0]) != self._nav:
            self._nav = hit and hit[0]
            self.viewport().update()
        self.viewport().setCursor(Qt.PointingHandCursor if hit or self._hit(e.position().toPoint())[1] == 'sel' else Qt.ArrowCursor)
        it = self.itemAt(e.position().toPoint())
        song = it.data(Qt.UserRole) if it is not None else None
        if song is not getattr(self, '_hsong', None):
            self._hsong = song
            self.hover.emit(song)

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self._nav = None
        if getattr(self, '_hsong', None) is not None:
            self._hsong = None
            self.hover.emit(None)

    def paintEvent(self, e):
        super().paintEvent(e)
        _paint_nav(self.viewport(), self._nav)

    def _init_view(self, removable: bool) -> None:
        self._tick_init()
        _SONGLISTS.add(self)
        self.removable, self.playing_key = (removable, None)
        self._erel = {}
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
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
            return (None, None)
        if _check_rect(self.visualItemRect(it)).contains(pos):
            return (it.data(Qt.UserRole), 'sel')
        for n, r in self.button_rects(self.visualItemRect(it), True).items():
            if r.contains(pos):
                return (it.data(Qt.UserRole), n)
        return (it.data(Qt.UserRole), None)

    def mousePressEvent(self, e):
        song, name = self._hit(e.position().toPoint())
        if e.button() == Qt.LeftButton and song is not None and not name:
            _hold_start(self, song)
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if _hold_end(self):
            return
        if e.button() == Qt.MiddleButton:
            song, _ = self._hit(e.position().toPoint())
            if song is not None:
                _SEL_BUS.enqueue.emit([song], False)
            return
        if e.button() == Qt.LeftButton:
            song, name = self._hit(e.position().toPoint())
            if name == 'sel':
                return _toggle_sel(song)
            if name:
                {'play': self.play, 'add': self.add, 'dl': self.download, 'rm': self.remove}[name].emit(song)
                return
            hit = self._nav_at(e.position().toPoint())
            if hit:
                return hit[1]()
            if song is not None:
                _sel_click(song, e, self)
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        song, name = self._hit(e.position().toPoint())
        if song is not None and name != 'sel':
            self.play.emit(song)

    def contextMenuEvent(self, e):
        it = self.itemAt(e.pos())
        if it is None:
            return
        _song_menu(self, it.data(Qt.UserRole), e.globalPos())


class SongList(Wave, _SongView, ListWidget):
    play, add, download, remove, hover, remove_many = (Signal(object), Signal(object), Signal(object), Signal(object), Signal(object), Signal(list))

    def __init__(self, removable=False, parent=None):
        ListWidget.__init__(self, parent)
        self.setItemDelegate(SongDelegate(self))
        self._init_view(removable)

    def viewportEvent(self, e) -> bool:
        if e.type() == QEvent.Type.ToolTip:
            idx = self.indexAt(e.pos())
            if idx.isValid():
                vr = self.visualRect(idx)
                for name, r in self.button_rects(vr, True).items():
                    if r.contains(e.pos()):
                        _show_tip(tr(_TIPS[name]), e.globalPos(), self.viewport(), 0)
                        return True
            rel = self._erel.get(idx.row()) if idx.isValid() else None
            if rel is not None and rel.translated(self.visualRect(idx).topLeft()).contains(e.pos()):
                _show_tip(_explicit_tip(), e.globalPos(), self.viewport(), 0)
                return True
            _hide_tip()
        return super().viewportEvent(e)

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
        super().__init__(parent, cell_w=_CARD_W, poster_h=_COVER, cover_attrs=('cover_url',), key_attr=key_attr, title_attr=title_attr, tooltip_fn=lambda _entry: '', img_size=(240, 240), cell_h=_COVER + 76, side=0, top=0)
        self.card_w, self.cover_px = (_CARD_W, _COVER)

    def _target(self, pos: int) -> float:
        return 0.0

    def _paint_art(self, p: QPainter, pos: int, cell: QRect, shade: int, hover: bool) -> QRectF:
        cover = QRectF(cell.x() + 6, cell.y() + 6, self.cover_px, self.cover_px)
        src = self._src(pos)
        pixmap = _peek(src, self._img_size()) if src else None
        path = QPainterPath()
        path.addRoundedRect(cover, 8, 8)
        p.setClipPath(path)
        loaded = pixmap is not None and (not pixmap.isNull())
        t = self._fade_t(src, loaded)
        if not loaded or t is not None:
            p.drawPixmap(cover.toRect(), _ph(240))
        if loaded:
            base = p.opacity()
            if t is not None:
                p.setOpacity(base * t)
            p.drawPixmap(cover.toRect(), self._cover(pixmap, cover.width(), cover.height()))
            p.setOpacity(base)
        if hover:
            p.fillRect(cover, QColor(0, 0, 0, shade))
        p.setClipping(False)
        return cover


_TIPS = {'play': 'music.play', 'add': 'music.save_to_playlist', 'rm': 'music.remove', 'dl': 'music.download'}


class SongGrid(_Ticker, _CoverGrid):
    play, add, download, remove, remove_many = (Signal(object), Signal(object), Signal(object), Signal(object), Signal(list))
    def __init__(self, removable=False, parent=None):
        super().__init__('key', 'song_name', parent)
        self.removable = removable
        self.playing_key = None
        self._tick_init()
        self._btn = self._btn_press = None
        self._erel = {}
        self._tooltip_fn = lambda s: ' – '.join((x for x in (s.song_name, s.singers) if x))
        self._title_font, self._sub_font = (_font(14, QFont.DemiBold), _font(12))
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
        d, gap, cp = (38, 8, self.cover_px)
        x0 = row.x() + 6 + (cp - 3 * d - 2 * gap) // 2
        y = row.y() + 6 + (cp - d) // 2
        return {n: QRect(x0 + i * (d + gap), y, d, d) for i, n in enumerate(('play', 'rm' if self.removable else 'add', 'dl'))}

    def _btn_at(self, point):
        pos = self._hit(point)
        if pos is None:
            return None
        cell = self._cell_rect(pos)
        if QRect(cell.x() + 14, cell.y() + 14, 24, 24).contains(point):
            return (pos, 'sel')
        for name, r in self.button_rects(cell, True).items():
            if r.contains(point):
                return (pos, name)
        return None

    def _set_btn(self, btn) -> None:
        if btn != self._btn:
            self._btn = btn
            self.viewport().update()

    def _nav_at(self, pt):
        pos = self._hit(pt) if _NAV else None
        if pos is None:
            return None
        cell, fm = self._cell_rect(pos), QFontMetrics(self._sub_font)
        t, x0 = self._entry(pos).singers or '', cell.x() + 6
        s = _seg_at(t, fm, pt.x() - x0) if QRect(x0, cell.y() + self.cover_px + 36, self.cover_px, 18).contains(pt) else None
        if not s:
            return None
        r = QRect(x0 + fm.horizontalAdvance(t[:t.find(s)]), cell.y() + self.cover_px + 36, fm.horizontalAdvance(s), 18)
        return r, (lambda: _NAV['artist'](s))

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        _paint_nav(self.viewport(), getattr(self, '_nav', None))

    def mouseMoveEvent(self, e) -> None:
        super().mouseMoveEvent(e)
        hit = self._nav_at(e.position().toPoint())
        self._nav = hit and hit[0]
        self._set_btn(None if self.is_scrolling else self._btn_at(e.position().toPoint()))
        self.viewport().setCursor(Qt.PointingHandCursor if hit or self._btn else Qt.ArrowCursor)

    def leaveEvent(self, e) -> None:
        super().leaveEvent(e)
        self._btn_press = None
        self._set_btn(None)

    def mousePressEvent(self, e) -> None:
        btn = self._btn_at(e.position().toPoint()) if e.button() == Qt.LeftButton else None
        if btn is None:
            pos = self._hit(e.position().toPoint())
            if e.button() == Qt.LeftButton and pos is not None:
                _hold_start(self, self._entry(pos))
            super().mousePressEvent(e)
            return
        self._btn_press = btn
        self._set_btn(btn)
        self.viewport().update()

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MiddleButton:
            pos = self._hit(e.position().toPoint())
            if pos is not None:
                _SEL_BUS.enqueue.emit([self._entry(pos)], False)
            return
        press, self._btn_press = (self._btn_press, None)
        if press is None:
            pt = e.position().toPoint()
            hit = self._nav_at(pt) if e.button() == Qt.LeftButton else None
            if hit:
                return hit[1]()
            held = _hold_end(self)
            super().mouseReleaseEvent(e)
            pos = self._hit(pt)
            if not held and e.button() == Qt.LeftButton and pos is not None:
                _sel_click(self._entry(pos), e, self)
            return
        self.viewport().update()
        if e.button() == Qt.LeftButton and self._btn_at(e.position().toPoint()) == press:
            if press[1] == 'sel':
                return _toggle_sel(self._entry(press[0]))
            {'play': self.play, 'add': self.add, 'dl': self.download, 'rm': self.remove}[press[1]].emit(self._entry(press[0]))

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
        if song.key in _SEL:
            p.setPen(QPen(accent, 3))
            p.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 80))
            p.drawRoundedRect(cover.adjusted(1, 1, -1, -1), 8, 8)
        for name, br in self.button_rects(cell, hover).items():
            over = self._btn == (pos, name)
            down = over and self._btn_press == self._btn
            filled = name == 'play'
            br = br.adjusted(1, 1, -1, -1) if down else br.adjusted(-2, -2, 2, 2) if over else br
            p.setPen(Qt.NoPen if filled else QPen(QColor(255, 255, 255, 255 if over else 200), 1.5))
            p.setBrush(QColor(255, 255, 255, 215 if down else 255) if filled else QColor(255, 255, 255, 70) if down else QColor(40, 40, 40, 235) if over else QColor(0, 0, 0, 140))
            p.drawEllipse(br)
            icon, px = ('Play', 20) if filled else (_ICON[name], 16)
            p.drawPixmap(br.x() + (br.width() - px) // 2, br.y() + (br.height() - px) // 2, icon_pm(icon, '#111111' if filled else '#FFFFFF', px))
        y = cell.y() + cp + 14
        for text, font, color, dy in ((song.song_name or '', self._title_font, accent if playing else _fg(), 0), (song.singers or '', self._sub_font, _dim(0.6), 22), (' · '.join((x for x in (song.quality_label, song.duration, _format_source(song.source)) if x)), self._sub_font, _dim(0.4), 40)):
            tk = self.tick_for((pos, dy)) if hover and dy < 40 else -1
            if dy == 0 and ytmusic.is_explicit(song):
                room = max(0, cp - _E_W)
                _draw_scroll(p, QRect(cell.x() + 6, y, room, 22), text, font, color, tk)
                self._erel[pos] = _draw_explicit(p, cell.x() + 6 + min(QFontMetrics(font).horizontalAdvance(text), room) + 6, y + 11, color).translated(-cell.x(), -cell.y())
            else:
                _draw_scroll(p, QRect(cell.x() + 6, y + dy, cp, 22 if dy == 0 else 18), text, font, color, tk)
        if _SEL or hover:
            _draw_check(p, cell.x() + 14, cell.y() + 14, song.key in _SEL)
        p.restore()

    def viewportEvent(self, e) -> bool:
        if e.type() == QEvent.Type.ToolTip:
            hit = self._btn_at(e.pos())
            if hit is not None and hit[1] in _TIPS:
                _show_tip(tr(_TIPS[hit[1]]), e.globalPos(), self.viewport(), 0)
                return True
            at = self._hit(e.pos())
            rel = self._erel.get(at) if at is not None else None
            if rel is not None and rel.translated(self._cell_rect(at).topLeft()).contains(e.pos()):
                _show_tip(_explicit_tip(), e.globalPos(), self.viewport(), 0)
                return True
        return super().viewportEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        if self._btn_at(e.position().toPoint()) is not None:
            self.mousePressEvent(e)
            return
        pos = self._hit(e.position().toPoint())
        if pos is not None:
            self.play.emit(self._entry(pos))


class ListHeader(QWidget):
    _GRAB = 5

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(30)
        self.setMouseTracking(True)
        self._drag = None
        self._hot = None
        _HEADERS.add(self)

    def _edges(self) -> list:
        widths, lefts = _geometry(self.width())
        vis = [i for i in range(4) if widths[i] > 0]
        return [(a, b, lefts[b]) for a, b in zip(vis, vis[1:])]

    def _edge_at(self, x: int):
        for a, b, edge in self._edges():
            if abs(x - edge) <= self._GRAB:
                return (a, b, edge)
        return None

    def mousePressEvent(self, e):
        hit = self._edge_at(int(e.position().x())) if e.button() == Qt.LeftButton else None
        if hit is None:
            super().mousePressEvent(e)
            return
        a, b, _edge = hit
        widths, _lefts = _geometry(self.width())
        avail = max(1, self.width() - 2 * _COL_PAD - _COL_DUR)
        base = list(_COL_FRAC or _DEFAULT_FRACS)
        vis = [i for i in range(4) if widths[i] > 0]
        for i in vis:
            base[i] = widths[i] / avail
        self._drag = (a, b, int(e.position().x()), widths, base, vis, avail)
        self._hot = a
        self.update()

    def mouseMoveEvent(self, e):
        x = int(e.position().x())
        if self._drag is None:
            hit = self._edge_at(x)
            hot = hit[0] if hit else None
            if hot != self._hot:
                self._hot = hot
                self.update()
            self.setCursor(Qt.CursorShape.SplitHCursor if hit else Qt.CursorShape.ArrowCursor)
            return
        a, b, x0, widths, base, vis, avail = self._drag
        total = widths[a] + widths[b]
        if total < _COL_MIN[a] + _COL_MIN[b]:
            return
        wa = max(_COL_MIN[a], min(total - _COL_MIN[b], widths[a] + x - x0))
        new = list(widths)
        new[a], new[b] = (wa, total - wa)
        fracs = list(base)
        for i in vis:
            fracs[i] = max(new[i], 1) / avail
        _set_col_fracs(fracs)

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            apply_settings(column_fracs=list(_COL_FRAC) if _COL_FRAC else None)
            self.update()
            return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self._edge_at(int(e.position().x())) is not None:
            self._drag = None
            _set_col_fracs(None, persist=True)
            return
        super().mouseDoubleClickEvent(e)

    def leaveEvent(self, e):
        if self._drag is None:
            self._hot = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.update()
        super().leaveEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        f = QFont(self.font())
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(_dim(0.5))
        heads = [tr('music.col_title'), tr('music.col_artist'), tr('music.col_album'), tr('music.col_quality'), tr('music.col_time')]
        for i, ((x, w), t) in enumerate(zip(_columns(self.width()), heads, strict=True)):
            if w:
                p.drawText(QRect(x, 0, w - 12, self.height()), Qt.AlignVCenter | (Qt.AlignRight if i == 4 else Qt.AlignLeft), t)
        if self._hot is not None or self._drag is not None:
            for a, _b, edge in self._edges():
                active = a == self._hot
                p.setPen(QPen(_dim(0.55 if self._drag is not None else 0.35) if active else _dim(0.12), 1))
                p.drawLine(edge, 6, edge, self.height() - 6)
        p.setPen(_dim(0.12))
        p.drawLine(16, self.height() - 1, self.width() - 16, self.height() - 1)


class SongSwitch(QWidget):
    play, add, download, remove, hover, remove_many = (Signal(object), Signal(object), Signal(object), Signal(object), Signal(object), Signal(list))

    def __init__(self, removable=False, parent=None):
        super().__init__(parent)
        self._data, self._grid, self._busy, self._playing = ([], False, False, None)
        self._dirty = [False, False]
        page = QWidget()
        lv = QVBoxLayout(page)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(0)
        lv.addWidget(ListHeader(page))
        self.list = SongList(removable, page)
        lv.addWidget(self.list, 1)
        self.tiles = SongGrid(removable)
        self._stack = QStackedWidget(self)
        self._stack.addWidget(page)
        self._stack.addWidget(self.tiles)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self._stack)
        for view in (self.list, self.tiles):
            for name in ('play', 'add', 'download', 'remove', 'remove_many'):
                getattr(view, name).connect(getattr(self, name))
        self.list.hover.connect(self.hover)
        self.tiles.hovered.connect(self.hover)

    @property
    def playing_key(self):
        return self._playing

    @playing_key.setter
    def playing_key(self, key) -> None:
        self._playing = self.list.playing_key = self.tiles.playing_key = key

    def _view(self):
        return self.tiles if self._grid else self.list

    def _fill(self) -> None:
        view = self._view()
        view.set_songs(self._data)
        view.set_playing(self._playing)
        self._dirty[int(self._grid)] = False

    def viewport(self):
        return self._view().viewport()

    def songs(self) -> list:
        return list(self._data)

    def count(self) -> int:
        return len(self._data)

    def set_songs(self, songs: list) -> None:
        self._data = list(songs)
        self._dirty[int(not self._grid)] = True
        self._fill()

    def add_songs(self, songs: list) -> None:
        self._data.extend(songs)
        self._dirty[int(not self._grid)] = True
        self._view().add_songs(songs)

    def clear(self) -> None:
        self._data = []
        self._dirty = [False, False]
        self.list.clear()
        self.tiles.clear()

    def set_playing(self, key) -> None:
        self._playing = key
        self.list.set_playing(key)
        self.tiles.set_playing(key)

    def set_grid(self, on: bool) -> None:
        if on == self._grid:
            return
        self._grid = on
        if self._busy:
            return
        if self.isVisible() and self._data and not _reduced_motion():
            self._busy = True
            (self.list if on else self.tiles).play_wave(False, self._swap, 130)
        else:
            self._show()

    def _show(self) -> None:
        self._stack.setCurrentIndex(int(self._grid))
        if self._dirty[int(self._grid)]:
            self._fill()

    def _swap(self) -> None:
        self._busy = False
        self._show()
        view = self._view()
        view.play_wave(True)


_PLC_DIR = os.path.join(_paths.app_data_dir, 'music_covers')
_PLC_FILE = os.path.join(_PLC_DIR, 'pl_covers.json')


def _plc_load() -> dict:
    try:
        with open(_PLC_FILE, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


_PLC = _plc_load()


def _plc_set(pid, url) -> None:
    if url:
        _PLC[pid] = url
    else:
        _PLC.pop(pid, None)
    with suppress(OSError):
        os.makedirs(_PLC_DIR, exist_ok=True)
        with open(_PLC_FILE, 'w', encoding='utf-8') as f:
            json.dump(_PLC, f)


def _auto_cover(pl):
    return next((s.cover_url for s in pl.songs if s.cover_url), None)


def _pl_cover_url(pl):
    return _PLC.get(pl.id) or _auto_cover(pl)


class PlaylistGrid(_Ticker, _CoverGrid):
    open, play, rename, delete = (Signal(str), Signal(str), Signal(str), Signal(str))
    _HOVER_CURSOR = Qt.CursorShape.PointingHandCursor

    def __init__(self, parent=None):
        super().__init__('id', 'name', parent)
        self._tick_init()
        self._tooltip_fn = lambda pl: f'{pl.name} · {_n_songs(len(pl.songs))}'
        self.context_requested.connect(self._menu)

    def set_playlists(self, pls: list) -> None:
        self.set_entries(pls)

    def _on_play_button(self, pos: int, point: QPoint) -> bool:
        return pos == self._hover and self.play_rect(self._cell_rect(pos)).contains(point)

    def mouseReleaseEvent(self, e) -> None:
        pt = e.position().toPoint()
        pos = self._hit(pt) if e.button() == Qt.LeftButton else None
        if pos is not None and self._on_play_button(pos, pt):
            self._pressed = None
            self.play.emit(self._entry(pos).id)
            return
        super().mouseReleaseEvent(e)
        if pos is not None:
            self.open.emit(self._entry(pos).id)

    def play_rect(self, r: QRect) -> QRect:
        return QRect(r.x() + 6 + (self.cover_px - 38) // 2, r.y() + 6 + (self.cover_px - 38) // 2, 38, 38)

    def _src(self, pos: int) -> str:
        return _pl_cover_url(self._entry(pos)) or ''

    def _paint_card(self, p: QPainter, pos: int, cell: QRect) -> None:
        pl = self._entry(pos)
        hover = pos == self._hover
        cp = self.cover_px
        p.save()
        self._paint_art(p, pos, cell, 100, hover)
        if hover:
            c = self.play_rect(cell)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255))
            p.drawEllipse(c)
            p.drawPixmap(c.x() + 9, c.y() + 9, icon_pm('Play', '#111111', 20))
        _draw_scroll(p, QRect(cell.x() + 6, cell.y() + cp + 14, cp, 22), pl.name, _font(14, QFont.DemiBold), _fg(), self.tick_for((pos, 0)) if hover else -1)
        p.setFont(_font(12))
        p.setPen(_dim(0.55))
        p.drawText(QRect(cell.x() + 6, cell.y() + cp + 36, cp, 20), Qt.AlignVCenter, _n_songs(len(pl.songs)))
        p.restore()

    def _menu(self, playlist, global_pos) -> None:
        m = RoundMenu(parent=self)
        m.addAction(Action(FluentIcon.PLAY, tr('music.play'), triggered=lambda: self.play.emit(playlist.id)))
        m.addAction(Action(FluentIcon.EDIT, tr('music.rename'), triggered=lambda: self.rename.emit(playlist.id)))
        m.addAction(Action(FluentIcon.DELETE, tr('music.delete'), triggered=lambda: self.delete.emit(playlist.id)))
        url = _pl_cover_url(playlist)
        if url:
            m.addAction(Action(FluentIcon.ZOOM_IN, tr('music.view_cover'), triggered=lambda: _preview_cover(self, url, playlist.name)))
        m.exec(global_pos)


class _Tile(QWidget):
    clicked = Signal(object)

    def __init__(self, song, parent=None):
        super().__init__(parent)
        self.url, self.on, self._over = (song.cover_url, False, False)
        self.setFixedSize(66, 66)
        self.setCursor(Qt.PointingHandCursor)
        cv = Cover(58, 8, self)
        cv.move(4, 4)
        cv.setAttribute(Qt.WA_TransparentForMouseEvents)
        cv.set_url(self.url)
        name = (getattr(song, 'album', '') or song.song_name or '').strip()
        self._tip = f'{name} · {song.singers}' if song.singers else name
        register_theme_refresh(self, self.update)

    def enterEvent(self, e):
        self._over = True
        self.update()
        _show_tip(self._tip, QCursor.pos() + QPoint(0, 22), self)

    def leaveEvent(self, e):
        self._over = False
        self.update()
        _hide_tip()

    def paintEvent(self, _):
        if not (self.on or self._over):
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = themeColor() if self.on else _fg()
        if not self.on:
            c.setAlphaF(0.35)
        p.setPen(QPen(c, 3 if self.on else 2))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5), 10, 10)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.url)


class _Tiles(QWidget):
    def __init__(self, tiles, parent=None):
        super().__init__(parent)
        for i, t in enumerate(tiles):
            t.setParent(self)
            t.move(i * 74, 4)
            t.show()
        self.setFixedSize(max(1, len(tiles) * 74 - 8), 74)


class _HScroll(QScrollArea):
    def wheelEvent(self, e):
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - (e.angleDelta().y() or e.angleDelta().x()))
        e.accept()


class _Chip(QPushButton):
    def __init__(self, icon, text, flat=False, parent=None):
        super().__init__(text, parent)
        self._ic, self._flat = (icon, flat)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(34)
        self.setFocusPolicy(Qt.NoFocus)
        self.setIconSize(QSize(16, 16))
        f = _font(14)
        self.setFont(f)
        self.setMinimumWidth(QFontMetrics(f).horizontalAdvance(text) + 56)
        register_theme_refresh(self, self.update)

    def reset(self) -> None:
        self.setDown(False)
        self.update()

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _):
        over = self.isEnabled() and self.rect().contains(self.mapFromGlobal(QCursor.pos()))
        down = over and self.isDown()
        fg = _fg()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        fill = QColor(fg)
        fill.setAlphaF(0.2 if down else 0.13 if over else 0.0 if self._flat else 0.07)
        line = QColor(fg)
        line.setAlphaF(0 if self._flat else 0.14)
        p.setPen(QPen(line, 1))
        p.setBrush(fill)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 7, 7)
        fm = self.fontMetrics()
        w = 16 + 8 + fm.horizontalAdvance(self.text())
        x = (self.width() - w) // 2
        p.drawPixmap(x, (self.height() - 16) // 2, self._ic.icon(color=fg).pixmap(16, 16))
        p.setFont(self.font())
        p.setPen(fg)
        p.drawText(QRect(x + 24, 0, w, self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.text())


class EditPlaylistDialog(MessageBoxBase):
    def __init__(self, pl, parent=None):
        super().__init__(parent)
        self._auto = _auto_cover(pl)
        self.url = _pl_cover_url(pl)
        seen, songs = (set(), [])
        for s in pl.songs:
            if s.cover_url and s.cover_url not in seen:
                seen.add(s.cover_url)
                songs.append(s)
        self.viewLayout.setSpacing(12)
        self.viewLayout.addWidget(SubtitleLabel(tr('music.edit_playlist', 'Edit playlist'), self))
        top = QHBoxLayout()
        top.setSpacing(18)
        self.preview = Cover(104, 10, self)
        self.preview.set_url(self.url)
        top.addWidget(self.preview, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(8)
        col.addWidget(CaptionLabel(tr('music.playlist_name', 'Name'), self))
        self.edit = LineEdit(self)
        self.edit.setPlaceholderText(tr('music.playlist_name_placeholder'))
        self.edit.setText(pl.name)
        self.edit.setClearButtonEnabled(True)
        self.edit.returnPressed.connect(self.yesButton.click)
        col.addWidget(self.edit)
        row = QHBoxLayout()
        row.setSpacing(8)
        self._btns = []
        for flat, icon, text, slot in ((False, FluentIcon.PHOTO, tr('music.upload_photo', 'Upload photo'), self._custom), (True, FluentIcon.CANCEL, tr('music.reset', 'Reset'), lambda: self._select(self._auto))):
            b = _Chip(icon, text, flat, self)
            b.clicked.connect(slot)
            self._btns.append(b)
            row.addWidget(b)
        row.addStretch(1)
        col.addLayout(row)
        col.addStretch(1)
        top.addLayout(col, 1)
        self.viewLayout.addLayout(top)
        self._tiles = [_Tile(s) for s in songs]
        if self._tiles:
            self.viewLayout.addWidget(CaptionLabel(tr('music.cover_from_albums', 'Or pick from your albums'), self))
            for t in self._tiles:
                t.clicked.connect(self._select)
            sc = _HScroll(self)
            sc.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            sc.setStyleSheet('QScrollArea{background:transparent;border:none;}')
            sc.setFixedHeight(92)
            box = _Tiles(self._tiles)
            box.setStyleSheet('background:transparent;')
            sc.setWidget(box)
            self.viewLayout.addWidget(sc)
        self.widget.setMinimumWidth(540)
        if parent is not None:
            self.widget.setMaximumHeight(max(260, parent.height() - 24))
        self._select(self.url)

    def _select(self, url):
        self.url = url
        self.preview.set_url(url)
        for t in self._tiles:
            t.on = t.url == url
            t.update()

    def _custom(self):
        path, _ = QFileDialog.getOpenFileName(self, tr('music.custom_photo', 'Custom photo'), '', tr('music.image_files') + ' (*.png *.jpg *.jpeg *.webp *.bmp)')
        for b in self._btns:
            b.reset()
        if path:
            self._select(path)

    def text(self) -> str:
        return self.edit.text().strip()


class _ArtistRow(QWidget):
    def __init__(self, name: str, sub: str, url, buttons: list, parent, rank: int=0, frac: float=0.0, pinned: bool=False, h: int=48, stat: str=''):
        super().__init__(parent)
        self.nav_key, self.handle, self._over, self._frac, self._pinned = (name, None, False, frac, pinned)
        self.setFixedHeight(h)
        big = h > 56
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 6, 8, 8 if big else 6)
        row.setSpacing(12)
        if rank:
            from .settings_page import _DragHandle
            self.handle = _DragHandle(self)
            row.addWidget(self.handle)
            number = CaptionLabel(str(rank), self)
            number.setFixedWidth(22)
            number.setAlignment(Qt.AlignCenter)
            row.addWidget(number)
        size = h - (22 if big else 12)
        self.cover = Cover(size, size // 2, self)
        self.cover.setFixedSize(size, size)
        if url:
            self.cover.set_url(url)
        row.addWidget(self.cover)
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addStretch(1)
        title = ElidedLabel(16 if big else 14, QFont.DemiBold, _fg, self)
        title.setText(name)
        text.addWidget(title)
        if sub:
            info = ElidedLabel(12 if big else 11, color=lambda: _dim(0.55), parent=self)
            info.setText(sub)
            text.addWidget(info)
        text.addStretch(1)
        row.addLayout(text, 1)
        if stat:
            box = QVBoxLayout()
            box.setSpacing(2)
            box.addStretch(1)
            for label in (StrongBodyLabel(stat, self), CaptionLabel(_plays_word(int(stat)), self)):
                label.setFixedWidth(64)
                label.setAlignment(Qt.AlignHCenter)
                box.addWidget(label)
            box.addStretch(1)
            row.addLayout(box)
        for button in buttons:
            button.setParent(self)
            button.setFixedSize(36, 36)
            row.addWidget(button)

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        r = QRectF(self.rect())
        p.setBrush(_dim(0.1 if self._over else 0.05))
        p.drawRoundedRect(r, 12, 12)
        c = QColor(themeColor())
        if self._pinned:
            c.setAlpha(34)
            p.setBrush(c)
            p.drawRoundedRect(r, 12, 12)

    def enterEvent(self, e) -> None:
        super().enterEvent(e)
        self._over = True
        self.update()

    def leaveEvent(self, e) -> None:
        super().leaveEvent(e)
        self._over = False
        self.update()

    def set_art(self, hit) -> None:
        if _alive(self) and hit and hit.get('cover_url'):
            self.cover.set_url(hit['cover_url'])

    def handle_reset(self) -> None:
        if self.handle is not None:
            self.handle.reset()


class _AlgorithmPage(SmoothScrollArea):
    def __init__(self, taste: dict, changed, back, parent=None):
        super().__init__(parent)
        self._taste, self._changed = (taste, changed)
        self._reorder, self._shown, self.dirty = (None, [], False)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.enableTransparentBackground()
        host = QWidget()
        host.setObjectName('algoHost')
        host.setStyleSheet('QWidget#algoHost{background:transparent;}')
        self.setWidget(host)
        outer = QHBoxLayout(host)
        outer.setContentsMargins(0, 8, 8, 16)
        page = QWidget(host)
        outer.addWidget(page)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 12, 0)
        head.setSpacing(12)
        leave = TransparentToolButton(FluentIcon.RETURN, host)
        _live_tip(leave, lambda: tr('music.back'))
        leave.clicked.connect(lambda *_: back())
        head.addWidget(leave)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(SubtitleLabel(tr('music.algorithm', 'Customize algorithm'), host))
        titles.addWidget(CaptionLabel(tr('music.algorithm_auto', 'Ranks itself as you listen. Drag to pin an artist in place.'), host))
        head.addLayout(titles, 1)
        reset = PushButton(FluentIcon.SYNC, tr('music.reset', 'Reset'), host)
        reset.clicked.connect(lambda *_: self._reset())
        head.addWidget(reset)
        lay.addLayout(head)
        self._body = QBoxLayout(QBoxLayout.LeftToRight)
        self._body.setSpacing(24)
        lay.addLayout(self._body)
        lay.addStretch(1)
        columns = []
        for stretch in (5, 4):
            box = QWidget(page)
            column = QVBoxLayout(box)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(10)
            column.setAlignment(Qt.AlignTop)
            self._body.addWidget(box, stretch, Qt.AlignTop)
            columns.append(column)
        left, side = columns
        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(StrongBodyLabel(tr('music.your_artists'), host))
        self._stats = CaptionLabel('', host)
        bar.addWidget(self._stats)
        bar.addStretch(1)
        self._unpin_all = TransparentPushButton(FluentIcon.UNPIN, tr('music.unpin_all', 'Unpin all'), host)
        self._unpin_all.clicked.connect(lambda *_: self._save([], self._state()[1]))
        self._restore = TransparentPushButton(FluentIcon.HISTORY, '', host)
        self._restore.clicked.connect(lambda *_: self._save(self._state()[0], set()))
        bar.addWidget(self._unpin_all)
        bar.addWidget(self._restore)
        left.addLayout(bar)
        self._list = QWidget(host)
        self._rows = QVBoxLayout(self._list)
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(8)
        left.addWidget(self._list)
        self._empty = CaptionLabel(tr('music.algorithm_need', 'Play 2 songs by an artist, or add one by search.'), host)
        self._empty.setWordWrap(True)
        left.addWidget(self._empty)
        self.search = SearchLineEdit(host)
        self.search.setFixedHeight(40)
        self.search.setPlaceholderText(tr('music.algorithm_search_any', 'Search an artist'))
        side.addWidget(self.search)
        self._heading = StrongBodyLabel('', host)
        side.addWidget(self._heading)
        self._hits = QGridLayout()
        self._hits.setSpacing(8)
        self._hits.setColumnStretch(0, 1)
        self._hits.setColumnStretch(1, 1)
        side.addLayout(self._hits)
        self._debounce = QTimer(self, singleShot=True, interval=350, timeout=self._find)
        self.search.textChanged.connect(lambda _: self._debounce.start())
        self.search.returnPressed.connect(self._find)
        self.search.searchSignal.connect(lambda _: self._find())

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._body.setDirection(QBoxLayout.LeftToRight if self.width() >= 760 else QBoxLayout.TopToBottom)

    def _names(self) -> list:
        return [row.nav_key for row in self._reorder.cards()] if self._reorder else []

    @staticmethod
    def _clear(layout) -> None:
        while layout.count():
            w = layout.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()

    @staticmethod
    def _button(icon, tip: str, slot) -> QWidget:
        button = TransparentToolButton(icon)
        button.setToolTip(tip)
        button.clicked.connect(lambda *_: slot())
        return button

    @staticmethod
    def _art(row) -> None:
        submit(_artist_hit, args=(row.nav_key,), on_done=row.set_art, on_error=lambda _e: None)

    def load(self, animate: bool=True) -> None:
        from .settings_page import _SectionReorder
        ranked = _artist_rank(self._taste)[:30]
        if self._reorder is not None:
            self._reorder._settle()
            self._reorder.deleteLater()
        self._clear(self._rows)
        self._shown = [r['name'] for r in ranked]
        self._reorder = _SectionReorder(self._list, self._dragged, self._rows, self)
        top = max((r['plays'] for r in ranked), default=0)
        pins = sum(bool(r['pinned']) for r in ranked)
        blocked = len(self._taste.get('blocked') or [])
        self._stats.setText(f"{len(ranked)} · {pins} {tr('music.pinned', 'Pinned').lower()}")
        self._unpin_all.setVisible(bool(pins))
        self._restore.setText(f"{tr('music.restore', 'Restore')} ({blocked})")
        self._restore.setVisible(bool(blocked))
        for i, info in enumerate(ranked):
            name, pinned = info['name'], info['pinned']
            parts = [tr('music.pinned', 'Pinned')] if pinned else []
            if info['plays']:
                parts.append(_n_songs(info['songs']))
            buttons = []
            if i or not pinned:
                buttons.append(self._button(FluentIcon.UP if pinned else FluentIcon.PIN, tr('music.to_top', 'Move to top') if pinned else tr('music.pin', 'Pin to top'), partial(self._add, name)))
            if pinned:
                buttons.append(self._button(FluentIcon.UNPIN, tr('music.unpin', 'Unpin'), partial(self._unpin, name)))
            buttons.append(self._button(FluentIcon.CLOSE, tr('music.remove'), partial(self._remove, name)))
            row = _ArtistRow(name, ' · '.join(parts), None, buttons, self._list, i + 1, info['plays'] / top if top else 0.0, bool(pinned), 72, str(info['plays']) if info['plays'] else '')
            row.handle.grabbed.connect(lambda pos, r=row, o=self._reorder: o.begin(r, pos))
            self._reorder.register(row)
            self._rows.addWidget(row)
            row.show()
            self._art(row)
            if animate:
                _stagger_in(row, i)
        self._empty.setVisible(not ranked)
        self._find(animate)

    def _save(self, order: list, blocked: set) -> None:
        self._taste['order'], self._taste['blocked'] = (order, sorted(blocked))
        self.dirty = True
        self._changed()
        QTimer.singleShot(220, self, lambda: self.load(False))

    def _state(self) -> tuple:
        return (list(self._taste.get('order') or []), set(self._taste.get('blocked') or []))

    def _dragged(self) -> None:
        names, old = (self._names(), self._shown)
        moved = next((n for n in names if [x for x in names if x != n] == [x for x in old if x != n] and names.index(n) != old.index(n)), None)
        if moved is None:
            return
        order, blocked = self._state()
        pins = {n.casefold() for n in order} | {moved.casefold()}
        last = max(i for i, n in enumerate(names) if n.casefold() in pins)
        self._save(names[:last + 1], blocked)

    def _unpin(self, name: str) -> None:
        order, blocked = self._state()
        self._save([n for n in order if n.casefold() != name.casefold()], blocked)

    def _remove(self, name: str) -> None:
        order, blocked = self._state()
        key = name.casefold()
        self._save([n for n in order if n.casefold() != key], blocked | {key})

    def _add(self, name: str) -> None:
        order, blocked = self._state()
        key = name.casefold()
        self.search.clear()
        self._save([name] + [n for n in order if n.casefold() != key], blocked - {key})

    def _reset(self) -> None:
        self._save([], set())

    def _find(self, animate: bool=True) -> None:
        self._debounce.stop()
        query = self.search.text().strip()
        if not query:
            return self._suggest(tr('music.heard_once', 'Heard once'), [{'name': n} for n in _curious_artists(self._taste, 6)], animate)
        submit(ytmusic.search_artists, args=(query, 10), on_done=partial(self._found, query), on_error=lambda _e: None)

    def _found(self, query: str, hits: list) -> None:
        if not _alive(self) or query != self.search.text().strip():
            return
        have = {n.casefold() for n in self._shown}
        self._suggest(tr('music.results', 'Results'), [h for h in hits if h['name'].casefold() not in have][:6], True)

    def _suggest(self, heading: str, hits: list, animate: bool) -> None:
        self._clear(self._hits)
        self._heading.setText(heading)
        query = self.search.text().strip().casefold()
        self._heading.setVisible(bool(hits or query))
        for i, hit in enumerate(hits):
            row = _ArtistRow(hit['name'], '', hit.get('cover_url'), [self._button(FluentIcon.ADD, tr('music.add', 'Add'), partial(self._add, hit['name']))], self.widget(), h=64)
            self._hits.addWidget(row, i // 2, i % 2)
            if not hit.get('cover_url'):
                self._art(row)
            if animate:
                _stagger_in(row, i)
        if not hits and query:
            self._hits.addWidget(CaptionLabel(tr('music.algorithm_none', 'No new artists found.'), self.widget()), 0, 0, 1, 2)


class NameDialog(MessageBoxBase):
    def __init__(self, title: str, text: str='', parent=None):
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


def _t(key: str, fallback: str) -> str:
    v = tr(key)
    return v if v and v != key else fallback


def _audio_info(song, meta_kbps: int=0) -> str:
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
        parts.append(f'{(sr / 1000 if sr > 1000 else sr):g} kHz')
    ch = int(num('channels', 'channel', 'nchannels'))
    if ch:
        parts.append({1: 'Mono', 2: 'Stereo'}.get(ch, f'{ch} ch'))
    return ' • '.join((p for p in parts if p))


class _BarCover(Cover):
    def __init__(self, size: int, parent=None):
        super().__init__(size, 0, parent)
        self._t = 0.0
        self._ani = QVariantAnimation(self, valueChanged=self._set_t, easingCurve=QEasingCurve.OutQuad)

    def _set_t(self, v) -> None:
        self._t = float(v)
        self.update()

    def _go(self, end: float) -> None:
        self._ani.stop()
        self._ani.setDuration(0 if _reduced_motion() else 140)
        self._ani.setStartValue(self._t)
        self._ani.setEndValue(end)
        self._ani.start()

    def enterEvent(self, e):
        self._go(1.0)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._go(0.0)
        super().leaveEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._t < 0.01:
            return
        p = QPainter(self)
        p.setOpacity(self._t)
        p.fillRect(self.rect(), QColor(0, 0, 0, 110))
        p.drawPixmap((self.width() - 26) // 2, (self.height() - 26) // 2, icon_pm('m_lyrics', '#FFFFFF', 26))


class PlayBar(QWidget):
    open_playing = Signal(int)
    add_requested = Signal()
    artist_requested = Signal(str)
    mini_requested = Signal()
    cast_requested = Signal()

    def __init__(self, player: MusicPreviewPlayer, parent=None):
        super().__init__(parent)
        self.player, self._song, self._meta_kbps = (player, None, 0)
        self._color, self._dark = (QColor('#1e2a3a'), QColor('#1e2a3a'))
        self._ani = QVariantAnimation(self, duration=250, valueChanged=self._set_color)
        self.setFixedHeight(_BAR_H)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 24, 0)
        lay.setSpacing(0)
        left = ClickWidget(self)
        _live_tip(left, lambda: tr('music.now_playing', 'Now playing'))
        left.clicked.connect(lambda: self.open_playing.emit(0))
        ll = QHBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(16)
        self.cover = _BarCover(_BAR_H, left)
        ll.addWidget(self.cover)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.title = ElidedLabel(16, QFont.DemiBold, parent=left)
        self.artist = ArtistLabel(14, color=QColor(255, 255, 255, 240), parent=left)
        self.artist.clicked.connect(self.artist_requested)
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
        _live_tip(self.b_shuffle, lambda: tr('music.shuffle', 'Shuffle'))
        _live_tip(self.b_prev, lambda: tr('music.previous', 'Previous'))
        _live_tip(self.b_play, lambda: tr('music.play', 'Play'))
        _live_tip(self.b_next, lambda: tr('music.next', 'Next'))
        for b in (self.b_shuffle, self.b_prev, self.b_play, self.b_next, self.b_repeat):
            row.addWidget(b)
        row.addStretch(1)
        mid.addLayout(row)
        prog = QHBoxLayout()
        prog.setSpacing(12)
        self.t_cur, self.t_tot = (CaptionLabel('0:00', self), CaptionLabel('0:00', self))
        for t in (self.t_cur, self.t_tot):
            t.setStyleSheet('color:rgba(255,255,255,240);background:transparent;font-size:13px;')
            t.setFixedWidth(46)
        self.t_cur.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.seek = HollowSlider(self)
        self.seek.setRange(0, 0)
        _live_tip(self.seek, lambda: tr('music.seek', 'Seek'))
        prog.addWidget(self.t_cur)
        prog.addWidget(self.seek, 1)
        prog.addWidget(self.t_tot)
        mid.addLayout(prog)
        lay.addLayout(mid, 5)
        right = QHBoxLayout()
        right.setSpacing(4)
        right.addStretch(1)
        self.b_add = IconButton('m_pladd', 42, 24)
        _live_tip(self.b_add, lambda: tr('music.add_to_playlist', 'Add to playlist'))
        self.b_queue = IconButton('m_queue', 42, 24)
        _live_tip(self.b_queue, lambda: tr('music.queue', 'Queue'))
        self.b_mini = IconButton('m_mini', 42, 24)
        _live_tip(self.b_mini, lambda: tr('music.mini_player', 'Mini player'))
        self.b_vol = IconButton('m_volup', 42, 24)
        _live_tip(self.b_vol, lambda: tr('music.mute', 'Mute'))
        self.vol = HollowSlider(self)
        self.vol.setRange(0, 100)
        _live_tip(self.vol, lambda: tr('music.volume', 'Volume'))
        self.vol.setValue(int(player.volume * 100))
        self.vol.setFixedWidth(110)
        self._left = left
        self.b_speed = IconButton('m_speed', 42, 24)
        _live_tip(self.b_speed, lambda: tr('music.speed', 'Speed'))
        self.b_cast = IconButton('m_cast', 42, 24)
        _live_tip(self.b_cast, lambda: tr('music.cast', 'Cast'))
        self._speed_pop = SpeedPopup(player, self)
        for w in (self.b_add, self.b_speed, self.b_cast, self.b_queue, self.b_mini, self.b_vol, self.vol):
            right.addWidget(w)
        lay.addLayout(right, 3)
        self._btns = [self.b_shuffle, self.b_prev, self.b_next, self.b_repeat, self.b_add, self.b_cast, self.b_queue, self.b_mini, self.b_vol, self.b_speed]
        self.b_cast.clicked.connect(self.cast_requested)
        self.b_speed.clicked.connect(lambda: self._speed_pop.open_at(self.b_speed))
        self.b_play.clicked.connect(self._play_clicked)
        self.b_prev.clicked.connect(player.previous)
        self.b_next.clicked.connect(player.next)
        self.b_shuffle.toggled.connect(player.set_shuffle)
        self.b_repeat.clicked.connect(player.cycle_repeat)
        player.repeat_changed.connect(self._sync_repeat)
        self.b_add.clicked.connect(self.add_requested)
        self.b_queue.clicked.connect(lambda: self.open_playing.emit(1))
        self.b_mini.clicked.connect(self.mini_requested)
        self.b_vol.clicked.connect(self._mute)
        self.vol.valueChanged.connect(self._volume)
        self.seek.sliderMoved.connect(lambda v: self.t_cur.setText(_format_ms(v)))
        self.seek.seeked.connect(self._seek_to)
        player.state_changed.connect(self._state)
        player.position_changed.connect(self._pos)
        player.duration_changed.connect(self._dur)
        player.meta_changed.connect(self._on_meta)
        self._apply_accent(self._color)
        self.set_song(None)
        self._state('playing' if player.is_playing else '')
        self.apply_customization()

    def apply_customization(self) -> None:
        s = app_settings
        cover = bool(getattr(s, 'music_bar_show_cover', True))
        info = bool(getattr(s, 'music_bar_show_info', True))
        self.cover.setVisible(cover)
        for w in (self.title, self.artist, self.detail):
            w.setVisible(info)
        self._left.setVisible(cover or info)
        for attr, widgets in (
                ('music_bar_show_shuffle', (self.b_shuffle,)),
                ('music_bar_show_repeat', (self.b_repeat,)),
                ('music_bar_show_seek', (self.t_cur, self.seek, self.t_tot)),
                ('music_bar_show_add', (self.b_add,)),
                ('music_bar_show_queue', (self.b_queue,)),
                ('music_bar_show_mini', (self.b_mini,)),
                ('music_bar_show_volume', (self.b_vol, self.vol)),
                ('music_bar_show_speed', (self.b_speed,)),
                ('music_bar_show_cast', (self.b_cast,))):
            visible = bool(getattr(s, attr, True))
            for w in widgets:
                w.setVisible(visible)
        self.updateGeometry()

    def _on_meta(self, meta) -> None:
        try:
            br = int(meta.get('bitrate') or 0)
        except (TypeError, ValueError):
            br = 0
        if br and self._song is not None and (br // 1000 != self._meta_kbps):
            self._meta_kbps = br // 1000
            self.detail.setText(_audio_info(self._song, self._meta_kbps))

    def set_song(self, song) -> None:
        self._song, self._meta_kbps = (song, 0)
        has = song is not None
        self.title.setText(song.song_name or tr('download.unknown') if has else '')
        self.title.setExplicit(bool(has) and ytmusic.is_explicit(song))
        self.artist.setText(song.singers or tr('music.unknown_artist') if has else '')
        self.detail.setText(_audio_info(song) if has else '')
        self.cover.set_song(song)

    def _apply_accent(self, c: QColor) -> None:
        self._dark, white = (_ink(c), QColor('white'))
        self.b_play.set_colors(self._dark, white)
        for b in self._btns:
            b.accent = white
            b.update()
        for sl in (self.seek, self.vol):
            sl.accent = white
            sl.update()

    def set_color(self, c: QColor, ms: int=250) -> None:
        self._apply_accent(c)
        self._ani.stop()
        if ms <= 0 or _reduced_motion():
            self._set_color(self._dark)
            return
        self._ani.setDuration(ms)
        self._ani.setEasingCurve(QEasingCurve.InOutSine)
        self._ani.setStartValue(self._color)
        self._ani.setEndValue(self._dark)
        self._ani.start()

    def _set_color(self, c) -> None:
        self._color = QColor(c)
        _TINT.set(self._color)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        g = QLinearGradient(0, 0, 0, self.height())
        g.setColorAt(0, _mix(self._color, QColor(255, 255, 255), 0.08))
        g.setColorAt(1, self._color.darker(112))
        p.fillRect(self.rect(), g)
        p.fillRect(self.rect(), _grain_brush())

    def _remote(self) -> bool:
        from ..stuff.cast_ui import get_cast_controller
        return get_cast_controller().owner == 'music'

    def _play_clicked(self) -> None:
        if self._remote():
            from ..stuff.cast_ui import get_cast_controller
            get_cast_controller().toggle_pause()
        else:
            self.player.toggle_play_pause()

    def _seek_to(self, ms: int) -> None:
        if self._remote():
            from ..stuff.cast_ui import get_cast_controller
            get_cast_controller().seek(ms)
        else:
            self.player.seek(ms)

    def cast_progress(self, pos: int, dur: int, state: str) -> None:
        if not self._remote():
            return
        if dur > 0:
            self.seek.setRange(0, max(0, dur))
            self.t_tot.setText(_format_ms(dur))
        if not self.seek.isSliderDown():
            self.seek.setValue(pos)
            self.t_cur.setText(_format_ms(pos))
        playing = state == 'playing'
        self.b_play.setIconName('m_pause' if playing else 'm_play')
        self.b_play.setToolTip(tr('music.pause' if playing else 'music.play', 'Pause' if playing else 'Play'))

    def _state(self, s) -> None:
        if self._remote():
            return
        playing = s == 'playing'
        self.b_play.setIconName('m_pause' if playing else 'm_play')
        self.b_play.setToolTip(tr('music.pause' if playing else 'music.play', 'Pause' if playing else 'Play'))

    def _pos(self, ms: int) -> None:
        if self._remote():
            return
        if not self.seek.isSliderDown():
            self.seek.setValue(ms)
            t = _format_ms(ms)
            if t != self.t_cur.text():
                self.t_cur.setText(t)

    def _dur(self, ms: int) -> None:
        if self._remote():
            return
        self.seek.setRange(0, max(0, ms))
        self.t_tot.setText(_format_ms(ms))

    def _volume(self, v: int) -> None:
        self.player.set_volume(v / 100)
        self._vol_icon(v, False)
        try:
            from ..stuff.cast_ui import get_cast_controller
            get_cast_controller().queue_volume(v)
        except Exception:
            logger.debug('cast volume sync failed', exc_info=True)
        try:
            from src.gui.pages.settings_page import get_sound_manager
            get_sound_manager().set_muted(False)
        except Exception:
            logger.debug('Could not unmute the app sounds', exc_info=True)

    def _sync_repeat(self, mode: int) -> None:
        b = self.b_repeat
        b.blockSignals(True)
        b.setChecked(mode > 0)
        b.blockSignals(False)
        b.setIconName('m_repeat_one' if mode == 2 else 'm_repeat')
        b.setToolTip(tr(('music.repeat_off', 'music.repeat_all', 'music.repeat_one')[mode]))

    def _mute(self) -> None:
        m = not self.player.is_muted
        self.player.set_muted(m)
        self._vol_icon(self.vol.value(), m)
        try:
            from src.gui.pages.settings_page import get_sound_manager
            get_sound_manager().set_muted(m)
        except Exception:
            logger.debug('Could not mute the app sounds', exc_info=True)

    def _vol_icon(self, v: int, muted: bool) -> None:
        self.b_vol.setIconName('m_volx' if muted else 'm_vol0' if v == 0 else 'm_voldown' if v < 50 else 'm_volup')
        self.b_vol.setToolTip(tr('music.unmute' if muted else 'music.mute', 'Unmute' if muted else 'Mute'))


class _MiniCover(_BarCover):
    activated = Signal()

    def __init__(self, size: int, radius: int, parent=None):
        super().__init__(size, parent)
        self._r, self._p = radius, QPoint()
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, e):
        self._p = e.globalPosition().toPoint()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if e.button() == Qt.LeftButton and (e.globalPosition().toPoint() - self._p).manhattanLength() < 5:
            self.activated.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        r, path, tail = QRectF(self.rect()), QPainterPath(), QPainterPath()
        path.addRoundedRect(r, self._r, self._r)
        tail.addRect(r.center().x(), 0, r.width() / 2, r.height())
        p.setClipPath(path.united(tail))
        p.drawPixmap(self.rect(), self.pm if not self.pm.isNull() else _ph(self.width()))
        if self._t >= 0.01:
            p.setOpacity(self._t)
            p.fillRect(self.rect(), QColor(0, 0, 0, 110))
            p.drawPixmap((self.width() - 26) // 2, (self.height() - 26) // 2, icon_pm('m_fullscreen', '#FFFFFF', 26))


class _VolPop(QWidget):
    def __init__(self, parent):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.color = QColor('#1e2a3a')
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(150, 34)
        self.slider = HollowSlider(self)
        self.slider.setRange(0, 100)
        self.slider.setFixedHeight(18)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 14, 0)
        lay.addWidget(self.slider)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(self.color)
        p.drawRoundedRect(QRectF(self.rect()), 10, 10)


class MiniPlayer(QWidget):
    restore = Signal()
    add = Signal()
    volume = Signal(int)
    _M, _R = 8, 14

    def __init__(self, player: MusicPreviewPlayer):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self._drag, self._color, self._placed = None, QColor('#1e2a3a'), False
        self._player, self._on, self._bg, self._pop = player, False, None, None
        self._ani = QVariantAnimation(self, duration=250, valueChanged=self._tint)
        self.setWindowTitle('PiraChest')
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(388, 136)
        m = self._M
        root = QHBoxLayout(self)
        root.setContentsMargins(m, m, m, m)
        root.setSpacing(0)
        self.cover = _MiniCover(120, self._R, self)
        self.title = ElidedLabel(14, QFont.DemiBold, parent=self)
        self.artist = ElidedLabel(12, color=QColor(255, 255, 255, 225), parent=self)
        self.b_pin = IconButton('m_pin', 20, 12, parent=self)
        self.b_pin.setCheckable(True)
        self.b_pin.setChecked(True)
        _live_tip(self.b_pin, lambda: tr('music.mini_on_top', 'Always on top'))
        self.b_close = IconButton('m_close', 20, 12, parent=self)
        _live_tip(self.b_close, lambda: tr('music.mini_close', 'Close mini player'))
        self.b_vol = IconButton('m_volup', 20, 13, parent=self)
        _live_tip(self.b_vol, lambda: tr('music.volume', 'Volume'))
        self.b_add = IconButton('m_pladd', 20, 13, parent=self)
        _live_tip(self.b_add, lambda: tr('music.save_to_playlist'))
        self.b_add.clicked.connect(self.add)
        self.b_shuffle = IconButton('m_shuffle', 26, 15, parent=self)
        self.b_shuffle.setCheckable(True)
        _live_tip(self.b_shuffle, lambda: tr('music.shuffle', 'Shuffle'))
        self.b_repeat = IconButton('m_repeat', 26, 15, parent=self)
        self.b_repeat.setCheckable(True)
        self.b_prev = IconButton('m_prev', 28, 16, parent=self)
        _live_tip(self.b_prev, lambda: tr('music.previous', 'Previous'))
        self.b_play = IconButton('m_play', 32, 16, parent=self)
        _live_tip(self.b_play, lambda: tr('music.play', 'Play'))
        self.b_next = IconButton('m_next', 28, 16, parent=self)
        _live_tip(self.b_next, lambda: tr('music.next', 'Next'))
        self.t_cur, self.t_tot = CaptionLabel('0:00', self), CaptionLabel('0:00', self)
        for t in (self.t_cur, self.t_tot):
            t.setStyleSheet('color:rgba(255,255,255,240);background:transparent;font-size:12px;')
            t.setFixedWidth(32)
        self.t_cur.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.t_tot.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.seek = HollowSlider(self)
        self.seek.setRange(0, 0)
        self.seek.setFixedHeight(16)
        _live_tip(self.seek, lambda: tr('music.seek', 'Seek'))
        _live_tip(self.cover, lambda: tr('music.mini_restore', 'Restore player'))
        head, ctl, prog, col = QHBoxLayout(), QHBoxLayout(), QHBoxLayout(), QVBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(0)
        for w, s in ((self.title, 1), (self.b_add, 0), (self.b_vol, 0), (self.b_pin, 0), (self.b_close, 0)):
            head.addWidget(w, s)
        ctl.setSpacing(10)
        ctl.addStretch(1)
        for w in (self.b_shuffle, self.b_prev, self.b_play, self.b_next, self.b_repeat):
            ctl.addWidget(w)
        ctl.addStretch(1)
        prog.setSpacing(10)
        prog.addWidget(self.t_cur)
        prog.addWidget(self.seek, 1)
        prog.addWidget(self.t_tot)
        col.setContentsMargins(18, 11, 12, 9)
        col.setSpacing(0)
        col.addLayout(head)
        col.addWidget(self.artist)
        col.addStretch(1)
        col.addLayout(ctl)
        col.addSpacing(2)
        col.addLayout(prog)
        root.addWidget(self.cover)
        root.addLayout(col, 1)
        self.b_prev.clicked.connect(player.previous)
        self.b_next.clicked.connect(player.next)
        self.b_play.clicked.connect(player.toggle_play_pause)
        self.b_pin.toggled.connect(self._on_top)
        self.b_close.clicked.connect(self.hide)
        self.b_vol.clicked.connect(self._vol_open)
        self.b_shuffle.toggled.connect(player.set_shuffle)
        self.b_repeat.clicked.connect(player.cycle_repeat)
        self.cover.activated.connect(self.restore)
        self.seek.sliderMoved.connect(lambda v: self.t_cur.setText(_format_ms(v)))
        self.seek.seeked.connect(player.seek)
        self.set_color(self._color)

    def set_song(self, song) -> None:
        self.cover.set_song(song)
        self.title.setText(song.song_name or tr('download.unknown') if song else '')
        self.title.setExplicit(bool(song) and ytmusic.is_explicit(song))
        self.artist.setText(song.singers or tr('music.unknown_artist') if song else '')

    def _pos(self, ms: int) -> None:
        if not self.seek.isSliderDown():
            self.seek.setValue(ms)
            t = _format_ms(ms)
            if t != self.t_cur.text():
                self.t_cur.setText(t)

    def _dur(self, ms: int) -> None:
        self.seek.setRange(0, max(0, ms))
        self.t_tot.setText(_format_ms(ms))

    def _sync_repeat(self, mode: int) -> None:
        b = self.b_repeat
        b.blockSignals(True)
        b.setChecked(mode > 0)
        b.blockSignals(False)
        b.setIconName('m_repeat_one' if mode == 2 else 'm_repeat')
        b.setToolTip(tr(('music.repeat_off', 'music.repeat_all', 'music.repeat_one')[mode]))

    def _vol_icon(self, v: int, muted: bool = False) -> None:
        self.b_vol.setIconName('m_volx' if muted else 'm_vol0' if v == 0 else 'm_voldown' if v < 50 else 'm_volup')

    def _vol_set(self, v: int) -> None:
        self._vol_icon(v)
        self.volume.emit(v)

    def _vol_open(self) -> None:
        if self._pop is None:
            self._pop = _VolPop(self)
            self._pop.slider.valueChanged.connect(self._vol_set)
        pop, sl = self._pop, self._pop.slider
        sl.blockSignals(True)
        sl.setValue(int(self._player.volume * 100))
        sl.blockSignals(False)
        pop.color = _mix(self._color, QColor('white'), 0.12)
        x = self.b_close.mapToGlobal(QPoint(self.b_close.width(), 0)).x() - pop.width()
        pop.move(x, self.b_vol.mapToGlobal(QPoint(0, self.b_vol.height() + 4)).y())
        pop.show()

    def _state(self, s) -> None:
        playing = s == 'playing'
        self.b_play.setIconName('m_pause' if playing else 'm_play')
        self.b_play.setToolTip(tr('music.pause' if playing else 'music.play', 'Pause' if playing else 'Play'))

    def _live(self, on: bool) -> None:
        if on == self._on:
            return
        self._on, p = on, self._player
        for sig, fn in ((p.song_changed, self.set_song), (p.state_changed, self._state), (p.position_changed, self._pos), (p.duration_changed, self._dur), (p.repeat_changed, self._sync_repeat)):
            (sig.connect if on else sig.disconnect)(fn)

    def hideEvent(self, e):
        self._live(False)
        super().hideEvent(e)

    def showEvent(self, e):
        super().showEvent(e)
        p = self._player
        self._live(True)
        self.set_song(p.current_song)
        self._state('playing' if p.is_playing else '')
        self._dur(p.duration or 0)
        self._pos(p.position or 0)
        self.b_shuffle.blockSignals(True)
        self.b_shuffle.setChecked(bool(p.shuffle))
        self.b_shuffle.blockSignals(False)
        self._sync_repeat(p.repeat)
        self._vol_icon(int(p.volume * 100), p.is_muted)

    def _tint(self, c) -> None:
        self._color, self._bg = QColor(c), None
        self.update()

    def set_color(self, c) -> None:
        dark = _ink(QColor(c))
        self.b_play.set_colors(dark, QColor('white'))
        self.b_close.tint = _mix(dark, QColor('white'), 0.7)
        self._ani.stop()
        if not self.isVisible() or _reduced_motion():
            return self._tint(dark)
        self._ani.setStartValue(self._color)
        self._ani.setEndValue(dark)
        self._ani.start()

    def _on_top(self, on: bool) -> None:
        visible, geo = self.isVisible(), self.geometry()
        self.setWindowFlag(Qt.WindowStaysOnTopHint, bool(on))
        if visible:
            self.show()
            self.setGeometry(geo)
            self.raise_()

    def open(self) -> None:
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        if not self._placed:
            if screen is not None:
                g = screen.availableGeometry()
                self.move(g.right() - self.width() - 16, g.bottom() - self.height() - 16)
            self._placed = True
        elif screen is not None:
            g = screen.availableGeometry()
            if not g.contains(QRect(self.pos(), self.size())):
                x = min(max(self.x(), g.left()), g.right() - self.width())
                y = min(max(self.y(), g.top()), g.bottom() - self.height())
                self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.pos()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._drag = None
        super().mouseReleaseEvent(e)

    def paintEvent(self, _):
        if self._bg is None:
            d = self.devicePixelRatioF()
            self._bg = QPixmap(self.size() * d)
            self._bg.setDevicePixelRatio(d)
            self._bg.fill(Qt.transparent)
            p = QPainter(self._bg)
            p.setRenderHint(QPainter.Antialiasing)
            m, r = self._M, self._R
            card = QRectF(self.rect()).adjusted(m, m, -m, -m)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 8))
            for i in range(m):
                p.drawRoundedRect(card.adjusted(-i, 2 - i, i, 2 + i), r + i, r + i)
            g = QLinearGradient(0, card.top(), 0, card.bottom())
            g.setColorAt(0, _mix(self._color, QColor('white'), 0.08))
            g.setColorAt(1, self._color.darker(112))
            p.setBrush(g)
            p.drawRoundedRect(card, r, r)
            clip = QPainterPath()
            clip.addRoundedRect(card, r, r)
            p.setClipPath(clip)
            p.fillRect(card, _grain_brush())
            p.end()
        QPainter(self).drawPixmap(0, 0, self._bg)


_ALIGN = {'center': Qt.AlignCenter, 'left': Qt.AlignLeft | Qt.AlignVCenter, 'right': Qt.AlignRight | Qt.AlignVCenter}

_FOCUS = ((1.0, 255), (0.8, 105), (0.72, 80), (0.66, 62), (0.62, 48))

_LEAD = 70

_FONT_EXT = ('.ttf', '.otf', '.ttc')


def _glide() -> QEasingCurve:
    c = QEasingCurve(QEasingCurve.BezierSpline)
    c.addCubicBezierSegment(QPointF(0.22, 1.0), QPointF(0.36, 1.0), QPointF(1.0, 1.0))
    return c


def _smooth(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


class _Ln:
    __slots__ = ('ms', 'text', 'words', 'y', 'h', 'cur', 'frm', 'to', 't0', 'dist', 'pm', 'pmk', 'arr', 'sts', 'msn', 'hover')

    def __init__(self, ms, text, words):
        self.ms, self.text, self.words = ms, text, words
        self.y = self.h = self.t0 = 0.0
        self.cur = self.frm = self.to = (0.66, 0.0, 0.0)
        self.dist, self.msn, self.hover = 9, -1, False
        self.pm = self.pmk = self.arr = None
        self.sts = {}


class LyricView(QWidget):
    seek = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.family = ''
        self.scale = max(0.7, min(2.0, music_settings.lyrics_font_scale or 1.0))
        self.align = music_settings.lyrics_align if music_settings.lyrics_align in _ALIGN else 'center'
        self.setMouseTracking(True)
        self._ls, self._ys, self._times, self._anim = [], [], [], []
        self._active, self._fitted, self._fi, self._maxh = -1, None, 16, 0.0
        self._free_until = self._pos = self._target = self._vel = self._tt = 0.0
        self._ref = self._cal = self._hov = None
        self._rate, self._last_ms = 1.0, -1
        self._moving = self._snap_next = self._running = self._vs = False
        self._wf = None
        self._clock = QTimer(self, timerType=Qt.PreciseTimer, timeout=self._tick)
        self.status = QLabel('', self)
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.status.setStyleSheet('color:rgba(255,255,255,150);font-size:14px;background:transparent;')
        self._set_font()

    def _set_font(self) -> None:
        f = _font(max(8, int(50 * self.scale)), QFont.Weight(700), self.family)
        f.setHintingPreference(QFont.PreferNoHinting)
        self._font, self._fm = f, QFontMetricsF(f)
        for l in self._ls:
            l.pm = l.pmk = l.arr = None
        self._fitted = None

    def _rd(self, v: float) -> float:
        d = self.devicePixelRatioF()
        return round(v * d) / d

    def _mg(self) -> tuple:
        h = self._fm.height()
        return round(h * 0.2), round(h * 0.07)

    def _cof(self, i: int) -> float:
        l = self._ls[i]
        return self._rd(l.y + l.h / 2 - self.height() * 0.46)

    def _fit(self) -> None:
        key = (self.width(), self.height(), len(self._ls))
        if key == self._fitted:
            return
        self._fitted = key
        fm = self._fm
        mx, my = self._mg()
        iw = max(1, self.width() - 40 - 2 * mx)
        y = mh = 0.0
        ys = []
        for l in self._ls:
            if l.words:
                n = len(self._arrange(l, iw))
                lh = int(n * fm.lineSpacing()) + 2 * my + 1
            else:
                lh = int(fm.boundingRect(QRectF(0, 0, iw, 1e5), int(Qt.TextWordWrap), l.text).height()) + 2 * my + 1
            l.y, l.h = y, lh
            ys.append(y)
            y += lh + 2
            mh = max(mh, lh)
        self._ys, self._maxh = ys, mh
        self._moving = False
        self._vel = 0.0
        self._pos = self._target = self._cof(max(self._active, 0)) if self._ls else 0.0

    def _arrange(self, l: _Ln, w: int) -> tuple:
        if l.arr is not None and l.arr[0] == w:
            return l.arr[1]
        fm, text = self._fm, l.text
        gap, groups, prev = fm.horizontalAdvance(' '), [], None
        for i, (_, _, a, b) in enumerate(l.words):
            if prev is None or ' ' in text[prev:a]:
                groups.append([])
            groups[-1].append((i, fm.horizontalAdvance(text[a:b])))
            prev = b
        lines, cur, x = [], [], 0.0
        for g in groups:
            width = sum(t for _, t in g)
            if cur and x + gap + width > w:
                lines.append((x, cur))
                cur, x = [], 0.0
            x += gap if cur else 0.0
            for i, t in g:
                cur.append((i, x, t))
                x += t
        lines.append((x, cur))
        l.arr, l.sts = (w, tuple(lines)), {}
        return l.arr[1]

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.status.setGeometry(0, 0, self.width(), self.height())
        self._fitted = None
        self.update()

    def paintEvent(self, e):
        if not self._ls:
            return
        self._fit()
        H, v = self.height(), self._pos
        mx, my = self._mg()
        al, vh, dpr = int(_ALIGN[self.align]), H * 0.16, self.devicePixelRatioF()
        p = QPainter(self)
        p.setRenderHints(QPainter.TextAntialiasing | QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.setFont(self._font)
        for i in range(max(0, bisect_right(self._ys, v - self._maxh) - 1), len(self._ls)):
            l = self._ls[i]
            top = l.y - v
            if top > H:
                break
            scale, alpha, act = l.cur
            if alpha < 1 or top + l.h < 0:
                continue
            edge = _smooth((top + l.h) / vh) * _smooth((H - top) / vh)
            if edge <= 0.004:
                continue
            r = QRectF(0, 0, self.width() - 40 - 2 * mx, l.h - 2 * my)
            ox = r.left() if al & int(Qt.AlignLeft) else r.right() if al & int(Qt.AlignRight) else r.center().x()
            cy = r.center().y()
            p.save()
            p.translate(20 + mx, top + my)
            if scale != 1.0:
                p.translate(ox, cy)
                p.scale(scale, scale)
                p.translate(-ox, -cy)
            if l.words and act > 0.0:
                p.setOpacity(edge)
                self._words(p, l, r, alpha, act, al)
            else:
                p.setOpacity(edge * alpha / 255)
                key = (round(r.width()), round(r.height()), al, dpr)
                if key != l.pmk:
                    pm = QPixmap(max(1, int(r.width() * dpr) + 1), max(1, int(r.height() * dpr) + 1))
                    pm.setDevicePixelRatio(dpr)
                    pm.fill(Qt.transparent)
                    q = QPainter(pm)
                    q.setRenderHints(QPainter.TextAntialiasing | QPainter.Antialiasing)
                    q.setFont(self._font)
                    if l.words:
                        self._words(q, l, r, 255.0, 0.0, al)
                    else:
                        q.setPen(QColor(255, 255, 255))
                        q.drawText(r, al | int(Qt.TextWordWrap), l.text)
                    q.end()
                    l.pm, l.pmk = pm, key
                p.drawPixmap(QPointF(0, 0), l.pm)
            p.restore()
        p.end()

    def _words(self, p, l: _Ln, r: QRectF, alpha: float, act: float, al: int) -> None:
        text, ms, words = l.text, l.msn, l.words
        lines, fm = self._arrange(l, int(r.width())), self._fm
        sts, asc = l.sts, fm.ascent()
        step, rise = fm.lineSpacing(), fm.height() * 0.07
        dim, white = alpha * (1 - 0.64 * act), QColor(255, 255, 255)
        y = r.top() + (r.height() - len(lines) * step) / 2 + (step - fm.height()) / 2 + asc
        for width, toks in lines:
            x0 = r.left() + (0 if al & int(Qt.AlignLeft) else r.width() - width if al & int(Qt.AlignRight) else (r.width() - width) / 2)
            for i, tx, tw in toks:
                s, e, a, b = words[i]
                span = max(1, e - s)
                prog = max(0.0, min(1.0, (ms - s) / span)) if act else 0.0
                bump = act * (_smooth((ms - s) / span) if ms < e else 1 - _smooth((ms - e) / 340))
                seg = text[a:b]
                if bump < 0.003:
                    white.setAlpha(int(alpha if prog >= 1 else dim))
                    p.setPen(white)
                    st = sts.get(i)
                    if st is None:
                        st = sts[i] = QStaticText(seg)
                        st.setPerformanceHint(QStaticText.AggressiveCaching)
                    p.drawStaticText(QPointF(x0 + tx, y - asc), st)
                    continue
                grow = 1 + 0.055 * bump * min(1.0, span / 1100)
                p.save()
                p.translate(x0 + tx + tw / 2, y - rise * bump)
                p.scale(grow, grow)
                p.translate(-tw / 2, 0)
                pos = QPointF(0, 0)
                white.setAlpha(int(dim))
                p.setPen(white)
                p.drawText(pos, seg)
                if prog > 0:
                    white.setAlpha(int(alpha * 0.1 * bump))
                    p.setPen(white)
                    p.drawText(QPointF(0, -2), seg)
                    p.drawText(QPointF(0, 2), seg)
                    if prog >= 1:
                        white.setAlpha(int(alpha))
                        p.setPen(white)
                    else:
                        fe = max(5.0, tw * 0.4)
                        edge = (tw + fe) * prog
                        g = QLinearGradient(edge - fe, 0, edge, 0)
                        g.setColorAt(0, QColor(255, 255, 255, int(alpha)))
                        g.setColorAt(1, QColor(255, 255, 255, 0))
                        p.setPen(QPen(QBrush(g), 1))
                    p.drawText(pos, seg)
                p.restore()
            y += step

    def eventFilter(self, o, e):
        if self._vs and e.type() == QEvent.UpdateRequest:
            self._tick()
        return False

    def _kick(self) -> None:
        s = self.screen()
        hz = s.refreshRate() if s is not None else 60.0
        fi = max(16, min(50, round(1000 / (hz if hz > 20 else 60))))
        self._fi = fi
        if not self._clock.isActive():
            self._clock.start(fi)
        elif fi != self._clock.interval() and not self._vs:
            self._clock.setInterval(fi)

    def _tick(self) -> None:
        if not self.isVisible():
            self._vs = False
            self._clock.stop()
            return
        now, w = time.monotonic(), self.window()
        if not w.isActiveWindow() or w.isMinimized():
            self._vs = False
            self._clock.stop()
            return
        i, n = self._active, len(self._times)
        ms = self._last_ms
        if self._running and self._ref:
            ms, t = self._ref
            ms += int(min(1.0, now - t) * 1000 * self._rate)
            if ms != self._last_ms:
                self._last_ms = ms
                self.set_position(ms)
                i = self._active
        if self._anim:
            keep = []
            for l in self._anim:
                k = (now - l.t0) / 0.45
                if k >= 1.0:
                    l.cur = l.to
                else:
                    e = 1 - (1 - k) ** 4
                    l.cur = tuple(a + (b - a) * e for a, b in zip(l.frm, l.to))
                    keep.append(l)
            self._anim = keep
        if self._moving:
            dt = min(0.05, now - self._tt)
            self._tt = now
            k0 = 2 / 0.3
            x = k0 * dt
            k = 1 / (1 + x + 0.48 * x * x + 0.235 * x ** 3)
            d = self._pos - self._target
            t = (self._vel + k0 * d) * dt
            self._vel = (self._vel - k0 * t) * k
            self._pos = self._target + (d + t) * k
            if abs(self._pos - self._target) < 0.05 and abs(self._vel) < 0.5:
                self._moving = False
                self._pos = self._target
        word = self._running and 0 <= i < len(self._ls) and self._ls[i].words is not None
        if self._moving or self._anim:
            self.update()
        elif word:
            l = self._ls[i]
            pad = int(self._fm.height() * 0.5)
            self.update(0, int(l.y - self._pos) - pad, self.width(), int(l.h) + 2 * pad)
        if self._moving:
            wh = self.window().windowHandle()
            if wh is not None:
                self._vs = True
                wh.requestUpdate()
                iv = 250
            else:
                self._vs = False
                iv = self._fi
        elif self._anim or word:
            self._vs = False
            iv = self._fi
        elif self._running:
            self._vs = False
            iv = max(16, min(250, int((self._times[i + 1] - ms) / max(0.25, self._rate)))) if i + 1 < n else 250
        else:
            self._vs = False
            self._clock.stop()
            return
        if iv != self._clock.interval():
            self._clock.setInterval(iv)

    def wheelEvent(self, e):
        self._free_until = time.monotonic() + 3
        self._go((self._target if self._moving else self._pos) - (e.pixelDelta().y() or e.angleDelta().y()))
        e.accept()

    def _go(self, target: float, snap: bool=False) -> None:
        if not self._ls:
            return
        self._fit()
        self._target = self._rd(min(self._cof(len(self._ls) - 1), max(self._cof(0), target)))
        if snap or _reduced_motion():
            self._moving = False
            self._pos, self._vel = self._target, 0.0
            self.update()
        elif not self._moving and self._pos != self._target:
            self._moving = True
            self._tt = time.monotonic()
            self._kick()

    def _at(self, y: float):
        v = y + self._pos
        i = bisect_right(self._ys, v) - 1
        return self._ls[i] if i >= 0 and v <= self._ls[i].y + self._ls[i].h else None

    def _hover(self, l) -> None:
        o, self._hov = self._hov, l
        if o is l:
            return
        for x, f in ((o, False), (l, True)):
            if x is not None:
                x.hover = f
                self._style(x, x.dist)
        self.setCursor(Qt.PointingHandCursor if l is not None else Qt.ArrowCursor)

    def mouseMoveEvent(self, e):
        self._hover(self._at(e.position().y()))

    def leaveEvent(self, e):
        self._hover(None)

    def mouseReleaseEvent(self, e):
        l = self._at(e.position().y()) if e.button() == Qt.LeftButton else None
        if l is not None:
            self._free_until = 0.0
            self.seek.emit(l.ms)
            self.set_position(l.ms)

    def clear(self, msg: str='') -> None:
        self._ls, self._ys, self._times, self._anim = [], [], [], []
        self._active, self._free_until, self._hov = -1, 0.0, None
        self.status.setText(msg)
        self._ref = self._cal = None
        self._moving = False
        self._snap_next = True
        self._last_ms = -1
        self._target = self._pos = self._vel = 0.0
        self._fitted = None
        self.update()

    def set_lines(self, lines: list) -> None:
        self.clear('' if lines else tr('music.no_lyrics_found'))
        self._set_font()
        for ms, text, words in lines:
            l = _Ln(ms, text, words) if words and text else _Ln(ms, text or '♪', None)
            self._ls.append(l)
            self._times.append(ms)
            self._style(l, 9, False)
        self._ref = None
        self.update()

    def _style(self, l: _Ln, dist: int, animate: bool=True) -> None:
        l.dist = dist
        scale, alpha = _FOCUS[min(dist, 4)]
        to = (scale, max(alpha, 200) if l.hover else alpha, float(dist == 0))
        if l.to == to:
            return
        l.to = to
        if animate and dist < 6 and self.isVisible() and not _reduced_motion():
            l.frm, l.t0 = l.cur, time.monotonic()
            if l not in self._anim:
                self._anim.append(l)
            self._kick()
        else:
            l.cur = to
            if l in self._anim:
                self._anim.remove(l)
            self.update()

    def restyle(self) -> None:
        self._set_font()
        for i, l in enumerate(self._ls):
            self._style(l, abs(i - self._active) if self._active >= 0 else 9, False)
        self.update()

    def set_align(self, align: str) -> None:
        self.align = align
        self.update()

    def sync(self, ms: int, rate: float) -> None:
        now, cal = (time.monotonic(), self._cal)
        if cal is None or ms < cal[0] or now - cal[1] > 3:
            self._cal, self._rate = ((ms, now), rate)
        elif now - cal[1] >= 0.5:
            self._cal = (ms, now)
        self._ref = (ms, now)
        if self.window().isActiveWindow():
            self.set_position(ms)
        if self._running and self.isVisible():
            self._kick()

    def reset_rate(self, rate: float) -> None:
        self._cal, self._rate = (None, rate)
        if self._ref:
            self._ref = (self._ref[0] + int(min(1.0, time.monotonic() - self._ref[1]) * 1000 * rate), time.monotonic())

    def run(self, on: bool) -> None:
        self._cal = None
        self._running = on
        if on and self.isVisible():
            self._kick()

    def showEvent(self, e):
        super().showEvent(e)
        wh = self.window().windowHandle()
        if wh is not None and wh is not self._wf:
            if self._wf is not None:
                self._wf.removeEventFilter(self)
            wh.installEventFilter(self)
            self._wf = wh
        if self._running or self._moving or self._anim:
            self._kick()
        _after_paint(self._resync)

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() in (QEvent.ActivationChange, QEvent.WindowStateChange):
            self._resync()

    def _resync(self) -> None:
        w = self.window()
        if not self.isVisible() or w.isMinimized() or not w.isActiveWindow():
            return
        self._free_until = 0.0
        if self._ref:
            ms, t = self._ref
            self._last_ms = ms = ms + int(min(1.0, time.monotonic() - t) * 1000 * self._rate) if self._running else ms
            self.set_position(ms)
        if self._active >= 0:
            self._center(self._active, animate=False, force=True)
        if self._running or self._moving or self._anim:
            self._kick()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._vs = False
        self._clock.stop()

    def set_position(self, ms: int) -> None:
        if not self._times:
            return
        i = bisect_right(self._times, ms) - 1
        if i >= 0 and self._ls[i].words:
            self._ls[i].msn = ms + _LEAD
        if i == self._active:
            if i < 0 and not self._moving:
                self._fit()
                if abs(self._pos - self._cof(0)) > 0.5:
                    self._center(i)
            return
        prev, self._active = self._active, i
        for j in {j for k in (prev, i) if k >= 0 for j in range(k - 4, k + 5) if 0 <= j < len(self._ls)}:
            self._style(self._ls[j], abs(j - i) if i >= 0 else 9)
        snap, self._snap_next = self._snap_next, False
        for k, l in enumerate(self._ls):
            if l.pm is not None and abs(k - i) > 10:
                l.pm = l.pmk = None
        self._center(i, animate=not snap)

    def _center(self, i: int, animate: bool=True, force: bool=False) -> None:
        if (force or time.monotonic() >= self._free_until) and self._ls:
            self._fit()
            self._go(self._cof(max(i, 0)), snap=not animate)


class _Surface(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        _TINT.changed.connect(self.update)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rad = _radius()
        c = _TINT.raised(0.06)
        c.setAlpha(248)
        p.setBrush(c)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), rad, rad)

    def mousePressEvent(self, e):
        e.accept()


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
        p.setBrush(_TINT.raised(0.06))
        p.drawRoundedRect(r, rad, rad)
        p.setPen(QPen(QColor(255, 255, 255, 190), 1.5, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r.adjusted(8, 8, -8, -8), rad - 2, rad - 2)
        p.setPen(QColor('white'))
        p.drawText(self.rect(), Qt.AlignCenter, self._text)

_POPUP_QSS = 'QLabel{color:white;background:transparent;}QLineEdit{color:white;background:rgba(255,255,255,24);border:1px solid rgba(255,255,255,30);border-radius:8px;padding:0 10px;font-size:13px;selection-background-color:rgba(255,255,255,80);}QLineEdit:focus{border-color:rgba(255,255,255,150);}QPushButton,QToolButton{color:white;background:rgba(255,255,255,28);border:none;border-radius:8px;font-size:13px;}QPushButton:hover,QToolButton:hover{background:rgba(255,255,255,52);}QPushButton:pressed,QToolButton:pressed{background:rgba(255,255,255,18);}QListWidget{background:transparent;border:none;outline:none;}QScrollBar:vertical{background:transparent;width:10px;margin:0;}QScrollBar::handle:vertical{background:rgba(255,255,255,120);border-radius:3px;min-height:24px;margin:0 4px 0 0;}QScrollBar::handle:vertical:hover,QScrollBar::handle:vertical:pressed{background:rgba(255,255,255,190);}QScrollBar:horizontal{background:transparent;height:10px;margin:0;}QScrollBar::handle:horizontal{background:rgba(255,255,255,120);border-radius:3px;min-width:24px;margin:0 0 4px 0;}QScrollBar::handle:horizontal:hover,QScrollBar::handle:horizontal:pressed{background:rgba(255,255,255,190);}QScrollBar::add-line,QScrollBar::sub-line{width:0;height:0;background:none;border:none;}QScrollBar::add-page,QScrollBar::sub-page{background:none;}QScrollBar::up-arrow,QScrollBar::down-arrow,QScrollBar::left-arrow,QScrollBar::right-arrow{width:0;height:0;background:none;}'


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
            p.setBrush(QColor(255, 255, 255, 40 if sel else 20))
            p.drawRoundedRect(r, 6, 6)
        if sel:
            p.setBrush(QColor('white'))
            p.drawRoundedRect(QRectF(r.left() + 3, r.center().y() - 8, 3, 16), 1.5, 1.5)
        tr = r.adjusted(16, 0, -10, 0)
        if custom:
            p.setFont(self._tag)
            p.setPen(QColor(255, 255, 255, 150))
            tw = QFontMetrics(self._tag).horizontalAdvance(self._tag_text)
            p.drawText(tr, Qt.AlignVCenter | Qt.AlignRight, self._tag_text)
            tr = tr.adjusted(0, 0, -(tw + 10), 0)
        font = self._font_for(fam)
        p.setFont(font)
        p.setPen(QColor('white'))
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
        self.setStyleSheet(_POPUP_QSS)
        rst = QToolButton(self)
        rst.setIcon(FluentIcon.CANCEL.icon(Theme.DARK))
        rst.setCursor(Qt.PointingHandCursor)
        rst.setFixedSize(28, 28)
        rst.setIconSize(QSize(12, 12))
        _live_tip(rst, lambda: tr('music.reset_font'))
        rst.clicked.connect(self.reset)
        title = QLabel(tr('music.font_family'), self)
        title.setStyleSheet('font-size:14px;font-weight:600;')
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(rst)
        self.search = QLineEdit(self)
        self.search.setFixedHeight(33)
        pal = self.search.palette()
        pal.setColor(pal.ColorRole.PlaceholderText, QColor(255, 255, 255, 140))
        self.search.setPalette(pal)
        self.search.setPlaceholderText(tr('music.search_fonts_placeholder'))
        self.search.textChanged.connect(lambda _: self._timer.start())
        self.preview = QLabel('AaBbCc 123', self)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setFixedHeight(44)
        self.preview.setStyleSheet('background:rgba(255,255,255,22);border-radius:8px;font-size:16px;')
        self.list = QListWidget(self)
        self.list.setItemDelegate(_FontDelegate(self.list))
        self.list.setUniformItemSizes(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setMouseTracking(True)
        self.list.viewport().setMouseTracking(True)
        self.list.itemClicked.connect(lambda it: self.chosen.emit(it.data(Qt.UserRole), it.data(Qt.UserRole + 1) or ''))
        self.list.currentItemChanged.connect(self._on_current)
        self._none = QLabel(tr('music.no_fonts_found'), self)
        self._none.setAlignment(Qt.AlignCenter)
        self._none.hide()
        btn = QPushButton(FluentIcon.FOLDER_ADD.icon(Theme.DARK), tr('music.load_font_file'), self)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setFixedHeight(32)
        _live_tip(btn, lambda: tr('music.drop_font_hint'))
        btn.clicked.connect(self._browse)
        lay.addLayout(head)
        lay.addWidget(self.search)
        lay.addWidget(self.preview)
        lay.addWidget(self.list, 1)
        lay.addWidget(self._none, 1)
        lay.addWidget(btn)
        self._drop = _DropHint(tr('music.drop_font_hint'), self)
        self._drop.setGeometry(self.rect())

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
    def _item(fam: str, path: str='') -> QListWidgetItem:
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
            hide = bool(q) and (not _tm_contains(q, it.text()))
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
        if all((f != fams[0] for f, _ in self._custom)):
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
        path, _ = QFileDialog.getOpenFileName(self, tr('music.load_font_file'), '', tr('music.font_files') + ' (*.ttf *.otf *.ttc)')
        if path and (not self.load(path)):
            InfoBar.warning(tr('music.font_load_failed_title'), tr('music.font_load_failed_content'), position=InfoBarPosition.TOP_RIGHT, parent=self.window())

    def dragEnterEvent(self, e):
        if any((u.toLocalFile().lower().endswith(_FONT_EXT) for u in e.mimeData().urls())):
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


class _Switch(QToolButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._t = 0.0
        self.setCheckable(True)
        self.setFixedSize(42, 24)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self._ani = QVariantAnimation(self, duration=140, valueChanged=self._step)
        self._ani.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def _step(self, v) -> None:
        self._t = float(v)
        self.update()

    def _animate(self, on: bool) -> None:
        self._ani.stop()
        if _reduced_motion():
            self._step(1.0 if on else 0.0)
            return
        self._ani.setStartValue(self._t)
        self._ani.setEndValue(1.0 if on else 0.0)
        self._ani.start()

    def set_checked_instant(self, on: bool) -> None:
        self._ani.stop()
        self._t = 1.0 if on else 0.0
        self.blockSignals(True)
        self.setChecked(on)
        self.blockSignals(False)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 3, -1, -3)
        t = self._t
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, int(60 + 175 * t)))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 6
        x = r.left() + 3 + (r.width() - d - 6) * t
        dark = _TINT.color
        knob = QColor(255, 255, 255, 235)
        if t > 0:
            knob = QColor(int(255 + (dark.red() - 255) * t), int(255 + (dark.green() - 255) * t), int(255 + (dark.blue() - 255) * t))
        p.setBrush(knob)
        p.drawEllipse(QRectF(x, r.top() + 3, d, d))


class SpeedPopup(QWidget):
    _W, _R, _RAD = (308, 12, 16)
    _OPEN_MS, _CLOSE_MS = (240, 150)

    def _apply_locale(self, *_) -> None:
        for lb, key in self._tkeys:
            lb.setText(tr(key))
        xfade, label = (getattr(self, 'xfade', None), getattr(self, 'xfade_label', None))
        if xfade is not None and label is not None:
            v = xfade.value()
            label.setText(f'{v / 2:g} s' if v else tr('music.off'))

    def __init__(self, player, parent=None):
        super().__init__(parent)
        self.player, self._loading, self._closing = (player, False, False)
        self._t, self._snap = (1.0, QPixmap())
        self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        R = self._R
        self._tkeys = []
        register_locale_refresh(self, self._apply_locale)
        self._body = QWidget(self)
        lay = QVBoxLayout(self._body)
        lay.setContentsMargins(R + 16, 12, R + 16, 6)
        lay.setSpacing(0)

        def label(text, px, weight, alpha):
            lb = QLabel(text, self._body)
            lb.setStyleSheet(f'color:rgba(255,255,255,{alpha});background:transparent;font-size:{px}px;font-weight:{weight};')
            return lb

        def slider_row(key, lo, hi, step, icon, default):
            head = QHBoxLayout()
            head.setSpacing(8)
            ib = IconButton(icon, 26, 24, parent=self._body)
            _live_tip(ib, lambda: tr('music.reset_default'))
            head.addWidget(ib)
            title_lb = label(tr(key), 13, 600, 215)
            self._tkeys.append((title_lb, key))
            head.addWidget(title_lb)
            head.addStretch(1)
            val = label('', 15, 600, 255)
            head.addWidget(val)
            lay.addLayout(head)
            lay.addSpacing(2)
            sl = HollowSlider(self._body)
            sl.setRange(lo, hi)
            sl.setSingleStep(step)
            sl.setPageStep(step)
            ib.clicked.connect(lambda *_: sl.setValue(default))
            lay.addWidget(sl)
            lay.addSpacing(8)
            return (sl, val)
        self.slider, self.label = slider_row('music.speed', 50, 200, 5, 'm_speed', 100)
        self.pitch, self.pitch_label = slider_row('music.pitch', 50, 200, 1, 'm_pitch', 100)
        self.xfade, self.xfade_label = slider_row('music.crossfade', 0, 24, 1, 'm_xfade', 0)
        sep = QWidget(self._body)
        sep.setFixedHeight(1)
        sep.setStyleSheet('background:rgba(255,255,255,32);')
        lay.addWidget(sep)
        self.gap, self.song = (_Switch(self._body), _Switch(self._body))
        for title, sub, sw in (('music.gapless', 'music.gapless_hint', self.gap), ('music.per_song', 'music.per_song_hint', self.song)):
            row = ClickWidget(self._body)
            row.setFixedHeight(54)
            row.clicked.connect(sw.toggle)
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(12)
            col = QVBoxLayout()
            col.setSpacing(2)
            col.addStretch(1)
            for lb, key in ((label(tr(title), 14, 600, 245), title), (label(tr(sub), 12, 400, 175), sub)):
                self._tkeys.append((lb, key))
                lb.setAttribute(Qt.WA_TransparentForMouseEvents)
                col.addWidget(lb)
            col.addStretch(1)
            rl.addLayout(col, 1)
            rl.addWidget(sw)
            lay.addWidget(row)
        lay.activate()
        self.setFixedSize(self._W + 2 * R, lay.sizeHint().height())
        self._body.resize(self.size())
        self._ani = QVariantAnimation(self, valueChanged=self._step)
        self._ani.finished.connect(self._finished)
        self._commit = QTimer(self, singleShot=True, interval=30, timeout=self._apply)
        self._pcommit = QTimer(self, singleShot=True, interval=30, timeout=self._apply_pitch)
        self.slider.valueChanged.connect(self._on_value)
        self.pitch.valueChanged.connect(self._on_pitch)
        self.xfade.valueChanged.connect(self._on_xfade)
        self.song.toggled.connect(self._apply)
        self.gap.toggled.connect(self._on_gap)
        _TINT.changed.connect(self._on_tint)

    def _grab_body(self) -> QPixmap:
        dpr = self.devicePixelRatioF()
        pm = QPixmap(self._body.size() * dpr)
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        self._body.render(pm, QPoint(), QRegion(), QWidget.DrawChildren)
        return pm

    def _on_tint(self) -> None:
        if self.isVisible():
            self.update()

    def paintEvent(self, _):
        R, W, H, r = (self._R, self._W, self.height(), self._RAD)
        path = QPainterPath()
        path.moveTo(0, H)
        path.arcTo(QRectF(-R, H - 2 * R, 2 * R, 2 * R), 270, 90)
        path.lineTo(R, r)
        path.arcTo(QRectF(R, 0, 2 * r, 2 * r), 180, -90)
        path.lineTo(R + W - r, 0)
        path.arcTo(QRectF(R + W - 2 * r, 0, 2 * r, 2 * r), 90, -90)
        path.lineTo(R + W, H - R)
        path.arcTo(QRectF(R + W, H - 2 * R, 2 * R, 2 * R), 180, 90)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(0, H * (1.0 - self._t))
        g = QLinearGradient(0, 0, 0, H)
        g.setColorAt(0, _TINT.raised(0.14))
        g.setColorAt(1, _mix(_TINT.color, QColor(255, 255, 255), 0.08))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawPath(path)
        p.setBrush(_grain_brush())
        p.drawPath(path)
        if not self._snap.isNull():
            p.setClipPath(path)
            p.drawPixmap(0, 0, self._snap)
            p.setClipping(False)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 50), 1))
        p.drawPath(path.translated(0, 0.5))

    def _step(self, v) -> None:
        self._t = float(v)
        self.update()

    def _run(self, end: float, ms: int, curve) -> None:
        if self._snap.isNull():
            self._snap = self._grab_body()
        self._body.hide()
        self._ani.stop()
        self._ani.setDuration(ms)
        self._ani.setEasingCurve(curve)
        self._ani.setStartValue(float(self._t))
        self._ani.setEndValue(float(end))
        self._ani.start()

    def _finished(self) -> None:
        if self._closing:
            self.hide()
            return
        self._body.show()
        self._snap = QPixmap()
        self.update()

    def open_at(self, button) -> None:
        self._loading = True
        self.slider.setValue(int(round(self.player.speed() * 100)))
        self.pitch.setValue(round(100 * 2 ** (music_settings.pitch_semitones / 12)))
        self.xfade.setValue(int(round(music_settings.crossfade_s * 2)))
        self.gap.set_checked_instant(music_settings.gapless)
        self.song.set_checked_instant(self.player.has_song_speed())
        self._show_value()
        self._on_xfade(self.xfade.value())
        self._loading = False
        bar = self.parentWidget()
        top = bar.mapToGlobal(QPoint(0, 0))
        cx = button.mapToGlobal(QPoint(button.width() // 2, 0)).x()
        left = min(cx - self.width() // 2, top.x() + bar.width() - self.width() - 8)
        self.move(max(top.x() + 8, left), top.y() - self.height() + 1)
        self._closing = False
        animate = not _reduced_motion()
        self._t = 0.0 if animate else 1.0
        self._snap = QPixmap()
        if animate:
            self._snap = self._grab_body()
            self._body.hide()
        self.show()
        if animate:
            self._run(1.0, self._OPEN_MS, QEasingCurve.OutCubic)

    def dismiss(self) -> None:
        if self._closing:
            return
        if _reduced_motion():
            self.hide()
            return
        self._closing = True
        self._run(0.0, self._CLOSE_MS, QEasingCurve.InCubic)

    def mousePressEvent(self, e):
        if not self.rect().contains(e.position().toPoint()):
            self.dismiss()
        e.accept()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.dismiss()
        else:
            super().keyPressEvent(e)

    def wheelEvent(self, e):
        d = e.angleDelta().y()
        if d:
            self.slider.setValue(self.slider.value() + (5 if d > 0 else -5))
        e.accept()

    def _show_value(self, *_) -> None:
        v = self.slider.value()
        self.label.setText(f'{v / 100:.2f}x')
        self.pitch_label.setText(f'{self.pitch.value()}%')

    def _on_value(self, v: int) -> None:
        if self._loading:
            return
        if self.slider.isSliderDown() and abs(self.slider.value() - 100) <= 2 and (self.slider.value() != 100):
            self.slider.setValue(100)
            return
        self._show_value()
        if not self._commit.isActive():
            self._commit.start()

    def _on_pitch(self, v: int) -> None:
        if self._loading:
            return
        self.pitch_label.setText(f'{v}%')
        if not self._pcommit.isActive():
            self._pcommit.start()

    def _apply_pitch(self) -> None:
        if self._loading:
            return
        self._pcommit.stop()
        self.player.set_pitch(self.pitch.value())

    def _on_xfade(self, v: int) -> None:
        self.xfade_label.setText(f'{v / 2:g} s' if v else tr('music.off'))
        if not self._loading:
            self.player.set_crossfade(v / 2)

    def _on_gap(self, on: bool) -> None:
        if not self._loading:
            self.player.set_gapless(on)

    def _apply(self, *_) -> None:
        if self._loading:
            return
        self._commit.stop()
        self.player.set_speed(self.slider.value() / 100, self.song.isChecked())

    def hideEvent(self, e):
        self._ani.stop()
        self._closing = False
        self._body.show()
        self._snap = QPixmap()
        if self._commit.isActive():
            self._apply()
        if self._pcommit.isActive():
            self._apply_pitch()
        save_settings(music_settings)
        super().hideEvent(e)


class SizePopup(_Surface):
    changed = Signal(int)

    def __init__(self, value: int, parent=None):
        super().__init__(parent)
        self.setFixedSize(240, 44)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 0, 14, 0)
        lay.setSpacing(10)
        self.setStyleSheet(_POPUP_QSS)
        self.slider = HollowSlider(self)
        self.slider.setRange(70, 200)
        self.slider.setValue(value)
        self._pct = QLabel(f'{value}%', self)
        self._pct.setFixedWidth(38)
        self._pct.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        small, big = (QLabel('A', self), QLabel('A', self))
        small.setStyleSheet('font-size:12px;')
        big.setStyleSheet('font-size:17px;font-weight:600;')
        lay.addWidget(small)
        lay.addWidget(self.slider, 1)
        lay.addWidget(big)
        lay.addWidget(self._pct)
        self.slider.valueChanged.connect(self._on_value)

    def _on_value(self, v: int) -> None:
        self._pct.setText(f'{v}%')
        self.changed.emit(v)

_GRAIN = None


def _grain_brush():
    global _GRAIN
    if _GRAIN is not None:
        return _GRAIN
    size = 64
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(0)
    rnd = random.Random(20897)
    for y in range(size):
        for x in range(size):
            v = 255 if rnd.getrandbits(1) else 0
            img.setPixel(x, y, 2 << 24 | v << 16 | v << 8 | v)
    _GRAIN = QBrush(img)
    return _GRAIN


class PlayingView(QWidget):
    active = Signal(bool)
    online_toggled = Signal(bool)
    full_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full = self._colors = self._cover = None
        self._bg = create_backdrop(self, _reduced_motion)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 0, 24, 0)
        self._tools = QWidget(self)
        top = QHBoxLayout(self._tools)
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(4)
        top.setSizeConstraint(QLayout.SetFixedSize)
        self._tools.installEventFilter(self)
        self.b_align = _ToolButton(_ALIGN_ICON.get(music_settings.lyrics_align, 'm_align_center'), 36, 20)
        self.b_size = _ToolButton('m_fontsize', 36, 20)
        self.b_font = _ToolButton('m_font', 36, 20)
        self.b_full = _ToolButton('m_fullscreen', 36, 20)
        _live_tip(self.b_full, lambda: tr('music.full_screen'))
        self.b_full.clicked.connect(lambda: (self.show_tab(0), self.full_requested.emit()))
        self.b_online = _ToolButton('m_cloud', 36, 20)
        self.b_online.setCheckable(True)
        self.b_online.setChecked(bool(music_settings.prefer_online_lyrics))
        for b, tip in ((self.b_align, 'music.text_alignment'), (self.b_size, 'music.font_size'), (self.b_font, 'music.font_family')):
            b.setToolTip(tr(tip))
        _live_tip(self.b_online, lambda: tr('music.prefer_online_lyrics'))
        self.b_online.setVisible(False)
        for b in (self.b_online, self.b_align, self.b_size, self.b_font, self.b_full):
            top.addWidget(b)
        self.stack = QStackedWidget()
        self.lyrics = LyricView()
        self.queue = SongList(removable=True)
        self.queue.on_player = True
        self.queue.setStyleSheet('QListWidget{background:rgba(0,0,0,70);border:none;border-radius:10px;}')
        qwrap = QWidget()
        ql = QHBoxLayout(qwrap)
        ql.setContentsMargins(0, 0, 0, 0)
        col = QWidget()
        cl = QVBoxLayout(col)
        cl.setContentsMargins(0, 56, 0, 12)
        cl.setSpacing(10)
        hd = QLabel(tr('music.queue'))
        register_locale_refresh(hd, lambda *_: hd.setText(tr('music.queue')))
        hd.setStyleSheet('color:rgba(255,255,255,235);font-size:22px;font-weight:700;background:transparent;padding-left:8px;')
        cl.addWidget(hd)
        cl.addWidget(self.queue, 1)
        ql.addStretch(1)
        ql.addWidget(col, 5)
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
        self.b_online.toggled.connect(self._on_online)
        self.b_size.clicked.connect(lambda: self._toggle(self._size_pop, self.b_size))
        self.b_font.clicked.connect(lambda: self._toggle(self._font_pop, self.b_font))
        self._restore_font()

    def show_tab(self, i: int) -> None:
        self.stack.setCurrentIndex(i)
        it = self.queue.currentItem() if i else None
        if it is not None:
            self.queue.scrollToItem(it, QAbstractItemView.PositionAtCenter)

    def _toggle(self, pop: QWidget, anchor: QWidget) -> None:
        other = self._font_pop if pop is self._size_pop else self._size_pop
        other.hide()
        if pop.isVisible():
            pop.hide()
            self._sync_pops()
            return
        if pop is self._font_pop:
            pop.prepare(self.lyrics.family)
        pt = anchor.mapTo(self, anchor.rect().bottomLeft())
        pop.move(max(8, min(pt.x() + anchor.width() // 2 - pop.width() // 2, self.width() - pop.width() - 8)), pt.y() + 6)
        pop.raise_()
        pop.show()
        if not _reduced_motion():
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

    def _on_online(self, on: bool) -> None:
        apply_music_settings(prefer_online_lyrics=bool(on))
        self.online_toggled.emit(bool(on))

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
        path, fam = (music_settings.lyrics_custom_font_path, music_settings.lyrics_font_family)
        if path and fam and os.path.isfile(path):
            fam = self._font_pop.register(path) or ''
        elif fam and fam not in QFontDatabase.families():
            fam = ''
        self.lyrics.family = fam

    def showEvent(self, e):
        super().showEvent(e)
        if not e.spontaneous():
            self.active.emit(True)

    def hideEvent(self, e):
        self._size_pop.hide()
        self._font_pop.hide()
        self._sync_pops()
        if not e.spontaneous():
            self.active.emit(False)
        super().hideEvent(e)

    def _active_bg(self):
        f = self._full
        return f._bg if f is not None and f.isVisible() else self._bg

    def set_colors(self, colors: list, ms: int=900) -> None:
        self._colors = colors
        self._active_bg().set_colors(colors, max(ms, 900) if ms else 0)

    def set_cover(self, pm, seed: str='') -> None:
        self._cover = (pm, seed)
        self._active_bg().set_cover(pm, seed)

    def set_level(self, value: float) -> None:
        self._active_bg().set_level(value)

    def set_playing(self, on: bool) -> None:
        self._bg.set_playing(on)
        if self._full is not None:
            self._full._bg.set_playing(on)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._bg.setGeometry(self.rect())
        self._place_tools()

    def eventFilter(self, o, e):
        if o is self._tools and e.type() == QEvent.Resize:
            self._place_tools()
        return False

    def _place_tools(self) -> None:
        self._tools.move(self.width() - self._tools.width() - 24, 14)
        self._tools.raise_()


class FullLyrics(QWidget):
    artist_requested = Signal(str)

    def __init__(self, view, player, bar):
        super().__init__(None, Qt.Window)
        self._view, self._p, self._bar = (view, player, bar)
        self._bg = view._bg
        root = QHBoxLayout(self)
        root.setContentsMargins(64, 0, 64, 0)
        root.setSpacing(56)
        self._col = QWidget(self)
        left = QVBoxLayout(self._col)
        left.setContentsMargins(0, 48, 0, 48)
        left.setSpacing(8)
        self.cover = Cover(400, 12, self._col)
        self.cover.set_previewable(True)
        self.cover.clicked.connect(lambda url: _preview_cover(self.cover, url, self.title._text))
        self.title = ElidedLabel(22, QFont.DemiBold, parent=self._col)
        self.artist = ArtistLabel(16, color=QColor(255, 255, 255, 210), parent=self._col)
        self.artist.clicked.connect(self.artist_requested)
        self.seek = HollowSlider(self._col)
        self.seek.seeked.connect(player.seek)
        self.t_cur, self.t_tot = (QLabel('0:00', self._col), QLabel('0:00', self._col))
        for t in (self.t_cur, self.t_tot):
            t.setStyleSheet('color:rgba(255,255,255,220);background:transparent;font-size:13px;')
        prog = QHBoxLayout()
        prog.setSpacing(10)
        for w, s in ((self.t_cur, 0), (self.seek, 1), (self.t_tot, 0)):
            prog.addWidget(w, s)
        self.b_prev, self.b_play, self.b_next = (IconButton('m_prev', 44, 26), IconButton('m_play', 60, 34), IconButton('m_next', 44, 26))
        self.b_align = _ToolButton(_ALIGN_ICON.get(view.lyrics.align, 'm_align_center'), 36, 20)
        self.b_size, self.b_font = (_ToolButton('m_fontsize', 36, 20), _ToolButton('m_font', 36, 20))
        self.b_exit = _ToolButton('m_fullscreen_exit', 36, 20)
        _live_tip(self.b_prev, lambda: tr('music.previous', 'Previous'))
        _live_tip(self.b_play, lambda: tr('music.play', 'Play'))
        _live_tip(self.b_next, lambda: tr('music.next', 'Next'))
        _live_tip(self.seek, lambda: tr('music.seek', 'Seek'))
        _live_tip(self.b_align, lambda: tr('music.text_alignment', 'Text alignment'))
        _live_tip(self.b_size, lambda: tr('music.font_size', 'Font size'))
        _live_tip(self.b_font, lambda: tr('music.font_family', 'Font'))
        _live_tip(self.b_exit, lambda: tr('music.close', 'Close'))
        row, tools = QHBoxLayout(), QHBoxLayout()
        row.setSpacing(18)
        tools.setSpacing(6)
        for lay, bs in ((row, (self.b_prev, self.b_play, self.b_next)), (tools, (self.b_align, self.b_size, self.b_font, self.b_exit))):
            lay.addStretch(1)
            for b in bs:
                lay.addWidget(b)
            lay.addStretch(1)
        self.b_prev.clicked.connect(player.previous)
        self.b_next.clicked.connect(player.next)
        self.b_play.clicked.connect(player.toggle_play_pause)
        left.addStretch(1)
        left.addWidget(self.cover, 0, Qt.AlignHCenter)
        left.addSpacing(14)
        left.addWidget(self.title)
        left.addWidget(self.artist)
        left.addSpacing(8)
        left.addLayout(prog)
        left.addLayout(row)
        left.addSpacing(4)
        left.addLayout(tools)
        left.addStretch(1)
        self._right = QVBoxLayout()
        root.addWidget(self._col)
        root.addLayout(self._right, 1)
        self._size_pop = SizePopup(int(view.lyrics.scale * 100), self)
        self._size_pop.changed.connect(view._on_scale)
        self._font_pop = FontPopup(self)
        self._font_pop.chosen.connect(view._on_font)
        self._font_pop.reset.connect(lambda: view._on_font('', ''))
        self._size_pop.hide()
        self._font_pop.hide()
        self.b_align.clicked.connect(self._align)
        self.b_size.clicked.connect(lambda: self._toggle(self._size_pop, self.b_size))
        self.b_font.clicked.connect(lambda: self._toggle(self._font_pop, self.b_font))
        self.b_exit.clicked.connect(self.close)
        player.state_changed.connect(self._state)
        player.song_changed.connect(self._song)
        player.position_changed.connect(self._pos)
        player.duration_changed.connect(self._dur)

    def _align(self) -> None:
        self._view._cycle_align()
        self.b_align.setIconName(_ALIGN_ICON[self._view.lyrics.align])

    def _state(self, s) -> None:
        if not self.isVisible():
            return
        playing = s == 'playing'
        self.b_play.setIconName('m_pause' if playing else 'm_play')
        self.b_play.setToolTip(tr('music.pause' if playing else 'music.play', 'Pause' if playing else 'Play'))

    def _toggle(self, pop: QWidget, anchor: QWidget) -> None:
        (self._font_pop if pop is self._size_pop else self._size_pop).hide()
        if pop.isVisible():
            return pop.hide()
        if pop is self._font_pop:
            pop.prepare(self._view.lyrics.family)
        pt = anchor.mapTo(self, anchor.rect().topLeft())
        pop.move(max(8, min(pt.x() + anchor.width() // 2 - pop.width() // 2, self.width() - pop.width() - 8)), max(8, pt.y() - pop.height() - 8))
        pop.raise_()
        pop.show()
        if not _reduced_motion():
            fade_in(pop, 120)

    def _song(self, song) -> None:
        if not self.isVisible():
            return
        self.cover.set_song(song)
        self.title.setText(song.song_name if song else '')
        self.artist.setText(song.singers if song else '')

    def _pos(self, ms: int) -> None:
        if self.isVisible() and not self.seek.isSliderDown():
            self.seek.setValue(ms)
            self.t_cur.setText(_format_ms(ms))

    def _dur(self, ms: int) -> None:
        if self.isVisible():
            self.seek.setRange(0, max(0, ms))
            self.t_tot.setText(_format_ms(ms))

    def open(self) -> None:
        v, size = self._view, self.screen().size()
        n = int(min(480, size.height() * 0.5, size.width() * 0.32))
        self.cover.setFixedSize(n, n)
        self._col.setFixedWidth(n)
        self._right.addWidget(v.lyrics, 1)
        v.lyrics.show()
        self._bg.setParent(self)
        self._bg.lower()
        self._bg.setGeometry(self.rect())
        self._bg.show()
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        g = self.screen().geometry()
        self.setGeometry(g.x(), g.y(), g.width(), g.height() + 1)
        self.show()
        self.activateWindow()
        self.setFocus()
        self._rebind(v)
        self._sync_bg()
        _after_paint(self._sync_bg)
        QTimer.singleShot(120, self._sync_bg)
        self._song(self._p.current_song)
        self._dur(self._bar.seek.maximum())
        self._pos(self._bar.seek.value())
        self._state('playing' if self._p.is_playing else '')

    def _sync_bg(self) -> None:
        if self.isVisible():
            self._bg.setGeometry(self.rect())
            self._bg.lower()
            self._bg.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._sync_bg()

    def mousePressEvent(self, e):
        self._size_pop.hide()
        self._font_pop.hide()
        super().mousePressEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            return self.close()
        super().keyPressEvent(e)

    def closeEvent(self, e):
        self._size_pop.hide()
        self._font_pop.hide()
        v = self._view
        v.stack.insertWidget(0, v.lyrics)
        v.stack.setCurrentIndex(0)
        v._bg.setParent(v)
        v._bg.lower()
        v._bg.setGeometry(v.rect())
        v._bg.show()
        self._rebind(v)
        super().closeEvent(e)

    def _rebind(self, v) -> None:
        bg = v._bg
        if v._colors:
            bg.set_colors(v._colors, 0)
        if v._cover:
            bg.set_cover(*v._cover)
        bg.set_playing(self._p.is_playing)


class SlideStack(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.base = self.over = None
        self._p, self.is_open = (0.0, False)
        self._paused = False
        self._ani = QVariantAnimation(self, valueChanged=self._set)

    def _pause_bg(self, on: bool) -> None:
        if on == self._paused:
            return
        bg = getattr(self.window(), '_shader_bg', None)
        if bg is not None and hasattr(bg, 'set_active'):
            self._paused = on
            bg.set_active(not on)

    def hideEvent(self, e):
        self._pause_bg(False)
        super().hideEvent(e)

    def showEvent(self, e):
        super().showEvent(e)
        if self.is_open and self._p >= 1.0:
            self._pause_bg(True)

    def set_base(self, w: QWidget) -> None:
        self.base = w
        w.setParent(self)
        w.setGeometry(self.rect())
        w.show()

    def set_over(self, w: QWidget) -> None:
        self.over = w
        w.setParent(self)
        w.hide()

    def set_open(self, on: bool, animate: bool=True) -> None:
        self.is_open = on
        self._ani.stop()
        if on:
            self.over.show()
            self.over.raise_()
        end = 1.0 if on else 0.0
        if not animate or not self.isVisible() or _reduced_motion():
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
        self._pause_bg(self.is_open and self._p >= 1.0 and self.isVisible())
        if self._p <= 0 and (not self.is_open):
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
        self.ring.setFixedSize(84, 84)
        self.ring.setStrokeWidth(6)
        self.ring.hide()
        self._cb = None
        self.action = PrimaryPushButton(self)
        self.action.setFixedHeight(40)
        self.action.setMinimumWidth(180)
        self.action.clicked.connect(lambda: self._cb and self._cb())
        self.action.hide()
        self.title = StrongBodyLabel('')
        self.body = CaptionLabel('')
        self.body.setWordWrap(True)
        for w in (self.title, self.body):
            w.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(self.ring, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(self.title)
        lay.addWidget(self.body)
        lay.addSpacing(6)
        lay.addWidget(self.action, 0, Qt.AlignmentFlag.AlignHCenter)

    def set_loading(self, on: bool) -> None:
        self.ring.setVisible(on)
        self.action.hide()
        for w in (self.icon, self.title, self.body):
            w.setVisible(not on)

    def set_state(self, icon, title: str, hint: str, action=None) -> None:
        self.set_loading(False)
        self.action.setVisible(action is not None)
        if action is not None:
            self.action.setIcon(FluentIcon.ADD)
            self.action.setText(action[0])
            self._cb = action[1]
        self.icon.setIcon(icon)
        self.title.setText(title)
        self.body.setText(hint)


def _stagger_in(card, i: int) -> None:
    if not animations_enabled():
        return
    eff = QGraphicsOpacityEffect(card)
    eff.setOpacity(0.0)
    card.setGraphicsEffect(eff)

    def go():
        try:
            fade_in(card, 300)
        except RuntimeError:
            pass
    QTimer.singleShot(min(i, 10) * 45, go)


class _CardActions(QWidget):
    _SIZE, _GAP = (34, 8)

    def __init__(self, actions: dict, parent):
        super().__init__(parent)
        self._actions, self._over = (actions, None)
        self.setMouseTracking(True)

    def event(self, e):
        if e.type() == QEvent.Type.ToolTip:
            hit = self._hit(e.pos())
            if hit in _TIPS:
                _show_tip(tr(_TIPS[hit]), e.globalPos(), self, 0)
            else:
                _hide_tip()
            return True
        return super().event(e)

    def _rects(self) -> dict:
        n, s = (len(self._actions), self._SIZE)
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
            over, filled = (name == self._over, name == 'play')
            r = r.adjusted(-2, -2, 2, 2) if over else r
            p.setPen(Qt.NoPen if filled else QPen(QColor(255, 255, 255, 255 if over else 200), 1.5))
            p.setBrush(QColor(255, 255, 255, 255) if filled else QColor(40, 40, 40, 235) if over else QColor(0, 0, 0, 140))
            p.drawEllipse(r)
            icon, px = ('Play', 20) if filled else (_ICON[name], 16)
            p.drawPixmap(r.x() + (r.width() - px) // 2, r.y() + (r.height() - px) // 2, icon_pm(icon, '#111111' if filled else '#FFFFFF', px))

    def mouseMoveEvent(self, e):
        hit = self._hit(e.position().toPoint())
        if hit != self._over:
            self._over = hit
            self.setCursor(Qt.PointingHandCursor if hit else Qt.ArrowCursor)
            self.update()
            if hit in _TIPS:
                _show_tip(tr(_TIPS[hit]), e.globalPosition().toPoint() + QPoint(0, 22), self)
            else:
                _hide_tip()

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


class _SelOverlay(QWidget):
    def __init__(self, card, parent):
        super().__init__(parent)
        self._card = card
        self.setGeometry(0, 0, _DCARD, _DCARD)
        self.setMouseTracking(True)
        _SEL_BUS.changed.connect(self.update)

    def _on(self) -> bool:
        c = self._card
        if not c._sel:
            return bool(c._akey) and c._akey in _ALB
        if not all(s.key in _SEL for s in c._sel):
            if c._akey:
                _ALB.discard(c._akey)
            return False
        return not c._akey or c._akey in _ALB

    def _badge(self) -> QRect:
        return QRect(8, 8, 26, 26)

    def _shown(self) -> bool:
        return bool(self._card._sel or self._card._akey) and (self._card._over or bool(_SEL) or self._on())

    def paintEvent(self, _):
        if not self._shown():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self._on():
            c = themeColor()
            p.setPen(QPen(c, 3))
            p.setBrush(QColor(c.red(), c.green(), c.blue(), 46))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5), 8, 8)
        b = self._badge()
        _draw_check(p, b.x(), b.y(), self._on())

    def mousePressEvent(self, e):
        if self._shown() and self._badge().contains(e.position().toPoint()):
            e.accept()
        else:
            e.ignore()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._shown() and self._badge().contains(e.position().toPoint()):
            self._card._toggle()
            e.accept()
        else:
            e.ignore()


class _Card(ClickWidget):
    hovered = Signal(object)

    def __init__(self, title: str, sub: str, url, round_cover: bool, on_click, menu=None, actions=None, explicit: bool=False, on_sub=None, kind: str=''):
        super().__init__()
        self._url, self._art, self._title, self._menu = (url, url, title, menu)
        self.setFixedWidth(_DCARD)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        self.cover = Cover(_DCARD, _DCARD // 2 if round_cover else 8, self)
        name = ElidedLabel(14, QFont.DemiBold, _fg, self)
        info = (ArtistLabel if on_sub else ElidedLabel)(12, color=lambda: _dim(0.6), parent=self)
        if on_sub:
            info.clicked.connect(on_sub)
        register_theme_refresh(self, lambda: (name.update(), info.update()))
        name.setText(title)
        name.setExplicit(explicit)
        info.setText(sub)
        lay.addWidget(self.cover)
        lay.addSpacing(5)
        lay.addWidget(name)
        if kind:
            line = QHBoxLayout()
            line.setSpacing(4)
            tag = CaptionLabel('\u200e' + kind + ' ·', self)
            tag.setTextColor(QColor(0, 0, 0, 153), QColor(255, 255, 255, 153))
            line.addWidget(tag)
            line.addWidget(info, 1)
            lay.addLayout(line)
        else:
            lay.addWidget(info)
        self.clicked.connect(on_click)
        self._ov, self._sel, self._akey, self._over = (None, None, None, False)
        self._load = None
        self._so = _SelOverlay(self, self.cover)
        if actions:
            self._ov = _CardActions(actions, self.cover)
            self._ov.setGeometry(0, 0, _DCARD, _DCARD)
            self._ov.hide()

    def as_row(self):
        self.setMinimumWidth(0)
        self.setMaximumWidth(16777215)
        self.cover._r = 24 if self.cover._r > 8 else 6
        self.cover.setFixedSize(48, 48)
        self._so.setGeometry(0, 0, 48, 48)
        lay = self.layout()
        lay.setDirection(QBoxLayout.Direction.LeftToRight)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(12)
        lay.setStretch(2, 3)
        lay.setStretch(3, 2)
        return self

    def set_sel(self, songs, akey=None) -> None:
        self._sel, self._akey = (list(songs or []), akey)
        self._so.update()

    def _toggle(self) -> None:
        on = self._so._on()
        if self._akey:
            (_ALB.discard if on else _ALB.add)(self._akey)
        if not on and not self._sel and self._load is not None:
            self._load(self)
        if self._sel:
            _toggle_sel(*self._sel, on=not on)
        else:
            _SEL_BUS.changed.emit()

    def enterEvent(self, e):
        super().enterEvent(e)
        self._over = True
        if self._ov is not None:
            self._ov.show()
            self._ov.raise_()
        self._so.raise_()
        self._so.update()
        self.hovered.emit(getattr(self, '_song', None))

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self._over = False
        self._so.update()
        if self._ov is not None:
            self._ov.hide()
        if getattr(self, '_song', None) is not None:
            self.hovered.emit(None)

    def showEvent(self, e):
        super().showEvent(e)
        if self._url:
            self.cover.set_url(self._url)
            self._url = None

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MiddleButton:
            song = getattr(self, '_song', None)
            if self.rect().contains(e.position().toPoint()):
                if song is not None:
                    _SEL_BUS.enqueue.emit([song], False)
                elif self._art:
                    _preview_cover(self, self._art, self._title)
            return
        if e.button() == Qt.LeftButton and (self._sel or self._akey) and (_SEL or e.modifiers() & Qt.ControlModifier) and self.rect().contains(e.position().toPoint()):
            self._toggle()
            return
        super().mouseReleaseEvent(e)

    def contextMenuEvent(self, e):
        if self._menu is not None:
            self._menu(self, e.globalPos())


class _Shelf(QWidget):
    def __init__(self, makers: list, parent=None):
        super().__init__(parent)
        self._makers, self._cards = (makers, [])
        self._grow(1)
        self.setFixedHeight(self._cards[0].sizeHint().height())

    def _grow(self, n: int) -> None:
        while len(self._cards) < min(n, len(self._makers)):
            c = self._makers[len(self._cards)]()
            c.setParent(self)
            _stagger_in(c, len(self._cards))
            self._cards.append(c)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        fit = max(1, (self.width() + _DGAP) // (_DCARD + _DGAP))
        self._grow(fit)
        for i, c in enumerate(self._cards):
            c.move(i * (_DCARD + _DGAP), 0)
            c.setVisible(i < fit)


class _Grid(QWidget):
    def __init__(self, cards: list, parent=None):
        super().__init__(parent)
        self._cards = cards
        for i, c in enumerate(cards):
            c.setParent(self)
            _stagger_in(c, i)
            c.show()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not self._cards:
            return
        cols = max(1, (self.width() + _DGAP) // (_DCARD + _DGAP))
        ch = self._cards[0].sizeHint().height()
        for i, c in enumerate(self._cards):
            c.move(i % cols * (_DCARD + _DGAP), i // cols * (ch + _DGAP))
        self.setFixedHeight(((len(self._cards) - 1) // cols + 1) * (ch + _DGAP))


class _Clamp(QLabel):
    fitted = Signal()

    def __init__(self, lines: int, parent=None):
        super().__init__(parent)
        self._n, self._full, self._sig, self._anim = lines, '', None, None
        self._clip = self._all = ''
        self._k = 0
        self.truncated = self.expanded = False
        f = self.font()
        f.setPixelSize(14)
        self.setFont(f)
        self.setTextFormat(Qt.PlainText)
        self.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setFixedHeight(self._h(lines))

    def _h(self, n: int) -> int:
        return QFontMetrics(self.font()).lineSpacing() * n + 2

    def set_full(self, text: str) -> None:
        self._full, self._sig, self.expanded, self.truncated = ' '.join((text or '').split()), None, False, False
        self._fit()

    def _fit(self) -> None:
        from PySide6.QtGui import QTextLayout
        w = self.width()
        if w < 40 or not self._full or self._anim is not None:
            return self.setText('') if not self._full else None
        lay, spans = QTextLayout(self._full, self.font()), []
        lay.beginLayout()
        while True:
            ln = lay.createLine()
            if not ln.isValid():
                break
            ln.setLineWidth(w)
            spans.append((ln.textStart(), ln.textLength()))
        lay.endLayout()
        self._k, self.truncated = len(spans), len(spans) > self._n
        self._all = '\n'.join(self._full[s:s + n].strip() for s, n in spans)
        head = [self._full[s:s + n].strip() for s, n in spans[:self._n]]
        if self.truncated:
            head[-1] = QFontMetrics(self.font()).elidedText(self._full[spans[self._n - 1][0]:], Qt.ElideRight, w)
        self._clip = '\n'.join(head)
        show = self.expanded and self.truncated
        self.setText(self._all if show else self._clip)
        self.setFixedHeight(self._h(self._k if show else len(head)))
        self.setCursor(Qt.PointingHandCursor if self.truncated else Qt.ArrowCursor)
        if self._sig != (show, self.truncated, w):
            self._sig = (show, self.truncated, w)
            self.fitted.emit()

    def toggle(self) -> None:
        if not self.truncated or self._anim is not None:
            return
        self.expanded = opening = not self.expanded
        if opening:
            self.setText(self._all)
        end = self._h(self._k if opening else self._n)
        a = self._anim = QVariantAnimation(self)
        a.setStartValue(self.height())
        a.setEndValue(end)
        a.setDuration(220 if animations_enabled() else 0)
        a.setEasingCurve(QEasingCurve.OutCubic)

        def step(v):
            self.setFixedHeight(int(v))
            self.fitted.emit()

        def done():
            self._anim = None
            self.setFixedHeight(end)
            if not opening:
                self.setText(self._clip)
            self._sig = None
            self.fitted.emit()
        a.valueChanged.connect(step)
        a.finished.connect(done)
        a.start()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.toggle()
        super().mouseReleaseEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()


class _Chevron(QWidget):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(32, 32)
        self.setCursor(Qt.PointingHandCursor)
        self._t, self._hot = 0.0, False
        self._a = QVariantAnimation(self)
        self._a.setDuration(220)
        self._a.setEasingCurve(QEasingCurve.OutCubic)
        self._a.valueChanged.connect(lambda v: (setattr(self, '_t', v), self.update()))

    def set_open(self, on: bool) -> None:
        self._a.stop()
        self._a.setStartValue(self._t)
        self._a.setEndValue(1.0 if on else 0.0)
        self._a.setDuration(220 if animations_enabled() else 0)
        self._a.start()

    def enterEvent(self, e):
        self._hot = True
        self.update()

    def leaveEvent(self, e):
        self._hot = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self._hot:
            c = _fg()
            c.setAlpha(24)
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            p.drawEllipse(self.rect())
        p.translate(self.width() / 2, self.height() / 2)
        p.rotate(180 * self._t)
        p.setPen(QPen(_fg() if self._hot else _dim(0.7), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline([QPointF(-5, -2.5), QPointF(0, 2.5), QPointF(5, -2.5)])


class ArtistHeader(QWidget):
    _SIDE_MIN = 940
    _ID_MIN, _ID_MAX = 180, 380
    _BIO_MAX = 880

    @property
    def H(self) -> int:
        return self._cur

    def __init__(self, parent=None):
        super().__init__(parent)
        self._h = self._cur = 0
        self._side = None
        self._card = QWidget(self)
        lay = QHBoxLayout(self._card)
        lay.setContentsMargins(0, 8, 0, 8)
        lay.setSpacing(24)
        self.cover = Cover(120, 60, self._card)
        self.cover.setFixedSize(120, 120)
        ident = QVBoxLayout()
        ident.setSpacing(2)
        ident.setContentsMargins(0, 0, 0, 0)
        self.eyebrow = ElidedLabel(11, QFont.DemiBold, lambda: _dim(0.5), self._card)
        self.eyebrow.setText(tr('music.artist').upper())
        register_locale_refresh(self.eyebrow, lambda *_: self.eyebrow.setText(tr('music.artist').upper()))
        self.name = ElidedLabel(34, QFont.Bold, _fg, self._card)
        self.meta = ElidedLabel(13, color=lambda: _dim(0.6), parent=self._card)
        for w in (self.eyebrow, self.name, self.meta):
            ident.addWidget(w)
        self._ident = QWidget(self._card)
        self._ident.setLayout(ident)
        self.about = _Clamp(4, self._card)
        self.chev = _Chevron(self._card)
        self.chev.clicked.connect(self.about.toggle)
        self.about.fitted.connect(self._refit)
        brow = QHBoxLayout()
        brow.setContentsMargins(0, 0, 0, 0)
        brow.setSpacing(4)
        brow.addWidget(self.about, 1)
        brow.addWidget(self.chev, 0, Qt.AlignTop)
        self._bio = QWidget(self._card)
        self._bio.setLayout(brow)
        self._bio.setMaximumWidth(self._BIO_MAX)
        self._flow = QBoxLayout(QBoxLayout.LeftToRight)
        self._flow.setContentsMargins(0, 0, 0, 0)
        self._flow.setSpacing(40)
        self._flow.addWidget(self._ident, 0, Qt.AlignVCenter)
        self._flow.addWidget(self._bio, 1000, Qt.AlignVCenter)
        self._flow.addStretch(1)
        lay.addWidget(self.cover, 0, Qt.AlignTop)
        lay.addLayout(self._flow, 1)
        register_theme_refresh(self, self._style)
        self._style()
        self.setFixedHeight(0)
        self.hide()

    def _layout_mode(self) -> None:
        side = self.width() - 48 >= self._SIDE_MIN
        if side != self._side:
            self._side = side
            self._flow.setDirection(QBoxLayout.LeftToRight if side else QBoxLayout.TopToBottom)
            self._flow.setSpacing(40 if side else 6)
            self._flow.setAlignment(self._ident, Qt.AlignVCenter if side else Qt.AlignTop)
            self._flow.setAlignment(self._bio, Qt.AlignVCenter if side else Qt.AlignTop)
            self._bio.setMaximumWidth(self._BIO_MAX if side else 16777215)
        if side:
            fm = QFontMetrics(self.name._font)
            w = max(fm.horizontalAdvance(self.name._text), QFontMetrics(self.meta._font).horizontalAdvance(self.meta._text)) + 8
            self._ident.setFixedWidth(max(self._ID_MIN, min(self._ID_MAX, w)))
        else:
            self._ident.setMinimumWidth(0)
            self._ident.setMaximumWidth(16777215)

    def _style(self) -> None:
        self.about.setStyleSheet(f'color:{_dim(0.7).name(QColor.HexArgb)};background:transparent;')
        self.chev.update()

    def attach(self, *views) -> None:
        for v in views:
            v.installEventFilter(self)

    def eventFilter(self, o, e):
        if e.type() == QEvent.Wheel and self.isVisible():
            dy = e.angleDelta().y()
            sb = getattr(o.parent(), 'verticalScrollBar', None)
            top = sb is None or sb().value() == 0
            if (dy < 0 and self._h > 0) or (dy > 0 and self._h < self._cur and top):
                self._set(self._h + dy)
                return True
        return False

    def _set(self, h: int) -> None:
        self._h = max(0, min(self._cur, int(h)))
        self.setFixedHeight(self._h)
        self._place()

    def _full_h(self) -> int:
        return self._card.sizeHint().height() + 16

    def _refit(self) -> None:
        self.chev.setVisible(self.about.truncated)
        self.chev.set_open(self.about.expanded) if self.chev._a.endValue() != float(self.about.expanded) else None
        was = self._h == self._cur
        self._cur = self._full_h()
        if was:
            self._set(self._cur)

    def _place(self) -> None:
        self._card.setGeometry(24, self._h - self._cur + 8, max(0, self.width() - 48), self._cur - 16)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        prev = self._side
        self._layout_mode()
        self._place()
        if prev is not None and prev != self._side:
            _after_paint(self._refit)

    def show_info(self, info: dict) -> None:
        self.name.setText(info['name'])
        subs = info.get('subscribers')
        self.meta.setText(tr('music.subscribers').format(n=subs) if subs else '')
        self.meta.setVisible(bool(subs))
        self.about.set_full(info.get('description') or '')
        self.about.setVisible(bool(info.get('description')))
        self._bio.setVisible(bool(info.get('description')))
        self._layout_mode()
        self.cover.set_url(info.get('cover_url'))
        self.chev.setVisible(self.about.truncated)
        self.chev.set_open(False)
        self._cur = self._full_h()
        self._set(self._cur)
        self.show()


class DiscoverView(SmoothScrollArea):
    song = Signal(object, object)
    hover_song = Signal(object)
    collection = Signal(str, str)
    artist = Signal(str)
    add = Signal(object)
    download = Signal(object)
    album_query = Signal(str, str)
    save_album = Signal(object, str, str)
    view_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.filled = False
        self.switch, self.expanded, self.grid_mode, self.playing_key = None, None, False, None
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
        _queue_actions(m, song)
        m.addAction(Action(FluentIcon.ADD_TO, tr('music.save_to_playlist'), triggered=lambda: self.add.emit(song)))
        m.addAction(Action(FluentIcon.DOWNLOAD, tr('music.download'), triggered=lambda: self.download.emit(song)))
        _sel_action(m, song)
        _extra_actions(m, card, song)
        m.exec(pos)

    def _collection_menu(self, kind: str, cid, url, title: str, *rest) -> None:
        album = rest[0] if len(rest) == 3 else None
        card, pos = (rest[-2], rest[-1])
        m = RoundMenu(parent=card)
        opener = self._album_open(album) if album is not None else partial(self.collection.emit, kind, cid)
        m.addAction(Action(FluentIcon.FOLDER, tr('music.open'), triggered=opener))
        if kind == 'Album':
            m.addAction(Action(FluentIcon.ADD_TO, tr('music.save_to_playlist'), triggered=lambda: self.save_album.emit(cid, title, album['artist'] if album else '')))
        if url:
            m.addAction(Action(FluentIcon.ZOOM_IN, tr('music.view_cover'), triggered=lambda: _preview_cover(card, url, title)))
        m.exec(pos)

    def _add(self, title: str, build, songs: list | None=None) -> None:
        cards = build()
        if not cards:
            return
        self.filled = True
        head = QWidget(self._box)
        row = QHBoxLayout(head)
        row.setContentsMargins(0, 0, 8, 0)
        row.addWidget(SubtitleLabel(title, head), 1)
        btn = TransparentToolButton(FluentIcon.FULL_SCREEN, head)
        _live_tip(btn, lambda: tr('music.show_all'))
        btn.clicked.connect(lambda *_: self._expand(title, build, songs))
        row.addWidget(btn)
        self._lay.addWidget(head)
        self._lay.addWidget(_Shelf(cards, self._box))
        self._lay.addSpacing(10)

    def _clear(self) -> None:
        self.switch = self.expanded = None
        while self._lay.count():
            w = self._lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()

    def _expand(self, title: str, build, songs: list | None=None) -> None:
        self._clear()
        self.expanded = (title, build, songs)
        head = QWidget(self._box)
        row = QHBoxLayout(head)
        row.setContentsMargins(0, 0, 8, 0)
        back = TransparentToolButton(FluentIcon.RETURN, head)
        _live_tip(back, lambda: tr('music.back'))
        back.clicked.connect(lambda *_: self.fill(self._data))
        row.addWidget(back)
        row.addWidget(SubtitleLabel(title, head), 1)
        self._lay.addWidget(head)
        if songs:
            self.switch = sw = SongSwitch(parent=self._box)
            sw.set_grid(self.grid_mode)
            sw.playing_key = self.playing_key
            sw.set_songs(songs)
            sw.play.connect(lambda x: self.song.emit(x, songs))
            sw.add.connect(self.add)
            sw.download.connect(self.download)
            sw.hover.connect(self.hover_song)
            self._lay.addWidget(sw, 1)
        else:
            cards = [f() for f in build()]
            if self.grid_mode:
                self._lay.addWidget(_Grid(cards, self._box))
            else:
                for card in cards:
                    self._lay.addWidget(card.as_row())
            self._lay.addStretch(1)
        self.verticalScrollBar().setValue(0)
        self.view_changed.emit()

    def set_grid(self, on: bool) -> None:
        self.grid_mode = on
        if self.switch is not None:
            self.switch.set_grid(on)
        elif self.expanded:
            self._expand(*self.expanded)

    def _song_card(self, x, items):
        card = _Card(x.song_name, x.singers, x.cover_url, False, partial(self.song.emit, x, items), partial(self._song_menu, x, items), {'play': partial(self.song.emit, x, items), 'add': partial(self.add.emit, x), 'dl': partial(self.download.emit, x)}, ytmusic.is_explicit(x), self.artist.emit, tr('music.song', 'Song'))
        card._song = x
        card.set_sel([x])
        card.hovered.connect(self.hover_song)
        return card

    def _song_cards(self, items: list) -> list:
        return [partial(self._song_card, x, items) for x in items]

    def _album_open(self, a: dict):
        if a.get('id'):
            return partial(self.collection.emit, 'Album', a['id'])
        return partial(self.album_query.emit, a['title'], a['artist'])

    def _album_card(self, a: dict):
        c = _Card(a['title'], a['artist'], a['cover_url'], False, self._album_open(a), partial(self._collection_menu, 'Album', a.get('id'), a['cover_url'], a['title'], a), None, False, self.artist.emit, tr('music.single', 'Single') if a.get('type') == 'Single' else tr('music.album', 'Album'))
        c.set_sel(a.get('songs'), (a['title'].casefold(), a['artist'].casefold()))
        c._load = partial(self._select_album, a)
        return c

    def _select_album(self, a: dict, card) -> None:
        key = card._akey
        if a.get('loading'):
            return _SEL_BUS.changed.emit()
        a['loading'] = True
        _SEL_BUS.changed.emit()

        def got(songs):
            a['loading'] = False
            if not songs:
                return fail()
            a['songs'] = list(songs)
            if _alive(card):
                card._sel = a['songs']
            if key in _ALB:
                _toggle_sel(*a['songs'], on=True)

        def fail(*_):
            a['loading'] = False
            _ALB.discard(key)
            _SEL_BUS.changed.emit()

        def fetch(aid):
            submit(ytmusic.album_songs, args=(aid,), on_done=got, on_error=fail)

        def found(hits):
            if not hits:
                return fail()
            title = a['title'].casefold()
            fetch(next((h for h in hits if (h.get('title') or '').casefold() == title), hits[0])['id'])

        if a.get('id'):
            fetch(a['id'])
        else:
            submit(ytmusic.search_albums, args=(f"{a['title']} {a['artist']}".strip(), 5), on_done=found, on_error=fail)

    def _album_cards(self, albums: list) -> list:
        return [partial(self._album_card, a) for a in albums]

    def _songs_as_albums(self, songs: list) -> list:
        out = {}
        for x in songs:
            album = (getattr(x, 'album', '') or '').strip()
            artist = _first_artist(x)
            if album:
                out.setdefault((album.casefold(), artist.casefold()), {'id': None, 'title': album, 'artist': artist, 'cover_url': x.cover_url})
        return list(out.values())

    def _artist_cards(self, artists: list) -> list:
        return [lambda a=a: _Card(a['name'], tr('music.artist'), a['cover_url'], True, partial(self.collection.emit, 'Artist', a['id']), partial(self._collection_menu, 'Artist', a['id'], a['cover_url'], a['name'])) for a in artists]

    def fill(self, data: dict) -> None:
        self._data = data
        self._clear()
        self.filled = False
        flags = data.get('flags') or _disc_flags()
        if flags['because'] and data.get('because'):
            self._add(tr('music.because').format(t=data['because']), lambda: self._song_cards(data['radio']), data['radio'])
        if flags['mix']:
            self._add(tr('music.mix'), lambda: self._song_cards(data['mix']), data['mix'])
        if flags['library']:
            self._add(tr('music.on_repeat'), lambda: self._song_cards(data['library']), data['library'])
        if flags['albums']:
            self._add(tr('music.albums_for_you'), lambda: self._album_cards(self._songs_as_albums(data['radio'] + data['mix'] + data['library'])))
        if flags['artists']:
            self._add(tr('music.your_artists'), lambda: self._artist_cards(data['your_artists']))
        if flags['new_from']:
            self._add(tr('music.new_from'), lambda: self._album_cards(data['new_from']))
        if flags['popular']:
            self._add(tr('music.trending'), lambda: self._song_cards(data['songs']), data['songs'])
        if flags['new_albums']:
            self._add(tr('music.new_albums'), lambda: self._album_cards(data['albums']))
        if flags['popular_artists']:
            self._add(tr('music.top_artists'), lambda: self._artist_cards(data['artists']))
        self._lay.addStretch(1)
        self.view_changed.emit()

_SLS_ROW = 46

_SLS_PAGE = 100

_SLS_LOSSLESS = {'flac', 'wav', 'alac', 'aiff', 'ape'}

_SLS_PEERS = (1, 2, 3, 5, 10)

_SLS_BITRATES = (0, 192, 256, 320)

_SLS_SORTS = (('status', 'music.sort_status'), ('peers', 'music.sort_peers'), ('speed', 'music.sort_speed'), ('quality', 'music.sort_quality'), ('size', 'music.sort_size'), ('time', 'music.sort_time'), ('title', 'music.col_title'))

_SLS_COLS = (('quality', 'music.quality', 112), ('size', 'music.col_size', 76), ('time', 'music.col_time', 52), ('peers', 'music.col_peers', 52), ('speed', 'music.col_speed', 92), ('status', 'music.col_status', 104))

_SLS_SORT = {'title': lambda s: s.title.casefold(), 'quality': lambda s: ((s.ext or '').lower() not in _SLS_LOSSLESS, -(s.bitrate or 0)), 'size': lambda s: -(s.file_size_bytes or 0), 'time': lambda s: -(s.duration_s or 0), 'peers': lambda s: -len(_sls_info(s).get('sources', [])), 'speed': lambda s: -_sls_info(s).get('speed', 0), 'status': lambda s: (not _sls_info(s).get('free'), _sls_info(s).get('queue', 0), -len(_sls_info(s).get('sources', [])), -_sls_info(s).get('speed', 0))}


def _sls_columns(width: int) -> dict:
    cols, x = ({}, width - 82)
    for key, _label, w in reversed(_SLS_COLS):
        if width < 900 and key in ('size', 'speed'):
            continue
        x -= w
        cols[key] = (x, w)
    cols['title'] = (84, max(80, x - 96))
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
    return (raw.get('artist', ''), song.album or '', '' if song.album else song.title)


class _SlsDelegate(_Delegate):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self._title, self._sub, self._cell = (_font(13, QFont.DemiBold), _font(11), _font(12))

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
        raw, r = (_sls_info(song), option.rect)
        selected = song.key in self.view.picked
        hover = bool(option.state & QStyle.State_MouseOver)
        p.save()
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.setPen(Qt.NoPen)
        if selected or hover:
            tint = QColor(themeColor()) if selected else _fg()
            tint.setAlpha(40 if selected else 12)
            p.setBrush(tint)
            p.drawRoundedRect(QRectF(r).adjusted(2, 1, -2, -1), 7, 7)
        art = QRect(r.x() + 40, r.center().y() - 16, 34, 34)
        url = song.cover_url
        pm = images.peek(url, 34) if url else None
        if url and pm is None:
            images.get(url, 34, lambda got: got.isNull() or self.view.viewport().update(), owner=self.view)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(art), 5, 5)
        p.setClipPath(clip)
        p.drawPixmap(art, pm if pm is not None and (not pm.isNull()) else _ph(34))
        p.setClipping(False)
        if self.view.picked or hover:
            box = _check_rect(r)
            _draw_check(p, box.x(), box.y(), selected)
        cols = _sls_columns(r.width())

        def text(key, value, font, color, y=r.y(), h=r.height()):
            x, w = cols[key]
            if hover and key == 'title':
                return _draw_scroll(p, QRect(r.x() + x, y, w - 8, h), value, font, color, self.view.tick_for((index.row(), y)))
            p.setFont(font)
            p.setPen(color)
            p.drawText(QRect(r.x() + x, y, w - 8, h), Qt.AlignVCenter | Qt.AlignLeft, QFontMetrics(font).elidedText(value, Qt.ElideRight, w - 8))
        sub = ' · '.join((v for v in (raw.get('artist'), (song.album or '').replace('_', ' ')) if v))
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
        for key, value in (('size', _sls_size(song.file_size_bytes)), ('time', song.duration or '–'), ('peers', str(len(raw.get('sources') or [1]))), ('speed', f'{_sls_size(raw.get('speed'))}/s')):
            if key in cols:
                text(key, value, self._cell, _dim(0.6))
        free = raw.get('free')
        text('status', '● ' + (tr('music.sls_ready') if free else tr('music.sls_queued', n=raw.get('queue', 0))), self._cell, QColor('#6fd3a0' if free else '#f0b45a'))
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
        self.key, self.reverse, self.count = ('status', False, '')

    def paintEvent(self, _):
        p = QPainter(self)
        cols = _sls_columns(self.width())
        for key, label, _w in (('title', 'music.col_title', 0), *_SLS_COLS):
            if key not in cols:
                continue
            label = tr(label)
            x, w = cols[key]
            if key == 'title':
                x = 10
                label = f'{label}  {self.count}'.strip()
            active = key == self.key
            if active:
                label += ' ↑' if self.reverse else ' ↓'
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
    picked_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.picked: dict = {}
        self._anchor = -1
        self._tick_init()
        self.setItemDelegate(_SlsDelegate(self))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setStyleSheet('QListWidget{background:transparent;border:none;}')

    def selected(self) -> list:
        return list(self.picked.values())

    def pick(self, *songs, on=None) -> None:
        for song in songs:
            if song.key in self.picked if on is None else not on:
                self.picked.pop(song.key, None)
            else:
                self.picked[song.key] = song
        self.viewport().update()
        self.picked_changed.emit()

    def clear_picked(self, *_) -> None:
        self.picked.clear()
        self._anchor = -1
        self.viewport().update()
        self.picked_changed.emit()

    def _zone(self, point) -> tuple:
        item = self.itemAt(point)
        if item is None:
            return (None, None)
        rect = self.visualItemRect(item)
        for name, box in (('sel', _check_rect(rect)), ('album', _SlsDelegate.album_button(rect)), ('dl', _SlsDelegate.button(rect))):
            if box.contains(point):
                return (item, name)
        return (item, None)

    def mousePressEvent(self, e):
        item, name = self._zone(e.position().toPoint())
        if e.button() == Qt.LeftButton and item is not None and not name:
            _hold_start_sls(self, item.data(Qt.UserRole))
        e.accept()

    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        self.viewport().setCursor(Qt.PointingHandCursor if self._zone(e.position().toPoint())[1] else Qt.ArrowCursor)

    def mouseReleaseEvent(self, e):
        held = _hold_end(self)
        item, name = self._zone(e.position().toPoint())
        if item is None or held:
            return
        song = item.data(Qt.UserRole)
        if e.button() == Qt.MiddleButton:
            if song.cover_url:
                _preview_cover(self, song.cover_url, song.title)
            return
        if e.button() != Qt.LeftButton:
            return
        if name == 'album':
            return self.album.emit(song)
        if name == 'dl':
            return self.download.emit(song)
        row, mods = self.row(item), e.modifiers()
        if mods & Qt.ShiftModifier and 0 <= self._anchor < self.count():
            lo, hi = sorted((self._anchor, row))
            return self.pick(*(self.item(i).data(Qt.UserRole) for i in range(lo, hi + 1)), on=True)
        if name == 'sel' or self.picked or mods & Qt.ControlModifier:
            self._anchor = row
            self.pick(song)

    def mouseDoubleClickEvent(self, e):
        item, name = self._zone(e.position().toPoint())
        if item is not None and not name and not self.picked:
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
        self.jid, self.song, self.dest, self.signals, self.sub = (jid, song, dest, signals, sub)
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
            path = sls.soulseek.download_song(self.song, self.dest, progress, self.cancelled.is_set, lambda t: self.signals.status.emit(self.jid, t))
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
        self.song, self.sub, self.job, self.iid, self.active = (song, sub, None, None, False)


def _sls_leaf(path: str) -> str:
    return path.replace('\\', '/').rstrip('/').rpartition('/')[2]


def _sls_detail(song) -> str:
    return ' · '.join((v for v in (song.duration, _sls_size(song.file_size_bytes)) if v))


class _SlsAlbumDialog(MessageBoxBase):
    def __init__(self, title: str, note: str, songs: list, parent=None, loading: bool=False):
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
        for label, state in ((tr('music.select_all'), True), (tr('music.unselect_all'), False)):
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
        self.cancelButton.setText(tr('music.cancel'))
        self.widget.setMinimumWidth(560)
        self._boxes = []
        self.set_songs(songs, note, loading)

    def set_songs(self, songs: list, note: str, loading: bool=False) -> None:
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
        self.yesButton.setText(tr('music.download_n', n=count))
        self.yesButton.setEnabled(count > 0)


class _SlsBrowseDialog(MessageBoxBase):
    _FLAGS = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable

    def __init__(self, user: str, parent=None):
        super().__init__(parent)
        self.alive = True
        self.finished.connect(lambda *_: setattr(self, 'alive', False))
        self.viewLayout.addWidget(SubtitleLabel(tr('music.sls_shares', user=user), self))
        self._note = CaptionLabel(tr('music.sls_loading_shared'), self)
        self.viewLayout.addWidget(self._note)
        self._bar = IndeterminateProgressBar(self)
        self._bar.setFixedHeight(3)
        self.viewLayout.addWidget(self._bar)
        self.filter = SearchLineEdit(self)
        self.filter.setPlaceholderText(tr('music.sls_filter_folders'))
        self.filter.textChanged.connect(self._apply_filter)
        self.viewLayout.addWidget(self.filter)
        self.tree = TreeWidget(self)
        self.tree.setHeaderHidden(True)
        self.tree.setFixedHeight(340)
        self._sync_timer = QTimer(self, singleShot=True, interval=0, timeout=self._sync)
        self.tree.itemChanged.connect(lambda *_: self._sync_timer.start())
        self.viewLayout.addWidget(self.tree)
        self.cancelButton.setText(tr('music.close'))
        self.widget.setMinimumWidth(640)
        self._sync()

    def fail(self, text: str) -> None:
        self._bar.stop()
        self._bar.hide()
        self._note.setText(text[:160])

    def set_tree(self, tree: dict) -> None:
        self._bar.stop()
        self._bar.hide()
        self._note.setText(tr('music.sls_folders_n', n=len(tree)) if tree else tr('music.sls_no_shared'))
        self.tree.blockSignals(True)
        self.tree.setUpdatesEnabled(False)
        for folder, songs in tree.items():
            top = QTreeWidgetItem([f'{_sls_leaf(folder) or folder}  ({len(songs)})'])
            top.setToolTip(0, folder)
            top.setData(0, Qt.UserRole, folder)
            top.setFlags(self._FLAGS | Qt.ItemFlag.ItemIsAutoTristate)
            top.setCheckState(0, Qt.CheckState.Unchecked)
            for song in songs:
                child = QTreeWidgetItem([f'{_sls_leaf(_sls_info(song)['filename'])}  ({_sls_detail(song)})'])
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
                hit = all((w in f'{head} {child.text(0).casefold()}' for w in words))
                child.setHidden(not hit)
                shown += hit
            top.setHidden(bool(words) and (not shown))

    def selection(self) -> list:
        out = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            songs = [top.child(j).data(0, Qt.UserRole) for j in range(top.childCount()) if not top.child(j).isHidden() and top.child(j).checkState(0) == Qt.CheckState.Checked]
            if songs:
                out.append((_sls_leaf(top.data(0, Qt.UserRole)), songs))
        return out

    def _sync(self) -> None:
        count = sum((len(songs) for _f, songs in self.selection()))
        self.yesButton.setText(tr('music.download_n', n=count))
        self.yesButton.setEnabled(count > 0)


class SoulseekView(QWidget):
    def _apply_locale(self, *_) -> None:

        def retext(combo, labels):
            for i, text in enumerate(labels):
                if i < combo.count():
                    combo.setItemText(i, text)
        if not hasattr(self, '_b_wish'):
            return
        self.search.setPlaceholderText(tr('music.sls_search_ph'))
        _live_tip(self.search, lambda: tr('music.sls_search_tip'))
        _live_tip(self.b_stop, lambda: tr('music.sls_stop'))
        retext(self.format, [tr('music.sls_fmt_all'), tr('music.quality_lossless'), 'MP3', tr('music.quality_other')])
        retext(self.peers, [tr('music.sls_peers_any')] + [tr('music.sls_peers_n', n=n) for n in _SLS_PEERS[1:]])
        retext(self.bitrate, [tr('music.sls_bitrate_any'), '192+ kbps', '256+ kbps', '320 kbps'])
        retext(self.order, [tr(label) for _key, label in _SLS_SORTS])
        self.free.setText(tr('music.sls_ready_only'))
        self.within.setPlaceholderText(tr('music.sls_filter_results'))
        _live_tip(self._b_account, lambda: tr('music.sls_account'))
        _live_tip(self._b_wish, lambda: tr('music.wishlist'))
    logout = Signal()

    def __init__(self, manager, toast, parent=None):
        super().__init__(parent)
        self._manager, self._toast = (manager, toast)
        self._songs: list = []
        self._shown: list = []
        self._tasks: dict[str, _SlsTask] = {}
        self._sid = 0
        self._user = ''
        self._stop_search = threading.Event()
        self._closed = False
        self._art: dict = {}
        self._art_index = (None, {})
        self._signals = _SlsSignals(self)
        self._signals.progress.connect(self._on_progress)
        self._signals.status.connect(self._on_status)
        self._signals.finished.connect(self._on_finished)
        self._signals.count.connect(self._on_count)
        self._signals.art.connect(self._on_art)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max(2, min(6, (os.cpu_count() or 4) // 2)))
        self._art_pool = QThreadPool(self)
        self._art_pool.setMaxThreadCount(max(1, min(3, (os.cpu_count() or 4) // 4)))
        self.toolbar = QWidget()
        bar = QHBoxLayout(self.toolbar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(10)
        self.search = SearchLineEdit(self.toolbar)
        self.search.setPlaceholderText(tr('music.sls_search_ph'))
        _live_tip(self.search, lambda: tr('music.sls_search_tip'))
        self.search.setFixedHeight(36)
        self.search.setMinimumWidth(160)
        self.search.setMaximumWidth(340)
        self.search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.search.returnPressed.connect(self.do_search)
        self.search.searchSignal.connect(lambda _q: self.do_search())
        self.b_stop = TransparentToolButton(FluentIcon.CLOSE, self.toolbar)
        _live_tip(self.b_stop, lambda: tr('music.sls_stop'))
        self.b_stop.clicked.connect(lambda: self._stop_search.set())
        self.b_stop.hide()
        self.filters = QWidget(self)
        self.format = ComboBox(self.filters)
        self.format.addItems([tr('music.sls_fmt_all'), tr('music.quality_lossless'), 'MP3', tr('music.quality_other')])
        self.peers = ComboBox(self.filters)
        self.peers.addItems([tr('music.sls_peers_any')] + [tr('music.sls_peers_n', n=n) for n in _SLS_PEERS[1:]])
        self.bitrate = ComboBox(self.filters)
        self.bitrate.addItems([tr('music.sls_bitrate_any'), '192+ kbps', '256+ kbps', '320 kbps'])
        self.order = ComboBox(self.filters)
        self.order.addItems([tr(label) for _key, label in _SLS_SORTS])
        self.free = CheckBox(tr('music.sls_ready_only'), self.filters)
        self.within = LineEdit(self.filters)
        self.within.setPlaceholderText(tr('music.sls_filter_results'))
        self.within.setClearButtonEnabled(True)
        self.within.setMaximumWidth(260)
        register_locale_refresh(self, self._apply_locale)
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
        _live_tip(account, lambda: tr('music.sls_account'))
        self._b_account = account
        account.clicked.connect(lambda: self._account_menu(account))
        wish = TransparentToolButton(FluentIcon.HEART, self.toolbar)
        _live_tip(wish, lambda: tr('music.wishlist'))
        self._b_wish = wish
        wish.clicked.connect(lambda: self._wish_menu(wish))
        self._wishes = _load_wishes()
        self._wish_busy = False
        self._wish_timer = QTimer(self)
        self._wish_timer.setInterval(300000)
        self._wish_timer.timeout.connect(self._check_wishes)
        self._wish_timer.start()
        bar.addStretch(1)
        bar.addWidget(self.b_stop)
        bar.addWidget(self.search)
        from .repacks_page import ToolCluster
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
        self.results.picked_changed.connect(self._on_selection)
        self.results.verticalScrollBar().valueChanged.connect(self._on_scroll)
        root.addWidget(self.results, 1)
        self.empty = _EmptyState(self)
        root.addWidget(self.empty, 1)
        self._selbar, self._sel_count = _selection_card(self, (
            (PrimaryPushButton, FluentIcon.DOWNLOAD, lambda: tr('music.download'), self._download_picked),
            (PushButton, FluentIcon.ACCEPT, lambda: tr('music.select_all'), lambda *_: self.results.pick(*self._shown, on=True)),
            (TransparentPushButton, FluentIcon.CLOSE, lambda: tr('music.unselect_all'), self.results.clear_picked)))
        root.addWidget(self._selbar)
        self._show_message(tr('music.sls_empty_title'), tr('music.sls_empty_hint'))

    def _show_message(self, title: str, hint: str='') -> None:
        self.empty.set_state(FluentIcon.SEARCH, title, hint)
        self.empty.show()
        self.header.hide()
        self.results.hide()
        self.filters.setVisible(title == tr('music.sls_nothing_matches'))

    def _on_order(self, index: int) -> None:
        self.header.key, self.header.reverse = (_SLS_SORTS[index][0], False)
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
        m.addAction(Action(FluentIcon.FOLDER, tr('music.sls_open_downloads'), triggered=self._open_folder))
        m.addAction(Action(FluentIcon.POWER_BUTTON, tr('music.sls_logout'), triggered=lambda: self.logout.emit()))
        m.exec(anchor.mapToGlobal(QPoint(0, anchor.height())))

    def set_user(self, name: str) -> None:
        self._user = name

    def reset(self) -> None:
        self._sid += 1
        self._stop_search.set()
        manager = self._manager()
        for jid, task in list(self._tasks.items()):
            if task.active and manager is not None and task.iid and (manager.get(task.iid) is not None):
                manager.cancel(task.iid)
            else:
                self._cancel(jid)
        self._songs, self._shown = ([], [])
        self.results.clear()
        self.results.clear_picked()
        self.loading.stop()
        self.b_stop.hide()
        self._show_message(tr('music.sls_empty_title'), tr('music.sls_empty_hint'))

    def shutdown(self) -> None:
        self._closed = True
        self._wish_timer.stop()
        self._stop_search.set()
        self._art_pool.clear()
        for task in self._tasks.values():
            if task.job is not None:
                task.job.cancelled.set()

    def do_search(self) -> None:
        query, user = (_clean_query(self.search.text()), '')
        if query.lower().startswith('user:'):
            head, _, query = query.partition(' ')
            user, query = (head[5:], query.strip())
        if not query or not sls.soulseek.online:
            return
        self._stop_search.set()
        self._stop_search = stop = threading.Event()
        self._sid = sid = self._sid + 1
        self._songs, self._shown = ([], [])
        self._art_pool.clear()
        self._art = {k: v for k, v in self._art.items() if v}
        self.results.clear()
        self.results.clear_picked()
        self.loading.start()
        self.b_stop.show()
        self._show_message(tr('music.sls_searching'))
        signals = self._signals
        submit(sls.soulseek.search, args=(query,), kwargs={'on_count': lambda n: signals.count.emit(sid, n), 'is_cancelled': stop.is_set, 'user': user}, on_done=lambda songs: self._found(sid, songs), on_error=lambda err: self._failed(sid, err))

    def _on_count(self, sid: int, n: int) -> None:
        if sid == self._sid and self.b_stop.isVisible():
            self.empty.body.setText(tr('music.sls_files_found', n=n))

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
        self._show_message(tr('music.sls_failed'), tr('music.sls_failed_hint'))
        self._toast('error', 'Soulseek', str(err)[:120], 4000)

    def _visible(self) -> list:
        kind = self.format.currentIndex()
        minimum = _SLS_PEERS[max(0, self.peers.currentIndex())]
        min_rate = _SLS_BITRATES[max(0, self.bitrate.currentIndex())]
        words = self.within.text().casefold().split()
        out = []
        for song in self._songs:
            ext = (song.ext or '').lower()
            group = 1 if ext in _SLS_LOSSLESS else 2 if ext == 'mp3' else 3
            if kind and group != kind or len(_sls_info(song).get('sources') or [1]) < minimum:
                continue
            if min_rate and group != 1 and ((song.bitrate or 0) < min_rate):
                continue
            raw = _sls_info(song)
            name = raw.get('_n') or raw.setdefault('_n', raw.get('filename', '').casefold().replace('_', ' '))
            if any((w[1:] in name if w.startswith('-') and len(w) > 1 else w not in name for w in words)):
                continue
            if self.free.isChecked() and (not _sls_info(song).get('free')):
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
            self.header.count = f'· {len(songs)}'
            self.header.show()
            self.header.update()
            self.results.show()
        elif self._songs:
            self._show_message(tr('music.sls_nothing_matches'), tr('music.sls_loosen'))
        else:
            self._show_message(tr('music.sls_no_results'), tr('music.sls_try_fewer'))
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
        if self._art_index[0] is not self._songs:
            index = {}
            for song in self._songs:
                index.setdefault(_sls_art_key(song), []).append(song)
            self._art_index = (self._songs, index)
        for song in self._art_index[1].get(key, ()):
            if not song.cover_url:
                song.cover_url = url
        self.results.viewport().update()

    def _on_selection(self) -> None:
        n = len(self.results.picked)
        self._selbar.setVisible(bool(n))
        self._sel_count.setProperty('n', n)
        self._sel_count.setText(f'{n} ' + tr('music.selected', 'selected'))

    def _download_picked(self, *_) -> None:
        self.download(self.results.selected())
        self.results.clear_picked()

    def _menu(self, song, pos) -> None:
        chosen = self.results.selected()
        if song not in chosen:
            chosen = [song]
        m = RoundMenu(parent=self)
        m.addAction(Action(FluentIcon.DOWNLOAD, tr('music.download_n', n=len(chosen)), triggered=lambda: self.download(chosen)))
        m.addAction(Action(FluentIcon.ALBUM, tr('music.sls_download_album'), triggered=lambda: self._open_album(song)))
        user = _sls_info(song).get('username')
        if user:
            m.addAction(Action(FluentIcon.PEOPLE, tr('music.sls_browse', user=user), triggered=lambda: self._browse(user)))
        if song.album:
            m.addAction(Action(FluentIcon.SEARCH, tr('music.sls_search_album'), triggered=lambda: self._search_for(song.album)))
        m.addAction(Action(FluentIcon.COPY, tr('music.sls_copy_filename'), triggered=lambda: self._copy(_sls_info(song).get('filename', ''))))
        m.exec(pos)

    def _open_album(self, song) -> None:
        user = _sls_info(song).get('username')
        folder = sls.dir_of(_sls_info(song).get('filename', ''))
        found = {path: other for other in self._songs for name, path in _sls_info(other).get('sources', []) if name == user and sls.dir_of(path) == folder}
        seed = list({s.download_url: s for s in found.values()}.values()) or [song]
        title = (song.album or tr('music.album')).replace('_', ' ')
        dialog = _SlsAlbumDialog(title, tr('music.sls_loading_folder'), self._album_tracks(song, found, seed), self.window(), loading=True)

        def done(songs):
            if not dialog.alive:
                return
            note = tr('music.sls_complete_folder', user=user) if songs else tr('music.sls_folder_failed', user=user)
            tracks = self._album_tracks(song, found, songs or seed)
            dialog.set_songs(tracks, f'{note} · {tr('music.n_tracks', n=len(tracks))}')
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
        submit(sls.soulseek.browse, args=(user,), priority=Priority.HIGH, on_done=lambda tree: dialog.alive and dialog.set_tree(tree), on_error=lambda err: dialog.alive and dialog.fail(str(err)))
        if dialog.exec():
            for folder, songs in dialog.selection():
                self.download(songs, folder)

    def _wish_menu(self, anchor) -> None:
        m = RoundMenu(parent=self)
        query = _clean_query(self.search.text())
        if query and (not query.lower().startswith('user:')) and all((w['q'] != query for w in self._wishes)):
            m.addAction(Action(FluentIcon.ADD, tr('music.sls_wish_add', q=query), triggered=lambda: self._wish_add(query)))
        for wish in self._wishes:
            label = wish['q'] + (f'  ({tr('music.sls_wish_new', n=wish['new'])})' if wish.get('new') else '')
            m.addAction(Action(FluentIcon.SEARCH, label, triggered=partial(self._wish_open, wish['q'])))
        if self._wishes:
            sub = RoundMenu(tr('music.remove'), self)
            for wish in self._wishes:
                sub.addAction(Action(FluentIcon.DELETE, wish['q'], triggered=partial(self._wish_remove, wish['q'])))
            m.addMenu(sub)
        if not m.actions():
            hint = Action(FluentIcon.HEART, tr('music.sls_wish_hint'))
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
        if self._wish_busy or self._closed or (not self._wishes) or (not sls.soulseek.online):
            return
        self._wish_busy = True
        wish = min(self._wishes, key=lambda w: w.get('at', 0))
        wish['at'] = time.time()
        submit(sls.soulseek.search, args=(wish['q'],), kwargs={'timeout': 15}, on_done=lambda songs: self._wish_done(wish, len(songs)), on_error=lambda _e: setattr(self, '_wish_busy', False))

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

    def download(self, songs: list, folder: str='') -> None:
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

    def _add(self, song, sub: str='') -> None:
        jid = uuid.uuid4().hex
        task = self._tasks[jid] = _SlsTask(song, sub)
        manager = self._manager()
        if manager is not None:
            task.iid = manager.add_external(game_name=song.title, console=_sls_info(song).get('username', ''), source='Soulseek', category='music', total_bytes=song.file_size_bytes or 0)
            manager.register_external_cancel(task.iid, lambda: self._cancel(jid), lambda: self._start(jid))
        self._start(jid)

    def _start(self, jid: str) -> None:
        task = self._tasks.get(jid)
        if task is None:
            return
        task.active = True
        task.job = _SlsJob(jid, task.song, _music_dir(), self._signals, task.sub)
        self._update(task, note=tr('music.sls_waiting'))
        self._pool.start(task.job)

    def _cancel(self, jid: str) -> None:
        task = self._tasks.get(jid)
        if task is None:
            return
        if task.job is not None:
            task.job.cancelled.set()
            if task.active and (not self._pool.tryTake(task.job)):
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
            self._update(task, downloaded_bytes=done, total_bytes=total or task.song.file_size_bytes or 0, speed_down_kbps=speed / 1024)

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
    _sls_tab = 4
    _fade_until = 0.0

    def __init__(self, parent=None):
        super().__init__(parent)
        global _tip_filter, _tip_filter_on
        if _tip_filter is not None and _alive(_tip_filter):
            QApplication.instance().removeEventFilter(_tip_filter)
            _tip_filter.deleteLater()
        _tip_filter = _TipFilter(self)
        _tip_filter_on = False
        apply_music_settings(quality_filters=list(QUALITY_TIERS))  # no filter UI: clear any saved selection
        self._player = MusicPreviewPlayer(self)
        self._preconnect_started = False
        self._store = PlaylistStore(self)
        self._dl_manager = None
        self._dl_speed: dict = {}
        self._dl_active: dict = {}
        self._dl_meta: dict = {}
        self._dl_adopted: set = set()
        self._songs: list = []
        self._keys: set = set()
        self._queue_src, self._queue_len = (None, -1)
        self._recent_save = QTimer(self)
        self._recent_save.setSingleShot(True)
        self._recent_save.setInterval(1500)
        self._recent_save.timeout.connect(lambda: submit(_save_recent, args=(list(self._recent_songs),)))
        self._recent_songs: list = _load_recent()
        self._local_songs: list = []
        self._local_ready = False
        self._local_saver = ThreadPoolExecutor(1)  # one worker: saves stay ordered and finish before exit
        self._dl_local: set = set()
        self._taste: dict = _load_taste()
        self._taste_save = QTimer(self)
        self._taste_save.setSingleShot(True)
        self._taste_save.setInterval(4000)
        self._taste_save.timeout.connect(lambda: submit(_save_taste, args=(json.dumps(self._taste, ensure_ascii=False),)))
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
        self._hover_pick = None
        self._hover_timer = QTimer(self, singleShot=True, interval=120, timeout=self._hover_warm)
        self._cancel_ev = threading.Event()
        self._sid = 0
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._main = SlideStack(self)
        root.addWidget(self._main, 1)
        self.bar = PlayBar(self._player, self)
        root.insertWidget(root.count(), self._build_selbar())
        root.addWidget(self.bar)
        self.mini, self._mini_col = None, None
        lib = QWidget()
        ll = QVBoxLayout(lib)
        ll.setContentsMargins(24, 12, 0, 0)
        ll.setSpacing(8)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 24, 0)
        self._pivot = Pivot(lib)
        self._pivot.addItem('songs', tr('music.songs'), lambda: (self._tabs.setCurrentIndex(0), self._show_algorithm(False)))
        self._pivot.addItem('recent', tr('music.recent'), lambda: self._tabs.setCurrentIndex(1))
        self._pivot.addItem('playlists', tr('music.playlists'), lambda: self._tabs.setCurrentIndex(2))
        self._pivot.addItem('local', tr('music.local'), lambda: self._tabs.setCurrentIndex(3))
        self._pivot.addItem('soulseek', 'Soulseek', lambda: self._tabs.setCurrentIndex(4))
        self._pivot.setCurrentItem('songs')
        self._search = SearchLineEdit(lib)
        self._search.setPlaceholderText(tr('music.search_placeholder'))
        self._search.setMinimumWidth(80)
        self._search.setMaximumWidth(340)
        self._search.setFixedHeight(36)
        self._search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._search.returnPressed.connect(self._on_search)
        self._search.searchSignal.connect(lambda _q: self._on_search())
        self._search.clearSignal.connect(self._on_search_cleared)
        from src.gui.stuff.search_history import attach as attach_search_history
        attach_search_history(self._search, 'music', lambda _text: self._on_search())
        _live_tip(self._search, lambda: tr('music.search_tip'))
        self._home_on = False
        self._b_local_files = TransparentToolButton(FluentIcon.ADD, lib)
        _live_tip(self._b_local_files, lambda: tr('music.add_files'))
        self._b_local_files.clicked.connect(self._local_add_files)
        self._b_pl_new = TransparentToolButton(FluentIcon.ADD, lib)
        _live_tip(self._b_pl_new, lambda: tr('music.new_playlist'))
        self._b_pl_new.clicked.connect(self._new_playlist)
        self._b_pl_import = TransparentToolButton(FluentIcon.DOWNLOAD, lib)
        _live_tip(self._b_pl_import, lambda: _t('music.import_playlist', 'Import playlist (CSV)'))
        self._b_pl_import.clicked.connect(self._import_playlist)
        self._b_recent_clear = TransparentToolButton(FluentIcon.DELETE, lib)
        _live_tip(self._b_recent_clear, lambda: tr('music.clear_recent'))
        self._b_recent_clear.clicked.connect(self._clear_recent)
        self._b_local_shuffle = TransparentToolButton(_SvgIcon('m_shuffle'), lib)
        self._b_local_shuffle.setIconSize(QSize(22, 22))
        _live_tip(self._b_local_shuffle, lambda: tr('music.shuffle'))
        self._b_local_shuffle.clicked.connect(self._local_shuffle)
        self._b_local_folder = TransparentToolButton(FluentIcon.FOLDER, lib)
        _live_tip(self._b_local_folder, lambda: tr('music.add_folder'))
        self._b_local_folder.clicked.connect(self._local_add_folder)
        self._b_view = TransparentToolButton(getattr(FluentIcon, 'APPLICATION', FluentIcon.MENU), lib)
        _live_tip(self._b_view, lambda: tr('music.grid_view'))
        self._b_view.clicked.connect(self._toggle_view)
        self._b_select = TransparentToolButton(FluentIcon.CHECKBOX, lib)
        _live_tip(self._b_select, lambda: tr('music.select_all'))
        self._b_select.clicked.connect(self._toggle_select_all)
        self._b_home = TransparentToolButton(FluentIcon.HOME, lib)
        _live_tip(self._b_home, lambda: tr('music.discover'))
        self._b_home.clicked.connect(self._go_home)
        self._b_home.hide()
        self._b_refresh = TransparentToolButton(FluentIcon.SYNC, lib)
        self._b_refresh.setToolTip(tr('repacks.refresh_tooltip'))
        self._b_refresh.clicked.connect(self._on_refresh)
        self._b_algo = TransparentToolButton(FluentIcon.PEOPLE, lib)
        _live_tip(self._b_algo, lambda: tr('music.algorithm', 'Customize algorithm'))
        self._b_algo.clicked.connect(lambda *_: self._show_algorithm(self._songs_stack.currentIndex() == 0))
        self._b_cancel = TransparentToolButton(FluentIcon.CLOSE, lib)
        self._b_cancel.hide()
        self._b_cancel.clicked.connect(self._on_cancel)
        top.addWidget(self._pivot)
        self._sls_toolbar_holder = QWidget(lib)
        stl = QHBoxLayout(self._sls_toolbar_holder)
        stl.setContentsMargins(0, 0, 0, 0)
        stl.setSpacing(0)
        top.addWidget(self._sls_toolbar_holder, 1)
        from .repacks_page import ToolCluster
        cluster = self._cluster = ToolCluster(lib)
        for b in (self._b_pl_new, self._b_pl_import, self._b_recent_clear, self._b_local_shuffle, self._b_local_files, self._b_local_folder, self._b_algo, self._b_refresh, self._b_home, self._b_view, self._b_select):
            b.setFixedSize(32, 32)
            cluster.addWidget(b)
        top.setSpacing(8)
        for w in (self._b_cancel, self._search, cluster):
            top.addWidget(w)
        ll.addLayout(top)
        self._loading = IndeterminateProgressBar(lib, start=False)
        self._loading.setFixedHeight(3)
        loading_wrap = QWidget(lib)
        lwl = QHBoxLayout(loading_wrap)
        lwl.setContentsMargins(0, 0, 24, 0)
        lwl.setSpacing(0)
        lwl.addWidget(self._loading)
        ll.addWidget(loading_wrap)
        self._tabs = QStackedWidget(lib)
        ll.addWidget(self._tabs, 1)
        st = QWidget()
        sl = QVBoxLayout(st)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)
        self._artist_hdr = ArtistHeader(st)
        self._artist_cur = ''
        sl.addWidget(self._artist_hdr)
        self.results = SongSwitch(parent=st)
        for view in (self.results.list, self.results.tiles):
            bar = view.verticalScrollBar()
            bar.valueChanged.connect(partial(self._scrolled, bar))
        self._grid_mode = False
        self._artist_hdr.attach(self.results.list.viewport(), self.results.tiles.viewport())
        sl.addWidget(self.results, 1)
        self._empty = _EmptyState(st)
        sl.addWidget(self._empty, 1)
        self._empty_search = SearchLineEdit(self._empty)
        self._empty_search.setPlaceholderText(tr('music.search_placeholder'))
        self._empty_search.setFixedSize(380, 40)
        self._empty_search.returnPressed.connect(self._prompt_search)
        self._empty_search.searchSignal.connect(lambda _q: self._prompt_search())
        self._empty.layout().addSpacing(10)
        self._empty.layout().addWidget(self._empty_search, 0, Qt.AlignmentFlag.AlignHCenter)
        self._empty_search.hide()
        self._discover = DiscoverView(st)
        sl.addWidget(self._discover, 1)
        self._discover.hide()
        self._discover_done = False
        self._show_empty('start')
        self._songs_stack = QStackedWidget()
        self._songs_stack.addWidget(st)
        self._tabs.addWidget(self._songs_stack)
        recent = QWidget()
        rl = QVBoxLayout(recent)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        self._recent_content = QWidget(recent)
        rc = QVBoxLayout(self._recent_content)
        rc.setContentsMargins(0, 0, 0, 0)
        rc.setSpacing(8)
        self.recent = SongSwitch(parent=self._recent_content)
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
        hl.addWidget(self.grid, 1)
        self._pl_empty = _EmptyState(home)
        hl.addWidget(self._pl_empty, 1)
        pt.addWidget(home)
        detail = QWidget()
        dl = QVBoxLayout(detail)
        dl.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        head.setSpacing(14)
        b_back = TransparentToolButton(FluentIcon.RETURN, detail)
        b_back.clicked.connect(self._close_playlist)
        self._pl_cover = Cover(120, 8, detail)
        self._pl_cover.set_previewable(True)
        self._pl_cover.clicked.connect(lambda url: _preview_cover(self, url, self._pl_name.text()))
        info = QVBoxLayout()
        self._pl_name = SubtitleLabel('', detail)
        self._pl_name.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
        self._pl_count = CaptionLabel('', detail)
        brow = QHBoxLayout()
        b_play = PrimaryPushButton(_SvgIcon('m_play'), tr('music.play_all'), detail)
        b_shuf = PushButton(_SvgIcon('m_shuffle'), tr('music.shuffle'), detail)
        for b in (b_play, b_shuf):
            b.setIconSize(QSize(22, 22))
        b_dlall = PushButton(FluentIcon.DOWNLOAD, tr('music.download_all'), detail)
        b_ren = ToolButton(FluentIcon.EDIT, detail)
        b_del = ToolButton(FluentIcon.DELETE, detail)
        brow.setSpacing(8)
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
        self.pl_songs = SongSwitch(True, parent=detail)
        dl.addWidget(self.pl_songs, 1)
        pt.addWidget(detail)
        self._pl_stack = pt
        self._tabs.addWidget(pt)
        self._local_holder = QStackedWidget()
        self._tabs.addWidget(self._local_holder)
        self._sls_lazy = LazyTab(self._build_soulseek_tab, lib)
        self._tabs.addWidget(self._sls_lazy)
        self._algo = _AlgorithmPage(self._taste, self._taste_save.start, lambda: self._show_algorithm(False), lib)
        self._songs_stack.addWidget(self._algo)
        self._search.textChanged.connect(lambda _: self._show_algorithm(False))
        self._search.returnPressed.connect(lambda: self._show_algorithm(False))
        self._shown_tabs, self._sls_saved, self._sls_prefill = ({0}, None, None)
        self._tabs.currentChanged.connect(self._sync_toolbars)
        self._tabs.currentChanged.connect(self._on_tab_shown)
        self._sync_toolbars()
        self._main.set_base(lib)
        self.view = PlayingView()
        self._main.set_over(self.view)
        self._full = None
        for name, lst in (('results', self.results), ('pl', self.pl_songs), ('queue', self.view.queue), ('recent', self.recent)):
            lst.play.connect(self._player.jump if name == 'queue' else partial(self._on_play_song, name))
            lst.download.connect(self._on_download)
            lst.add.connect(self._on_add_to_playlist)
        for lst in (self.results, self.pl_songs, self.recent):
            lst.hover.connect(self._hover_song)
        self.view.queue.hover.connect(self._hover_song)
        self.pl_songs.remove.connect(lambda s: self._store.remove_song(self._cur_pl, s.key))
        self.pl_songs.remove_many.connect(self._sel_remove_playlist)
        self.grid.open.connect(self._open_playlist)
        self._discover.save_album.connect(self._save_album)
        _SEL.clear()
        _SEL_BUS.changed.connect(self._sync_sel)
        _SEL_BUS.batch.connect(self._on_sel_batch)
        _SEL_BUS.enqueue.connect(self._enqueue)
        self._player.queue_changed.connect(self._refresh_queue)
        self.view.queue.remove.connect(lambda s: self._remove_queued([s]))
        self.view.queue.remove_many.connect(self._remove_queued)
        for keys, slot in ((('Ctrl+A',), self._select_all_current),):
            QShortcut(QKeySequence(*keys), self, activated=slot).setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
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
        self.bar.mini_requested.connect(self._toggle_mini)
        _NAV.update(artist=self._open_artist_by_name, album=self._open_album_by_name)
        self.bar.artist_requested.connect(self._open_artist_by_name)
        self._discover.artist.connect(self._open_artist_by_name)
        self.view.full_requested.connect(self._open_full)
        self.bar.cover.loaded.connect(self._extract_colors)
        self.bar.add_requested.connect(self._add_current)
        self.bar.cast_requested.connect(self._open_cast)
        self.bar.hide()
        self._player.state_changed.connect(lambda _s: _after_paint(self._check_idle))
        self._player.state_changed.connect(lambda st: self.view.set_playing(st == 'playing'))
        self._player.state_changed.connect(lambda st: self.view.lyrics.run(st == 'playing'))
        self._player.level.connect(self.view.set_level)
        self.view.active.connect(self._player.tap_levels)
        self.view.set_playing(self._player.is_playing)
        self.view.online_toggled.connect(self._on_prefer_online)
        self.view.lyrics.seek.connect(self._player.seek)
        self._discover.song.connect(self._play)
        self._discover.view_changed.connect(self._sync_actions)
        self._discover.hover_song.connect(self._hover_song)
        self._discover.collection.connect(self._open_collection)
        self._discover.add.connect(self._on_add_to_playlist)
        self._discover.album_query.connect(self._open_album_by_name)
        self._discover.download.connect(self._on_download)
        self._player.crossfade_started.connect(self._on_crossfade)
        self._player.rate_changed.connect(self.view.lyrics.reset_rate)
        self._player.song_changed.connect(self._on_song_changed)
        self._player.song_changed.connect(self._cast_follow)
        self._cast_repause = False
        from ..stuff.cast_ui import get_cast_controller
        _ctl = get_cast_controller()
        _ctl.state_changed.connect(lambda *_: self._cast_sync_pause())
        _ctl.returned.connect(self._cast_returned)
        _ctl.progress.connect(self.bar.cast_progress)
        _ctl.finished.connect(self._cast_finished)
        self._player.state_changed.connect(self._cast_hold)
        self._player.position_changed.connect(self._on_position)
        self._player.position_changed.connect(self._on_continue_tick)
        self._player.state_changed.connect(lambda st: st != 'playing' and self._on_continue_tick(self._player.position, True))
        self._player.error.connect(self._on_playback_error)
        for area in self.findChildren(SmoothScrollArea):
            area.verticalScrollBar().setSingleStep(60)
        seed = next((x for x in self._recent_songs if stream.is_sentinel(x.download_url)), None)
        cached = _load_discover()
        if cached:
            self._on_discover(cached)
        self._discover_flags = _disc_flags()
        self._warm_args = (seed,)
        QTimer.singleShot(350, self, self._start_background_work)
        register_locale_refresh(self, self._apply_locale)
        self._update_recent_empty()

    def _start_background_work(self) -> None:
        submit(credentials.load, args=('soulseek',), on_done=self._sls_restore)
        spawn(ytmusic.warmup)
        stream.preconnect()
        stream.warm(self._recent_songs[:3], heads=1)
        submit(_local_load, on_done=self._local_loaded, on_error=lambda e: logger.warning('Could not load local library: %s', e))
        submit(_tools_job, pool=DL)
        submit(_discover_job, args=(self._warm_args[0], self._taste, self._discover_flags), on_done=self._on_discover, on_error=self._on_discover_failed)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.bar.apply_customization()
        if not self._preconnect_started:
            self._preconnect_started = True
            QTimer.singleShot(900, self, stream.preconnect)
        if getattr(self, '_discover_flags', None) not in (None, _disc_flags()):
            self._refresh_discover()

    def _on_refresh(self) -> None:
        if self._tabs.currentIndex() == 3:
            return self._local_rescan()
        if self._empty_kind == 'start' or not self._songs:
            ytmusic._TTL = 1
            _artist_hits.clear()
            self._refresh_discover()
            QTimer.singleShot(30000, lambda: setattr(ytmusic, '_TTL', 6 * 60 * 60))
        elif self._search.text().strip():
            ytmusic._TTL = 1
            self._on_search()
            QTimer.singleShot(30000, lambda: setattr(ytmusic, '_TTL', 6 * 60 * 60))

    def _scrolled(self, bar, value: int) -> None:
        q = getattr(self, '_more_q', '')
        if not q or getattr(self, '_more_busy', False) or value < bar.maximum() - 400:
            return
        self._more_busy, sid = (True, self._sid)
        submit(ytmusic.search_songs, args=(q, max(len(self._songs) + 50, len(self._songs) * 2)), on_done=partial(self._more_got, sid), on_error=lambda _e: setattr(self, '_more_busy', False))

    def _more_got(self, sid: int, songs: list) -> None:
        self._more_busy = False
        if sid != self._sid:
            return
        before = len(self._songs)
        self._on_batch(sid, songs)
        if len(self._songs) == before:
            self._more_q = ''

    def _show_algorithm(self, on: bool) -> None:
        if on == bool(self._songs_stack.currentIndex()):
            return
        if on:
            self._algo.load()
        self._songs_stack.setCurrentIndex(int(on))
        self._sync_actions()
        if not on and self._algo.dirty:
            self._algo.dirty = False
            self._refresh_discover()

    def open_release(self, cid: str) -> None:
        self._pivot.setCurrentItem('songs')
        self._tabs.setCurrentIndex(0)
        self._open_collection('Album', cid)

    def _refresh_discover(self) -> None:
        seed = next((x for x in self._recent_songs if stream.is_sentinel(x.download_url)), None)
        self._discover_flags = _disc_flags()
        submit(_discover_job, args=(seed, self._taste, self._discover_flags), on_done=self._on_discover, on_error=self._on_discover_failed)

    def _remember(self, song) -> None:
        key = song.key
        _taste_note(self._taste, song)
        self._taste_save.start()
        if self._recent_songs and self._recent_songs[0].key == key:
            return
        self._recent_songs = [s for s in self._recent_songs if s.key != key]
        self._recent_songs.insert(0, song)
        del self._recent_songs[_RECENT_LIMIT:]
        if 1 in self._shown_tabs:
            self.recent.set_songs(self._recent_songs)
            self.recent.set_playing(self._cur_key)
        self._update_recent_empty()
        self._recent_save.start()

    def _update_recent_empty(self) -> None:
        empty = not self._recent_songs
        self._recent_empty.set_state(FluentIcon.HISTORY, tr('music.no_recent_title'), tr('music.no_recent_hint'))
        self._recent_empty.setVisible(empty)
        self._recent_content.setVisible(not empty)
        self._sync_actions()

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
        if self._player.current_song is None and (not self._player.is_playing):
            self.bar.hide()
            if self.mini is not None:
                self.mini.hide()
            self._main.set_open(False, animate=False)
            self._on_song_changed(None)

    def _restore_main(self) -> None:
        self.mini.hide()
        w = self.window()
        if w.isMinimized():
            w.setWindowState(w.windowState() & ~Qt.WindowMinimized)
        w.show()
        w.raise_()
        w.activateWindow()

    def _toggle_mini(self) -> None:
        if self.mini is not None and self.mini.isVisible():
            self.mini.hide()
            return
        if self.mini is None:
            self.mini = MiniPlayer(self._player)
            self.mini.restore.connect(self._restore_main)
            self.mini.add.connect(self._mini_add)
            self.mini.volume.connect(self.bar.vol.setValue)
            if self._mini_col is not None:
                self.mini.set_color(self._mini_col)
        self.mini.open()

    def _open_playing(self, tab: int=0) -> None:
        cur = self.view.stack.currentIndex()
        if self._main.is_open and cur == tab:
            if tab:
                self.view.show_tab(0)
            else:
                self._main.set_open(False)
            return
        self.view.show_tab(tab)
        self._main.set_open(True)
        QTimer.singleShot(300, self._want_lyrics)

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key_Escape:
            if _SEL:
                self._sel_clear()
                return
            if self._main.is_open:
                self._main.set_open(False)
                return
            if self._cur_pl is not None:
                self._close_playlist()
                return
        super().keyPressEvent(e)

    def _prompt_search(self) -> None:
        self._search.setText(self._empty_search.text())
        self._on_search()

    def _prompting(self) -> bool:
        return self._empty_on and self._empty_kind == 'start' and self._discover_done

    def _sync_search(self) -> None:
        tab = self._tabs.currentIndex()
        prompt = tab == 0 and self._prompting()
        self._empty_search.setVisible(prompt)
        self._search.setVisible(not prompt and tab != self._sls_tab)

    def _render_empty(self) -> None:
        if self._prompting():
            self._empty.set_state(FluentIcon.MUSIC, tr('music.discover_title'), tr('music.discover_hint'))
        elif self._empty_kind == 'none':
            self._empty.set_state(FluentIcon.SEARCH, tr('music.no_results_title'), tr('music.no_results_hint'))
        else:
            self._empty.set_loading(True)
        self._sync_search()

    def _show_empty(self, kind: str) -> None:
        self._empty_kind = kind
        self._set_home(kind != 'start')
        home = kind == 'start' and self._discover.filled
        self._empty_on = not home
        self._discover.setVisible(home)
        self._empty.setVisible(not home)
        self.results.hide()
        self._render_empty()
        if hasattr(self, '_songs_stack'):
            self._sync_actions()

    def _set_home(self, on: bool) -> None:
        self._home_on = on
        self._b_home.setVisible(on and self._tabs.currentIndex() != 3)

    def _hide_empty(self) -> None:
        self._empty_on = False
        self._set_home(True)
        self._empty.hide()
        self._discover.hide()
        self.results.show()
        self._sync_search()
        self._sync_actions()

    def _apply_locale(self, *_):
        if not hasattr(self, '_b_home'):
            return
        _live_tip(self._b_pl_new, lambda: tr('music.new_playlist'))
        _live_tip(self._b_pl_import, lambda: _t('music.import_playlist', 'Import playlist (CSV)'))
        _live_tip(self._b_recent_clear, lambda: tr('music.clear_recent'))
        self._pivot.setItemText('songs', tr('music.songs'))
        _live_tip(self._search, lambda: tr('music.search_tip'))
        self._b_view.setToolTip(tr('music.list_view') if getattr(self, '_grid_mode', False) else tr('music.grid_view'))
        self._b_refresh.setToolTip(tr('music.rescan') if self._tabs.currentIndex() == 3 else tr('repacks.refresh_tooltip', 'Refresh'))
        _live_tip(self._b_home, lambda: tr('music.discover'))
        _live_tip(self._b_select, lambda: tr('music.select_all'))
        if hasattr(self, '_sls_user'):
            self._sls_user.setPlaceholderText(tr('music.sls_username'))
            self._sls_pass.setPlaceholderText(tr('music.sls_password'))
            self._sls_login.setText(tr('music.sls_login'))
            self._sls_register.setText(tr('music.sls_register'))
            _live_tip(self._sls_register, lambda: tr('music.sls_register_tip'))
            self._sls_forgot.setText(tr('music.sls_forgot'))
        self._update_playlists_empty()
        self._update_recent_empty()
        self._search.setPlaceholderText(tr('music.search_placeholder'))
        self._pivot.setItemText('playlists', tr('music.playlists'))
        self._pivot.setItemText('recent', tr('music.recent'))
        self._pivot.setItemText('local', tr('music.local'))
        _live_tip(self._b_local_shuffle, lambda: tr('music.shuffle'))
        _live_tip(self._b_local_files, lambda: tr('music.add_files'))
        _live_tip(self._b_local_folder, lambda: tr('music.add_folder'))
        self._update_local_empty()
        self._render_empty()
        if getattr(self._discover, 'filled', False):
            self._discover.fill(self._discover._data)

    def _on_tab_shown(self, i: int) -> None:
        if i in self._shown_tabs:
            return
        self._shown_tabs.add(i)
        if i == 1:
            self.recent.set_songs(self._recent_songs)
            self.recent.set_playing(self._cur_key)
            self._update_recent_empty()
            stream.warm(self._recent_songs[:3], heads=1)
        elif i == 2:
            self._refresh_playlists()
        elif i == 3:
            self._ensure_local()
            self._sync_actions()
        elif i == self._sls_tab:
            self._ensure_soulseek()
            self._sync_toolbars()
            if self._sls_saved:
                saved, self._sls_saved = (self._sls_saved, None)
                self._sls_connect(*saved, save=False)

    def _ensure_local(self) -> None:
        if hasattr(self, 'local_songs'):
            return
        page = self._build_local()
        self._local_holder.addWidget(page)
        self._local_holder.setCurrentWidget(page)
        self.local_songs.set_grid(getattr(self, '_grid_mode', False))
        self.local_songs.play.connect(partial(self._on_play_song, 'local'))
        self.local_songs.download.connect(self._on_download)
        self.local_songs.add.connect(self._on_add_to_playlist)
        self.local_songs.hover.connect(self._hover_song)
        self.local_songs.set_songs(self._local_songs)
        self.local_songs.set_playing(self._cur_key)

    def _ensure_soulseek(self) -> None:
        self._sls_lazy.ensure()

    def _build_soulseek_tab(self) -> QWidget:
        stack = self._build_soulseek()
        self._sls_toolbar_holder.layout().addWidget(self._sls_view.toolbar)
        self._sls_toolbar = self._sls_view.toolbar
        saved = self._sls_saved or getattr(self, '_sls_prefill', None)
        if saved:
            self._sls_user.setText(saved[0])
            self._sls_pass.setText(saved[1])
        self._sls_prefill = None
        return stack

    def _discover_list(self):
        return None if self._discover.isHidden() else self._discover.switch

    def _view_supported(self) -> bool:
        tab = self._tabs.currentIndex()
        if tab == 0:
            return not self._songs_stack.currentIndex() and (not self.results.isHidden() or (not self._discover.isHidden() and self._discover.expanded is not None))
        if tab == 1:
            return bool(self._recent_songs)
        if tab == 2:
            return self._cur_pl is not None
        return tab == 3 and bool(getattr(self, '_local_songs', None))

    def _sync_actions(self) -> None:
        tab = self._tabs.currentIndex()
        self._b_view.setVisible(self._view_supported())
        self._b_pl_new.setVisible(tab == 2 and self._cur_pl is None and bool(self._store.all_playlists()))
        self._b_pl_import.setVisible(tab == 2 and self._cur_pl is None)
        self._b_recent_clear.setVisible(tab == 1 and bool(self._recent_songs))
        self._b_select.setVisible(tab != self._sls_tab)
        self._b_select.setEnabled(bool(self._active_songs()))

    def _sync_toolbars(self, *_) -> None:
        tab = self._tabs.currentIndex()
        sls_tab = self._sls_tab
        self._cluster.setVisible(tab != sls_tab)
        self._sync_search()
        self._show_selbar()
        local = tab == 3
        self._sync_actions()
        self._b_local_shuffle.setVisible(local)
        self._b_local_files.setVisible(local)
        self._b_local_folder.setVisible(local)
        self._b_algo.setVisible(tab == 0)
        self._b_home.setVisible(self._home_on and not local)
        self._b_refresh.setToolTip(tr('music.rescan') if local else tr('repacks.refresh_tooltip', 'Refresh'))
        if hasattr(self, '_sls_view'):
            self._sls_view.toolbar.setVisible(tab == sls_tab and sls.soulseek.state == 'online')

    def _build_local(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.local_songs = SongSwitch(True, parent=page)
        self.local_songs.remove.connect(self._local_remove)
        v.addWidget(self.local_songs, 1)
        self._local_empty = _EmptyState(page)
        v.addWidget(self._local_empty, 1)
        self._update_local_empty()
        return page

    def _update_local_empty(self) -> None:
        if not hasattr(self, 'local_songs'):
            return
        empty = self._local_ready and not self._local_songs
        self._local_empty.set_state(FluentIcon.FOLDER, tr('music.local_empty_title'), tr('music.local_empty_hint'))
        self._local_empty.setVisible(empty)
        self.local_songs.setVisible(not empty)
        self._sync_actions()

    def _local_loaded(self, songs: list) -> None:
        if self._local_ready:
            return
        self._local_ready = True
        added = self._local_songs  # downloaded or scanned while loading
        self._local_songs = _local_sort(list({str(s.download_url): s for s in [*songs, *added]}.values())) if added else songs
        self._dl_local |= {_match_key(s) for s in self._local_songs}
        if added:
            self._save_local()
        if hasattr(self, 'local_songs'):
            self.local_songs.set_songs(self._local_songs)
            self.local_songs.set_playing(self._cur_key)
        self._update_local_empty()

    def _save_local(self) -> None:
        if self._local_ready:  # never overwrite the file with a partial list
            self._local_saver.submit(_local_save, list(self._local_songs))

    def _local_shuffle(self) -> None:
        songs = [s for s in self._local_songs if _playable(s)]
        random.shuffle(songs)
        if songs:
            self._play(songs[0], songs)

    def _local_add_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, tr('music.add_files'), _music_dir(), _LOCAL_FILTER)
        if paths:
            self._import_local(paths)

    def _local_add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr('music.add_folder'), _music_dir())
        if folder:
            self._import_local([folder])

    def _local_rescan(self) -> None:
        paths = [s.download_url for s in self._local_songs if isinstance(s.download_url, str)]
        if not paths:
            self._local_add_folder()
            return
        self._import_local(paths)

    def _import_local(self, paths: list) -> None:
        if not paths:
            return
        self._loading.start()
        self._toast('info', tr('music.local'), tr('music.local_scanning'), 2000)
        known = {str(s.download_url): s for s in self._local_songs}
        submit(_local_scan, args=(list(paths), known), on_done=self._local_scanned, on_error=self._local_scan_failed, pool=CPU, priority=Priority.LOW, owner=self)

    def _local_scanned(self, songs: list) -> None:
        self._loading.stop()
        if not songs:
            self._toast('warning', tr('music.local'), tr('music.local_none'))
            return
        by_path = {str(s.download_url): s for s in self._local_songs}
        added = 0
        for song in songs:
            key = str(song.download_url)
            if key not in by_path:
                added += 1
            by_path[key] = song
        self._local_songs = _local_sort(list(by_path.values()))
        self._save_local()
        self._dl_local = {_match_key(s) for s in self._local_songs}
        if hasattr(self, 'local_songs'):
            self.local_songs.set_songs(self._local_songs)
            self.local_songs.set_playing(self._cur_key)
        self._update_local_empty()
        text = tr('music.local_added', n=added) if added else tr('music.local')
        self._toast('success', tr('music.local'), text, 2500)

    def _local_scan_failed(self, _error) -> None:
        self._loading.stop()
        self._toast('error', tr('music.local'), tr('music.local_failed'), 3000)

    def _local_remove(self, song) -> None:
        path = str(getattr(song, 'download_url', '') or '')
        self._local_songs = [s for s in self._local_songs if str(s.download_url) != path]
        self._save_local()
        self._dl_local = {_match_key(s) for s in self._local_songs}
        if hasattr(self, 'local_songs'):
            self.local_songs.set_songs(self._local_songs)
            self.local_songs.set_playing(self._cur_key)
        self._update_local_empty()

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
        _live_tip(self._sls_register, lambda: tr('music.sls_register_tip'))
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
        submit(credentials.load, args=('soulseek',), on_done=self._sls_show_saved, on_error=lambda _e: self._sls_show_saved(None))

    def _sls_show_saved(self, saved) -> None:
        if not saved:
            MessageBox(tr('music.sls_recover'), tr('music.sls_no_saved'), self.window()).exec()
            return
        self._sls_user.setText(saved[0])
        self._sls_pass.setText(saved[1])
        box = MessageBox(tr('music.sls_recover'), tr('music.sls_found_saved').format(u=saved[0]), self.window())
        if box.exec():
            _copy_text(saved[1])
            self._toast('success', 'Soulseek', tr('music.sls_copied'), 2000)

    def _sls_refresh(self) -> None:
        if not hasattr(self, '_sls_stack') or not hasattr(self, '_sls_view'):
            return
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
        submit(fn, args=(name, 6), on_done=partial(self._pick_collection, kind), on_error=lambda e: (self._loading.stop(), self._toast('error', 'YouTube Music', str(e)[:120], 4000)))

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
                label += f' · {hit['artist']}'
            m.addAction(Action(label, triggered=partial(self._open_collection, kind, hit['id'])))
        m.exec(self._search.mapToGlobal(QPoint(0, self._search.height())))

    def _open_album_by_name(self, title: str, artist: str) -> None:
        self._loading.start()
        submit(ytmusic.search_albums, args=(f'{title} {artist}'.strip(), 5), on_done=partial(self._album_found, title), on_error=lambda e: (self._loading.stop(), self._toast('error', 'YouTube Music', str(e)[:120], 4000)))

    def _album_found(self, title: str, hits: list) -> None:
        self._loading.stop()
        if not hits:
            return self._toast('info', 'YouTube Music', tr('music.sls_none'))
        best = next((h for h in hits if (h.get('title') or '').casefold() == title.casefold()), hits[0])
        self._open_collection('Album', best['id'])

    def _go_home(self) -> None:
        self._show_algorithm(False)
        self._cancel_ev.set()
        if self._token is not None:
            cancel(self._token)
            self._token = None
        self._sid += 1
        self._artist_cur = ''
        self._artist_hdr.hide()
        self._songs, self._keys = ([], set())
        self.results.clear()
        self._loading.stop()
        self._b_cancel.hide()
        self._search.clear()
        self._show_empty('start')

    def _open_full(self) -> None:
        if self._full is None:
            self._full = self.view._full = FullLyrics(self.view, self._player, self.bar)
            self._full.artist_requested.connect(lambda n: (self._full.close(), self._open_artist_by_name(n)))
        self._full.open()

    def _open_artist_by_name(self, name: str) -> None:
        if self._main.is_open:
            self._main.set_open(False)
        self._loading.start()
        submit(ytmusic.search_artists, args=(name, 1), on_done=self._artist_found, on_error=lambda e: (self._loading.stop(), self._toast('error', 'YouTube Music', str(e)[:120], 4000)))

    def _artist_found(self, hits: list) -> None:
        self._loading.stop()
        if hits:
            self._open_collection('Artist', hits[0]['id'])

    def _open_collection(self, kind: str, cid: str) -> None:
        self._show_algorithm(False)
        fn = {'Album': ytmusic.album_songs, 'Artist': _artist_all, 'Playlist': ytmusic.playlist_songs}[kind]
        self._artist_hdr.hide()
        self._artist_cur = cid if kind == 'Artist' else ''
        self._loading.start()
        submit(fn, args=(cid,), on_done=partial(self._on_collection, cid=cid), on_error=lambda e: (self._loading.stop(), self._toast('error', 'YouTube Music', str(e)[:120], 4000)))

    def _on_collection(self, songs: list, cid: str='') -> None:
        self._loading.stop()
        if cid and cid == self._artist_cur:
            submit(ytmusic.artist_info, args=(cid,), on_done=lambda info, c=cid: info.get('name') and c == self._artist_cur and self._artist_hdr.show_info(info))
        if not songs:
            return self._toast('info', 'YouTube Music', tr('music.sls_none'))
        self._sid += 1
        self._more_q = ''
        self._songs, self._keys = (list(songs), {s.key for s in songs})
        self.results.set_songs(self._songs)
        self._pivot.setCurrentItem('songs')
        self._tabs.setCurrentIndex(0)
        self._hide_empty()
        stream.warm(self._songs[:8], heads=1)

    def _on_discover_failed(self, _err) -> None:
        QTimer.singleShot(8000, self._retry_discover)

    def _retry_discover(self) -> None:
        try:
            if self._empty_kind == 'start' and not self._discover.filled:
                self._refresh_discover()
        except RuntimeError:
            pass

    def _on_discover(self, data: dict) -> None:
        self._discover_done = True
        sig = (tuple(sorted(data.get('flags', {}).items())), tuple((tuple((s.key for s in data[k])) for k in ('radio', 'mix', 'library', 'songs'))), tuple((tuple((a['id'] for a in data[k])) for k in ('albums', 'artists', 'your_artists', 'new_from'))))
        if sig == getattr(self, '_discover_sig', None):
            return
        self._discover_sig = sig
        self._discover.fill(data)
        if self._empty_kind == 'start' and self._empty_on:
            self._show_empty('start')

    def _sls_restore(self, saved) -> None:
        if not saved:
            return
        if not hasattr(self, '_sls_user'):
            self._sls_prefill = tuple(saved)
            if music_settings.sls_autologin:
                self._sls_saved = tuple(saved)
            return
        self._sls_user.setText(saved[0])
        if music_settings.sls_autologin:
            if self._sls_tab in self._shown_tabs:
                self._sls_connect(*saved, save=False)
            else:
                self._sls_saved = saved
        else:
            self._sls_pass.setText(saved[1])

    def _sls_connect(self, user=None, pwd=None, save: bool=True, new: bool=False) -> None:
        user = (user or self._sls_user.text()).strip()
        pwd = pwd if pwd is not None else self._sls_pass.text()
        if not user or not pwd:
            self._toast('warning', 'Soulseek', tr('music.sls_need_login'))
            return
        for x in self._sls_form:
            x.setEnabled(False)
        self._sls_status.setText(tr('music.sls_connecting'))
        submit(sls.soulseek.login, args=(user, pwd, _music_dir()), on_done=lambda _: self._sls_connected(user, pwd, save), on_error=partial(self._sls_failed, new))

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
        self._toast('error', 'Soulseek', tr('music.sls_taken') if taken else str(err)[:120], 4000)
        self._sls_refresh()

    def _sls_signout(self) -> None:
        self._sls_view.reset()
        apply_music_settings(sls_autologin=False)
        submit(sls.soulseek.logout, on_done=self._sls_signed_out)

    def _sls_signed_out(self, _=None) -> None:
        self._sls_refresh()
        self._sls_status.setText('')
        submit(credentials.load, args=('soulseek',), on_done=self._sls_restore)

    def _toast(self, kind: str, title: str, content: str='', ms: int=3000) -> None:
        toast(self.window(), kind, title, content, ms)

    def set_download_manager(self, manager) -> None:
        self._dl_manager = manager

    def shutdown(self) -> None:
        if not self._local_ready and self._local_songs:  # closed mid-load
            self._local_loaded(_local_load())
        self._cancel_ev.set()
        if hasattr(self, '_sls_view'):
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

    def play_song(self, song) -> None:
        self._play(song, [song])

    def _on_search_cleared(self) -> None:
        self._cancel_ev.set()
        if self._token is not None:
            cancel(self._token)
        self._end_search()
        self._artist_cur = ''
        self._artist_hdr.hide()
        self._songs, self._keys = [], set()
        self.results.clear()
        self._show_empty('start')

    def _on_search(self) -> None:
        q = _clean_query(self._search.text())
        self._artist_cur = ''
        self._artist_hdr.hide()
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
        self._more_q, self._more_busy = (q, False)
        self._songs, self._keys = ([], set())
        self.results.clear()
        self._pivot.setCurrentItem('songs')
        self._tabs.setCurrentIndex(0)
        self._loading.start()
        self._b_cancel.show()
        self._hide_empty()
        self._token = submit(music_service.search_streaming, args=(q,), kwargs={'on_source_done': wrap_callback(partial(self._on_batch, sid)), 'sources': music_settings.preferred_sources, 'use_cache': True, 'is_cancelled': ev.is_set}, on_done=partial(self._on_done, sid), on_error=partial(self._on_error, sid))

    def _on_batch(self, sid: int, songs) -> None:
        if sid != self._sid:
            return
        new = [s for s in songs if s.key not in self._keys]
        self._keys.update((s.key for s in new))
        for s in new:
            try:
                if isinstance(s.raw, dict) and s.raw:
                    s.raw = {k: v for k, v in s.raw.items() if k in _RAW_KEEP}
            except Exception:
                logger.debug('Ignored exception', exc_info=True)
        self._songs.extend(new)
        self.results.add_songs(new)

    def _toggle_view(self) -> None:
        self._grid_mode = not self._grid_mode
        views = [self.results, self.recent, self.pl_songs]
        if hasattr(self, 'local_songs'):
            views.append(self.local_songs)
        for view in views:
            view.set_grid(self._grid_mode)
        self._discover.set_grid(self._grid_mode)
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
            stream.warm(self._songs[:8], heads=1)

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

    def _on_playback_error(self, message: str) -> None:
        song = self._player.current_song
        if song is None or not _playable(song):
            self._toast('error', tr('music.playback_error_title'), message[:120], 4000)
            return
        now, position = (time.monotonic(), self._player.resume_position)
        count, at, last = self._refresh_tried.get(song.key, (0, 0.0, 0))
        if now - at > 60 or position > last + 10000:
            count = 0
        if count >= 3:
            self._playback_failed(song, message)
            return
        if len(self._refresh_tried) > 512:
            self._refresh_tried.clear()
        self._refresh_tried[song.key] = (count + 1, now, position)
        if count:
            self._toast('info', tr('music.refreshing_link'), tr('music.refreshing_link_content'), 2500)
        submit(_refresh_url, args=(song,), on_done=lambda url, s=song, p=position: self._retry_play(s, url, p), on_error=lambda err, s=song: self._playback_failed(s, err))

    def _retry_play(self, song, url: str | None, position: int=0) -> None:
        if self._player.current_song is not song:
            return
        if not url:
            self._playback_failed(song, '')
            return
        self._player.play_song(song, url, start_ms=position)

    def _playback_failed(self, song, error: str) -> None:
        if self._player.current_song is not song:
            return
        self._toast('error', tr('music.playback_error_title'), str(error or tr('music.playback_error_content'))[:120], 4000)

    def _hover_song(self, song) -> None:
        self._hover_pick = song
        if song is None:
            self._hover_timer.stop()
        else:
            self._hover_timer.start()

    def _hover_warm(self) -> None:
        song, self._hover_pick = (self._hover_pick, None)
        if song is not None:
            stream.warm([song], 1, 1)

    def _play(self, song, queue: list, start_ms: int=0) -> None:
        if not _playable(song):
            self._toast('warning', tr('music.no_preview_title'), tr('music.no_preview_content'))
            return
        self._lrc_shown = None
        self.view.lyrics.clear()
        same = queue is self._queue_src and len(queue) == self._queue_len
        q = None
        if not same:
            q = [s for s in queue if _playable(s)]
            self._queue_src, self._queue_len = (queue, len(queue))
        self._player.play_song(song, song.download_url, queue=q, urls=None if same else {s.key: s.download_url for s in q}, start_ms=start_ms)

    def _enqueue(self, songs: list, play_next: bool) -> None:
        songs = [s for s in songs if _playable(s)]
        if not songs:
            return self._toast('warning', tr('music.no_preview_title'), tr('music.no_preview_content'))
        if self._player.current_song is None:
            return self._play(songs[0], songs)
        added = self._player.add_to_queue(songs, play_next)
        if added:
            title = _t('music.playing_next', 'Playing next') if play_next else _t('music.added_to_queue', 'Added to queue')
            self._toast('success', title, _song_title(songs[0]) if added == 1 else _n_songs(added), 2000)

    def _remove_queued(self, songs: list) -> None:
        self._queue_src = None
        self._player.remove_from_queue([s.key for s in songs])

    def _refresh_queue(self) -> None:
        bar = self.view.queue.verticalScrollBar()
        at = bar.value()
        self.view.queue.set_songs(self._player.queue_songs())
        bar.setValue(at)

    def resume_song(self, payload: dict, position_ms: int=0) -> None:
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

    @staticmethod
    def _finish_continue(key: str) -> None:
        try:
            continue_store().remove(f'music:{key}')
        except Exception:
            logger.debug('Could not clear a continue entry', exc_info=True)

    def _on_continue_tick(self, position_ms: int, force: bool=False) -> None:
        song = self._player.current_song
        if song is None:
            return
        if song.key != self._continue_key:
            if self._continue_key:
                self._finish_continue(self._continue_key)
            self._continue_key, self._continue_payload, self._continue_at = (song.key, song.to_dict(), 0.0)
        now = time.monotonic()
        if position_ms < 5000 or (not force and now - self._continue_at < 3.0):
            return
        duration = self._player.duration
        if duration <= 0:
            duration = int(getattr(song, 'duration_s', 0) or 0) * 1000
        if duration > 0 and position_ms >= duration * 0.95:
            self._finish_continue(song.key)
            self._continue_at = now
            return
        self._continue_at = now
        try:
            continue_store().record('music', song.key, getattr(song, 'song_name', '') or song.key, subtitle=getattr(song, 'singers', '') or '', poster=getattr(song, 'cover_url', '') or '', position_ms=position_ms, duration_ms=duration, payload=self._continue_payload)
        except Exception:
            logger.debug('Could not record continue progress', exc_info=True)

    def _on_play_song(self, src: str, song) -> None:
        self._play(song, {'results': self._songs, 'pl': self.pl_songs.songs(), 'recent': self._recent_songs, 'local': self._local_songs}[src])

    def _on_song_changed(self, song) -> None:
        key = song.key if song else None
        self._cur_key = self._discover.playing_key = key
        if song is not None:
            self._remember(song)
        views = [self.results, self.pl_songs, self.view.queue, self.recent]
        if hasattr(self, 'local_songs'):
            views.append(self.local_songs)
        if self._discover.switch is not None:
            views.append(self._discover.switch)
        for lst in views:
            lst.playing_key = key
            if lst.isVisible():
                lst.viewport().update()
        self.bar.set_song(song)
        self.bar.setVisible(song is not None)
        self.view.b_online.setVisible(getattr(song, 'provider', '') == 'local')
        self._lrc_shown = None
        self.view.lyrics.clear()
        if song is None:
            return
        self._extract_colors()
        self._want_lyrics()

    def _on_prefer_online(self, _on: bool) -> None:
        for key in [k for k in self._lrc if any((str(s.key) == str(k) for s in self._local_songs))]:
            self._lrc.pop(key, None)
        song = self._player.current_song
        if song is not None:
            self._lrc.pop(song.key, None)
            self._lrc_pending.discard(song.key)
        self._lrc_shown = None
        self.view.lyrics.clear()
        self._want_lyrics()

    def _want_lyrics(self) -> None:
        song = self._player.current_song
        if song is None or not self._main.is_open or self._lrc_shown == song.key:
            return
        if not app_settings.music_synced_lyrics:
            self.view.lyrics.clear(tr('music.no_lyrics_found'))
            return
        if song.key in self._lrc:
            self._apply_lrc(song.key, self._lrc[song.key])
        elif not _prefer_online(song) and (local := _local_lrc(song)):
            self._lrc[song.key] = local
            self._apply_lrc(song.key, local)
        elif song.key not in self._lrc_pending:
            self._lrc_pending.add(song.key)
            self.view.lyrics.clear(tr('music.searching_lyrics'))
            QThreadPool.globalInstance().start(_LrcTask(song, self._lrc_signals))

    def _extract_colors(self) -> None:
        song = self._player.current_song
        if song is not None and song.cover_url:
            cached = _PALETTE_CACHE.get(song.cover_url)
            if cached:
                self._show_colors(cached)
            images.get(song.cover_url, (_BAR_H, _BAR_H), partial(self._on_art, song.key, song.cover_url), owner=self, hq=True)

    def _on_art(self, key, url, pm) -> None:
        if pm is None or pm.isNull():
            return
        colors = _PALETTE_CACHE.get(url)
        fresh = colors is None
        if fresh:
            colors = _PALETTE_CACHE[url] = _dominant(pm)
            if len(_PALETTE_CACHE) > 64:
                _PALETTE_CACHE.pop(next(iter(_PALETTE_CACHE)))
        if key == self._cur_key:
            if fresh:
                self._show_colors(colors)
            self.view.set_cover(pm, url)

    def _on_crossfade(self, ms: int) -> None:
        self._fade_until = time.monotonic() + ms / 1000

    def _show_colors(self, colors: list) -> None:
        ms = 0 if _reduced_motion() else max(250, int((self._fade_until - time.monotonic()) * 1000))
        c = colors[0][0] if colors[0][0].hsvSaturationF() >= 0.2 else _vivid(colors)
        self.bar.set_color(c, ms)
        self._mini_col = c
        if self.mini is not None:
            self.mini.set_color(c)
        self.view.set_colors(colors, ms)

    def _on_lrc(self, key: str, text: str) -> None:
        key, _, mode = key.partition('\x00')
        self._lrc_pending.discard(key)
        cur = self._player.current_song
        if cur is not None and cur.key == key and (getattr(cur, 'provider', '') == 'local') and (bool(mode) != _prefer_online(cur)):
            self._want_lyrics()
            return
        if not _parse_lrc(text) and cur is not None and (cur.key == key):
            dur = int(getattr(cur, 'duration_s', 0) or 0)
            fb = _plain_lrc(getattr(cur, 'lyric', None) or '', dur)
            if fb:
                text = fb
        self._lrc[key] = text
        if len(self._lrc) > 50:
            self._lrc.pop(next(iter(self._lrc)))
        self._want_lyrics()

    def _apply_lrc(self, key: str, text: str) -> None:
        self._lrc_shown = key
        dur = int((self._player.duration or 0) / 1000) or int(getattr(self._player.current_song, 'duration_s', 0) or 0)
        lines = _parse_lrc(text, True)
        if not lines:
            lines = _parse_lrc(_plain_lrc(text, dur), True)
        self.view.lyrics.set_lines(lines)
        self.view.lyrics.set_position(self._player.position)

    def _on_position(self, ms: int) -> None:
        if self._main.is_open and self.view.stack.currentIndex() == 0:
            self.view.lyrics.sync(ms, self._player.rate())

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
        self._pl_empty.set_state(FluentIcon.ALBUM, tr('music.no_playlists_title'), tr('music.no_playlists'), (tr('music.new_playlist'), self._new_playlist))
        self._pl_empty.setVisible(empty)
        self.grid.setVisible(not empty)
        self._sync_actions()

    def _fill_detail(self, pl) -> None:
        self._pl_name.setText(pl.name)
        self._pl_count.setText(_n_songs(len(pl.songs)))
        self._pl_cover.set_url(_pl_cover_url(pl))
        self.pl_songs.set_songs(pl.songs)
        self.pl_songs.set_playing(self._cur_key)
        stream.warm(pl.songs[:3], heads=1)

    def _pl_songs_now(self) -> list:
        pl = self._store.get(self._cur_pl) if self._cur_pl else None
        return pl.songs if pl else []

    def _open_playlist(self, pid: str) -> None:
        pl = self._store.get(pid)
        if pl is not None:
            self._cur_pl = pid
            self._fill_detail(pl)
            self._pl_stack.setCurrentIndex(1)
            self._sync_actions()

    def _close_playlist(self) -> None:
        self._cur_pl = None
        self._pl_stack.setCurrentIndex(0)
        self._sync_actions()

    def _play_playlist(self, pid, shuffle: bool=False) -> None:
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

    def _import_playlist(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self.window(), _t('music.import_playlist', 'Import playlist (CSV)'), '', 'CSV (*.csv)')
        if not path:
            return
        try:
            rows = pli.parse(path)
        except (OSError, ValueError) as exc:
            return self._toast('error', tr('music.import_title'), str(exc)[:120], 4000)
        if not rows:
            return self._toast('info', tr('music.import_title'), tr('music.sls_none'))
        imp = pli.Importer(rows)
        name = os.path.splitext(os.path.basename(path))[0]
        win = self.window()
        n = len(rows)
        bar = InfoBar(InfoBarIcon.INFORMATION, name, f'0 / {n}', Qt.Horizontal, False, -1, InfoBarPosition.TOP_RIGHT, win)
        bar.contentLabel.setMinimumWidth(bar.contentLabel.fontMetrics().horizontalAdvance(f'{n} / {n}  ·  100%  ·  ~9999s') + 8)
        bar.show()
        t0 = time.monotonic()
        st = {'pid': None, 'buf': [], 'n': 0}

        def flush(final: bool = False) -> None:
            st['buf'] += imp.drain(final)
            if st['buf'] and (final or len(st['buf']) >= 40):
                if st['pid'] is None:
                    st['pid'] = self._store.create(name).id
                st['n'] += self._store.add_songs(st['pid'], st['buf'])
                st['buf'] = []

        def progress(done: int, total: int) -> None:
            flush()
            if _alive(bar) and done:
                eta = int((time.monotonic() - t0) / done * (total - done))
                bar.contentLabel.setText(f'{done} / {total}  ·  {done * 100 // total}%' + (f'  ·  ~{eta}s' if eta > 1 else ''))

        def finish(_=None) -> None:
            flush(True)
            if _alive(bar):
                bar.close()
            miss = imp.unmatched()
            text = f'{st["n"]} / {len(rows)}' + (f'  ·  {len(miss)} ' + _t('music.import_not_found', 'not found') if miss else '')
            done_bar = InfoBar(InfoBarIcon.WARNING if miss else InfoBarIcon.SUCCESS, name, text, Qt.Horizontal, True, 15000 if miss else 5000, InfoBarPosition.TOP_RIGHT, win)
            if miss:
                lines = '\n'.join(f'{r.artist} - {r.title}' for r in miss)
                btn = PushButton(_t('music.import_copy_missing', 'Copy list'), done_bar)

                def copy() -> None:
                    QApplication.clipboard().setText(lines)
                    btn.setText(_t('music.import_copied', 'Copied'))
                    btn.setEnabled(False)

                btn.clicked.connect(copy)
                done_bar.addWidget(btn)
            done_bar.show()
            if st['pid']:
                self._open_playlist(st['pid'])

        submit(imp.run, kwargs={'progress': wrap_callback(progress)}, on_done=finish, on_error=finish)

    def _rename_playlist(self, pid) -> None:
        pl = self._store.get(pid) if pid else None
        if pl is None:
            return
        dlg = EditPlaylistDialog(pl, self.window())
        if not dlg.exec():
            return
        url = None if dlg.url == _auto_cover(pl) else dlg.url
        if url and os.path.isfile(url) and os.path.dirname(os.path.abspath(url)) != os.path.abspath(_PLC_DIR):
            with suppress(OSError):
                os.makedirs(_PLC_DIR, exist_ok=True)
                dst = os.path.join(_PLC_DIR, f'{uuid.uuid4().hex}{os.path.splitext(url)[1]}')
                shutil.copyfile(url, dst)
                url = dst
        if url != _PLC.get(pid):
            _plc_set(pid, url)
            self._refresh_playlists()
        if dlg.text() and dlg.text() != pl.name:
            self._store.rename(pid, dlg.text())

    def _delete_playlist(self, pid) -> None:
        pl = self._store.get(pid) if pid else None
        if pl is not None and MessageBox(tr('music.delete_playlist'), tr('music.delete_playlist_confirm').format(name=pl.name), self.window()).exec():
            self._store.delete(pid)

    def _on_add_to_playlist(self, songs) -> bool:
        songs = songs if isinstance(songs, list) else [songs]
        if not songs:
            return False
        if not self._store.all_playlists():
            dlg = NameDialog(tr('music.new_playlist'), '', self.window())
            if not (dlg.exec() and dlg.text()):
                return False
            pid = self._store.create(dlg.text()).id
        else:
            dlg = SaveToPlaylistDialog(self._store, self.window())
            if not dlg.exec():
                return False
            pid = dlg.selected_playlist_id()
            if not pid:
                self._toast('warning', tr('music.no_playlist_selected_title'), tr('music.no_playlist_selected_content'))
                return False
        return self._add_songs(pid, songs)

    def _add_songs(self, pid, songs: list) -> bool:
        target = self._store.get(pid)
        if target is None:
            return False
        name = target.name
        added = sum(bool(self._store.add_song(pid, s)) for s in songs)
        if added:
            title = tr('music.saved_title')
            self._toast('success', f'{title} ({added})' if len(songs) > 1 else title, tr('music.added_to_playlist', name=name), 2500)
        else:
            self._toast('info', tr('music.already_saved_title'), tr('music.already_in_playlist', name=name), 2500)
        return True

    def _save_album(self, cid, title: str, artist: str) -> None:
        def fail(e):
            self._loading.stop()
            self._toast('error', 'YouTube Music', str(e)[:120], 4000)

        def got(songs):
            self._loading.stop()
            if not songs:
                return self._toast('info', 'YouTube Music', tr('music.sls_none'))
            self._on_add_to_playlist(list(songs))

        def fetch(aid):
            submit(ytmusic.album_songs, args=(aid,), on_done=got, on_error=fail)

        def found(hits):
            if not hits:
                return got([])
            fetch(next((h for h in hits if (h.get('title') or '').casefold() == title.casefold()), hits[0])['id'])

        self._loading.start()
        if cid:
            fetch(cid)
        else:
            submit(ytmusic.search_albums, args=(f'{title} {artist}'.strip(), 5), on_done=found, on_error=fail)

    def _mini_add(self) -> None:
        song = self._player.current_song
        if song is None:
            return
        m = RoundMenu(parent=self.mini)
        for pl in self._store.all_playlists():
            m.addAction(Action(FluentIcon.ADD_TO, pl.name, triggered=partial(lambda pid, *_: self._add_songs(pid, [song]), pl.id)))
        m.addAction(Action(FluentIcon.ADD, tr('music.new_playlist'), triggered=lambda: (self._restore_main(), self._on_add_to_playlist(song))))
        m.exec(QCursor.pos())

    def _build_selbar(self) -> QWidget:
        self._selbar, self._sel_count = _selection_card(self, (
            (PrimaryPushButton, _SvgIcon('m_play'), lambda: tr('music.play'), self._sel_play),
            (PushButton, FluentIcon.DOWNLOAD, lambda: tr('music.download'), self._sel_download),
            (PushButton, FluentIcon.ADD_TO, lambda: tr('music.save_to_playlist'), self._sel_add),
            (PushButton, FluentIcon.DELETE, lambda: tr('music.remove_from_playlist', 'Remove from playlist'), self._sel_remove_playlist),
            (TransparentPushButton, FluentIcon.CLOSE, lambda: tr('music.unselect_all'), self._sel_clear)))
        self._sel_remove_btn = self._selbar._buttons[3]
        return self._selbar

    def _show_selbar(self) -> None:
        on = bool(_SEL) and self._tabs.currentIndex() != self._sls_tab
        self._selbar.setVisible(on)
        self._sel_remove_btn.setVisible(bool(on and self._cur_pl and self._tabs.currentIndex() == 2))

    def _sync_sel(self) -> None:
        self._show_selbar()
        self._sel_count.setProperty('n', len(_SEL))
        self._sel_count.setText(f'{len(_SEL)} ' + tr('music.selected', 'selected'))
        for switch in (self.results, self.pl_songs, self.recent, getattr(self, 'local_songs', None)):
            if switch is None:
                continue
            switch.list.viewport().update()
            switch.tiles.viewport().update()
        for view in (self.grid, self.view.queue, self._discover):
            view.viewport().update()

    def _active_songs(self) -> list:
        tab = self._tabs.currentIndex()
        if tab == 0 and self._discover_list() is not None:
            return self._discover_list().songs()
        if tab in (0, 4):
            return self.results.songs()
        if tab == 1:
            return self.recent.songs()
        if tab == 2:
            return self.pl_songs.songs() if self._cur_pl else []
        if tab == 3:
            return self.local_songs.songs() if hasattr(self, 'local_songs') else []
        return []

    def _toggle_select_all(self, *_) -> None:
        songs = self._active_songs()
        if not songs:
            return
        keys = {s.key for s in songs}
        if set(_SEL) == keys:
            self._sel_clear()
        else:
            self._select_all_current()

    def _select_all_current(self, *_) -> None:
        songs = self._active_songs()
        if not songs or self._tabs.currentIndex() == self._sls_tab:
            return
        switch = self._active_switch()
        if switch is not None:
            with suppress(Exception):
                switch._view()._sel_anchor_key = songs[0].key
        _SEL.clear()
        _ALB.clear()
        _toggle_sel(*songs, on=True)

    def _active_switch(self):
        switch = {
            0: self.results, 1: self.recent, 2: self.pl_songs,
        }.get(self._tabs.currentIndex())
        if self._tabs.currentIndex() == 3:
            switch = getattr(self, 'local_songs', None)
        if self._tabs.currentIndex() == 0:
            switch = self._discover_list() or switch
        return switch

    def _on_sel_batch(self, action: str) -> None:
        if action == 'download':
            self._download_all(list(_SEL.values()))
        elif action == 'play':
            self._sel_play()
        elif action == 'add':
            self._sel_add()
        elif action == 'remove':
            self._sel_remove_playlist()

    def _sel_clear(self, *_) -> None:
        _clear_sel()

    def _sel_play(self, *_) -> None:
        songs = [s for s in _SEL.values() if _playable(s)]
        if not songs:
            return self._toast('warning', tr('music.no_preview_title'), tr('music.no_preview_content'))
        self._play(songs[0], songs)
        self._sel_clear()

    def _sel_download(self, *_) -> None:
        self._download_all(list(_SEL.values()))
        self._sel_clear()

    def _sel_add(self, *_) -> None:
        if self._on_add_to_playlist(list(_SEL.values())):
            self._sel_clear()

    def _sel_remove_playlist(self, *_) -> None:
        if not self._cur_pl:
            return
        pid = self._cur_pl
        pl = self._store.get(pid)
        if pl is None or not pl.songs:
            return
        have = {s.key for s in pl.songs}
        keys = [k for k in _SEL if k in have]
        if not keys:
            self._toast('warning', tr('music.remove_from_playlist', 'Remove from playlist'),
                        tr('music.no_selected_in_playlist', 'None of the selected songs are in this playlist.'), 2500)
            return
        removed = self._store.remove_songs(pid, keys)
        if removed:
            for k in keys:
                _SEL.pop(k, None)
            _ALB.clear()
            _SEL_BUS.changed.emit()
            self._toast('success', tr('music.remove_from_playlist', 'Remove from playlist'),
                        tr('music.removed_from_playlist_n', 'Removed {n} songs').format(n=removed), 2500)

    def _open_cast(self) -> None:
        song = self._player.current_song
        if song is None:
            self._toast('warning', tr('music.cast_title', 'Cast to device'), tr('music.cast_no_media', 'Play something first.'), 2500)
            return
        from ..stuff.cast_ui import media_from_song
        path = str(getattr(song, 'download_url', '') or '')
        if getattr(song, 'provider', '') == 'local' or os.path.isfile(path):
            media = media_from_song(song)
            if media is None:
                self._toast('warning', tr('music.cast_title', 'Cast to device'), tr('music.cast_no_media', 'Play something first.'), 2500)
                return
            self._cast_open(media)
            return
        if path and not stream.is_sentinel(path) and not path.startswith('soulseek:'):
            media = media_from_song(song, path)
            if media is not None:
                self._cast_open(media)
                return
        self._toast('info', tr('music.cast_title', 'Cast to device'), tr('music.cast_preparing', 'Preparing stream...'), 1800)
        submit(stream.resolve, args=(song,), on_done=partial(self._cast_resolved, song),
               on_error=lambda err: self._toast('error', tr('music.cast_title', 'Cast to device'), str(err)[:120], 4000))

    def _cast_resolved(self, song, info) -> None:
        from ..stuff.cast_ui import media_from_song
        if not isinstance(info, dict):
            self._toast('error', tr('music.cast_title', 'Cast to device'), tr('music.cast_failed', 'Could not prepare the stream.'), 4000)
            return
        media = media_from_song(song, str(info.get('url') or ''), info.get('headers'))
        if media is None:
            self._toast('error', tr('music.cast_title', 'Cast to device'), tr('music.cast_failed', 'Could not prepare the stream.'), 4000)
            return
        self._cast_open(media)

    def _cast_open(self, media: dict) -> None:
        from ..stuff.cast_ui import open_cast_dialog
        media['owner'] = 'music'
        media['position'] = lambda: self._player.position
        open_cast_dialog(self, media)

    def _cast_sync_pause(self) -> None:
        from ..stuff.cast_ui import get_cast_controller
        ctl = get_cast_controller()
        if ctl.active and ctl.owner == 'music':
            if self._player.is_playing:
                self._player.pause()
        elif not ctl.active and self._player.current_song is not None and not self._player.is_playing:
            self.bar.set_song(self._player.current_song)
            self.bar._dur(self._player.duration)
            self.bar._pos(self._player.position)
            self.bar._state('paused')

    def _cast_hold(self, state: str) -> None:
        if self._cast_repause and state == 'playing':
            self._cast_repause = False
            self._player.pause()

    def _cast_finished(self) -> None:
        from ..stuff.cast_ui import get_cast_controller
        if get_cast_controller().owner == 'music':
            self._player.next()

    def _cast_returned(self, owner: str, position: int) -> None:
        if owner != 'music':
            return
        from ..stuff.cast_ui import get_cast_controller
        get_cast_controller().stop()
        self._player.seek(position)
        self._player.resume()

    def _cast_follow(self, song) -> None:
        from ..stuff.cast_ui import get_cast_controller, media_from_song
        ctl = get_cast_controller()
        if song is None or not ctl.active or ctl.owner != 'music':
            return
        self._cast_repause = True
        if self._player.is_playing:
            self._player.pause()
        path = str(getattr(song, 'download_url', '') or '')
        if getattr(song, 'provider', '') == 'local' or os.path.isfile(path):
            ctl.follow(media_from_song(song))
            return
        if path and not stream.is_sentinel(path) and not path.startswith('soulseek:'):
            ctl.follow(media_from_song(song, path))
            return

        def done(info) -> None:
            if isinstance(info, dict) and self._player.current_song is song and ctl.active:
                ctl.follow(media_from_song(song, str(info.get('url') or ''), info.get('headers')))

        submit(stream.resolve, args=(song,), on_done=done, on_error=lambda err: None)

    def _on_download(self, song, fallback: bool=True) -> None:
        if getattr(song, 'provider', '') == 'local' or (isinstance(song.download_url, str) and os.path.isfile(song.download_url)):
            return
        if not _playable(song):
            self._toast('warning', tr('music.no_download_title'), tr('music.no_download_content'))
            return
        mkey = _match_key(song)
        if mkey in self._dl_local:
            return
        if mkey in self._dl_active:
            return
        dest = _music_dir()
        iid = None
        if self._dl_manager is not None:
            iid = self._dl_manager.add_external(game_name=song.song_name or tr('download.unknown'), console=song.singers or '', source='Music', category='music')
            self._dl_speed[iid] = (time.monotonic(), 0)
        key = mkey
        alts = [s for s in self._songs if s is not song and _playable(s) and (_match_key(s) == key)] if fallback else []
        task = _DownloadTask([song] + alts, dest)
        self._dl_active[key] = task
        task.signals.progress.connect(lambda d, t, i=iid: self._dl_progress(i, d, t))
        task.signals.finished.connect(lambda ok, path, err, i=iid, m=key: self._dl_done(i, ok, path, err, m))
        if iid is not None and self._dl_manager is not None:
            self._dl_manager.register_external_cancel(iid, task.cancel)
        QThreadPool.globalInstance().start(task)

    def _download_all(self, songs: list) -> None:
        ok, dup, have = _dedupe_downloads(songs, self._dl_local, self._dl_active)
        if not ok:
            if have or dup:
                self._toast('info', tr('music.already_downloaded_title', 'Already downloaded'),
                            tr('music.already_downloaded_content', 'Nothing new to download.'), 2500)
            else:
                self._toast('warning', tr('music.no_downloads_title'), tr('music.no_downloads_content'))
            return
        if dup or have:
            self._toast('info', tr('music.download'), tr('music.downloads_skipped', 'Skipped {n} duplicates or already downloaded songs').format(n=dup + have), 2500)
        for s in ok:
            self._on_download(s)

    def _dl_adopt(self, path: str, mkey) -> None:
        if not path:
            return
        try:
            song = _local_song(path)
        except Exception:
            if mkey is not None:
                self._dl_local.add(mkey)
            return
        self._dl_adopted.add(os.path.abspath(path))
        by_path = {str(s.download_url): s for s in self._local_songs}
        by_path[os.path.abspath(path)] = song
        self._local_songs = _local_sort(list(by_path.values()))
        self._save_local()
        if mkey is not None:
            self._dl_local.add(mkey)
        self._dl_local.add(_match_key(song))
        if hasattr(self, 'local_songs'):
            self.local_songs.set_songs(self._local_songs)
            self.local_songs.set_playing(self._cur_key)
        self._update_local_empty()

    def _dl_progress(self, iid, done: int, total: int) -> None:
        if iid is None or self._dl_manager is None:
            return
        kw = {'downloaded_bytes': done, 'total_bytes': total}
        prev, now = (self._dl_speed.get(iid), time.monotonic())
        if prev and now - prev[0] >= 0.2:
            kw['speed_down_kbps'] = max(0.0, (done - prev[1]) / (now - prev[0]) / 1024)
            self._dl_speed[iid] = (now, done)
        self._dl_manager.update_external(iid, **kw)

    def _dl_done(self, iid, ok: bool, path: str, err: str, mkey=None) -> None:
        self._dl_speed.pop(iid, None)
        if mkey is not None:
            self._dl_active.pop(mkey, None)
        managed = iid is not None and self._dl_manager is not None
        if ok:
            if managed:
                self._dl_manager.complete_external(iid, path)
            if path:
                self._dl_adopt(path, mkey)
            return
        if err == 'Cancelled':
            return
        if managed:
            self._dl_manager.fail_external(iid, err or tr('music.download_failed_generic'))
        self._toast('error', tr('music.download_error_title'), (err or tr('music.status_failed'))[:120], 4000)
