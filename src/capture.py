"""Cattura schermo tramite dxcam (Desktop Duplication API), con supporto
multi-monitor: individua automaticamente su quale schermo si trova la
regione richiesta e cattura da quello."""

import time

import dxcam
import numpy as np

# dxcam tiene le sue istanze in una cache a riferimenti deboli: appena il
# nostro ultimo riferimento sparisce, l'oggetto viene distrutto e rilascia le
# risorse COM di DirectX. Proprio li' si sono verificati crash nativi
# (access violation dentro Release, senza stack Python), sia fermando la
# traduzione sia riavviandola. Tenendo un riferimento permanente le camere
# non vengono mai distrutte durante la vita del programma: la memoria viene
# comunque restituita a Windows alla chiusura del processo.
_KEEP_ALIVE = []


def _create_camera(device_idx=0, output_idx=None):
    if output_idx is None:
        camera = dxcam.create(device_idx=device_idx)
    else:
        camera = dxcam.create(device_idx=device_idx, output_idx=output_idx)
    if camera not in _KEEP_ALIVE:
        _KEEP_ALIVE.append(camera)
    return camera


def list_monitors():
    """Ritorna un elenco di monitor collegati, ciascuno con device_idx,
    output_idx e le coordinate assolute (left, top, right, bottom) nello
    spazio del desktop virtuale che li unisce tutti (puo' avere origine
    negativa se un monitor secondario e' posizionato a sinistra o sopra
    il primario)."""
    monitors = []
    device_idx = 0
    while True:
        output_idx = 0
        found_any = False
        while True:
            try:
                cam = _create_camera(device_idx=device_idx, output_idx=output_idx)
            except IndexError:
                break
            found_any = True
            dc = cam._output.desc.DesktopCoordinates
            monitors.append({
                "device_idx": device_idx,
                "output_idx": output_idx,
                "left": dc.left,
                "top": dc.top,
                "right": dc.right,
                "bottom": dc.bottom,
            })
            # Non si rilascia cam: dxcam tiene una cache di istanze per
            # (device_idx, output_idx) e le riusa; rilasciarla qui la
            # invaliderebbe per chi la richiede di nuovo in seguito (crash
            # nativo in fase di garbage collection).
            output_idx += 1
        if not found_any:
            break
        device_idx += 1
    return monitors


def _monitor_for_region(region, monitors):
    """Trova il monitor che contiene il centro della regione, o in mancanza
    quello con la maggiore area di sovrapposizione (regione a cavallo di
    piu' monitor)."""
    left, top, right, bottom = region
    cx, cy = (left + right) / 2, (top + bottom) / 2
    for m in monitors:
        if m["left"] <= cx < m["right"] and m["top"] <= cy < m["bottom"]:
            return m

    def overlap_area(m):
        ox = max(0, min(right, m["right"]) - max(left, m["left"]))
        oy = max(0, min(bottom, m["bottom"]) - max(top, m["top"]))
        return ox * oy

    return max(monitors, key=overlap_area, default=None)


class ScreenCapture:
    def __init__(self, region):
        """region: (left, top, right, bottom) in coordinate assolute del
        desktop virtuale, usata per scegliere il monitor giusto."""
        monitors = list_monitors()
        monitor = _monitor_for_region(region, monitors) if monitors else None
        if monitor is None:
            self._device_idx = 0
            self._output_idx = None
            self._origin = (0, 0)
        else:
            self._device_idx = monitor["device_idx"]
            self._output_idx = monitor["output_idx"]
            self._origin = (monitor["left"], monitor["top"])
        self._cam = self._create_camera()

    def _create_camera(self):
        return _create_camera(self._device_idx, self._output_idx)

    def grab_region(self, region, retries=6, retry_delay=0.05):
        """region: (left, top, right, bottom) in pixel fisici, in coordinate
        assolute del desktop virtuale (le stesse per tutti i monitor).

        Nota: su questa macchina cam.grab(region=...) va in crash nativo
        (STATUS_STACK_BUFFER_OVERRUN) con dxcam 0.3.0. Come workaround si
        cattura sempre il fotogramma intero (relativo al monitor scelto in
        __init__) e si ritaglia in numpy dopo aver convertito la regione in
        coordinate relative a quel monitor.

        Con new_frame_only=True (il default di dxcam) grab() restituisce
        None quando non c'e' ancora un fotogramma "nuovo" secondo il suo
        contatore interno rispetto all'ultima chiamata: succede spesso
        chiamando grab() piu' volte a distanza di pochi millisecondi, come
        subito dopo aver nascosto/mostrato l'overlay. Percio' si riprova
        per un breve periodo, lasciando tempo al compositor di Windows di
        aggiornarsi, invece di accontentarsi subito dell'ultimo fotogramma
        in cache (che potrebbe essere quello vecchio, da prima del cambio).

        Se la cattura fallisce con un errore (perdita di accesso alla
        duplicazione desktop per un cambio di risoluzione, blocco schermo,
        sessione remota, ecc.) si lascia perdere questo fotogramma invece di
        propagare l'eccezione e far crashare tutto il programma: dxcam ha un
        suo meccanismo interno di recupero che si attiva da solo alle
        chiamate successive. Non si tenta di ricreare o rilasciare
        esplicitamente la cattura: farlo subito dopo un evento del genere ha
        causato un crash nativo (accesso a memoria non valida nella pulizia
        delle risorse COM) durante lo sviluppo.
        """
        frame = None
        for _ in range(retries):
            try:
                frame = self._cam.grab()
            except Exception as exc:
                print(f"Cattura schermo interrotta ({exc}); riprovo...")
                frame = None
            if frame is not None:
                break
            time.sleep(retry_delay)
        if frame is None:
            try:
                frame = self._cam.grab(new_frame_only=False)
            except Exception:
                frame = None
        if frame is None:
            return None

        ox, oy = self._origin
        left, top, right, bottom = region
        h, w = frame.shape[:2]
        rl = max(0, min(left - ox, w))
        rt = max(0, min(top - oy, h))
        rr = max(0, min(right - ox, w))
        rb = max(0, min(bottom - oy, h))

        # Copia contigua, non una vista sul fotogramma di dxcam: il ritaglio
        # viene passato a librerie native (PaddleOCR) che possono girare su un
        # altro thread mentre qui si cattura di nuovo. Con una vista si e'
        # verificato un crash nativo dentro il riconoscimento.
        return np.ascontiguousarray(frame[rt:rb, rl:rr])
