"""Finestra principale del traduttore overlay."""

import os
import sys

import keyboard
from PyQt6.QtCore import Qt, QObject, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

import settings as settings_mod
import updater
from engine import TranslatorEngine
from glossary import Glossary
from region_select import RegionSelector
from translator import list_source_languages, list_target_languages
from version import __version__

LANGUAGE_NAMES = {
    "ar": "Arabo", "bg": "Bulgaro", "bn": "Bengalese", "ca": "Catalano",
    "cs": "Ceco", "da": "Danese", "de": "Tedesco", "el": "Greco",
    "en": "Inglese", "eo": "Esperanto", "es": "Spagnolo", "et": "Estone",
    "eu": "Basco", "fa": "Persiano", "fi": "Finlandese", "fr": "Francese",
    "ga": "Irlandese", "gl": "Galiziano", "he": "Ebraico", "hi": "Hindi",
    "hu": "Ungherese", "id": "Indonesiano", "it": "Italiano", "ja": "Giapponese",
    "ko": "Coreano", "lt": "Lituano", "lv": "Lettone", "ms": "Malese",
    "nb": "Norvegese", "nl": "Olandese", "pl": "Polacco", "pt": "Portoghese",
    "ro": "Rumeno", "ru": "Russo", "sk": "Slovacco", "sl": "Sloveno",
    "sq": "Albanese", "sv": "Svedese", "sw": "Swahili", "th": "Thai",
    "tl": "Filippino", "tr": "Turco", "uk": "Ucraino", "ur": "Urdu",
    "vi": "Vietnamita", "zh": "Cinese", "zt": "Cinese (trad.)", "pb": "Portoghese (BR)",
}

STYLE = """
QWidget#root {
    background: #12141c;
    color: #e8ebf5;
    font-family: 'Segoe UI';
}
QLabel { color: #e8ebf5; }
QLabel#title { font-size: 25px; font-weight: 700; color: #ffffff; }
QLabel#subtitle { font-size: 13px; color: #8d93ad; }
QLabel#sectionLabel { font-size: 12px; font-weight: 600; color: #9aa1bd; }
QLabel#hint { font-size: 12px; color: #767c96; }
QFrame#card {
    background: #1a1d29;
    border: 1px solid #262a3a;
    border-radius: 14px;
}
QComboBox {
    background: #222634; border: 1px solid #333849; border-radius: 9px;
    padding: 9px 12px; color: #e8ebf5; font-size: 14px; min-height: 20px;
}
QComboBox:hover { border-color: #4d5570; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox QAbstractItemView {
    background: #1a1d29; color: #e8ebf5; border: 1px solid #333849;
    selection-background-color: #6c5ce7; outline: none;
}
QPushButton {
    background: #262a3a; color: #e8ebf5; border: none; border-radius: 10px;
    padding: 11px 18px; font-size: 14px; font-weight: 600;
}
QPushButton:hover { background: #303549; }
QPushButton#primary { background: #6c5ce7; color: #ffffff; font-size: 15px; padding: 14px 20px; }
QPushButton#primary:hover { background: #7d6ef0; }
QPushButton#danger { background: #e05572; color: #ffffff; font-size: 15px; padding: 14px 20px; }
QPushButton#danger:hover { background: #ec6a85; }
QPlainTextEdit {
    background: #222634; border: 1px solid #333849; border-radius: 10px;
    padding: 9px; color: #e8ebf5; font-size: 13px;
}
QLabel#status {
    background: #1a1d29; border: 1px solid #262a3a; border-radius: 10px;
    padding: 10px 14px; color: #9aa1bd; font-size: 13px;
}
QLabel#badge {
    background: #232a44; border-radius: 8px; padding: 5px 10px;
    color: #8fa6ff; font-size: 12px; font-weight: 600;
}
"""


def _asset_path(*parts):
    """Percorso di una risorsa bundlata, sia in sviluppo (src/assets/...)
    sia impacchettata con PyInstaller (dentro sys._MEIPASS)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", *parts)


def _make_icon():
    """Icona dell'app: usa icon.png se presente, altrimenti un placeholder
    disegnato a runtime (cosi' l'app parte comunque se manca l'asset)."""
    icon_path = _asset_path("icon.png")
    if os.path.isfile(icon_path):
        return QIcon(icon_path)

    pixmap = QPixmap(64, 64)
    pixmap.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(108, 92, 231))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(4, 4, 56, 56, 16, 16)
    painter.setPen(QColor(255, 255, 255))
    painter.setFont(QFont("Segoe UI", 30, QFont.Weight.Bold))
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "T")
    painter.end()
    return QIcon(pixmap)


