"""
SDWN QoS Controller - Configuration (ADAPTIVE VERSION)
Author: Yanuardi (221344031)

Configuration untuk Adaptive Bandwidth Allocation
- NO hard limit 40 Mbps
- Dynamic bandwidth detection
- Work-Conserving WFQ
"""

import logging
from pathlib import Path

# =============================================================================
# PATHS CONFIGURATION
# =============================================================================
BASE_DIR = Path(__file__).parent
LOGS_DIR = BASE_DIR / "logs"
LOGS_DIR.mkdir(exist_ok=True)

LOG_FILE = str(LOGS_DIR / "sdwn_controller.log")
LOG_LEVEL = "INFO"
LOG_FORMAT = '%(asctime)s - %(name)s - %(levelname)s - %(message)s'

# =============================================================================
# NETWORK & API CONFIGURATION
# =============================================================================
# OpenFlow
CONTROLLER_IP = "0.0.0.0"
CONTROLLER_PORT = 6633

# REST API & Dashboard
REST_API_HOST = "0.0.0.0"
REST_API_PORT = 8000
DASHBOARD_ENABLED = True
CORS_ENABLED = True
CORS_ORIGINS = "*"

# =============================================================================
# QoS CONFIGURATION - ADAPTIVE MODE
# =============================================================================
QOS_ENABLED = True

# ADAPTIVE BANDWIDTH (NO HARD LIMIT)
# Instead of fixed 40 Mbps, system detects bandwidth dynamically
INITIAL_BANDWIDTH_MBPS = 100  # Initial pool (NOT a limit!)
INITIAL_BANDWIDTH_BPS = INITIAL_BANDWIDTH_MBPS * 1_000_000

MIN_ADAPTIVE_BANDWIDTH_MBPS = 10  # Safety floor
MIN_ADAPTIVE_BANDWIDTH_BPS = MIN_ADAPTIVE_BANDWIDTH_MBPS * 1_000_000

ADAPTIVE_CEILING_MULTIPLIER = 1.5  # 120% dari measured traffic
BANDWIDTH_MEASUREMENT_WINDOW = 2     # seconds - smoothing window

# Minimum Guarantees per Class
MIN_GUARANTEED_MBPS = {
    'VoIP': 2,    # 2 Mbps minimum
    'Video': 5,   # 5 Mbps minimum
    'HTTP': 3     # 3 Mbps minimum
}

# Traffic Classification Ports
VOIP_PORTS = [5060, 5061, 5004]
VIDEO_PORTS = [1935, 554, 8554]
HTTP_PORTS = [80, 443, 8080, 8443, 5201]

# Priority Levels
PRIORITY_VOIP = 5000
PRIORITY_VIDEO = 4000
PRIORITY_HTTP = 3500
PRIORITY_DHCP = 200
PRIORITY_ARP = 100
PRIORITY_BASELINE = 5
PRIORITY_TABLE_MISS = 0

# OpenFlow Meter IDs
METER_VOIP = 1
METER_VIDEO = 2
METER_HTTP = 3

# Work-Conserving WFQ - Guaranteed Percentages
GUARANTEED_PERCENTAGES = {
    'VoIP': 0.30,   # 30%
    'Video': 0.45,  # 45%
    'HTTP': 0.25    # 25%
}

# Redistribution Weights
REDISTRIBUTION_WEIGHTS = {
    'VoIP': 30,
    'Video': 45,
    'HTTP': 25
}

# Hysteresis Configuration (Stability)
HOLD_CYCLES = 3  # Hold active status for 5 cycles
ACTIVE_THRESHOLD_BYTES = 2000  # 2 KB per polling interval

# Safe Idle Rate
SAFE_IDLE_RATE_BPS = 2_000_000  # 2 Mbps for idle class
KEEP_ALIVE_RATE_MBPS = 1
KEEP_ALIVE_RATE_BPS = KEEP_ALIVE_RATE_MBPS * 1_000_000

# Burst Configuration
BURST_PERCENTAGE = 1.5  # 100% burst for adaptive mode

# Polling Interval
POLLING_INTERVAL = 2  # seconds

# Adaptive Mode Flags
ADAPTIVE_MODE = True
ALLOW_OVERSUBSCRIPTION = True
USE_MEASURED_BANDWIDTH = True

