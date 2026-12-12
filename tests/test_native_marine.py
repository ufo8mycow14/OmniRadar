"""Check the Shipping connections dialog without any radio or network access."""
from pathlib import Path
import os
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'work/desktoplibs'), str(ROOT / 'work/applibs')]
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtWidgets import QApplication, QLineEdit, QWidget
except ImportError as error:
    raise unittest.SkipTest('PySide6 is required for native shipping settings.') from error

from frw.marine_exchange import MarineExchange
from frw.native_marine import ShippingTable
from frw.native_marine_settings import MarineSettings
from frw.ship_panel import detail_text


class MarineReadingsTests(unittest.TestCase):
    def test_numeric_sort_fields_remain_numeric_when_speed_is_a_lower_bound(self):
        table = ShippingTable(False)
        row = dict(mmsi='123456789', speed_over_ground_knots=62.0, speed_lower_bound=True)
        table.replace([row])
        index = table.index(0, table.columns.index('Speed (kt)'))
        self.assertEqual(table.data(index), '≥62.0')
        self.assertIn('Speed (kt): ≥62.0', detail_text(row, []))
        self.assertEqual(row['speed_over_ground_knots'], 62.0)
        table.replace([dict(row, speed_lower_bound=False)])
        self.assertEqual(table.data(index), '62.0')


class MarineSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.exchange = MarineExchange(Path(folder.name))
        self.addCleanup(self.exchange.close)
        self.owner = QWidget()
        self.addCleanup(self.owner.deleteLater)
        self.pending = []
        sources = [dict(source='serial', name='Test AIS', id='12345678', enabled=True),
                   dict(source='udp', name='Remote', id='abcdef01', enabled=True),
                   dict(source='serial', name='Disabled', id='87654321', enabled=False)]
        self.dialog = MarineSettings(lambda *args: self.pending.append(args), lambda: (2, 1, 3, 4), sources, self.owner)
        self.addCleanup(self.dialog.close)

    def test_no_requests_or_edits_after_failed_or_blocked_load(self):
        path, data, loaded = self.pending.pop()
        self.assertEqual(path, '/api/marine/settings')
        self.assertIsNone(data)
        loaded(None, 'Unavailable')
        self.assertFalse(self.dialog.body.isEnabled())
        loaded(dict(self.exchange.settings(), blocked=True, has_key=True), None)
        self.dialog.save.click()
        self.dialog.request.click()
        self.assertEqual(self.pending, [])

    def test_only_enabled_serial_sources_and_explicit_secret_changes(self):
        self.pending.pop()[2](self.exchange.settings(), None)
        dialog = self.dialog
        self.assertEqual(dialog.source.count(), 1)
        self.assertEqual(dialog.key.echoMode(), QLineEdit.EchoMode.Password)
        self.assertFalse(dialog.enable.isChecked())
        self.assertFalse(dialog.request.isEnabled())
        dialog.key.setText('synthetic')
        dialog.identities.setText('123456789')
        dialog.save.click()
        path, changes, saved = self.pending.pop()
        self.assertEqual(path, '/api/marine/settings')
        self.assertEqual(changes['destinations'], {})
        saved(None, 'Storage unavailable')
        self.assertFalse(dialog.request.isEnabled())
        saved(self.exchange.configure(changes, set()), None)
        self.assertFalse(dialog.key.text())
        dialog.save.click()
        _, updates, done = self.pending.pop()
        self.assertNotIn('api_key', updates)
        done(self.exchange.configure(updates, set()), None)
        dialog.request.click()
        path, data, _ = self.pending.pop()
        self.assertEqual((path, data), ('/api/marine/refresh', {}))

    def test_imo_filters_and_station_poll_keep_unsaved_changes(self):
        dialog = self.dialog
        self.pending.pop()[2](self.exchange.settings(), None)
        self.assertEqual(dialog.max_age.value(), 10)
        self.assertFalse(dialog.check_station.isEnabled())
        dialog.key.setText('synthetic')
        dialog.imo.setText('9876543')
        dialog.max_age.setValue(3)
        dialog.station_id.setText('42')
        dialog.save.click()
        _, patch, done = self.pending.pop()
        self.assertEqual((patch['imo'], patch['max_age_minutes']), ('9876543', 3))
        self.assertNotIn('station_id', patch)
        settings = self.exchange.configure(patch, set())
        done(settings, None)
        dialog.imo.setText('1234567')
        dialog.check_station.click()
        path, request, respond = self.pending.pop()
        self.assertEqual((path, request), ('/api/marine/refresh', {'station_id': '42'}))
        respond(dict(settings, request_pending=True), None)
        self.assertTrue(dialog.poll.isActive())
        self.assertFalse(dialog.reload.isEnabled())
        dialog.poll.stop()
        dialog.poll.timeout.emit()
        path, request, respond = self.pending.pop()
        self.assertEqual((path, request), ('/api/marine/settings', None))
        respond(dict(settings, message='Checked'), None)
        self.assertEqual(dialog.status.text(), 'Checked')
        self.assertEqual(dialog.imo.text(), '1234567')
        self.assertTrue(dialog.save.isEnabled())

    def test_aprs_credentials_and_consent_stay_on_their_tab(self):
        dialog = self.dialog
        self.pending.pop()[2](self.exchange.settings(), None)
        dialog.select_partner('aprs.fi')
        upload = dialog.aprs
        self.assertFalse(upload.isHidden())
        self.assertEqual(upload.source.count(), 1)
        self.assertIsNone(upload.source.currentData())
        self.assertFalse(upload.enabled.isChecked())
        self.assertFalse(upload.voyage.isChecked())
        self.assertEqual(upload.password.echoMode(), QLineEdit.EchoMode.Password)
        self.assertEqual((upload.interval.minimum(), upload.interval.maximum()), (60, 300))
        upload.source.setCurrentIndex(0)
        upload.password.setText('fixture-only')
        upload.station.setText('TEST-12')
        upload.interval.setValue(125)
        upload.enabled.setChecked(True)
        dialog.select_partner('VesselFinder')
        self.assertTrue(upload.isHidden())
        dialog.save.click()
        _, partner, complete = self.pending.pop()
        self.assertNotIn('aprs', partner)
        self.assertNotIn('fixture-only', str(partner))
        complete(self.exchange.configure(partner, set()), None)
        dialog.select_partner('aprs.fi')
        dialog.save.click()
        _, changes, saved = self.pending.pop()
        self.assertEqual(changes['aprs'], dict(source='12345678', station='TEST-12', password='fixture-only',
                                                  enabled=True, voyage=False, interval_seconds=125))
        self.assertEqual(changes['destinations'], {})
        saved(self.exchange.configure(changes, {'12345678'}), None)
        self.assertEqual(upload.password.text(), '')
        self.assertIn('Saved', upload.password.placeholderText())
        self.assertNotIn('password', upload.changes())
        upload.voyage.setChecked(True)
        dialog.request.click()
        path, data, refresh = self.pending.pop()
        self.assertEqual((path, data), ('/api/marine/settings', None))
        snapshot = self.exchange.settings()
        snapshot['aprs'].update(pending=42, running=True)
        refresh(snapshot, None)
        self.assertIn('Pending 42', upload.status.text())
        self.assertTrue(upload.voyage.isChecked())
        upload.password.setText('discard-this')
        upload.clear_password.setChecked(True)
        self.assertFalse(upload.enabled.isChecked())
        self.assertFalse(upload.password.text())
        self.assertFalse(upload.password.isEnabled())
        dialog.save.click()
        _, changes, saved = self.pending.pop()
        saved(self.exchange.configure(changes, set()), None)
        self.assertFalse(self.exchange.settings()['aprs']['has_password'])
        self.assertFalse(upload.enabled.isChecked())

    def test_aprs_missing_serial_profile_is_not_substituted_on_reload(self):
        dialog = self.dialog
        self.pending.pop()[2](self.exchange.settings(), None)
        dialog.select_partner('aprs.fi')
        dialog.aprs.password.setText('discard-this')
        dialog.reload.click()
        self.assertFalse(dialog.aprs.password.text())
        self.pending.pop()[2]({'profiles': [dict(source='serial', id='12345678', enabled=True, name='New'),
                                             dict(source='serial', id='56783412', enabled=True, name='Air', protocol='adsb')]}, None)
        snapshot = self.exchange.settings()
        snapshot['aprs'].update(enabled=True, source='99999999', station='TEST-12', has_password=True)
        self.pending.pop()[2](snapshot, None)
        self.assertEqual(dialog.aprs.source.count(), 1)
        self.assertFalse(dialog.aprs.changes()['source'])
        self.assertEqual(dialog.aprs.source.currentIndex(), -1)

    def test_station_only_key_needs_no_position_filter_and_polling_stops(self):
        dialog = self.dialog
        settings = self.exchange.configure({'api_key': 'synthetic'}, set())
        self.pending.pop()[2](settings, None)
        self.assertFalse(dialog.request.isEnabled())
        self.assertTrue(dialog.check_station.isEnabled())
        dialog.station_id.setText('42')
        dialog.check_station.click()
        dialog.polls_remaining = 0
        self.pending.pop()[2](dict(settings, request_pending=True), None)
        self.assertFalse(dialog.poll.isActive())
        self.assertIn('Ships panel', dialog.status.text())
        self.assertTrue(dialog.reload.isEnabled())
        self.assertFalse(dialog.request.isEnabled())
