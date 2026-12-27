# -*- coding: utf-8 -*-
"""
MehburAI - Gemma dosyaları (indirme ve kontrol)
================================================
Gemma, bilgisayarın içinde çalışan yapay zekadır (Google'ın açık modeli, Apache-2.0).
Onu çalıştıran motor llama.cpp'dir (MIT). İkisi de `data/gemma/` altında durur.

Hem kurucu (`installer.py`) hem uygulama kullanır; bu yüzden YALNIZCA Python'un kendi
kütüphaneleriyle yazılmıştır (kurucu küçük kalsın).

  • Bağlantı koparsa indirme kaldığı yerden devam eder (`.part` dosyası + HTTP Range).
  • Her dosyanın parmak izi (sha256) kontrol edilir; tutmayan dosya kullanılmaz.
"""

import ctypes
import hashlib
import os
import shutil
import urllib.error
import urllib.request
import zipfile
from typing import Callable, List, NamedTuple, Optional, Tuple


class Item(NamedTuple):
    name: str
    url: str
    size: int
    sha256: str


class Stopped(Exception):
    """İndirme kullanıcı tarafından durduruldu (yarım dosya saklanır)."""


# Sürümler sabittir: adresin gösterdiği dosya sonradan değişse bile parmak izi tutmaz.
ENGINE = Item(
    "llama-b13729-bin-win-vulkan-x64.zip",
    "https://github.com/ggml-org/llama.cpp/releases/download/b13729/llama-b13729-bin-win-vulkan-x64.zip",
    31196067, "7d44fb73f38344cdcf69d92e1617586d34074e32ac7ec53c9c27d924f772edb2")

_E4B = "https://huggingface.co/ggml-org/gemma-4-E4B-it-GGUF/resolve/8903cb408c7df39cde2ed15fac397e6d7be92951/"
_E2B = "https://huggingface.co/ggml-org/gemma-4-E2B-it-GGUF/resolve/2a8538c2e2d4687953a86c422c7c623cfd022880/"

# (dil modeli, resim anlama dosyası)
MODELS = {
    "e4b": (
        Item("gemma-4-E4B-it-Q4_0.gguf", _E4B + "gemma-4-E4B-it-Q4_0.gguf", 4590807392,
             "a555b900214b477d8880e7832e0b8925e139b0159640036b09fe472b6f2097f2"),
        Item("mmproj-gemma-4-E4B-it-Q8_0.gguf", _E4B + "mmproj-gemma-4-E4B-it-Q8_0.gguf", 559874848,
             "9257f21a0f5358204b4a612cff83fad2e56412f4f607f0049331ce60c0cf9d34"),
    ),
    "e2b": (
        Item("gemma-4-E2B-it-Q4_0.gguf", _E2B + "gemma-4-E2B-it-Q4_0.gguf", 2841481184,
             "8e30dff3ac4c8434c49a7036fa15564bdbb6044e42bf04550bf1a096ad7e6a52"),
        Item("mmproj-gemma-4-E2B-it-Q8_0.gguf", _E2B + "mmproj-gemma-4-E2B-it-Q8_0.gguf", 557368096,
             "042cc2561806cd3b5cb5efb25cab76911e3100c43cc09d854904f921924b1429"),
    ),
}

RETRIES = 30            # bağlantı koptukça (ilerleme olmadan) en çok bu kadar yeniden denenir
RETRY_WAIT = 5.0        # sn
SPARE_BYTES = 1 << 30   # diskte indirmeden sonra da en az 1 GB boş kalsın


# ─────────────────────────────────────────────
# Bilgisayarın gücü → hangi Gemma?
# ─────────────────────────────────────────────

def _ram_gb() -> float:
    class MemoryStatus(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + [
            (n, ctypes.c_ulonglong) for n in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile",
                                              "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual")]
    st = MemoryStatus()
    st.dwLength = ctypes.sizeof(st)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
    return st.ullTotalPhys / 2 ** 30


def _vram_gb() -> float:
    """En güçlü ekran kartının belleği (Windows kayıt defterinden; her marka için çalışır)."""
    import winreg
    best = 0
    path = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as root:
            for i in range(32):
                try:
                    with winreg.OpenKey(root, winreg.EnumKey(root, i)) as card:
                        value = winreg.QueryValueEx(card, "HardwareInformation.qwMemorySize")[0]
                    best = max(best, int(value))
                except (OSError, TypeError, ValueError):
                    continue
    except OSError:
        pass
    return best / 2 ** 30


def detect_hardware() -> Tuple[float, float]:
    """(RAM GB, ekran kartı belleği GB) — öğrenilemeyen değer 0 döner."""
    values = []
    for probe in (_ram_gb, _vram_gb):
        try:
            values.append(probe())
        except Exception:
            values.append(0.0)
    return values[0], values[1]


def choose_model(ram_gb: float, vram_gb: float) -> str:
    """Büyük model (e4b) ya 6 GB'lık ekran kartı ya da 16 GB RAM ister; yoksa küçük model (e2b)."""
    return "e4b" if vram_gb >= 5.5 or ram_gb >= 15 else "e2b"


def has_fast_gpu() -> bool:
    return detect_hardware()[1] >= 5.5


# ─────────────────────────────────────────────
# Neler kurulu?
# ─────────────────────────────────────────────

def engine_exe(folder: str) -> str:
    return os.path.join(folder, "engine", "llama-server.exe")


