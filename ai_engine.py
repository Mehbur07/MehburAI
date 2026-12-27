# -*- coding: utf-8 -*-
"""
MehburAI - Yapay Zeka Karar ve Üretim Motoru (AI Engine)
==========================================================
MehburAI'nin ana zeka modülü. Ağ durumuna göre dinamik olarak:
  1. Selamlaşma Filtresi: Basit selam ve sohbetleri anında yanıtlar.
  2. Çevrimiçi Mod (Online):
     - Wikipedia / Güvenilir kaynaklardan gerçek bilgi özeti çeker.
     - Bilgisayarın içinde çalışan Gemma ile akıcı yanıt üretir (gemma_service.py).
     - Üretilen her yanıtı otomatik olarak `memory_engine` hafızasına kaydeder.
  3. Çevrimdışı Mod (Offline):
     - Hafızadaki öğrenilmiş bilgileri semantik benzerlikle arar.
     - Eşleşme varsa hafızadaki yanıtı sunar.
     - Eşleşme yoksa Gemma kendi bilgisiyle yanıtlar (kaynak kontrol edilemediğini söyleyerek).
"""

import ast
import difflib
import json
import os
import re
import threading
import time
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

import requests

import i18n
import gemma_files
from config import (
    DATA_DIR,
    FOREIGN_GREETINGS,
    GREETING_PATTERNS,
    PROFANITY_RESPONSE,
    SUPPORTED_LANGUAGES,
    get_ai_model,
    get_profanity_config,
    get_response_language,
    model_display_name,
    get_response_language_name,
    localized_greeting,
)
from gemma_service import GemmaService
from memory_engine import MemoryEngine, clean_text, tokenize_and_stem, turkish_lower
from network_manager import NetworkMonitor
from reminders import get_reminder_service
from system_tools import SystemTools


NO_GEMMA_NOTE = "🧠 Gemma'nın dosyaları henüz inmedi, şimdilik kaynaktaki metni gösteriyorum (Ayarlar'dan indirebilirsin)."
GEMMA_NEEDED = "🧠 Bunun için Gemma gerekiyor ama dosyaları henüz inmedi. Ayarlar'dan indirebilirsin."
GEMMA_READY = "🧠 Gemma hazır: bu bilgisayarın içinde çalışıyor, API anahtarı istemiyor."
GEMMA_FAILED = "⚠️ Gemma şu an cevap veremedi. Tekrar dener misin?"
OFFLINE_NOTE = "📡 İnternet yok: bu cevap Gemma'nın kendi bilgisinden geldi, kaynaklardan kontrol edilemedi."
NO_PHOTO_EDIT = ("🖌️ Fotoğraf düzenleme artık yok: Gemma resimlere bakabiliyor ama onları değiştiremiyor. "
                 "İstersen ➕ ile bir fotoğraf ekleyip onun hakkında soru sorabilirsin.")

# ─────────────────────────────────────────────
# Güvenilir Bilgi Kaynakları (Wikipedia / Web)
# ─────────────────────────────────────────────

class TrustedSourceFetcher:
    """
    Güvenilir bilgi kaynağı: Wikipedia (önce Türkçe; ürünlerde gerekirse İngilizce).
    Maddenin yalnızca ilk cümlesini değil, önemli bölümlerini derleyip uzunsa sonuna
    "daha fazlasını okumak için" bağlantısı ekler. (Reddit gibi denetimsiz kaynaklar
    kaldırıldı — yanıltıcı/troll içerik olabiliyordu.)
    """

    USER_AGENT = "MehburAI/1.0 (Desktop AI Assistant; Contact: local)"

    # Yanıta alınmayacak bölümler
    _SKIP_SECTIONS = {
        "kaynakça", "kaynaklar", "dış bağlantılar", "ayrıca bakınız", "notlar", "dipnotlar",
        "notlar ve kaynaklar", "konuyla ilgili yayınlar", "galeri", "dış kaynaklar",
        "references", "external links", "see also", "notes", "further reading",
        "bibliography", "sources", "footnotes", "citations", "gallery", "explanatory notes",
    }
    # Ürün maddelerinde "özellikler" ve "değerlendirme/eleştiri" bölümlerini bulan anahtarlar
    _SPEC_KEYS = ("specification", "özellik", "donanım", "teknik", "hardware", "features",
                  "design", "tasarım", "software", "yazılım", "performance", "performans",
                  "camera", "kamera", "display", "ekran", "models", "modeller", "varyant")
    _REVIEW_KEYS = ("reception", "review", "critical", "eleştiri", "değerlendirme", "resepsiyon",
                    "karşılama", "tepki", "incelemeler", "sales", "satış", "criticism", "reaction")

    GENERAL_BUDGET = 3200      # genel konu yanıtı için hedef karakter sayısı
    LEAD_MAX = 1600            # giriş (lead) bölümünden en çok alınacak karakter
    SECTION_MAX = 480          # her bölümden alınacak karakter (cümle sınırında kesilir)

    # ── 🛒 Ürün algılama ──
    _PRODUCT_RE = re.compile(
        r"\b(iphone|ipad|macbook|airpods|apple watch|galaxy|samsung|xiaomi|redmi|poco|huawei|oppo|"
        r"realme|oneplus|pixel|playstation|ps[45]|xbox|nintendo|switch|steam deck|meta quest|"
        r"laptop|dizüstü|notebook|telefon|akıllı telefon|akıllı saat|kulaklık|hoparlör|televizyon|"
        r"tablet|monitör|klavye|ekran kartı|rtx|gtx|radeon|ryzen|core i[3579]|işlemci|anakart|"
        r"robot süpürge|drone|gopro|kindle|raspberry pi|tesla|model [3sxy]|dyson|airfryer)\b",
        re.IGNORECASE,
    )
    _REVIEW_WORDS = ("inceleme", "alınır mı", "alinir mi", "değer mi", "yorumları", "yorumlari",
                     "özellikleri", "ozellikleri", "kullanıcı yorum", "kullanici yorum")

    @classmethod
    def is_product_query(cls, text: str) -> bool:
        """Soru/konu bir ürünle (telefon, konsol, işlemci, araç…) ilgiliyse True."""
        low = turkish_lower(text or "")
        if cls._PRODUCT_RE.search(low):
            return True
        # "…14 pro incelemesi" gibi: inceleme/özellik sözcüğü + model numarası
        return any(w in low for w in cls._REVIEW_WORDS) and bool(re.search(r"\d", low))

    # ── Wikipedia madde işleme ──

    @staticmethod
    def _split_sections(text: str):
        """Düz metin maddeyi (lead, [(başlık, gövde), ...]) olarak böler."""
        lead: List[str] = []
        sections: List[List[Any]] = []
        for line in (text or "").splitlines():
            m = re.match(r"^(={2,6})\s*(.+?)\s*\1\s*$", line)
            if m:
                if len(m.group(1)) == 2:
                    sections.append([m.group(2).strip(), []])
                elif sections:
                    sections[-1][1].append("")      # alt başlık: gövdeye devam
                continue
            (sections[-1][1] if sections else lead).append(line)
        body = [(h, "\n".join(b).strip()) for h, b in sections]
        return "\n".join(lead).strip(), [(h, t) for h, t in body if t]

    @staticmethod
    def _clip(text: str, limit: int) -> Tuple[str, bool]:
        """Metni ~limit karaktere, paragraf/cümle sınırında keser. (kesilen_metin, kesildi_mi)"""
        text = re.sub(r"\n{3,}", "\n\n", (text or "").strip())
        if len(text) <= limit:
            return text, False
        cut = text[:limit]
        # önce paragraf sonu, sonra cümle sonu
        para = cut.rfind("\n\n")
        if para > limit * 0.5:
            return cut[:para].strip(), True
        sent = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "), cut.rfind(".\n"))
        if sent > limit * 0.4:
            return cut[:sent + 1].strip(), True
        return cut.rstrip() + "…", True

    @classmethod
    def _fetch_article(cls, title: str, lang: str) -> Optional[Dict[str, Any]]:
        """Maddenin düz metnini + bağlantısını alır: {title, lang, url, lead, sections}."""
        headers = {"User-Agent": cls.USER_AGENT}
        try:
            r = requests.get(
                f"https://{lang}.wikipedia.org/w/api.php?action=query&prop=extracts&explaintext=1"
                f"&redirects=1&format=json&titles={urllib.parse.quote(title)}",
                headers=headers, timeout=6.0,
            )
            if r.status_code != 200:
                return None
            for page in ((r.json().get("query") or {}).get("pages") or {}).values():
                text = (page.get("extract") or "").strip()
                if not text:
                    continue
                real_title = page.get("title") or title
                lead, sections = cls._split_sections(text)
                return {
                    "title": real_title, "lang": lang, "lead": lead, "sections": sections,
                    "url": f"https://{lang}.wikipedia.org/wiki/"
                           + urllib.parse.quote(real_title.replace(" ", "_")),
                }
        except Exception:
            pass
        return None

    @classmethod
    def _compose_general(cls, art: Dict[str, Any]) -> Tuple[str, bool]:
        """Genel konu: giriş + önemli bölümlerin ilk paragrafları (~GENERAL_BUDGET karakter)."""
        parts: List[str] = []
        lead, truncated = cls._clip(art["lead"], cls.LEAD_MAX)
        if lead:
            parts.append(lead)
        used = len(lead)
        content = [(h, t) for h, t in art["sections"] if h.lower() not in cls._SKIP_SECTIONS]
        for i, (h, t) in enumerate(content):
            if used >= cls.GENERAL_BUDGET:
                truncated = True
                break
            first_par = t.split("\n\n")[0] if "\n\n" in t else t
            piece, cut = cls._clip(first_par, cls.SECTION_MAX)
            if cut or len(first_par) < len(t):
                truncated = True
            parts.append(f"▸ {h}\n{piece}")
            used += len(piece) + len(h)
        return "\n\n".join(parts), truncated

    @classmethod
    def _pick_sections(cls, art: Dict[str, Any], keys, maxn: int, limit: int) -> Tuple[List[str], bool]:
        out, truncated = [], False
        for h, t in art["sections"]:
            low = h.lower()
            if low in cls._SKIP_SECTIONS or not any(k in low for k in keys):
                continue
            if len(out) >= maxn:
                truncated = True
                break
            piece, cut = cls._clip(t, limit)
            truncated = truncated or cut
            out.append(f"▸ {h}\n{piece}")
        return out, truncated

    @classmethod
    def _compose_product(cls, spec_art: Dict[str, Any], review_art: Optional[Dict[str, Any]]) -> Tuple[str, bool]:
        """Ürün: giriş + özellik bölümleri (Wikipedia) + eleştirmen/basın değerlendirmesi (Wikipedia)."""
        parts: List[str] = []
        lead, truncated = cls._clip(spec_art["lead"], 1300)
        if lead:
            parts.append(lead)
        specs, t1 = cls._pick_sections(spec_art, cls._SPEC_KEYS, 3, 700)
        if specs:
            parts.append("📋 Özellikler\n" + "\n\n".join(specs))
        truncated = truncated or t1
        for art in ([review_art] if review_art else []) + ([spec_art] if spec_art is not review_art else []):
            revs, t2 = cls._pick_sections(art, cls._REVIEW_KEYS, 2, 900)
            if revs:
                tag = "" if art["lang"] == "tr" else " (İngilizce Wikipedia)"
                parts.append(f"💬 Eleştirmenlerin ve basının değerlendirmesi{tag}\n" + "\n\n".join(revs))
                truncated = truncated or t2
                break
        if not specs and len(parts) <= 1:
            more, t3 = cls._compose_general(spec_art)     # özel bölüm yoksa genel derleme
            return more, t3
        return "\n\n".join(parts), truncated

    @staticmethod
    def _search_term(query: str) -> str:
        words = clean_text(query).split()
        keywords = [w for w in words if w not in [
            "nedir", "nelerdir", "neresi", "neresidir", "kimdir", "hangisidir",
            "hangisi", "ne", "neler", "nerede", "nasıl", "neden", "hakkında",
            "bilgi", "ver", "söyle", "anlat", "lütfen", "bana", "acaba",
            "özellikleri", "ozellikleri", "inceleme", "incelemesi", "yorumları", "yorumlari",
            # yanıt dili başka bir dil seçilince sık gelen soru kalıpları
            "what", "is", "who", "was", "are", "tell", "me", "about", "the", "a", "an",
            "ist", "wer", "sind", "erzähl", "mir", "über", "der", "die", "das",
            "qu", "est", "ce", "que", "qui", "c", "le", "la", "les",
            "qué", "que", "es", "quién", "quien", "el", "los",
            "cos", "cosa", "è", "chi", "il", "lo",
            "что", "такое", "кто", "это",
        ]]
        return " ".join(keywords) if keywords else clean_text(query)

    @classmethod
    def _find_title(cls, term: str, lang: str) -> Optional[str]:
        try:
            r = requests.get(
                f"https://{lang}.wikipedia.org/w/api.php?action=opensearch"
                f"&search={urllib.parse.quote(term)}&limit=1&namespace=0&format=json",
                headers={"User-Agent": cls.USER_AGENT}, timeout=3.5,
            )
            if r.status_code == 200:
                data = r.json()
                if len(data) >= 2 and data[1]:
                    return data[1][0]
        except Exception:
            pass
        return None

    @classmethod
    def search_wikipedia(cls, query: str, lang: str = "tr", product: bool = False) -> Optional[Dict[str, Any]]:
        """
        Wikipedia'dan (varsayılan Türkçe) maddeyi bulur ve önemli bölümlerini derler.
        `product=True` ise özellikler + eleştirmen değerlendirmesi öne çıkarılır; Türkçe
        madde yoksa (veya değerlendirme bölümü yoksa) İngilizce Wikipedia'dan tamamlanır.
        Dönüş: {title, extract, source, url, truncated} ya da None.
        """
        term = cls._search_term(query)
        if not term:
            return None

        title = cls._find_title(term, lang)
        art = cls._fetch_article(title, lang) if title else None

        if product:
            en_art = None
            need_en = art is None or not any(
                any(k in h.lower() for k in cls._REVIEW_KEYS) for h, _ in art["sections"])
            if need_en and lang != "en":
                en_title = cls._find_title(term, "en")
                en_art = cls._fetch_article(en_title, "en") if en_title else None
            main = art or en_art
            if main:
                extract, truncated = cls._compose_product(main, en_art if (en_art and main is not en_art) else None)
                if extract:
                    return cls._result(main, extract, truncated)
            return None

        if art:
            extract, truncated = cls._compose_general(art)
            if extract:
                return cls._result(art, extract, truncated)
        # Madde metni alınamadıysa kısa özete (REST summary) düş
        if title:
            try:
                s = requests.get(
                    f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{urllib.parse.quote(title)}",
                    headers={"User-Agent": cls.USER_AGENT}, timeout=3.5)
                if s.status_code == 200:
                    d = s.json()
                    ext = (d.get("extract") or "").strip()
                    if ext:
                        url = ((d.get("content_urls") or {}).get("desktop") or {}).get("page") or (
                            f"https://{lang}.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")))
                        return {"title": title, "extract": ext, "source": f"Wikipedia ({title})",
                                "url": url, "truncated": True}
            except Exception:
                pass
        return None

    @staticmethod
    def _result(art: Dict[str, Any], extract: str, truncated: bool) -> Dict[str, Any]:
        src = f"Wikipedia ({art['title']})" if art["lang"] == "tr" else f"Wikipedia-{art['lang']} ({art['title']})"
        return {"title": art["title"], "extract": extract, "source": src,
                "url": art["url"], "truncated": truncated}

    @staticmethod
    def source_footer(wiki: Dict[str, Any]) -> str:
        """Yanıtın altına eklenen kaynak / 'daha fazlasını oku' satırı (düz metin)."""
        if wiki.get("truncated"):
            return i18n.t(f"📖 Daha fazlasını okumak için: {wiki['url']}")
        return i18n.t(f"📌 Kaynak: {wiki['source']} — {wiki['url']}")