# Performance Targets (dari proposal)
QOS_RESPONSE_TIME_TARGET_MIN = 300  # ms
QOS_RESPONSE_TIME_TARGET_MAX = 500  # ms

TARGET_THROUGHPUT_MIN_MBPS = 5
TARGET_THROUGHPUT_MAX_MBPS = 10
TARGET_DELAY_MIN = 30   # ms
TARGET_DELAY_MAX = 80   # ms
TARGET_JITTER_MIN = 25  # ms
TARGET_JITTER_MAX = 50  # ms
TARGET_PACKET_LOSS_MIN = 5   # %
TARGET_PACKET_LOSS_MAX = 20  # %

# =============================================================================
# SECURITY CONFIGURATION
# =============================================================================
SECURITY_ENABLED = True  # Enable security module

# [FIX v4] IP Infrastruktur statis — tidak pernah diblok
# HANYA untuk controller, gateway OVS, dan perangkat infrastruktur dengan IP TETAP.
# JANGAN masukkan IP client DHCP di sini.
# Client DHCP dilindungi oleh mekanisme QoS-aware priority (bukan whitelist).
INFRA_IPS = [
    "192.168.1.100",   # Controller Ryu
    "192.168.1.1",     # Gateway LAN (Ethernet)
    "192.168.10.1",    # Gateway WiFi Raspberry Pi — JANGAN diblokir
]

# Anomaly Detection Thresholds
ICMP_FLOOD_THRESHOLD = 100  # packets per second
SYN_FLOOD_THRESHOLD = 50    # SYN packets per second
UDP_FLOOD_THRESHOLD = 200   # UDP packets per second
PORT_SCAN_THRESHOLD = 10    # unique ports accessed

# Security Flow Rules
PRIORITY_SECURITY_BLOCK = 6000  # Higher than QoS priorities
SECURITY_RULE_TIMEOUT = 300     # seconds (5 minutes)

# Packet-in Rate Limiter
# Mencegah flood dari attacker membebani controller Ryu
# sehingga QoS module tetap berjalan normal saat serangan
PACKET_IN_RATE_LIMIT = 200      # max packet_in per detik per src_ip

# Performance Targets (from proposal)
DETECTION_TIME_TARGET_MIN = 1000   # ms
DETECTION_TIME_TARGET_MAX = 3000   # ms
MITIGATION_TIME_TARGET_MIN = 400   # ms
MITIGATION_TIME_TARGET_MAX = 1000  # ms

# For backward compatibility
ANOMALY_ICMP_THRESHOLD = ICMP_FLOOD_THRESHOLD
ANOMALY_SYN_THRESHOLD = SYN_FLOOD_THRESHOLD
ANOMALY_UDP_THRESHOLD = UDP_FLOOD_THRESHOLD

# =============================================================================
# SYSTEM INFORMATION
# =============================================================================
VERSION = "1.1.0-ADAPTIVE"
AUTHOR = "Yanuardi"
NIM = "221344031"
PROJECT_TITLE = "SDWN dengan Dynamic Bandwidth Allocation (Adaptive Mode)"
INSTITUTION = "Politeknik Negeri Bandung"
SUPERVISOR = "Taufik Irfan, S.ST., M.T"
YEAR = 2025

# =============================================================================
# COMPATIBILITY CLASSES (for code using Config.QoS.XXX style)
# =============================================================================

