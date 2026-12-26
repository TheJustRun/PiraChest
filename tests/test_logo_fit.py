import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication


class FittedLogoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_ignores_invisible_halo_padding(self):
        from src.gui.design import fitted_logo
        image = QImage(100, 40, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        # Wide, nearly invisible matte/glow around a clearly visible artwork block.
        painter.fillRect(5, 2, 90, 36, QColor(170, 0, 0, 110))
        painter.fillRect(30, 10, 40, 20, QColor(255, 190, 40, 255))
        painter.end()

        out, width, height = fitted_logo(QPixmap.fromImage(image), 200, 100, 1.0)
        self.assertIsNotNone(out)
        # Crop box is the visible 40x20 block, fitted into the 200x100 slot.
        self.assertEqual((width, height), (200, 100))

    def test_opaque_cards_are_not_cropped(self):
        from src.gui.design import fitted_logo
        image = QImage(80, 40, QImage.Format.Format_RGB32)
        image.fill(QColor(20, 40, 60))
        out, width, height = fitted_logo(QPixmap.fromImage(image), 200, 100, 1.0)
        self.assertIsNotNone(out)
        self.assertEqual((width, height), (200, 100))


if __name__ == '__main__':
    unittest.main()
