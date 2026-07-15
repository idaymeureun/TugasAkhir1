# SDWN Adaptive QoS with Dashboard
## Software Defined Wireless Network dengan Dynamic Bandwidth Allocation

**Author**: Yanuardi (221344031)  
**Pembimbing**: Taufik Irfan, S.ST., M.T  
**Version**: 1.1.0-ADAPTIVE

---

## 🎯 Fitur Utama

### ✅ **Adaptive Dynamic Bandwidth Allocation**
- **NO hard limit 40 Mbps** - Sistem mendeteksi bandwidth tersedia secara real-time
- Work-Conserving Weighted Fair Queuing (WFQ)
- Traffic Classification: VoIP (30%), Video (45%), HTTP (25%)
- Hysteresis stabilization untuk mencegah flickering

### ✅ **Professional Dashboard**
- Real-time monitoring dengan auto-refresh 2 detik
- Visualisasi dengan Plotly.js (charts, graphs, pie charts)
- Menampilkan detected bandwidth (adaptive, bukan fixed)
- REST API untuk integrasi

### ✅ **Sesuai Proposal TA**
- Arsitektur SDWN (Control Plane + Data Plane)
- Raspberry Pi sebagai Access Point
- OpenFlow 1.3 protocol
- Target: Throughput 5-10 Mbps, Delay 30-80 ms

---

## 📦 Isi Package

```
sdwn_adaptive_complete/
├── README.md                    ← File ini
├── INSTALLATION.md              ← Panduan instalasi lengkap
├── requirements.txt             ← Python dependencies
├── main.py                      ← Controller utama
├── config.py                    ← Konfigurasi (ADAPTIVE)
├── modules/
│   ├── __init__.py
│   └── qos_module.py            ← QoS Module (ADAPTIVE)
├── api/
│   ├── __init__.py
│   └── rest_api.py              ← REST API untuk dashboard
├── dashboard/
│   └── index.html               ← Dashboard UI
└── logs/                        ← Log files (auto-created)
```

---

## ⚡ Quick Start

### **1. Install Dependencies**

```bash
# Install Flask dan CORS
pip install flask flask-cors --break-system-packages

# Atau install semua dari requirements.txt
pip install -r requirements.txt --break-system-packages
```

### **2. Start Controller**

```bash
# Start Ryu controller
ryu-manager main.py
```

### **3. Access Dashboard**

Buka browser:
```
http://localhost:8080
```

Atau dari komputer lain:
```
http://192.168.1.100:8080
```
(Ganti dengan IP Raspberry Pi Anda)

---

## 🔍 Cara Kerja Adaptive Mode

### **Skenario: Traffic Normal**

```
MEASUREMENT (Real-time):
├─ VoIP:  8 Mbps detected
├─ Video: 25 Mbps detected
└─ HTTP:  15 Mbps detected
    Total: 48 Mbps

ADAPTIVE CEILING:
└─ 48 Mbps × 1.2 = 57.6 Mbps

ALLOCATION (% dari 57.6 Mbps):
├─ VoIP:  57.6 × 30% = 17.3 Mbps
├─ Video: 57.6 × 45% = 25.9 Mbps
└─ HTTP:  57.6 × 25% = 14.4 Mbps

✅ Sistem menggunakan 57.6 Mbps, BUKAN fixed 40 Mbps
```

### **Skenario: Low Throughput (Raspberry Pi Constraint)**

```
MEASUREMENT:
└─ Total: 12 Mbps

ADAPTIVE CEILING:
└─ 12 × 1.2 = 14.4 Mbps (bukan 40 Mbps!)

✅ Sistem tidak over-allocate
```

### **Skenario: High Throughput**

```
MEASUREMENT:
└─ Total: 80 Mbps

ADAPTIVE CEILING:
└─ 80 × 1.2 = 96 Mbps

✅ Sistem memanfaatkan bandwidth penuh, tidak dibatasi 40 Mbps
```

---

## 📊 Dashboard Features

### **Parameter yang Ditampilkan:**

1. **Controller Status**
   - Online/Offline indicator
   - Connected switches
   - Active flows

