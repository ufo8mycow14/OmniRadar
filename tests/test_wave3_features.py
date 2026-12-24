"""Tests for Wave 3 (2.8.0 prep): WAL/backup, reliability, and modular helpers."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from frw.activity import HistoryStore
from frw.ais_weather import weather_summary
from frw.community_feeds import COMMUNITY_ADSB_PRESETS, aiscatcher_geojson_endpoint
from frw.emergency_aviation import parse_register_csv_or_json
from frw.profile_bundle import export_profile_bundle, import_profile_bundle
from frw.provider_health import build_provider_health
from frw.radio_sources import MAX_MESSAGES, RadioSources, _non_live_payload


class Wave3FeatureTests(unittest.TestCase):
    def test_history_store_uses_wal_incremental_and_backup_to(self):
        with tempfile.TemporaryDirectory() as td:
            store = HistoryStore(td)
            cfg = {'storage_mb': 16, 'retention_days': 7}
            con = store.connect(cfg, prune=False)
            try:
                mode = con.execute('PRAGMA journal_mode').fetchone()[0].lower()
                self.assertEqual(mode, 'wal')
                self.assertEqual(con.execute('PRAGMA user_version').fetchone()[0], 7)
                con.execute('INSERT INTO alerts(id,t,icao,mode,event) VALUES(?,?,?,?,?)',
                            ('a1', 100.0, 'ABC123', 'live', '{}'))
                con.commit()
                dest = Path(td) / 'backup.sqlite3'
                store.backup_to(dest)
                bcon = sqlite3.connect(dest)
                try:
                    self.assertEqual(bcon.execute('PRAGMA quick_check').fetchall(), [('ok',)])
                    self.assertEqual(bcon.execute('SELECT id FROM alerts').fetchall(), [('a1',)])
                finally:
                    bcon.close()
            finally:
                con.close()

    def test_radio_sources_sonde_does_not_evict_ais_and_recorded_at_allowed(self):
        self.assertFalse(_non_live_payload({'recorded_at': 100, 'text': 'OK'}))
        self.assertTrue(_non_live_payload({'is_synthetic': True}))
        self.assertTrue(_non_live_payload({'api_key': 'secret'}))
        with tempfile.TemporaryDirectory() as td:
            rs = RadioSources(td, decoder_catalog=lambda: [])
            rs._marine_events.append({'data_source': 'AIS', 'received_at': 1.0, 'title': 'ship'})
            for i in range(MAX_MESSAGES + 10):
                rs._sonde_events.append({'data_source': 'SONDE', 'received_at': float(i + 2), 'title': f's{i}'})
            self.assertEqual(len(rs._marine_events), 1)
            self.assertEqual(rs._marine_events[0]['title'], 'ship')

    def test_profile_bundle_excludes_dpapi_and_roundtrips_sqlite(self):
        with tempfile.TemporaryDirectory() as td:
            prof = Path(td) / 'profile'
            prof.mkdir()
            (prof / 'settings.json').write_text('{"receiver":"usb"}', encoding='utf-8')
            (prof / 'sharing-key.dpapi').write_bytes(b'secret-dpapi')
            db = sqlite3.connect(prof / 'airspace.sqlite3')
            db.execute('CREATE TABLE t(x INTEGER)')
            db.execute('INSERT INTO t VALUES(42)')
            db.commit()
            db.close()

            bundle = Path(td) / 'export.zip'
            res = export_profile_bundle(prof, bundle)
            self.assertIn('settings.json', res['files'])
            self.assertIn('airspace.sqlite3', res['files'])
            with zipfile.ZipFile(bundle) as zf:
                names = set(zf.namelist())
                self.assertNotIn('profile/sharing-key.dpapi', names)
                self.assertIn('credentials-checklist.txt', names)

            dest = Path(td) / 'restore'
            imp = import_profile_bundle(bundle, dest)
            self.assertIn('settings.json', imp['restored'])
            self.assertFalse((dest / 'sharing-key.dpapi').exists())
            rcon = sqlite3.connect(dest / 'airspace.sqlite3')
            try:
                self.assertEqual(rcon.execute('SELECT x FROM t').fetchone()[0], 42)
            finally:
                rcon.close()

    def test_community_feeds_provider_health_and_enriched_weather(self):
        self.assertTrue(all(p['enabled_by_default'] is False for p in COMMUNITY_ADSB_PRESETS))
        self.assertEqual(aiscatcher_geojson_endpoint('127.0.0.1', 8100)['cli_hint'], '-N 8100 geojson on')
        with self.assertRaises(ValueError):
            aiscatcher_geojson_endpoint('bad host', 8100)
        health = build_provider_health({
            'feeder': {'state': 'working', 'monitor': {'mlat_problem': ''}},
            'planefinder': {'state': 'disabled'},
            'airframes': {'sharing': {'state': 'stopped'}, 'status': {}},
            'log': [{'message': 'USB read error 433'}, {'message': 'ok'}],
        })
        self.assertEqual(health['usb_error_433_count'], 1)
        self.assertEqual(len(health['providers']), 3)

        summary = weather_summary({'pressure_hpa': 1013, 'humidity_percent': 72, 'swell_metres': 1.4})
        self.assertIn('1013\u00a0hPa', summary)
        self.assertIn('72\u00a0%', summary)
        self.assertIn('1.4\u00a0m', summary)

    def test_emergency_register_import_csv_and_json(self):
        csv_reg = parse_register_csv_or_json('id,role\nVH-ABC,water_bomber\nICAO:abc123,rescue\n')
        self.assertEqual(csv_reg, {'VHABC': 'water_bomber', 'ICAO:ABC123': 'rescue'})
        json_reg = parse_register_csv_or_json(json.dumps([{'icao': 'def456', 'role': 'medical'}]))
        self.assertEqual(json_reg, {'ICAO:DEF456': 'medical'})
        with self.assertRaises(ValueError):
            parse_register_csv_or_json(json.dumps({'VH-ABC': 'rescue', 'VHABC': 'medical'}))

    def test_api_routes_and_wave3_dialogs(self):
        from PySide6.QtWidgets import QApplication
        from frw.config import Settings
        from frw.control import Controller
        from frw.native_wave3 import CommunityFeedsDialog, ProfileBundleDialog, ProviderHealthDialog
        from frw.runtime import Receiver

        app = QApplication.instance() or QApplication([])
        self.assertIsNotNone(app)
        with tempfile.TemporaryDirectory() as td:
            receiver = Receiver(Settings(Path(td)), ROOT / 'work/runtime')
            try:
                controller = Controller(receiver, lambda: None)
                health_res = controller.execute('/api/provider-health', 'GET')
                self.assertEqual(health_res.status, 200)
                self.assertIn('single_sdr_note', health_res.data)
                feeds_res = controller.execute('/api/community-feeds', 'GET')
                self.assertEqual(feeds_res.status, 200)
                self.assertEqual(len(feeds_res.data['presets']), 3)
                self.assertTrue(all(p['enabled_by_default'] is False for p in feeds_res.data['presets']))

                ph_dlg = ProviderHealthDialog(receiver.snapshot)
                self.assertGreaterEqual(ph_dlg.table.rowCount(), 1)
                cf_dlg = CommunityFeedsDialog()
                self.assertEqual(cf_dlg.table.rowCount(), 3)
                self.assertIn('-N 8100 geojson on', cf_dlg.hint_label.text())
                pb_dlg = ProfileBundleDialog(Path(td))
                self.assertTrue(pb_dlg.include_history.isChecked())
                for dlg in (ph_dlg, cf_dlg, pb_dlg):
                    dlg.close()
                    dlg.deleteLater()
            finally:
                receiver.stop()
                receiver.log.close()


if __name__ == '__main__':
    unittest.main()
