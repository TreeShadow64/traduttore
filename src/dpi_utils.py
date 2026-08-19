"""Utility per rendere il processo consapevole del DPI su Windows.

Senza questo, con lo scaling del display attivo (125%, 150%, ...) le
coordinate restituite da tkinter (logiche) non corrisponderebbero ai
pixel fisici catturati da dxcam, sfasando la selezione dell'area.
Va chiamata il prima possibile, prima di creare qualunque finestra Tk.
"""

import ctypes


def make_process_dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
