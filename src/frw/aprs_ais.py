"""Opt-in aprs.fi JSON AIS output from one approved local serial receiver."""
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime
import http.client
import json
import re
import secrets
import threading
from typing import Any

from . import __version__
from .ais_reports import AISReceiver
from .config import ConfigError


NAME = 'aprs.fi'
MAX_REPORTS = 512
DEFAULTS: dict[str, Any] = dict(enabled=False, source='', station='', password='', voyage=False, interval_seconds=60)


def validate(settings: dict[str, Any]) -> None:
    if not isinstance(settings, dict) or set(settings) != set(DEFAULTS):
        raise ConfigError('Unknown aprs.fi setting.')
    if any(type(settings[key]) is not bool for key in ('enabled', 'voyage')):
        raise ConfigError('Choose valid aprs.fi sharing options.')
    interval = settings['interval_seconds']
    if type(interval) is not int or not 60 <= interval <= 300:
        raise ConfigError('Choose an aprs.fi posting interval from 60 to 300 seconds.')
    for key, pattern, label in (('station', r'[A-Za-z0-9][A-Za-z0-9_-]{0,23}', 'station name'),
                                ('password', r'[A-Za-z0-9_-]{1,128}', 'AIS upload password, not an account password or URL'),
                                ('source', r'[a-fA-F0-9-]{8,64}', 'serial AIS source')):
        value = settings[key]
        if not isinstance(value, str) or ((settings['enabled'] or value) and not re.fullmatch(pattern, value)):
            raise ConfigError('Enter a valid aprs.fi ' + label + '.')


def _timestamp(stamp: float) -> str:
    return datetime.fromtimestamp(stamp, UTC).strftime('%Y%m%d%H%M%S')


def _message(sentences: tuple[str, ...], stamp: float, voyage: bool) -> dict[str, Any] | None:
    """Use only the exact received group, never a fused track or a cached fix."""
    if not 1 <= len(sentences) <= 9 or not all(line.startswith('!AIVDM,') for line in sentences):
        return None
    decoder = AISReceiver()
    report = None
    for sentence in sentences:
        if report is not None:
            return None
        decoded = decoder.ingest_sentence(sentence, 'local', stamp, history_only=True)
        if decoded is None:
            return None
        report, originals = decoded
    if not report or originals != sentences or report['own_vessel']:
        return None
    kind = report['message_type']
    row: dict[str, Any] = dict(mmsi=int(report['mmsi']), msgtype=kind, rxtime=_timestamp(stamp))
    if kind in (1, 2, 3, 18) and 'latitude' in report and 'longitude' in report:
        row.update(lat=report['latitude'], lon=report['longitude'])
        for key, field in (('speed_over_ground_knots', 'speed'), ('course_over_ground_deg', 'course'),
                           ('heading_deg', 'heading')):
            if key in report and not (field == 'speed' and report.get('speed_lower_bound')):
                row[field] = report[key]
        if report.get('navigation_status', 15) < 15:
            row['status'] = report['navigation_status']
    elif voyage and kind == 5:
        for key, field in (('name', 'shipname'), ('callsign', 'callsign'), ('ship_type', 'shiptype'),
                           ('destination', 'destination'), ('draught_metres', 'draught')):
            if key in report:
                row[field] = report[key]
        if 'imo' in report:
            row['imo'] = int(report['imo'])
        if not any(field in row for field in ('shipname', 'callsign', 'imo')):
            return None
    else:
        return None
    return row