2. **Adaptive Bandwidth** (UTAMA!)
   - Detected bandwidth (real-time)
   - Allocation per class
   - Percentages

3. **QoS Metrics**
   - Throughput
   - Packet counts
   - Response times

4. **Real-time Charts**
   - Bandwidth time series
   - Traffic distribution
   - Flow timeline

5. **Flow Table**
   - Active flows dengan detail

---

## 🧪 Testing

### **Test 1: Generate Traffic**

```bash
# Terminal 1: Start controller
ryu-manager main.py

# Terminal 2: Generate VoIP traffic
iperf3 -c 192.168.1.101 -u -b 20M -t 30 -p 5060

# Terminal 3: Open dashboard
firefox http://localhost:8080
```

### **Test 2: Monitor Adaptive Detection**

Dashboard akan menampilkan:
- Detected bandwidth increasing dari 0 → 24 Mbps
- VoIP allocation adjusting
- Charts updating real-time

---

## 📝 Konfigurasi

### **File: config.py**

```python
# Adaptive Bandwidth Settings
INITIAL_BANDWIDTH_MBPS = 100  # Setup awal (bukan limit!)
MIN_ADAPTIVE_BANDWIDTH_MBPS = 10  # Safety floor
ADAPTIVE_CEILING_MULTIPLIER = 1.2  # 120% dari measured

# Traffic Classes
GUARANTEED_PERCENTAGES = {
    'VoIP':  0.30,  # 30%
    'Video': 0.45,  # 45%
    'HTTP':  0.25   # 25%
}

# Minimum Guarantees
MIN_GUARANTEED_MBPS = {
    'VoIP': 2,   # Minimum 2 Mbps
    'Video': 5,  # Minimum 5 Mbps
    'HTTP': 3    # Minimum 3 Mbps
}
```

---

## 🎓 Untuk Laporan TA

### **Highlight Points:**

1. **Adaptive Bandwidth Detection**
   > "Sistem secara real-time mendeteksi bandwidth tersedia dan menyesuaikan 
   > alokasi berdasarkan pengukuran aktual, tidak dibatasi nilai tetap."

2. **Work-Conserving WFQ**
   > "Bandwidth yang tidak digunakan oleh kelas idle akan diredistribusikan 
   > ke kelas aktif sesuai bobot, memastikan utilisasi optimal."

3. **Professional Dashboard**
   > "Dashboard terintegrasi menampilkan visualisasi real-time dengan charts 
   > dan graphs untuk monitoring kinerja sistem."

4. **Sesuai Proposal**
   > "Implementasi 100% sesuai dengan proposal yang diajukan, dengan 
   > peningkatan berupa adaptive bandwidth detection."

---

## ❓ Troubleshooting

### **Problem: Dashboard tidak muncul**

```bash
# Check API server
netstat -tulpn | grep 8080

# Check firewall
sudo ufw allow 8080/tcp

# Restart controller
pkill -f ryu-manager
ryu-manager main.py
```

### **Problem: Data tidak update**

```bash
# Test API manually
curl http://localhost:8080/dashboard/overview

# Check QoS module
grep "QoS Module Initialized" logs/sdwn_controller.log
```

### **Problem: Adaptive bandwidth always 0**

**Reason:** Tidak ada traffic

**Solution:**
```bash
# Generate test traffic
iperf3 -c 192.168.1.101 -u -b 10M -t 60 -p 5060
```

---

## 📚 Dokumentasi Lengkap

Baca file `INSTALLATION.md` untuk panduan instalasi detail dan troubleshooting lengkap.

---

## 📞 Support

**Author**: Yanuardi (221344031)  
**Pembimbing**: Taufik Irfan, S.ST., M.T  
**Institution**: Politeknik Negeri Bandung  
**Year**: 2025

---

## 🎉 Summary

Package ini berisi:
- ✅ Adaptive QoS Module (NO 40 Mbps limit)
- ✅ Professional Dashboard dengan charts
- ✅ REST API untuk monitoring
- ✅ Ready to use - tinggal extract & run

**Selamat mengerjakan Tugas Akhir!** 🚀
