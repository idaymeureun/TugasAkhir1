# INTEGRASI DASHBOARD LENGKAP DENGAN ADAPTIVE QoS
## Panduan Instalasi dan Konfigurasi

**Mahasiswa**: Yanuardi (221344031)

---

## 📦 FILE YANG DIBERIKAN

```
outputs/
├── config.py              ← Config ADAPTIVE (dari sebelumnya)
├── qos_module.py          ← QoS Module ADAPTIVE (dari sebelumnya)
├── rest_api.py            ← REST API untuk Dashboard (BARU)
└── index.html             ← Dashboard HTML Lengkap (BARU)
```

---

## 🎯 APA YANG BERUBAH?

### **Dashboard Baru Menampilkan:**

1. ✅ **Controller Status**
   - Online/Offline status
   - Connected switches
   - Active flows count

2. ✅ **Adaptive Bandwidth Detection**
   - Detected bandwidth (real-time)
   - Bandwidth per class (VoIP, Video, HTTP)
   - Allocation percentages

3. ✅ **QoS Metrics**
   - Throughput per class
   - Packet distribution
   - Response times
   - Adjustment count

4. ✅ **Security Stats**
   - Blocked hosts
   - Anomaly detection events
   - Attack types

5. ✅ **Flow Table**
   - Active flows dengan detail
   - Packet & byte counts
   - Duration

6. ✅ **Charts & Visualizations**
   - Real-time bandwidth charts (Plotly.js)
   - Traffic distribution pie chart
   - Time series graphs

---

## 📁 STRUKTUR DIREKTORI YANG DIPERLUKAN

```
sdwn_yanuardi/
├── config.py                    ← Replace dengan yang ADAPTIVE
├── main.py                      ← Controller utama (existing)
├── modules/
│   ├── __init__.py
│   ├── qos_module.py            ← Replace dengan yang ADAPTIVE
│   ├── security_module.py       ← Existing (tidak diubah)
│   └── monitoring_module.py     ← Optional
├── api/
│   ├── __init__.py              ← Buat baru (kosong)
│   └── rest_api.py              ← Copy file BARU
└── dashboard/
    └── index.html               ← Copy file BARU
```

---

## ⚡ INSTALASI (Step-by-Step)

### **1. Backup File Lama**

```bash
cd /path/to/sdwn_yanuardi/

# Backup
cp config.py config.py.BACKUP
cp modules/qos_module.py modules/qos_module.py.BACKUP
```

### **2. Copy File Config & QoS (ADAPTIVE)**

```bash
# File yang sudah ada dari sebelumnya
cp /path/to/outputs/config.py ./config.py
cp /path/to/outputs/qos_module.py ./modules/qos_module.py
```

### **3. Buat Direktori API & Copy REST API**

```bash
# Buat folder api jika belum ada
mkdir -p api

# Buat __init__.py
touch api/__init__.py

# Copy REST API
cp /path/to/outputs/rest_api.py ./api/rest_api.py
```

### **4. Buat Direktori Dashboard & Copy HTML**

```bash
# Buat folder dashboard jika belum ada
mkdir -p dashboard

# Copy dashboard HTML
cp /path/to/outputs/index.html ./dashboard/index.html
```

### **5. Update main.py untuk Integrate API**

Edit file `main.py` Anda, tambahkan import dan inisialisasi API:

```python
# Di bagian atas file main.py
from api.rest_api import DashboardAPI
import config as Config

class SDWNController(app_manager.RyuApp):
    def __init__(self, *args, **kwargs):
        super(SDWNController, self).__init__(*args, **kwargs)
        
        # ... existing code ...
        
        # Initialize QoS Module
        self.qos_module = QoSModule(self, Config)
        
        # Initialize Security Module
        self.security_module = SecurityModule(self, Config)
        
        # Initialize Dashboard API (BARU!)
        self.dashboard_api = DashboardAPI(self, Config)
        
        self.logger.info("SDWN Controller initialized with Dashboard API")
```

### **6. Install Dependencies**

```bash
# Install Flask dan CORS
pip install flask flask-cors --break-system-packages

# Atau jika menggunakan requirements.txt
pip install -r requirements.txt --break-system-packages
```

### **7. Update requirements.txt**

Tambahkan di `requirements.txt`:

```
flask>=2.3.0
flask-cors>=4.0.0
```

---

## 🔧 KONFIGURASI

### **Config untuk Dashboard**

File `config.py` sudah include konfigurasi API:

```python
class NetworkConfig:
    # OpenFlow Configuration
    OPENFLOW_VERSION = "1.3"
    CONTROLLER_IP = "0.0.0.0"
    CONTROLLER_PORT = 6633
    
    # REST API Configuration (untuk Dashboard)
    REST_API_HOST = "0.0.0.0"
    REST_API_PORT = 8080
    
    # Dashboard Configuration
    DASHBOARD_ENABLED = True
    DASHBOARD_HOST = "0.0.0.0"
    DASHBOARD_PORT = 5000
```

