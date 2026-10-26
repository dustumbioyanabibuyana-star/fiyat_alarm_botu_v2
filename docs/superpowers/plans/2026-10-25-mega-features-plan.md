# Fiyat Alarm Botu - Mega Özellikler (Faz 2 & Faz 3) Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fiyat Alarm Botu'na interaktif Telegram butonları, fiyat hatası / ATL algılama zekası, 3 yeni oyuncu mağazası (Gaming.gen.tr, Tebilon, Sinerji), Discord webhook desteği ve yerel FastAPI web paneli kazandırmak.

**Architecture:** Modüler mimari; ana asenkron tarama döngüsünü (70s) hiçbir şekilde yavaşlatmadan, callback dinleyicisi, analitik algoritmalar, yeni `BaseScraper` alt sınıfları, asenkron Discord webhook ve bağımsız arka plan FastAPI web paneli entegrasyonu.

**Tech Stack:** Python 3.10+, SQLite (WAL modu), `curl_cffi`, `requests`, `matplotlib`, `fastapi`, `uvicorn`, `jinja2`, Telegram Bot API (Inline Keyboards & Callback Queries), Discord Webhook API.

**Spec:** [docs/superpowers/specs/2026-10-25-mega-features-design.md](file:///C:/Users/Abrex/Documents/fiyat_alarm_botu/docs/superpowers/specs/2026-10-25-mega-features-design.md)

## Global Constraints

- Python 3.10+ ve Python 3.14 uyumluluğu korunmalıdır.
- Ana tarama döngüsü asla bloklanmamalı; tüm I/O (Discord, web paneli, grafik üretimi) asenkron veya thread havuzunda çalışmalıdır.
- Mevcut 170 birim testin tamamı her görev sonrası geçmeye devam etmelidir.
- Mağaza ayrıştırıcıları `BaseScraper` sınıfından türetilmeli ve `ParsedProduct` döndürmelidir.
- Kod tabanındaki UTF-8 ve Türkçe karakter uyumluluğu bozulmamalıdır.

## Review Focus

- Callback queries (buton tıklamaları) yanıtlanırken Telegram 30 saniye sonra "zaman aşımı" hatası vermemeli (`answerCallbackQuery` anında çağrılmalıdır).
- Fiyat hatası dedektörü normal indirimleri (%10-25) fiyat hatası sanıp yanlış siren çalmamalıdır (sadece %50+ ve 2.500 TL+ düşüşlerde tetiklenmeli).
- Yeni eklenen mağazalar (Gaming.gen.tr, Tebilon, Sinerji) bot engeli veya TLS hatası almamalı, `curl_cffi` Chrome 124 impersonation kullanmalıdır.
- Çapraz mağaza kıyaslaması farklı ürünleri (örn. 5070 ile 5080) aynı sanıp yanlış kıyaslama yapmamalıdır.
- FastAPI web paneli arka planda çalışırken ana bot sürecini durdurmamalı veya veritabanı kilitlenmesine (database locked) sebep olmamalıdır (WAL modu devrededir).

---

### Task 1: Telegram Zengin Deneyimi & İnteraktif Butonlar (Inline Keyboards & `/firsatlar`)

**Files:**
- Modify: `database.py:120-180`
- Modify: `notifier.py:80-160`
- Modify: `telegram_bot.py:60-150`
- Test: `tests/test_telegram_interactive_buttons.py`

- [x] **Step 1:** `tests/test_telegram_interactive_buttons.py` dosyasını oluştur: inline buton JSON yapısını, callback query işleme mantığını ve `/firsatlar` sorgusunu test et.
- [x] **Step 2:** Testi çalıştır ve başarısız olduğunu gör (Red).
- [x] **Step 3:** `database.py` içine `get_top_discounts(limit=10, hours=24)` ve `mute_product(product_id: int)` fonksiyonlarını ekle.
- [x] **Step 4:** `notifier.py` içine inline keyboard markup üreteci ekle (`[🛒 Mağazaya Git]`, `[📊 Fiyat Grafiği]`, `[🔕 Sustur]`).
- [x] **Step 5:** `telegram_bot.py` içine `process_callback_query()` fonksiyonunu ekle; `chart:<id>` geldiğinde grafiği üretip `send_photo` ile atsın, `mute:<id>` geldiğinde ürünü sessize alıp onay mesajı göstersin; `/firsatlar` komutunu dinleyip son 24 saatin en iyi 10 indirimini listelesin.
- [x] **Step 6:** `pytest tests/test_telegram_interactive_buttons.py` çalıştır ve geçtiğini doğrula (Green).
- [x] **Step 7:** Commit: `feat(telegram): add interactive inline buttons, callbacks, /firsatlar command, and product muting`.

---

### Task 2: Fiyat Algılama Zekası (Fiyat Hatası Dedektörü, ATL Rozeti & Çapraz Mağaza Kıyaslaması)

**Files:**
- Modify: `database.py:200-260`
- Modify: `notifier.py:150-230`
- Modify: `main.py:815-895`
- Test: `tests/test_price_intelligence.py`

- [x] **Step 1:** `tests/test_price_intelligence.py` dosyasını yaz: Fiyat hatası (%50+ ve 2500 TL+), ATL rozeti ve çapraz mağaza model eşleştirme testleri.
- [x] **Step 2:** Testi çalıştır ve başarısız olduğunu gör (Red).
- [x] **Step 3:** `database.py` içine `find_cross_store_prices(title: str, current_store: str)` metodunu ekle (başlıktan anahtar kelimeleri çıkarıp diğer mağazalardaki muadil ürünlerin son fiyatlarını döndürür).
- [x] **Step 4:** `notifier.py` bildirim şablonlarını güncelle:
  - Eğer `is_price_glitch` ise `🚨 [OLASI FİYAT HATASI / ACİL KUPON İHTİMALİ]` başlığı bas.
  - Eğer `is_all_time_low` ise `🔥 TÜM ZAMANLARIN EN DİP FİYATI (ATL)` rozeti ekle.
  - Eğer diğer mağazalarda fiyat bulunduysa `💡 Piyasa: MağazaA: X TL | MağazaB: Y TL` satırını ekle.
- [x] **Step 5:** `main.py` içinde fiyat düşüşü anında bu üç zeka filtresini hesaplayıp bildirim göndericiye parametre olarak aktar.
- [x] **Step 6:** `pytest tests/test_price_intelligence.py` çalıştır ve doğrula (Green).
- [x] **Step 7:** Commit: `feat(intelligence): add price glitch alert, all-time-low badge, and cross-store matcher`.

---

### Task 3: Mağaza Yelpazesini Genişletme (Gaming.gen.tr, Tebilon, Sinerji)

**Files:**
- Create: `scrapers/gaming_gen.py`
- Create: `scrapers/tebilon.py`
- Create: `scrapers/sinerji.py`
- Modify: `scrapers/__init__.py`
- Modify: `main.py:375-390, 495-515`
- Modify: `telegram_bot.py:45-56`
- Test: `tests/test_new_scrapers.py`

- [x] **Step 1:** `tests/test_new_scrapers.py` dosyasını yaz: Gaming.gen.tr, Tebilon ve Sinerji için kategori kartı ve ürün detay sayfası HTML örnekleriyle testler hazırla.
- [x] **Step 2:** Testi çalıştır ve başarısız olduğunu gör (Red).
- [x] **Step 3:** `scrapers/gaming_gen.py` modülünü yaz (WooCommerce / Custom Theme ayrıştırıcısı).
- [x] **Step 4:** `scrapers/tebilon.py` modülünü yaz (T-Soft altyapısı, `.productItem`, fiyat ve sepet indirimleri).
- [x] **Step 5:** `scrapers/sinerji.py` modülünü yaz (Sinerji Bilgisayar ürün ve liste ayrıştırıcısı).
- [x] **Step 6:** `scrapers/__init__.py` içine yeni sınıfları dahil et.
- [x] **Step 7:** `main.py` içinde `get_scraper_for_url` ve `domain_semaphores` eşleşmelerine bu 3 mağazayı ekle (`concurrency: 3`).
- [x] **Step 8:** `telegram_bot.py` içindeki `SUPPORTED_DOMAINS` listesine `gaming.gen.tr`, `tebilon.com`, `sinerji.gen.tr` ve eksik olan `itopya.com` ekle.
- [x] **Step 9:** `pytest tests/test_new_scrapers.py` çalıştır ve geçtiğini doğrula (Green).
- [x] **Step 10:** Commit: `feat(scrapers): add Gaming.gen.tr, Tebilon, and Sinerji store scrapers`.

---

### Task 4: Çoklu Kanal Bildirimi (Discord Webhook Entegrasyonu)

**Files:**
- Create: `discord_notifier.py`
- Modify: `config.yaml:1-30`
- Modify: `config.example.yaml:1-30`
- Modify: `main.py:385-400, 880-920`
- Test: `tests/test_discord_notifier.py`

- [x] **Step 1:** `tests/test_discord_notifier.py` dosyasını yaz: Discord Embed formatlama, HTTP webhook gönderimi ve hata durumları testi.
- [x] **Step 2:** Testi çalıştır ve başarısız olduğunu gör (Red).
- [x] **Step 3:** `discord_notifier.py` modülünü oluştur: Fiyat düşüşü, stok bildirimi ve fiyat hatası için zengin Discord Embed mesajları üretsin.
- [x] **Step 4:** `config.yaml` ve `config.example.yaml` içine `discord: { webhook_url: "", enabled: false }` ayarlarını ekle.
- [x] **Step 5:** `main.py` içinde `discord_notifier` nesnesini başlat ve bildirim tetiklendiğinde `TelegramNotifier` ile eş zamanlı olarak çağır.
- [x] **Step 6:** `pytest tests/test_discord_notifier.py` çalıştır ve doğrula (Green).
- [x] **Step 7:** Commit: `feat(discord): add Discord webhook embed notifications`.

---

### Task 5: Hafif Yerel Web Paneli (FastAPI Dashboard)

**Files:**
- Create: `web_dashboard.py`
- Create: `templates/dashboard.html`
- Modify: `requirements.txt`
- Modify: `main.py` (opsiyonel background thread başlatıcı)
- Test: `tests/test_web_dashboard.py`

- [x] **Step 1:** `requirements.txt` dosyasına `fastapi>=0.110.0`, `uvicorn>=0.28.0`, `jinja2>=3.1.0` kütüphanelerini ekle ve sanal ortama kur.
- [x] **Step 2:** `tests/test_web_dashboard.py` test dosyasını yaz: `/`, `/api/products`, `/api/stats`, `/api/add` endpoint testleri.
- [x] **Step 3:** `templates/dashboard.html` dosyasını oluştur: Tailwind CSS, karanlık tema, canlı bot istatistikleri, ürün arama/filtreleme tablosu ve fiyat grafiği modalı içeren modern arayüz.
- [x] **Step 4:** `web_dashboard.py` FastAPI uygulamasını yaz: SQLite veritabanından ürünleri çeken, grafik oluşturan ve API sunan backend servisi.
- [x] **Step 5:** `main.py` içinde `config.yaml`'daki `web_dashboard.enabled: true` ayarına göre dashboard'u arka plan daemon thread olarak başlat.
- [x] **Step 6:** `pytest tests/test_web_dashboard.py` çalıştır ve testlerin geçtiğini gör (Green).
- [x] **Step 7:** Commit: `feat(dashboard): add lightweight local FastAPI web dashboard`.

---

### Task 6: Tam Regresyon Testi, Eşitleme & Canlıya Alma

**Files:**
- Test: Tüm `tests/` dizini
- Workspace Sync: `c:\Users\Abrex\Documents\Yapı Nişi v2\fiyat_alarm_botu\`
- Git: `origin/master` push

- [x] **Step 1:** Tüm test paketini çalıştır: `pytest tests/` (170 + yeni testler, 202 testin tamamı yeşil olmalı).
- [x] **Step 2:** Değiştirilen tüm dosyaları workspace kopyasına (`c:\Users\Abrex\Documents\Yapı Nişi v2\fiyat_alarm_botu\`) eşitle.
- [x] **Step 3:** Git durumu kontrol et, `git commit` ve `git push origin master` gerçekleştir.
- [x] **Step 4:** Canlı çalışan botun loglarını incele, Hot-reload ile yeni motorun sorunsuz başladığını teyit et.
