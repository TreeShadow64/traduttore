# Build: attivare il venv, poi lanciare
#   pyinstaller Traduttore.spec --noconfirm
# Il risultato (onedir, per avvio rapido) finisce in dist\Traduttore\.
# Per pubblicare un aggiornamento: comprimere quella cartella in un .zip e
# allegarlo a una release GitHub con tag v<versione> (vedi src/version.py e
# src/updater.py).

from PyInstaller.utils.hooks import collect_all

block_cipher = None

datas = [("src/assets", "assets")]
binaries = []
hiddenimports = []

# paddleocr/paddlepaddle/argostranslate caricano modelli e moduli in modo
# dinamico: senza collect_all PyInstaller non li trova da solo.
for pkg in ("paddleocr", "paddlepaddle", "paddle", "argostranslate", "lingua"):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

a = Analysis(
    ["src/main.py"],
    pathex=["src"],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Traduttore",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    icon="traduttore.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    name="Traduttore",
)
