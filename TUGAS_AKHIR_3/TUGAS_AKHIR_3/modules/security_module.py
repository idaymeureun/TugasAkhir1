#!/usr/bin/env python3
"""
==============================================================================
Security Module - Traffic Anomaly Detection [FIXED v7 - QoS SYN Flood Priority Fix]
==============================================================================
Author: Yanuardi (221344031)

PERUBAHAN (v6 → v7):
  - [FIX QoS PRIORITY] Pindahkan evaluasi QOS_SYN_FLOOD ke SEBELUM SYN_FLOOD
    biasa dalam check_packet_in_threats(). Sebelumnya SYN_FLOOD dievaluasi lebih
    dulu dan memblok IP di OVS — paket berikutnya tidak sampai ke controller
    sehingga pkt_qos_counter tidak pernah cukup untuk deteksi QOS_SYN_FLOOD.
  - Tambah skip logic: IP yang sudah terdeteksi QOS_SYN_FLOOD tidak di-double
    classify sebagai SYN_FLOOD biasa.
  - Tambah logger.debug untuk memantau akumulasi pkt_qos_counter per siklus.

PERUBAHAN (v5 → v6):
  - [FIX QoS SYN FLOOD] Tambah method process_qos_syn_counter() yang
    dipanggil dari main.py saat packet_in rate limit (200 pkt/s) tercapai.
    Sebelumnya paket yang sudah over rate limit langsung di-forward tanpa
    feed ke security module, sehingga pkt_qos_counter tidak pernah mencapai
    threshold 150 pkt/s dan QOS_SYN_FLOOD_VOIP/VIDEO/HTTP tidak terdeteksi.
    Fix ini memisahkan counter QoS SYN (lightweight) dari full process_packet_in
    sehingga deteksi tetap berjalan tanpa membebani controller.

PERUBAHAN (v4 → v5):
  - [FIX PRESISI WAKTU] Menambahkan variabel self.first_packet_time untuk
    mencatat timestamp kedatangan paket pertama dari IP tertentu.
  - Perhitungan detection_time_e2e sekarang menggunakan selisih antara
    waktu saat mitigasi dieksekusi dengan kedatangan paket pertama attacker,
    sehingga hasil deteksi tidak lagi terkunci di angka polling interval (~2000ms)
    melainkan menunjukkan waktu respons yang riil dan akurat.
==============================================================================
"""

import logging
import time
from collections import defaultdict, deque
import config

from ryu.lib.packet import packet, ethernet, ipv4, tcp, udp, icmp as icmp_proto

logger = logging.getLogger(__name__)


