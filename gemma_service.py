# -*- coding: utf-8 -*-
"""
MehburAI - Gemma servisi (bilgisayarın içinde çalışan yapay zeka)
==================================================================
`GemmaServer` : llama.cpp motorunu gerektiğinde açar, boş kalınca kapatır.
`GemmaService`: MehburAI'nin sorularını motora sorar (sohbet, resim anlama, çeviri…).

Sorular bilgisayardan dışarı çıkmaz: motor yalnızca 127.0.0.1'i dinler ve her açılışta
yeni üretilen rastgele bir parola ister (başka programlar kullanamasın).
"""

import atexit
import base64
import ctypes
import io
import os
import re
import secrets
import socket
import subprocess
import threading
import time
from typing import List, Optional

import requests

import gemma_files
from config import DATA_DIR, GemmaConfig, get_response_language_name

GEMMA_DIR = os.path.join(DATA_DIR, "gemma")
NO_WINDOW = 0x08000000


def _kill_with_parent(proc: subprocess.Popen):
    """MehburAI aniden kapansa bile (çökme, kurucunun kapatması) motor açık kalmasın diye
    Windows'un 'job' özelliğini kullanır. Dönen tanıtıcı, süreç yaşadıkça saklanmalıdır."""
    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", ctypes.c_uint32),
                    ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", ctypes.c_uint32),
                    ("f", ctypes.c_size_t), ("g", ctypes.c_uint32), ("h", ctypes.c_uint32)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("m", ctypes.c_size_t * 4)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = ctypes.c_void_p
    job = k32.CreateJobObjectW(None, None)
    info = Extended()
    info.basic.LimitFlags = 0x2000                    # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    k32.SetInformationJobObject(ctypes.c_void_p(job), 9, ctypes.byref(info), ctypes.sizeof(info))
    k32.AssignProcessToJobObject(ctypes.c_void_p(job), ctypes.c_void_p(int(proc._handle)))
    return job


def _listener_pids(port: int) -> set:
    """127.0.0.1:port kapısını dinleyen programların süreç numaraları (öğrenilemezse boş küme)."""
    get_table = ctypes.windll.iphlpapi.GetExtendedTcpTable
    size = ctypes.c_ulong(0)
    buf = None
    for _ in range(5):                                  # tablo iki çağrı arasında büyüyebilir
        code = get_table(buf, ctypes.byref(size), False, 2, 3, 0)     # AF_INET, TCP_TABLE_OWNER_PID_LISTENER
        if code == 0 and buf is not None:
            break
        buf = ctypes.create_string_buffer(size.value)
    else:
        return set()
    pids = set()
    for i in range(int.from_bytes(buf.raw[:4], "little")):
        row = buf.raw[4 + i * 24: 28 + i * 24]          # durum, adres, kapı, uzak adres, uzak kapı, süreç no
        if row[4:8] == b"\x7f\x00\x00\x01" and int.from_bytes(row[8:10], "big") == port:
            pids.add(int.from_bytes(row[20:24], "little"))
    return pids


def _local_request(method: str, url: str, **kwargs) -> requests.Response:
    """Bilgisayarda proxy (aracı sunucu) ayarlı olsa bile doğrudan motora bağlanır; yoksa
    sorular ve fotoğraflar proxy'ye giderdi."""
    with requests.Session() as session:
        session.trust_env = False
        return session.request(method, url, allow_redirects=False, **kwargs)