class _HotkeyBridge(QObject):
    """Gli hook della tastiera girano su un thread diverso da quello grafico:
    i segnali Qt fanno da ponte sicuro verso l'interfaccia."""

    translate_now = pyqtSignal()
    toggle_pause = pyqtSignal()
    stop = pyqtSignal()


class _UpdateWorker(QThread):
    """Controllo/installazione aggiornamenti su un thread separato, per non
    bloccare l'interfaccia durante la chiamata di rete o il download."""

    checked = pyqtSignal(object, object)  # (info|None, errore|None)
    progress = pyqtSignal(float)
    applied = pyqtSignal(object)  # errore|None

    def __init__(self, mode, download_url=None, parent=None):
        super().__init__(parent)
        self.mode = mode
        self.download_url = download_url

    def run(self):
        if self.mode == "check":
            try:
                info = updater.check_for_update()
                self.checked.emit(info, None)
            except updater.UpdateError as exc:
                self.checked.emit(None, str(exc))
        else:
            try:
                zip_path = updater.download_update(self.download_url, on_progress=self.progress.emit)
                updater.apply_update_and_restart(zip_path)
                self.applied.emit(None)
            except Exception as exc:
                self.applied.emit(str(exc))


def _language_label(code):
    return f"{LANGUAGE_NAMES.get(code, code.upper())} ({code})"


