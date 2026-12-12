from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from frw.config import ConfigError, Settings, protect
from frw.control import Controller
from frw.marine_exchange import MarineExchange
from frw.runtime import Receiver
from frw.ship_panel import describe_tracks


class CommunityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.now = 1800000000.0
        self.hub = MagicMock(return_value=[])
        self.service = self.make_service()
        self.filters = dict(api_key='test-only', approved=True, bounds='12,10,20,24', interval_seconds=120)
        self.fixture = dict(mmsi=123456789, name='SYNTHETIC', lat=11, lon=21, ship_type=8443,
                            speed_kn=7.2, course_deg=145.5, heading_deg=145, destination='PORT',
                            length_m=39, beam_m=6, transponder_type='class_a', nav_status='under_way_engine',
                            country='NL', callsign='TEST', hidden='not public')
        self.requests = []
        self.reply = self.page([self.fixture])
        self.headers = {'X-RateLimit-Remaining': '29'}

    def make_service(self):
        exchange = MarineExchange(self.directory, clock=lambda: self.now, fetch=self.hub)
        self.addCleanup(exchange.close)
        return exchange

    def page(self, rows, *, full=True, cursor='v_1', following=None, expire=1800):
        stamp = datetime.fromtimestamp(self.now, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        url = 'https://api.aiscatcher.org/v1/vessels?bbox=20,10,24,12&limit=100&cursor='
        return dict(data=[dict({'last_seen': stamp, 'age_s': 0}, **row) for row in rows],
                    meta=dict(full=full, expire_s=expire, time=stamp, poll=url+cursor,
                              next=url+following if following else None, complete=not following, count=len(rows)))

    def request(self, **options):
        def respond(request, timeout):
            self.requests.append(request)
            self.assertEqual(timeout, 12)
            if isinstance(self.reply, Exception):
                raise self.reply
            response = MagicMock()
            response.read.return_value = self.reply if isinstance(self.reply, bytes) else json.dumps(self.reply).encode()
            response.headers = self.headers
            response.__enter__.return_value = response
            return response

        with patch('frw.ais_community.build_opener') as opener:
            opener.return_value.open.side_effect = respond
            self.service.request(**options)
            if self.service._reader:
                self.service._reader.join(3)
                self.assertFalse(self.service._reader.is_alive())

    def community(self, **overrides):
        return self.service.configure({'catcher': {**self.filters, **overrides}}, set())

    def tracks(self, *local):
        return self.service.overlay(dict(tracks=list(local), profiles=[], messages=[]))['tracks']

    def test_consent_limits_and_secret_storage(self):
        self.assertIn('AIS-catcher', self.service.settings()['partners'])
        for invalid in (dict(approved=False), dict(approved=1), dict(interval_seconds=119), dict(mmsi='123456789'),
                        dict(max_age_minutes=True), dict(bounds='15,10,20,24'), dict(bounds='12,10,20,25'),
                        dict(api_key='bad\rvalue'), dict(bounds='', mmsi='123'), dict(unknown=True),
                        dict(bounds='', automatic=True), dict(api_key='', automatic=True)):
            with self.subTest(invalid=invalid), self.assertRaises(ConfigError):
                self.community(**invalid)
        settings = self.community()
        self.assertTrue(settings['catcher']['has_key'])
        self.assertNotIn(self.filters['api_key'], json.dumps(settings))
        self.service = self.make_service()
        self.assertTrue(self.service.settings()['catcher']['has_key'])
        self.service.configure({'catcher': {'api_key': '', 'approved': False}}, set())
        self.assertFalse(self.make_service().settings()['catcher']['has_key'])

    def test_request_contract_details_and_local_precedence(self):
        self.community()
        self.request(provider='AIS-catcher')
        request, = self.requests
        url = urlsplit(request.full_url)
        self.assertEqual((url.scheme, url.netloc, url.path), ('https', 'api.aiscatcher.org', '/v1/vessels'))
        self.assertEqual(request.get_header('Authorization'), 'Bearer ' + self.filters['api_key'])
        self.assertNotIn(self.filters['api_key'], request.full_url)
        self.assertEqual(parse_qs(url.query), {'bbox':['20,10,24,12'], 'limit':['100']})
        track, = self.tracks()
        self.assertEqual((track['data_source'], track['mmsi'], track['ship_type']), ('AIS-catcher', '123456789', 8443))
        self.assertEqual((track['speed_over_ground_knots'], track['course_over_ground_deg'], track['heading_deg']), (7.2,145.5,145))
        self.assertNotIn('hidden', track)
        local = dict(mmsi='123456789', data_source='AIS', position_current=True, latitude=10)
        self.assertEqual(self.tracks(local), [local])
        self.assertEqual(self.tracks(dict(local, position_current=False, own_vessel=True))[0]['data_source'], 'AIS')
        feed = self.service.overlay(dict(tracks=[], messages=[], profiles=[]))
        describe_tracks(feed, (None,None), '123456789')
        for expected in ('AIS-catcher', 'SYNTHETIC', 'PORT', '8443', 'Length (m): 39'):
            self.assertIn(expected, feed['selected_details'])
        self.assertNotIn(self.filters['api_key'], json.dumps(feed))
        self.assertIn('Last reported', feed['selected_details'])
        self.assertNotIn('Position utc:', feed['selected_details'])

    def test_one_page_per_slot_follow_poll_and_expire(self):
        self.community()
        self.reply = self.page([self.fixture], following='v_next')
        self.request(provider='AIS-catcher')
        with self.assertRaises(ConfigError):
            self.request(provider='AIS-catcher')
        self.now += 120
        self.reply = self.page([dict(self.fixture, mmsi=234567890)], full=True, cursor='v_change')
        self.request(provider='AIS-catcher')
        self.assertEqual(len(self.tracks()), 2)
        self.now += 120
        self.reply = self.page([dict(self.fixture, name='UPDATED')], full=False, cursor='v_later')
        self.request(provider='AIS-catcher')
        self.assertEqual({row['name'] for row in self.tracks()}, {'SYNTHETIC','UPDATED'})
        self.assertEqual([parse_qs(urlsplit(request.full_url).query).get('cursor') for request in self.requests],
                         [None, ['v_next'], ['v_change']])
        self.now += 120
        self.reply = self.page([self.fixture], full=True, expire=30)
        self.request(provider='AIS-catcher')
        self.assertEqual(len(self.tracks()), 1)
        self.now += 31
        self.assertFalse(self.tracks())

    def test_filter_and_identity_choice_drop_unusable_rows(self):
        self.community(bounds='', mmsi='123456789,234567890', voyage=False)
        self.reply = self.page([self.fixture, dict(self.fixture, mmsi=345678901),
                                dict(self.fixture, mmsi=234567890, lat=91), dict(self.fixture, mmsi=234567890, age_s=999),
                                dict(self.fixture, mmsi=234567890, last_seen='invalid')])
        self.request(provider='AIS-catcher')
        row, = self.tracks()
        self.assertNotIn('name', row)
        self.assertNotIn('destination', row)
        self.assertEqual(parse_qs(urlsplit(self.requests[0].full_url).query), {'mmsi':['123456789,234567890'],'limit':['100']})

    def test_failed_poll_never_follows_a_remote_url_or_exposes_private_fields(self):
        self.community()
        self.request(provider='AIS-catcher')
        self.now += 120
        self.reply['meta']['poll'] = 'https://example.invalid/v1/vessels?cursor=private'
        self.request(provider='AIS-catcher')
        self.assertEqual(len(self.tracks()), 1)
        self.assertEqual(len(self.requests), 2)
        self.assertTrue(all(request.host == 'api.aiscatcher.org' for request in self.requests))
        self.assertNotIn('private', json.dumps(self.service.settings()))
        self.assertGreaterEqual(self.service.settings()['catcher']['retry_seconds'], 300)

    def test_two_automatic_sources_rotate_and_cool_down_independently(self):
        self.community(automatic=True)
        self.service.configure({'api_key':'hub-fixture', 'mmsi':'123456789', 'automatic':True, 'interval_seconds':60}, set())
        self.request(automatic=True)
        self.assertEqual(self.hub.call_count, 1)
        self.assertNotIn(self.filters['api_key'], repr(self.hub.call_args))
        self.request(automatic=True)
        self.assertFalse(self.requests)
        self.now += 60
        self.reply = HTTPError('https://example.invalid', 429, 'private', {'Retry-After':'900'}, None)
        self.request(automatic=True)
        self.assertEqual(len(self.requests), 1)
        self.assertNotIn('private', self.service.settings()['message'])
        self.service = self.make_service()
        self.assertEqual(self.service.settings()['catcher']['retry_seconds'], 900)
        self.now += 60
        self.request(automatic=True)
        self.assertEqual(self.hub.call_count, 2)
        with self.assertRaises(ConfigError):
            self.request(provider='AIS-catcher')
        self.assertEqual(self.hub.call_count, 2)

    def test_freshest_partner_observation_wins_and_no_automatic_requests_without_opt_in(self):
        self.community()
        self.service.configure({'api_key':'hub-fixture', 'mmsi':'123456789'}, set())
        self.request(automatic=True)
        self.assertIsNone(self.service._reader)
        self.hub.return_value = [dict(mmsi='123456789', data_source='AISHub', position_received_at=self.now-1, position_current=True)]
        self.request()
        self.request(provider='AIS-catcher')
        self.assertEqual([row['data_source'] for row in self.tracks()], ['AIS-catcher'])
        self.service.configure({'catcher':{'api_key':''}}, set())
        self.assertEqual([row['data_source'] for row in self.tracks()], ['AISHub'])

    def test_controller_explicit_provider_rejects_practice_and_unknown_names(self):
        receiver = Receiver(Settings(self.directory), self.directory/'runtime')
        self.addCleanup(receiver.log.close)
        self.addCleanup(receiver.stop_radio_sources)
        controller = Controller(receiver, lambda: None)
        payload = {'provider':'AIS-catcher'}
        self.assertEqual(controller.execute('/api/marine/settings', 'POST', {'catcher':self.filters}).status, 200)
        for invalid in ({'provider':'other'}, {'provider':[]}, dict(payload, station_id='1')):
            self.assertEqual(controller.execute('/api/marine/refresh', 'POST', invalid).status, 400)
        with patch('frw.ais_community.build_opener') as opener:
            opener.return_value.open.return_value.__enter__.return_value.read.return_value = json.dumps(self.reply).encode()
            self.assertEqual(controller.execute('/api/marine/refresh', 'POST', payload).status, 200)
            receiver.airframes_service().marine._reader.join(3)
            for mode in ('practice','iq-file'):
                receiver.settings.value['receiver'] = mode
                self.assertEqual(controller.execute('/api/marine/refresh', 'POST', payload).status, 409)
            opener.assert_called_once()

    def test_existing_profile_migrates_disabled_and_invalid_cooldown_fails_closed(self):
        self.service.configure({'api_key':'hub-fixture','mmsi':'123456789','automatic':True}, set())
        legacy = dict(self.service._settings)
        del legacy['catcher']
        for edits in ({}, {'catcher_retry':False}, {'catcher_last':-10}, {'catcher_last':'private'}):
            with self.subTest(edits=edits):
                saved = json.dumps(dict(settings=legacy, retry=self.now+10, **edits)).encode()
                self.service._path.write_bytes(protect(saved) if os.name == 'nt' else saved)
                recovered = self.make_service().settings()
                self.assertFalse(recovered['catcher']['has_key'])
                self.assertFalse(recovered['catcher']['automatic'])
                self.assertFalse(recovered['balanced'])
                self.assertEqual(recovered['blocked'], bool(edits))
                self.assertEqual(recovered['has_key'], not edits)
                self.assertEqual(recovered['retry_seconds'], 0 if edits else 10)
                self.assertNotIn('hub-fixture',json.dumps(recovered))

    def test_quota_last_unit_and_server_delays_survive_restart(self):
        self.community()
        self.headers['X-RateLimit-Remaining'] = '0'
        self.request(provider='AIS-catcher')
        self.assertEqual(self.make_service().settings()['catcher']['retry_seconds'], 3600)
        self.assertEqual(len(self.tracks()), 1)
        self.now += 3600
        for status, headers, delay in [(429, {}, 3600), (429, {'Retry-After':'1'}, 120),
                                       (401, {}, 86400), (403, {}, 86400), (503, {}, 300)]:
            with self.subTest(status=status):
                self.reply = HTTPError('https://example.invalid', status, 'sensitive', headers, None)
                self.request(provider='AIS-catcher')
                self.assertTrue(self.reply.closed)
                self.service = self.make_service()
                self.assertEqual(self.service.settings()['catcher']['retry_seconds'], delay)
                self.now += delay

    def test_one_hour_scheduler_budget_and_manual_calls_never_fall_through(self):
        self.community(automatic=True)
        self.service.configure({'api_key':'hub-fixture','mmsi':'123456789','automatic':True,'interval_seconds':60},set())
        self.assertTrue(self.service.settings()['balanced'])
        for seconds in range(0, 3600, 30):
            self.reply = self.page([], full=seconds < 120, cursor='v_' + str(seconds))
            self.request(automatic=True)
            self.now += 30
        self.assertEqual((self.hub.call_count,len(self.requests)), (30,30))
        self.assertEqual(len([request for request in self.requests if 'cursor=' not in request.full_url]), 1)
        with self.assertRaises(ConfigError):
            self.request(provider='AIS-catcher')
        self.assertEqual(self.hub.call_count, 30)

    def test_key_filter_change_discards_old_cursor_and_cooldown_survives(self):
        self.community()
        self.request(provider='AIS-catcher')
        self.service.configure({'catcher':{'api_key':'different','bounds':'','mmsi':'123456789'}}, set())
        self.assertFalse(self.tracks())
        self.assertEqual(self.service.settings()['catcher']['retry_seconds'],120)
        self.now += 120
        self.request(provider='AIS-catcher')
        self.assertNotIn('cursor',self.requests[1].full_url)
        self.assertNotIn('bbox',self.requests[1].full_url)
        self.assertEqual(self.requests[1].get_header('Authorization'),'Bearer different')

    def test_malformed_or_oversized_responses_do_not_replace_a_current_page(self):
        self.community()
        for bad in (b'{', b'x'*(1024*1024+1), [], {'data': [], 'meta':None},
                    self.page([self.fixture]*101), self.page([],expire=-1), self.page([],cursor='')):
            self.reply = self.page([self.fixture])
            self.request(provider='AIS-catcher')
            self.now += 120
            self.reply = bad
            self.request(provider='AIS-catcher')
            self.assertEqual(len(self.tracks()),1)
            self.assertEqual(self.service.settings()['catcher']['retry_seconds'],300)
            self.now += 300

    def test_rejected_cursor_waits_then_refetches_without_losing_filters_or_stale_paging(self):
        self.community(automatic=True)
        self.reply = self.page([self.fixture], following='v_obsolete')
        self.request(automatic=True)
        self.now += 120
        self.reply = HTTPError('https://example.invalid', 400, 'private', {}, None)
        self.request(automatic=True)
        self.assertFalse(self.service.settings()['catcher']['more'])
        self.assertEqual(len(self.tracks()), 1)
        self.now += 299
        self.request(automatic=True)
        self.assertEqual(len(self.requests), 2)
        self.now += 1
        self.reply = self.page([dict(self.fixture, mmsi=234567890)])
        self.request(automatic=True)
        self.assertEqual(self.requests[2].full_url, self.requests[0].full_url)
        self.assertEqual([row['mmsi'] for row in self.tracks()], ['234567890'])

    def test_invalid_page_count_does_not_erase_last_valid_listing(self):
        self.community()
        self.request(provider='AIS-catcher')
        self.now += 120
        self.reply = self.page([])
        self.reply['meta']['count'] = False
        self.request(provider='AIS-catcher')
        self.assertEqual(len(self.tracks()), 1)
        self.assertEqual(self.service.settings()['catcher']['retry_seconds'], 300)

    def test_failed_reservation_does_not_contact_either_provider(self):
        self.community(automatic=True)
        with patch.object(self.service, '_save', side_effect=OSError('private')):
            self.request(automatic=True)
        self.assertFalse(self.requests)
        self.hub.assert_not_called()
        self.assertTrue(self.service.settings()['blocked'])
        self.assertNotIn('private', self.service.settings()['message'])
