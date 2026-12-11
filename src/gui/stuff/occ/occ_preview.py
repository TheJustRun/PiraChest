from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from time import perf_counter

HERE = Path(__file__).resolve().parent
MODES = ('popper', 'gold', 'fireworks', 'snow', 'stars')
FRAMES = {'popper': 12, 'gold': 45, 'fireworks': 40, 'snow': 6, 'stars': 60}


class Settings:
    animations_enabled = True
    occasions_ambient = True
    sfx_volume = 0


def find_pkg():
    import importlib
    root = next((d for d in HERE.parents if (d / 'src').is_dir()), None)
    if root is None:
        print('no "src" folder found above', HERE)
        return None
    sys.path.insert(0, str(root))
    os.chdir(root)
    rel = '.'.join(HERE.relative_to(root).parts)
    names = [sys.argv[sys.argv.index('--pkg') + 1]] if '--pkg' in sys.argv else [rel, 'src.gui.stuff.occ']
    try:
        from src.core.playback import MpvPlayer
        print('MpvPlayer import ok')
    except Exception as e:
        print('MpvPlayer import FAILED (no sound from mpv):', repr(e))
    for n in names:
        try:
            return importlib.import_module(n)
        except Exception as e:
            print('import', n, 'failed:', repr(e))
    return None


def main() -> None:
    shot = '--shot' in sys.argv
    if shot:
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QColor, QLinearGradient, QPainter
    from PySide6.QtWidgets import (QApplication, QLabel, QCheckBox, QComboBox, QHBoxLayout, QPushButton, QVBoxLayout, QWidget)

    spec = importlib.util.spec_from_file_location('occ_overlay', HERE / 'overlay.py')
    mod = importlib.util.module_from_spec(spec)
    sys.modules['occ_overlay'] = mod
    spec.loader.exec_module(mod)

    class Stage(QWidget):
        def paintEvent(self, _e) -> None:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            g = QLinearGradient(0, 0, self.width(), self.height())
            g.setColorAt(0, QColor('#1b1f3a'))
            g.setColorAt(1, QColor('#0c0e1c'))
            p.fillRect(self.rect(), g)
            p.setPen(Qt_NoPen)
            p.setBrush(QColor(255, 255, 255, 14))
            w, h = self.width(), self.height()
            for i in range(4):
                p.drawRoundedRect(30 + i * (w - 60) // 4, 90, (w - 60) // 4 - 14, h // 2, 14, 14)
            p.drawRoundedRect(30, 70 + h // 2 + 40, w - 60, 56, 14, 14)

    from PySide6.QtCore import Qt
    Qt_NoPen = Qt.PenStyle.NoPen

    app = QApplication(sys.argv)
    settings = Settings()
    stage = Stage()
    stage.resize(1100, 740)
    ov = mod.OccasionOverlay(stage, settings, False if shot or '--child' in sys.argv else None)
    sound = sys.argv[sys.argv.index('--sound') + 1] if '--sound' in sys.argv else ''
    pkg = None if shot else find_pkg()
    entries = {m: (m, '') for m in MODES}
    if pkg is not None:
        entries = {oid: (next((x for x in row if x in MODES), 'popper'), oid) for oid, row in pkg._BY_ID.items()}
    print('occasions + audio from app package:' if pkg else 'package not found, run from project root or pass --pkg; plain effects only', pkg.__name__ if pkg else '')

    def play() -> None:
        ov._finished = ''
        ov._stop()
        mode, oid = entries[combo.currentText()]
        path = pkg.sound_path(oid) if pkg is not None and oid and snd.isChecked() else sound
        settings.sfx_volume = 60 if snd.isChecked() else 0
        if path and snd.isChecked():
            ov._play(path)
            QTimer.singleShot(90, lambda: ov._start(mode, oid))
        else:
            ov._release_media()
            ov._start(mode, oid)

    if shot:
        out = Path(sys.argv[sys.argv.index('--shot') + 1]) if len(sys.argv) > sys.argv.index('--shot') + 1 else HERE / 'shots'
        out.mkdir(parents=True, exist_ok=True)
        stage.show()
        for mode in MODES:
            ov._stop()
            ov._start(mode)
            for _ in range(FRAMES[mode]):
                ov._step(1.0)
            stage.grab().save(str(out / f'{mode}.png'))
            print(out / f'{mode}.png')
        return

    win = QWidget()
    win.setWindowTitle('Occasion overlay preview')
    combo = QComboBox()
    combo.addItems(list(entries))
    replay = QPushButton('Replay')
    anim, amb, snd = QCheckBox('Animations'), QCheckBox('Ambient'), QCheckBox('Sound')
    anim.setChecked(True)
    snd.setChecked(True)
    snd.toggled.connect(play)
    amb.setChecked(True)
    combo.currentIndexChanged.connect(play)
    replay.clicked.connect(play)
    anim.toggled.connect(lambda v: (setattr(settings, 'animations_enabled', v), play() if v else ov._stop()))
    amb.toggled.connect(lambda v: (setattr(settings, 'occasions_ambient', v), play()))
    hud = QLabel('')
    gaps: list[float] = []
    last = [0.0]
    inner = ov._step

    def timed(f):
        now = perf_counter()
        if last[0] and now - last[0] < .5:
            gaps.append((now - last[0]) * 1000)
        last[0] = now
        inner(f)

    ov._step = timed
    hud_t = QTimer()
    hud_t.timeout.connect(lambda: (hud.setText(f'frame gap avg {sum(gaps) / len(gaps):.1f} ms  max {max(gaps):.0f} ms  '
                                               f'hitches>25ms {sum(g > 25 for g in gaps)}  ({"window" if ov._win else "child"})')
                                   if gaps else None, gaps.clear()))
    hud_t.start(1000)
    bar = QHBoxLayout()
    for w in (combo, replay, anim, amb, snd):
        bar.addWidget(w)
    bar.addWidget(hud)
    bar.addStretch()
    col = QVBoxLayout(win)
    col.addWidget(stage, 1)
    col.addLayout(bar)
    win.resize(1100, 800)
    win.show()
    play()
    sys.exit(app.exec())


if __name__ == '__main__':
    main()
