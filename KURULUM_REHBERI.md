# Fiyat Alarm Botu - Kurulum ve Taşınabilirlik Rehberi (Ev / Ofis / Yeni PC)

Bu bot, taşındığı herhangi bir Windows bilgisayarda (ev, ofis, dizüstü vb.) ek bir teknik ayar gerektirmeden çalışacak şekilde tasarlanmıştır.

---

## 🚀 1. Adım: Python Kontrolü (Sadece Python Yoksa)
Eğer bilgisayarda Python kurulu değilse:
1. [python.org/downloads](https://www.python.org/downloads/) adresinden en güncel Python sürümünü indirin.
2. Kurulumu başlatırken alttaki **"Add python.exe to PATH"** kutucuğunu **kesinlikle işaretleyin**.
3. Kurulumu tamamlayın.

---

## ⚡ 2. Adım: Çalıştırma (Otomatik Kurulum)

Projeyi ofis veya başka bir bilgisayara kopyaladığınızda:
- Doğrudan [**`run_bot.bat`**](run_bot.bat) dosyasına çift tıklayın.

### `run_bot.bat` Ne Yapar?
1. **Python'ı Otomatik Bulur:** Sistem PATH'inde olmasa bile kullanıcının yerel dizinlerindeki (`%LOCALAPPDATA%\Programs\Python\...`) Python kurulumlarını kendisi tarayıp bulur.
2. **Kütüphaneleri Otomatik Yükler:** Gerekli kütüphanelerin (`curl_cffi`, `requests`, `pyyaml`, `beautifulsoup4`, `colorama`, `matplotlib`) eksik olduğunu anlarsa ilk seferde bunları tek tıkla arka planda yükler.
3. **Yetki Kısıtlamasını Aşar:** Ofis bilgisayarında yönetici (admin) izni yoksa otomatik olarak yerel bir `.venv` sanal ortamı kurarak izin hatasını çözer.
4. **Hot-Reload & Süpervizör:** Kod veya ayar güncellendiğinde bot aynı pencerede otomatik yeniden başlar, pencere asla kapanmaz.

*(İsteğe bağlı olarak ilk seferde [**`setup_office_pc.bat`**](setup_office_pc.bat) dosyasını da çalıştırarak ortamı test edebilirsiniz).*