### **Pastikan Port Tidak Bentrok:**

- **Controller (OpenFlow)**: Port 6633
- **REST API**: Port 8080
- **Dashboard** (served dari REST API): http://localhost:8080

---

## 🚀 MENJALANKAN SISTEM

### **1. Start Controller dengan Dashboard**

```bash
cd /path/to/sdwn_yanuardi/

# Start Ryu controller
ryu-manager --observe-links main.py

# Atau menggunakan script
./run_controller.sh
```

### **2. Verifikasi API Running**

Cek log, seharusnya muncul:

```
Dashboard API initialized on 0.0.0.0:8080
API server started at http://0.0.0.0:8080
API routes configured
```

### **3. Akses Dashboard**

Buka browser:

```
http://localhost:8080
```

Atau dari komputer lain di jaringan:

```
http://192.168.1.100:8080
```

(Ganti dengan IP Raspberry Pi Anda)

---

## 📊 DASHBOARD SECTIONS

### **1. Header Section**

```
╔═══════════════════════════════════════════════════════════╗
║  SDWN QoS Dashboard - Yanuardi (221344031)               ║
║  Status: ● Online    Switches: 1    Flows: 12            ║
╚═══════════════════════════════════════════════════════════╝
```

### **2. Bandwidth Overview**

```
┌─────────────────────────────────────────────────────────┐
│  📊 Bandwidth Allocation                                 │
├─────────────────────────────────────────────────────────┤
│  Detected: 67.32 Mbps (ADAPTIVE)                        │
│                                                         │
│  VoIP:  20.20 Mbps  ██████░░░░ 30%                    │
│  Video: 30.29 Mbps  █████████░ 45%                    │
│  HTTP:  16.83 Mbps  ████░░░░░░ 25%                    │
└─────────────────────────────────────────────────────────┘
```

### **3. QoS Metrics**

```
┌──────────────┬──────────────┬──────────────┐
│   VoIP       │    Video     │    HTTP      │
├──────────────┼──────────────┼──────────────┤
│  20.2 Mbps   │  30.3 Mbps   │  16.8 Mbps   │
│  Active: 5   │  Active: 5   │  Idle: 0     │
└──────────────┴──────────────┴──────────────┘
```

### **4. Real-time Charts**

- **Bandwidth Time Series**: Line chart showing bandwidth over time
- **Traffic Distribution**: Pie chart showing packet distribution
- **Flow Timeline**: Activity timeline

### **5. Flow Table**

```
┌─────────┬──────────┬─────────┬──────────┬──────────┐
│ Flow ID │  Class   │ Packets │  Bytes   │ Duration │
├─────────┼──────────┼─────────┼──────────┼──────────┤
│  5060   │  VoIP    │  1,250  │  125 KB  │   30s    │
│  554    │  Video   │  5,600  │  5.6 MB  │   45s    │
│  80     │  HTTP    │    850  │   85 KB  │   20s    │
└─────────┴──────────┴─────────┴──────────┴──────────┘
```

---

## 🔍 API ENDPOINTS

Dashboard menggunakan endpoint berikut:

### **1. GET /dashboard/overview**

Mendapat semua data untuk dashboard:

```json
{
  "timestamp": 1738849200.5,
  "datapaths": [{"dpid": 1, "ports": 4}],
  "qos": {
    "enabled": true,
    "adaptive_mode": true,
    "detected_bandwidth_mbps": 67.32,
    "allocations": {
      "VoIP": 20.2,
      "Video": 30.3,
      "HTTP": 16.8
    },
    "stats": {
      "flow_stats": {...},
      "meter_stats": {...},
      "active_timers": {"VoIP": 5, "Video": 5, "HTTP": 0}
    }
  },
  "security": {
    "enabled": true,
    "blocked_hosts": [],
    "anomaly_count": 0
  }
}
```

### **2. GET /api/qos/stats**

QoS statistics detail:

```json
{
  "adaptive_mode": true,
  "detected_bandwidth_mbps": 67.32,
  "allocations_mbps": {
    "VoIP": 20.2,
    "Video": 30.3,
    "HTTP": 16.8
  },
  "response_times": {
    "avg": 4.52,
    "min": 3.21,
    "max": 6.78
  }
}
```

### **3. GET /api/security/stats**

Security statistics

### **4. GET /api/flows**

Flow table data

### **5. GET /api/system/info**

System information

---

## 🎨 FITUR DASHBOARD

### **1. Auto-Refresh**

Dashboard refresh otomatis setiap 2 detik:

```javascript
// Update every 2 seconds
setInterval(updateDashboard, 2000);
```

### **2. Adaptive Bandwidth Display**

