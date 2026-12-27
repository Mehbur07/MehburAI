# MehburAI Gizlilik Politikası

**Son güncelleme:** 27 Aralık 2026

MehburAI, bilgisayarında çalışan bir masaüstü yapay zeka asistanıdır. Bu sayfa, uygulamanın hangi
verileri nerede sakladığını ve hangi durumlarda üçüncü taraf servislere veri gönderdiğini açıklar.

Kısaca: **Verilerin büyük bölümü senin bilgisayarında kalır. Geliştirici olarak sohbetlerini, hafızanı,
dosyalarını ya da kullanımını görmem, toplamam ve satmam.**

## 1. Hesap bilgileri

MehburAI artık hesap istemez: kayıt olmadan ve giriş yapmadan kullanılır.

Yalnızca **2.7 ve daha eski sürümler** e-posta ve şifreyle ya da Google ile giriş ister. O sürümlerde açılan
hesapların e-posta adresi ve tek yönlü şifrelenmiş (hash) şifresi [Supabase](https://supabase.com) üzerinde
durur. Hesabını sildirmek için bölüm 5'e bak.

## 2. Bilgisayarında kalan veriler

Aşağıdakiler yalnızca uygulamanın `data/` klasöründe, senin bilgisayarında saklanır ve geliştiriciye gönderilmez:

- Sohbetlerin ve mesaj geçmişin, "hafıza" (öğrenilen soru-cevaplar)
- Hatırlatıcıların ve alarmların
- Ayarların (tema, dil, ses seçimi vb.)
- Kamerayla ya da ekran görüntüsüyle aldığın görüntüler (kullanırsan)

Yapay zeka (Gemma) da bilgisayarının içinde çalışır: sohbete eklediğin dosyalar ve fotoğraflar ile kamera
kareleri cevap üretmek için hiçbir servise gönderilmez.

MehburAI artık API anahtarı istemez. Eski bir sürümde girdiğin Gemini anahtarı, yeni sürüm ilk açıldığında
bilgisayarından silinir.

Bu verileri silmek için uygulamayı kaldırıp `data/` klasörünü silmen yeterlidir.

## 3. Üçüncü taraf servislere giden veriler

MehburAI bazı özellikleri için dış servisleri kullanır. Bunlara **yalnızca ilgili özelliği kullandığında**
ve gerektiği kadar veri gider:

| Servis | Ne zaman | Gönderilen |
|---|---|---|
| Wikipedia, Reddit, Stack Overflow | Çevrim içiyken soru sorduğunda kaynak bulmak için; boştayken otomatik öğrenme açıksa (yalnızca Wikipedia) | Sorun ya da ondan çıkarılan arama sözcükleri; otomatik öğrenmede konu başlığı |
| Pollinations | "Bana ... çiz" dediğinde | Çizim isteğinin İngilizce tarifi (metin) |
| Microsoft (Edge sesleri) | Sesli yanıt seslendirilirken | Seslendirilecek yanıt metni |
| GitHub | Güncelleme denetimi; MehburAI'yi ve Gemma'nın motorunu indirme | Sürüm sorgusu / indirme isteği (IP adresin GitHub'a görünür) |
| Hugging Face | Gemma'nın model dosyalarını indirme (kurulumda ya da Ayarlar'dan) | İndirme isteği (IP adresin Hugging Face'e görünür) |
| Google Gemini, OpenAI, Anthropic | Yalnızca 2.7 ve daha eski sürümlerde, kendi anahtarını girdiysen | Sorun; Gemini'de ekli dosya ya da görüntü |
| Supabase / Google | Yalnızca 2.7 ve daha eski sürümlerde hesap işlemleri | Bkz. bölüm 1 |

Bu servislerin kendi gizlilik politikaları geçerlidir. Çevrim dışıyken uygulama bu servislere istek atmaz;
yerel hafızanı ve Gemma'yı kullanır.

## 4. Geliştirici ne toplar?

Hiçbir şey. Uygulamada kullanımını izleyen, analiz eden ya da geliştiriciye veri gönderen bir
analitik/telemetri bileşeni yoktur. Verilerini üçüncü kişilere satmam ya da reklam amacıyla paylaşmam.

## 5. Hesabını ve verilerini silme

- Yerel verilerini silmek için bölüm 2'ye bak.
- Eski bir sürümde açtığın hesabın (e-posta kaydının) Supabase'ten silinmesini istersen aşağıdaki iletişim yolundan yaz.

## 6. Çocuklar

MehburAI 13 yaşın altındaki çocuklara yönelik değildir ve bilerek onların verisini toplamaz.

## 7. Değişiklikler

Bu politika zaman zaman güncellenebilir. Güncel hâli her zaman bu sayfadadır; "Son güncelleme" tarihine bak.

## 8. İletişim

Sorular ve talepler için GitHub'da bir kayıt aç: <https://github.com/Mehbur07/MehburAI/issues>

Geliştirici: Mehbur07 (Mehmet Burak ŞAHİN)
