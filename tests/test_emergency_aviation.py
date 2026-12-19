import unittest

from frw.emergency_aviation import classify, matches_service, registry, supplements


class EmergencyAviationTests(unittest.TestCase):
    def test_worldwide_roles_and_transponder_are_independent(self):
        for callsign, role in [('BMB42', 'water_bomber'), ('TANKER4', 'water_bomber'), ('HTK1', 'helitak'),
                               ('AIROBS1', 'air_observer'), ('MEDEVAC7', 'medical'), ('RESCUE4', 'rescue'),
                               ('POLAIR3', 'police'), ('NPAS11', 'police'), ('HEMS2', 'medical')]:
            original = {'callsign': callsign}
            candidate = classify(original, {})
            self.assertTrue(matches_service(candidate, role))
            self.assertTrue(matches_service(candidate, 'all'))
            self.assertFalse(matches_service(candidate, 'distress'))
            self.assertNotIn('service_role', original)
            self.assertEqual(classify(candidate, {})['role_basis'], 'Callsign hint')
        for code in ['7500', '7600', '7700']:
            self.assertTrue(matches_service({'squawk': code}, 'all'))
        self.assertTrue(matches_service({'emergency_state': 2}, 'distress'))
        for callsign in ['QFA42', 'BMB123X', 'SARATOGA', 'POLAIRPORT', 'HTKXYZ', '']:
            self.assertFalse(matches_service(classify({'callsign': callsign, 'squawk': '1200'}, {}), 'all'))

    def test_register_is_global_explicit_and_rejects_duplicates(self):
        fleet = registry('VH-ABC,water_bomber\nG-TEST,rescue\nN12345,medical\nICAO:abc123,police\nD-HABC,helitak')
        for key, role in [('VHABC', 'water_bomber'), ('GTEST', 'rescue'), ('N12345', 'medical'), ('D-HABC', 'helitak')]:
            self.assertTrue(matches_service(classify({'planefinder': {'registration': key}}, fleet), role))
        self.assertTrue(matches_service(classify({'icao': 'ABC123'}, fleet), 'police'))
        self.assertFalse(matches_service(classify({'registration': 'N12345', 'icao': 'ABC123'}, fleet), 'all'))
        for text in ['VH-ABC,rescue\nVHABC,medical', 'ICAO:000000,rescue', 'ABC,invalid', 'X,medical']:
            with self.assertRaises(ValueError):
                registry(text)

    def test_provider_positions_require_fresh_exact_identity_and_do_not_modify_local_rows(self):
        local = classify({'icao': 'ABC123', 'callsign': 'HEMS4'}, {})
        source = {'icao': 'abc123', 'latitude': 40, 'longitude': -75, 'timestamp': 950}
        def imported(row, original=local):
            return supplements([original], {}, (('opensky', {'received_at': 999, 'rows': [row]}),), 1000)
        self.assertEqual(imported(source)[0]['service_role'], 'medical')
        self.assertNotIn('latitude', local)
        self.assertFalse(imported(source, dict(local, latitude=30, longitude=20)))
        for bad in [dict(timestamp=800), dict(timestamp=1001), dict(icao='ABC124'), dict(latitude=91),
                    dict(longitude=float('nan')), dict(latitude=True), dict(timestamp=None)]:
            self.assertFalse(imported(dict(source, **bad)))

    def test_airborne_requires_explicit_flight_state_and_emergency_match(self):
        for state in (True, False, None):
            for fields in ({'callsign': 'HEMS2'}, {'squawk': '7700'}):
                row = classify({**fields, 'on_ground': state}, {})
                self.assertEqual(matches_service(row, 'airborne'), state is False)
        self.assertFalse(matches_service({'on_ground': False}, 'airborne'))
