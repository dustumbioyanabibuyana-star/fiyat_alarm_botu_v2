# Akıllı Kupon Avcısı ve Saf İşlemci Takip Sistemi Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** E-ticaret sitelerindeki (Hepsiburada, Amazon, Vatan) ürün detay sayfası kuponlarını, sepette indirim rozetlerini yakalamak; 7800X3D ve 9800X3D için "sadece işlemci" filtresi uygulamak; GPU, monitör, RAM ve işlemcilerde kuponlu net fiyatı hesaplayıp Telegram/Discord bildirimlerine yansıtmak.

**Architecture:** 
1. `scrapers/base.py`'de `ParsedProduct` sınıfına `coupon_discount` ve `coupon_description` alanları eklenir; `effective_price` kupon düşülmüş net fiyatı hesaplar.
2. `is_pure_cpu` fonksiyonu ile hazır sistem/soğutucu ayrıştırması yapılır.
3. Hepsiburada, Amazon ve Vatan scraper'larına kategori kartı ve ürün detay sayfası kupon ayrıştırıcıları eklenir.
4. SQLite `products` tablosuna `coupon_discount` ve `coupon_description` sütunları eklenir; `database.py` upsert mantığı güncellenir.
5. `main.py` içinde öncelikli kategoriler (İşlemci, GPU, Monitör, RAM) için ban korumalı döner arka plan kupon teyit kuyruğu (`BackgroundCouponWorker`) entegre edilir.
6. `notifier.py` ve `discord_notifier.py` kuponlu net fiyat ve kupon tasarruf rozetini formatlar.

**Tech Stack:** Python 3.14, BeautifulSoup4, curl_cffi, SQLite3, Pytest.

**Spec:** `docs/superpowers/specs/2026-10-25-coupon-hunting-system.md`

## Global Constraints
- 75 saniyelik ana tarama döngü süresi ve hızı korunmalıdır.
- Hepsiburada veya Amazon'da arka arkaya aşırı detay isteği atarak Cloudflare/Akamai bot engeline takılınmamalıdır (istekler arası jitter ve round-robin döner kuyruk uygulanmalıdır).
- 7800X3D ve 9800X3D alarmlarında hazır sistemler, kasalar veya sıvı soğutucular KESİNLİKLE saf işlemci olarak kabul edilmemelidir.
- Tüm mevcut 221 test ve yeni yazılacak kupon testleri eksiksiz geçmelidir.

## Review Focus
1. Kategori kartındaki "Sepette %10 İndirim" ibaresinin doğru TL karşılığına çevrilip fiyattan düşülmesi.
2. Ürün sayfasındaki "10.000 TL üzeri 1.000 TL Kupon" onay kutusunun parse edilip `coupon_discount` olarak kaydedilmesi.
3. Başlığında "7800X3D Hazır Sistem Oyun Bilgisayarı" geçen bir ilanın `is_pure_cpu` tarafından elenmesi.
4. Başlığında "AMD Ryzen 7 7800X3D 4.2GHz 96MB Kutusuz Tray İşlemci" geçen saf CPU'nun başarıyla onaylanması.
5. Kuponlu ürün Telegram mesajında liste fiyatı, kupon tutarı ve kuponlu net fiyatın açıkça gösterilmesi.

---

### Task 1: ParsedProduct Modeli ve "Sadece İşlemci" (Pure CPU) Filtresi

**Files:**
- Modify: `scrapers/base.py:25-95`
- Test: `tests/test_pure_cpu_and_coupon_model.py`

- [ ] **Step 1: Write failing tests for ParsedProduct coupon properties and is_pure_cpu filter**
  Test cases:
  - `ParsedProduct` with `coupon_discount=1000.0` calculates `effective_price = normal_price - 1000.0`.
  - `ParsedProduct` with both `campaign_price` and `coupon_discount` calculates `effective_price = campaign_price - coupon_discount`.
  - `is_pure_cpu("AMD Ryzen 7 7800X3D 4.2GHz 96MB Kutusuz Tray İşlemci", "7800x3d")` returns `True`.
  - `is_pure_cpu("Vatan Bilgisayar 7800X3D - RTX 5070 Hazır Sistem Oyun Bilgisayarı", "7800x3d")` returns `False`.
  - `is_pure_cpu("Thermalright 7800X3D Uyumlu Sıvı Soğutucu Fan", "7800x3d")` returns `False`.
  - `is_pure_cpu("AMD Ryzen 7 9800X3D Soket AM5 4.7GHz 96MB 120W Kutusuz İşlemci", "9800x3d")` returns `True`.

- [ ] **Step 2: Run pytest to verify tests fail**
  Command: `pytest tests/test_pure_cpu_and_coupon_model.py` (Must fail initially).

- [ ] **Step 3: Implement coupon fields and is_pure_cpu in scrapers/base.py**
  Add `coupon_discount: Optional[float] = None`, `coupon_description: Optional[str] = None` to `ParsedProduct`.
  Update `effective_price` property to subtract `coupon_discount` when present and `> 0`.
  Implement `is_pure_cpu(title: str, target_keyword: str = "") -> bool` with comprehensive negative regex filter.

- [ ] **Step 4: Run pytest to verify all Task 1 tests pass**
  Command: `pytest tests/test_pure_cpu_and_coupon_model.py`

---

### Task 2: Scraper'lara Kategori Kartı ve Ürün Detayı Kupon Ayrıştırma Yeteneği

**Files:**
- Modify: `scrapers/hepsiburada.py:250-380`
- Modify: `scrapers/amazon.py:120-220`
- Modify: `scrapers/vatan.py:150-240`
- Test: `tests/test_coupon_scraping.py`

