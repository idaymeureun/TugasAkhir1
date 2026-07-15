#!/usr/bin/env python3
"""
==============================================================================
QoS Module - Adaptive Dynamic Bandwidth Allocation [FIXED v2]
==============================================================================
Author: Yanuardi (221344031)
 
PERUBAHAN dari versi sebelumnya:
  - [FIX] Tambah threshold kongesti 80% secara eksplisit sesuai proposal
          (sebelumnya logika hanya berdasarkan delta bytes dan hysteresis,
           tanpa pengecekan utilisasi 80% yang disebut di proposal)
  - Tidak ada perubahan pada algoritma WFQ — tetap adaptif seperti sebelumnya
 
Implements Work-Conserving Weighted Fair Queuing (WFQ) dengan:
- Guaranteed bandwidth PERCENTAGES (bukan fixed Mbps)
- Dynamic bandwidth measurement dan ceiling adjustment
- Hysteresis-based stability
- OpenFlow Meters dengan adaptive rate limits
- [FIX] Congestion threshold 80% dengan log eksplisit
==============================================================================
"""
 
import logging
import time
from collections import deque
import config
 
logger = logging.getLogger(__name__)
 
# Threshold kongesti dari proposal: 80%
CONGESTION_THRESHOLD = 0.80
 
 
class QoSModule:
    """
    Adaptive Dynamic Bandwidth Allocation Module
    Tidak ada hard limit — bandwidth adaptif terhadap kondisi jaringan.
    """
 
    def __init__(self, datapath):
        self.datapath = datapath
        self.dpid     = datapath.id
        self.ofproto  = datapath.ofproto
        self.parser   = datapath.ofproto_parser
 
        self.flow_stats           = {}
        self.flow_stats_dashboard = {}
        self.previous_flow_stats  = {}
 
        self.bandwidth_allocations = {
            cls: config.MIN_GUARANTEED_MBPS[cls]
            for cls in ['VoIP', 'Video', 'HTTP']
        }
 
        self.active_hold_timers = {'VoIP': 0, 'Video': 0, 'HTTP': 0}
        self.hold_cycles        = config.HOLD_CYCLES
 
        self.measured_bandwidth_history = {
            'VoIP' : deque(maxlen=config.BANDWIDTH_MEASUREMENT_WINDOW),
            'Video': deque(maxlen=config.BANDWIDTH_MEASUREMENT_WINDOW),
            'HTTP' : deque(maxlen=config.BANDWIDTH_MEASUREMENT_WINDOW)
        }
 
        self.detected_total_bandwidth_bps  = config.INITIAL_BANDWIDTH_BPS
        self.previous_detected_bandwidth   = config.INITIAL_BANDWIDTH_BPS
        self.last_measurement_time         = time.time()
 
        self.meter_stats = {
            mid: {'flow_count':0, 'packet_in_count':0, 'byte_in_count':0,
                  'duration_sec':0, 'bitrate_mbps':0.0}
            for mid in [1, 2, 3]
        }
        self.prev_meter_bytes = {1:0, 2:0, 3:0}
        self.prev_meter_time  = time.time()
 
        self.adjustment_count     = 0
        self.last_adjustment_time = 0
        self.response_times       = []        # waktu komputasi Python (ms) — lama
        self.response_times_e2e   = []        # FIX v3: waktu e2e (request → MeterMod) sesuai proposal
 
        # FIX v3: Timestamp T1 dari main.py (saat OFPFlowStatsRequest dikirim)
        self._last_request_t1 = 0.0
 
        # FIX: simpan riwayat kongesti untuk dashboard
        self.congestion_history = deque(maxlen=60)   # last 60 cycles
 
        logger.info("=" * 70)
        logger.info("QoS Module Initialized - ADAPTIVE BANDWIDTH MODE [v2]")
        logger.info(f"   Congestion Threshold (proposal): {int(CONGESTION_THRESHOLD*100)}%  [FIX]")
        logger.info(f"   Initial Bandwidth Pool : {config.INITIAL_BANDWIDTH_MBPS} Mbps")
        logger.info(f"   Minimum Adaptive Floor : {config.MIN_ADAPTIVE_BANDWIDTH_MBPS} Mbps")
        logger.info("=" * 70)
 
    # =========================================================================
    # SETUP
    # =========================================================================
 
    def setup_meters(self):
        logger.info("Creating initial adaptive meters...")
        guarantees = {}
        for cls, pct in config.GUARANTEED_PERCENTAGES.items():
            min_bps = config.MIN_GUARANTEED_MBPS[cls] * 1_000_000
            pct_bps = int(config.INITIAL_BANDWIDTH_BPS * pct)
            guarantees[cls] = max(min_bps, pct_bps)
 
        meter_map = {'VoIP': config.METER_VOIP, 'Video': config.METER_VIDEO, 'HTTP': config.METER_HTTP}
        for cls, meter_id in meter_map.items():
            rate_kbps  = int(guarantees[cls] / 1000)
            burst_kbps = int(rate_kbps * config.BURST_PERCENTAGE)
            bands = [self.parser.OFPMeterBandDrop(rate=rate_kbps, burst_size=burst_kbps)]
            mod   = self.parser.OFPMeterMod(
                datapath = self.datapath,
                command  = self.ofproto.OFPMC_ADD,
                flags    = self.ofproto.OFPMF_KBPS | self.ofproto.OFPMF_BURST,
                meter_id = meter_id,
                bands    = bands
            )
            self.datapath.send_msg(mod)
            logger.info(f"  Meter {meter_id} ({cls}): {rate_kbps} kbps (burst: {burst_kbps} kbps)")
        logger.info("Adaptive meters created")
 
    def install_management_flows(self):
        ofproto = self.ofproto
        parser  = self.parser
        bypass  = [parser.OFPActionOutput(ofproto.OFPP_NORMAL)]
 
        def bf(match, prio):
            inst = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, bypass)]
            self.datapath.send_msg(parser.OFPFlowMod(
                self.datapath, priority=prio, match=match,
                instructions=inst, idle_timeout=0, hard_timeout=0
            ))
 
        bf(parser.OFPMatch(eth_type=0x0806), 65535)
        for p in [67, 68]:
            bf(parser.OFPMatch(eth_type=0x0800, ip_proto=17, udp_dst=p), 65534)
            bf(parser.OFPMatch(eth_type=0x0800, ip_proto=17, udp_src=p), 65534)
        bf(parser.OFPMatch(eth_type=0x0800, ip_proto=17, udp_dst=53), 65533)
        bf(parser.OFPMatch(eth_type=0x0800, ip_proto=17, udp_src=53), 65533)
        rest_port = getattr(config, 'REST_API_PORT', 8000)
        bf(parser.OFPMatch(eth_type=0x0800, ip_proto=6, tcp_dst=rest_port), 65532)
        bf(parser.OFPMatch(eth_type=0x0800, ip_proto=6, tcp_src=rest_port), 65532)
        for op in [6633, 6653]:
            bf(parser.OFPMatch(eth_type=0x0800, ip_proto=6, tcp_dst=op), 65531)
            bf(parser.OFPMatch(eth_type=0x0800, ip_proto=6, tcp_src=op), 65531)
        # ICMP bypass dihapus agar ICMP flood terdeteksi oleh security module
        # via packet_in handler. ICMP normal (ping management) tetap bisa jalan
        # karena packet_in rate limiter hanya membuang excess, bukan memblokir semua.
        # ICMPv6 (ip_proto=58) tetap di-bypass karena dibutuhkan untuk IPv6 neighbor discovery
        bf(parser.OFPMatch(eth_type=0x86DD, ip_proto=58), 65529)
        logger.info("Management bypass flows installed (ICMP bypass removed for flood detection)")
 
    def install_qos_flows(self):
        logger.info("Installing QoS flows...")
        self.install_management_flows()

        # [FIX v8 - SYN Mirror] Pasang flow TCP SYN mirror SEBELUM flow QoS utama.
        # Priority = QoS priority + 1 agar match lebih dulu dari flow meter.
        # Paket TCP SYN ke port QoS dikirim ke CONTROLLER (untuk deteksi keamanan)
        # sekaligus di-NORMAL (diteruskan ke jaringan) dalam satu flow.
        # Ini memastikan security module menerima packet_in untuk setiap SYN
        # meskipun ada flow QoS priority tinggi di tabel yang sama.
        for port in config.VOIP_PORTS:
            self._install_syn_mirror_flow(port, config.PRIORITY_VOIP + 1)
        for port in config.VIDEO_PORTS:
            self._install_syn_mirror_flow(port, config.PRIORITY_VIDEO + 1)
        for port in config.HTTP_PORTS:
            self._install_syn_mirror_flow(port, config.PRIORITY_HTTP + 1)

        # Flow QoS utama (meter enforcement) untuk semua traffic non-SYN
        for port in config.VOIP_PORTS:
            self._install_flow_with_meter(17, port, config.PRIORITY_VOIP,  config.METER_VOIP)
            self._install_flow_with_meter(6,  port, config.PRIORITY_VOIP,  config.METER_VOIP)
        for port in config.VIDEO_PORTS:
            self._install_flow_with_meter(6, port, config.PRIORITY_VIDEO, config.METER_VIDEO)
            self._install_flow_with_meter(17, port, config.PRIORITY_VIDEO, config.METER_VIDEO)
        for port in config.HTTP_PORTS:
            self._install_flow_with_meter(6, port, config.PRIORITY_HTTP,  config.METER_HTTP)
        logger.info("QoS flows + SYN mirror flows installed")

    def _install_syn_mirror_flow(self, port, priority):
        """
        [FIX v8] Pasang flow TCP SYN mirror ke port QoS.

        Match  : TCP SYN (tcp_flags=0x002/0x002) menuju dst port QoS
        Action : OUTPUT ke CONTROLLER (packet_in untuk security) + NORMAL (forward)
        Priority: QoS priority + 1 (lebih tinggi dari flow meter utama)

        Dengan flow ini, setiap paket TCP SYN ke port QoS tetap naik ke
        controller sebagai packet_in sehingga security module dapat menghitung
        pkt_qos_counter dan mendeteksi QOS_SYN_FLOOD tanpa mengorbankan
        forwarding normal maupun meter enforcement untuk traffic established.
        """
        ofproto = self.ofproto
        parser  = self.parser

        # Match: TCP SYN flag (bits=0x002, mask=0x002) ke dst port QoS
        # tcp_flags field: value=SYN(2), mask=SYN(2) → hanya paket SYN
        try:
            match = parser.OFPMatch(
                eth_type=0x0800,
                ip_proto=6,
                tcp_dst=port,
                tcp_flags=(0x002, 0x002)   # SYN flag only
            )
        except Exception:
            # Fallback: OVS versi lama mungkin tidak support tcp_flags match
            # Gunakan match tanpa flag filter — semua TCP ke port ini mirror ke controller
            match = parser.OFPMatch(
                eth_type=0x0800,
                ip_proto=6,
                tcp_dst=port
            )
            logger.warning(f"[SYN_MIRROR] tcp_flags match tidak didukung untuk port {port}, "
                           f"fallback ke match semua TCP")

        # Action: kirim ke controller (max_len=128 byte cukup untuk header)
        # lalu NORMAL untuk forward ke tujuan
        actions = [
            parser.OFPActionOutput(ofproto.OFPP_CONTROLLER, 128),
            parser.OFPActionOutput(ofproto.OFPP_NORMAL)
        ]
        inst = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, actions)]

        self.datapath.send_msg(parser.OFPFlowMod(
            self.datapath,
            priority     = priority,
            match        = match,
            instructions = inst,
            idle_timeout = 0,
            hard_timeout = 0
        ))
        logger.info(f"  SYN mirror flow: TCP SYN → port {port} (priority={priority}) → CONTROLLER+NORMAL")
 
    def _install_flow_with_meter(self, proto, port, priority, meter_id):
        actions = [self.parser.OFPActionOutput(self.ofproto.OFPP_NORMAL)]
        inst    = [
            self.parser.OFPInstructionMeter(meter_id, self.ofproto.OFPIT_METER),
            self.parser.OFPInstructionActions(self.ofproto.OFPIT_APPLY_ACTIONS, actions)
        ]
        if proto == 6:
            match_src = self.parser.OFPMatch(eth_type=0x0800, ip_proto=proto, tcp_src=port)
            match_dst = self.parser.OFPMatch(eth_type=0x0800, ip_proto=proto, tcp_dst=port)
        else:
            match_src = self.parser.OFPMatch(eth_type=0x0800, ip_proto=proto, udp_src=port)
            match_dst = self.parser.OFPMatch(eth_type=0x0800, ip_proto=proto, udp_dst=port)
 
        for match in [match_src, match_dst]:
            self.datapath.send_msg(self.parser.OFPFlowMod(
                self.datapath, priority=priority, match=match,
                instructions=inst, idle_timeout=0, hard_timeout=0,
                flags=self.ofproto.OFPFF_SEND_FLOW_REM
            ))
 
    # =========================================================================
    # STATISTICS
    # =========================================================================
 
    def handle_flow_stats(self, stats, t1=0.0):
        """
        Proses balasan statistik flow dari switch.
        FIX v3: Terima t1 (timestamp saat OFPFlowStatsRequest dikirim).
                Disimpan sebagai _last_request_t1 untuk digunakan adjust_bandwidth()
                menghitung response time end-to-end yang benar (bukan hanya Python compute time).
        """
        # T2a: Waktu reply diterima — bagian dari e2e response time
        self._last_request_t1 = t1 if t1 > 0 else time.time()

        self.flow_stats           = {}
        self.flow_stats_dashboard = {}
        temp_meters = {m: {'flow_count':0,'packet_in_count':0,'byte_in_count':0,'duration_sec':0}
                       for m in [1,2,3]}

        # DEBUG: log jumlah total stat entry yang diterima
        logger.info(f"[FLOW_STATS] Received {len(stats)} flow entries from OVS")
        skipped_priority = 0
        skipped_port     = 0
        skipped_syn      = 0
        accepted         = 0

        # [FIX] Flow SYN-mirror dipasang pada priority QoS+1 (lihat
        # _install_syn_mirror_flow). Match-nya (tcp_dst=port, tanpa tcp_src)
        # PERSIS sama dengan match flow meter utama arah masuk (match_dst),
        # sehingga key (ip_proto, tcp_src, tcp_dst) di self.flow_stats akan
        # BERTABRAKAN dan saling menimpa byte_count satu sama lain. Karena
        # SYN-mirror hanya menghitung beberapa paket SYN kecil (bukan bulk
        # data), byte_count flow meter yang sebenarnya bisa tertimpa dan
        # membuat measured_bps terbaca sangat rendah → adaptive ceiling
        # tidak pernah naik (work-conserving gagal) walau trafik asli besar.
        # Solusi: exclude flow SYN-mirror dari statistik QoS berdasarkan
        # priority eksak (priority+1), bukan range.
        syn_mirror_priorities = {
            config.PRIORITY_VOIP  + 1,
            config.PRIORITY_VIDEO + 1,
            config.PRIORITY_HTTP  + 1,
        }

        for stat in stats:
            match    = stat.match
            priority = stat.priority
            if priority in syn_mirror_priorities:
                skipped_syn += 1
                continue
            if priority < config.PRIORITY_HTTP or priority > config.PRIORITY_VOIP:
                skipped_priority += 1
                continue
 
            ip_proto = match.get('ip_proto',  0)
            tcp_src  = match.get('tcp_src',   0)
            tcp_dst  = match.get('tcp_dst',   0)
            udp_src  = match.get('udp_src',   0)
            udp_dst  = match.get('udp_dst',   0)
            ipv4_src = match.get('ipv4_src',  '0.0.0.0')
 
            port = 0
            if ip_proto == 6:
                port = tcp_src if tcp_src != 0 else tcp_dst
            elif ip_proto == 17:
                port = udp_src if udp_src != 0 else udp_dst
            if port == 0:
                skipped_port += 1
                continue

            meter_id = 3
            if port in config.VOIP_PORTS:
                meter_id = 1
            # [FIX] Video UDP (proto==17) sekarang dapat meter_id=2 yang benar
            elif port in config.VIDEO_PORTS:
                meter_id = 2

            duration_sec = stat.duration_sec + (stat.duration_nsec / 1_000_000_000)

            fk = (ip_proto, tcp_src if tcp_src != 0 else udp_src,
                            tcp_dst if tcp_dst != 0 else udp_dst)
            self.flow_stats[fk] = {
                'packet_count': stat.packet_count,
                'byte_count'  : stat.byte_count,
                'duration_sec': stat.duration_sec,
                'duration_nsec':stat.duration_nsec,
                'ip_proto'    : ip_proto,
                'src_ip'      : ipv4_src if isinstance(ipv4_src, str) else '0.0.0.0',
            }

            # [FIX v9] fk_dash sebelumnya hanya (port, ip_proto) tanpa
            # membedakan arah flow (udp_src=port vs udp_dst=port). Karena
            # _install_flow_with_meter() selalu memasang DUA flow rule per
            # port (match_src dan match_dst), keduanya jatuh ke fk_dash yang
            # SAMA dan saling menimpa (bukan menjumlah) di dictionary ini —
            # sehingga byte_count/packet_count yang tampil di tabel Flow
            # Statistics dashboard bisa jauh lebih kecil dari trafik asli
            # (mis. flow udp_dst=1935 berisi 219 MB tertimpa flow
            # udp_src=1935 yang nyaris kosong).
            # Solusi: akumulasi (+=) kedua arah ke satu baris per port,
            # bukan overwrite (=).
            fk_dash   = (port, ip_proto, '0.0.0.0', '0.0.0.0')
            prev_dash = self.flow_stats_dashboard.get(fk_dash)
            if prev_dash:
                self.flow_stats_dashboard[fk_dash] = {
                    'packet_count': prev_dash['packet_count'] + stat.packet_count,
                    'byte_count'  : prev_dash['byte_count']   + stat.byte_count,
                    'duration_sec': max(prev_dash['duration_sec'], duration_sec),
                    'priority'    : priority,
                    'meter_id'    : meter_id,
                    'ip_proto'    : ip_proto,
                    'src_ip'      : ipv4_src if isinstance(ipv4_src, str) and ipv4_src != '0.0.0.0' else prev_dash.get('src_ip', '0.0.0.0'),
                    'dst_ip'      : (match.get('ipv4_dst', '0.0.0.0') or prev_dash.get('dst_ip', '0.0.0.0')),
                }
            else:
                self.flow_stats_dashboard[fk_dash] = {
                    'packet_count': stat.packet_count,
                    'byte_count'  : stat.byte_count,
                    'duration_sec': duration_sec,
                    'priority'    : priority,
                    'meter_id'    : meter_id,
                    'ip_proto'    : ip_proto,
                    'src_ip'      : ipv4_src if isinstance(ipv4_src, str) else '0.0.0.0',
                    'dst_ip'      : match.get('ipv4_dst', '0.0.0.0') or '0.0.0.0',
                }

            accepted += 1
            temp_meters[meter_id]['flow_count']      += 1
            temp_meters[meter_id]['packet_in_count'] += stat.packet_count
            temp_meters[meter_id]['byte_in_count']   += stat.byte_count
            if duration_sec > temp_meters[meter_id]['duration_sec']:
                temp_meters[meter_id]['duration_sec'] = duration_sec

        # DEBUG: summary
        logger.info(f"[FLOW_STATS] accepted={accepted}, "
                    f"skipped_priority={skipped_priority}, skipped_port={skipped_port}, "
                    f"skipped_syn_mirror={skipped_syn}")
 
        now     = time.time()
        elapsed = now - self.prev_meter_time
        for mid in [1, 2, 3]:
            curr  = temp_meters[mid]['byte_in_count']
            delta = max(0, curr - self.prev_meter_bytes.get(mid, 0))
            temp_meters[mid]['bitrate_mbps'] = (delta * 8) / elapsed / 1e6 if elapsed > 0 else 0.0
            self.prev_meter_bytes[mid] = curr
        self.prev_meter_time = now
        self.meter_stats     = temp_meters
 
    # =========================================================================
    # CORE QoS LOGIC — Adaptive WFQ + Congestion Threshold
    # =========================================================================
 
    def _measure_bandwidth(self, class_deltas, elapsed_time):
        measured_bps = {}
        for cls in ['VoIP', 'Video', 'HTTP']:
            delta = class_deltas[cls]
            bps   = (delta * 8) / elapsed_time if elapsed_time > 0 else 0
            measured_bps[cls] = bps
            self.measured_bandwidth_history[cls].append(bps)
        return measured_bps
 
    def _calculate_adaptive_ceiling(self, measured_bps):
        total_measured = sum(measured_bps.values())
        ceiling        = int(total_measured * config.ADAPTIVE_CEILING_MULTIPLIER)
        ceiling        = max(ceiling, config.MIN_ADAPTIVE_BANDWIDTH_BPS)
 
        avg_total = 0
        for cls in ['VoIP', 'Video', 'HTTP']:
            if self.measured_bandwidth_history[cls]:
                avg_total += sum(self.measured_bandwidth_history[cls]) / len(self.measured_bandwidth_history[cls])
 
        avg_ceiling = max(int(avg_total * config.ADAPTIVE_CEILING_MULTIPLIER),
                          config.MIN_ADAPTIVE_BANDWIDTH_BPS)
        return max(ceiling, avg_ceiling)
 
    def adjust_bandwidth(self):
        """
        Adaptive WFQ bandwidth adjustment.
 
        FIX v2: Tambah pengecekan threshold kongesti 80% (sesuai proposal).
        Bila utilisasi melebihi 80%, log peringatan kongesti secara eksplisit.
        """
        start_time   = time.time()
        elapsed_time = start_time - self.last_measurement_time
 
        logger.info("=" * 70)
        logger.info("ADAPTIVE QoS BANDWIDTH ADJUSTMENT [v2]")
        logger.info("=" * 70)
 
        # 1. Delta bytes per kelas
        class_deltas = {'VoIP': 0, 'Video': 0, 'HTTP': 0}
        for fk, stats in self.flow_stats.items():
            proto, src, dst = fk
            if proto == 17 and (src in config.VOIP_PORTS or dst in config.VOIP_PORTS):
                cls = 'VoIP'
            # [FIX] Video: cek proto 6 DAN 17 (UDP RTP/RTSP/HLS sekarang ikut dihitung)
            elif (proto == 6 or proto == 17) and (src in config.VIDEO_PORTS or dst in config.VIDEO_PORTS):
                cls = 'Video'
            elif proto == 6 and (src in config.HTTP_PORTS or dst in config.HTTP_PORTS):
                cls = 'HTTP'
            else:
                continue
            curr  = stats.get('byte_count', 0)
            prev  = self.previous_flow_stats.get(fk, {}).get('byte_count', 0)
            class_deltas[cls] += max(0, curr - prev)
 
        # 2. Ukur bandwidth & adaptive ceiling
        measured_bps = self._measure_bandwidth(class_deltas, elapsed_time)
        self.detected_total_bandwidth_bps = self._calculate_adaptive_ceiling(measured_bps)
 
        logger.info(f"Adaptive Bandwidth Detected: {self.detected_total_bandwidth_bps/1e6:.2f} Mbps")
        logger.info(f"  VoIP={measured_bps['VoIP']/1e6:.2f}M  "
                    f"Video={measured_bps['Video']/1e6:.2f}M  "
                    f"HTTP={measured_bps['HTTP']/1e6:.2f}M")
 
        # ==============================================================
        # FIX: Threshold kongesti 80% (sesuai proposal)
        # ==============================================================
        total_used_bps = sum(measured_bps.values())
        if self.detected_total_bandwidth_bps > 0:
            utilisation = total_used_bps / self.detected_total_bandwidth_bps
        else:
            utilisation = 0.0
 
        self.congestion_history.append({
            'timestamp'  : start_time,
            'utilisation': round(utilisation, 4)
        })
 
        if utilisation >= CONGESTION_THRESHOLD:
            logger.warning(
                f"[CONGESTION] Utilisasi {utilisation*100:.1f}% >= "
                f"threshold {int(CONGESTION_THRESHOLD*100)}% — "
                f"Bandwidth adjustment diprioritaskan"
            )
        else:
            logger.info(f"Utilisasi jaringan: {utilisation*100:.1f}% "
                        f"(threshold {int(CONGESTION_THRESHOLD*100)}%)")
        # ==============================================================
 
        # 3. Guaranteed bandwidth per kelas
        guarantees = {}
        for cls, pct in config.GUARANTEED_PERCENTAGES.items():
            guaranteed_bps = int(self.detected_total_bandwidth_bps * pct)
            min_bps        = config.MIN_GUARANTEED_MBPS[cls] * 1_000_000
            guarantees[cls] = max(guaranteed_bps, min_bps)
 
        # 4. Hysteresis
        active_classes = []
        for cls in ['VoIP', 'Video', 'HTTP']:
            delta = class_deltas[cls]
            if delta > config.ACTIVE_THRESHOLD_BYTES:
                self.active_hold_timers[cls] = self.hold_cycles
            elif self.active_hold_timers[cls] > 0:
                self.active_hold_timers[cls] -= 1
            if self.active_hold_timers[cls] > 0:
                active_classes.append(cls)
 
        logger.info(f"Traffic Deltas (bytes): {class_deltas}")
        logger.info(f"Hold Timers           : {self.active_hold_timers}")
        logger.info(f"Active Classes        : {active_classes}")
 
        # 5. Excess dari kelas idle
        idle_classes = [c for c in ['VoIP', 'Video', 'HTTP'] if c not in active_classes]
        excess       = sum(guarantees[c] for c in idle_classes)
        logger.info(f"Excess Bandwidth: {excess/1e6:.2f} Mbps")
 
        # 6. Redistribusi WFQ
        allocations = {}
        if not active_classes:
            allocations = {c: config.KEEP_ALIVE_RATE_BPS for c in ['VoIP', 'Video', 'HTTP']}
        else:
            total_weight = sum(config.REDISTRIBUTION_WEIGHTS[c] for c in active_classes)
            for cls in ['VoIP', 'Video', 'HTTP']:
                if cls in active_classes:
                    bonus = int(config.REDISTRIBUTION_WEIGHTS[cls] / total_weight * excess)
                    allocations[cls] = guarantees[cls] + bonus
                    logger.info(f"  {cls}: {allocations[cls]/1e6:.2f} Mbps "
                                f"(Base {guarantees[cls]/1e6:.2f} + Bonus {bonus/1e6:.2f})")
                else:
                    allocations[cls] = config.KEEP_ALIVE_RATE_BPS
                    logger.info(f"  {cls}: {allocations[cls]/1e6:.2f} Mbps (keep-alive)")
 
        # 7. Update meters
        self._update_meters(allocations)
        self.previous_flow_stats  = {k: v.copy() for k, v in self.flow_stats.items()}
        self.last_measurement_time = start_time
 
        # T2: Waktu setelah MeterMod dikirim ke OVS
        end_time = time.time()
 
        # Response time Python-only (compute time) — untuk referensi internal
        resp_ms_compute = (end_time - start_time) * 1000
        self.response_times.append(resp_ms_compute)
 
        # FIX v3: Response time end-to-end (T1 → T2) sesuai proposal
        # T1 = saat OFPFlowStatsRequest dikirim (dicatat di main.py → _request_stats)
        # T2 = saat OFPMeterMod selesai dikirim ke OVS (sekarang)
        # Ini yang dimaksud proposal: "300–500 ms dari flow_mod timestamp"
        if self._last_request_t1 > 0:
            resp_ms_e2e = (end_time - self._last_request_t1) * 1000
        else:
            resp_ms_e2e = resp_ms_compute   # fallback bila T1 belum diset
 
        self.response_times_e2e.append(resp_ms_e2e)
        self.adjustment_count    += 1
        self.last_adjustment_time = end_time
 
 
        logger.info("=" * 70 + "\n")
 
        self.bandwidth_allocations = {cls: alloc/1e6 for cls, alloc in allocations.items()}
 
        return {
            'timestamp'               : end_time,
            'allocations'             : allocations,
            'allocations_mbps'        : self.bandwidth_allocations,
            'detected_bandwidth_mbps' : self.detected_total_bandwidth_bps / 1e6,
            'measured_bps'            : measured_bps,
            'active_classes'          : active_classes,
            'idle_classes'            : idle_classes,
            'deltas'                  : class_deltas,
            'response_time_ms'        : resp_ms_e2e,         # e2e untuk proposal
            'response_time_compute_ms': resp_ms_compute,     # Python-only untuk debug
            'adjustment_count'        : self.adjustment_count,
            'utilisation_pct'         : round(utilisation * 100, 2),
            'congestion_alert'        : utilisation >= CONGESTION_THRESHOLD  # FIX
        }
 
    def _update_meters(self, allocations):
        meter_map = {'VoIP': config.METER_VOIP, 'Video': config.METER_VIDEO, 'HTTP': config.METER_HTTP}
        for cls, meter_id in meter_map.items():
            rate_kbps  = max(1000, int(allocations.get(cls, config.KEEP_ALIVE_RATE_BPS) / 1000))
            burst_kbps = max(1000, int(rate_kbps * config.BURST_PERCENTAGE))
            bands = [self.parser.OFPMeterBandDrop(rate=rate_kbps, burst_size=burst_kbps)]
            mod   = self.parser.OFPMeterMod(
                datapath = self.datapath,
                command  = self.ofproto.OFPMC_MODIFY,
                flags    = self.ofproto.OFPMF_KBPS | self.ofproto.OFPMF_BURST,
                meter_id = meter_id,
                bands    = bands
            )
            self.datapath.send_msg(mod)
 
    # =========================================================================
    # MONITORING
    # =========================================================================
 
    def get_statistics(self):
        # Waktu e2e (sesuai proposal: target 300-500 ms)
        e2e = self.response_times_e2e
        avg_e2e = sum(e2e) / len(e2e) if e2e else 0
        min_e2e = min(e2e)            if e2e else 0
        max_e2e = max(e2e)            if e2e else 0
 
        # Waktu komputasi Python saja (untuk referensi debug)
        cp = self.response_times
        avg_cp = sum(cp) / len(cp) if cp else 0
 
        return {
            'adaptive_mode'           : True,
            'detected_bandwidth_mbps' : self.detected_total_bandwidth_bps / 1e6,
            'allocations_mbps'        : self.bandwidth_allocations,
            'active_timers'           : self.active_hold_timers,
            'adjustment_count'        : self.adjustment_count,
 
            # FIX v3: e2e response time — ini yang dipakai untuk evaluasi proposal
            'avg_response_time_ms'    : avg_e2e,
            'min_response_time_ms'    : min_e2e,
            'max_response_time_ms'    : max_e2e,
            'response_time_target'    : {'min_ms': 300, 'max_ms': 500},
 
            # Waktu Python compute saja (bukan e2e) — untuk debug
            'avg_compute_time_ms'     : avg_cp,
 
            'last_adjustment'         : self.last_adjustment_time,
            'bandwidth_history'       : {cls: list(h) for cls, h in self.measured_bandwidth_history.items()},
            'congestion_history'      : list(self.congestion_history),
            'congestion_threshold_pct': int(CONGESTION_THRESHOLD * 100)
        }
 
    def reset_statistics(self):
        self.response_times     = []
        self.response_times_e2e = []
        self.adjustment_count   = 0
        self.congestion_history.clear()
        self.measured_bandwidth_history = {
            cls: deque(maxlen=config.BANDWIDTH_MEASUREMENT_WINDOW)
            for cls in ['VoIP', 'Video', 'HTTP']
        }
        logger.info("QoS statistics reset")
 
 
if __name__ == "__main__":
    print("QoS Module v2 - Adaptive Dynamic Bandwidth Allocation")
    print("Author: Yanuardi (221344031)")
    print("Fix   : Congestion threshold 80% eksplisit")