def _engine_mark(folder: str) -> str:
    return os.path.join(folder, "engine", "surum.txt")


def _engine_ok(folder: str) -> bool:
    try:
        with open(_engine_mark(folder), encoding="utf-8") as f:
            return f.read().strip() == ENGINE.sha256 and os.path.isfile(engine_exe(folder))
    except OSError:
        return False


def _file_ok(folder: str, item: Item) -> bool:
    """İndirme bitip parmak izi doğrulanınca dosya asıl adını alır; burada boyuta bakmak yeter."""
    try:
        return os.path.getsize(os.path.join(folder, item.name)) == item.size
    except OSError:
        return False


def installed_model(folder: str) -> Optional[str]:
    """Kullanıma hazır model ('e4b' | 'e2b'); eksik varsa None."""
    if _engine_ok(folder):
        for key, items in MODELS.items():
            if all(_file_ok(folder, i) for i in items):
                return key
    return None


def missing_items(folder: str, model: str) -> List[Item]:
    items = [] if _engine_ok(folder) else [ENGINE]
    return items + [i for i in MODELS[model] if not _file_ok(folder, i)]


def remaining_bytes(folder: str, model: str) -> int:
    """Daha inecek veri (yarım kalmış dosyaların inen kısmı sayılmaz)."""
    return sum(i.size - min(i.size, _size(os.path.join(folder, i.name + ".part")))
               for i in missing_items(folder, model))


# ─────────────────────────────────────────────
# İndirme
# ─────────────────────────────────────────────

def _free_bytes(path: str) -> int:
    return shutil.disk_usage(path).free


def _size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 22):
            h.update(chunk)
    return h.hexdigest()


def _fetch(item: Item, part: str, on_bytes: Callable[[int], None], stop) -> None:
    """Tek bağlantı: `part` dosyasının kaldığı yerden sonuna kadar indirir."""
    have = _size(part)
    if have > item.size:
        os.remove(part)
        have = 0
    if have == item.size:
        return
    headers = {"User-Agent": "MehburAI-Setup"}
    if have:
        headers["Range"] = f"bytes={have}-"
    with urllib.request.urlopen(urllib.request.Request(item.url, headers=headers), timeout=30) as r:
        resumed = bool(have) and r.status == 206      # sunucu devam ettirmiyorsa baştan yaz
        have = have if resumed else 0
        with open(part, "ab" if resumed else "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
                have += len(chunk)
                on_bytes(have)
                if stop is not None and stop.is_set():
                    raise Stopped()


def _download(item: Item, folder: str, on_status, on_bytes, stop) -> str:
    """Dosyayı indirir, parmak izini doğrular ve doğrulanmış dosyanın yolunu döndürür."""
    final = os.path.join(folder, item.name)
    part = final + ".part"
    failures = 0
    while _size(part) != item.size:
        before = _size(part)
        error: Exception = IOError("bağlantı yarıda kesildi")
        try:
            _fetch(item, part, on_bytes, stop)
        except (OSError, urllib.error.URLError) as e:
            error = e
        if _size(part) == item.size:
            break
        failures = 0 if _size(part) > before else failures + 1
        if failures >= RETRIES:
            raise IOError(f"Gemma indirilemedi ({error})")
        on_status("İnternet koptu, kaldığı yerden devam edilecek…")
        if stop is not None:
            if stop.wait(RETRY_WAIT):
                raise Stopped()
        else:
            import time
            time.sleep(RETRY_WAIT)
    on_status("Gemma dosyası kontrol ediliyor…")
    if _sha256(part) != item.sha256:
        os.remove(part)
        raise IOError("İnen Gemma dosyası bozuk çıktı; tekrar indirilmesi gerekiyor")
    os.replace(part, final)
    return final


def _unpack_engine(zip_path: str, folder: str) -> None:
    target = os.path.abspath(os.path.join(folder, "engine"))
    os.makedirs(target, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        for m in zf.infolist():
            if os.path.abspath(os.path.join(target, m.filename)).startswith(target + os.sep):   # zip-slip koruması
                zf.extract(m, target)
    with open(_engine_mark(folder), "w", encoding="utf-8") as f:
        f.write(ENGINE.sha256)
    os.remove(zip_path)


def install(folder: str, model: str, on_status: Callable[[str], None],
            on_progress: Callable[[int, int], None], stop=None) -> None:
    """Eksik Gemma dosyalarını indirir. on_progress(inen_bayt, toplam_bayt).
    Hata: IOError (kullanıcıya gösterilebilir metin) · durdurma: Stopped."""
    todo = missing_items(folder, model)
    if not todo:
        return
    os.makedirs(folder, exist_ok=True)
    total = sum(i.size for i in todo)
    parts = {i.name: _size(os.path.join(folder, i.name + ".part")) for i in todo}
    left = remaining_bytes(folder, model)
    if _free_bytes(folder) < left + SPARE_BYTES:
        raise IOError(f"Diskte yeterli yer yok: Gemma için {(left + SPARE_BYTES) / 2 ** 30:.1f} GB boş yer gerekiyor")
    peak = 0

    def report(name: str, have: int) -> None:
        nonlocal peak
        parts[name] = have
        peak = max(peak, sum(parts.values()))
        on_progress(min(peak, total), total)

    for item in todo:
        on_status("Gemma indiriliyor…")
        path = _download(item, folder, on_status, lambda have, n=item.name: report(n, have), stop)
        if item is ENGINE:
            _unpack_engine(path, folder)
        report(item.name, item.size)
