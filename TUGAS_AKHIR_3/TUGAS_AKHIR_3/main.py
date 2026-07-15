"""
SDWN QoS Controller - ADAPTIVE VERSION with Dashboard [FIXED v3 + QoS SYN Fix]
Author: Yanuardi (221344031)

PERUBAHAN dari versi sebelumnya (v2 → v3):
  - [FIX] Response time QoS diukur end-to-end: dari OFPFlowStatsRequest dikirim
          sampai OFPMeterMod selesai dikirim ke OVS (sesuai proposal: 300–500 ms)
          Sebelumnya hanya mengukur waktu komputasi Python saja (~1-2 ms)
  - [FIX] Tambah handler EventOFPPortStatsReply
  - Port statistics kini tersimpan dan tersedia untuk dashboard

Proposal: Implementasi Software Defined Wireless Network Berbasis Raspberry Pi
          dengan Dynamic Bandwidth Allocation dan Keamanan Berbasis Traffic Anomaly Detection
"""

from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, DEAD_DISPATCHER
from ryu.controller.handler import set_ev_cls
from ryu.ofproto import ofproto_v1_3
from ryu.lib.packet import packet, ethernet, ipv4
from ryu.lib import hub
import logging
import time
from collections import defaultdict

from modules.qos_module import QoSModule
from modules.security_module import SecurityModule
from api.rest_api import DashboardAPI
import config as Config

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class SDWNController(app_manager.RyuApp):
    """
    Main SDWN Controller with Adaptive QoS

    Arsitektur:
    - Control Plane : Ryu Controller + Adaptive QoS Module
    - Data Plane    : Raspberry Pi + Open vSwitch
    - Dashboard     : REST API + Web UI (Flask + Plotly)
    - Protokol      : OpenFlow 1.3
    """

    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super(SDWNController, self).__init__(*args, **kwargs)

        logger.info("=" * 70)
        logger.info("SDWN Controller - ADAPTIVE BANDWIDTH MODE [v2]")
        logger.info("Author: Yanuardi (221344031)")
        version = getattr(Config.System, 'VERSION', '1.2.0-ADAPTIVE') if hasattr(Config, 'System') else '1.2.0-ADAPTIVE'
        logger.info("Version: " + version)
        logger.info("=" * 70)

        self.datapaths   = {}   # {dpid: datapath}
        self.mac_to_port = {}   # {dpid: {mac: port}}

        # QoS & Security modules (satu per datapath)
        self.qos_modules      = {}   # {dpid: QoSModule}
        self.security_modules = {}   # {dpid: SecurityModule}

        # --- IP → MAC mapping ---
        self.ip_to_mac = {}   # {src_ip: mac_addr}

        # --- Packet-in Rate Limiter ---
        # Mencegah flood attacker membebani controller dan mengganggu QoS
        self._pkt_in_count  = defaultdict(int)    # {src_ip: count dalam window}
        self._pkt_in_window = defaultdict(float)  # {src_ip: timestamp window}
        self.PACKET_IN_RATE_LIMIT = getattr(
            Config.Security, 'PACKET_IN_RATE_LIMIT', 200
        )

        # --- Port statistics per datapath ---
        self.port_stats = {}          # {dpid: [{port_no, rx_bytes, tx_bytes, ...}]}

        # --- FIX v3: Timestamp pengiriman OFPFlowStatsRequest ---
        # Digunakan untuk mengukur response time end-to-end sesuai proposal (300-500 ms)
        # T1 = saat request dikirim, T2 = saat MeterMod selesai dikirim
        self.stats_request_timestamps = {}  # {dpid: float (epoch)}

        # Dashboard API
        try:
            self.dashboard_api = DashboardAPI(self, Config)
            logger.info("Dashboard API initialized")
        except Exception as e:
            logger.error(f"Dashboard API failed: {e}")
            self.dashboard_api = None

        self.monitor_thread = hub.spawn(self._monitor)
        logger.info("Statistics polling started")
        logger.info("=" * 70)
        logger.info("SDWN Controller ready!")
        logger.info(f"Dashboard: http://{Config.Network.REST_API_HOST}:{Config.Network.REST_API_PORT}")
        logger.info("=" * 70)

    # =========================================================================
    # OpenFlow Event Handlers
    # =========================================================================

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        """Pasang table-miss flow saat switch pertama kali terhubung."""
        datapath = ev.msg.datapath
        ofproto  = datapath.ofproto
        parser   = datapath.ofproto_parser
        dpid     = datapath.id

        logger.info(f"Switch connected: DPID={dpid}")

        match   = parser.OFPMatch()
        actions = [parser.OFPActionOutput(ofproto.OFPP_CONTROLLER, ofproto.OFPCML_NO_BUFFER)]
        self.add_flow(datapath, 0, match, actions)

        self.mac_to_port.setdefault(dpid, {})
        logger.info(f"Table-miss flow installed: DPID={dpid}")

    @set_ev_cls(ofp_event.EventOFPStateChange, [MAIN_DISPATCHER, DEAD_DISPATCHER])
    def state_change_handler(self, ev):
        """Daftarkan/hapus datapath dan inisialisasi modul QoS + Security."""
        datapath = ev.datapath
        dpid     = datapath.id

        if ev.state == MAIN_DISPATCHER:
            if dpid not in self.datapaths:
                logger.info(f"Register datapath: DPID={dpid}")
                self.datapaths[dpid] = datapath

                self.qos_modules[dpid] = QoSModule(datapath)
                self.qos_modules[dpid].setup_meters()
                self.qos_modules[dpid].install_qos_flows()
                logger.info(f"QoS Module initialized: DPID={dpid}")

                if Config.Security.ENABLED:
                    self.security_modules[dpid] = SecurityModule(datapath)
                    logger.info(f"Security Module initialized: DPID={dpid}")

                # Inisialisasi port_stats untuk datapath baru
                self.port_stats[dpid] = []
                self.stats_request_timestamps[dpid] = 0.0

        elif ev.state == DEAD_DISPATCHER:
            if dpid in self.datapaths:
                logger.info(f"Unregister datapath: DPID={dpid}")
                del self.datapaths[dpid]
                self.qos_modules.pop(dpid, None)
                self.security_modules.pop(dpid, None)
                self.port_stats.pop(dpid, None)
                self.stats_request_timestamps.pop(dpid, None)

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def packet_in_handler(self, ev):
        """
        Packet-in handler — forwarding tanpa MAC learning flow rule.

        MAC learning flow rule (priority=1) DIHAPUS karena menyebabkan
        masalah berikut pada sistem keamanan:
        1. Setelah paket pertama attacker diproses, OVS pasang flow rule
           per-MAC → paket berikutnya BYPASS controller → tidak terdeteksi
        2. Setelah unblock, serangan baru tidak terdeteksi karena MAC rule
           lama masih aktif di OVS
        3. Controller harus di-reset untuk setiap sesi serangan baru

        Solusi: semua paket table-miss selalu dikirim ke controller via
        packet_in. Ini memastikan security module selalu mendapat data
        untuk deteksi anomali tanpa perlu reset controller.

        Tradeoff: sedikit lebih banyak traffic ke controller, tapi ini
        diperlukan untuk sistem keamanan yang reliable.
        """
        msg      = ev.msg
        datapath = msg.datapath
        ofproto  = datapath.ofproto
        parser   = datapath.ofproto_parser
        dpid     = datapath.id
        in_port  = msg.match['in_port']

        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocol(ethernet.ethernet)

        if eth is None:
            return
        if eth.ethertype == 0x88cc:     # Abaikan LLDP
            return

        # --- Ekstrak src_ip untuk rate limiter dan ip_to_mac mapping ---
        src_ip = None
        if eth.ethertype == 0x0800:
            ip_pkt = pkt.get_protocol(ipv4.ipv4)
            if ip_pkt:
                src_ip = ip_pkt.src

        # --- Packet-in Rate Limiter ---
        # Membatasi jumlah packet_in yang diproses per src_ip per detik.
        # Mencegah flood attacker membebani controller sehingga QoS tetap jalan.
        if src_ip:
            now = time.time()
            if now - self._pkt_in_window.get(src_ip, 0) >= 1.0:
                self._pkt_in_count[src_ip]  = 0
                self._pkt_in_window[src_ip] = now
            self._pkt_in_count[src_ip] += 1
            if self._pkt_in_count[src_ip] > self.PACKET_IN_RATE_LIMIT:
                # Rate limit tercapai — tetap feed counter QoS SYN Flood
                # agar deteksi serangan ke port VoIP/Video/HTTP tidak terlewat.
                # Gunakan lightweight counter (hanya QoS port SYN), bukan
                # process_packet_in penuh agar controller tidak terbebani.
                if Config.Security.ENABLED and dpid in self.security_modules:
                    self.security_modules[dpid].process_qos_syn_counter(msg.data)
                actions = [parser.OFPActionOutput(ofproto.OFPP_NORMAL)]
                out = parser.OFPPacketOut(
                    datapath  = datapath,
                    buffer_id = msg.buffer_id,
                    in_port   = in_port,
                    actions   = actions,
                    data      = msg.data if msg.buffer_id == ofproto.OFP_NO_BUFFER else None
                )
                datapath.send_msg(out)
                return

        # --- Feed ke security module untuk deteksi anomali ---
        if Config.Security.ENABLED and dpid in self.security_modules:
            self.security_modules[dpid].process_packet_in(msg.data)

        dst = eth.dst
        src = eth.src

        self.mac_to_port.setdefault(dpid, {})\
        
        # Catat mapping IP → MAC
        if src_ip and src_ip not in ('0.0.0.0', ''):
            self.ip_to_mac[src_ip] = src

        # Forward paket dengan OFPP_NORMAL — biarkan OVS handle forwarding
        # TIDAK memasang MAC learning flow rule (priority=1) agar semua
        # paket tetap melalui controller untuk monitoring keamanan
        actions = [parser.OFPActionOutput(ofproto.OFPP_NORMAL)]

        data = None
        if msg.buffer_id == ofproto.OFP_NO_BUFFER:
            data = msg.data

        out = parser.OFPPacketOut(
            datapath  = datapath,
            buffer_id = msg.buffer_id,
            in_port   = in_port,
            actions   = actions,
            data      = data
        )
        datapath.send_msg(out)

    @set_ev_cls(ofp_event.EventOFPFlowStatsReply, MAIN_DISPATCHER)
    def flow_stats_reply_handler(self, ev):
        """
        Terima statistik flow dan teruskan ke QoS module.
        FIX v3: Catat timestamp penerimaan reply untuk kalkulasi response time e2e.
        """
        datapath = ev.msg.datapath
        dpid     = datapath.id
        if dpid in self.qos_modules:
            # Ambil timestamp saat request dikirim (T1)
            t1 = self.stats_request_timestamps.get(dpid, 0.0)
            self.qos_modules[dpid].handle_flow_stats(ev.msg.body, t1)

    # =========================================================================
    # FIX: Handler Port Statistics yang sebelumnya hilang
    # =========================================================================

    @set_ev_cls(ofp_event.EventOFPPortStatsReply, MAIN_DISPATCHER)
    def port_stats_reply_handler(self, ev):
        """
        Tangani balasan statistik port dari switch.

        Sebelumnya _request_stats() sudah mengirim OFPPortStatsRequest
        tapi tidak ada handler ini — data dibuang begitu saja.

        Data yang disimpan per port:
          - port_no        : nomor port OVS
          - rx_packets     : paket diterima
          - tx_packets     : paket dikirim
          - rx_bytes       : byte diterima
          - tx_bytes       : byte dikirim
          - rx_dropped     : paket Rx yang di-drop
          - tx_dropped     : paket Tx yang di-drop
          - rx_errors      : error Rx
          - tx_errors      : error Tx
        """
        datapath = ev.msg.datapath
        dpid     = datapath.id
        body     = ev.msg.body

        port_list = []
        for stat in body:
            port_list.append({
                'port_no'   : stat.port_no,
                'rx_packets': stat.rx_packets,
                'tx_packets': stat.tx_packets,
                'rx_bytes'  : stat.rx_bytes,
                'tx_bytes'  : stat.tx_bytes,
                'rx_dropped': stat.rx_dropped,
                'tx_dropped': stat.tx_dropped,
                'rx_errors' : stat.rx_errors,
                'tx_errors' : stat.tx_errors,
                'timestamp' : time.time()
            })

        self.port_stats[dpid] = port_list

        # Log ringkas
        total_rx = sum(p['rx_bytes'] for p in port_list)
        total_tx = sum(p['tx_bytes'] for p in port_list)
        logger.debug(
            f"Port stats DPID={dpid}: {len(port_list)} ports, "
            f"RX={total_rx/1e6:.2f} MB, TX={total_tx/1e6:.2f} MB"
        )

    # =========================================================================
    # Helper Methods
    # =========================================================================

    def add_flow(self, datapath, priority, match, actions,
                 buffer_id=None, idle_timeout=0, hard_timeout=0):
        """Pasang flow entry ke switch."""
        ofproto = datapath.ofproto
        parser  = datapath.ofproto_parser
        inst    = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, actions)]

        kwargs = dict(
            datapath     = datapath,
            priority     = priority,
            match        = match,
            instructions = inst,
            idle_timeout = idle_timeout,
            hard_timeout = hard_timeout
        )
        if buffer_id:
            kwargs['buffer_id'] = buffer_id

        datapath.send_msg(parser.OFPFlowMod(**kwargs))

    def _monitor(self):
        """
        Thread polling: request stats → tunggu balasan → adjust QoS → detect anomaly.
        """
        logger.info("Statistics monitor started")
        while True:
            for dpid, datapath in list(self.datapaths.items()):
                self._request_stats(datapath)

            hub.sleep(1)

            for dpid, qos_module in list(self.qos_modules.items()):
                try:
                    qos_module.adjust_bandwidth()
                except Exception as e:
                    logger.error(f"QoS adjustment error DPID={dpid}: {e}", exc_info=True)

            if Config.Security.ENABLED:
                for dpid, sec_module in list(self.security_modules.items()):
                    try:
                        if dpid in self.qos_modules:
                            flow_stats = self.qos_modules[dpid].flow_stats
                            sec_module.analyze_traffic(flow_stats)
                    except Exception as e:
                        logger.error(f"Security error DPID={dpid}: {e}", exc_info=True)

            hub.sleep(max(0, Config.QoS.POLLING_INTERVAL - 1))

    def _request_stats(self, datapath):
        """
        Kirim request flow stats dan port stats ke switch.
        FIX v3: Catat timestamp T1 saat request dikirim untuk pengukuran
        response time end-to-end (T1 → T2 saat MeterMod selesai dikirim).
        Ini sesuai proposal: 'Waktu Respons QoS 300–500 ms dari flow_mod timestamp'.
        """
        ofproto = datapath.ofproto
        parser  = datapath.ofproto_parser
        dpid    = datapath.id

        # T1: Catat waktu persis sebelum request dikirim
        self.stats_request_timestamps[dpid] = time.time()

        datapath.send_msg(parser.OFPFlowStatsRequest(datapath))
        datapath.send_msg(parser.OFPPortStatsRequest(datapath, 0, ofproto.OFPP_ANY))


if __name__ == "__main__":
    pass