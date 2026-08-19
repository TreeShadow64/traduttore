"""Motore della traduzione continua: cattura -> OCR -> traduzione -> overlay.

Nota sull'architettura: OCR e traduzione girano sul thread principale.
Spostarli su un thread secondario renderebbe la finestra sempre reattiva, ed
e' stato tentato, ma faceva crashare il processo dentro le librerie native di
PaddleOCR in modo non risolvibile dal codice Python (crash senza stack
Python, riproducibile solo nell'applicazione completa). Sul thread principale
la stessa catena e' risultata stabile in tutte le prove.

Conseguenza pratica: durante ogni aggiornamento la finestra delle
impostazioni resta ferma per qualche secondo. L'overlay a schermo e i tasti
rapidi continuano a funzionare, ed e' li' che si svolge l'uso normale.
"""

from difflib import SequenceMatcher

import numpy as np
from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtWidgets import QApplication

from capture import ScreenCapture
from lang_detect import detect_from_blocks
from ocr_engine import OCREngine
from overlay import OverlayWindow
from translator import Translator, is_pair_available

# Soglia di "immagine cambiata". In un gioco lo schermo non e' mai fermo
# davvero (animazioni, particelle, luci): con una soglia troppo bassa si
# rifarebbe il riconoscimento a ogni giro anche stando immobili, ritraducendo
# in continuazione la stessa frase in modi leggermente diversi.
CHANGE_THRESHOLD = 3.0

# Modalita' a richiesta: ogni quanto si controlla (solo confronto di pixel,
# nessun riconoscimento) se il testo sotto e' cambiato, per togliere una
# traduzione ormai superata invece di lasciarla sopra la frase nuova.
CLEAR_CHECK_MS = 250
CLEAR_THRESHOLD = 3.0


# Confidenza minima per credere che una zona sia davvero testo. Senza questo
# filtro le texture del gioco vengono scambiate per lettere e l'overlay si
# riempie di caratteri e numeri a caso, soprattutto muovendosi nella mappa.
MIN_SCORE = 0.88
MIN_BOX_WIDTH = 12
MIN_BOX_HEIGHT = 10

# Sopra questa confidenza il testo si disegna subito, senza attendere
# conferma: le scritte vere delle interfacce vengono lette con punteggi
# altissimi, mentre il falso testo delle texture resta piu' in basso.
# Serve anche a evitare che una frase lunga non venga mai disegnata: fra due
# letture puo' cambiare di un carattere e non coincidere mai esattamente.
HIGH_CONFIDENCE = 0.95

# PaddleOCR non ha un modello per ogni lingua: per gli alfabeti latini quello
# inglese va bene, gli altri sistemi di scrittura richiedono il modello dedicato.
_PADDLE_LANG = {
    "ja": "japan",
    "ko": "korean",
    "zh": "ch",
    "zt": "chinese_cht",
    "ru": "ru",
    "uk": "ru",
    "ar": "arabic",
    "hi": "devanagari",
}


def paddle_lang_for(code):
    return _PADDLE_LANG.get(code, "en")


def frame_changed(current, previous, threshold=CHANGE_THRESHOLD):
    if previous is None or current is None:
        return True
    if current.shape != previous.shape:
        return True
    diff = np.abs(current.astype(np.int16) - previous.astype(np.int16))
    return diff.mean() > threshold


def text_area_changed(current, previous, boxes, threshold=CLEAR_THRESHOLD):
    """Guarda solo le zone dove abbiamo disegnato una traduzione.

    Sotto quei riquadri c'e' il testo originale (l'overlay e' escluso dalle
    catture), quindi il confronto e' preciso: se il dialogo e' andato avanti
    lo si vede subito, mentre le animazioni del resto della scena non
    contano. Confrontando tutta l'area invece il cambiamento di una riga si
    diluiva e la traduzione vecchia restava appesa.
    """
    if previous is None or current is None or current.shape != previous.shape:
        return True
    if not boxes:
        return False
    diff = np.abs(current.astype(np.int16) - previous.astype(np.int16)).mean(axis=2)
    height, width = diff.shape
    total, count = 0.0, 0
    for x1, y1, x2, y2 in boxes:
        patch = diff[max(0, y1):min(height, y2), max(0, x1):min(width, x2)]
        if patch.size:
            total += float(patch.sum())
            count += patch.size
    return bool(count) and (total / count) > threshold


