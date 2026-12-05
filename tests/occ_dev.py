import argparse
import os
import runpy
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
DATES = {'birthday': '2026-09-16', 'anniversary': '2026-07-22', 'newyear': '2026-12-31',
         'christmas': '2026-12-24', 'ramadan': '2027-02-20'}

ap = argparse.ArgumentParser(description='Dev tool: force an occasion and run the real app or the real splash.')
ap.add_argument('occasion', choices=list(DATES))
ap.add_argument('--mode', choices=('app', 'splash'), default='splash')
ap.add_argument('--entry', default='', help='app entry script for --mode app (auto-detected if omitted)')
ap.add_argument('--hold', type=float, default=3.0, help='seconds the splash stays before fading (splash mode)')
args = ap.parse_args()
os.environ['PIRACHEST_OCC_DATE'] = DATES[args.occasion]

def find_entry():
    if args.entry:
        return os.path.join(ROOT, args.entry)
    names = ('main.py', 'app.py', 'run.py', 'start.py', 'PiraChest.py', 'pirachest.py', 'src/main.py', 'src/app.py', 'src/__main__.py')
    for n in names:
        if os.path.isfile(os.path.join(ROOT, n)):
            return os.path.join(ROOT, n)
    for d in (ROOT, os.path.join(ROOT, 'src')):
        for n in sorted(os.listdir(d)) if os.path.isdir(d) else ():
            f = os.path.join(d, n)
            if n.endswith('.py') and os.path.isfile(f):
                try:
                    t = open(f, encoding='utf-8', errors='ignore').read()
                except OSError:
                    continue
                if "__main__" in t and 'QApplication' in t:
                    return f
    sys.exit('Entry script not found. Pass it with --entry, e.g. --entry src/main.py')


if args.mode == 'app':
    entry = find_entry()
    print('running', entry)
    os.chdir(ROOT)
    sys.argv = [entry]
    sys.path.insert(0, os.path.dirname(entry))
    runpy.run_path(entry, run_name='__main__')
    sys.exit(0)

from PySide6.QtCore import QSize, QTimer
from PySide6.QtWidgets import QApplication, QWidget

app = QApplication(sys.argv)
from src.core.config import settings
from src.gui import main_window as mw
from src.gui.stuff import occ

settings.occasions_enabled = True
print('occasion:', occ.current(settings), '| photos:', len(occ.photo_paths(args.occasion)),
      '| sound:', occ.sound_path(args.occasion))

host = QWidget()
host.resize(1100, 700)
host.setWindowTitle(f'occ dev: {args.occasion}')
host.show()
overlay = occ.install(host, settings)
splash = mw._ThemedSplash(host.windowIcon(), host)
splash.setIconSize(QSize(112, 112))
splash.setGeometry(host.rect())
splash.show()
splash.raise_()


def finish():
    fade = mw._SplashFade(splash)
    fade.start()
    splash.finish()
    host._fade = fade
    QTimer.singleShot(500, overlay.launch)


QTimer.singleShot(int(args.hold * 1000), finish)
sys.exit(app.exec())
