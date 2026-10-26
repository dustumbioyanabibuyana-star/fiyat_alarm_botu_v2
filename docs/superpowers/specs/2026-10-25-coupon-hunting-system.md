# Fiyat Alarm Botu - Akıllı Kupon Avcısı ve Saf İşlemci Takip Tasarımı (Spec)

**Tarih:** 2026-10-25  
**Kapsam:** 
1. Akıllı 3 Kademeli Kupon Avcısı (Kategori Rozetleri + Hedef Canlı Sayfa + Arka Plan Kuyruğu).
2. "Sadece İşlemci" Kesin Doğrulama Filtresi (7800X3D ve 9800X3D için hazır sistem / OEM / soğutucu ayrıştırması).
3. Öncelikli Kategori Kapsamı: 7800X3D / 9800X3D İşlemciler, Ekran Kartları, Monitörler, RAM Bellekler.
4. Telegram & Discord Bildirimlerinde Kuponlu Net Fiyat Rozetleri.

---

## 1. Problem ve Kullanıcı İhtiyacı
E-ticaret platformları (özellikle Hepsiburada ve Amazon TR), liste fiyatını yüksek tutup ürün detay sayfasında veya sepette "Kupon Uygula" (Örn: 10.000 TL'ye 1.000 TL indirim, 5.000 TL satıcı kuponu) tanımlamaktadır:
1. **Görünmeyen İndirimler:** Sadece kategori liste fiyatına bakan botlar bu gizli kuponları kaçırır.
2. **Körlemesine Tarama Riski:** 5.182 ürünün tamamının detay sayfasını her 75 saniyede bir açmak botu kilitler, tarama süresini 30 dakikaya çıkarır ve Akamai/Cloudflare IP banına yol açar.
3. **İşlemci Karışıklığı:** 7800X3D ve 9800X3D aramalarında hazır sistemler, kasalar veya sıvı soğutucular "işlemci" adıyla listelenerek yanlış alarmlara yol açabilir. Kullanıcı kesinlikle **sadece işlemci** (saf kutulu veya tray CPU) takibi talep etmektedir.

---

## 2. Mimari Çözüm

### A. "Sadece İşlemci" (Pure CPU) Filtresi
`scrapers/base.py` içerisine `is_pure_cpu(title: str, target_keyword: str) -> bool` fonksiyonu eklenir:
- Yasaklı kelimeler (Negative terms): `hazır sistem`, `oem paket`, `kasa`, `bilgisayar`, `gaming pc`, `sıvı soğutma`, `soğutucu`, `cooler`, `fan`, `anakart`, `bundle`, `montaj`, `kablo`.
- Zorunlu işlemci ibareleri: Başlık `ryzen 7 7800x3d` veya `ryzen 7 9800x3d` içermeli; fakat hazır sistem bileşeni değil, bağımsız CPU olmalıdır.

### B. 3 Kademeli Kupon Avlama Motoru
1. **Kademe 1 (Kategori Kartı Rozetleri):**
   - Hepsiburada kartlarındaki `sepette %X indirim`, `X TL kupon`, `kampanya` etiketleri regex ile ayrıştırılır.
   - Vatan kartlarındaki `sepette %X indirim` ayrıştırılır.
   - Kupon indirim tutarı doğrudan kategori aşamasında yakalanır.
2. **Kademe 2 (VIP & Hedef Ürün Sayfaları):**
   - `target_alerts` (RTX 5090, 5080, 5070, 7800X3D, 9800X3D) ve doğrudan linki verilen ürünlerin sayfaları zaten her döngüde açılmaktadır.
   - Ürün detay HTML/JSON verisinden:
     - Hepsiburada: `claimableCoupons`, `couponSummary`, `sepetteİndirim` blokları taranır.
     - Amazon: `#couponBadge`, `.clip-coupon`, `coupon` onay kutuları taranır.
   - `ParsedProduct.coupon_discount` ve `coupon_description` doldurulur.
   - `effective_price = min(campaign_price or normal_price, normal_price) - coupon_discount`.
3. **Kademe 3 (Arka Plan Döner Kupon Kuyruğu - Background Coupon Worker):**
   - Ana 75s döngüyü yavaşlatmadan, öncelikli kategorilerdeki (Ekran Kartı, Monitör, RAM Bellek, İşlemci) ürünler için her döngüde ban korumalı güvenli hızda (döngü başına 15 ürün) detay kontrolü yapan bir arka plan kuyruğu çalışır.

### C. Veritabanı ve Bildirim
- `products` tablosuna `coupon_discount REAL DEFAULT 0.0` ve `coupon_description TEXT DEFAULT ''` eklenir.
- Telegram bildirimine `🎟️ KUPON FIRSATI: Sayfada X TL Kupon Var!` rozeti eklenir.