def is_plausible_text(block):
    """Scarta cio' che quasi certamente non e' testo dell'interfaccia."""
    if block.get("score", 0.0) < MIN_SCORE:
        return False
    x1, y1, x2, y2 = block["box"]
    if x2 - x1 < MIN_BOX_WIDTH or y2 - y1 < MIN_BOX_HEIGHT:
        return False
    text = block.get("text", "").strip()
    if len(text) < 2:
        return False
    # Almeno meta' dei caratteri devono essere lettere o cifre: le texture
    # lette per sbaglio producono soprattutto simboli sconnessi.
    useful = sum(1 for ch in text if ch.isalnum())
    return useful >= max(2, len(text) // 2)


def merge_line_blocks(blocks, gap_factor=1.6, line_factor=0.6):
    """Ricompone in una sola frase i pezzi che stanno sulla stessa riga.

    L'OCR spezza spesso una frase in piu' riquadri, soprattutto con i font
    spaziati dei videogiochi. Tradurre i pezzi separatamente ne distrugge il
    senso: "I missed" da solo diventa "mi sono perso", mentre la frase intera
    "I missed you too, father!" viene resa correttamente con "Anche tu mi sei
    mancato, padre!". Il traduttore ha bisogno della frase completa.
    """
    if not blocks:
        return []

    ordered = sorted(blocks, key=lambda b: (b["box"][1], b["box"][0]))
    lines = []
    for block in ordered:
        x1, y1, x2, y2 = block["box"]
        height = max(1, y2 - y1)
        placed = False
        for line in lines:
            ly1, ly2 = line["top"], line["bottom"]
            centre = (y1 + y2) / 2
            line_centre = (ly1 + ly2) / 2
            if abs(centre - line_centre) <= line_factor * max(height, ly2 - ly1):
                line["items"].append(block)
                line["top"] = min(ly1, y1)
                line["bottom"] = max(ly2, y2)
                placed = True
                break
        if not placed:
            lines.append({"items": [block], "top": y1, "bottom": y2})

    merged = []
    for line in lines:
        items = sorted(line["items"], key=lambda b: b["box"][0])
        group = [items[0]]
        for block in items[1:]:
            previous = group[-1]
            gap = block["box"][0] - previous["box"][2]
            height = max(1, previous["box"][3] - previous["box"][1])
            if gap <= gap_factor * height:
                group.append(block)
            else:
                merged.append(_join_blocks(group))
                group = [block]
        merged.append(_join_blocks(group))
    return merged


def _join_blocks(group):
    if len(group) == 1:
        return dict(group[0])
    text = " ".join(b["text"].strip() for b in group if b["text"].strip())
    return {
        "text": text,
        "score": min(b.get("score", 1.0) for b in group),
        "box": (
            min(b["box"][0] for b in group),
            min(b["box"][1] for b in group),
            max(b["box"][2] for b in group),
            max(b["box"][3] for b in group),
        ),
    }


def confirm_key(block):
    """Identita' usata per confermare un testo fra due letture successive.

    Volutamente NON contiene la posizione: i riquadri ballano di qualche
    pixel a ogni lettura, e includendo le coordinate una scritta ferma
    risultava "diversa" da se stessa, quindi non veniva mai confermata e non
    si disegnava piu' nulla (verificato).
    """
    return block.get("text", "").strip().casefold()


def screen_signature(blocks):
    """Riassunto del testo presente a schermo, per confronti fra letture."""
    return " | ".join(sorted(confirm_key(b) for b in blocks))


def nearly_same(current, previous, threshold=0.90):
    """Vero se due letture dicono in pratica la stessa cosa.

    L'OCR sbaglia un carattere ogni tanto ("father!" letto "fatherl"), e un
    confronto esatto lo trattava come testo nuovo: si ritraduceva e si
    ridisegnava, con una traduzione diversa ogni volta. Con un confronto
    tollerante la scritta resta quella che e', ferma."""
    if not current and not previous:
        return True
    if not current or not previous:
        return False
    return SequenceMatcher(None, current, previous).ratio() >= threshold


def drawn_key(block, bucket=60):
    """Identita' usata per decidere se vale la pena ridisegnare. Qui la
    posizione serve (una scritta che si sposta va riposizionata), ma a grana
    grossa, per non reagire al tremolio di pochi pixel."""
    x1, y1, _x2, _y2 = block["box"]
    return (confirm_key(block), x1 // bucket, y1 // bucket)


class TranslatorEngine(QObject):
    status = pyqtSignal(str)
    language_detected = pyqtSignal(str)
    running_changed = pyqtSignal(bool)
    paused_changed = pyqtSignal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.region = None
        self.source_lang = "auto"
        self.target_lang = "it"
        self.interval_ms = 1200
        self.continuous = False
        self.glossary = None

        self._capture = None
        self._overlay = None
        self._ocr = None
        self._ocr_lang = None
        self._translator = None
        self._effective_source = None
        self._prev_frame = None       # ultima cattura PULITA (overlay nascosto)
        self._previous_keys = set()    # testi letti al giro precedente
        self._drawn_signature = ""     # riassunto del testo attualmente a schermo
        self._drawn_boxes = []         # dove abbiamo disegnato (per capire quando ripulire)
        self._force_process = False    # forza una lettura anche senza cambiamenti
        self._busy = False
        self._running = False
        self._paused = False

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    @property
    def running(self):
        return self._running

    @property
    def paused(self):
        return self._paused

    # ------------------------------------------------------------ avvio/stop

    def start(self, region, source_lang, target_lang, glossary, interval_ms=1200,
              continuous=False):
        """continuous=False (predefinito): non si fa NIENTE finche' non lo
        chiedi col tasto rapido. E' l'unica modalita' che non pesa sul gioco:
        il riconoscimento del testo costa secondi di CPU, e ripeterlo in
        continuazione mentre giochi rende tutto meno fluido."""
        if self._running:
            self.stop()
        self.region = region
        self.source_lang = source_lang
        self.target_lang = target_lang
        self.glossary = glossary
        self.interval_ms = interval_ms
        self.continuous = continuous
        self._prev_frame = None
        self._previous_keys = set()
        self._drawn_signature = ""
        self._drawn_boxes = []
        self._force_process = False
        self._busy = False
        self._paused = False

        self.status.emit("Preparazione dei modelli...")
        try:
            self._capture = ScreenCapture(region)
            self._configure(source_lang if source_lang != "auto" else "en")
        except Exception as exc:
            self.status.emit(f"Errore in preparazione: {exc}")
            return

        self._overlay = OverlayWindow(region)
        self._overlay.show()
        self._running = True
        self.running_changed.emit(True)

        if continuous:
            self.status.emit("Traduzione continua attiva.")
            self._timer.start(self.interval_ms)
            QTimer.singleShot(0, self._tick)
        else:
            self.status.emit("Pronto: premi F9 per tradurre cio' che vedi.")
            # Timer leggerissimo: nessun riconoscimento, solo un confronto di
            # pixel per togliere la traduzione quando il testo sotto cambia,
            # cosi' non resta appesa a schermo su una frase ormai passata.
            self._timer.start(CLEAR_CHECK_MS)

    def translate_now(self):
        """Una singola traduzione, su richiesta."""
        if not self._running or self._busy or self._capture is None:
            return
        frame = self._capture.grab_region(self.region, retries=2, retry_delay=0.02)
        if frame is None:
            return
        self._prev_frame = frame
        self._previous_keys = set()
        self._drawn_signature = ""
        self._drawn_boxes = []
        self._busy = True
        self.status.emit("Traduco...")
        # allow_unconfirmed: qui la traduzione l'hai chiesta tu su una
        # schermata ferma, quindi non ha senso pretendere una seconda lettura
        # di conferma che non arriverebbe mai (in questa modalita' non ci sono
        # letture periodiche). Il filtro sulla confidenza resta attivo.
        QTimer.singleShot(0, lambda: self._process(frame, allow_unconfirmed=True))

    def _configure(self, source):
        """Prepara modello OCR e traduttore per la lingua di partenza data."""
        self._effective_source = source
        wanted = paddle_lang_for(source)
        if self._ocr is None or wanted != self._ocr_lang:
            self._ocr = OCREngine(lang=wanted)
            self._ocr_lang = wanted
        if source != self.target_lang:
            self._translator = Translator(
                from_code=source,
                to_code=self.target_lang,
                glossary=self.glossary,
                progress=self.status.emit,
            )
        else:
            self._translator = None

    def stop(self):
        self._timer.stop()
        was_running = self._running
        self._running = False
        self._paused = False
        self._busy = False

        if self._overlay is not None:
            self._overlay.hide()
            self._overlay.deleteLater()
            self._overlay = None
        self._capture = None

        if was_running:
            self.running_changed.emit(False)
            self.status.emit("Fermo.")

    def toggle_pause(self):
        if not self._running:
            return
        self._paused = not self._paused
        if self._overlay is not None:
            if self._paused:
                self._overlay.hide()
            else:
                self._prev_frame = None
                self._overlay.show()
        self.paused_changed.emit(self._paused)
        self.status.emit("In pausa." if self._paused else "In esecuzione.")

    # ------------------------------------------------------------------ ciclo

    def _tick(self):
        """Cattura e, se qualcosa e' cambiato, rilegge.

        L'overlay non viene mai nascosto: Windows lo esclude dalle catture
        (SetWindowDisplayAffinity), quindi ogni fotogramma e' gia' "pulito" e
        contiene il testo originale, non la nostra traduzione. E' cio' che
        rende la scritta ferma: prima l'overlay andava fatto sparire a ogni
        controllo e sfarfallava di continuo.
        """
        if not self._running or self._paused or self._busy or self._capture is None:
            return

        if not self.continuous:
            # Modalita' a richiesta: nessun riconoscimento. Si guarda solo se
            # lo schermo e' cambiato parecchio, per togliere una traduzione
            # ormai vecchia invece di lasciarla appesa sopra il dialogo nuovo.
            frame = self._capture.grab_region(self.region, retries=1, retry_delay=0.01)
            if frame is None:
                return
            if text_area_changed(frame, self._prev_frame, self._drawn_boxes):
                if self._overlay is not None:
                    self._overlay.clear()
                self._drawn_signature = ""
                self._drawn_boxes = []
                self._prev_frame = frame
            return

        # Ripiego per i (rari) sistemi dove l'esclusione non e' disponibile:
        # li' l'overlay va tolto di mezzo, altrimenti si rileggerebbe la
        # propria traduzione invece del testo originale.
        hide_needed = self._overlay is not None and not self._overlay.capture_excluded
        if hide_needed:
            self._overlay.hide()
            QApplication.processEvents()

        frame = self._capture.grab_region(self.region, retries=2, retry_delay=0.02)

        if hide_needed and not self._paused:
            self._overlay.show()

        if frame is None:
            return
        if not (frame_changed(frame, self._prev_frame) or self._force_process):
            return

        self._force_process = False
        self._prev_frame = frame
        self._busy = True
        QTimer.singleShot(0, lambda: self._process(frame))

    def _process(self, frame, allow_unconfirmed=False):
        if not self._running:
            self._busy = False
            return
        try:
            blocks = merge_line_blocks(
                [b for b in self._ocr.recognize(frame) if is_plausible_text(b)]
            )

            if self.source_lang == "auto" and blocks:
                detected = detect_from_blocks(blocks)
                if (
                    detected
                    and detected != self._effective_source
                    and detected != self.target_lang
                    and is_pair_available(detected, self.target_lang)
                ):
                    self.status.emit(f"Lingua rilevata: {detected}. Riconfiguro...")
                    previous_ocr_lang = self._ocr_lang
                    self._configure(detected)
                    self.language_detected.emit(detected)
                    # Cambiando modello OCR il testo va riletto: il primo
                    # passaggio ha usato l'alfabeto sbagliato.
                    if self._ocr_lang != previous_ocr_lang:
                        blocks = [
                            b for b in self._ocr.recognize(frame) if is_plausible_text(b)
                        ]
                    self.status.emit("In esecuzione.")

            # Conferma temporale: si disegna solo cio' che e' stato letto
            # identico anche al giro precedente. Il falso testo prodotto dalle
            # texture cambia continuamente e viene scartato qui.
            # Testo molto affidabile: si disegna subito. Testo dubbio: si
            # disegna solo se la lettura precedente diceva la stessa cosa.
            seen = {confirm_key(b): b for b in blocks}
            confirmed = [
                b for key, b in seen.items()
                if allow_unconfirmed
                or b.get("score", 0.0) >= HIGH_CONFIDENCE
                or key in self._previous_keys
            ]
            pending = [
                key for key, b in seen.items()
                if b.get("score", 0.0) < HIGH_CONFIDENCE and key not in self._previous_keys
            ]
            self._previous_keys = set(seen)
            # Con schermo fermo non arriverebbe mai una seconda lettura per
            # confermare i blocchi dubbi: se ce ne sono, se ne forza una.
            self._force_process = bool(pending)

            # Se il testo letto dice in pratica la stessa cosa gia' a schermo,
            # non si ritraduce e non si ridisegna: e' cio' che faceva cambiare
            # in continuazione la traduzione della stessa identica frase.
            # Il confronto e' tollerante, perche' l'OCR sbaglia un carattere
            # ogni tanto e un confronto esatto lo scambierebbe per testo nuovo.
            signature = screen_signature(confirmed)
            if nearly_same(signature, self._drawn_signature):
                return
            self._drawn_signature = signature
            self._drawn_boxes = [b["box"] for b in confirmed]

            for block in confirmed:
                block["translation"] = (
                    self._translator.translate(block["text"])
                    if self._translator is not None
                    else block["text"]
                )
            if self._overlay is not None:
                self._overlay.update_blocks(confirmed, frame)
        except Exception as exc:
            self.status.emit(f"Ciclo fallito: {exc}")
        finally:
            self._busy = False

