"""Finestra overlay trasparente che copre il testo originale ricostruendo
lo sfondo sottostante e ci scrive sopra la traduzione."""

import ctypes

import cv2
import numpy as np
from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import QWidget

# Rende la finestra invisibile alla cattura schermo pur lasciandola visibile
# all'utente (Windows 10 2004 e successivi). E' la chiave per non dover mai
# nascondere l'overlay: senza, per guardare lo schermo "pulito" bisognava
# farlo sparire di continuo e la traduzione sfarfallava.
WDA_EXCLUDEFROMCAPTURE = 0x00000011

# Se False si torna al riempimento con un colore piatto (comportamento
# precedente): utile per confrontare le due rese.
USE_INPAINT = True

# Quanto allargare il box del testo nella maschera di inpainting: i bordi
# antialiasati dei caratteri sporgono di qualche pixel oltre il riquadro
# rilevato dall'OCR e, se non coperti, lasciano un alone dell'originale.
MASK_DILATE_PX = 3


def _sample_background(image, x1, y1, x2, y2, margin=4):
    """Stima un singolo colore di sfondo attorno al box, campionando una
    cornice appena fuori dal riquadro di testo per non includere i pixel del
    testo stesso nella media. Usato come ripiego quando la ricostruzione
    dello sfondo non e' disponibile."""
    h, w = image.shape[:2]
    strips = []
    if y1 - margin >= 0:
        strips.append(image[max(0, y1 - margin):y1, x1:x2])
    if y2 + margin <= h:
        strips.append(image[y2:min(h, y2 + margin), x1:x2])
    if x1 - margin >= 0:
        strips.append(image[y1:y2, max(0, x1 - margin):x1])
    if x2 + margin <= w:
        strips.append(image[y1:y2, x2:min(w, x2 + margin)])

    pixels = [s.reshape(-1, s.shape[-1]) for s in strips if s.size > 0]
    if not pixels:
        py, px = min(y1, h - 1), min(x1, w - 1)
        return image[py, px]
    return np.median(np.concatenate(pixels, axis=0), axis=0)


def _reconstruct_background(image, boxes):
    """Ricostruisce lo sfondo sotto i riquadri di testo con l'inpainting di
    OpenCV: i pixel del testo vengono rigenerati a partire da quelli
    circostanti, seguendo sfumature e texture invece di appiattire tutto su
    una tinta unita (che su uno sfondo a gradiente si vede come una toppa).

    Ritorna l'immagine ricostruita, oppure None se l'operazione fallisce
    (si ripiega allora sul colore piatto)."""
    try:
        src = np.ascontiguousarray(image)
        h, w = src.shape[:2]
        mask = np.zeros((h, w), dtype=np.uint8)
        for x1, y1, x2, y2 in boxes:
            mx1 = max(0, x1 - MASK_DILATE_PX)
            my1 = max(0, y1 - MASK_DILATE_PX)
            mx2 = min(w, x2 + MASK_DILATE_PX)
            my2 = min(h, y2 + MASK_DILATE_PX)
            mask[my1:my2, mx1:mx2] = 255
        if not mask.any():
            return None
        return cv2.inpaint(src, mask, 3, cv2.INPAINT_TELEA)
    except Exception:
        return None


def _patch_to_pixmap(patch):
    """Converte un ritaglio numpy RGB in QPixmap, copiando i dati (il numpy
    di partenza puo' essere una vista temporanea)."""
    patch = np.ascontiguousarray(patch)
    h, w = patch.shape[:2]
    image = QImage(patch.data, w, h, 3 * w, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(image.copy())


def _fit_font(text, rect):
    size = max(rect.height() - 4, 6)
    font = QFont("Segoe UI", 10)
    font.setPixelSize(size)
    metrics = QFontMetrics(font)
    while metrics.horizontalAdvance(text) > rect.width() and size > 6:
        size -= 1
        font.setPixelSize(size)
        metrics = QFontMetrics(font)
    return font


def _text_color_for(mean_rgb):
    r, g, b = mean_rgb
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return QColor(20, 20, 20) if luminance > 128 else QColor(235, 235, 235)


class OverlayWindow(QWidget):
    """Overlay posizionato esattamente sopra l'area di schermo catturata.
    E' click-through: i click del mouse passano alla finestra sottostante."""

    def __init__(self, region):
        super().__init__()
        left, top, right, bottom = region
        self.setGeometry(left, top, right - left, bottom - top)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._items = []
        self.capture_excluded = False

    def showEvent(self, event):
        super().showEvent(event)
        self._exclude_from_capture()

    def _exclude_from_capture(self):
        """Chiede a Windows di non includere questa finestra nelle catture
        schermo. Se riesce, il motore puo' catturare senza mai nascondere
        l'overlay, ed e' l'unico modo per avere una traduzione davvero ferma."""
        if self.capture_excluded:
            return
        try:
            ok = ctypes.windll.user32.SetWindowDisplayAffinity(
                int(self.winId()), WDA_EXCLUDEFROMCAPTURE
            )
            self.capture_excluded = bool(ok)
        except Exception:
            self.capture_excluded = False

    def clear(self):
        """Toglie la traduzione senza chiudere la finestra: serve quando il
        testo sotto e' cambiato e quello tradotto non c'entra piu' nulla."""
        if self._items:
            self._items = []
            self.update()

    def update_blocks(self, blocks, crop_image):
        """Ricalcola i riquadri da disegnare e forza il ridisegno. Va chiamato
        con un fotogramma 'pulito' (overlay nascosto durante la cattura),
        altrimenti si rischia di leggere con l'OCR la traduzione gia' disegnata
        invece del testo originale sottostante."""
        self._items = self._prepare(blocks, crop_image)
        self.update()

    def _prepare(self, blocks, crop_image):
        h, w = crop_image.shape[:2]
        valid = []
        for block in blocks:
            x1, y1, x2, y2 = block["box"]
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(w, x2), min(h, y2)
            if x2 <= x1 or y2 <= y1:
                continue
            valid.append((block, (x1, y1, x2, y2)))

        background = None
        if USE_INPAINT and valid:
            background = _reconstruct_background(
                crop_image, [box for _, box in valid]
            )

        items = []
        for block, (x1, y1, x2, y2) in valid:
            rect = QRect(x1, y1, x2 - x1, y2 - y1)
            if background is not None:
                patch = background[y1:y2, x1:x2]
                items.append({
                    "rect": rect,
                    "text": block["translation"],
                    "pixmap": _patch_to_pixmap(patch),
                    "text_color": _text_color_for(patch.reshape(-1, 3).mean(axis=0)),
                })
            else:
                mean_rgb = _sample_background(crop_image, x1, y1, x2, y2)
                items.append({
                    "rect": rect,
                    "text": block["translation"],
                    "bg_color": QColor(*(int(c) for c in mean_rgb)),
                    "text_color": _text_color_for(mean_rgb),
                })
        return items

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for item in self._items:
            rect = item["rect"]
            if "pixmap" in item:
                painter.drawPixmap(rect, item["pixmap"])
            else:
                painter.fillRect(rect, item["bg_color"])
            painter.setFont(_fit_font(item["text"], rect))
            painter.setPen(item["text_color"])
            painter.drawText(
                rect,
                int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                item["text"],
            )
