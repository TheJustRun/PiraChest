import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication, QWidget, QHBoxLayout, QPushButton, QVBoxLayout
from PySide6.QtGui import QPainter, QColor
from PySide6.QtCore import QTimer

from src.gui.stuff import occ

DATES = {'birthday': '2026-09-16', 'anniversary': '2026-07-22', 'newyear': '2026-12-31',
         'christmas': '2026-12-24', 'ramadan': '2027-02-20'}
settings = SimpleNamespace(occasions_enabled=True, sfx_volume=50, animations_enabled=True)


class Win(QWidget):
    def __init__(self):
        super().__init__()
        self.resize(1000, 650)
        self.show_splash = False
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        lay.addLayout(row)
        lay.addStretch(1)
        for name, date in DATES.items():
            b = QPushButton(name)
            b.clicked.connect(lambda _=False, dt=date: self.go(dt))
            row.addWidget(b)
        b = QPushButton('toggle splash preview')
        b.clicked.connect(self.toggle)
        row.addWidget(b)
        self.ov = occ.install(self, settings)

    def go(self, date):
        os.environ['PIRACHEST_OCC_DATE'] = date
        self.ov.setGeometry(self.rect())
        self.ov.launch()
        self.update()

    def toggle(self):
        self.show_splash = not self.show_splash
        self.update()

    def resizeEvent(self, e):
        self.ov.setGeometry(self.rect())

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(18, 18, 18))
        if self.show_splash:
            occ.paint_splash(p, self.rect(), settings)
        p.end()


app = QApplication(sys.argv)
w = Win()
w.show()
if len(sys.argv) > 1 and sys.argv[1] in DATES:
    QTimer.singleShot(300, lambda: w.go(DATES[sys.argv[1]]))
sys.exit(app.exec())