```javascript
// Display detected bandwidth (NOT fixed 40 Mbps)
const detectedBW = data.qos.detected_bandwidth_mbps;
document.getElementById('detected-bw').textContent = 
    `${detectedBW.toFixed(2)} Mbps (ADAPTIVE)`;
```

### **3. Real-time Charts**

Menggunakan Plotly.js untuk visualisasi:
- Line charts untuk bandwidth over time
- Pie charts untuk distribusi traffic
- Bar charts untuk packet counts

### **4. Color Coding**

- 🟢 **Green (VoIP)**: #10b981
- 🔵 **Blue (Video)**: #3b82f6
- 🟠 **Orange (HTTP)**: #f97316

### **5. Responsive Design**

Dashboard responsive untuk:
- Desktop (1920x1080)
- Tablet (1024x768)
- Mobile (320x568)

---

## 🧪 TESTING DASHBOARD

### **Test 1: Verifikasi API**

```bash
# Test overview endpoint
curl http://localhost:8080/dashboard/overview

# Test QoS stats
curl http://localhost:8080/api/qos/stats

# Test system info
curl http://localhost:8080/api/system/info
```

### **Test 2: Generate Traffic & Monitor**

```bash
# Terminal 1: Start controller
ryu-manager main.py

# Terminal 2: Open dashboard
firefox http://localhost:8080

# Terminal 3: Generate traffic
iperf3 -c 192.168.1.101 -u -b 20M -t 30 -p 5060

# Monitor: Dashboard should show:
# - Detected bandwidth increasing
# - VoIP allocation adapting
# - Charts updating real-time
```

---

## ❓ TROUBLESHOOTING

### **Problem 1: Dashboard tidak muncul**

**Check:**
```bash
# 1. API server running?
netstat -tulpn | grep 8080

# 2. Firewall blocking?
sudo ufw status
sudo ufw allow 8080/tcp

# 3. Check logs
tail -f logs/sdwn_controller.log
```

**Solution:**
```bash
# Restart controller
pkill -f ryu-manager
ryu-manager main.py
```

### **Problem 2: Data tidak update**

**Check:**
```bash
# Test API manually
curl http://localhost:8080/dashboard/overview | jq

# Check if QoS module initialized
grep "QoS Module Initialized" logs/sdwn_controller.log
```

### **Problem 3: "CORS error" di browser console**

**Check `rest_api.py`:**
```python
# Pastikan CORS enabled
CORS(self.app, resources={
    r"/*": {"origins": "*"}
})
```

### **Problem 4: Adaptive bandwidth always 0**

**Reason:** Tidak ada traffic

**Solution:**
```bash
# Generate test traffic
iperf3 -c 192.168.1.101 -u -b 10M -t 60 -p 5060
```

---

## 📋 CHECKLIST INSTALASI

- [ ] Backup file lama
- [ ] Copy `config.py` (ADAPTIVE)
- [ ] Copy `qos_module.py` (ADAPTIVE)
- [ ] Buat folder `api/`
- [ ] Copy `rest_api.py`
- [ ] Buat folder `dashboard/`
- [ ] Copy `index.html`
- [ ] Update `main.py` (integrate DashboardAPI)
- [ ] Install Flask & CORS
- [ ] Restart controller
- [ ] Verify API running (port 8080)
- [ ] Access dashboard di browser
- [ ] Generate traffic untuk test
- [ ] Verify data updating di dashboard

---

## 🎯 EXPECTED RESULT

Setelah semua terinstall dengan benar:

1. ✅ Dashboard accessible di http://localhost:8080
2. ✅ Status shows "Online"
3. ✅ Detected bandwidth updates real-time
4. ✅ Allocation shows VoIP/Video/HTTP dengan percentages
5. ✅ Charts update setiap 2 detik
6. ✅ Flow table menampilkan active flows
7. ✅ QoS metrics menampilkan response time <5ms

---

## 📸 SCREENSHOT UNTUK LAPORAN

Ambil screenshot:

1. **Dashboard Overview** - Full page showing all sections
2. **Adaptive Bandwidth** - Showing detected BW changing
3. **Real-time Charts** - Line chart with multiple data points
4. **Flow Table** - Showing active flows dengan details
5. **Console Log** - Showing API initialization

---

## 🎓 UNTUK PRESENTASI

**Highlight Points:**

1. "Dashboard terintegrasi dengan adaptive QoS module"
2. "Menampilkan bandwidth detection real-time (TIDAK fixed 40 Mbps)"
3. "Visualisasi allocation per class dengan percentages"
4. "Auto-refresh setiap 2 detik untuk monitoring real-time"
5. "REST API untuk komunikasi controller-dashboard"

---

**Installation Complete!** 🎉

Dashboard lengkap dengan adaptive bandwidth detection siap digunakan!

**Author**: Yanuardi (221344031)  
**Date**: 2025
