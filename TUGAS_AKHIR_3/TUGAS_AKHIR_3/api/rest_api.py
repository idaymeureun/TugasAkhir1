"""
REST API Server for Dashboard [FIXED v2]
Author: Yanuardi (221344031)

PERUBAHAN dari versi sebelumnya:
  - [FIX] Tambah endpoint /stats       (sesuai proposal)
  - [FIX] Tambah endpoint /flows       (sesuai proposal)
  - [FIX] Tambah endpoint /anomaly     (sesuai proposal)
  - [FIX] Tambah endpoint /export/csv  (fitur ekspor log CSV sesuai proposal)
  - [FIX] Tambah endpoint /port_stats  (memanfaatkan data port stats yang baru)
  - [FIX] Tambah endpoint /security/confirm  dan /security/false_positive
           untuk manajemen akurasi deteksi
  - [FIX] Dashboard diperbarui setiap 5 detik (interval polling frontend sesuai proposal)
  - Endpoint lama (/api/dashboard/overview, /api/health) tetap dipertahankan
"""

from flask import Flask, jsonify, request, send_from_directory, Response
from flask_cors import CORS
import threading
import logging
import time
import os
import re
import csv
import io

logger = logging.getLogger(__name__)


class DashboardAPI:
    """REST API for SDWN Dashboard"""

    def __init__(self, controller, config):
        self.controller = controller
        self.config     = config
        self.enabled    = getattr(config.Network, 'DASHBOARD_ENABLED', True) if hasattr(config, 'Network') else True

        if not self.enabled:
            logger.info("Dashboard API disabled")
            return

        self.app = Flask(__name__)
        CORS(self.app, resources={r"/*": {
            "origins"     : "*",
            "methods"     : ["GET", "POST", "OPTIONS"],
            "allow_headers": ["Content-Type"]
        }})

        self._setup_routes()
        self._start_server()

        rest_host = getattr(config.Network, 'REST_API_HOST', '0.0.0.0') if hasattr(config, 'Network') else '0.0.0.0'
        rest_port = getattr(config.Network, 'REST_API_PORT', 8000)      if hasattr(config, 'Network') else 8000
        logger.info(f"Dashboard API initialized on {rest_host}:{rest_port}")

    def _start_server(self):
        rest_host = getattr(self.config.Network, 'REST_API_HOST', '0.0.0.0') if hasattr(self.config, 'Network') else '0.0.0.0'
        rest_port = getattr(self.config.Network, 'REST_API_PORT', 8000)      if hasattr(self.config, 'Network') else 8000

        def run():
            self.app.run(host=rest_host, port=rest_port, debug=False,
                         use_reloader=False, threaded=True)

        threading.Thread(target=run, daemon=True).start()
        logger.info(f"API server started: http://{rest_host}:{rest_port}")

    # =========================================================================
    # Helper: ambil modul dari controller
    # =========================================================================

    def _get_qos_module(self):
        if hasattr(self.controller, 'qos') and self.controller.qos:
            return self.controller.qos
        if hasattr(self.controller, 'qos_modules') and self.controller.qos_modules:
            return next(iter(self.controller.qos_modules.values()))
        return None

    def _get_sec_module(self):
        if hasattr(self.controller, 'security_modules') and self.controller.security_modules:
            return next(iter(self.controller.security_modules.values()))
        return None

    def _get_all_qos_stats(self):
        all_flow_stats  = {}
        all_meter_stats = {}
        all_allocations = {}
        total_detected_bw = 0

        qos_modules = {}
        if hasattr(self.controller, 'qos') and self.controller.qos:
            qos_modules[str(self.controller.qos.dpid)] = self.controller.qos
        elif hasattr(self.controller, 'qos_modules') and self.controller.qos_modules:
            qos_modules = {str(k): v for k, v in self.controller.qos_modules.items()}

        for dpid_str, qos in qos_modules.items():
            if hasattr(qos, 'flow_stats_dashboard') and qos.flow_stats_dashboard:
                all_flow_stats[dpid_str]  = qos.flow_stats_dashboard
            elif hasattr(qos, 'flow_stats') and qos.flow_stats:
                all_flow_stats[dpid_str]  = qos.flow_stats

            if hasattr(qos, 'meter_stats') and qos.meter_stats:
                all_meter_stats[dpid_str] = qos.meter_stats

            if hasattr(qos, 'bandwidth_allocations'):
                for cls, bw in qos.bandwidth_allocations.items():
                    all_allocations[cls] = all_allocations.get(cls, 0) + bw

            if hasattr(qos, 'detected_total_bandwidth_bps'):
                total_detected_bw += qos.detected_total_bandwidth_bps / 1e6

        return {
            'flow_stats'           : all_flow_stats,
            'meter_stats'          : all_meter_stats,
            'allocations'          : all_allocations,
            'detected_bandwidth_mbps': total_detected_bw
        }

    def _aggregate_meters_from_flows(self, flow_stats):
        PORT_TO_METER = {5060:1, 5061:1, 1935:2, 554:2, 8554:2,
                         80:3, 443:3, 8080:3, 8443:3}
        aggregated = {}
        for dpid, flows in flow_stats.items():
            if not isinstance(flows, dict):
                continue
            aggregated[dpid] = {m: {'flow_count':0,'packet_in_count':0,'byte_in_count':0,'duration_sec':0}
                                 for m in [1,2,3]}
            for flow_key, flow_data in flows.items():
                try:
                    if isinstance(flow_key, tuple) and len(flow_key) >= 1:
                        port = int(flow_key[0])
                    else:
                        match = re.match(r'\([\'\"]?(\d+)', str(flow_key))
                        port  = int(match.group(1)) if match else 3
                    mid = PORT_TO_METER.get(port, 3)
                    aggregated[dpid][mid]['flow_count']      += 1
                    aggregated[dpid][mid]['packet_in_count'] += flow_data.get('packet_count', 0)
                    aggregated[dpid][mid]['byte_in_count']   += flow_data.get('byte_count',   0)
                    dur = flow_data.get('duration_sec', 0)
                    if dur > aggregated[dpid][mid]['duration_sec']:
                        aggregated[dpid][mid]['duration_sec'] = dur
                except Exception as e:
                    logger.debug(f"Meter aggregate error: {e}")
        return aggregated

    def _has_meter_data(self, meter_stats):
        if not meter_stats:
            return False
        for dpid_meters in meter_stats.values():
            if not isinstance(dpid_meters, dict):
                continue
            for md in dpid_meters.values():
                if isinstance(md, dict) and md.get('packet_in_count', 0) > 0:
                    return True
        return False

    # =========================================================================
    # Route Setup
    # =========================================================================

    def _setup_routes(self):

        # ----- Static files -----
        @self.app.route('/')
        def index():
            try:
                dash_dir = os.path.join(os.path.dirname(__file__), '..', 'dashboard')
                return send_from_directory(dash_dir, 'index.html')
            except Exception as e:
                return jsonify({'error': 'Dashboard not found'}), 404

        # ----- Health check -----
        @self.app.route('/api/health')
        def health_check():
            return jsonify({
                'status'    : 'ok',
                'controller': 'SDWN QoS Controller',
                'author'    : 'Yanuardi (221344031)',
                'timestamp' : int(time.time() * 1000)
            })

        # ----- Overview (endpoint lama, dipertahankan) -----
        @self.app.route('/api/dashboard/overview')
        def dashboard_overview():
            try:
                data = {
                    'timestamp' : int(time.time() * 1000),
                    'datapaths' : list(self.controller.datapaths.keys()),
                }

                qos_module = self._get_qos_module()
                if qos_module:
                    all_stats = self._get_all_qos_stats()
                    flow_fixed = {dpid: {str(k): v for k, v in flows.items()}
                                  for dpid, flows in all_stats['flow_stats'].items()
                                  if isinstance(flows, dict)}
                    meter_stats = all_stats['meter_stats']
                    if not self._has_meter_data(meter_stats) and flow_fixed:
                        meter_stats = self._aggregate_meters_from_flows(flow_fixed)

                    metrics = {}
                    if hasattr(qos_module, 'get_statistics'):
                        qs = qos_module.get_statistics()
                        metrics = {
                            'avg_qos_response_time_ms': qs.get('avg_response_time_ms', 0),
                            'max_qos_response_time_ms': qs.get('max_response_time_ms', 0),
                            'total_adjustments'        : qs.get('adjustment_count', 0)
                        }

                    detected_bw   = all_stats['detected_bandwidth_mbps']
                    allocations   = all_stats['allocations']
                    total_alloc   = sum(allocations.values()) if allocations else 0
                    congestion    = min(total_alloc / detected_bw, 1.0) if detected_bw > 0 else 0.0

                    data['qos'] = {
                        'enabled'               : True,
                        'detected_bandwidth_mbps': detected_bw,
                        'allocations'           : allocations,
                        'stats'                 : {
                            'flow_stats'     : flow_fixed,
                            'meter_stats'    : meter_stats,
                            'congestion_level': congestion
                        },
                        'metrics': metrics,
                        # Refresh interval untuk frontend (proposal: 5 detik)
                        'refresh_interval_ms': 5000
                    }

                    # Tambahkan port_stats ke response overview agar dashboard
                    # dapat menampilkan traffic nyata dari port OVS
                    raw_port_stats = getattr(self.controller, 'port_stats', {})
                    data['port_stats'] = {str(k): v for k, v in raw_port_stats.items()}
                else:
                    data['qos'] = {'enabled': False}
                    data['port_stats'] = {}

                sec_module = self._get_sec_module()
                if sec_module:
                    data['security'] = {
                        'enabled': True,
                        'stats'  : sec_module.get_statistics()
                    }
                else:
                    data['security'] = {'enabled': False}

                return jsonify(data)
            except Exception as e:
                logger.error(f"Overview error: {e}", exc_info=True)
                return jsonify({'error': str(e), 'timestamp': int(time.time()*1000)}), 500

        # =====================================================================
        # FIX: Endpoint /stats  (sesuai proposal)
        # =====================================================================
        @self.app.route('/stats')
        def stats():
            """
            Statistik QoS ringkas: alokasi bandwidth, throughput per kelas,
            metrik performa (response time adjustment), dan port statistics.
            Diperbarui setiap 5 detik (sesuai proposal).
            """
            try:
                qos_module = self._get_qos_module()
                result = {
                    'timestamp'          : int(time.time() * 1000),
                    'refresh_interval_ms': 5000,
                    'qos_enabled'        : bool(qos_module),
                }

                if qos_module:
                    qs = qos_module.get_statistics() if hasattr(qos_module, 'get_statistics') else {}
                    result['qos'] = {
                        'detected_bandwidth_mbps': qs.get('detected_bandwidth_mbps', 0),
                        'allocations_mbps'       : qs.get('allocations_mbps', {}),
                        'avg_response_time_ms'   : qs.get('avg_response_time_ms', 0),
                        'min_response_time_ms'   : qs.get('min_response_time_ms', 0),
                        'max_response_time_ms'   : qs.get('max_response_time_ms', 0),
                        'adjustment_count'       : qs.get('adjustment_count', 0),
                        'active_timers'          : qs.get('active_timers', {}),
                        # Target proposal
                        'targets': {
                            'throughput_min_mbps': 5,
                            'throughput_max_mbps': 10,
                            'delay_max_ms'       : 80,
                            'jitter_max_ms'      : 50,
                            'packet_loss_max_pct': 20,
                            'qos_response_min_ms': 300,
                            'qos_response_max_ms': 500,
                        }
                    }

                # Port statistics dari handler baru
                port_stats_all = getattr(self.controller, 'port_stats', {})
                result['port_stats'] = {
                    str(dpid): ports for dpid, ports in port_stats_all.items()
                }

                return jsonify(result)
            except Exception as e:
                logger.error(f"/stats error: {e}", exc_info=True)
                return jsonify({'error': str(e)}), 500

        # =====================================================================
        # FIX: Endpoint /flows  (sesuai proposal)
        # =====================================================================
        @self.app.route('/flows')
        def flows():
            """
            Daftar flow yang aktif di setiap datapath beserta
            informasi meter, prioritas, dan jumlah paket/byte.
            """
            try:
                qos_module = self._get_qos_module()
                result = {
                    'timestamp': int(time.time() * 1000),
                    'flows'    : {}
                }

                if qos_module:
                    all_stats = self._get_all_qos_stats()
                    for dpid, flows_dict in all_stats['flow_stats'].items():
                        if not isinstance(flows_dict, dict):
                            continue
                        result['flows'][str(dpid)] = [
                            {
                                'key'         : str(k),
                                'packet_count': v.get('packet_count', 0),
                                'byte_count'  : v.get('byte_count', 0),
                                'duration_sec': v.get('duration_sec', 0),
                                'priority'    : v.get('priority', 0),
                                'meter_id'    : v.get('meter_id', 0),
                                'ip_proto'    : v.get('ip_proto', 0)
                            }
                            for k, v in flows_dict.items()
                        ]

                return jsonify(result)
            except Exception as e:
                logger.error(f"/flows error: {e}", exc_info=True)
                return jsonify({'error': str(e)}), 500

        # =====================================================================
        # FIX: Endpoint /anomaly  (sesuai proposal)
        # =====================================================================
        @self.app.route('/anomaly')
        def anomaly():
            """
            Log event anomali, IP yang diblokir, dan metrik deteksi
            termasuk akurasi deteksi (target 60–80% sesuai proposal).
            """
            try:
                sec_module = self._get_sec_module()
                if not sec_module:
                    return jsonify({
                        'timestamp'     : int(time.time() * 1000),
                        'security_enabled': False,
                        'events'        : [],
                        'blocked_ips'   : []
                    })

                sec_stats = sec_module.get_statistics()
                result = {
                    'timestamp'          : int(time.time() * 1000),
                    'security_enabled'   : True,
                    'events'             : sec_stats.get('attack_events', [])[-50:],
                    'blocked_ips'        : sec_stats.get('blocked_ips', []),
                    'suspicious_ips'     : sec_stats.get('suspicious_ips', []),
                    'total_detected'     : sec_stats.get('total_attacks_detected', 0),
                    'total_mitigated'    : sec_stats.get('total_attacks_mitigated', 0),
                    'detection_time_ms'  : {
                        'avg': sec_stats.get('avg_detection_time_ms', 0),
                        'max': sec_stats.get('max_detection_time_ms', 0),
                        'target_min': 1000,
                        'target_max': 3000
                    },
                    'mitigation_time_ms' : {
                        'avg': sec_stats.get('avg_mitigation_time_ms', 0),
                        'max': sec_stats.get('max_mitigation_time_ms', 0),
                        'target_min': 400,
                        'target_max': 1000
                    },
                    'accuracy'           : sec_stats.get('accuracy', {
                        'true_positives' : 0,
                        'false_positives': 0,
                        'total_detections': 0,
                        'accuracy_pct'   : None,
                        'target_min_pct' : 60,
                        'target_max_pct' : 80
                    }),
                    'thresholds'         : sec_stats.get('thresholds', {})
                }
                return jsonify(result)
            except Exception as e:
                logger.error(f"/anomaly error: {e}", exc_info=True)
                return jsonify({'error': str(e)}), 500

        # =====================================================================
        # FIX: Ekspor log CSV  (sesuai proposal)
        # =====================================================================
        @self.app.route('/export/csv')
        def export_csv():
            """
            Ekspor log event anomali dalam format CSV.
            Sesuai proposal: 'memungkinkan ekspor log dalam format CSV
            untuk keperluan analisis dan dokumentasi hasil pengujian.'

            Query params:
              type = 'anomaly' (default) | 'qos' | 'all'
            """
            try:
                export_type = request.args.get('type', 'anomaly')
                output      = io.StringIO()
                writer      = csv.writer(output)

                if export_type in ('anomaly', 'all'):
                    # --- Header anomaly ---
                    writer.writerow([
                        'timestamp_epoch', 'datetime', 'event_type',
                        'src_ip', 'severity', 'rate_pps', 'ports_scanned'
                    ])

                    sec_module = self._get_sec_module()
                    if sec_module:
                        events = sec_module.get_statistics().get('attack_events', [])
                        for ev in events:
                            ts       = ev.get('timestamp', 0)
                            dt_str   = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(ts))
                            details  = ev.get('details', {})
                            writer.writerow([
                                round(ts, 3),
                                dt_str,
                                ev.get('type', ''),
                                ev.get('src_ip', ''),
                                ev.get('severity', ''),
                                round(details.get('rate_pps', 0), 2),
                                details.get('ports_scanned', '')
                            ])

                if export_type in ('qos', 'all'):
                    if export_type == 'all':
                        writer.writerow([])   # baris kosong pemisah

                    # --- Header QoS ---
                    writer.writerow([
                        'timestamp_epoch', 'datetime',
                        'voip_alloc_mbps', 'video_alloc_mbps', 'http_alloc_mbps',
                        'detected_bw_mbps', 'avg_response_ms'
                    ])

                    qos_module = self._get_qos_module()
                    if qos_module:
                        qs    = qos_module.get_statistics() if hasattr(qos_module, 'get_statistics') else {}
                        alloc = qs.get('allocations_mbps', {})
                        now   = time.time()
                        writer.writerow([
                            round(now, 3),
                            time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now)),
                            round(alloc.get('VoIP',  0), 3),
                            round(alloc.get('Video', 0), 3),
                            round(alloc.get('HTTP',  0), 3),
                            round(qs.get('detected_bandwidth_mbps', 0), 3),
                            round(qs.get('avg_response_time_ms',    0), 3)
                        ])

                csv_data  = output.getvalue()
                filename  = f"sdwn_log_{export_type}_{int(time.time())}.csv"

                return Response(
                    csv_data,
                    mimetype   = 'text/csv',
                    headers    = {'Content-Disposition': f'attachment; filename={filename}'}
                )
            except Exception as e:
                logger.error(f"/export/csv error: {e}", exc_info=True)
                return jsonify({'error': str(e)}), 500

        # =====================================================================
        # FIX: Manajemen Akurasi Deteksi
        # =====================================================================

        @self.app.route('/security/confirm', methods=['POST'])
        def confirm_detection():
            """
            Konfirmasi True Positive dari pengujian.
            Body JSON: {"src_ip": "192.168.x.x"}
            """
            try:
                data   = request.get_json(force=True)
                src_ip = data.get('src_ip', '')
                sec    = self._get_sec_module()
                if sec and src_ip:
                    sec.confirm_detection(src_ip)
                    return jsonify({'status': 'ok', 'confirmed': src_ip})
                return jsonify({'error': 'Module unavailable or missing src_ip'}), 400
            except Exception as e:
                return jsonify({'error': str(e)}), 500

        @self.app.route('/security/false_positive', methods=['POST'])
        def mark_false_positive():
            """
            Tandai False Positive dan unblock IP.
            Body JSON: {"src_ip": "192.168.x.x"}
            """
            try:
                data   = request.get_json(force=True)
                src_ip = data.get('src_ip', '')
                sec    = self._get_sec_module()
                if sec and src_ip:
                    sec.mark_false_positive(src_ip)
                    return jsonify({'status': 'ok', 'unblocked': src_ip})
                return jsonify({'error': 'Module unavailable or missing src_ip'}), 400
            except Exception as e:
                return jsonify({'error': str(e)}), 500

        @self.app.route('/security/unblock', methods=['POST'])
        def unblock_ip():
            """Unblock IP secara manual. Body JSON: {"src_ip": "..."}"""
            try:
                data   = request.get_json(force=True)
                src_ip = data.get('src_ip', '')
                sec    = self._get_sec_module()
                if sec and src_ip:
                    sec.reset_blocked_ip(src_ip)
                    return jsonify({'status': 'ok', 'unblocked': src_ip})
                return jsonify({'error': 'Module unavailable or missing src_ip'}), 400
            except Exception as e:
                return jsonify({'error': str(e)}), 500

        # =====================================================================
        # Endpoint port stats terpisah (memanfaatkan handler baru di main.py)
        # =====================================================================

        @self.app.route('/port_stats')
        def port_stats():
            """Statistik per-port OVS dari semua datapath."""
            try:
                raw = getattr(self.controller, 'port_stats', {})
                return jsonify({
                    'timestamp' : int(time.time() * 1000),
                    'port_stats': {str(k): v for k, v in raw.items()}
                })
            except Exception as e:
                return jsonify({'error': str(e)}), 500

        # =====================================================================
        # DEBUG endpoint: expose raw flow_stats dan flow_stats_dashboard
        # =====================================================================

        @self.app.route('/debug/flows')
        def debug_flows():
            """
            Endpoint diagnostik — tampilkan raw flow_stats dan flow_stats_dashboard
            dari semua qos_modules, termasuk jumlah entry dan sample data.
            Akses: GET /debug/flows
            """
            try:
                result = {
                    'timestamp': int(time.time() * 1000),
                    'datapaths': list(self.controller.datapaths.keys()),
                    'qos_modules_count': len(getattr(self.controller, 'qos_modules', {})),
                    'modules': {}
                }

                qos_modules = {}
                if hasattr(self.controller, 'qos') and self.controller.qos:
                    qos_modules[str(self.controller.qos.dpid)] = self.controller.qos
                elif hasattr(self.controller, 'qos_modules') and self.controller.qos_modules:
                    qos_modules = {str(k): v for k, v in self.controller.qos_modules.items()}

                for dpid_str, qos in qos_modules.items():
                    fs  = getattr(qos, 'flow_stats', {})
                    fsd = getattr(qos, 'flow_stats_dashboard', {})
                    result['modules'][dpid_str] = {
                        'flow_stats_count'           : len(fs),
                        'flow_stats_dashboard_count' : len(fsd),
                        'flow_stats_sample'          : {str(k): v for k, v in list(fs.items())[:5]},
                        'flow_stats_dashboard_sample': {str(k): v for k, v in list(fsd.items())[:5]},
                        'bandwidth_allocations'      : getattr(qos, 'bandwidth_allocations', {}),
                        'detected_total_bw_mbps'     : getattr(qos, 'detected_total_bandwidth_bps', 0) / 1e6,
                    }

                # Juga dump port_stats
                result['port_stats'] = {
                    str(dpid): ports
                    for dpid, ports in getattr(self.controller, 'port_stats', {}).items()
                }

                return jsonify(result)
            except Exception as e:
                logger.error(f"/debug/flows error: {e}", exc_info=True)
                return jsonify({'error': str(e)}), 500

        logger.info("API routes configured:")
        logger.info("  GET  /                         — Dashboard UI")
        logger.info("  GET  /api/health               — Health check")
        logger.info("  GET  /api/dashboard/overview   — Overview lengkap")
        logger.info("  GET  /stats                    — Statistik QoS + port [FIX]")
        logger.info("  GET  /flows                    — Daftar flow aktif    [FIX]")
        logger.info("  GET  /anomaly                  — Log anomali + akurasi [FIX]")
        logger.info("  GET  /export/csv?type=anomaly  — Ekspor CSV log       [FIX]")
        logger.info("  GET  /port_stats               — Port statistics      [FIX]")
        logger.info("  GET  /debug/flows              — Debug raw flow data  [DEBUG]")
        logger.info("  POST /security/confirm         — Konfirmasi TP        [FIX]")
        logger.info("  POST /security/false_positive  — Tandai FP            [FIX]")
        logger.info("  POST /security/unblock         — Unblock IP           [FIX]")


if __name__ == "__main__":
    print("Dashboard API v2 — For use with main controller")
    print("Author: Yanuardi (221344031)")