- [ ] **Step 1: Write failing tests with sample HTML fixtures for coupons**
  Test cases:
  - Hepsiburada kategori kartında "Sepette %10 İndirim" rozetinden kupon hesaplama.
  - Hepsiburada ürün detay JSON/HTML'deki `claimableCoupons` (Örn: 1.000 TL indirim kuponu).
  - Amazon ürün sayfasındaki `#couponBadge` / `clip-coupon` ("1.500 TL kupon uygulayın").
  - Vatan kategori ve ürün sayfasındaki "Sepette %10 İndirim" / Gece kampanyası kuponu.

- [ ] **Step 2: Run pytest to verify tests fail**
  Command: `pytest tests/test_coupon_scraping.py`

- [ ] **Step 3: Implement coupon parsing logic in scrapers**
  In `scrapers/hepsiburada.py`: Parse category badges (`campaignRoot`, `sepette`) and detail page coupon tags.
  In `scrapers/amazon.py`: Parse `couponBadge` and `s-coupon-unclipped`.
  In `scrapers/vatan.py`: Extract basket discount badges and calculate net coupon price.

- [ ] **Step 4: Run pytest to verify tests pass**
  Command: `pytest tests/test_coupon_scraping.py`

---

### Task 3: Veritabanı Şeması ve Kuponlu Fiyat Düşüşü Algılama

**Files:**
- Modify: `database.py:40-200`
- Test: `tests/test_database_coupon_support.py`

- [ ] **Step 1: Write failing tests for database coupon persistence and drop trigger**
  Test cases:
  - `init_db()` adds `coupon_discount` and `coupon_description` columns if missing.
  - `upsert_product()` stores `coupon_discount` and `coupon_description`.
  - When a product price is 40.000 TL, and a 5.000 TL coupon is detected, `effective_price` drops to 35.000 TL and triggers `price_drop = True`.
  - Price history records the coupon detail in campaign/note field.

- [ ] **Step 2: Run pytest to verify tests fail**
  Command: `pytest tests/test_database_coupon_support.py`

- [ ] **Step 3: Implement database schema migration and upsert logic in database.py**
  Add automatic column migration in `_migrate_schema()`.
  Update `upsert_product()` to accept `coupon_discount` and `coupon_description`.
  Calculate price drop based on `effective_price` with coupon applied.

- [ ] **Step 4: Run pytest to verify tests pass**
  Command: `pytest tests/test_database_coupon_support.py`

---

### Task 4: Telegram & Discord Kupon Rozeti Formatlaması

**Files:**
- Modify: `notifier.py:100-250`
- Modify: `discord_notifier.py:60-150`
- Test: `tests/test_coupon_notifications.py`

- [ ] **Step 1: Write failing tests for coupon badge rendering in messages**
  Test cases:
  - Price drop notification includes `🎟️ KUPON FIRSATI` badge with coupon description.
  - Message displays: `Liste Fiyatı`, `Kupon İndirimi`, `Kuponlu Net Fiyat`.
  - Target alert notification displays coupon badge if coupon is present.

- [ ] **Step 2: Run pytest to verify tests fail**
  Command: `pytest tests/test_coupon_notifications.py`

- [ ] **Step 3: Implement coupon badge rendering in notifier.py and discord_notifier.py**
  Add coupon badge section when `coupon_discount > 0`.
  Format clear savings callout: `🏷️ Kupon Tasarrufu: -X TL`.

- [ ] **Step 4: Run pytest to verify tests pass**
  Command: `pytest tests/test_coupon_notifications.py`

---

### Task 5: Öncelikli Kategoriler İçin Arka Plan Kupon Kuyruğu (Background Worker)

**Files:**
- Modify: `main.py:400-550, 950-1050`
- Modify: `config.yaml:30-60`
- Test: `tests/test_background_coupon_queue.py`

- [ ] **Step 1: Write failing tests for BackgroundCouponWorker**
  Test cases:
  - Worker picks items from prioritized categories: "İşlemci", "Ekran Kartı", "Oyuncu Monitörü", "RAM Bellek", "RAM".
  - Strictly ignores non-priority categories (e.g. Televizyon, Laptop) to conserve requests.
  - Applies `is_pure_cpu` check before inspecting 7800X3D / 9800X3D targets.
  - Updates DB with discovered coupon without blocking the main 75-second loop.

- [ ] **Step 2: Run pytest to verify tests fail**
  Command: `pytest tests/test_background_coupon_queue.py`

- [ ] **Step 3: Implement BackgroundCouponWorker in main.py**
  Create `BackgroundCouponInspector` class with an async/threaded queue.
  Maintain a round-robin cursor for prioritized products (İşlemci, GPU, Monitör, RAM).
  Limit execution rate to 10-15 products per cycle with jitter to prevent IP blocks.
  Update `config.yaml` target alerts and CPU rules with `pure_cpu: true`.

- [ ] **Step 4: Run pytest to verify tests pass**
  Command: `pytest tests/test_background_coupon_queue.py`

---

### Task 6: Bütünsel Regresyon Testi, Canlı Doğrulama ve Commit

**Files:**
- Test: `tests/` (All 221 + new tests)
- Sync: `c:\Users\Abrex\Documents\Yapı Nişi v2\fiyat_alarm_botu`
- Remote: `git push origin master`

- [ ] **Step 1: Run complete test suite**
  Command: `pytest tests/` (Expect 230+ tests passing, 0 failures).

- [ ] **Step 2: Checkpoint SQLite database and sync mirror**
  Run WAL checkpoint on `price_tracker.db` and copy updated files to workspace mirror.

- [ ] **Step 3: Git commit and push**
  Commit message: `feat(coupons): implement 3-tier coupon hunting, pure cpu filter, and coupon badges`.
