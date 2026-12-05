# SANCAK Sürü YKİ (Yer Kontrol İstasyonu) – Kurulum ve Kullanım Rehberi

3 drone'u (ArduPilot + ROS 2 MAVROS) tek web arayüzünden izleyip ARM / mod / kalkış / KILL kontrollerini yaptığın modüler YKİ.

---

## 1. Klasör yapısı

```
yki/
├── main.py               # Sunucu (FastAPI + WebSocket)
├── mavros_bridge.py      # ROS 2 / MAVROS köprüsü + simülasyon köprüsü
├── swarm_controller.py   # Formasyon / navigasyon algoritmalarını ekleyeceğin yer
├── index.html            # Arayüz (Tailwind + Vanilla JS)
└── README.md             # Bu dosya
```

**Dört dosya da aynı klasörde olmak zorunda.** `main.py`, `index.html`'i kendi klasöründen okur.

---

## 2. İndirmen / kurman gerekenler

### 2.1 Sadece simülasyon (`--sim`) için (bugün, drone yokken)

Sadece Python 3.8+ ve iki paket yeterli. ROS 2 **gerekmez**.

```bash
python3 --version                      # 3.8 veya üstü olmalı
pip install fastapi "uvicorn[standard]"
```

Not: Tailwind CSS arayüzde CDN'den (`cdn.tailwindcss.com`) yüklenir, yani **tarayıcı olan bilgisayarda internet olmalı**.

### 2.2 Gerçek drone'lar için (sahada)

YKİ bilgisayarında şunlar lazım:

