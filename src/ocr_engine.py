"""Wrapper minimale attorno a PaddleOCR."""

import os

# Su questa macchina (GPU AMD, paddlepaddle 3.3.1) il backend oneDNN va in
# crash nativo durante l'inferenza su CPU (STATUS_STACK_BUFFER_OVERRUN).
# Va disattivato prima di importare paddleocr.
os.environ.setdefault("PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT", "False")

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from paddleocr import PaddleOCR  # noqa: E402

# Lato lungo oltre il quale l'immagine viene rimpicciolita prima del
# riconoscimento (le coordinate vengono poi riportate alla scala originale).
# Tarato per NON toccare un singolo schermo 1080p, dove ridurre farebbe
# perdere il testo piccolo: interviene solo su aree enormi, tipo piu' monitor.
MAX_SIDE = 1920

# Modelli leggeri "tiny". Misurato su questa macchina: a schermo intero
# 5,6 s contro i 63 s dei modelli "medium" usati prima, e su un riquadro di
# testo 0,31 s contro 4,08 s, con risultato identico carattere per carattere.
# La differenza fra un'app inusabile e una utilizzabile.
DETECTION_MODEL = "PP-OCRv6_tiny_det"
RECOGNITION_MODEL = "PP-OCRv6_tiny_rec"

# Quanti core lasciare usare al riconoscimento. Senza limite PaddleOCR ne
# occupa quanti ne trova (qui 12) e per qualche secondo si prende tutta la
# CPU: il gioco perde fluidita' e i comandi rispondono in ritardo. Con due
# core il riconoscimento resta rapido e il resto della macchina respira.
CPU_THREADS = 2


class OCREngine:
    def __init__(self, lang="en", cpu_threads=CPU_THREADS):
        options = dict(
            lang=lang,
            cpu_threads=cpu_threads,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )
        try:
            self._ocr = PaddleOCR(
                text_detection_model_name=DETECTION_MODEL,
                text_recognition_model_name=RECOGNITION_MODEL,
                **options,
            )
        except Exception:
            # Per alcune lingue i modelli leggeri possono non esistere: in tal
            # caso si torna alla scelta automatica di PaddleOCR.
            self._ocr = PaddleOCR(**options)

    def recognize(self, image):
        """image: array RGB (H, W, 3), es. un ritaglio catturato da dxcam.

        Ritorna una lista di dict: {"text": str, "score": float, "box": (x1, y1, x2, y2)}
        con il box in pixel relativi all'immagine passata in ingresso.
        """
        height, width = image.shape[:2]
        scale = 1.0
        source = image
        longest = max(height, width)
        if longest > MAX_SIDE:
            scale = MAX_SIDE / longest
            source = cv2.resize(
                image,
                (max(1, int(width * scale)), max(1, int(height * scale))),
                interpolation=cv2.INTER_AREA,
            )
        source = np.ascontiguousarray(source)

        results = self._ocr.predict(source)
        blocks = []
        inverse = 1.0 / scale
        for res in results:
            texts = res.get("rec_texts", [])
            scores = res.get("rec_scores", [])
            boxes = res.get("rec_boxes", [])
            for text, score, box in zip(texts, scores, boxes):
                x1, y1, x2, y2 = (int(v) for v in box)
                if scale != 1.0:
                    x1 = int(round(x1 * inverse))
                    y1 = int(round(y1 * inverse))
                    x2 = int(round(x2 * inverse))
                    y2 = int(round(y2 * inverse))
                    x1 = max(0, min(x1, width))
                    x2 = max(0, min(x2, width))
                    y1 = max(0, min(y1, height))
                    y2 = max(0, min(y2, height))
                blocks.append({"text": text, "score": float(score), "box": (x1, y1, x2, y2)})
        return blocks
