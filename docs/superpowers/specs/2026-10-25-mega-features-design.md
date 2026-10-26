# Fiyat Alarm Botu - Mega Özellikler Tasarım Dokümanı (Design Spec)

**Tarih:** 2026-10-25  
**Kapsam:** 4 Ana Geliştirme Paketi (Paket 1, 2, 3, 4)  
**Hedef Kitle:** Donanım ve e-ticaret fırsat avcıları; piyasadaki tüm Türk oyuncu mağazalarını kapsayan profesyonel alarm ve analitik sistemi.

---

## 1. Amaç ve Vizyon (Intent & The Why)
Bot şu an yüksek hızlı bir asenkron tarama motoruna (70 saniyede ~2.700 ürün) ve SQLite tabanlı fiyat hafızasına sahiptir. Ancak:
1. Bildirimler yalnızca düz metin ve link içermekte; grafik inceleme veya ürünü susturma gibi işlemler için manuel komut yazmak gerekmektedir.
2. Türkiye'deki en sıcak hazır sistem ve donanım kampanyalarını yapan 3 dev mağaza (**Gaming.gen.tr, Tebilon, Sinerji**) henüz kapsam dışındadır.
3. İndirimin gerçek bir "fırsat" mı yoksa şişirilmiş fiyat mı olduğu veya sistemik bir fiyat hatası (price bug) olup olmadığı otomatik etiketlenmemektedir.
4. Yalnızca Telegram üzerinden çalışmakta; Discord toplulukları veya web üzerinden kontrol edilememektedir.

Bu tasarım, botu Türkiye'nin en gelişmiş, çok kanallı ve akıllı donanım avcısı platformuna dönüştürmeyi amaçlar.

---

## 2. Kapsam ve Paketler (Scope Breakdown)

### Paket 1: Telegram Zengin Deneyimi & Butonlar (Inline Keyboard & UX)
- **İnteraktif Butonlar (Inline Keyboards):**
  - Her fiyat düşüşü ve av alarmının altına tıklanabilir butonlar eklenir:
    - `[🛒 Mağazaya Git]` (URL butonu)
    - `[📊 Fiyat Grafiği]` (Callback query: `chart:<product_id>`, anında grafik fotoğrafını oluşturup sohbete atar)
    - `[🔕 Bu Ürünü Sustur]` (Callback query: `mute:<product_id>`, ürünü sessize alır)
    - `[🎯 Hedef Belirle]` (Callback query: `target:<product_id>`, hedefe tavan fiyat koyar)
- **Telegram Callback Query İşleyici:**
  - `TelegramBotService` sınıfına `process_callback_query(callback_data)` eklenir. `answerCallbackQuery` ile Telegram arayüzü kilitlenmeden anlık tepki verilir.
- **Günün Özeti & İndirim Raporu:**
  - `/firsatlar`: Son 24 saatte kaydedilen en yüksek 10 fiyat düşüşünü listeler.
  - `/ozet`: Sistemin son durumunu (taranan ürünler, mağazalar, toplam indirimler) tek görsel formatta sunar.

### Paket 2: Mağaza Yelpazesini Genişletme (Gaming.gen.tr, Tebilon, Sinerji)
- **`scrapers/gaming_gen.py` (Gaming.gen.tr):**
  - WordPress / WooCommerce tabanlı yapı.
  - `.product` kartları, `.woocommerce-Price-amount` fiyatları, stok ve kampanya ayrıştırması.
- **`scrapers/tebilon.py` (Tebilon):**
  - T-Soft e-ticaret altyapısı.
  - `.productItem`, `.currentPrice`, `.oldPrice`, sepette indirim ve taksit rozetleri.
- **`scrapers/sinerji.py` (Sinerji Bilgisayar):**
  - `.product-box`, `.price` ve dinamik stok/fiyat yapıları.
- **Entegrasyon & Destek:**
  - `scrapers/__init__.py` üzerinden dışa aktarma.
  - `main.py` içerisindeki `get_scraper_for_url` ve `domain_semaphores` eşleşmeleri (`gaming.gen.tr: 3`, `tebilon: 3`, `sinerji: 3`).
  - `telegram_bot.py` içindeki `SUPPORTED_DOMAINS` listesine ekleme (eksik olan `itopya.com` ile birlikte).

### Paket 3: Fiyat Algılama Zekası (Sahte İndirim, Fiyat Hatası & ATL)
- **Fiyat Hatası / Bug Dedektörü (Price Glitch Alert):**
  - Kriter: `discount_pct >= 50.0` ve `saving_tl >= 2500.0` (veya `min_discount_tl * 3`).
  - Bildirim Başlığı: `🚨 [OLASI FİYAT HATASI / ACİL KUPON İHTİMALİ]` ve özel acil durum tonu.
- **Tüm Zamanların En Düşüğü (ATL - All Time Low) Rozeti:**
  - Eğer `new_price < (old_lowest - 1.0)`, bildirime `🔥 TÜM ZAMANLARIN EN DİP FİYATI (ATL)` rozeti eklenir.
- **Çapraz Mağaza Kıyaslaması (Cross-Store Matcher):**
  - `database.py` içine `find_cross_store_prices(title, store)` metodu eklenir.
  - Model numarasına (örn: `7800X3D`, `RTX 5080`, `24G50Z2`) göre veritabanındaki diğer mağazaların güncel fiyatları taranır.
  - Bildirimin altına: `💡 Piyasa: İncehesap 16.400 TL | İtopya 16.750 TL` notu eklenir.

### Paket 4: Çoklu Kanal & Web Arayüzü (Discord & FastAPI Dashboard)
- **Discord Webhook Entegrasyonu (`discord_notifier.py`):**
  - `config.yaml` içinde `discord.webhook_url` ve `discord.enabled` desteği.
  - Zengin Embed (Embed Title, Description, Color: Green for drop, Red for alert, URL, Thumbnail, Timestamp).
  - Telegram bildirimleriyle paralel ve asenkron (hızı etkilemez).
- **Hafif Yerel Web Paneli (FastAPI Dashboard - `web_dashboard.py`):**
  - FastAPI + HTML/Tailwind CSS şablonu (Jinja2).
  - Port: `http://127.0.0.1:8080`.
  - Sayfalar & Özellikler:
    - **Dashboard:** Bot durumu, son döngü süresi, toplam taranan ürün sayısı, son fiyat düşüşleri tablosu.
    - **Arama & Filtreleme:** Veritabanındaki 2.900+ ürünü kategoriye, mağazaya ve fiyata göre anında arama.
    - **İnteraktif Grafik:** Ürün satırına tıklandığında fiyat geçmişini tarayıcıda Chart.js veya Matplotlib resmiyle gösterme.
    - **Yönetim:** Web üzerinden doğrudan yeni ürün/kategori linki ekleme ve silme.

---

## 3. Performans ve Güvenlik Kısıtlamaları (Constraints)
- **Sıfır Hız Kaybı:** Tüm yeni özellikler (Discord webhook, Telegram callback dinleyici, Web Dashboard) ana tarama döngüsünü **asla bloklamayacak**; asenkron `asyncio.to_thread` veya bağımsız arka plan süreçleri olarak çalışacaktır.
- **Tarama Süresi Hedefi:** Yeni mağazalar eklense dahi döngü süresi 60-90 saniye bandında kalacaktır (mağaza başı concurrency ve micro-jitter mimarisi sayesinde).
- **TDD & Test Güvencesi:** Tüm yeni scraper'lar, webhook formatlayıcıları ve analitik fonksiyonlar birim testlerle (`pytest`) doğrulanacaktır.
