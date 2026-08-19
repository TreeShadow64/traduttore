"""Traduttore overlay per Windows: punto di avvio.

Apre l'interfaccia grafica; il lavoro vero (cattura schermo, OCR,
traduzione, disegno dell'overlay) e' in engine.py. Chiudendo la finestra
l'applicazione resta attiva nell'area di notifica.
"""

import ctypes
import os
import sys
import traceback

LOG_PATH = os.path.join(os.path.expanduser("~"), "traduttore_overlay.log")

# Nota: qui era stata impostata la priorita' BELOW_NORMAL per "lasciare la
# CPU al gioco". E' stata rimossa perche' peggiorava le cose: rallentava
# l'applicazione stessa senza restituire fluidita' al gioco, e soprattutto
# rendeva lentissima la risposta ai comandi, compresa la chiusura.


def _setup_output():
    """Avviato con pythonw.exe (doppio clic, senza finestra nera) il
    programma non ha ne' console ne' sys.stdout: senza questa parte la prima
    print o reconfigure lo terminerebbe subito, in silenzio. In quel caso si
    scrive tutto su un file di log, unico modo per capire cosa e' successo.
    """
    if sys.stdout is None or sys.stderr is None:
        try:
            handle = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
        except OSError:
            handle = open(os.devnull, "w", encoding="utf-8")
        sys.stdout = handle
        sys.stderr = handle
    else:
        # Il testo riconosciuto puo' contenere caratteri Unicode arbitrari: la
        # codepage di default della console manderebbe in crash le print().
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


_setup_output()

from dpi_utils import make_process_dpi_aware

# Va fatto prima di creare qualunque finestra, altrimenti con lo scaling del
# display attivo le coordinate non corrispondono ai pixel catturati.
make_process_dpi_aware()

from PyQt6.QtWidgets import QApplication

from gui import MainWindow


def main():
    try:
        app = QApplication(sys.argv)
        app.setQuitOnLastWindowClosed(False)  # resta vivo nell'area di notifica
        window = MainWindow()
        window.show()
        sys.exit(app.exec())
    except SystemExit:
        raise
    except Exception:
        # Senza console un errore sparirebbe nel nulla: qui resta sul log.
        traceback.print_exc()
        raise


if __name__ == "__main__":
    main()