class SecurityModule:
    """
    Traffic Anomaly Detection and Mitigation Module — QoS-Aware Isolation.
    """

    SECURITY_BLOCK_PRIORITY = 6000

    def __init__(self, datapath):
        self.datapath = datapath
        self.dpid     = datapath.id
        self.ofproto  = datapath.ofproto
        self.parser   = datapath.ofproto_parser

        # --- Thresholds (dari proposal) ---
        self.ICMP_THRESHOLD      = config.ICMP_FLOOD_THRESHOLD
        self.SYN_THRESHOLD       = config.SYN_FLOOD_THRESHOLD
        self.UDP_THRESHOLD       = config.UDP_FLOOD_THRESHOLD
        self.PORT_SCAN_THRESHOLD = config.PORT_SCAN_THRESHOLD

        self.PORT_SCAN_MIN_RATE_PPS = 5

        # --- Whitelist HANYA untuk infrastruktur statis ---
        self.infra_ips = set(getattr(config, 'INFRA_IPS', []))
        self.infra_ips.update({'127.0.0.1', '::1'})
        logger.info(f"Infrastructure IPs (never blocked): {self.infra_ips}")

        # --- State blokir ---
        self.blocked_threats = set()
        self.blocked_ips     = set()
        self.suspicious_ips  = []

        # --- Log event ---
        self.attack_events = []

        # --- Akurasi ---
        self.true_positives   = 0
        self.false_positives  = 0
        self.total_detections = 0

        # --- Metrik waktu ---
        self.detection_times  = []
        self.mitigation_times = []
        self.total_attacks_detected  = 0
        self.total_attacks_mitigated = 0
        self.last_measurement_time = time.time()

        # --- Packet-in counters ---
        self.pkt_icmp_counter  = defaultdict(int)
        self.pkt_syn_counter   = defaultdict(int)
        self.pkt_udp_counter   = defaultdict(int)
        self.pkt_port_access   = defaultdict(set)
        self.pkt_total_counter = defaultdict(int)
        self.pkt_window_start          = time.time()
        self._window_start_for_measure = time.time()
        self._current_detection_time_ms = 0.0
        
        # [FIX PRESISI WAKTU] Mencatat waktu paket pertama masuk per IP
        self.first_packet_time = {}

        # --- QoS Port Flood counter (terpisah dari counter umum) ---
        # {src_ip: {'VOIP': count, 'VIDEO': count, 'HTTP': count}}
        self.pkt_qos_counter   = defaultdict(lambda: defaultdict(int))
        self.QOS_FLOOD_THRESHOLD = 150  # pkt/s — ambang batas flood ke port QoS

        logger.info("=" * 70)
        logger.info("Security Module [v7 — QoS SYN Flood Priority Fix]")
        logger.info("=" * 70)
        logger.info(f"   ICMP Flood Threshold    : {self.ICMP_THRESHOLD} pkt/s")
        logger.info(f"   SYN  Flood Threshold    : {self.SYN_THRESHOLD}  pkt/s")
        logger.info(f"   UDP  Flood Threshold    : {self.UDP_THRESHOLD} pkt/s")
        logger.info(f"   Port Scan Threshold     : {self.PORT_SCAN_THRESHOLD} ports")
        logger.info("=" * 70)

    # =========================================================================
    # ANALISIS TRAFFIC
    # =========================================================================

    def process_packet_in(self, pkt_data):
        """
        Proses setiap paket table-miss dari packet_in_handler.
        """
        try:
            pkt     = packet.Packet(pkt_data)
            eth_pkt = pkt.get_protocol(ethernet.ethernet)
            if eth_pkt is None or eth_pkt.ethertype != 0x0800:
                return

            ip_pkt = pkt.get_protocol(ipv4.ipv4)
            if ip_pkt is None:
                return

            src_ip = ip_pkt.src
            proto  = ip_pkt.proto

            # [FIX PRESISI WAKTU] Catat kapan paket pertama dari IP ini diterima
            if src_ip not in self.first_packet_time:
                self.first_packet_time[src_ip] = time.time()

            EXCLUDED_PORTS = set(
                config.VOIP_PORTS + config.VIDEO_PORTS + config.HTTP_PORTS
            ) | {53, 67, 68, 6633, 6653, 8000, 8080, 8443}

            self.pkt_total_counter[src_ip] += 1

            if proto == 1:   # ICMP
                self.pkt_icmp_counter[src_ip] += 1

            elif proto == 6:  # TCP
                tcp_pkt = pkt.get_protocol(tcp.tcp)
                if tcp_pkt:
                    dst_port = tcp_pkt.dst_port
                    src_port = tcp_pkt.src_port
                    if dst_port not in EXCLUDED_PORTS and src_port not in EXCLUDED_PORTS:
                        if tcp_pkt.bits & 0x002:  # flag SYN
                            self.pkt_syn_counter[src_ip] += 1
                        self.pkt_port_access[src_ip].add(dst_port)
                    else:
                        # [QoS SYN Flood] Hitung hanya paket SYN ke port QoS
                        if tcp_pkt.bits & 0x002:  # flag SYN
                            if dst_port in config.VOIP_PORTS:
                                self.pkt_qos_counter[src_ip]['VOIP'] += 1
                            elif dst_port in config.VIDEO_PORTS:
                                self.pkt_qos_counter[src_ip]['VIDEO'] += 1
                            elif dst_port in config.HTTP_PORTS:
                                self.pkt_qos_counter[src_ip]['HTTP'] += 1

            elif proto == 17:  # UDP
                udp_pkt = pkt.get_protocol(udp.udp)
                if udp_pkt:
                    dst_port = udp_pkt.dst_port
                    src_port = udp_pkt.src_port
                    if dst_port not in EXCLUDED_PORTS and src_port not in EXCLUDED_PORTS:
                        self.pkt_udp_counter[src_ip] += 1
                        self.pkt_port_access[src_ip].add(dst_port)

        except Exception as e:
            logger.debug(f"process_packet_in error: {e}")


    def process_qos_syn_counter(self, pkt_data):
        """
        [FIX v6 - QoS SYN Flood Counter]
        Lightweight counter khusus untuk paket yang sudah melewati rate limit
        packet_in (>200 pkt/s). Hanya menghitung paket TCP SYN yang menuju
        port QoS (VoIP/Video/HTTP) agar QOS_SYN_FLOOD tetap dapat terdeteksi
        meskipun full process_packet_in tidak dijalankan.

        Dipanggil dari main.py saat rate limit tercapai, SEBELUM forward paket.
        Counter ini digabungkan ke pkt_qos_counter yang sama dengan
        process_packet_in, sehingga check_packet_in_threats mengevaluasinya
        dalam satu window yang sama.
        """
        try:
            pkt    = packet.Packet(pkt_data)
            ip_pkt = pkt.get_protocol(ipv4.ipv4)
            if ip_pkt is None or ip_pkt.proto != 6:
                return

            src_ip  = ip_pkt.src
            tcp_pkt = pkt.get_protocol(tcp.tcp)
            if tcp_pkt is None:
                return

            # Hanya proses flag SYN
            if not (tcp_pkt.bits & 0x002):
                return

            dst_port = tcp_pkt.dst_port

            # Catat waktu paket pertama (untuk akurasi detection time)
            if src_ip not in self.first_packet_time:
                self.first_packet_time[src_ip] = time.time()

            # Akumulasi ke counter QoS per kategori
            if dst_port in config.VOIP_PORTS:
                self.pkt_qos_counter[src_ip]['VOIP'] += 1
            elif dst_port in config.VIDEO_PORTS:
                self.pkt_qos_counter[src_ip]['VIDEO'] += 1
            elif dst_port in config.HTTP_PORTS:
                self.pkt_qos_counter[src_ip]['HTTP'] += 1

        except Exception as e:
            logger.debug(f"process_qos_syn_counter error: {e}")

    def check_packet_in_threats(self):
        """Evaluasi counter dan deteksi ancaman berdasarkan rate pkt/s."""
        now     = time.time()
        elapsed = now - self.pkt_window_start
        if elapsed < 0.5:
            return []

        threats = []
        LEGITIMATE_PORTS = set(
            config.VOIP_PORTS + config.VIDEO_PORTS + config.HTTP_PORTS
        ) | {53, 67, 68, 6633, 6653, 8000, 8080, 8443}

        # --- Port Scan (deteksi PERTAMA agar bisa dipakai sebagai filter) ---
        # Port scan menggunakan TCP SYN ke banyak port, sehingga counter SYN-nya
        # juga akan naik. Dengan mendeteksi port scan lebih dulu, IP yang terbukti
        # port scanner tidak akan salah diklasifikasi sebagai SYN Flood.
        port_scan_ips = set()
        for src_ip, ports in self.pkt_port_access.items():
            total_rate = self.pkt_total_counter.get(src_ip, 0) / elapsed
            suspicious = ports - LEGITIMATE_PORTS
            if (len(suspicious) > self.PORT_SCAN_THRESHOLD
                    and total_rate >= self.PORT_SCAN_MIN_RATE_PPS):
                port_scan_ips.add(src_ip)
                threats.append({
                    'type'         : 'PORT_SCAN',
                    'src_ip'       : src_ip,
                    'ports_scanned': len(suspicious),
                    'severity'     : 'MEDIUM',
                    'first_seen'   : self.first_packet_time.get(src_ip, self.pkt_window_start)
                })
                logger.warning(
                    f"[DETECT] Port Scan: {src_ip} — {len(suspicious)} ports @ {total_rate:.1f} pkt/s"
                )

        # --- QoS Port SYN Flood (PRIORITAS PERTAMA setelah Port Scan) ---
        # [FIX v6] Dievaluasi SEBELUM SYN_FLOOD biasa agar tidak tertutup oleh
        # mitigasi SYN_FLOOD yang memblok IP lebih dulu di OVS, sehingga paket
        # berikutnya tidak sampai ke controller dan QoS counter tidak terakumulasi.
        # Counter diisi oleh process_packet_in DAN process_qos_syn_counter (over rate limit).
        qos_flood_ips = set()
        logger.debug(f"[QoS_FLOOD_CHECK] pkt_qos_counter entries: {len(self.pkt_qos_counter)}")
        for src_ip, cat_counts in self.pkt_qos_counter.items():
            for category, count in cat_counts.items():
                rate = count / elapsed
                logger.debug(f"[QoS_FLOOD_CHECK] {src_ip} {category}: {count} pkts, {rate:.1f} pkt/s (threshold={self.QOS_FLOOD_THRESHOLD})")
                if rate > self.QOS_FLOOD_THRESHOLD:
                    qos_flood_ips.add(src_ip)
                    threats.append({
                        'type'      : f'QOS_SYN_FLOOD_{category}',
                        'src_ip'    : src_ip,
                        'rate_pps'  : rate,
                        'severity'  : 'HIGH' if rate > self.QOS_FLOOD_THRESHOLD * 2 else 'MEDIUM',
                        'first_seen': self.first_packet_time.get(src_ip, self.pkt_window_start)
                    })
                    logger.warning(
                        f"[DETECT] QoS SYN Flood ({category}): {src_ip} @ {rate:.1f} pkt/s"
                    )

        # --- ICMP Flood ---
        for src_ip, count in self.pkt_icmp_counter.items():
            rate = count / elapsed
            if rate > self.ICMP_THRESHOLD:
                threats.append({
                    'type'      : 'ICMP_FLOOD',
                    'src_ip'    : src_ip,
                    'rate_pps'  : rate,
                    'severity'  : 'HIGH' if rate > self.ICMP_THRESHOLD * 2 else 'MEDIUM',
                    'first_seen': self.first_packet_time.get(src_ip, self.pkt_window_start)
                })
                logger.warning(f"[DETECT] ICMP Flood: {src_ip} @ {rate:.1f} pkt/s")

        # --- SYN Flood (skip IP yang sudah terklasifikasi sebagai Port Scan atau QoS Flood) ---
        # Port scanner mengirim SYN ke banyak port sehingga SYN counter-nya ikut naik.
        # QoS SYN Flood sudah ditangani lebih spesifik di atas — tidak perlu double-classify.
        for src_ip, count in self.pkt_syn_counter.items():
            if src_ip in port_scan_ips:
                logger.debug(f"[SKIP SYN_FLOOD] {src_ip} sudah terklasifikasi sebagai PORT_SCAN")
                continue
            if src_ip in qos_flood_ips:
                logger.debug(f"[SKIP SYN_FLOOD] {src_ip} sudah terklasifikasi sebagai QOS_SYN_FLOOD")
                continue
            rate = count / elapsed
            if rate > self.SYN_THRESHOLD:
                threats.append({
                    'type'      : 'SYN_FLOOD',
                    'src_ip'    : src_ip,
                    'rate_pps'  : rate,
                    'severity'  : 'HIGH' if rate > self.SYN_THRESHOLD * 2 else 'MEDIUM',
                    'first_seen': self.first_packet_time.get(src_ip, self.pkt_window_start)
                })
                logger.warning(f"[DETECT] SYN Flood: {src_ip} @ {rate:.1f} pkt/s")

        # --- UDP Flood ---
        for src_ip, count in self.pkt_udp_counter.items():
            rate = count / elapsed
            if rate > self.UDP_THRESHOLD:
                threats.append({
                    'type'      : 'UDP_FLOOD',
                    'src_ip'    : src_ip,
                    'rate_pps'  : rate,
                    'severity'  : 'HIGH' if rate > self.UDP_THRESHOLD * 2 else 'MEDIUM',
                    'first_seen': self.first_packet_time.get(src_ip, self.pkt_window_start)
                })
                logger.warning(f"[DETECT] UDP Flood: {src_ip} @ {rate:.1f} pkt/s")

        # Reset window
        self.pkt_icmp_counter  = defaultdict(int)
        self.pkt_syn_counter   = defaultdict(int)
        self.pkt_udp_counter   = defaultdict(int)
        self.pkt_port_access   = defaultdict(set)
        self.pkt_total_counter = defaultdict(int)
        self.pkt_qos_counter   = defaultdict(lambda: defaultdict(int))  # [QoS Flood] reset
        self.pkt_window_start  = now
        
        # [FIX PRESISI WAKTU] Bersihkan riwayat waktu paket setelah siklus selesai
        self.first_packet_time.clear()

        return threats

    def analyze_traffic(self, flow_stats):
        """Entry point dari _monitor loop di main.py."""
        start_time = time.time()

        threats_detected = self.check_packet_in_threats()

        # [FIX PRESISI WAKTU] Hitung detection time dari paket pertama attacker
        if threats_detected:
            # Ambil waktu terkecil (paling awal) dari semua threat yang terdeteksi
            earliest_packet_time = min([t.get('first_seen', start_time) for t in threats_detected])
            detection_time_e2e = (time.time() - earliest_packet_time) * 1000
        else:
            detection_time_e2e = (time.time() - start_time) * 1000

        self.detection_times.append(detection_time_e2e)
        self._window_start_for_measure = time.time()

        if threats_detected:
            self.total_detections       += len(threats_detected)
            self.total_attacks_detected += len(threats_detected)
            self._current_detection_time_ms = round(detection_time_e2e, 2)
            self._mitigate_threats(threats_detected)

        self.last_measurement_time = start_time
        return {
            'timestamp'        : time.time(),
            'threats'          : threats_detected,
            'detection_time_ms': round(detection_time_e2e, 2),
            'accuracy_pct'     : self.get_accuracy()
        }

    # =========================================================================
    # MITIGASI — QoS-AWARE (FIX v4)
    # =========================================================================

    def _mitigate_threats(self, threats):
        mitigation_start = time.time()

        for threat in threats:
            src_ip      = threat['src_ip']
            threat_type = threat['type']

            if src_ip in self.infra_ips:
                logger.warning(f"[Infra] Skip block {src_ip} ({threat_type}) — infrastructure IP")
                continue

            threat_key = (src_ip, threat_type)
            if threat_key in self.blocked_threats:
                continue

            self._install_qos_aware_block(src_ip, threat_type)
            self.blocked_threats.add(threat_key)
            self.blocked_ips.add(src_ip)

            self.suspicious_ips.append({
                'ip'         : src_ip,
                'timestamp'  : time.time(),
                'threat_type': threat_type
            })
            _mit_per_event = (time.time() - mitigation_start) * 1000
            
            # Hapus keys internal agar JSON rapi
            safe_details = threat.copy()
            safe_details.pop('first_seen', None)
            
            event = {
                'timestamp'         : time.time(),
                'type'              : threat_type,
                'src_ip'            : src_ip,
                'severity'          : threat.get('severity', 'MEDIUM'),
                'details'           : safe_details,
                'detection_time_ms' : self._current_detection_time_ms,
                'mitigation_time_ms': round(_mit_per_event, 3),
            }
            self.attack_events.append(event)
            if len(self.attack_events) > 100:
                self.attack_events = self.attack_events[-100:]

            logger.info(f"[BLOCK] {src_ip} / {threat_type} — priority {self.SECURITY_BLOCK_PRIORITY}")

        mitigation_time = (time.time() - mitigation_start) * 1000
        self.mitigation_times.append(mitigation_time)
        self.total_attacks_mitigated += len(threats)
        logger.info(f"Mitigation Time: {mitigation_time:.2f} ms")

    def _install_qos_aware_block(self, src_ip, threat_type):
        parser  = self.parser
        ofproto = self.ofproto

        priority     = self.SECURITY_BLOCK_PRIORITY
        idle_timeout = config.SECURITY_RULE_TIMEOUT
        hard_timeout = config.SECURITY_RULE_TIMEOUT * 2

        inst = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, [])]
        match = parser.OFPMatch(eth_type=0x0800, ipv4_src=src_ip)
        self._send_flow_mod(match, inst, priority, idle_timeout, hard_timeout)
        logger.info(f"  → DROP ALL IPv4 from {src_ip} (priority={priority})")

    def _send_flow_mod(self, match, inst, priority, idle_timeout, hard_timeout):
        mod = self.parser.OFPFlowMod(
            datapath     = self.datapath,
            priority     = priority,
            match        = match,
            instructions = inst,
            idle_timeout = idle_timeout,
            hard_timeout = hard_timeout
        )
        self.datapath.send_msg(mod)

    # =========================================================================
    # AKURASI
    # =========================================================================

    def confirm_detection(self, src_ip):
        self.true_positives += 1
        logger.info(f"[Accuracy] True Positive: {src_ip}")

    def mark_false_positive(self, src_ip):
        self.false_positives += 1
        self.blocked_ips.discard(src_ip)
        keys = {k for k in self.blocked_threats if k[0] == src_ip}
        self.blocked_threats -= keys
        logger.warning(f"[Accuracy] False Positive: {src_ip} — unblocked")

    def get_accuracy(self):
        total = self.true_positives + self.false_positives
        if total == 0:
            return None
        return round(self.true_positives / total * 100, 2)

    def reset_blocked_ip(self, src_ip):
        self.blocked_ips.discard(src_ip)
        keys = {k for k in self.blocked_threats if k[0] == src_ip}
        self.blocked_threats -= keys

        try:
            ofproto = self.ofproto
            parser  = self.parser

            for match in [
                parser.OFPMatch(eth_type=0x0800, ipv4_src=src_ip),
                parser.OFPMatch(eth_type=0x0800, ip_proto=6,  ipv4_src=src_ip),
                parser.OFPMatch(eth_type=0x0800, ip_proto=17, ipv4_src=src_ip),
                parser.OFPMatch(eth_type=0x0800, ip_proto=1,  ipv4_src=src_ip),
            ]:
                mod = parser.OFPFlowMod(
                    datapath  = self.datapath,
                    command   = ofproto.OFPFC_DELETE,
                    out_port  = ofproto.OFPP_ANY,
                    out_group = ofproto.OFPG_ANY,
                    match     = match
                )
                self.datapath.send_msg(mod)

            logger.info(f"IP unblocked + flow rules deleted from OVS: {src_ip}")
        except Exception as e:
            logger.warning(f"Error deleting flow rules for {src_ip}: {e}")

    # =========================================================================
    # STATISTIK
    # =========================================================================

    def get_statistics(self):
        avg_det = sum(self.detection_times)  / len(self.detection_times)  if self.detection_times  else 0
        max_det = max(self.detection_times)                                if self.detection_times  else 0
        avg_mit = sum(self.mitigation_times) / len(self.mitigation_times) if self.mitigation_times else 0
        max_mit = max(self.mitigation_times)                               if self.mitigation_times else 0

        return {
            'enabled'                 : True,
            'blocked_ips'             : list(self.blocked_ips),
            'suspicious_ips'          : self.suspicious_ips[-20:],
            'attack_events'           : self.attack_events[-50:],
            'total_attacks_detected'  : len(self.attack_events),
            'total_attacks_mitigated' : self.total_attacks_mitigated,
            'avg_detection_time_ms'   : round(avg_det, 2),
            'max_detection_time_ms'   : round(max_det, 2),
            'avg_mitigation_time_ms'  : round(avg_mit, 2),
            'max_mitigation_time_ms'  : round(max_mit, 2),
            'accuracy': {
                'true_positives'  : self.true_positives,
                'false_positives' : self.false_positives,
                'total_detections': self.total_detections,
                'accuracy_pct'    : self.get_accuracy(),
                'target_min_pct'  : 60,
                'target_max_pct'  : 80,
            },
            'thresholds': {
                'icmp_flood': self.ICMP_THRESHOLD,
                'syn_flood' : self.SYN_THRESHOLD,
                'udp_flood' : self.UDP_THRESHOLD,
                'port_scan' : self.PORT_SCAN_THRESHOLD
            },
            'isolation_info': {
                'block_priority'   : self.SECURITY_BLOCK_PRIORITY,
                'qos_min_priority' : config.PRIORITY_HTTP,
                'mode'             : 'qos_aware_below_qos_priority',
                'infra_ips'        : list(self.infra_ips),
            }
        }

    def reset_statistics(self):
        self.detection_times  = []
        self.mitigation_times = []
        self.attack_events    = []
        self.total_attacks_detected  = 0
        self.total_attacks_mitigated = 0
        self.true_positives   = 0
        self.false_positives  = 0
        self.total_detections = 0
        self.first_packet_time.clear()
        self.pkt_qos_counter  = defaultdict(lambda: defaultdict(int))  # [QoS Flood] reset
        logger.info("Security statistics reset")