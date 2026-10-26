# Fiyat Alarm Botu - Kurulum ve Taşınabilirlik Rehberi (Ev / Ofis / Yeni PC)

Bu bot, taşındığı veya GitHub'dan indirildiği herhangi bir Windows bilgisayarda (ev, ofis, dizüstü vb.) ek bir teknik ayar gerektirmeden çalışacak şekilde tasarlanmıştır.

---

## 🚀 1. Adım: Python Kontrolü (Sadece Python Yoksa)
Eğer bilgisayarda Python kurulu değilse:
1. [python.org/downloads](https://www.python.org/downloads/) adresinden en güncel Python sürümünü indirin.
2. Kurulumu başlatırken alttaki **"Add python.exe to PATH"** kutucuğunu **kesinlikle işaretleyin**.
3. Kurulumu tamamlayın.

---

## 🔑 2. Adım: Telegram Bilgileri (`config.yaml`)
GitHub güvenliği gereği bot token'ı repoda yer almaz.
1. İlk çalıştırmada `run_bot.bat` otomatik olarak `config.example.yaml` dosyasından bir `config.yaml` kopyası oluşturur.
2. Bildirim almak için `config.yaml` dosyasını Not Defteri ile açıp en üstteki:
   ```yaml
   telegram:
     bot_token: "BURAYA_BOT_TOKEN"
     chat_id: "BURAYA_CHAT_ID"
   ```
   kısmına kendi Telegram bot token ve chat ID'nizi yazıp kaydedin.
   *(Eğer zaten evde/ofiste çalışan hazır bir `config.yaml` dosyanız varsa, direkt bu klasöre yapıştırmanız yeterlidir).*

---

## ⚡ 3. Adım: Çalıştırma (Otomatik Kurulum)

Klasördeki [**`run_bot.bat`**](run_bot.bat) dosyasına çift tıklayın.

### `run_bot.bat` Ne Yapar?
1. **Python'ı Otomatik Bulur:** Sistem PATH'inde olmasa bile kullanıcının yerel dizinlerindeki (`%LOCALAPPDATA%\Programs\Python\...`) Python kurulumlarını kendisi tarayıp bulur.
2. **Kütüphaneleri Otomatik Yükler:** Gerekli kütüphanelerin (`curl_cffi`, `requests`, `pyyaml`, `beautifulsoup4`, `colorama`, `matplotlib`, `fastapi`, `uvicorn` vb.) eksik olduğunu anlarsa ilk seferde bunları tek tıkla arka planda yükler.
3. **Yetki Kısıtlamasını Aşar:** Ofis bilgisayarında yönetici (admin) izni yoksa otomatik olarak yerel bir `.venv` sanal ortamı kurarak izin hatasını çözer.
4. **Veritabanını Kendisi Kurar:** Sıfırdan başlarsa `price_tracker.db` SQLite veritabanını ve tablolarını otomatik oluşturur; ilk döngüde taban fiyatları kaydeder.
5. **Hot-Reload & Süpervizör:** Kod veya ayar güncellendiğinde bot aynı pencerede otomatik yeniden başlar, pencere asla çöküp kapanmaz.

*(İsteğe bağlı olarak ilk seferde [**`setup_office_pc.bat`**](setup_office_pc.bat) dosyasını da çalıştırarak ortamı test edebilirsiniz).*