# ─────────────────────────────────────────────
# 🕵️ Yalan Haber / Dezenformasyon Süzgeci
# ─────────────────────────────────────────────

class NewsCredibilityFilter:
    """
    Topluluk kaynakları (Reddit, Stack Overflow) denetimsizdir; bu yüzden kullanıcıya
    ulaşmadan önce her arama sonucu burada süzülür:
      1) Bilinen mizah/parodi/dezenformasyon sitelerini adres bazlı hızlıca eler.
      2) Kalan kaynakları Gemma'ya başlık + site üzerinden sorup yalan haber/komplo
         teorisi riski taşıyanları eler.
    """

    # Mizah/parodi (haber gibi görünüp aslında haber olmayan) ya da tekrarlayan
    # dezenformasyon kaynağı olarak yaygın şekilde belgelenmiş etki alanları.
    # Kapsamlı bir kara liste DEĞİLDİR — ikinci katman olarak Gemma'nın kendi
    # değerlendirmesiyle (aşağıda) desteklenir.
    _BLOCKLIST_DOMAINS = {
        "theonion.com", "babylonbee.com", "worldnewsdailyreport.com", "empirenews.net",
        "nationalreport.net", "clickhole.com", "huzlers.com", "newsbiscuit.com",
        "el-mundo-today.com", "zaytung.com", "waterfordwhispersnews.com",
        "dailymash.co.uk", "satirewire.com", "naturalnews.com", "beforeitsnews.com",
        "yournewswire.com", "newspunch.com", "infowars.com",
    }

    @staticmethod
    def domain_of(url: str) -> str:
        """URL'den etki alanını çıkarır ('www.' önekini atar)."""
        try:
            host = urllib.parse.urlparse(url).netloc.lower()
        except Exception:
            return ""
        return host[4:] if host.startswith("www.") else host

    @classmethod
    def _quick_screen(cls, sources: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Bilinen kara listeyle hızlı, ağ gerektirmeyen eleme."""
        trusted, blocked = [], []
        for src in sources:
            domain = cls.domain_of(src.get("uri", ""))
            (blocked if domain in cls._BLOCKLIST_DOMAINS else trusted).append(src)
        return trusted, blocked

    @classmethod
    def _verify_with_gemma(cls, gemma: GemmaService,
                            sources: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Kara listeyi geçen kaynakları Gemma'ya sınıflandırtır. Yanıt gelmezse ya da anlaşılamazsa
        kaynağı GÜVENİLİR sayar (aksi halde her aksaklıkta bütün arama sonuçları boşa gider).
        """
        if not sources or not gemma.ready:
            return sources, []
        listing = "\n".join(
            f"{i + 1}. Başlık: {s.get('title') or '(başlıksız)'} | Site: {cls.domain_of(s.get('uri', ''))}"
            for i, s in enumerate(sources)
        )
        prompt = (
            "Aşağıda numaralanmış web kaynakları var. Her biri için YALNIZCA şu ikisinden birini yaz: "
            "GÜVENİLİR (gerçek/saygın bir kaynaksa) ya da YALAN_HABER (yalan haber, dezenformasyon, "
            "komplo teorisi ya da mizah/parodi sitesiyse ve bir haberi gerçekmiş gibi sunuyorsa). "
            "Yanıtını YALNIZCA 'NUMARA: ETİKET' biçiminde, her satırda bir kaynak olacak şekilde ver, "
            "başka hiçbir şey yazma.\n\n" + listing
        )
        raw = gemma.ask(prompt, max_tokens=200)
        if not raw:
            return sources, []
        verdicts: Dict[int, str] = {}
        for line in raw.splitlines():
            m = re.match(r"\s*(\d+)\s*[:.\-]\s*(G[ÜU]VEN[İI]L[İI]R|YALAN_HABER)", line, re.IGNORECASE)
            if m:
                verdicts[int(m.group(1))] = m.group(2).upper()
        trusted, blocked = [], []
        for i, s in enumerate(sources):
            label = verdicts.get(i + 1, "GÜVENİLİR")
            (blocked if "YALAN" in label else trusted).append(s)
        return trusted, blocked

    @classmethod
    def filter_sources(cls, gemma: GemmaService,
                        sources: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """(güvenilir_kaynaklar, elenen_kaynaklar) döndürür."""
        trusted, blocked1 = cls._quick_screen(sources)
        trusted2, blocked2 = cls._verify_with_gemma(gemma, trusted)
        return trusted2, blocked1 + blocked2

    @staticmethod
    def source_footer(sources: List[Dict[str, Any]]) -> str:
        """Yalan haber süzgecinden geçmiş kaynakların altyazısı (düz metin)."""
        lines = "\n".join(f"• {s.get('title') or s.get('uri')} — {s.get('uri')}" for s in sources[:5])
        return i18n.t(f"📌 Kaynaklar (yalan haber süzgecinden geçti):\n{lines}")


# ─────────────────────────────────────────────
# 💬 Bilinen Topluluk Kaynakları (MehburAI Flash): Reddit + Stack Overflow
# ─────────────────────────────────────────────

class CommunitySourceFetcher:
    """
    "MehburAI Flash" modelinin Wikipedia'ya ek baktığı bilinen kaynaklar:
      • Reddit — anahtarsız JSON uç noktaları artık 403 veriyor; herkese açık RSS araması
        kullanılır (düşük istek sınırı var: 429 gelince bir süre denenmez).
      • Stack Overflow — yalnızca teknik/programlama sorularında (Stack Exchange API, anahtarsız).
    Sonuçlar ÖNERİ değil KAYNAKtır: AIEngine bunları kullanmadan önce NewsCredibilityFilter'dan
    geçirir; elenen gönderi yanıta hiç girmez. Her kaynak {"title", "uri", "text", "site"} döner.
    """

    USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) MehburAI (desktop assistant)"
    REDDIT_LIMIT = 4
    TEXT_MAX = 450
    COOLDOWN = 300                  # sn — Reddit 429 verince
    _reddit_off_until = 0.0

    _TECH_RE = re.compile(
        r"\b(python|javascript|typescript|java|c\+\+|c#|golang|rust|php|sql|html|css|react|node|"
        r"django|flask|excel|vba|powershell|bash|linux|ubuntu|git|github|docker|api|json|regex|"
        r"kod|kodu|kodlama|yazılım|program|programlama|hata kodu|error|exception|derleme|compile|"
        r"fonksiyon|function|değişken|variable|döngü|loop|algoritma|algorithm)\b",
        re.IGNORECASE,
    )

    @staticmethod
    def _plain(html_text: str) -> str:
        import html as _html
        text = _html.unescape(re.sub(r"<[^>]+>", " ", _html.unescape(html_text or "")))
        text = re.sub(r"submitted by\s+/u/\S+.*$", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\[(link|comments)\]", "", text)
        return re.sub(r"\s+", " ", text).strip()

    @classmethod
    def _clip(cls, text: str) -> str:
        return text if len(text) <= cls.TEXT_MAX else text[:cls.TEXT_MAX].rsplit(" ", 1)[0] + "…"

    @classmethod
    def search_reddit(cls, term: str) -> List[Dict[str, str]]:
        if not term or time.time() < cls._reddit_off_until:
            return []
        import xml.etree.ElementTree as ET
        try:
            r = requests.get(
                "https://www.reddit.com/search.rss",
                params={"q": term, "limit": cls.REDDIT_LIMIT, "sort": "relevance"},
                headers={"User-Agent": cls.USER_AGENT}, timeout=8.0)
            if r.status_code == 429:
                cls._reddit_off_until = time.time() + cls.COOLDOWN
                return []
            if r.status_code != 200 or not r.content:
                return []
            ns = {"a": "http://www.w3.org/2005/Atom"}
            out = []
            for e in ET.fromstring(r.content).findall("a:entry", ns)[:cls.REDDIT_LIMIT]:
                link = e.find("a:link", ns)
                cat = e.find("a:category", ns)
                uri = link.get("href") if link is not None else ""
                if "/comments/" not in uri:          # subreddit sayfası, gönderi değil
                    continue
                sub = cat.get("label") if cat is not None else "r/?"
                out.append({"title": (e.findtext("a:title", namespaces=ns) or "").strip(), "uri": uri,
                            "text": cls._clip(cls._plain(e.findtext("a:content", namespaces=ns))),
                            "site": f"Reddit {sub}"})
            return out
        except Exception:
            return []

    @classmethod
    def is_technical(cls, query: str) -> bool:
        return bool(cls._TECH_RE.search(turkish_lower(query or "")))

    @classmethod
    def search_stackoverflow(cls, term: str) -> List[Dict[str, str]]:
        if not term:
            return []
        import html as _html
        try:
            r = requests.get(
                "https://api.stackexchange.com/2.3/search/excerpts",
                params={"order": "desc", "sort": "relevance", "q": term, "site": "stackoverflow",
                        "pagesize": 8},
                headers={"User-Agent": cls.USER_AGENT}, timeout=8.0)
            if r.status_code != 200:
                return []
            out, seen = [], set()
            for it in r.json().get("items") or []:
                qid = it.get("question_id")
                if not qid or qid in seen:
                    continue
                seen.add(qid)
                out.append({"title": _html.unescape(it.get("title") or ""),
                            "uri": f"https://stackoverflow.com/q/{qid}",
                            "text": cls._clip(cls._plain(it.get("excerpt") or "")),
                            "site": f"Stack Overflow (puan {it.get('score', 0)})"})
                if len(out) == 3:
                    break
            return out
        except Exception:
            return []

    @classmethod
    def search(cls, query: str) -> List[Dict[str, str]]:
        term = TrustedSourceFetcher._search_term(query)
        results = cls.search_reddit(term)
        if cls.is_technical(query):
            results += cls.search_stackoverflow(term)
        return results

    @staticmethod
    def as_context(sources: List[Dict[str, str]]) -> str:
        lines = ["Topluluk kaynakları (Reddit / Stack Overflow — resmi bilgi değil, kullanıcı "
                 "deneyimi ve görüşüdür; öyle olduğunu belirterek kullan):"]
        for s in sources:
            lines.append(f"- [{s['site']}] {s['title']}: {s['text']}")
        return "\n".join(lines)

    @staticmethod
    def source_footer(sources: List[Dict[str, str]]) -> str:
        lines = "\n".join(f"• {s['site']}: {s['title']} — {s['uri']}" for s in sources[:5])
        return i18n.t(f"💬 Topluluk kaynakları (yalan haber süzgecinden geçti):\n{lines}")


# ─────────────────────────────────────────────
# 👁️ Kamera + Görsel Anlama (Vision)
# ─────────────────────────────────────────────

class VisionAssistant:
    """
    Kamerayla ilgili doğal dil isteklerini algılar; bilgisayarın web kamerasından
    bir kare yakalayıp Gemma'nın görsel anlama yeteneğiyle yanıtlar (kare bilgisayardan çıkmaz):
      • "kafama / kafa şekline hangi tıraş yakışır?" → saç/tıraş modeli önerisi
      • "elimde ne var?" / "elimdeki ne?"            → eldeki nesneyi tanır, marka/model tahmin eder

    GUI sohbeti ve yerel sesli sohbet — ikisi de `AIEngine.process_query` üzerinden geçtiği için otomatik
    çalışır. Gemma + OpenCV + kamera gerektirir; internet gerekmez.
    """

    _HAIRCUT_RE = re.compile(
        r"(tıraş|tiras|sa[çc]\s*modeli|sa[çc]\s*kesimi|sa[çc]\s*stili).{0,40}(yakış|yakis)"
        r"|kafa\s*şekl|kafa\s*sekl|yüz\s*şekl|yuz\s*sekl"
    )
    _OBJECT_RE = re.compile(
        r"elimde(ki)?\s+(ne|şey|bir\s*şey)|avucumda\s+ne|elimdeki\s+(bu\s+)?"
        r"(şey|sey|nesne|ürün|urun)|bunu\s+tan[ıi]|elimdekini\s+tan[ıi]"
    )

    _PROMPTS = {
        "haircut": (
            "Fotoğraftaki kişinin yüz/kafa şeklini kısaca değerlendir (oval, "
            "yuvarlak, kare, kalp, uzun, köşeli ...). Bu yüz/kafa şekline göre "
            "internetteki yaygın stil rehberlerinde önerilen 1-2 saç/tıraş modelini "
            "belirt (örn. buzz cut, fade, undercut, crew cut, pompadour ...). "
            "TÜRKÇE ve şu kalıba UYARAK tek kısa paragrafla yanıt ver: "
            "\"Yüz şekliniz ... görünüyor. Size [MODEL ADI] çok yakışır efendim, "
            "çünkü ...\". Fotoğrafta yüz net görünmüyorsa bunu açıkça belirt."
        ),
        "object": (
            "Fotoğrafta kişinin elinde/avucunda tuttuğu nesneyi belirle. Ne "
            "olduğunu ve — özellikle bir telefon/elektronik cihazsa — tasarımından, "
            "logosundan tahmin edebildiğin marka ve modelini TÜRKÇE olarak şu "
            "kalıpla söyle: \"Elinizde [NESNE] görüyorum, sanırım marka/modeli "
            "[MARKA MODEL].\" Marka/modelden %100 emin değilsen 'olabilir' diyerek "
            "bunun bir tahmin olduğunu belirt. Elde hiçbir nesne görünmüyorsa bunu "
            "açıkça söyle, nesne uydurma."
        ),
    }

    @classmethod
    def detect_intent(cls, text: str) -> Optional[str]:
        """Metin kamera/görsel bir istek mi? 'haircut' | 'object' | None döndürür."""
        low = turkish_lower(text or "")
        if not low.strip():
            return None
        if cls._HAIRCUT_RE.search(low):
            return "haircut"
        if cls._OBJECT_RE.search(low):
            return "object"
        return None

    @classmethod
    def handle(cls, kind: str, gemma: GemmaService) -> str:
        """Kamerayla bir kare yakalar, Gemma ile yorumlar, yanıt döndürür."""
        if not gemma.ready:
            return GEMMA_NEEDED
        try:
            from security_guard import CameraCapture
        except Exception:
            return "👁️ Kamera bileşeni yüklü değil (OpenCV / opencv-python gerekli)."

        save_dir = os.path.join(DATA_DIR, "vision_captures")
        path = CameraCapture.snapshot(save_dir=save_dir)
        if not path:
            return "⚠️ Web kamerasından görüntü alınamadı (kamera yok / kullanımda / erişim izni yok)."

        try:
            answer = gemma.describe_image(cls._PROMPTS[kind], path)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

        if not answer:
            return GEMMA_FAILED
        return answer.strip()


# ─────────────────────────────────────────────
# 🎨 Görsel Stüdyosu (metinden görsel çizme)
# ─────────────────────────────────────────────

class ImageStudio:
    """
    "Bana mutlu bir aile çiz" gibi isteklerle sıfırdan görsel çizer. İsteğin metni Gemma ile
    İngilizceye çevrilip ücretsiz Pollinations servisine gönderilir (internet gerekir).
    Fotoğraf düzenleme yoktur; düzenleme istekleri yalnızca tanınıp açıklama gösterilir.
    """

    # "resim/resmi/resmini", "fotoğraf/fotoğrafı/fotoğrafını" gibi Türkçe ek
    # çekimlerini de yakalamak için kelime kökü + \w* joker kullanılır.
    _PIC_WORD = r"(?:foto[gğ]raf\w*|res[a-zçğıöşü]*|g[öo]rsel\w*)"
    _EDIT_RE = re.compile(
        r"(düzenle|duzenle|iyileştir|iyilestir|kaliteli|kalitesini|geliştir|gelistir|"
        r"restore|onar|rötuş|rotus).{0,30}" + _PIC_WORD +
        r"|" + _PIC_WORD + r".{0,30}(düzenle|duzenle|iyileştir|"
        r"iyilestir|geliştir|gelistir|kaliteli|rötuş|rotus)"
    )
    _GENERATE_RE = re.compile(
        r"\bçiz\b|\bciz\b|\bçizer\s*misin\b|" + _PIC_WORD + r"\s*(çiz|ciz|yap|oluştur|olustur|üret|uret)"
    )

    # Fotoğraf ekliyken "bunu daha kaliteli yap" da düzenleme isteğidir (resim sözcüğü geçmese bile)
    _BARE_EDIT_RE = re.compile(
        r"düzenle|duzenle|iyileştir|iyilestir|kaliteli\s+(yap|hale)|netleştir|rötuş|rotus|"
        r"(arka\s*plan\w*|bunu|rengini)\s.{0,30}(değiştir|degistir|sil|kaldır|kaldir)")

    @classmethod
    def wants_change(cls, text: str) -> bool:
        """Eklenmiş bir fotoğrafın değiştirilmesi (ya da ondan yeni resim yapılması) mı isteniyor?"""
        return cls.detect_intent(text) is not None or bool(cls._BARE_EDIT_RE.search(turkish_lower(text or "")))

    @classmethod
    def detect_intent(cls, text: str) -> Optional[str]:
        """Metin görsel isteği mi? 'edit' | 'generate' | None döndürür."""
        low = turkish_lower(text or "")
        if not low.strip():
            return None
        if cls._EDIT_RE.search(low):
            return "edit"
        if cls._GENERATE_RE.search(low):
            return "generate"
        return None

    # Ücretsiz, anahtarsız çizim servisi.
    # Not: çizim isteğinin METNİ bu üçüncü taraf servise gider — fotoğraf/kişisel veri gönderilmez.
    FREE_GENERATOR_URL = "https://image.pollinations.ai/prompt/"
    FREE_GENERATOR_NAME = "Pollinations"

    @classmethod
    def _free_generate(cls, prompt_en: str) -> Optional[Tuple[bytes, str]]:
        try:
            r = requests.get(
                cls.FREE_GENERATOR_URL + urllib.parse.quote(prompt_en)
                + f"?width=1024&height=1024&nologo=true&seed={int(time.time()) % 100000}",
                headers={"User-Agent": TrustedSourceFetcher.USER_AGENT}, timeout=(10, 90),
            )
            ctype = (r.headers.get("content-type") or "").split(";")[0].strip()
            if r.status_code == 200 and ctype.startswith("image/") and len(r.content) > 2000:
                return r.content, ctype
        except requests.RequestException:
            pass
        return None

    @classmethod
    def handle(cls, prompt: str, gemma: GemmaService) -> Tuple[Optional[str], str]:
        """Görseli çizdirir, diske kaydeder. (dosya_yolu, mesaj) döndürür."""
        result = cls._free_generate(gemma.english_image_prompt(prompt))
        if not result:
            return None, "🎨 Şu an çizemedim: internetteki ücretsiz çizim servisi yanıt vermedi. Biraz sonra tekrar dene."

        img_bytes, mime = result
        ext = ".png" if "png" in mime else (".webp" if "webp" in mime else ".jpg")
        out_dir = os.path.join(DATA_DIR, "generated_images")
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, f"mehbur_{int(time.time() * 1000)}{ext}")
        try:
            with open(path, "wb") as f:
                f.write(img_bytes)
        except OSError:
            return None, "⚠️ Görsel oluşturuldu ama diske kaydedilemedi."

        caption = i18n.t("🎨 İşte isteğin! (İnternetteki ücretsiz Pollinations servisiyle çizildi.)")
        return path, caption


# ─────────────────────────────────────────────
# Selamlaşma ve Nezaket Filtresi
# ─────────────────────────────────────────────

class GreetingFilter:
    """Genel selamlaşma ve sohbet sorularını tespit edip yanıtlar."""

    @classmethod
    def check_greeting(cls, text: str) -> Optional[str]:
        """Girdi bir selamlaşma veya kimlik sorusuysa, Ayarlar'daki yanıt dilinde yanıt döndürür."""
        key = cls.greeting_key(text)
        return localized_greeting(key) if key else None

    @staticmethod
    def _foreign_key(cleaned: str) -> Optional[str]:
        """Başka dillerdeki selam/teşekkür/hal-hatır kalıpları. Tek kelimelik olanlar ("halo",
        "danke") yalnızca mesajın tamamıysa sayılır — "halo nedir" bir bilgi sorusudur."""
        bare = re.sub(r"\s+(mehbur|mehburai)$", "", cleaned)
        for key in ("adin_ne", "nasılsın", "iyi geceler", "iyi akşamlar", "günaydın",
                    "iyi günler", "tesekkur", "merhaba"):
            for phrase in FOREIGN_GREETINGS[key]:
                if bare == phrase:
                    return key
                if " " in phrase and re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", cleaned):
                    return key
        return None

    @staticmethod
    def greeting_key(text: str) -> Optional[str]:
        """Selamlaşma türünü (GREETING_RESPONSES anahtarı) ya da None döndürür."""
        cleaned = clean_text(text)
        if not cleaned:
            return None

        foreign = GreetingFilter._foreign_key(cleaned)
        if foreign:
            return foreign

        # 1. Adın ne / Kimsin varyasyonları kontrolü
        # (Kelime sınırıyla eşleşir; "ödevler adında klasör" gibi cümlelere bulaşmaz.)
        name_patterns = [
            "adın ne", "adin ne", "adın nedir", "adin nedir",
            "ismin ne", "ismin nedir", "senin adın ne", "senin adin ne",
            "senin ismin ne", "senin ismin nedir", "adını söyle", "adini soyle",
            "ismini söyle", "ismini soyle", "kimsin", "sen kimsin",
            "kendini tanıt", "kendini tanit", "adın neydi", "adin neydi",
            "adın ne senin", "ismin ne senin",
        ]
        for np in name_patterns:
            if re.search(rf"(?<!\w){re.escape(np)}(?!\w)", cleaned):
                return "adin_ne"
        # Tek kelimelik "adın" / "ismin" yalnızca tam eşleşmede kimlik sorusudur
        if cleaned in {"adın", "adin", "ismin", "adını", "ismini"}:
            return "adin_ne"
        # "adını/ismini ... söyle/söyler misin/verir misin/öğrenebilir miyim"
        if re.search(r"\b(ad[ıi]n[ıi]|ismini)\b", cleaned) and any(
            v in cleaned for v in ["söyle", "soyle", "söyler", "soyler", "verir",
                                   "öğrenebilir", "ogrenebilir", "öğrensem", "merak"]
        ):
            return "adin_ne"

        # 2. Hal hatır / Nasılsın kontrolü
        if any(w in cleaned for w in ["nasılsın", "nasilsin", "naber", "ne haber", "napıyorsun", "napiyorsun"]):
            return "nasılsın"

        # 3. Günaydın / İyi günler / Akşam / Gece
        if "günaydın" in cleaned or "gunaydin" in cleaned:
            return "günaydın"
        if "iyi akşamlar" in cleaned or "iyi aksamlar" in cleaned:
            return "iyi akşamlar"
        if "iyi geceler" in cleaned:
            return "iyi geceler"
        if "iyi günler" in cleaned or "iyi gunler" in cleaned:
            return "iyi günler"

        # 4. Selam / Merhaba kalıpları
        for pattern in GREETING_PATTERNS:
            if cleaned == pattern or cleaned.startswith(pattern + " ") or cleaned.endswith(" " + pattern):
                if "selam" in cleaned:
                    return "selam"
                return "merhaba"

        # 5. Teşekkür kontrolü
        if any(t in cleaned for t in ["teşekkür", "tesekkur", "sağol", "sagol", "eyvallah", "harikasın", "harikasin"]):
            return "tesekkur"

        return None


# ─────────────────────────────────────────────
# Küfür & Hakaret Algılama Filtresi
# ─────────────────────────────────────────────

class ProfanityFilter:
    """Türkçe küfür, hakaret ve argo ifadeleri tespit eder."""

    # Kısaltmalar ve sembollü maskelemeler (tam kelime eşleşmesi)
    EXACT_ACRONYMS = {
        "amk", "aq", "amq", "oc", "oç", "sg", "sie", "mk", "mq",
        "o.ç", "o.c", "a.m.k", "a.q", "s.g",
    }

    # Kök bazlı küfür/hakaretler (startswith ile kontrol edilir)
    PROFANITY_ROOTS = [
        "orospu", "yavşak", "yavsak", "pezevenk", "pezeveng",
        "şerefsiz", "serefsiz", "haysiyetsiz", "karaktersiz", "namussuz",
        "salak", "aptal", "gerizekal", "embesil", "moron", "dangalak",
        "beyinsiz", "kahpe", "kancık", "kancik", "gavat", "kavat",
        "fahişe", "fahise", "taşşak", "tassak", "daşşak", "dassak",
        "taşak", "tasak", "dalyarak", "götlek", "gotlek", "götveren",
        "gotveren", "puşt", "pust", "ibne", "amcık", "amcik",
        "amcığ", "amcig", "yarrak", "yarak", "ahmak", "çomar", "comar",
    ]

    # Tam kelime eşleşmesi gereken kısa küfürler
    EXACT_WORDS = {
        "sik", "siki", "sike", "sikim", "sikti", "siktim", "siktin",
        "siktiğimin", "siktigimin", "siker", "sikerim", "sikersin",
        "sikerler", "sikeyim", "sikem", "sikik", "sikiş", "sikis",
        "sikişmek", "sikismek", "siktir", "siktirgit",
        "sokarım", "sokarim", "sokayım", "sokayim",
        "piç", "pic", "piçler", "picler", "piçin", "picin",
        "piçi", "pici", "piçsin", "picsin", "piçlik", "piclik",
        "göt", "got", "götü", "gotu", "göte", "gote", "götün", "gotun",
        "götüne", "gotune", "götünü", "gotunu", "götten", "gotten",
        "amına", "amina", "amınakoyayım", "aminakoyayim",
        "amınakoyim", "aminakoyim", "amkoyim",
        "mal", "malsın", "malsin", "manyak", "manyaksın",
    }

    # İki kelimeli küfür kalıpları (regex)
    PHRASE_PATTERNS = [
        r"\borospu\s+[çc]ocu[gğ]u\b",
        r"\bam[ıi]na\s+koy(ay[ıi]m|im|dum|du[gğ]um)\b",
        r"\bam[ıi]na\s+sok(ay[ıi]m|im|tum|tu[gğ]um)\b",
        r"\bsiktir\s+git\b",
        r"\byar[ra]ak\s+kafal[ıi]\b",
        r"\bg[öo]t\s+kafal[ıi]\b",
        r"\bg[öo]t\s+deli[gğ]i\b",
        r"\bg[öo]t\s+lalesi\b",
        r"\bit\s+o[gğ]lu\s+it\b",
        r"\bd[öo]l\s+israf[ıi]\b",
        # Maskelenmiş ve boşluklu kısaltmalar
        r"\ba\s*\.?\s*m\s*\.?\s*k\b",
        r"\ba\s*\.?\s*q\b",
        r"\bo\s*\.?\s*[çc]\b",
        r"\bs\s*\.?\s*g\b",
        r"\bs\s*[*#@x]+\s*k\b",
        r"\bs\s*[*#@x]+\s*kt[ıi]r\b",
        r"\bam\s*[*#@x]+\s*k\b",
    ]

    # False-positive koruması: masum kelimeler
    SAFE_WORDS = {
        "eksik", "eksikler", "eksiklik", "sıkıntı", "sıkıntılı", "sıkıntıları",
        "sıkıcı", "sık", "sıklaşmak", "sıkışık", "sıkı", "sıkıştırmak", "sıkma",
        "klasik", "fizik", "müzik", "vesika", "tasdik", "fıstık", "meksika",
        "kesik", "kemik", "patik", "çeltik", "piknik", "çekiç", "piliç",
        "kerpiç", "meriç", "götür", "götürmek", "götürdü", "götürün", "götürü",
        "göster", "göstermek", "görev", "gölge", "gövde", "gözlem", "göz", "gözlük",
        "malatya", "maliyet", "malzeme", "malum", "malik", "mallar",
        "çocuk", "toprak", "bayrak", "kayak", "tarak", "durak",
        "bakkal", "salata", "salatalık", "makarna", "nokta", "doktor",
        "faktör", "sektör", "sokak", "asker", "baskı", "maske",
        "aşırı", "şeker", "dakika", "tabak", "yasak",
    }

    # Türkçe sesli harfler (yazım hatası toleransı için)
    _VOWELS = set("aeıioöuü")

    @classmethod
    def _skeleton(cls, word: str) -> str:
        """Kelimenin sesli harflerini atıp ünsüz iskeletini döndürür."""
        return "".join(ch for ch in word if ch not in cls._VOWELS)

    @staticmethod
    def _collapse_repeats(word: str) -> str:
        """Ardışık tekrar eden harfleri teke indirir ('saalak' → 'salak')."""
        return re.sub(r"(.)\1+", r"\1", word)

    @classmethod
    def _is_typo_of_profanity(cls, word: str) -> bool:
        """
        Yazım hatalı / eksik harfli küfürleri yakalar; masum kelimelere
        bulaşmamak için dar ve temkinli kurallar kullanır.
        Örn: 'orospo'→'orospu', 'aptl'→'aptal', 'saalak'→'salak', 'çomarr'→'çomar'.
        """
        if len(word) < 4 or word in cls.SAFE_WORDS:
            return False

        w_skel = cls._skeleton(word)
        w_collapsed = cls._collapse_repeats(word)

        for root in cls.PROFANITY_ROOTS:
            if len(root) < 5 or word[0] != root[0] or abs(len(word) - len(root)) > 2:
                continue

            r_skel = cls._skeleton(root)

            # 1) Uzun ve ayırt edici kök + ilk 3 harf aynı + yüksek benzerlik
            #    ("orospo"≈"orospu", "serefsız"≈"serefsiz")
            if len(root) >= 6 and word[:3] == root[:3]:
                if difflib.SequenceMatcher(None, word, root).ratio() >= 0.80:
                    return True

            # 2) Eksik sesli harf: kelime kökten kısa ama ünsüz iskeleti aynı
            #    ("aptl"→"aptal", "yavsk"→"yavşak" değil ama "yavsak" kökü var)
            if len(word) < len(root) and w_skel == r_skel:
                return True

            # 3) Tekrar eden harf hatası: tekrarları silince köke/iskelete oturuyor
            #    ("saalak"→"salak", "çomarr"→"çomar", "aptaal"→"aptal")
            #    Yalnızca gerçekten tekrar silindiyse çalışır (masum kelime kalkanı).
            if w_collapsed != word and (
                w_collapsed == root or cls._skeleton(w_collapsed) == r_skel
            ):
                return True

        return False

    @classmethod
    def check_profanity(cls, text: str) -> bool:
        """Verilen metinde küfür veya hakaret varsa True döndürür."""
        if not text or not text.strip():
            return False

        lower_text = turkish_lower(text)

        # 1. Çok kelimeli regex kalıp kontrolü
        for pattern in cls.PHRASE_PATTERNS:
            if re.search(pattern, lower_text, re.IGNORECASE):
                return True

        # 2. Leetspeak normalizasyonu
        leet_map = {"@": "a", "0": "o", "1": "i", "3": "e", "4": "a", "$": "s", "!": "i"}
        norm_text = lower_text
        for k, v in leet_map.items():
            norm_text = norm_text.replace(k, v)

        # Karakter tekrarlarını sadeleştir (örn. "siiiik" → "sik")
        collapsed_text = re.sub(r"(.)\1{2,}", r"\1", norm_text)

        # 3. Kelime bazlı kontrol
        cleaned_orig = clean_text(lower_text)
        cleaned_collapsed = clean_text(collapsed_text)
        all_words = set(cleaned_orig.split() + cleaned_collapsed.split())

        for word in all_words:
            # Güvenli kelime ise atla
            if word in cls.SAFE_WORDS:
                continue

            # Tam eşleşme (kısaltma veya kısa küfür)
            if word in cls.EXACT_WORDS or word in cls.EXACT_ACRONYMS:
                return True

            # Kök eşleşmesi (uzun küfür/hakaret kökleri)
            for root in cls.PROFANITY_ROOTS:
                if word.startswith(root):
                    return True

            # "sik..." ile başlayan fiil çekimleri ("sıkıntı" vb. SAFE_WORDS'te elendi)
            if re.match(r"^(sik|skt|s!k|s1k)[a-zçğıöşü]*", word) and word not in cls.SAFE_WORDS:
                return True

            # Yazım hatalı / eksik harfli küfürler ("orospo", "aptl", "yavsk" ...)
            if cls._is_typo_of_profanity(word):
                return True

        return False


# ─────────────────────────────────────────────
# Küfüre Misilleme Üreteci ("asıl sen / asıl ben")
# ─────────────────────────────────────────────

class ProfanityComeback:
    """
    Kullanıcı küfür/hakaret ettiğinde MehburAI aynı üslupla karşılık verir.

    Mantık: "Bu laflar bana yakışıyorsa sana da yakışır." Kullanıcının küfrünü
    aynaya çevirip iade eder:
      • "senin ben ananı sikeyim"  → "Asıl ben senin ananı sikeyim. ..."
      • "sen tam bir oç'sun"        → "Asıl sen oçsun. ..."
      • "amına koyayım" / "amk"     → "Asıl ben senin ananı koyayım. ..."
    """

    _VOWELS = "aeıioöuü"

    # Aileye yönelik hedefler ("ananı", "avradını", "bacını" ...)
    _FAMILY_RE = re.compile(
        r"\b(anan|anne|avrad|bac[ıi]|kar[ıi]|sülale|sulale|soyu|soyun|ecdad|nesli|nesil)"
    )
    # "sikmek / sokmak / koymak" fiil kökleri ve maskeli biçimleri
    _FUCK_VERB_RE = re.compile(r"(sik|sok|koy|s\*+k|s\.k|düz)")
    # Aile geçmese de fiilli/ağır kalıplar ("amına koyayım", "amk", "aq", "a.m.k")
    _HEAVY_RE = re.compile(
        r"\bam[ıi]na\s*(koy|sok|s)|\bamk\b|\bamq\b|\baq\b|\ba\s*\.?\s*m\s*\.?\s*k\b|\bam[ck]oy"
    )

    # "asıl sen ...sın" için kısa hakaret / küfür sözcükleri (öncelik sırası)
    _NAME_CALL_WORDS = [
        "orospu", "pezevenk", "şerefsiz", "serefsiz", "gerizekalı", "gerizekali",
        "yavşak", "yavsak", "dangalak", "çomar", "comar", "dalyarak", "kahpe",
        "salak", "aptal", "ahmak", "manyak", "embesil", "moron", "beyinsiz",
        "puşt", "pust", "ibne", "gavat", "kavat", "götlek", "gotlek",
        "piç", "oç", "mal", "göt",
    ]

    _GENERIC = [
        "Asıl sen öylesin. Aynen iade ediyorum.",
        "Ne dersen sen osun, aynısı sana geri.",
        "Bu laf sana yakışıyor demek ki — al, senin olsun.",
    ]

    @classmethod
    def _ek_sin(cls, word: str) -> str:
        """Türkçe ünlü uyumuna göre '-sın/-sin/-sun/-sün' ekini seçer."""
        vowels = [c for c in word if c in cls._VOWELS]
        last = vowels[-1] if vowels else "e"
        if last in "aı":
            return "sın"
        if last in "ei":
            return "sin"
        if last in "ou":
            return "sun"
        return "sün"

    @classmethod
    def _family_comeback(cls, low: str) -> str:
        if re.search(r"bac[ıi]", low):
            target = "bacını"
        elif re.search(r"(avrad|kar[ıi])", low):
            target = "avradını"
        elif re.search(r"(sülale|sulale|soyu|soyun|ecdad|nesli|nesil)", low):
            target = "sülaleni"
        else:
            target = "ananı"

        if re.search(r"sok", low):
            verb = "sokayım"
        elif re.search(r"koy", low):
            verb = "koyayım"
        else:
            verb = "sikeyim"

        return f"Asıl ben senin {target} {verb}. Başlatma şimdi."

    @classmethod
    def generate(cls, text: str) -> str:
        """Küfürlü metne misilleme yanıtı üretir."""
        low = turkish_lower(text or "")

        # 1) Aileye yönelik fiilli küfür → "asıl ben senin ..."
        if cls._FAMILY_RE.search(low) and cls._FUCK_VERB_RE.search(low):
            return cls._family_comeback(low)
        if cls._HEAVY_RE.search(low):
            return cls._family_comeback(low)

        # 2) İsim takma ("sen ... piçsin", "oç") → "asıl sen ...sın"
        for w in cls._NAME_CALL_WORDS:
            if re.search(r"\b" + re.escape(w), low):
                return f"Asıl sen {w}{cls._ek_sin(w)}. Aynen iade."
        for root in ProfanityFilter.PROFANITY_ROOTS:
            if root in low:
                return f"Asıl sen {root}{cls._ek_sin(root)}. Aynen iade."

        # 3) Genel misilleme
        return cls._GENERIC[len(low) % len(cls._GENERIC)]


# ─────────────────────────────────────────────
# Sohbet Ruh Hali — "yakışıyor mu?" onayı + kaba üslup
# ─────────────────────────────────────────────

class MoodFilter:
    """
    "Sana böyle laflar yakışıyor mu?" sorusundan sonra kullanıcının cevabını
    sınıflandırır:  "affirm" (yakışıyor/evet) · "negate" (yakışmıyor/hayır) · None.
    """

    _AFFIRM = {
        "evet", "aynen", "kesinlikle", "tabii", "tabi", "helal", "eyvallah",
        "elbette", "he", "hı", "hıhı", "hehe", "yakışıyor", "yakışır",
        "yakisiyor", "yakisir", "yakışio", "yakışıyo", "yakışıyor tabii",
    }
    _NEGATE = {
        "hayır", "hayir", "yok", "asla", "olmaz", "hiç", "hic", "yakışmıyor",
        "yakışmaz", "yakismiyor", "yakismaz", "yakışmio", "yakışmıyo",
    }

    @classmethod
    def classify_confirmation(cls, text: str) -> Optional[str]:
        low = turkish_lower(text or "").strip()
        cleaned = clean_text(low)
        if not cleaned:
            return None
        words = set(cleaned.split())
        # Olumsuz önce ("yakışmıyor" hem 'yakış' hem 'yakışm' içerir)
        if "yakışm" in low or "yakism" in low or (words & cls._NEGATE):
            return "negate"
        if "yakış" in low or "yakis" in low or (words & cls._AFFIRM):
            return "affirm"
        return None


class RudeFlavor:
    """Sohbet 'kaba' moduna geçtiğinde normal yanıtların sonuna sivri bir kuyruk ekler."""

    _TAILS = [
        "Başka bir şey var mı, çabuk ol.",
        "Al işte cevabın, memnun oldun mu?",
        "Bu kadar. Fazla uzatma.",
        "İşine yaradıysa ne mutlu sana.",
        "Hadi bir sonraki soru, bütün gün vaktim yok.",
    ]

    @classmethod
    def wrap(cls, text: str) -> str:
        text = (text or "").rstrip()
        if not text:
            return text
        return f"{text}\n\n— {cls._TAILS[len(text) % len(cls._TAILS)]}"


# ─────────────────────────────────────────────
# Gemma Durum Kontrolcüsü
# ─────────────────────────────────────────────

class GemmaStatusChecker:
    """"gemma aktif mi" / "gemini çalışıyor mu" gibi durum sorularını yanıtlar."""

    _RE = re.compile(r"\bgem(ma|ini)\w*( api\w*)? (aktif|açık|acik|çalışıyor|calisiyor|durumu|bağlı|bagli|hazır|hazir)")

    @classmethod
    def is_status_query(cls, text: str) -> bool:
        return bool(cls._RE.search(clean_text(text)))

    @staticmethod
    def get_status_reply(gemma: GemmaService) -> str:
        return GEMMA_READY if gemma.ready else GEMMA_NEEDED


# ─────────────────────────────────────────────
# 🔢 Yerel Matematik Çözücü (Gemma'ya sormadan, anında ve hatasız)
# ─────────────────────────────────────────────

class MathSolver:
    """Basit aritmetik ifadeleri ('125*8-4', '3 artı 5 kaç eder' ...) YEREL
    olarak çözer — bunun için Gemma'ya sorulmaz (hesap makinesi hem hızlı hem hatasız).
    'artı/eksi/çarpı/bölü/mod/üzeri' gibi Türkçe işlem sözcüklerini ve
    'kaç eder/nedir' gibi soru eklerini tanır; internet gerektirmez.

    Güvenlik: `eval()` KULLANMAZ. İfade `ast` ile ayrıştırılır ve yalnızca sayı
    + aritmetik operatör düğümlerinden oluştuğu doğrulanır (Name/Call/Attribute
    gibi kod çalıştırabilecek hiçbir düğüme izin verilmez) — kullanıcı girdisi
    asla rastgele Python kodu çalıştıramaz.
    """

    _WORD_OPS = (
        (re.compile(r"\bartı\b"), "+"),
        (re.compile(r"\beksi\b"), "-"),
        (re.compile(r"\bçarpı\b|\bkere\b"), "*"),
        (re.compile(r"\bbölü\b"), "/"),
        (re.compile(r"\büzeri\b|\büssü\b"), "**"),
        (re.compile(r"\bmod\b"), "%"),
    )
    # Sondaki (bazen baştaki) soru kalıntısı: "... kaç eder", "... nedir" vb.
    _TAIL_RE = re.compile(
        r"^(kaç\s*eder\s*|kaç\s*yapar\s*)|"
        r"(\s*kaç\s*eder|\s*kaç\s*yapar|\s*kaçtır|\s*sonucu\s*ne(dir)?|\s*nedir|\s*eder)\s*\??\.?\s*$"
    )
    _SAFE_RE = re.compile(r"^[\d.\+\-\*/%() ]+$")
    _OP_RE = re.compile(r"[+\-*/%]")

    _ALLOWED_NODES = (
        ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant,
        ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
        ast.USub, ast.UAdd,
    )

    @classmethod
    def detect(cls, text: str) -> Optional[str]:
        """Metin yerel çözülebilecek bir aritmetik ifadeyse normalize edilmiş
        hâlini ('125*8-4' gibi) döndürür; değilse None (başka bir yol izlenir)."""
        if not text or not text.strip():
            return None
        norm = turkish_lower(text.strip())
        norm = cls._TAIL_RE.sub("", norm).strip()
        norm = norm.replace(",", ".")
        for pat, repl in cls._WORD_OPS:
            norm = pat.sub(repl, norm)
        norm = norm.strip()
        if not norm or not cls._SAFE_RE.match(norm):
            return None
        # En az bir rakam VE en az bir işlem olmalı — yalnız "42" gibi tek bir
        # sayı ya da boş/işaretsiz metin matematik sorusu sayılmaz.
        if not any(ch.isdigit() for ch in norm) or not cls._OP_RE.search(norm):
            return None
        return norm

    @classmethod
    def solve(cls, expr: str) -> Optional[str]:
        """Güvenli (yalnızca aritmetik) bir ifadeyi değerlendirir; olmazsa None döner."""
        try:
            tree = ast.parse(expr, mode="eval")
        except (SyntaxError, ValueError):
            return None
        for node in ast.walk(tree):
            if not isinstance(node, cls._ALLOWED_NODES):
                return None
            if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float)):
                return None
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
                # Aşırı büyük üs / taban — donma/aşırı büyük sayıya (DoS) karşı sınırla
                if not (isinstance(node.right, ast.Constant) and abs(node.right.value) <= 1000):
                    return None
        try:
            # Yukarıda beyaz listelenen düğümler dışında hiçbir şey barındırmadığı
            # doğrulandı (Name/Call/Attribute yok) — bu yüzden eval() burada
            # rastgele kod çalıştırma riski taşımaz, yalnızca aritmetik yapar.
            result = eval(compile(tree, "<MathSolver>", "eval"))  # noqa: S307
        except ZeroDivisionError:
            return "Sıfıra bölme tanımsızdır."
        except OverflowError:
            return None
        except Exception:
            return None
        if isinstance(result, bool):
            return None
        if isinstance(result, float):
            if result != result or result in (float("inf"), float("-inf")):  # NaN/inf
                return None
            result = int(result) if result.is_integer() else round(result, 10)
        return f"Sonuç: {result}"


