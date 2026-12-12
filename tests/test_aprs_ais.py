from datetime import UTC, datetime
from email import policy
from email.parser import BytesParser
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from frw.aprs_ais import Uploader
from frw.config import ConfigError, Settings
from frw.control import Controller
from frw.marine_exchange import MarineExchange
from frw.radio_sources import _ProfileWorker, validate_profile
from frw.runtime import Receiver
from test_ais_reports import _bits, _class_a, _frame, _sentence, _type5


class AprsAisTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)
        self.now = datetime(2026, 12, 13, 4, 5, 6, tzinfo=UTC).timestamp()
        self.config = dict(enabled=True, source='12345678', station='TEST-12', password='fixture-only',
                           voyage=False, interval_seconds=60)
        self.sources = {self.config['source']}
        self.live = True
        self.connection = self.enterContext(patch('http.client.HTTPSConnection'))
        self.client = self.connection.return_value
        self.client.getresponse.return_value.status = 200
        self.enterContext(patch('socket.socket.connect', side_effect=AssertionError('No external network')))

    def exchange(self, **options):
        service = MarineExchange(self.directory, clock=lambda: self.now, live_allowed=lambda: self.live, **options)
        self.addCleanup(service.close)
        return service

    def start(self, **changes):
        service = self.exchange()
        service.configure({'aprs': {**self.config, **changes}}, self.sources)
        service.start()
        return service

    def document(self):
        self.connection.assert_called_once_with('aprs.fi', timeout=5)
        method, target = self.client.request.call_args.args
        self.assertEqual((method, target), ('POST','/jsonais/post/fixture-only'))
        content = self.client.request.call_args.kwargs
        body, headers = content['body'], content['headers']
        self.assertNotIn(b'fixture-only', body)
        self.assertNotIn(b'AIVDM', body)
        message = BytesParser(policy=policy.default).parsebytes(
            ('Content-Type: '+headers['Content-Type']+'\r\n\r\n').encode('ascii')+body)
        part, = message.iter_parts()
        self.assertEqual(part.get_param('name', header='content-disposition'),'jsonais')
        self.assertEqual(part.get_content_type(), 'application/json')
        data = json.loads(part.get_payload(decode=True))
        self.assertEqual(set(data), {'protocol', 'encodetime', 'groups'})
        self.assertEqual(data['protocol'], 'jsonais')
        self.assertEqual(data['encodetime'], datetime.fromtimestamp(self.now, UTC).strftime('%Y%m%d%H%M%S'))
        group, = data['groups']
        self.assertEqual(set(group), {'path', 'msgs'})
        self.assertEqual(group['path'], [{'name': 'TEST-12'}])
        self.client.set_debuglevel.assert_called_once_with(0)
        self.client.getresponse.return_value.close.assert_called_once()
        self.client.close.assert_called_once()
        return group['msgs']

    def test_settings_require_consent_and_isolate_credentials_on_restart_and_clear(self):
        service = self.exchange()
        self.assertFalse(service.settings()['aprs']['enabled'])
        initial = service.configure({'aprs':{'password':'fixture-only'}}, set())
        self.assertTrue(initial['aprs']['has_password'])
        self.assertNotIn('fixture-only', json.dumps(initial))
        if os.name == 'nt':
            self.assertNotIn(b'fixture-only',service._path.read_bytes())
        else:
            self.assertEqual(service._path.stat().st_mode & 0o077, 0)
        service.start()
        service.submit('12345678', (_class_a(),))
        self.connection.assert_not_called()
        restored = self.exchange()
        self.assertTrue(restored.settings()['aprs']['has_password'])
        restored.configure({'aprs':{'enabled':True,'station':'PORT1','source':'12345678'}}, self.sources)
        without = restored.configure({'aprs':{'password':'','enabled':False}},set())
        self.assertFalse(without['aprs']['has_password'])
        self.assertFalse(self.exchange().settings()['aprs']['has_password'])

    def test_invalid_configurations_and_dual_destination_are_atomic(self):
        service = self.exchange()
        original = service.settings()
        for changes in ({'enabled':1}, {'voyage':1}, {'password':''}, {'source':'11111111'}, {'station':''},
                        {'station':'a station'}, {'password':'foo/bar'}, {'password':'https://example.invalid'},
                        {'password':'test?other'}, {'password':'\n'}, {'password':'a'*129}, {'station':'<station>'},
                        {'interval_seconds':True}, {'interval_seconds':59}, {'interval_seconds':301}, {'endpoint':'alternate'}):
            with self.subTest(fields=tuple(changes)), self.assertRaises(ConfigError):
                service.configure({'aprs':{**self.config,**changes}}, self.sources)
        target = dict(host='assigned.example.org',port=10110,enabled=True,source='12345678')
        with self.assertRaises(ConfigError):
            service.configure({'destinations':{'aprs.fi':target},'aprs':self.config},self.sources)
        with self.assertRaises(ConfigError):
            service.configure({'aprs':None},self.sources)
        self.assertEqual(original,service.settings())
        self.assertFalse(service._path.exists())

    def test_posts_only_valid_local_positions_latest_per_mmsi_and_no_own_or_text(self):
        service = self.start()
        service.submit('87654321', (_class_a(222333444),))
        for lines in [(_class_a()[:-2]+'ZZ',), (_class_a(latitude_raw=91*600000),),
                      (_frame(1,'0'*130,kind='VDO'),), ('$GPGGA,TEST',), (_frame(14,'0'*52),),
                      (_type5(),), (_class_a(),_class_a(999888777))]:
            service.submit('12345678',lines)
        self.assertEqual(service.settings()['aprs']['pending'],0)
        service.submit('12345678',(_class_a(),))
        self.now += 1
        service.submit('12345678',(_class_a(latitude_raw=600000),))
        self.assertEqual(service.settings()['aprs']['pending'],1)
        self.connection.assert_not_called()
        service._aprs.flush()
        row, = self.document()
        self.assertEqual(row,dict(mmsi=366967102,msgtype=1,rxtime='20261213040507',lat=1,lon=3047313/600000,
                                  speed=12.5,course=85.1,heading=90,status=0))
        self.assertEqual(service.settings()['aprs']['posted'],1)
        self.assertEqual(service.settings()['aprs']['pending'],0)
        self.assertNotIn('fixture-only',json.dumps(service.overlay({'tracks':[]})))

    def test_class_a_and_b_keep_actual_type_and_omit_motion_sentinels(self):
        service = self.start()
        for kind, speed in ((2, 1022), (3, 1023), (18, 80)):
            prefix = '0' * 8 if kind == 18 else _bits(4, 15) + '0' * 8
            bits = prefix + _bits(10, speed) + '0' + _bits(28, 600000) + _bits(27, 1200000)
            bits += _bits(12, 3600) + _bits(9, 511)
            service.submit('12345678', (_frame(kind, bits.ljust(130, '0'), 366000000 + kind),))
        service._aprs.flush()
        rows = self.document()
        self.assertEqual([row['msgtype'] for row in rows], [2, 3, 18])
        for row in rows:
            expected = dict(mmsi=366000000 + row['msgtype'], msgtype=row['msgtype'], lat=2, lon=1,
                            rxtime='20261213040506')
            if row['msgtype'] == 18:
                expected['speed'] = 8
            self.assertEqual(row, expected)

    def test_worker_waits_for_interval_and_backs_off_without_replaying(self):
        service = self.exchange()
        service.configure({'aprs': dict(self.config, interval_seconds=120)}, self.sources)
        waits = []

        def wait_for_batch(delay):
            waits.append(delay)
            if len(waits) == 1:
                service.submit('12345678', (_class_a(),))
            return len(waits) == 3

        self.client.getresponse.return_value.status = 429
        uploader = Uploader(service._settings['aprs'], lambda: self.now, lambda: self.live)
        with patch('frw.marine_exchange.aprs_ais.Uploader', return_value=uploader), patch.object(
                uploader._stop, 'wait', side_effect=wait_for_batch):
            service.start()
            uploader._thread.join(2)
        self.assertFalse(uploader.running)
        self.assertEqual(waits, [120, 3600, 120])
        self.assertEqual(uploader.snapshot()['failed'], 1)
        self.client.request.assert_called_once()

    def test_reservation_failure_stops_outgoing_batches_and_hides_aprs_from_fetch(self):
        requests = []
        service = self.exchange(fetch=lambda config, now: requests.append(config) or [])
        service.configure({'aprs': self.config, 'api_key': 'test-hub', 'mmsi': '366000002'}, self.sources)
        service.start()
        service.request()
        service._reader.join(2)
        self.assertEqual(len(requests), 1)
        self.assertNotIn('aprs', requests[0])
        self.assertNotIn('fixture-only', str(requests))
        service.submit('12345678', (_class_a(),))
        self.now += 70
        with patch.object(service, '_save', side_effect=OSError('private')):
            service.request()
            service._reader.join(2)
        self.assertTrue(service.settings()['blocked'])
        service.submit('12345678', (_class_a(),))
        service._aprs.flush()
        self.assertEqual(len(requests), 1)
        self.connection.assert_not_called()

    def test_type5_needs_explicit_consent_and_complete_checksum_valid_group(self):
        service = self.start(voyage=True)
        payload = _type5().split(',')[5]
        group = (_sentence(payload[:55],total=2,number=1,sequence='6'),
                 _sentence(payload[55:],total=2,number=2,sequence='6',fill=2))
        service.submit('12345678',group[:1])
        service.submit('12345678',group[1:])
        service.submit('12345678',(group[0],group[1][:-2]+'ZZ'))
        self.assertEqual(service.settings()['aprs']['pending'],0)
        service.submit('12345678',group)
        service.submit('12345678',(_class_a(),))
        service._aprs.flush()
        identity, position = self.document()
        self.assertEqual(identity['msgtype'],5)
        self.assertEqual((identity['shipname'],identity['callsign'],identity['imo'],identity['shiptype']),
                         ('PACIFIC STAR','WDA1234',1234567,70))
        self.assertNotIn('shipname',position)
        self.assertNotIn('lat',identity)

    def test_stale_practice_and_stopped_batches_never_replay(self):
        service = self.start()
        service.submit('12345678',(_class_a(),))
        self.now += 601
        service._aprs.flush()
        service.submit('12345678',(_class_a(),))
        self.live = False
        service._aprs.flush()
        self.live = True
        service.submit('12345678',(_class_a(),))
        service.stop()
        service.start()
        self.assertFalse(service.settings()['aprs']['pending'])
        service._aprs.flush()
        self.connection.assert_not_called()
        with self.assertRaises(ConfigError):
            service.configure({'aprs':{'enabled':False}},set())
        service.close()
        self.assertFalse(service.settings()['aprs']['running'])

    def test_http_errors_no_secret_no_redirect_and_failed_reports_not_retried(self):
        for problem in (301,401,429,503,OSError('/jsonais/post/fixture-only')):
            with self.subTest(problem=type(problem)):
                self.client.request.reset_mock()
                self.client.request.side_effect = problem if isinstance(problem,OSError) else None
                self.client.getresponse.return_value.status = problem
                service = self.start()
                service.submit('12345678',(_class_a(),))
                service._aprs.flush()
                service._aprs.flush()
                self.client.request.assert_called_once()
                result = service.settings()
                self.assertNotIn('fixture-only',json.dumps(result))
                self.assertEqual(result['aprs']['failed'],1)
                self.assertEqual(result['aprs']['posted'],0)
                self.assertEqual(result['aprs']['pending'],0)
                service.stop()

    def test_separate_sender_preserves_udp_and_bounds_slow_provider(self):
        reached = threading.Event()
        service = self.exchange(sender=lambda *_args: reached.set())
        udp = dict(host='assigned.example.org',port=10110,enabled=True,source='12345678')
        service.configure({'aprs':self.config,'destinations':{'AISHub':udp}}, self.sources)
        service.start()
        with patch('frw.aprs_ais.MAX_REPORTS',2):
            for identity in (100000001,100000002,100000003):
                service.submit('12345678',(_class_a(identity),))
        self.assertTrue(reached.wait(2))
        self.assertEqual(service.settings()['aprs']['pending'],2)
        self.assertEqual(service.settings()['aprs']['dropped'],1)
        self.assertEqual(service.settings()['counts']['AISHub']['failed'],0)
        service._aprs.flush()
        self.assertEqual([row['mmsi'] for row in self.document()],[100000002,100000003])

    def test_control_redaction_profile_pin_and_serial_only(self):
        receiver = Receiver(Settings(self.directory),self.directory/'runtime')
        self.addCleanup(receiver.log.close)
        self.addCleanup(receiver.stop_radio_sources)
        service = receiver.airframes_service()
        self.addCleanup(service.marine.close)
        profile = dict(id='12345678',name='Local AIS',enabled=True,protocol='ais',source='serial',serial_port='COM7')
        service.configure({'profiles':[profile]})
        control = Controller(receiver, lambda: None)
        path = '/api/marine/settings'
        answer = control.execute(path,'POST',{'aprs':self.config,'revision':0})
        self.assertEqual(answer.status,200)
        self.assertNotIn('fixture-only',str(answer))
        self.assertNotIn('fixture-only',str(control.execute(path,'GET',{})))
        self.assertEqual(control.execute(path,'POST',{'aprs':self.config,'revision':0}).status,400)
        for replacement in ([],[dict(profile,serial_port='COM9')],[dict(profile,enabled=False)]):
            with self.assertRaisesRegex(ConfigError,'Disable partner sharing'):
                service.configure({'profiles':replacement})
        service.marine.start()
        network = validate_profile(dict(id='87654321',protocol='ais',source='tcp',host='127.0.0.1',port=10110))
        _ProfileWorker(service.sources,network)._consume_line(_class_a().encode('ascii'))
        self.assertEqual(service.marine.settings()['aprs']['pending'],0)
        serial = _ProfileWorker(service.sources,validate_profile(profile))
        serial._consume_line(_class_a().encode('ascii'))
        self.assertEqual(service.marine.settings()['aprs']['pending'],1)
        receiver.settings.value['receiver'] = 'practice'
        service.marine._aprs.flush()
        self.assertEqual(control.execute(path,'POST',{'aprs':self.config}).status,409)
        self.connection.assert_not_called()
