"""Selezione manuale di un'area dello schermo tramite trascinamento del mouse.

Implementata in Qt: il resto del programma e' gia' un'applicazione Qt e
mescolare due librerie grafiche nello stesso processo crea conflitti.
"""

import ctypes

from PyQt6.QtCore import QPoint, QRect, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QWidget

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79


def virtual_screen_rect():
    """Rettangolo che copre tutti i monitor collegati (desktop virtuale).
    L'origine non e' necessariamente (0, 0): puo' essere negativa se un
    monitor secondario sta a sinistra o sopra il primario."""
    user32 = ctypes.windll.user32
    left = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    top = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    width = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    height = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    return left, top, width, height


class RegionSelector(QWidget):
    """Overlay esteso a tutti i monitor: l'utente traccia un rettangolo col
    mouse, anche a cavallo di piu' schermi. Emette la regione scelta in
    coordinate assolute del desktop virtuale (le stesse usate da dxcam)."""

    region_selected = pyqtSignal(tuple)
    cancelled = pyqtSignal()

    def __init__(self):
        super().__init__()
        self._vleft, self._vtop, vwidth, vheight = virtual_screen_rect()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setGeometry(self._vleft, self._vtop, vwidth, vheight)
        self.setWindowOpacity(0.35)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._origin = None
        self._current = None

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(10, 12, 20))

        painter.setPen(QColor(240, 240, 255))
        painter.setFont(QFont("Segoe UI", 15))
        painter.drawText(
            QRect(0, 24, self.width(), 40),
            Qt.AlignmentFlag.AlignHCenter,
            "Trascina per scegliere l'area da tradurre  ·  Esc per annullare",
        )

        if self._origin is not None and self._current is not None:
            rect = QRect(self._origin, self._current).normalized()
            painter.fillRect(rect, QColor(90, 150, 255, 60))
            painter.setPen(QPen(QColor(120, 200, 255), 2))
            painter.drawRect(rect)

    def mousePressEvent(self, event):
        self._origin = event.position().toPoint()
        self._current = self._origin
        self.update()

    def mouseMoveEvent(self, event):
        if self._origin is not None:
            self._current = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event):
        if self._origin is None:
            return
        end = event.position().toPoint()
        rect = QRect(self._origin, end).normalized()
        self.close()
        if rect.width() < 8 or rect.height() < 8:
            self.cancelled.emit()
            return
        # Da coordinate della finestra a coordinate assolute del desktop
        # virtuale, che puo' avere origine negativa.
        self.region_selected.emit((
            rect.left() + self._vleft,
            rect.top() + self._vtop,
            rect.right() + self._vleft,
            rect.bottom() + self._vtop,
        ))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            self.cancelled.emit()

    def start(self):
        self._origin = None
        self._current = None
        self.showFullScreen()
        self.setGeometry(
            self._vleft, self._vtop,
            self.width() if self.width() else 100,
            self.height() if self.height() else 100,
        )
        vleft, vtop, vwidth, vheight = virtual_screen_rect()
        self.setGeometry(vleft, vtop, vwidth, vheight)
        self.raise_()
        self.activateWindow()
        self.setFocus()