class QoS:
    """QoS Configuration (class wrapper for compatibility)"""
    # Adaptive Bandwidth
    INITIAL_BANDWIDTH_MBPS = INITIAL_BANDWIDTH_MBPS
    INITIAL_BANDWIDTH_BPS = INITIAL_BANDWIDTH_BPS
    MIN_ADAPTIVE_BANDWIDTH_MBPS = MIN_ADAPTIVE_BANDWIDTH_MBPS
    MIN_ADAPTIVE_BANDWIDTH_BPS = MIN_ADAPTIVE_BANDWIDTH_BPS
    ADAPTIVE_CEILING_MULTIPLIER = ADAPTIVE_CEILING_MULTIPLIER
    BANDWIDTH_MEASUREMENT_WINDOW = BANDWIDTH_MEASUREMENT_WINDOW
    
    # Minimum Guarantees
    MIN_GUARANTEED_MBPS = MIN_GUARANTEED_MBPS
    
    # Ports
    VOIP_PORTS = VOIP_PORTS
    VIDEO_PORTS = VIDEO_PORTS
    HTTP_PORTS = HTTP_PORTS
    
    # Priorities
    PRIORITY_VOIP = PRIORITY_VOIP
    PRIORITY_VIDEO = PRIORITY_VIDEO
    PRIORITY_HTTP = PRIORITY_HTTP
    PRIORITY_DHCP = PRIORITY_DHCP
    PRIORITY_ARP = PRIORITY_ARP
    PRIORITY_BASELINE = PRIORITY_BASELINE
    PRIORITY_TABLE_MISS = PRIORITY_TABLE_MISS
    
    # Meters
    METER_VOIP = METER_VOIP
    METER_VIDEO = METER_VIDEO
    METER_HTTP = METER_HTTP
    
    # WFQ
    GUARANTEED_PERCENTAGES = GUARANTEED_PERCENTAGES
    REDISTRIBUTION_WEIGHTS = REDISTRIBUTION_WEIGHTS
    
    # Hysteresis
    HOLD_CYCLES = HOLD_CYCLES
    ACTIVE_THRESHOLD_BYTES = ACTIVE_THRESHOLD_BYTES
    
    # Rates
    SAFE_IDLE_RATE_BPS = SAFE_IDLE_RATE_BPS
    KEEP_ALIVE_RATE_BPS = KEEP_ALIVE_RATE_BPS
    BURST_PERCENTAGE = BURST_PERCENTAGE
    
    # Polling
    POLLING_INTERVAL = POLLING_INTERVAL
    
    # Adaptive Flags
    ADAPTIVE_MODE = ADAPTIVE_MODE


class Network:
    """Network Configuration (class wrapper)"""
    CONTROLLER_IP = CONTROLLER_IP
    CONTROLLER_PORT = CONTROLLER_PORT
    REST_API_HOST = REST_API_HOST
    REST_API_PORT = REST_API_PORT
    DASHBOARD_ENABLED = DASHBOARD_ENABLED


class Security:
    """Security Configuration (class wrapper)"""
    ENABLED = SECURITY_ENABLED
    ICMP_FLOOD_THRESHOLD = ICMP_FLOOD_THRESHOLD
    SYN_FLOOD_THRESHOLD = SYN_FLOOD_THRESHOLD
    UDP_FLOOD_THRESHOLD = UDP_FLOOD_THRESHOLD
    PORT_SCAN_THRESHOLD = PORT_SCAN_THRESHOLD
    PRIORITY_SECURITY_BLOCK = PRIORITY_SECURITY_BLOCK
    SECURITY_RULE_TIMEOUT = SECURITY_RULE_TIMEOUT
    PACKET_IN_RATE_LIMIT = PACKET_IN_RATE_LIMIT
    INFRA_IPS = INFRA_IPS  # [FIX v4]
    # For backward compatibility
    ANOMALY_ICMP_THRESHOLD = ANOMALY_ICMP_THRESHOLD
    ANOMALY_SYN_THRESHOLD = ANOMALY_SYN_THRESHOLD
    ANOMALY_UDP_THRESHOLD = ANOMALY_UDP_THRESHOLD


class System:
    """System Information (class wrapper)"""
    VERSION = VERSION
    AUTHOR = AUTHOR
    NIM = NIM
    PROJECT_TITLE = PROJECT_TITLE
    INSTITUTION = INSTITUTION
    SUPERVISOR = SUPERVISOR
    YEAR = YEAR


if __name__ == "__main__":
    print("=" * 70)
    print(f"SDWN Configuration - {VERSION}")
    print("=" * 70)
    print(f"Author: {AUTHOR} ({NIM})")
    print(f"Supervisor: {SUPERVISOR}")
    print("-" * 70)
    print("🚀 ADAPTIVE BANDWIDTH MODE")
    print(f"   - Initial Pool: {INITIAL_BANDWIDTH_MBPS} Mbps (NOT a limit)")
    print(f"   - Minimum Floor: {MIN_ADAPTIVE_BANDWIDTH_MBPS} Mbps")
    print(f"   - Ceiling Multiplier: {ADAPTIVE_CEILING_MULTIPLIER}x")
    print(f"   - Measurement Window: {BANDWIDTH_MEASUREMENT_WINDOW}s")
    print("-" * 70)
    print(f"Dashboard: http://{REST_API_HOST}:{REST_API_PORT}")
    print("=" * 70)