# ─────────────────────────────────────────────
# Ana Yapay Zeka Karar Motoru (AIEngine)
# ─────────────────────────────────────────────

class KnowledgeTranslator:
    """
    🌐 Hafızaya kaydedilen her bilgiyi (soru + cevap) arka planda diğer BÜTÜN dillere çevirir;
    böylece çevrimdışıyken hangi dilde sorulursa sorulsun bulunur ve seçili dilde cevaplanır.
    Kullanıcıyı bekletmez: yalnızca bir süredir soru gelmediyse ve güçlü bir ekran kartı varsa
    çalışır, her dil ayrı istektir (araya soru girerse sonraki dil bekler). Gemma yanıt vermezse
    kayıt 'bekliyor' kalır ve bir sonraki kayıtta eksik diller yeniden denenir.
    """

    IDLE_BEFORE = 60.0      # sn — son sorudan bu kadar sonra çalışmaya başlar
    MAX_ROWS_PER_RUN = 20

    def __init__(self, memory: MemoryEngine, gemma: GemmaService, idle_for=lambda: float("inf")):
        self.memory, self.gemma, self._idle_for = memory, gemma, idle_for
        self.enabled = True
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    def kick(self) -> None:
        if not self.enabled or not self.gemma.ready or not gemma_files.has_fast_gpu():
            return
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self.run_pending, daemon=True,
                                            name="MehburAI-MemoryTranslate")
            self._thread.start()

    def run_pending(self) -> int:
        done = 0
        for _ in range(self.MAX_ROWS_PER_RUN):
            rows = self.memory.pending_translations(limit=1)
            if not rows or not self.translate_row(rows[0]):
                break
            done += 1
        return done

    def translate_row(self, row: Dict[str, Any]) -> bool:
        have = self.memory.translated_langs(row["id"])
        targets = [c for c in SUPPORTED_LANGUAGES if c != row["lang"] and c not in have]
        got: Dict[str, Tuple[str, str]] = {}
        for lang in targets:
            while self._idle_for() < self.IDLE_BEFORE:
                time.sleep(2)
            part = self._translate(row["question"], row["answer"], [lang])
            if not part:
                break
            got.update(part)
        complete = all(c in got for c in targets)
        if got or complete:
            self.memory.save_translations(row["id"], got, complete=complete)
        return complete

    def _translate(self, question: str, answer: str, langs: List[str]) -> Dict[str, Tuple[str, str]]:
        names = {c: SUPPORTED_LANGUAGES[c] for c in langs}
        prompt = (
            "Translate this question/answer pair saved in a personal AI assistant's memory into each "
            "language below. Keep emojis, URLs, numbers, line breaks and names (MehburAI, Wikipedia…) "
            "unchanged; plain text, no markdown. Return ONLY a JSON object of the form "
            '{"<code>": {"q": "<question>", "a": "<answer>"}} for these language codes: '
            + json.dumps(names, ensure_ascii=False)
            + f"\n\nQUESTION:\n{question}\n\nANSWER:\n{answer}"
        )
        raw = self.gemma.ask(prompt, max_tokens=4096, temperature=0.2, as_json=True) or ""
        try:
            data = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
        except ValueError:
            return {}
        out = {}
        for c in langs:
            item = data.get(c) if isinstance(data, dict) else None
            if (isinstance(item, dict) and isinstance(item.get("q"), str) and item["q"].strip()
                    and isinstance(item.get("a"), str) and item["a"].strip()):
                out[c] = (item["q"], item["a"])
        return out


