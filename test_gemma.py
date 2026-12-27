# -*- coding: utf-8 -*-
"""
Gemma testleri: dosya indirme (gemma_files) + yerel yapay zeka servisi (gemma_service).

    python test_gemma.py        # tek başına, birkaç saniye; gerçek modele ve internete dokunmaz

`test_suite.py` de bu testleri çalıştırır (TEST 38 ve 39).
"""

import hashlib
import http.server
import io
import json
import os
import sys
import tempfile
import threading
import time
import zipfile

if sys.stdout.encoding.lower() != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# Gerçek llama-server.exe yerine çalışan küçük sahte sunucu: gelen isteği aynen geri anlatır
FAKE_SERVER = r'''
import http.server, json, sys
args = sys.argv[1:]
port, key = int(args[args.index("--port") + 1]), args[args.index("--api-key") + 1]
if "--bozuk-ekran-karti" in args and "none" not in args:
    sys.exit(1)
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.send(200, {"status": "ok"})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers.get("Authorization") != "Bearer " + key:
            return self.send(401, {})
        if len(json.dumps(body)) > 30000 and "image_url" not in json.dumps(body):
            return self.send(400, {"error": {"type": "exceed_context_size_error", "message": "exceeds"}})
        think = body["chat_template_kwargs"]["enable_thinking"]
        if "DUSUNUP KAL" in json.dumps(body) and think:
            return self.send(200, {"choices": [{"message": {"content": ""}, "finish_reason": "length"}]})
        self.send(200, {"choices": [{"message": {"content": json.dumps(body)}, "finish_reason": "stop"}]})
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
'''