def _post(config: dict[str, Any], rows: list[dict[str, Any]], now: float) -> int:
    payload = dict(protocol='jsonais', encodetime=_timestamp(now),
                   groups=[dict(path=[dict(name=config['station'])], msgs=rows)])
    boundary = 'OmniRadar' + secrets.token_hex(16)
    form = (f'--{boundary}\r\nContent-Disposition: form-data; name="jsonais"\r\nContent-Type: application/json\r\n\r\n'
            + json.dumps(payload, allow_nan=False, separators=(',', ':')) + f'\r\n--{boundary}--\r\n')
    headers = {'Content-Type': 'multipart/form-data; boundary=' + boundary, 'User-Agent': 'OmniRadar/' + __version__}
    connection = http.client.HTTPSConnection('aprs.fi', timeout=5)
    try:
        connection.set_debuglevel(0)
        connection.request('POST', '/jsonais/post/' + config['password'], body=form.encode('ascii'), headers=headers)
        response = connection.getresponse()
        try:
            return response.status
        finally:
            response.close()
    finally:
        connection.close()


class Uploader:
    """One bounded, non-replaying batch per interval, independent of the UDP sender."""

    def __init__(self, settings: dict[str, Any], clock: Callable[[], float], live: Callable[[], bool]) -> None:
        validate(settings)
        self._config = settings.copy()
        self._clock = clock
        self._live = live
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._pending: OrderedDict[tuple[int, bool], tuple[float, dict[str, Any]]] = OrderedDict()
        self._counts = dict(posted=0, failed=0, dropped=0, replaced=0)
        self._status = 'Waiting for live serial AIS.'
        self._thread = threading.Thread(target=self._run, name='aprs-ais', daemon=True)

    def start(self) -> None:
        if self._config['enabled'] and self._live():
            self._thread.start()

    @property
    def running(self) -> bool:
        return self._thread.is_alive()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._counts, pending=len(self._pending), running=self.running, status=self._status)

    def cancel(self) -> None:
        self._stop.set()
        with self._lock:
            self._counts['dropped'] += len(self._pending)
            self._pending.clear()
            self._status = 'Stopped.'

    def stop(self) -> None:
        self.cancel()
        if self.running:
            self._thread.join(6)
        if self.running:
            raise ConfigError('Waiting for the aprs.fi upload to finish. Try again shortly.')
        with self._lock:
            self._status = 'Stopped.'

    def submit(self, source: str, sentences: tuple[str, ...]) -> None:
        if self._stop.is_set() or source != self._config['source'] or not self.running or not self._live():
            return
        stamp = self._clock()
        row = _message(sentences, stamp, self._config['voyage'])
        if row is None:
            return
        key = (row['mmsi'], row['msgtype'] == 5)
        with self._lock:
            if self._stop.is_set():
                return
            if key in self._pending:
                self._counts['replaced'] += 1
                del self._pending[key]
            elif len(self._pending) >= MAX_REPORTS:
                self._pending.popitem(last=False)
                self._counts['dropped'] += 1
            self._pending[key] = (stamp, row)

    def _run(self) -> None:
        delay = self._config['interval_seconds']
        while not self._stop.wait(delay):
            delay = self.flush()

    def flush(self) -> int:
        now = self._clock()
        interval: int = self._config['interval_seconds']
        with self._lock:
            rows = [row for stamp, row in self._pending.values() if 0 <= now - stamp <= interval + 5]
            self._counts['dropped'] += len(self._pending) - len(rows)
            self._pending.clear()
        if not rows:
            return interval
        if self._stop.is_set() or not self._live():
            with self._lock:
                self._counts['dropped'] += len(rows)
            return interval
        try:
            code = _post(self._config, rows, now)
        except (OSError, http.client.HTTPException, ValueError):
            code = 0
        with self._lock:
            if 200 <= code < 300:
                self._counts['posted'] += len(rows)
                if not self._stop.is_set():
                    self._status = 'HTTP success. Check aprs.fi for station credit.'
                return interval
            self._counts['failed'] += len(rows)
            if self._stop.is_set():
                return interval
            if 300 <= code < 500 and code not in (408, 429):
                self._status = f'HTTP {code}. Upload paused. Check the AIS password and HTTPS access before restarting.'
                self._stop.set()
                self._counts['dropped'] += len(self._pending)
                self._pending.clear()
            else:
                self._status = 'Upload failed. Waiting before sending new reports.'
        return 3600 if code == 429 else 300