class AIEngine:
    """
    MehburAI Ana Zeka Motoru.
    Ağ durumunu, belleği, Gemma'yı ve güvenilir kaynakları koordine eder.
    """

    def __init__(
        self,
        memory_engine: Optional[MemoryEngine] = None,
        network_monitor: Optional[NetworkMonitor] = None,
    ):
        self.memory = memory_engine or MemoryEngine()
        self.network = network_monitor or NetworkMonitor()
        self.gemma = GemmaService()
        self.last_activity = time.time()   # kullanıcının son sorusu — boşta öğrenme ve çeviri için
        self.translator = KnowledgeTranslator(self.memory, self.gemma,
                                              idle_for=lambda: time.time() - self.last_activity)

    def remember(self, question: str, answer: str, source: str) -> None:
        """Hafızaya (seçili dilde) kaydeder ve arka planda bütün dillere çevirtir."""
        self.memory.save_knowledge(question=question, answer=answer, source=source,
                                   lang=get_response_language())
        self.translator.kick()

    def process_query(
        self,
        user_query: str,
        conversation_id: Optional[int] = None,
        file_context: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """
        Kullanıcı girdisini analiz eder, ağ durumuna göre yanıt üretir,
        gerekirse hafızaya kaydeder ve yanıt detaylarını döndürür.

        `conversation_id` verilirse yanıt o sohbetin "ruh haline" göre şekillenir:
        küfre ilk kez "Sana böyle laflar yakışıyor mu?" der; kullanıcı "yakışıyor"
        derse artık o sohbette küfre "asıl sen / asıl ben" ile karşılık verir ve
        genel üslubu sertleşir.

        `file_context` verilirse (➕ butonuyla eklenen bir dosya) şu biçimlerde olabilir:
          • Metin dosyası: {"name": ..., "kind": "text", "text": "<içerik>"}
          • Görsel dosyası: {"name": ..., "kind": "image", "path": "<yerel yol>"}
        """
        self.last_activity = time.time()
        result = self._process_query_core(user_query, conversation_id, file_context)
        result.setdefault("model", model_display_name())
        # MehburAI'nin sabit (Gemma'nın üretmediği) cevapları seçili dile çevrilir; sözlükte
        # olmayan metin (Gemma yanıtı, Wikipedia metni…) olduğu gibi kalır.
        if isinstance(result.get("answer"), str):
            result["answer"] = i18n.t(result["answer"])
        self.last_activity = time.time()
        if conversation_id:
            try:
                self.memory.touch_conversation(conversation_id)
                mood = self.memory.get_conversation_mood(conversation_id)
            except Exception:
                mood = "normal"
            if mood == "rude" and result.get("source") not in (
                "profanity_comeback", "profanity_filter", "mood", "empty", "error"
            ):
                result["answer"] = RudeFlavor.wrap(result.get("answer", ""))
        return result

    def _process_query_core(
        self,
        user_query: str,
        conversation_id: Optional[int] = None,
        file_context: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        cid = conversation_id

        def log(role, message, is_online, source=None):
            self.memory.log_message(
                role=role, message=message, is_online=is_online,
                source=source, conversation_id=cid,
            )

        query = user_query.strip()
        if not query:
            return {
                "answer": "Lütfen bir soru veya mesaj yazın.",
                "is_online": self.network.is_online,
                "source": "empty",
                "learned": False,
            }

        think = get_ai_model() == "pro"          # Pro cevaptan önce düşünür

        mood = "normal"
        if cid:
            try:
                mood = self.memory.get_conversation_mood(cid)
            except Exception:
                mood = "normal"

        # 0-A. "Sana böyle laflar yakışıyor mu?" sorulmuşsa kullanıcının onayı/reddi
        if mood == "provoked":
            verdict = MoodFilter.classify_confirmation(query)
            if verdict == "affirm":
                self.memory.set_conversation_mood(cid, "rude")
                ans = ("O zaman bana da yakışıyor. Bundan sonra bu sohbette bana "
                       "nasıl davranırsan aynısını geri alırsın. 😏")
                log("user", query, self.network.is_online)
                log("mehbur", ans, self.network.is_online, source="mood")
                return {"answer": ans, "is_online": self.network.is_online,
                        "source": "mood", "learned": False}
            if verdict == "negate":
                self.memory.set_conversation_mood(cid, "normal")
                ans = "İyi bari. O zaman ikimiz de ağzımızı bozmayalım. 🙂"
                log("user", query, self.network.is_online)
                log("mehbur", ans, self.network.is_online, source="mood")
                return {"answer": ans, "is_online": self.network.is_online,
                        "source": "mood", "learned": False}
            # kararsız/alakasız cevap → 'provoked' kal, normal akışa devam et

        # 0-B. ADIM: Küfür & Hakaret Filtresi (sohbetin ruh haline göre)
        if ProfanityFilter.check_profanity(query):
            is_online = self.network.is_online
            comeback_on = get_profanity_config().get("profanity_comeback_enabled", True)
            if mood == "rude" and comeback_on:
                answer = ProfanityComeback.generate(query)
                source = "profanity_comeback"
            else:
                answer = PROFANITY_RESPONSE
                source = "profanity_filter"
                if cid and mood == "normal":
                    self.memory.set_conversation_mood(cid, "provoked")
            log("user", "[küfür filtresi]", is_online)
            log("mehbur", answer, is_online, source=source)
            return {
                "answer": answer,
                "is_online": is_online,
                "source": source,
                "learned": False,
            }

        # 0-C. ADIM: 📎 Eklenmiş METİN Dosyası Üzerinden Soru-Cevap
        # (➕ butonuyla eklenen .txt/.md/.csv/... bir dosyanın içeriğine dayanarak yanıtlar.)
        if file_context and file_context.get("kind") == "text" and file_context.get("text"):
            fname = file_context.get("name", "dosya")
            is_online = self.network.is_online
            if not self.gemma.ready:
                answer, source = GEMMA_NEEDED, "file_no_gemma"
            else:
                context_text = (
                    f"Kullanıcının sohbete eklediği '{fname}' adlı dosyanın içeriği:\n"
                    f"---\n{file_context['text']}\n---\n"
                    "Yanıtını YALNIZCA bu dosya içeriğine dayanarak, net biçimde ver."
                )
                answer = self.gemma.generate_response(query, context=context_text, think=think)
                if not answer:
                    answer = f"📎 '{fname}' dosyasını okudum ama şu an yanıt üretemedim, tekrar dener misin?"
                source = f"📎 {fname}"
            log("user", f"{query}  [📎 {fname}]", is_online)
            log("mehbur", answer, is_online, source=source)
            return {"answer": answer, "is_online": is_online, "source": source, "learned": False}

        # 0-D. ADIM: 🖼️ Eklenmiş fotoğraf hakkında soru ("bunda ne var?") — Gemma resme bakar.
        has_image_attachment = bool(file_context and file_context.get("kind") == "image")
        img_kind = ImageStudio.detect_intent(query)
        if has_image_attachment or img_kind == "edit":
            is_online = self.network.is_online
            fname = file_context.get("name", "görsel") if has_image_attachment else None
            if img_kind == "edit" or ImageStudio.wants_change(query):
                answer = NO_PHOTO_EDIT
            elif not self.gemma.ready:
                answer = GEMMA_NEEDED
            else:
                answer = self.gemma.describe_image(query, file_context.get("path", "")) or GEMMA_FAILED
            log("user", f"{query}  [📎 {fname}]" if fname else query, is_online)
            log("mehbur", answer, is_online, source="vision")
            return {"answer": answer, "is_online": is_online,
                    "source": f"🖼️ {fname}" if fname else "🎨 Görsel Stüdyosu", "learned": False}

        # 0-E. ADIM: 🎨 Çizim ("bana mutlu bir aile çiz"). GUI ve sesli sohbette aynı şekilde çalışır.
        if img_kind == "generate":
            is_online = self.network.check_now()
            image_path = None
            if not is_online:
                answer = "📡 Resim çizmek için internet gerekiyor; şu an çevrimdışısın."
            else:
                image_path, answer = ImageStudio.handle(query, self.gemma)
            log("user", query, is_online)
            log("mehbur", answer, is_online, source="image_studio")
            result: Dict[str, Any] = {
                "answer": answer, "is_online": is_online,
                "source": "🎨 Görsel Stüdyosu", "learned": False,
            }
            if image_path:
                result["image_path"] = image_path
            return result

        # 1. ADIM: Bilgisayar & Sistem Araçları Kontrolü
        # (Açık bir komut — "... klasörü oluştur", "not defteri aç" — selam/kimlik
        #  filtresinden önce gelir ki yanlış eşleşmeyle ele geçirilmesin.)
        # (⏰ "20 dakika sonra hatırlat" / "yarın 9'da uyandır" önce — "iptal et" gibi
        #  sözcükler güç komutlarıyla karışmasın.)
        system_response = get_reminder_service().handle_query(query) \
            or SystemTools.handle_system_query(query)
        if system_response:
            is_online = self.network.is_online
            log("user", query, is_online)
            log("mehbur", system_response, is_online, source="system_tool")
            return {
                "answer": system_response,
                "is_online": is_online,
                "source": "💻 Bilgisayar Sistemi",
                "learned": False,
            }

        # 2. ADIM: Selamlaşma / Kimlik Kontrolü
        greeting_response = GreetingFilter.check_greeting(query)
        if greeting_response:
            is_online = self.network.is_online
            log("user", query, is_online)
            log("mehbur", greeting_response, is_online, source="greeting")
            return {
                "answer": greeting_response,
                "is_online": is_online,
                "source": "greeting",
                "learned": False,
            }

        # 3. ADIM: Gemma durumu ("gemma aktif mi")
        if GemmaStatusChecker.is_status_query(query):
            is_online = self.network.is_online
            reply = GemmaStatusChecker.get_status_reply(self.gemma)
            log("user", query, is_online)
            log("mehbur", reply, is_online, source="gemma_status")
            return {
                "answer": reply,
                "is_online": is_online,
                "source": "Gemma",
                "learned": False,
            }

        # 3-B. ADIM: 👁️ Kamera + Görsel Anlama ("kafama ne tıraş yakışır",
        # "elimde ne var") — GUI ve yerel sesli sohbet
        # buradan geçtiği için otomatik çalışır.
        vision_kind = VisionAssistant.detect_intent(query)
        if vision_kind:
            is_online = self.network.is_online
            answer = VisionAssistant.handle(vision_kind, self.gemma)
            log("user", query, is_online)
            log("mehbur", answer, is_online, source="vision")
            return {
                "answer": answer,
                "is_online": is_online,
                "source": "👁️ Kamera / Görsel Anlama",
                "learned": False,
            }

        # 3-C. ADIM: 🔢 Yerel Matematik ("125*8-4", "3 artı 5 kaç eder" ...) —
        # Gemma'ya SORULMAZ (hesap makinesi hem hızlı hem hatasız); internet gerekmez, çevrimdışı
        # da çalışır. GUI ve sesli sohbet buradan geçtiği için otomatik.
        math_expr = MathSolver.detect(query)
        if math_expr:
            math_result = MathSolver.solve(math_expr)
            if math_result is not None:
                is_online = self.network.is_online
                log("user", query, is_online)
                log("mehbur", math_result, is_online, source="math")
                return {
                    "answer": math_result,
                    "is_online": is_online,
                    "source": "🔢 Yerel Matematik",
                    "learned": False,
                }

        # 4. ADIM: İnternet Bağlantı Kontrolü (Cloudflare 1.1.1.1)
        is_online = self.network.check_now()

        # ─────────────────────────────────────
        # DURUM A: ÇEVRİMİÇİ MOD (ONLINE)
        # ─────────────────────────────────────
        if is_online:
            # Kullanıcı mesajını kaydet
            log("user", query, True)

            # 🧠 Seçili MehburAI modeli:
            #   • Pro        → Flash'ın kaynakları + Gemma cevaptan önce düşünür
            #   • Flash      → bilinen kaynaklar: Wikipedia + Reddit (+ teknik sorularda Stack Overflow)
            #   • Flash-Lite → yalnızca güvenilir kaynak: Wikipedia
            # Topluluk kaynakları kullanıcıya ulaşmadan "yalan haber süzgeci"nden geçer.
            model = get_ai_model()

            # Wikipedia (tüm modeller): önce Ayarlar'daki yanıt dilinin Wikipedia'sı — Gemma
            # çalışmazsa ham metin en azından seçili dilde olur (yoksa Türkçe Wikipedia'ya düşülür).
            # Ürünlerde özellikler + eleştirmen değerlendirmesi; gerekirse İngilizce madde.
            is_product = TrustedSourceFetcher.is_product_query(query)
            resp_lang = get_response_language()
            wiki_data = TrustedSourceFetcher.search_wikipedia(query, lang=resp_lang, product=is_product)
            if not wiki_data and resp_lang != "tr":
                wiki_data = TrustedSourceFetcher.search_wikipedia(query, lang="tr", product=is_product)

            # Flash ve Pro: bilinen topluluk kaynakları. Yalan haber şüphesi
            # taşıyan gönderi TEK TEK elenir — yanıt bağlamına hiç girmez.
            community: List[Dict[str, str]] = []
            if model in ("flash", "pro"):
                found = CommunitySourceFetcher.search(query)
                if found:
                    community, _ = NewsCredibilityFilter.filter_sources(self.gemma, found)

            context_parts = []
            tags = []
            if wiki_data:
                context_parts.append(f"Wikipedia Başlığı: {wiki_data['title']}\nKaynak metin:\n{wiki_data['extract']}")
                tags.append(wiki_data["source"])
            if community:
                context_parts.append(CommunitySourceFetcher.as_context(community))
                tags.append(" + ".join(sorted({"Reddit" if s["site"].startswith("Reddit") else "Stack Overflow"
                                               for s in community})))
            context_text = "\n\n".join(context_parts) or None
            source_tag = "gemma + " + " + ".join(tags) if tags else "gemma"

            answer = self.gemma.generate_response(query, context=context_text, think=think)
            footers = []
            if wiki_data:
                footers.append(TrustedSourceFetcher.source_footer(wiki_data))
            if community:
                footers.append(CommunitySourceFetcher.source_footer(community))
            if answer and footers:
                answer = answer.rstrip() + "\n\n" + "\n\n".join(footers)

            # Gemma hazır değilse veya hata verdiyse kaynak metinleri doğrudan kullan
            if not answer:
                if wiki_data and wiki_data.get("extract"):
                    answer = f"{wiki_data['extract']}\n\n" + "\n\n".join(footers)
                    source_tag = wiki_data['source']
                elif community:
                    answer = "\n\n".join(
                        f"▸ {s['site']}: {s['title']}\n{s['text']}" for s in community
                    ) + "\n\n" + CommunitySourceFetcher.source_footer(community)
                    source_tag = tags[-1]
                else:
                    answer = GEMMA_FAILED if self.gemma.ready else GEMMA_NEEDED
                    source_tag = "unknown"

            # Otomatik Öğrenme: Geçerli yanıtları hemen hafızaya kaydet ("Eğer bu soru sorulursa bu cevabı ver")
            learned = False
            if source_tag != "unknown":
                self.remember(query, answer, source_tag)
                learned = True

            # Gemma dosyaları inmemişse yanıtın en başına not (hafızaya notsuz kaydedildi)
            if learned and not self.gemma.ready:
                answer = f"{i18n.t(NO_GEMMA_NOTE)}\n\n{answer}"

            # Sohbet kaydını yap
            log("mehbur", answer, True, source=source_tag)

            return {
                "answer": answer,
                "is_online": True,
                "source": source_tag,
                "learned": learned,
            }

        # ─────────────────────────────────────
        # DURUM B: ÇEVRİMDAŞI MOD (OFFLINE)
        # ─────────────────────────────────────
        else:
            log("user", query, False)

            # Hafızadaki kayıtlı bilgileri semantik olarak ara
            match = self.memory.search_knowledge(query, lang=get_response_language())

            if match:
                # Hafızadan bulundu!
                answer = match["answer"]
                source_tag = f"hafıza ({match['source']})"

                log("mehbur", answer, False, source="memory")

                return {
                    "answer": answer,
                    "is_online": False,
                    "source": source_tag,
                    "learned": False,
                    "score": match["score"],
                    "matched_question": match["question"],
                }
            else:
                # Hafızada yok → Gemma internetsiz de cevap verebilir (kaynaksız olduğu için kaydedilmez)
                answer = self.gemma.generate_response(query, think=think)
                if answer:
                    answer = f"{answer}\n\n{i18n.t(OFFLINE_NOTE)}"
                    log("mehbur", answer, False, source="gemma")
                    return {"answer": answer, "is_online": False, "source": "gemma", "learned": False}
                offline_msg = (
                    "📡 **Şu anda çevrimdışısınız.**\n\n"
                    "Bu sorunun cevabı henüz yerel hafızamda kayıtlı değil. "
                    "İnternete bağlandığınızda bu soruyu tekrar sorarsanız, "
                    "güvenilir kaynaklardan araştırıp yanıtlayacak ve gelecekte çevrimdışı "
                    "kullanabilmeniz için hafızama otomatik olarak kaydedeceğim! 💡"
                )

                log("mehbur", offline_msg, False, source="offline_unknown")

                return {
                    "answer": offline_msg,
                    "is_online": False,
                    "source": "offline_unknown",
                    "learned": False,
                }


# ─────────────────────────────────────────────
# Bağımsız Test Modülü
# ─────────────────────────────────────────────
if __name__ == "__main__":
    import io
    import sys

    if sys.stdout.encoding != "utf-8":
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

    print("=" * 60)
    print("  MehburAI - Yapay Zeka Karar Motoru (AI Engine) Testi")
    print("=" * 60)

    ai = AIEngine()

    print(f"\n[Ağ Durumu]: {ai.network.status_text}")
    print(f"[Gemma]: {'hazır' if ai.gemma.ready else 'dosyaları eksik (yalnızca Wikipedia)'}")

    test_prompts = [
        "Merhaba MehburAI, nasılsın?",
        "Türkiye'nin başkenti neresidir?",
        "Albert Einstein kimdir?",
        "Teşekkür ederim harikasın",
    ]

    for p in test_prompts:
        print(f"\n💬 Kullanıcı: {p}")
        result = ai.process_query(p)
        print(f"🤖 MehburAI ({result['source']} | Online: {result['is_online']} | Öğrenildi: {result['learned']}):")
        print(f"   {result['answer']}")

    print("\n" + "=" * 60)
    print(f"  Toplam Hafıza Kaydı Sayısı: {ai.memory.get_memory_count()}")
    print("  ✅ AI Engine testi başarıyla tamamlandı!")
    print("=" * 60)