class _FileServer:
    """Yarıda kesilebilen, kaldığı yerden devamı (Range) destekleyen sahte indirme sunucusu."""

    def __init__(self, files):
        self.files, self.ranges, self.cut_once = files, [], set()
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                name = self.path.strip("/")
                data = outer.files[name]
                rng = self.headers.get("Range")
                outer.ranges.append((name, rng))
                start = int(rng.split("=")[1].rstrip("-")) if rng else 0
                self.send_response(206 if rng else 200)
                self.send_header("Content-Length", str(len(data) - start))
                self.end_headers()
                part = data[start:]
                if name in outer.cut_once:               # bağlantı yarıda kopuyor
                    outer.cut_once.discard(name)
                    part = part[: len(part) // 2]
                self.wfile.write(part)
                self.close_connection = True

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def _fake_items(gf, server_files):
    """Gerçek dosya listesinin küçük kopyası (adlar aynı mantıkta, içerik birkaç KB)."""
    def item(name):
        data = server_files.files[name]
        return gf.Item(name, server_files.url + name, len(data), hashlib.sha256(data).hexdigest())
    return item("motor.zip"), {"e4b": (item("buyuk.gguf"), item("buyuk-goz.gguf")),
                               "e2b": (item("kucuk.gguf"), item("kucuk-goz.gguf"))}


def test_files():
    import gemma_files as gf

    # Bilgisayara göre model seçimi: güçlü ekran kartı ya da bol RAM → büyük model
    assert gf.choose_model(ram_gb=8, vram_gb=8) == "e4b"
    assert gf.choose_model(ram_gb=15.8, vram_gb=0) == "e4b"
    assert gf.choose_model(ram_gb=8, vram_gb=2) == "e2b"
    ram, vram = gf.detect_hardware()
    assert ram > 1 and vram >= 0
    for it in (gf.ENGINE, *gf.MODELS["e4b"], *gf.MODELS["e2b"]):
        assert it.url.startswith("https://") and len(it.sha256) == 64 and it.size > 10**7
    print("  • Bilgisayarın gücüne göre büyük ya da küçük Gemma seçiliyor ✓")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("llama-server.exe", "motor")
        z.writestr("../kacak.txt", "zip-slip")
    srv = _FileServer({"motor.zip": buf.getvalue(), "buyuk.gguf": os.urandom(300_000),
                       "buyuk-goz.gguf": os.urandom(50_000), "kucuk.gguf": b"k" * 9000, "kucuk-goz.gguf": b"g" * 900})
    old = gf.ENGINE, gf.MODELS, gf.RETRY_WAIT
    root = tempfile.mkdtemp()
    folder = os.path.join(root, "gemma")
    try:
        gf.ENGINE, gf.MODELS = _fake_items(gf, srv)
        gf.RETRY_WAIT = 0.05
        assert gf.installed_model(folder) is None

        # İnternet yarıda kopuyor → kaldığı yerden devam ediyor, baştan başlamıyor
        srv.cut_once = {"buyuk.gguf"}
        seen = []
        gf.install(folder, "e4b", lambda t: None, lambda done, total: seen.append((done, total)))
        ranges = [r for n, r in srv.ranges if n == "buyuk.gguf"]
        assert len(ranges) == 2 and ranges[0] is None and ranges[1] == "bytes=150000-", ranges
        assert gf.installed_model(folder) == "e4b"
        assert open(os.path.join(folder, "buyuk.gguf"), "rb").read() == srv.files["buyuk.gguf"]
        total = sum(i.size for i in (gf.ENGINE, *gf.MODELS["e4b"]))
        assert seen[-1] == (total, total) and all(a[0] <= b[0] for a, b in zip(seen, seen[1:]))
        assert os.path.isfile(gf.engine_exe(folder)) and not os.path.exists(os.path.join(root, "kacak.txt"))
        print("  • İnternet kopunca indirme kaldığı yerden devam ediyor ✓")

        # Her şey yerindeyse hiç indirmiyor
        srv.ranges.clear()
        gf.install(folder, "e4b", lambda t: None, lambda d, t: None)
        assert srv.ranges == []
        print("  • Dosyalar yerindeyse yeniden indirilmiyor ✓")

        # Bozuk içerik (parmak izi tutmuyor) asla kullanılmıyor
        good = srv.files["kucuk.gguf"]
        srv.files["kucuk.gguf"] = b"X" * len(good)
        folder2 = os.path.join(root, "bozuk")
        try:
            gf.install(folder2, "e2b", lambda t: None, lambda d, t: None)
            raise SystemExit("bozuk dosya kabul edildi")
        except IOError as e:
            assert "bozuk" in str(e)
        assert gf.installed_model(folder2) is None and not os.path.exists(os.path.join(folder2, "kucuk.gguf"))
        srv.files["kucuk.gguf"] = good
        gf.install(folder2, "e2b", lambda t: None, lambda d, t: None)
        assert gf.installed_model(folder2) == "e2b"
        print("  • Bozuk inen dosya kullanılmıyor ✓")

        # Disk doluysa indirmeye hiç başlamadan söylüyor
        free = gf._free_bytes
        try:
            gf._free_bytes = lambda path: 1000
            gf.install(os.path.join(root, "dolu"), "e4b", lambda t: None, lambda d, t: None)
            raise SystemExit("dolu diske indirmeye başladı")
        except IOError as e:
            assert "yer" in str(e)
        finally:
            gf._free_bytes = free
        # Durdur denince yarım dosya saklanıyor
        stop = threading.Event()
        stop.set()
        try:
            gf.install(os.path.join(root, "dur"), "e4b", lambda t: None, lambda d, t: None, stop)
            raise SystemExit("durmadı")
        except gf.Stopped:
            pass
        print("  • Disk doluysa ve durdurulunca düzgün davranıyor ✓")
    finally:
        gf.ENGINE, gf.MODELS, gf.RETRY_WAIT = old
        srv.close()


def test_service():
    import gemma_service as gs

    root = tempfile.mkdtemp()
    fake = os.path.join(root, "sahte.py")
    with open(fake, "w", encoding="utf-8") as f:
        f.write(FAKE_SERVER)

    # Dosyalar yoksa: çökmez, "hazır değilim" der, None döner
    empty = gs.GemmaService(gs.GemmaServer(os.path.join(root, "bos")))
    assert empty.ready is False and empty.generate_response("soru") is None and empty.ask("x") is None

    server = gs.GemmaServer(root, command=[sys.executable, fake])
    g = gs.GemmaService(server)
    try:
        assert g.ready and not server.running            # soru gelmeden ekran kartı meşgul edilmiyor
        body = json.loads(g.generate_response("Fotosentez nedir?"))
        assert server.running
        assert body["chat_template_kwargs"] == {"enable_thinking": False}
        assert body["messages"][0]["role"] == "system" and "Senin adın MehburAI" in body["messages"][0]["content"]
        assert "Doğrudan cevaba başla" in body["messages"][0]["content"]
        assert body["messages"][-1]["content"] == "Fotosentez nedir?"
        # Düşünürken "doğrudan başla" denmiyor: bu cümle Gemma'nın düşünmesini kapatıyordu
        body = json.loads(g.generate_response("Zor soru", context="Kaynak yazı", think=True))
        assert body["chat_template_kwargs"] == {"enable_thinking": True}
        assert "Doğrudan cevaba başla" not in body["messages"][0]["content"]
        assert "Kaynak yazı" in body["messages"][-1]["content"]
        print("  • Gemma ilk soruda açılıyor; Pro düşünerek, diğerleri hemen cevaplıyor ✓")

        # Düşünmekten cevaba yer kalmadıysa düşünmeden bir daha soruyor
        body = json.loads(g.generate_response("DUSUNUP KAL", think=True))
        assert body["chat_template_kwargs"] == {"enable_thinking": False}
        # Çok uzun dosya hafızaya sığmazsa kısaltıp yeniden deniyor
        body = json.loads(g.generate_response("özetle", context="a" * 90_000))
        assert 5_000 < len(body["messages"][-1]["content"]) < 30_000
        print("  • Uzun dosya ve yarım kalan düşünme düzgün toparlanıyor ✓")

        from PIL import Image
        pic = os.path.join(root, "foto.webp")
        Image.new("RGB", (3000, 1500), "red").save(pic)
        body = json.loads(g.describe_image("Bu ne?", pic))
        url = body["messages"][-1]["content"][1]["image_url"]["url"]
        assert url.startswith("data:image/jpeg;base64,")
        import base64
        w, h = Image.open(io.BytesIO(base64.b64decode(url.split(",")[1]))).size
        assert max(w, h) <= 1024 and w == 2 * h
        assert g.describe_image("Bu ne?", os.path.join(root, "yok.png")) is None
        print("  • Fotoğraf küçültülüp Gemma'ya gösteriliyor ✓")

        # Boş kalınca kendini kapatıp ekran kartını oyuna bırakıyor, yeni soruda yine açılıyor
        proc = server._proc
        server.idle_seconds = 0.3
        g.ask("son soru")
        end = time.time() + 8
        while server.running and time.time() < end:
            time.sleep(0.05)
        assert not server.running and proc.poll() is not None
        server.idle_seconds = 600
        assert g.ask("yeniden") and server.running
        print("  • 10 dakika boş kalınca kapanıyor, yeni soruda geri açılıyor ✓")

        proc = server._proc
        proc.kill()                                       # motor çökerse sonraki soru yeniden başlatır
        proc.wait(5)
        assert g.ask("çöktükten sonra")
        proc = server._proc
        server.stop()
        assert proc.poll() is not None and not server.running
    finally:
        server.stop()

    # Ekran kartıyla açılamazsa işlemciyle açılıyor
    server = gs.GemmaServer(root, command=[sys.executable, fake, "--bozuk-ekran-karti"])
    try:
        assert gs.GemmaService(server).ask("merhaba")
    finally:
        server.stop()
    print("  • Çökerse yeniden açılıyor; ekran kartı olmazsa işlemciyle çalışıyor ✓")

    # Bilgisayarda proxy (aracı sunucu) ayarlı olsa bile sorular ona gitmiyor, doğrudan motora gidiyor
    proxy = _FileServer({})
    names = ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "NO_PROXY", "no_proxy")
    saved = {n: os.environ.pop(n) for n in names if n in os.environ}
    os.environ["HTTP_PROXY"] = proxy.url
    server = gs.GemmaServer(root, command=[sys.executable, fake])
    server.START_TIMEOUT = 5
    try:
        assert gs.GemmaService(server).ask("gizli soru"), "proxy ayarlıyken Gemma'ya ulaşılamadı"
        assert proxy.ranges == [], "istek proxy'ye gitti"
    finally:
        server.stop()
        os.environ.pop("HTTP_PROXY", None)
        os.environ.update(saved)
        proxy.close()
    # Kapıyı (port) bizim açtığımız motor değil de başka bir program dinliyorsa soru ona gönderilmiyor
    stranger = os.path.join(root, "yabanci.py")
    with open(stranger, "w", encoding="utf-8") as f:
        f.write("import subprocess, sys\n"
                f"subprocess.run([sys.executable, {fake!r}] + sys.argv[1:])\n")
    server = gs.GemmaServer(root, command=[sys.executable, stranger])
    server.START_TIMEOUT, server._cpu_only = 3, True
    try:
        assert gs.GemmaService(server).ask("gizli soru") is None, "soru yabancı programa gitti"
    finally:
        server.stop()
    print("  • Sorular yalnızca bizim motorumuza gidiyor (proxy'ye ya da başka programa değil) ✓")

    # Balonlar biçimlendirme işaretlerini göstermiyor: düz yazıya çevriliyor, matematik bozulmuyor
    t = gs.plain_text("## Başlık\n**Kalın** ve *eğik*\n* madde\n- madde 2\n$K = 8$ ve 3 * 4 * 5\n`kod` 2$ ve 5$")
    assert t == "Başlık\nKalın ve eğik\n• madde\n• madde 2\nK = 8 ve 3 * 4 * 5\nkod 2$ ve 5$", t
    print("  • Yıldız/diyez gibi işaretler temizleniyor ✓")


if __name__ == "__main__":
    test_files()
    test_service()
    print("\n✅ Gemma testleri başarılı.")
