"""Controllo e applicazione aggiornamenti da GitHub Releases.

Il pacchetto pubblicato (build PyInstaller, cartella "onedir") vive in una
cartella d'installazione fissa; per aggiornarlo senza reinstallare, questo
modulo:
1. legge l'ultima release da GitHub,
2. se piu' recente della versione corrente, scarica lo zip dell'asset,
3. scrive ed esegue uno script .bat che aspetta la chiusura dell'app,
   sostituisce i file e la riavvia (Windows non permette di sovrascrivere
   un .exe mentre e' in esecuzione, va fatto da un processo esterno).
"""

import json
import os
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

from version import __version__

GITHUB_REPO = "TreeShadow64/traduttore"  # owner/repo su GitHub
RELEASES_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"


class UpdateError(Exception):
    pass


def _parse_version(v):
    v = v.lstrip("vV").strip()
    parts = []
    for p in v.split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def check_for_update(timeout=8):
    """Ritorna None se sei gia' aggiornato, altrimenti un dict con
    {version, download_url, notes}. Solleva UpdateError se il controllo
    fallisce (rete assente, repo senza release, ecc.)."""
    req = urllib.request.Request(
        RELEASES_API,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "Traduttore-Updater"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        raise UpdateError(str(exc)) from exc

    latest_tag = data.get("tag_name", "")
    if not latest_tag or _parse_version(latest_tag) <= _parse_version(__version__):
        return None

    asset_url = None
    for asset in data.get("assets", []):
        if asset.get("name", "").lower().endswith(".zip"):
            asset_url = asset.get("browser_download_url")
            break
    if not asset_url:
        raise UpdateError("la release piu' recente non ha un pacchetto .zip allegato")

    return {"version": latest_tag, "download_url": asset_url, "notes": data.get("body", "")}


def download_update(download_url, on_progress=None):
    """Scarica lo zip dell'aggiornamento in una cartella temporanea e ne
    ritorna il percorso."""
    tmp_dir = tempfile.mkdtemp(prefix="traduttore_update_")
    zip_path = os.path.join(tmp_dir, "update.zip")

    req = urllib.request.Request(download_url, headers={"User-Agent": "Traduttore-Updater"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        total = int(resp.headers.get("Content-Length", 0))
        done = 0
        with open(zip_path, "wb") as f:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if on_progress and total:
                    on_progress(done / total)
    return zip_path


def apply_update_and_restart(zip_path):
    """Sostituisce i file dell'app installata con quelli nello zip scaricato
    e la riavvia. Chi chiama questa funzione deve chiudere subito dopo
    l'app: la sostituzione la fa un processo esterno (.bat)."""
    if not getattr(sys, "frozen", False):
        raise UpdateError(
            "l'aggiornamento automatico funziona solo nella versione pacchettizzata (.exe), non in sviluppo"
        )

    install_dir = os.path.dirname(sys.executable)
    exe_name = os.path.basename(sys.executable)
    extract_dir = os.path.join(os.path.dirname(zip_path), "extracted")

    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(extract_dir)

    # Se lo zip contiene una sola cartella (es. "Traduttore/"), i file veri
    # sono un livello sotto.
    entries = os.listdir(extract_dir)
    if len(entries) == 1 and os.path.isdir(os.path.join(extract_dir, entries[0])):
        extract_dir = os.path.join(extract_dir, entries[0])

    work_dir = os.path.dirname(zip_path)
    bat_path = os.path.join(work_dir, "apply_update.bat")
    with open(bat_path, "w", encoding="utf-8") as f:
        f.write(
            "@echo off\n"
            ":wait\n"
            f'tasklist /FI "IMAGENAME eq {exe_name}" 2>NUL | find /I "{exe_name}" >NUL\n'
            'if "%ERRORLEVEL%"=="0" (\n'
            "    timeout /t 1 /nobreak >NUL\n"
            "    goto wait\n"
            ")\n"
            f'xcopy "{extract_dir}\\*" "{install_dir}\\" /E /Y /I >NUL\n'
            f'start "" "{os.path.join(install_dir, exe_name)}"\n'
            f'rmdir /S /Q "{work_dir}"\n'
            'del "%~f0"\n'
        )

    subprocess.Popen(
        ["cmd.exe", "/c", bat_path],
        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
        close_fds=True,
    )