class GemmaServer:
    """llama-server sürecinin sahibi. İstekler sırayla işlenir (aynı anda tek cevap)."""

    START_TIMEOUT = 180.0

    def __init__(self, folder: str = GEMMA_DIR, command: Optional[List[str]] = None):
        self.folder, self._command = folder, command       # command: testlerdeki sahte motor
        self.idle_seconds = GemmaConfig.IDLE_SECONDS
        self._lock = threading.RLock()
        self._proc: Optional[subprocess.Popen] = None
        self._job = None
        self._timer: Optional[threading.Timer] = None
        self._last_use = 0.0
        self._cpu_only = False
        self._closed = False
        self._port, self._key = 0, ""
        atexit.register(self.stop)

    @property
    def ready(self) -> bool:
        return bool(self._command) or gemma_files.installed_model(self.folder) is not None

    @property
    def running(self) -> bool:
        proc = self._proc
        return proc is not None and proc.poll() is None

    def _build_command(self) -> List[str]:
        if self._command:
            return list(self._command)
        model, eyes = gemma_files.MODELS[gemma_files.installed_model(self.folder)]
        return [gemma_files.engine_exe(self.folder), "-m", os.path.join(self.folder, model.name),
                "--mmproj", os.path.join(self.folder, eyes.name)]

    def _launch(self) -> bool:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self._port = s.getsockname()[1]
        self._key = secrets.token_hex(16)
        cmd = self._build_command() + [
            "--host", "127.0.0.1", "--port", str(self._port), "--api-key", self._key,
            "-c", str(GemmaConfig.CONTEXT_TOKENS), "-np", "1", "--no-webui"]
        if self._cpu_only:
            cmd += ["--device", "none"]
        proc = self._proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        try:
            self._job = _kill_with_parent(self._proc)
        except Exception:
            self._job = None                            # olmazsa da atexit/stop kapatır
        end = time.monotonic() + self.START_TIMEOUT
        while time.monotonic() < end and self.running:
            try:
                # Kapıyı gerçekten bizim açtığımız motor mu dinliyor? (başka program araya girmesin)
                if (_listener_pids(self._port) == {proc.pid}
                        and _local_request("GET", f"http://127.0.0.1:{self._port}/health",
                                           timeout=2).status_code == 200):
                    return True
            except requests.RequestException:
                pass
            time.sleep(0.2)
        self._terminate()
        return False

    def start(self) -> bool:
        with self._lock:
            if self.running:
                return True
            self._terminate()
            if self._closed or not self.ready:
                return False
            if self._launch():
                return True
            if not self._cpu_only and not self._closed: # ekran kartı sürücüsü sorunlu olabilir
                self._cpu_only = True
                return self._launch()
            return False

    def _terminate(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()
        job, self._job = self._job, None
        if job:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(job))

    def stop(self) -> None:
        """Uygulama kapanırken: motoru hemen kapatır (cevap yazıyor olsa bile), bir daha açmaz."""
        self._closed = True
        timer = self._timer
        if timer is not None:
            timer.cancel()
        self._terminate()

    def _arm_idle_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._timer = threading.Timer(self.idle_seconds, self._stop_if_idle)
        self._timer.daemon = True
        self._timer.start()

    def _stop_if_idle(self) -> None:
        with self._lock:
            if time.monotonic() - self._last_use >= self.idle_seconds * 0.9:
                self._terminate()

    def chat(self, body: dict) -> requests.Response:
        """Motoru gerekirse açıp isteği gönderir; açılamazsa RequestException."""
        with self._lock:
            if not self.start():
                raise requests.ConnectionError("Gemma motoru açılamadı")
            try:
                return _local_request("POST", f"http://127.0.0.1:{self._port}/v1/chat/completions", json=body,
                                      headers={"Authorization": f"Bearer {self._key}"},
                                      timeout=(10, GemmaConfig.READ_TIMEOUT))
            finally:
                self._last_use = time.monotonic()
                self._arm_idle_timer()


def plain_text(text: str) -> str:
    """Sohbet balonu düz yazı gösterir: **kalın**, # başlık, $formül$ işaretlerini temizler.
    Kod bloklarının içine dokunmaz."""
    pieces = text.split("```")
    for i in range(0, len(pieces), 2):
        t = pieces[i]
        t = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", t)
        t = re.sub(r"(?m)^(\s*)[*-]\s+", r"\1• ", t)
        t = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"\1", t)
        t = re.sub(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])", r"\1", t)
        t = re.sub(r"(?<![\w$])\$\$?(?=\S)([^$\n]+?)(?<=\S)\$\$?(?!\w)", r"\1", t)
        t = t.replace(r"\times", "×").replace(r"\div", "÷").replace(r"\cdot", "·")
        pieces[i] = re.sub(r"`([^`\n]+)`", r"\1", t)
    for i in range(1, len(pieces), 2):
        pieces[i] = re.sub(r"^[\w+#-]*\n", "", pieces[i])      # ```python satırı
    return "".join(pieces).strip()