def _card(*widgets, spacing=10):
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 14, 16, 16)
    layout.setSpacing(spacing)
    for widget in widgets:
        if isinstance(widget, QWidget):
            layout.addWidget(widget)
        else:
            layout.addLayout(widget)
    return frame


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.config = settings_mod.load()
        self.glossary = Glossary(self.config.get("keep_terms"))
        self.region = tuple(self.config["region"]) if self.config.get("region") else None

        self.engine = TranslatorEngine(self)
        self.engine.status.connect(self._set_status)
        self.engine.running_changed.connect(self._on_running_changed)
        self.engine.language_detected.connect(self._on_language_detected)

        self._selector = None
        self._build_ui()
        self._install_hotkeys()
        self._refresh_region_label()

    # ------------------------------------------------------------------- UI

    def _build_ui(self):
        self.setObjectName("root")
        self.setWindowTitle("Traduttore Overlay")
        self.setWindowIcon(_make_icon())
        self.setStyleSheet(STYLE)
        self.setMinimumWidth(470)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 20)
        root.setSpacing(14)

        title = QLabel("Traduttore Overlay")
        title.setObjectName("title")
        subtitle = QLabel("Traduce il testo sullo schermo, sopra il testo originale")
        subtitle.setObjectName("subtitle")
        root.addWidget(title)
        root.addWidget(subtitle)

        # --- lingue
        self.source_combo = QComboBox()
        self.target_combo = QComboBox()
        self._fill_languages()

        lang_row = QHBoxLayout()
        lang_row.setSpacing(10)
        source_box = QVBoxLayout()
        source_label = QLabel("DA")
        source_label.setObjectName("sectionLabel")
        source_box.addWidget(source_label)
        source_box.addWidget(self.source_combo)
        target_box = QVBoxLayout()
        target_label = QLabel("A")
        target_label.setObjectName("sectionLabel")
        target_box.addWidget(target_label)
        target_box.addWidget(self.target_combo)
        lang_row.addLayout(source_box)
        lang_row.addLayout(target_box)
        root.addWidget(_card(lang_row))

        # --- area
        self.region_label = QLabel()
        self.region_label.setObjectName("hint")
        pick_button = QPushButton("Scegli area dello schermo")
        pick_button.clicked.connect(self._pick_region)
        area_label = QLabel("AREA DA TRADURRE")
        area_label.setObjectName("sectionLabel")
        root.addWidget(_card(area_label, pick_button, self.region_label))

        # --- avvio
        self.continuous_check = QCheckBox("Traduzione continua (pesa sul gioco)")
        self.continuous_check.setChecked(bool(self.config.get("continuous", False)))
        root.addWidget(self.continuous_check)

        self.action_button = QPushButton("Avvia traduzione")
        self.action_button.setObjectName("primary")
        self.action_button.clicked.connect(self._toggle_running)
        root.addWidget(self.action_button)

        self.status_label = QLabel("Pronto.")
        self.status_label.setObjectName("status")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        hint = QLabel("F9 traduci adesso  ·  F10 ferma  ·  Ctrl+Alt+Q chiude subito  ·  la finestra puo' restare chiusa, l'app resta nell'area di notifica")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        # --- glossario
        glossary_label = QLabel("NON TRADURRE (un termine per riga)")
        glossary_label.setObjectName("sectionLabel")
        self.glossary_edit = QPlainTextEdit()
        self.glossary_edit.setPlainText("\n".join(self.glossary.keep_terms))
        self.glossary_edit.setFixedHeight(110)
        glossary_hint = QLabel("Nomi propri e frasi iconiche restano in originale, anche dentro una frase tradotta.")
        glossary_hint.setObjectName("hint")
        glossary_hint.setWordWrap(True)
        save_glossary = QPushButton("Salva elenco")
        save_glossary.clicked.connect(self._save_glossary)
        root.addWidget(_card(glossary_label, self.glossary_edit, glossary_hint, save_glossary))

        app_label = QLabel("APP")
        app_label.setObjectName("sectionLabel")
        self.update_status = QLabel(f"Versione {__version__}.")
        self.update_status.setObjectName("hint")
        self.update_status.setWordWrap(True)
        self.update_button = QPushButton("Cerca aggiornamenti")
        self.update_button.clicked.connect(self._check_for_updates)
        root.addWidget(_card(app_label, self.update_status, self.update_button))

        self._build_tray()

    def _build_tray(self):
        self.tray = QSystemTrayIcon(_make_icon(), self)
        self.tray.setToolTip("Traduttore Overlay")
        menu = QMenu()
        show_action = QAction("Mostra finestra", self)
        show_action.triggered.connect(self._show_from_tray)
        pause_action = QAction("Pausa / Riprendi (F9)", self)
        pause_action.triggered.connect(self.engine.toggle_pause)
        update_action = QAction("Cerca aggiornamenti", self)
        update_action.triggered.connect(self._check_for_updates)
        quit_action = QAction("Esci", self)
        quit_action.triggered.connect(self._quit)
        menu.addAction(show_action)
        menu.addAction(pause_action)
        menu.addSeparator()
        menu.addAction(update_action)
        menu.addSeparator()
        menu.addAction(quit_action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self._show_from_tray()
            if reason == QSystemTrayIcon.ActivationReason.Trigger
            else None
        )
        self.tray.show()

    def _check_for_updates(self):
        self.update_button.setEnabled(False)
        self.update_button.setText("Controllo…")
        self._update_worker = _UpdateWorker("check")
        self._update_worker.checked.connect(self._on_update_checked)
        self._update_worker.start()

    def _on_update_checked(self, info, error):
        self.update_button.setEnabled(True)
        self.update_button.setText("Cerca aggiornamenti")
        if error:
            self.update_status.setText(f"Versione {__version__}. Controllo non riuscito ({error}).")
            return
        if info is None:
            self.update_status.setText(f"Versione {__version__}. Sei già aggiornato.")
            return

        self.update_status.setText(f"Versione {__version__}. Disponibile la {info['version']}.")
        reply = QMessageBox.question(
            self,
            "Aggiornamento disponibile",
            f"È disponibile la versione {info['version']} (hai la {__version__}).\n\n"
            "Vuoi scaricarla e installarla ora? L'app si chiuderà e si riaprirà da sola.",
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._install_update(info["download_url"])

    def _install_update(self, download_url):
        self.update_button.setEnabled(False)
        self.update_button.setText("Download 0%")
        self._update_worker = _UpdateWorker("install", download_url=download_url)
        self._update_worker.progress.connect(
            lambda p: self.update_button.setText(f"Download {int(p * 100)}%")
        )
        self._update_worker.applied.connect(self._on_update_applied)
        self._update_worker.start()

    def _on_update_applied(self, error):
        if error:
            self.update_button.setEnabled(True)
            self.update_button.setText("Cerca aggiornamenti")
            QMessageBox.warning(self, "Aggiornamento non riuscito", error)
            return
        QApplication.quit()

    def _fill_languages(self):
        sources = list_source_languages()
        targets = list_target_languages("en")
        if not sources:
            sources = ["en"]
        if not targets:
            targets = ["it"]

        self.source_combo.addItem("Rileva automaticamente", "auto")
        for code in sources:
            self.source_combo.addItem(_language_label(code), code)
        for code in targets:
            self.target_combo.addItem(_language_label(code), code)

        self._select_value(self.source_combo, self.config.get("source_lang", "auto"))
        self._select_value(self.target_combo, self.config.get("target_lang", "it"))
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)

    @staticmethod
    def _select_value(combo, value):
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _on_source_changed(self):
        """Le lingue di destinazione dipendono dalla lingua di partenza."""
        source = self.source_combo.currentData()
        current_target = self.target_combo.currentData()
        base = "en" if source in (None, "auto") else source
        targets = list_target_languages(base) or ["it"]
        self.target_combo.blockSignals(True)
        self.target_combo.clear()
        for code in targets:
            self.target_combo.addItem(_language_label(code), code)
        self._select_value(self.target_combo, current_target)
        self.target_combo.blockSignals(False)

    # -------------------------------------------------------------- azioni

    def _refresh_region_label(self):
        if not self.region:
            self.region_label.setText(
                "Nessuna area selezionata. Consiglio: scegli solo il riquadro dei "
                "dialoghi, non tutto lo schermo."
            )
            return
        left, top, right, bottom = self.region
        width, height = right - left, bottom - top
        text = f"Selezionata: {width} x {height} px  (da {left}, {top})"
        # Il tempo di elaborazione cresce con l'area e con la quantita' di
        # testo: su tutto lo schermo si passa da meno di un secondo a diversi
        # secondi per aggiornamento.
        if width * height > 1_200_000:
            text += "\nArea molto grande: gli aggiornamenti saranno lenti. Meglio restringerla."
        self.region_label.setText(text)

    def _pick_region(self):
        self.showMinimized()
        self._selector = RegionSelector()
        self._selector.region_selected.connect(self._on_region_selected)
        self._selector.cancelled.connect(self._on_region_cancelled)
        self._selector.start()

    def _on_region_selected(self, region):
        self.region = region
        self._refresh_region_label()
        self._persist()
        self.showNormal()
        self.raise_()
        self._set_status("Area selezionata. Premi «Avvia traduzione».")

    def _on_region_cancelled(self):
        self.showNormal()
        self.raise_()

    def _toggle_running(self):
        if self.engine.running:
            self.engine.stop()
            return
        if not self.region:
            self._set_status("Scegli prima un'area dello schermo.")
            return
        self._save_glossary(silent=True)
        self._persist()
        self.engine.start(
            self.region,
            self.source_combo.currentData(),
            self.target_combo.currentData(),
            self.glossary,
            self.config.get("interval_ms", 1200),
            continuous=self.continuous_check.isChecked(),
        )

    def _save_glossary(self, silent=False):
        terms = [line.strip() for line in self.glossary_edit.toPlainText().splitlines() if line.strip()]
        self.glossary.set_terms(terms)
        self.config["keep_terms"] = terms
        settings_mod.save(self.config)
        if not silent:
            self._set_status(f"Elenco salvato: {len(terms)} termini protetti.")

    def _persist(self):
        self.config["source_lang"] = self.source_combo.currentData()
        self.config["target_lang"] = self.target_combo.currentData()
        self.config["region"] = list(self.region) if self.region else None
        self.config["continuous"] = self.continuous_check.isChecked()
        settings_mod.save(self.config)

    # --------------------------------------------------------------- eventi

    def _set_status(self, message):
        self.status_label.setText(message)

    def _on_running_changed(self, running):
        self.action_button.setText("Ferma traduzione" if running else "Avvia traduzione")
        self.action_button.setObjectName("danger" if running else "primary")
        self.action_button.setStyleSheet("")  # forza il riuso del foglio di stile

    def _on_language_detected(self, code):
        self._set_status(f"Lingua rilevata automaticamente: {_language_label(code)}")

    def _install_hotkeys(self):
        self._bridge = _HotkeyBridge()
        self._bridge.translate_now.connect(self._hotkey_translate)
        self._bridge.toggle_pause.connect(self.engine.toggle_pause)
        self._bridge.stop.connect(self.engine.stop)
        try:
            keyboard.add_hotkey("f9", self._bridge.translate_now.emit)
            keyboard.add_hotkey("f10", self._bridge.stop.emit)
            # Uscita immediata, gestita dal thread della tastiera: funziona
            # anche mentre il programma e' occupato a riconoscere il testo.
            # Nasce da un problema concreto: chiuderlo era diventato difficile.
            keyboard.add_hotkey("ctrl+alt+q", lambda: os._exit(0))
        except Exception:
            self._set_status("Tasti rapidi non disponibili (servono permessi elevati).")

    def _hotkey_translate(self):
        if not self.engine.running:
            return
        if self.engine.continuous:
            self.engine.toggle_pause()
        else:
            self.engine.translate_now()

    def _show_from_tray(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        """Chiudere la finestra non chiude l'app: resta nell'area di notifica,
        cosi' la traduzione continua mentre si gioca."""
        if self.tray.isVisible():
            event.ignore()
            self.hide()
            self.tray.showMessage(
                "Traduttore Overlay",
                "Resto in esecuzione qui. F9 pausa, F10 ferma.",
                QSystemTrayIcon.MessageIcon.Information,
                2500,
            )
        else:
            event.accept()

    def _quit(self):
        self.engine.stop()
        try:
            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        self.tray.hide()
        QApplication.instance().quit()
