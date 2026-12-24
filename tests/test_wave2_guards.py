"""Regression tests for Wave 2 parity, accessibility, docs, and parser fixes."""
from __future__ import annotations

import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from frw.acars_feed import _message_summary
from frw.aircraft import Aircraft
from frw.aircraft_symbols import FIREFIGHTING_ROLES, SERVICE_ROLES, aircraft_key
from frw.airframes_lookup import AirframesLookup
from frw.airport_paths import _rdp
from frw.ais_community import _track as community_track, fetch as community_fetch
from frw.config import DEFAULT, Settings
from frw.control import Controller
from frw.display import quick_match, sort_rows
from frw.emergency_aviation import classify, supplements
from frw.radarcape_display import merge_radarcape_display_rows
from frw.runtime import Receiver
from frw.ship_panel import describe_tracks
from frw.streams import Frame
from frw.support import guide_markdown
from frw.waypoints import Waypoint, WaypointCatalog, directional_waypoint


def _luminance(hex_color: str) -> float:
    rgb = [int(hex_color[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast_ratio(fg: str, bg: str) -> float:
    l1, l2 = sorted((_luminance(fg), _luminance(bg)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


class Wave2GuardsTests(unittest.TestCase):
    def test_service_roles_four_surface_parity(self):
        key = aircraft_key()
        self.assertEqual(set(key['service_roles']), set(SERVICE_ROLES))
        for path in ('src/frw/native_symbols.py', 'src/frw/native_map.py'):
            self.assertIn('SERVICE_ROLES', (ROOT / path).read_text(encoding='utf-8'))
        map_js = (ROOT / 'src/frw/web/map.js').read_text(encoding='utf-8')
        self.assertIn('service_roles', map_js)
        self.assertIn('row.service_role', map_js)

    def test_firefighting_role_cell_colors_meet_wcag_aa(self):
        for role, spec in FIREFIGHTING_ROLES.items():
            ratio = _contrast_ratio(spec['cell_fg'], spec['cell_bg'])
            with self.subTest(role=role, ratio=round(ratio, 2)):
                self.assertGreaterEqual(ratio, 4.5)

    def test_emergency_classify_preserves_firefighting_role_and_aligns_basis(self):
        row = classify({'icao': 'ABC123', 'callsign': 'MEDEVAC1', 'firefighting_role': 'helitak'}, {})
        self.assertEqual(row['firefighting_role'], 'helitak')
        original = {'icao': 'ABC123', 'callsign': 'HTK1', 'service_role': 'helitak', 'role_basis': 'Local register'}
        result = supplements(
            [original], {},
            (('opensky', {'received_at': 999, 'rows': [
                {'icao': 'ABC123', 'callsign': 'MEDEVAC2', 'latitude': -34.9, 'longitude': 138.6, 'timestamp': 990}
            ]}),),
            1000,
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['service_role'], 'helitak')
        self.assertEqual(result[0]['role_basis'], 'Local register')

    def test_user_guide_matches_help_json_and_omits_esri(self):
        help_text = (ROOT / 'src/frw/data/help.json').read_text(encoding='utf-8')
        self.assertNotIn('Esri', help_text)
        self.assertEqual((ROOT / 'docs/USER-GUIDE.md').read_text(encoding='utf-8'), guide_markdown())

    def test_nbsp_units_in_ais_and_metar_weather(self):
        from frw.ais_weather import weather_summary
        from frw.native_weather import parse_metar_record

        ais = weather_summary({'wind_knots': 18, 'wave_metres': 1.6, 'visibility_nm': 10, 'air_celsius': 21})
        for snippet in ('18\u00a0kt', '1.6\u00a0m', '10\u00a0NM', '21\u00a0°C'):
            self.assertIn(snippet, ais)

        metar = parse_metar_record({
            'icaoId': 'YPAD', 'wdir': 180, 'wspd': 12, 'wgst': 20, 'temp': 22, 'altim': 1013, 'visib': '10+',
        })
        self.assertIn('12\u00a0kt', metar['wind_text'])
        self.assertIn('20\u00a0kt', metar['wind_text'])
        self.assertIn('22\u00a0°C', metar['temp_text'])
        self.assertIn('1013\u00a0hPa', metar['pressure_text'])
        self.assertIn('10+\u00a0mi', metar['vis_text'])

    def test_aircraft_tc31_v2_gates_antenna_offset_under_mode_prefix(self):
        ac = Aircraft(dict(DEFAULT))
        raw = Frame(data=bytes(14))
        valid_decoded = {
            'icao': 'A00001', 'crc_valid': True, 'df': 17, 'typecode': 31, 'version': 2,
            'subtype': 1, 'operational_mode': 0x002A, 'capability_class': 0x0000,
        }
        invalid_decoded = {**valid_decoded, 'operational_mode': 0x402A}
        with patch.object(ac.decoder, 'decode', return_value=valid_decoded):
            ac.frame(raw, now=100.0)
        self.assertEqual(ac.rows['A00001']['antenna_offset_code'], 0x2A)
        ac2 = Aircraft(dict(DEFAULT))
        with patch.object(ac2.decoder, 'decode', return_value=invalid_decoded):
            ac2.frame(raw, now=100.0)
        self.assertNotIn('antenna_offset_code', ac2.rows['A00001'])

    def test_rdp_unwraps_antimeridian_collinear_points(self):
        pts = [(0.0, 179.90), (0.0, 180.0), (0.0, -179.90)]
        self.assertEqual(_rdp(pts, epsilon=0.001), [[0.0, 179.9], [0.0, -179.9]])

    def test_ship_panel_preserves_zero_offsets_and_marks_lower_bounds(self):
        feed = {
            'profiles': [],
            'messages': [],
            'tracks': [
                {'mmsi': '123456789', 'position_current': False, 'to_bow': 511, 'to_stern': 10,
                 'to_port': 0, 'to_starboard': 20},
                {'mmsi': '987654321', 'position_current': False, 'to_bow': 0, 'to_stern': 25,
                 'to_port': 63, 'to_starboard': 5},
            ],
        }
        describe_tracks(feed, (None, None), '')
        first, second = feed['tracks']
        self.assertEqual((first['length_m'], first.get('length_lower_bound')), (521, True))
        self.assertEqual((first['beam_m'], first.get('beam_lower_bound')), (20, None))
        self.assertEqual((second['length_m'], second.get('length_lower_bound')), (25, None))
        self.assertEqual((second['beam_m'], second.get('beam_lower_bound')), (68, True))

    def test_directional_waypoint_accepts_360_degrees(self):
        cat = WaypointCatalog({'points': [('NORTH', 0.1, 0.0)]})
        hit = directional_waypoint(cat, 0.0, 0.0, 360.0)
        self.assertIsNotNone(hit)
        self.assertEqual(hit.ident, 'NORTH')
        self.assertIsNone(directional_waypoint(cat, 0.0, 0.0, 360.1))
        self.assertIsNone(directional_waypoint(cat, 0.0, 0.0, -0.1))
        self.assertIsNone(directional_waypoint(cat, 0.0, 0.0, True))  # type: ignore[arg-type]

    def test_launcher_shutdown_error_message(self):
        import launcher
        stderr = io.StringIO()
        with patch('sys.stderr', stderr):
            launcher.report_startup_error(launcher._ShutdownError('disk busy'), headless=True)
        self.assertIn('while closing', stderr.getvalue())
        stderr = io.StringIO()
        with patch('sys.stderr', stderr):
            launcher.report_startup_error(RuntimeError('boom'), headless=True)
        self.assertIn('could not start', stderr.getvalue())

    def test_display_sort_and_search_include_airframes_fields(self):
        rows = [
            {'icao': 'AAA111', 'airframes_registration': 'VH-ZZZ'},
            {'icao': 'BBB222', 'airframes': {'registration': 'VH-AAA', 'type': 'A320'}},
        ]
        sorted_reg = sort_rows(rows, 'registration')
        self.assertEqual([r['icao'] for r in sorted_reg], ['BBB222', 'AAA111'])
        self.assertTrue(quick_match(rows[0], 'VH-ZZZ'))
        self.assertTrue(quick_match(rows[1], 'A320'))

    def test_airframes_lookup_clears_inflight_on_unexpected_exception_and_key_limit_matches_js(self):
        lookup = AirframesLookup('', enabled=True, opener=lambda *_: (_ for _ in ()).throw(RuntimeError('boom')))
        with self.assertRaises(RuntimeError):
            lookup.lookup_icao('A12B34')
        self.assertFalse(lookup._in_flight)

        lookup._cache['A12B34'] = (lookup._clock(), {'state': 'ready', 'airframe': {'id': 1, 'icao': 'A12B34'}})
        with self.assertRaises(RuntimeError):
            lookup.lookup_current_flight('A12B34', 'QFA1', observed_at=lookup._wall_clock())
        self.assertFalse(lookup._flight_in_flight)

        self.assertIn('keyInput.maxLength = 4096;', (ROOT / 'src/frw/web/airframes.js').read_text(encoding='utf-8'))

    def test_radarcape_display_ignores_bool_and_non_finite_timestamps(self):
        rows = merge_radarcape_display_rows([], {
            'updated_at': True,
            'aircraft': [{'hex': 'ABC123', 'lat': -34.9, 'lon': 138.6, 'age_seconds': 2,
                          'last_seen': True, 'position_age_seconds': float('nan')}],
        }, now=1000.0)
        self.assertEqual(rows, [])

    def test_ais_community_clock_lead_and_missing_poll_cursor(self):
        settings = {'mmsi': '', 'bounds': '', 'voyage': False, 'max_age_minutes': 5, 'api_key': 'k'}
        base = {'mmsi': '123456789', 'lat': -34.9, 'lon': 138.6, 'age_s': 0,
                'last_seen': '2026-01-01T00:00:05Z'}
        now = 1767225600.0
        self.assertIsNotNone(community_track(base, now, settings, 300))
        self.assertIsNone(community_track({**base, 'last_seen': '2026-01-01T00:00:06Z'}, now, settings, 300))

        payload = json.dumps({
            'data': [],
            'meta': {'full': True, 'expire_s': 300, 'count': 0, 'complete': True, 'next': None},
        }).encode('utf-8')
        class _FakeResponse:
            headers: dict[str, str] = {}
            def __enter__(self) -> _FakeResponse:
                return self
            def __exit__(self, *args: object) -> None:
                return None
            def read(self, _n: int) -> bytes:
                return payload
        with patch('frw.ais_community.build_opener') as opener:
            opener.return_value.open.return_value = _FakeResponse()
            page = community_fetch(settings, lambda: now, '', False)
        self.assertEqual(page.cursor, '')

    def test_acars_summary_strips_crlf_and_whitespace_q0(self):
        self.assertIn('YSSY', _message_summary({'_raw_text': '   0430 120/DS YSSY\r\n'}, 'Q2'))
        self.assertIn('MEL', _message_summary({'_raw_text': 'MEL0120SYD\r\n'}, 'QF'))
        self.assertEqual(_message_summary({'_raw_text': '   \r\n'}, 'Q0'), 'ACARS link test.')

    def test_control_rejects_non_ascii_digits_in_hours_query(self):
        with tempfile.TemporaryDirectory() as directory:
            receiver = Receiver(Settings(Path(directory)), ROOT / 'work/runtime')
            try:
                controller = Controller(receiver, lambda: None)
                self.assertEqual(controller.execute('/api/statistics?hours=٢٤&mode=live', 'GET').status, 400)
                self.assertEqual(controller.execute('/api/airport-paths?code=YPAD&hours=٢٤&mode=live', 'GET').status, 400)
            finally:
                receiver.stop()
                receiver.log.close()

    def test_native_acars_and_emergency_guards_present(self):
        acars_src = (ROOT / 'src/frw/native_acars.py').read_text(encoding='utf-8')
        self.assertIn('shiboken6.isValid(focused)', acars_src)
        emerg_src = (ROOT / 'src/frw/native_emergency.py').read_text(encoding='utf-8')
        self.assertIn('if key not in self.seen:\n                    notices.append', emerg_src)
        self.assertIn('self.seen[key] = now', emerg_src)


if __name__ == '__main__':
    unittest.main()