class GemmaService:
    """MehburAI'nin yapay zekası. Gemma hazır değilse ya da cevap veremezse None döner."""

    def __init__(self, server: Optional[GemmaServer] = None):
        self.server = server or GemmaServer()

    @property
    def ready(self) -> bool:
        return self.server.ready

    def stop(self) -> None:
        self.server.stop()

    def _chat(self, messages: list, *, think: bool = False, max_tokens: int = GemmaConfig.MAX_TOKENS,
              temperature: float = GemmaConfig.TEMPERATURE, as_json: bool = False) -> Optional[str]:
        if not self.ready:
            return None
        body = {"messages": messages, "temperature": temperature,
                "max_tokens": max_tokens + (GemmaConfig.THINK_TOKENS if think else 0),
                "chat_template_kwargs": {"enable_thinking": think}}
        if as_json:
            body["response_format"] = {"type": "json_object"}
        try:
            resp = self.server.chat(body)
            for _ in range(5):                          # çok uzun yazı sığmazsa kısaltarak dene
                if resp.status_code != 400 or "exceed" not in resp.text:
                    break
                last = messages[-1]
                if not isinstance(last["content"], str):
                    break
                keep = len(last["content"]) // 2
                messages = messages[:-1] + [{**last, "content": last["content"][:keep // 2 + keep // 4]
                                             + "\n[…]\n" + last["content"][-(keep // 4):]}]
                body["messages"] = messages
                resp = self.server.chat(body)
            if resp.status_code != 200:
                print(f"[Gemma] HTTP {resp.status_code}")
                return None
            text = (resp.json()["choices"][0]["message"].get("content") or "").strip()
        except (requests.RequestException, ValueError, KeyError, IndexError) as e:
            print(f"[Gemma] Yanıt hatası: {type(e).__name__}")
            return None
        if not text and think:                          # düşünürken yer bitti → düşünmeden sor
            return self._chat(messages, max_tokens=max_tokens, temperature=temperature, as_json=as_json)
        return text or None

    def ask(self, prompt: str, max_tokens: int = 512, temperature: float = 0.0,
            as_json: bool = False) -> Optional[str]:
        """Uygulamanın kendi iç soruları (süzgeç, çeviri…): kişilik eklenmez, cevap ham döner."""
        return self._chat([{"role": "user", "content": prompt}], max_tokens=max_tokens,
                          temperature=temperature, as_json=as_json)

    def generate_response(self, question: str, context: Optional[str] = None,
                          think: bool = False) -> Optional[str]:
        """Sohbet cevabı. `context`: Wikipedia/Reddit/dosya metni. `think`: cevaptan önce düşün (Pro)."""
        text = question
        if context:
            text = (
                "Aşağıdaki kaynak bilgisini dikkate alarak soruyu yanıtla.\n"
                f"KAYNAK BİLGİSİ: {context}\n\n"
                f"SORU: {question}\n\n"
                f"Kapsamlı ve anlaşılır biçimde, {get_response_language_name()} dilinde açıkla (kaynak başka "
                "dildeyse çevir). Kaynakta olmayan ayrıntıyı uydurma."
            )
        answer = self._chat([{"role": "system", "content": GemmaConfig.get_system_prompt(think)},
                             {"role": "user", "content": text}], think=think)
        return plain_text(answer) if answer else None

    def describe_image(self, prompt: str, image_path: str) -> Optional[str]:
        """Resme bakıp soruyu cevaplar. Resim bilgisayardan dışarı çıkmaz."""
        try:
            from PIL import Image, ImageOps
            with Image.open(image_path) as img:
                img = ImageOps.exif_transpose(img).convert("RGB")
                img.thumbnail((1024, 1024))
                buf = io.BytesIO()
                img.save(buf, "JPEG", quality=90)
        except Exception:
            return None
        url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        answer = self._chat([
            {"role": "system", "content": GemmaConfig.get_system_prompt()},
            {"role": "user", "content": [{"type": "text", "text": prompt},
                                         {"type": "image_url", "image_url": {"url": url}}]}])
        return plain_text(answer) if answer else None

    def english_image_prompt(self, request: str) -> str:
        """Türkçe çizim isteğini kısa bir İngilizce görsel istemine çevirir (olmazsa isteğin kendisi)."""
        out = self.ask(
            "Aşağıdaki görsel isteğini, bir yapay zeka görsel üreticisi için tek cümlelik, ayrıntılı bir "
            "İNGİLİZCE istemine çevir. Yalnızca istemi yaz, başka hiçbir şey yazma.\n"
            f"İstek: {request}", max_tokens=150, temperature=0.4)
        out = (out or "").strip().strip('"')
        return out[:400] if len(out) >= 12 else request
