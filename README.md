# ⚡ MehburAI — Hibrit Çevrim İçi & Çevrim Dışı Masaüstü Yapay Zeka

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-00F0FF?style=for-the-badge&logo=python&logoColor=black" alt="Python Version" />
  <img src="https://img.shields.io/badge/GUI-CustomTkinter-008B99?style=for-the-badge" alt="CustomTkinter" />
  <img src="https://img.shields.io/badge/AI-Gemma_4_(yerel)-FF3366?style=for-the-badge&logo=google" alt="Gemma" />
  <img src="https://img.shields.io/badge/Theme-Neon_Cyan_%26_Black-07070B?style=for-the-badge" alt="Neon Theme" />
  <img src="https://img.shields.io/badge/License-MIT-00FF88?style=for-the-badge" alt="License" />
</p>

**MehburAI**, bilgisayarının içinde çalışan **Gemma** (Google'ın açık yapay zeka modeli) ile soruları yanıtlayan modern bir masaüstü yapay zeka asistanıdır. **API anahtarı ve hesap istemez.** Çevrim içiyken güvenilir kaynaklara (Wikipedia, Reddit, Stack Overflow) bakıp cevabı yerel hafızasına kaydeder; çevrim dışıyken **Türkçe Morfolojik Semantik Benzerlik Motoru** ile hafızasındaki bilgiyi getirir, hafızada yoksa Gemma kendi bilgisiyle cevaplar.

---

## 🌟 Temel Özellikler

- 🧠 **Yerel Yapay Zeka (Gemma):** Kurulumda Gemma otomatik olarak MehburAI klasörünün içine (`data/gemma/`) iner; bağlantı koparsa kaldığı yerden devam eder, her dosyanın parmak izi (sha256) kontrol edilir. 6 GB+ ekran kartı ya da 16 GB RAM varsa büyük model (E4B, ~5,2 GB), yoksa küçük model (E2B, ~3,4 GB) seçilir. Ekran kartı uygun değilse işlemciyle çalışır. 10 dakika soru gelmezse kapanıp belleği boşaltır. **Pro** modelinde cevaptan önce düşünür.
- 🌐 **Sıfır Gecikmeli Ağ Algılama:** Cloudflare (`1.1.1.1`) DNS socket kontrolü ile gerçek zamanlı canlı bağlantı durumu (`🟢 Çevrimiçi` / `🔴 Çevrimdışı`).
- 🧠 **Öğrenen Kalıcı Bellek (SQLite):** Çevrim içiyken sorulan her soru ve cevabı hafızaya kaydeder (*"Eğer bu soru sorulursa bu cevabı ver"*).
- 🔍 **Türkçe Semantik Eşleme:** Soru farklı kelimeler veya eklerle sorulsa bile (Karakter N-Gram + Kök Jaccard + Token Kosinüs Benzerliği) hafızadaki doğru cevabı bulur.
- ⚡ **Neon Cyan & Siyah Masaüstü Arayüzü:** CustomTkinter ile donmayan asenkron arka plan thread mimarisi.
- 🔢 **Yerel Matematik:** Aritmetik sorular ("125 çarpı 8 kaç eder", "2+2", "(3+5)/2") Gemma'ya hiç sorulmadan, çevrimdışı da çalışan yerel bir çözücüyle anında ve hatasız yanıtlanır. Sembol (`+ - * / % **`) ve Türkçe işlem sözcükleri (artı/eksi/çarpı/bölü/mod/üzeri, "kaç eder"/"nedir") tanınır; `eval()` kullanmaz, yalnızca aritmetik düğümlere izin veren bir `ast` beyaz listesiyle güvenli şekilde hesaplar.
- 💻 **Gerçek Bilgisayar Erişimi:** Sadece sabit birkaç uygulama değil — *herhangi bir programı* adından bulup açar (Spotify, Word, Chrome, Ayarlar, Kamera…), klasör açar, dosya arar, klasör/dosya oluşturur, **ses / parlaklık** ayarlar, ekranı kilitler, uyku moduna alır, **ekran görüntüsü** alır ve (onaylı, iptal edilebilir) **kapatma / yeniden başlatma** komutlarını çalıştırır.
- 🤬 **Yazım Hatası Toleranslı Küfür Filtresi:** `orospo`, `aptl`, `çomarr` gibi bilerek/yanlışlıkla bozuk yazılmış hakaretleri de yakalar; `solak`, `yürek`, `sülük` gibi masum kelimelere bulaşmaz.
- 💬 **Sohbetler (her biri kendi geçmişi + ruh hali):** Sohbet sekmesinin solunda sohbet listesi, **➕ Yeni Sohbet** ve neon kırmızı **🗑 Bu Sohbeti Sil**. Her sohbet ayrı bir konuşma; mesajları ve "ruh hali" birbirinden bağımsız.
- 😤 **Sohbete Özel Üslup — Küfüre Misilleme:** Bir sohbette ilk kez küfür edilince MehburAI *"Sana böyle laflar yakışıyor mu?"* der. **"yakışıyor"** dersen *"O zaman bana da yakışıyor…"* deyip o sohbette sertleşir: artık küfre *"asıl sen / asıl ben"* ile karşılık verir (*"senin ben ananı s…"* → *"Asıl ben senin ananı sikeyim."*, *"oç'sun"* → *"Asıl sen oçsun."*, isim takmalarda Türkçe ünlü uyumlu ek) ve normal yanıtların sonuna sivri bir kuyruk ekler. **"yakışmıyor"** dersen sohbet normale döner. Sohbet listesinde ruh hali ikonlanır (⚠️ kızgın · 😠 kaba). Diğer sohbetler ve sesli sohbet bundan etkilenmez.
- ⌨️ **Harf Harf Yazma Animasyonu:** MehburAI yanıtları tek seferde değil, daktilo efektiyle yazılır (`Theme.TYPEWRITER_MS` — `0` yaparsan anında).
- 🎨 **Uygulama Logosu:** `assets/logo.png` — pencere/görev çubuğu ikonu, üst bar logosu ve sistem tepsisi ikonu bu görseli kullanır (`logo.ico` çok boyutlu olarak otomatik üretilir). Hazır bir neon logo `assets/make_logo.py` ile üretilir; kendi görselini istersen doğrudan `assets/logo.png` üzerine yaz.
- 🖥️ **Arka Planda Çalışma:** Pencereyi kapatsan bile MehburAI **sistem tepsisinde** çalışmaya devam eder; istenirse **Windows açılışında otomatik başlar** (Ayarlar > 🖥️ Arka Planda Çalışma).
- 🧠 **Boşta Otomatik Öğrenme:** MehburAI açıkken sen bir süre soru sormazsan arka planda Wikipedia'dan yeni konular öğrenip hafızaya yazar. **Ürünlerde** (telefon, konsol, işlemci…) özellikleri ve eleştirmen/basın değerlendirmesini yine Wikipedia madde bölümlerinden (gerekirse İngilizce maddeden) çeker — normal sorularda da ürün algılanırsa aynısı yapılır. Ayarlar > 🧠 Otomatik Öğrenme'den kapatılabilir.
- 🔔 **Güncelleme Uyarısı:** MehburAI açılınca (ve açık kaldıkça 6 saatte bir) GitHub'daki en yeni sürüm numarasına bakar; bu bilgisayardakinden yeniyse pencerenin altında *"Uyarı: Yeni sürüm yayınlandı. Eğer yeni sürümü yüklemek istiyorsanız bu bağlantıya tıklayın: <GitHub bağlantısı>"* şeridi çıkar (bağlantı tıklanabilir, ✕ ile kapanır). Önce GitHub *Releases*'in son etiketine (`v1.5` gibi), yayın yoksa depodaki `config.py > APP_VERSION`'a bakılır (`updater.py`, adresler `config.GITHUB_REPO` / `UPDATE_PAGE_URL`). Depo herkese açık olduğu için denetim her bilgisayarda çalışır; indirme bağlantısının dolu olması için GitHub'da bir *Release* yayınlanmış olmalıdır.
- 🧪 **Ağ Testi (Ayarlar):** *Bağlantıyı Şimdi Test Et* Cloudflare (1.1.1.1) ve Google (8.8.8.8) hedeflerini paralel dener; biri açıksa internet var sayılır ve her hedefin gecikmesi listelenir.
- 🎨 **Görsel çizme:** *"Bana mutlu bir aile çiz"* dediğinde isteğini Gemma kısa bir İngilizce tarife çevirir, resmi ücretsiz ve anahtarsız **Pollinations** servisi çizer (yalnızca bu tarif gönderilir, internet gerekir). Resim sohbet balonuna küçük bir önizleme olarak eklenir; tıklayınca büyük hali açılır. Fotoğraf *düzenleme* yoktur.
- 🎨 **Renk Ayarı:** Ayarlar > 🎨 Görünüm'den vurgu rengi ve arka plan tonu (hazır renkler ya da özel renk) seçilir, önizlenir; 'Uygula' uygulamayı yeni renklerle yeniden başlatır.
- 🎤 **Bas-Konuş:** Sohbet kutusundaki mikrofon butonuna basıp konuş; konuşman yazıya çevrilip gönderilir (tekrar basınca durur). 'Hey Mehbur' uyandırma dinlemesi Ayarlar > Sesli Sohbet'ten ayrıca açılır.
- 📞 **JARVIS Görüşmesi:** Sohbet kutusundaki telefon butonuna basınca tam ekran JARVIS açılır ve eller serbest sesli görüşme başlar: "Emrinizdeyim efendim" der, sen konuşursun, cevabı seslendirir, tekrar dinler ('Hey Mehbur' demek gerekmez). JARVIS ekranında üç düğme var: **✕ Kapat** (görüşmeyi anında bitirir, o an cevap üretiliyor/seslendiriliyorsa yarıda keser), **🎤/🔇** (kendi sesini görüşmeden çıkmadan aç/kapa — kapalıyken "🔇 Mikrofon kapalı" yazar, dinlemeye geçmez), **📷** (kapalı başlar — açmadan "kafama ne yakışır" / "elimde ne var" gibi kamera soruları yanıtlanmaz, 📷'ye basınca kamera anlık görüntüyle yanıtlar). Ayrıca "görüşmeyi bitir" / "görüşürüz" demek, ESC'ye basmak ya da ekrana tıklamak da bitirir; 3 tur art arda konuşulmazsa kendiliğinden kapanır. 🎤 sohbet kutusundaki buton eskisi gibi sesli mesaj (bas-konuş) içindir.
- ⏭ **Atla / 📋 Kopyala:** MehburAI'nin harf harf yazdığı her cevabın üstünde **⏭ Atla** (yazma animasyonunu anında bitirip tam metni gösterir) ve altında **📋 Kopyala** (cevabın tam metnini panoya kopyalar, 1.5 sn "✅ Kopyalandı" gösterir) düğmeleri var.
- 📦 **Kurulum (`MehburAI.Setup.exe`):** `build_exe.bat` tek dosyalık Setup üretir. Herhangi bir Windows bilgisayarda çalıştırınca (Python gerekmez) `%APPDATA%\MehburAI` altına kurar, masaüstüne kısayol koyar. Türkçe ses modeli ve tüm kütüphaneler dahildir. Pakete/kaynağa/GitHub'a hassas bilgi girmediğini `scan_secrets.py` her derlemede (kaynak, paket, .exe içi) ve her commit'te (`hooks/pre-commit`, kurmak için `install_hooks.bat`) otomatik kontrol eder.
- ⬇️ **İndirme (çevrimiçi kurucu):** [Releases](https://github.com/Mehbur07/MehburAI/releases/latest) sayfasındaki **`MehburAI.zip`** yalnızca küçük `MehburAI.Setup.exe` içerir. Onu çalıştırınca uygulamanın tüm dosyaları (`MehburAI-payload.zip`, ~140 MB) GitHub'dan otomatik indirilip kurulur, ardından Gemma (~3,4-5,2 GB) indirilir (internet gerekir). Gemma yarım kalırsa MehburAI yine açılır; Ayarlar > *Gemma'yı İndir* kaldığı yerden devam eder. Yeni sürüm yayınlarken `build_exe.bat` sonrası `dist\MehburAI.zip` ve `dist\MehburAI-payload.zip` dosyalarını aynı Release'e yükle (`gh release create vX.Y dist\MehburAI.zip dist\MehburAI-payload.zip`).
- 🎙️ **Sesli Sohbet (yalnız bilgisayarda):** Ayarlardan `🎙️ Sesli Sohbet` açılınca — ya da sohbet kutusundaki 🎤 mikrofon butonuna tıklayınca — MehburAI bilgisayarın mikrofonunu dinler. Yalnızca **"Hey Mehbur"** dediğinde *"Emrinizdeyim efendim"* der (doğal Türkçe ses — Emel/Ahmet, `edge-tts`) ve komutunu bekler; yanıtı sesli verir. Yalın **"Mehbur"** artık TEK BAŞINA uyandırmaz — rastgele konuşmadaki benzer kelimelerle (mecbur, mahmut, mehmet…) karışıp yanlış tetiklenmeyi azaltmak için. Konuşma tanıma **tamamen çevrimdışı** (`vosk`, ~35 MB Türkçe model ilk açılışta iner), yanlış duyulan "Hey Mehbur" biçimlerini (hey melbur, he mecbur…) de anlar. Sohbet kutusundaki tüm yetenekler geçerli — *"Hey Mehbur bilgisayarı kapat"*, *"Hey Mehbur ekran görüntüsü al"* vb.
- 🟦 **JARVIS Ekranı:** Sesli sohbet açıkken uyandırma sözcüğü söylenince Iron Man tarzı **tam ekran dönen nokta küresi** açılır (ana pencere tepside gizli olsa bile). Boşta/yanıt: **neon cyan** • komut dinlerken: **koyu sarı** • hata: **neon kırmızı**. İş bitince kendiliğinden kaybolur, ESC ile kapanır. Ayarlardan kapatılabilir.
- 👁️ **Kamera + Görsel Anlama:** *"Kafama hangi tıraş yakışır?"* dediğinde web kameradan bir kare alır, Gemma'nın görsel anlama yeteneğiyle yüz/kafa şeklini değerlendirip bir saç/tıraş modeli önerir (*"Size buzz cut çok yakışır efendim..."*). *"Elimde ne var?"* dediğinde eldeki nesneyi tanımaya, mümkünse marka/modelini tahmin etmeye çalışır. GUI sohbeti ve yerel sesli sohbette aynı şekilde çalışır. Görüntü bilgisayardan dışarı çıkmaz. Gemma + kamera + OpenCV gerektirir; internet gerekmez.
- 🖼️ **Fotoğrafa Soru Sorma:** ➕ butonuyla bir fotoğraf ekleyip *"bunda ne var?"* diye sorabilirsin; Gemma fotoğrafa bilgisayarının içinde bakar, fotoğraf hiçbir yere gönderilmez.
- ➕ **Dosya Ekleme:** Sohbet kutusundaki ➕ butonuyla bir metin dosyası (`.txt`, `.md`, `.csv`, `.json`, kod dosyaları…) ekleyip içeriği hakkında soru sorabilirsin — *"gta5hilekodları.txt'deki hileler ne işe yarar?"* MehburAI dosyayı okuyup Gemma ile yalnızca o içeriğe dayanarak yanıtlar; dosya bilgisayardan dışarı çıkmaz.
- 🌐 **Wikipedia (güvenilir kaynak):** Yanıtlar maddenin yalnızca ilk cümlesi değil; girişi ve önemli bölümleri (~3 bin karakter) derlenir, madde daha uzunsa en alta *"📖 Daha fazlasını okumak için: <Wikipedia bağlantısı>"* eklenir (sohbette tıklanabilir). Gemma henüz inmemişken bu derleme doğrudan gösterilir. **Flash** ve **Pro** modelleri Reddit'e (teknik sorularda Stack Overflow'a) da bakar; bu gönderiler önce yalan haber süzgecinden geçer. **Flash-Lite** yalnızca Wikipedia kullanır.
- 😈 **Özel İsim Yanıtı:** *"Adın ne?"*, *"Kimsin?"* gibi sorulara *"Merhaba, ben MehburAI dünyayı ele geçireceğim"* şeklinde özel yanıt verir.
- 🔑 **API Anahtarı Yok:** Eski sürümde girdiğin Gemini anahtarı artık kullanılmaz; MehburAI ilk açılışta onu bilgisayarından siler.
- 🔢 **Sürüm Numarası:** Üst bardaki rozet MehburAI'nin sürümünü gösterir (`config.APP_VERSION`) — her yeni özellikte artar.

---

## 🚀 Hızlı Başlangıç (Tek Tıkla Otomatik Kurulum)

### 0. Yöntem: `MehburAI.Setup.exe` ile (Python kurulumu gerektirmez, önerilen)
[Releases](https://github.com/Mehbur07/MehburAI/releases/latest) sayfasındaki **`MehburAI.zip`**
dosyasını indir ve aç — içinde yalnızca küçük `MehburAI.Setup.exe` var. Onu çalıştırınca
uygulamanın tüm dosyalarını GitHub'dan otomatik indirip `%APPDATA%\MehburAI` altına kurar,
masaüstüne kısayol koyar, Gemma'yı indirir ve başlatır (internet ve yaklaşık 7 GB boş yer
gerekir). Zaten kuruluysa aynı kurucu günceller; `data/` klasörü (ayarlar/hafıza) korunur.

> ⚠️ **"Windows bilgisayarınızı korudu" / SmartScreen uyarısı beklenen bir şeydir** — MehburAI
> ücretli bir kod imzalama sertifikasıyla imzalı değil (açık kaynak, bireysel bir proje),
> bu yüzden Windows tanımadığı her imzasız `.exe` için bu uyarıyı gösterir. **Daha fazla bilgi
> → Yine de çalıştır** ile devam edebilirsin; kaynak kod bu depoda açık, `scan_secrets.py` her
> derlemede taranır.
>
> **Kurulumdan SONRA uygulama aniden kayboluyorsa / `%APPDATA%\MehburAI` klasörü siliniyorsa**,
> ya da `MehburAI.Setup.exe`'yi çalıştırmaya çalışınca **"Dosya virüslü olduğundan veya
> istenmeyebilecek yazılım içerdiğinden işlem başarılı bir şekilde tamamlanamadı"** hatası
> çıkıyorsa, bunu MehburAI'nin kendisi yapmıyor — Windows Defender (ya da başka bir antivirüs)
> PyInstaller ile derlenmiş imzasız `.exe`'leri, özellikle "küçük bir kurucu dosyaları
> internetten indirip çalıştırıyor" davranışı yüzünden **yanlışlıkla** (false positive) truva
> atı/indirici gibi algılayıp anında siliyor/engelliyor. Bunu düzeltmek için:
> 1. **Windows Güvenliği → Virüs ve tehdit koruması → Koruma geçmişi**'nden neyin
>    kaldırıldığını gör; istersen **Geri Yükle**'ye bas.
> 2. Yeniden **indirmeden/kurmadan önce** **Virüs ve tehdit koruması ayarları → İstisnaları
>    yönet**'ten `%APPDATA%\MehburAI` klasörünü ve indireceğin `MehburAI.Setup.exe` dosyasını
>    istisnaya ekle — "geri yükle" ekranı bile çıkmıyorsa (dosya indirilir indirilmez
>    siliniyorsa) tek çözüm budur.
> 3. Hâlâ engelleniyorsa dosyayı [Microsoft'a yanlış pozitif olarak bildirebilirsin](https://www.microsoft.com/en-us/wdsi/filesubmission)
>    — bu, o dosya için Windows'un genelindeki uyarıyı zamanla kaldırır.

### 1. Yöntem: `Setup_and_Run.bat` ile (Kaynaktan çalıştır — geliştirici modu)
Projeyi indirdikten sonra klasör içindeki **`Setup_and_Run.bat`** dosyasına çift tıklayın. 
* Otomatik olarak tüm kütüphaneleri kurar,
* Masaüstünüze `MehburAI` kısayolunu oluşturur,
* Yapay zekayı anında başlatır.

### 2. Yöntem: Manuel Terminal ile
```powershell
# 1. Projeyi klonlayın
git clone https://github.com/Mehbur07/MehburAI.git
cd MehburAI

# 2. Gerekli kütüphaneleri yükleyin
pip install -r requirements.txt

# 3. MehburAI'yi çalıştırın
python run_mehbur.py
```

---

## 📁 Proje Mimarisi

```
MehburAI/
├── config.py             # Neon Cyan tema sabitleri & ayar yöneticisi
├── network_manager.py    # Cloudflare 1.1.1.1 anlık ağ izleyici
├── memory_engine.py      # SQLite + Türkçe Morfolojik Semantik Bellek
├── ai_engine.py          # Wikipedia/Reddit araştırması + Karar Motoru + Küfür Filtresi
├── gemma_service.py      # 🧠 Gemma'yı açar/kapatır ve soruları ona sorar (llama.cpp)
├── gemma_files.py        # ⬇️ Gemma dosyalarını indirir ve kontrol eder
├── system_tools.py       # Program açma, dosya/klasör, ses/parlaklık, kilit/uyku, ekran görüntüsü, güç
├── security_guard.py     # 👁️ Kamera yakalama (görsel anlama için)
├── voice_engine.py       # 🎙️ Sesli sohbet: "Hey Mehbur" uyandırma sözcüğü + Vosk STT + edge-tts
├── jarvis_overlay.py     # 🟦 JARVIS tam ekran nokta küresi (tkinter Canvas animasyonu)
├── background.py         # 🛡️ Otomatik başlatma (Başlangıç kısayolu) + tek örnek kilidi
├── gui_app.py            # CustomTkinter Neon Cyan & Siyah Masaüstü GUI
├── assets/
│   ├── logo.png          # 🎨 Uygulama logosu (kendi görselinle değiştirebilirsin)
│   └── make_logo.py      # Hazır neon logo üreteci (PIL)
├── requirements.txt      # Bağımlılıklar
├── run_mehbur.py         # Ana başlatıcı
├── Setup_and_Run.bat     # Tek tıkla otomatik kurucu & başlatıcı (kaynaktan)
├── build_exe.bat         # 🖥️ .exe'ye paketler + %LOCALAPPDATA%'a kurar (PyInstaller)
├── MehburAI.spec         # PyInstaller derleme tarifi
└── data/
    ├── gemma/            # 🧠 Gemma dosyaları (kurulumda iner, git'e girmez)
    └── mehbur_memory.db  # Kalıcı SQLite bellek veritabanı
```

---

## 📄 Lisans
Bu proje **MIT** lisansı altında geliştirilmiştir. Kurulumda inen parçaların lisansları: Gemma 4 — Apache-2.0 (Google), llama.cpp — MIT.
Geliştirici: **[Mehbur07 (Mehmet Burak ŞAHİN)](https://mehbur07.com)**

[Gizlilik Politikası](PRIVACY.md) · [Kullanım Şartları](TERMS.md)