1. **ROS 2** (Humble veya Jazzy, drone'lardaki ile aynı dağıtım olsun).
2. **MAVROS mesaj/servis paketleri.** `rclpy` ile `mavros_msgs` tiplerini import ettiğimiz için YKİ bilgisayarında da kurulu olmalı:
   ```bash
   sudo apt update
   sudo apt install ros-humble-mavros ros-humble-mavros-msgs ros-humble-mavros-extras
   # Jazzy kullanıyorsan "humble" yerine "jazzy" yaz
   ```
3. Python paketleri:
   ```bash
   pip install fastapi "uvicorn[standard]"
   ```
   (Bazı sistemlerde `pip install --break-system-packages ...` gerekebilir. Alternatif: sanal ortamı `--system-site-packages` ile oluştur ki `rclpy` görünsün.)

Drone'lardaki görev bilgisayarlarında MAVROS zaten kurulu olmalı (GeographicLib dataset dahil: `sudo /opt/ros/humble/lib/mavros/install_geographiclib_datasets.sh`).

---

## 3. Çalıştırma (terminal komutları)

### 3.1 Simülasyon modu

```bash
cd yki
python3 main.py --sim
```

Sonra tarayıcıda `http://localhost:8000` aç. Beklenen: Drone 1 ve Drone 2 canlı (yeşil LED, ~10 Hz), Drone 3 soluk ve `STANDBY`.

### 3.2 Gerçek mod (sahada)

```bash
source /opt/ros/humble/setup.bash      # her yeni terminalde gerekli
cd yki
python3 main.py
```

Tarayıcı: `http://localhost:8000`. Aynı ağdaki başka cihazdan: `http://<YKİ-bilgisayarının-IP'si>:8000`.

### 3.3 Opsiyonel parametreler

| Parametre | Varsayılan | Açıklama |
|---|---|---|
| `--sim` | kapalı | Sahte telemetri, `rclpy` gerekmez |
| `--host` | `0.0.0.0` | Hangi arayüzden dinlesin (`127.0.0.1` yaparsan sadece bu bilgisayardan açılır) |
| `--port` | `8000` | Port 8000 doluysa değiştir, örn. `python3 main.py --sim --port 8080` |

### 3.4 Durdurma

Terminalde `Ctrl + C`.

---

## 4. Drone tarafında yapılması gerekenler (sahada)

Her drone'daki görev bilgisayarında MAVROS, **kendi namespace'i altında** başlamalı ki topic'ler `/drone1/mavros/...` şeklinde çıksın. Örnek (drone1 için):

```bash
ros2 launch mavros apm.launch fcu_url:=/dev/ttyACM0:115200 namespace:=/drone1/mavros
```

Drone2 için `namespace:=/drone2/mavros`, Drone3 için `/drone3/mavros`. Bu launch argümanının adı MAVROS sürümüne göre değişebilir, bu yüzden **mutlaka doğrula**:

```bash
ros2 topic list | grep drone1
# şunları görmelisin:
# /drone1/mavros/state
# /drone1/mavros/global_position/global
# /drone1/mavros/global_position/rel_alt
# /drone1/mavros/vfr_hud
# /drone1/mavros/battery
# /drone1/mavros/global_position/raw/satellites
```

```bash
ros2 service list | grep drone1
# /drone1/mavros/cmd/arming, /drone1/mavros/set_mode,
# /drone1/mavros/cmd/takeoff, /drone1/mavros/cmd/command
```

Topic isimleri farklı çıkarsa kod tarafında `mavros_bridge.py` içindeki `p = f"/{d}/mavros"` satırı ve servis isimleri düzeltilir.

### 4.1 ROS 2 ağı (YKİ ↔ drone'lar)

YKİ'nin drone topic'lerini görmesi için:

- Hepsi **aynı ağda** (aynı Wi-Fi / router) olmalı.
- Hepsinde **aynı `ROS_DOMAIN_ID`** olmalı:
  ```bash
  export ROS_DOMAIN_ID=10      # hepsinde aynı sayı (0-101 arası)
  ```
- Güvenlik duvarı DDS'i engellemesin (`sudo ufw disable` ile test edebilirsin).
- Kontrol: YKİ'de `ros2 topic list` komutu `/drone1/mavros/state` göstermiyorsa `main.py` de göremez. Önce bunu çöz.

---

## 5. Dosya dosya ne işe yarıyor?

### 5.1 `main.py` – Sunucu

Programın giriş noktası. Görevleri:

- `--sim`, `--host`, `--port` parametrelerini okur.
- `SimBridge` (sim) veya `MavrosBridge` (gerçek) nesnesini oluşturur.
- Her 0.2 sn'de (5 Hz) tüm drone'ların telemetrisini WebSocket (`/ws`) üzerinden tarayıcılara yollar.
- Tarayıcıdan gelen komutları (JSON) `handle()` fonksiyonunda işler:
  - `mode`, `arm`, `takeoff`, `kill` → bridge'e gider. `target:"all"` ise **sadece bağlı** drone'lara gönderilir.
  - `reboot` → stub fonksiyon.
  - diğer her şey (formasyon, noktaya git, manevra…) → `swarm_controller.py`.
- KILL'i backend'de de kontrol eder: `confirm:true` yoksa reddeder (çift güvenlik).
- `log()` fonksiyonu zaman damgalı satırları (`[HH:MM:SS]`) hem hafızaya hem arayüzdeki CANLI LOG'a basar. Yeni açılan tarayıcı son 300 satırı görür.
- `POST /api/rpi_reboot/{drone}` stub endpoint'ini sunar.
- `GET /` ile `index.html`'i verir.

### 5.2 `mavros_bridge.py` – ROS 2 köprüsü

İki sınıf içerir, ikisi de aynı arayüze sahip (`snapshot()` ve `send()`):

**`MavrosBridge` (gerçek):**
- `rclpy` düğümü (`yki_bridge`) kurar, `MultiThreadedExecutor`'ı ayrı thread'de döndürür.
- Her drone için 6 topic'e abone olur: `state`, `global_position/global`, `rel_alt`, `vfr_hud`, `battery`, `raw/satellites`.
- `state` paketlerinin geliş zamanından **gerçek Hz** hesaplar (3 sn'lik kayan pencere).
- `state` paketi **2 sn** gelmezse drone'u `connected=False` yapar (BAĞLANTI YOK, 0 Hz).
- 4 servis istemcisi: ARM/DISARM, set_mode, takeoff, KILL (`command=400, param1=0, param2=21196`).
- Servis cevaplarını (`success`, `result`, `mode_sent`) loga yazar. ARM reddedilirse `⚠ REDDEDİLDİ` görürsün.
- Bağlantı kurulması/kopması, ARM/mod değişimleri otomatik loglanır.

**`SimBridge` (sahte):**
- Drone 1 ve 2 için sahte telemetri üretir, Drone 3 `STANDBY` kalır.
- Davranış: GUIDED + ARM sonrası kalkış komutuyla irtifa yükselir, LAND/RTL ile iner ve otomatik DISARM olur, batarya yavaş düşer, KILL motoru anında keser.

### 5.3 `swarm_controller.py` – Senin algoritma modülün

- `virtual_leader()`: bağlı drone'ların ortalama LAT/LON/ALT değerini hesaplar (SANAL LİDER paneli).
- `handle()`: formasyon, noktaya git, tek drone gönder, 3B manevra komutlarının geldiği yer. **Şu an sadece** `"Formasyon/Navigasyon modülü henüz bağlanmadı"` yazar.
- `self.formation`: bunu `"Okbaşı"` gibi bir değere ayarlarsan arayüzde AKTİF FORMASYON'da görünür.

Gelen `action` değerleri: `formation`, `goto`, `nav_start`, `goto_single`, `set_alt`, `land_single`, `maneuver`. Parametreler `msg` sözlüğünde gelir (`lat`, `lon`, `alt`, `name`, `spacing`, `yaw`, `pitch`, `roll`…). Komut göndermek için `bridge.send(drone, action, msg)` kullanabilirsin (`handle()` bunu parametre olarak alıyor).

### 5.4 `index.html` – Arayüz

Tek dosya, Tailwind + Vanilla JS, kaydırma gerektirmeyen tek ekran:

- **Üst bar:** `Uçuş & Kontrol` (aktif), `Kamera & Log` ve `Görev & QR` (şimdilik boş sekmeler).
- **Drone 1-2-3 kartları:** Hz rozeti, LED, telemetri (durum, mod, irtifa, hız, batarya, GPS, uydu, heading) ve butonlar. Bağlantısı olmayan kart soluk görünür.
- **Sağ panel:** Sanal lider, aktif formasyon ve CANLI LOG (Temizle butonu, otomatik kaydırma).
- **Alt paneller:** HAZIRLIK ve GÜVENLİK **çalışır**. NOKTAYA GİT, TEK DRONE GÖNDER, FORMASYON ve 3B MANEVRA **iskelet** (komutu gönderir, backend log basar).
- **KILL / KILLSWITCH:** İlk tık butonu `ONAYLA ⚠` yapar, 3 sn içinde ikinci tık gönderir.
- WebSocket kopunca 1.5 sn'de bir otomatik yeniden bağlanır.

---

## 6. Neyi değiştirmen gerekebilir?

| Ne | Nerede | Açıklama |
|---|---|---|
| Drone isimleri / sayısı | `mavros_bridge.py` → `DRONES = [...]` ve `index.html` → `const D = [...]` | İkisini birlikte değiştir. Arayüzdeki kart HTML'i 3 kart için hazırlandı |
| Bağlantı timeout'u | `mavros_bridge.py` → `TIMEOUT = 2.0` | MAVROS `state` topic'i ~1 Hz yayınladığı için kopma/geri gelme görürsen `3.0` yap |
| Hz pencere süresi | `mavros_bridge.py` → `HZ_WINDOW = 3.0` | Hz değeri çok oynuyorsa artır |
| MAVROS topic öneki | `mavros_bridge.py` → `p = f"/{d}/mavros"` | Namespace yapın farklıysa burayı düzelt |
| Sim başlangıç koordinatları | `mavros_bridge.py` → `SimBridge.__init__` içinde `base = {...}` | Kendi saha koordinatını yaz |
| Port | `python3 main.py --port 8080` | Kod değiştirmeden |
| Varsayılan kalkış irtifaları | `index.html` → `id="sw_alt" value="15"` ve kartlardaki `value="10"` | İstediğin değeri yaz |
| RPi Reboot | `main.py` → `reboot_stub()` | İçine SSH (`paramiko`) ile `sudo reboot` komutu yazacaksın |
| Formasyon / navigasyon | `swarm_controller.py` → `handle()` | Asıl algoritmalarını buraya ekle |
| Tailwind'i offline kullanmak | `index.html` → `<script src="https://cdn.tailwindcss.com">` | Sahada internet yoksa Tailwind'i yerel dosya olarak indirip buraya bağla |

> `FCU_URL = '/dev/ttyACM0:115200'` YKİ kodunda **yok**. O ayar drone'lardaki MAVROS launch komutunda (bölüm 4).

---

## 7. İlk test planı (yarın sahada)

1. Drone 1 ve 2'de MAVROS'u namespace ile başlat (bölüm 4), Drone 3 kapalı kalsın.
2. YKİ bilgisayarında `ros2 topic list | grep drone` ile topic'leri doğrula.
3. `python3 main.py` çalıştır, tarayıcıdan aç.
4. Drone 1 ve 2 kartları canlı, Drone 3 `STANDBY` olmalı. GPS ve uydu sayısını kontrol et.
5. **Pervane takılı değilken** önce tek drone'da dene: `Guided` → `ARM` → CANLI LOG'daki `success=True` cevabını gör.
6. ARM reddedilirse log'da `result` kodu ve `REDDEDİLDİ` yazar. ArduPilot pre-arm sebebini Mission Planner/QGC'de de kontrol et.
7. Ancak ARM ve mod komutları sorunsuzsa `Kalkış` dene, sonra toplu (sürü) butonları.
8. Drone 3'ü aç: yeniden başlatmaya gerek kalmadan kartın canlanması gerekir.

**Güvenlik:** KILL motoru havada keser (drone düşer). Sadece acil durumda kullan. Test sırasında RC kumandanı elinden bırakma.

---

## 8. Sık karşılaşılan sorunlar

| Belirti | Olası sebep / çözüm |
|---|---|
| `ModuleNotFoundError: rclpy` | `source /opt/ros/humble/setup.bash` yapmadın, ya da sanal ortam sistem paketlerini görmüyor. Test için `--sim` kullan |
| `ModuleNotFoundError: mavros_msgs` | `sudo apt install ros-humble-mavros-msgs` |
| `ModuleNotFoundError: fastapi` | `pip install fastapi "uvicorn[standard]"` |
| Arayüz açılıyor ama stil yok / dağınık | Tailwind CDN yüklenemiyor, internet yok (bölüm 6, son satır) |
| Arayüzde `WS: koptu, yeniden deneniyor…` | `main.py` çalışmıyor ya da port farklı |
| Tüm kartlar `STANDBY` (gerçek modda) | YKİ drone topic'lerini görmüyor: `ROS_DOMAIN_ID`, ağ, firewall, namespace kontrol et (`ros2 topic list`) |
| Hz sürekli ~1 | Normal, MAVROS `state` heartbeat hızında yayınlar |
| Kart sürekli bağlanıp kopuyor | `TIMEOUT` değerini `3.0` yap |
| `servis hazır değil` logu | Servis ismi veya namespace yanlış: `ros2 service list \| grep drone1` |
| `Address already in use` | Port dolu: `python3 main.py --port 8080` |
| Komut basıyorum, drone tepki vermiyor | CANLI LOG'a bak: `>>` giden komutu, `success=` MAVROS cevabını gösterir |

---

## 9. Sonraki adımlar

- `swarm_controller.py` içine formasyon offset hesapları, noktaya gitme ve yaw/pitch/roll manevralarını yaz.
- `Kamera & Log` ve `Görev & QR` sekmelerini doldur.
- RPi reboot'a SSH bağla.
- İstersen Tailwind'i yerel dosyaya alıp sahada internetsiz çalışacak hale getir.
