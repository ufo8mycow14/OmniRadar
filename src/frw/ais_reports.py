"""Local AIS NMEA and AIS-catcher JSON decoding.

Vessel reports use a separate store and field names from aircraft observations.
The JSON adapter follows AIS-catcher's documented JSON_NMEA / JSON_FULL form
and decodes its original NMEA sentences.
"""
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Hashable
from copy import deepcopy
from dataclasses import dataclass, field
import math
import re
import time
from typing import Any

from .ais_messages import POSITION_TYPES, decode_message, turn_rate


_MAX_SENTENCE_LENGTH = 1024
_MAX_ASSEMBLIES = 256
_MAX_VESSELS = 20_000
_FRAGMENT_TTL = 30.0
_VESSEL_TTL = 6 * 60 * 60
_FIX_TTL = 600
_MAX_FIXES = 8
_FIX_FIELDS = frozenset((
    'latitude', 'longitude', 'position_accuracy', 'altitude_metres', 'course_over_ground_deg',
    'speed_over_ground_knots', 'heading_deg', 'rate_of_turn_deg_per_min', 'navigation_status',
    'navigation_status_name', 'speed_lower_bound', 'position_delayed',
))
_VOYAGE_FIELDS = frozenset(('destination', 'draught_metres', 'eta_utc'))
_IDENTITY_FIELDS = _VOYAGE_FIELDS.union(('name', 'callsign', 'imo', 'vendor', 'ship_type', 'mothership_mmsi',
                                        'to_bow', 'to_stern', 'to_port', 'to_starboard', 'aid_type'))
_DETAIL_FIELDS = ('fields', 'raw_nmea', 'xng_details')
_XNG_ALIASES = {
    'lat': 'latitude', 'lon': 'longitude', 'sog_kt': 'speed_over_ground_knots',
    'cog_deg': 'course_over_ground_deg', 'heading_deg': 'heading_deg',
    'nav_status': 'navigation_status_name', 'name': 'name', 'callsign': 'callsign',
    'ship_type': 'ship_type', 'destination': 'destination', 'imo': 'imo',
    'draught_m': 'draught_metres', 'to_bow': 'to_bow', 'to_stern': 'to_stern',
    'to_port': 'to_port', 'to_starboard': 'to_starboard', 'aid_type': 'aid_type',
}
_XNG_RANGES = {
    'latitude': (-90, 90), 'longitude': (-180, 180), 'speed_over_ground_knots': (0, 102.2),
    'course_over_ground_deg': (0, 359.9), 'draught_metres': (0, 25.5),
}
_AssemblyKey = tuple[str, Hashable | None, str, str, str, str, int, bool, tuple[str, int] | None]
_Report = dict[str, Any]
_SENTENCE = re.compile(
    r"^!(?P<talker>[A-Z0-9]{2})(?P<kind>VDM|VDO),"
    r"(?P<total>[1-9]),(?P<number>[1-9]),(?P<sequence>[0-9]?),"
    r"(?P<channel>[A-Z0-9]?),(?P<payload>[0-W`-w]{1,168}),"
    r"(?P<fill>[0-5])\*(?P<checksum>[0-9A-Fa-f]{2})$"
)


@dataclass
class _Assembly:
    created: float
    fragments: dict[int, tuple[str, str]]
    fill_bits: int


@dataclass(slots=True)
class _Vessel:
    latest: _Report = field(default_factory=dict)
    fixes: dict[str, _Report] = field(default_factory=dict)
    identity_stamps: dict[str, float] = field(default_factory=dict)

    def record_report(self, report: _Report) -> None:
        latest = self.latest
        now = report['received_at']
        if now >= latest.get('last_seen', now):
            latest.pop('xng_details', None)
            latest.update((key, value) for key, value in report.items()
                          if key not in _FIX_FIELDS and key not in _IDENTITY_FIELDS)
            latest['last_seen'] = now
        latest['first_seen'] = min(now, latest.get('first_seen', now))
        latest['reports'] = latest.get('reports', 0) + 1
        identity = _IDENTITY_FIELDS.intersection(report)
        if report['message_type'] == 5:
            identity = identity.union(_VOYAGE_FIELDS)
        for key in identity:
            if now < self.identity_stamps.get(key, now):
                continue
            self.identity_stamps[key] = now
            if key in report:
                latest[key] = report[key]
            else:
                latest.pop(key, None)
        if identity:
            latest['identity_received_at'] = max(now, latest.get('identity_received_at', now))

    def current_fix(self, now: float, active: set[str] | None = None) -> _Report:
        newest: _Report = {}
        for source, fix in self.fixes.items():
            if active is not None and source not in active:
                continue
            stamp = fix['position_received_at']
            if 0 <= now - stamp <= _FIX_TTL and stamp >= newest.get('position_received_at', -1):
                newest = fix
        return newest

    def record_position(self, report: _Report) -> None:
        source = report['source_id']
        previous = self.fixes.get(source)
        if previous and previous['position_received_at'] > report['received_at']:
            return
        self.fixes.pop(source, None)
        if 'latitude' not in report or 'longitude' not in report:
            return
        fix = {key: report[key] for key in _FIX_FIELDS if key in report}
        fix.update(position_received_at=report['received_at'], position_source=source,
                   position_channel=report['channel'], own_vessel=report['own_vessel'])
        self.fixes[source] = fix
        if len(self.fixes) > _MAX_FIXES:
            oldest = min(self.fixes, key=lambda key: self.fixes[key]['position_received_at'])
            self.fixes.pop(oldest)


def _xor_checksum(sentence: str) -> int:
    checksum = 0
    for character in sentence[1:sentence.rfind("*")]:
        checksum ^= ord(character)
    return checksum


def gps_fix(sentence: str) -> dict[str, float | str] | None:
    if not re.fullmatch(r'\$GP(?:GGA|RMC),[ -~]{1,240}\*[0-9a-fA-F]{2}', sentence):
        return None
    if _xor_checksum(sentence) != int(sentence[-2:], 16):
        return None
    fields = sentence[:-3].split(',')
    gga = fields[0] == '$GPGGA'
    if len(fields) < 7 or (fields[6] not in tuple('12345678') if gga else fields[2] != 'A'):
        return None
    start = 2 if gga else 3
    latitude, north, longitude, east = fields[start:start + 4]
    if (not re.fullmatch(r'[0-9]{4}(?:\.[0-9]+)?', latitude) or north not in ('N', 'S') or
            not re.fullmatch(r'[0-9]{5}(?:\.[0-9]+)?', longitude) or east not in ('E', 'W')):
        return None
    minutes_lat, minutes_lon = float(latitude[2:]), float(longitude[3:])
    lat, lon = int(latitude[:2]) + minutes_lat / 60, int(longitude[:3]) + minutes_lon / 60
    if minutes_lat >= 60 or minutes_lon >= 60 or lat > 90 or lon > 180:
        return None
    return {'kind': fields[0][1:], 'latitude': lat if north == 'N' else -lat,
            'longitude': lon if east == 'E' else -lon}


def _ais_bits(payload: str, fill_bits: int) -> str:
    values = []
    for character in payload:
        code = ord(character)
        if code < 48 or code > 119:
            raise ValueError("AIS payload contains a character outside the six-bit armouring.")
        value = code - 48
        if value > 40:
            value -= 8
        if value > 63:
            raise ValueError("AIS payload contains an invalid six-bit armoured character.")
        values.append(f"{value:06b}")
    bits = "".join(values)
    if fill_bits > len(bits):
        raise ValueError("AIS fill-bit count exceeds the payload.")
    return bits[:-fill_bits] if fill_bits else bits


def _unsigned(bits: str, start: int, width: int) -> int:
    end = start + width
    if start < 0 or end > len(bits):
        raise ValueError("AIS message is shorter than its declared message type.")
    return int(bits[start:end], 2)


def _signed(bits: str, start: int, width: int) -> int:
    value = _unsigned(bits, start, width)
    return value - (1 << width) if value & (1 << (width - 1)) else value


def _position(bits: str, report: _Report, *, lon_at: int, lat_at: int,
              sog_at: int | None, cog_at: int | None, heading_at: int | None,
              accuracy_at: int | None, coordinate_widths: tuple[int, int] = (28, 27), scale: int = 600_000,
              sog_width: int = 10, sog_divisor: int = 10, sog_unavailable: int = 1023,
              cog_width: int = 12, cog_divisor: int = 10, cog_unavailable: int = 3600,
              heading_width: int = 9) -> None:
    if accuracy_at is not None:
        report["position_accuracy"] = bool(_unsigned(bits, accuracy_at, 1))
    lon_width, lat_width = coordinate_widths
    lon = _signed(bits, lon_at, lon_width)
    lat = _signed(bits, lat_at, lat_width)
    if abs(lon) <= 180 * scale and abs(lat) <= 90 * scale:
        report["longitude"] = lon / scale
        report["latitude"] = lat / scale
    if sog_at is not None:
        speed = _unsigned(bits, sog_at, sog_width)
        if speed < sog_unavailable:
            report["speed_over_ground_knots"] = speed / sog_divisor
            if speed == sog_unavailable - 1:
                report['speed_lower_bound'] = True
    if cog_at is not None:
        course = _unsigned(bits, cog_at, cog_width)
        if course < cog_unavailable:
            report["course_over_ground_deg"] = course / cog_divisor
    if heading_at is not None:
        heading = _unsigned(bits, heading_at, heading_width)
        if heading < 360:
            report["heading_deg"] = heading


def _decode_payload(bits: str, originals: tuple[str, ...], received_at: float, source_id: str) -> _Report:
    report = decode_message(bits, originals, received_at, source_id)
    kind, fields = report['message_type'], report['fields']
    if kind in (1, 2, 3):
        turn = turn_rate(_signed(bits, 42, 8))
        if turn is not None:
            report['rate_of_turn_deg_per_min'] = turn
        _position(bits, report, lon_at=61, lat_at=89, sog_at=50, cog_at=116, heading_at=128, accuracy_at=60)
    elif kind in (18, 19):
        _position(bits, report, lon_at=57, lat_at=85, sog_at=46, cog_at=112, heading_at=124, accuracy_at=56)
    elif kind == 27:
        _position(bits, report, lon_at=44, lat_at=62, sog_at=79, cog_at=85, heading_at=None, accuracy_at=38,
                  coordinate_widths=(18, 17), scale=600, sog_width=6, sog_divisor=1, sog_unavailable=63,
                  cog_width=9, cog_divisor=1, cog_unavailable=360)
        report['position_delayed'] = bits[94] == '1'
    if kind in (1, 2, 3, 27):
        report['navigation_status'] = fields['status']
    if kind in (5, 19, 24):
        for source, target in (('shipname', 'name'), ('callsign', 'callsign'), ('ship_type', 'ship_type'),
                               ('destination', 'destination'), ('draught', 'draught_metres'), ('vendorid', 'vendor')):
            if fields.get(source):
                report[target] = fields[source]
        if fields.get('imo'):
            report['imo'] = str(fields['imo'])
    return report


def _add_decoder_details(report: _Report, details: dict[str, Any]) -> None:
    safe: _Report = {}
    for key, value in details.items():
        if len(safe) >= 64:
            break
        if not isinstance(key, str) or len(key) > 128:
            continue
        if isinstance(value, str) and len(value) <= 256:
            safe[key] = value
        elif isinstance(value, int) and -(1 << 63) <= value < (1 << 64):
            safe[key] = value
        elif isinstance(value, float) and math.isfinite(value):
            safe[key] = value
    if safe:
        report['xng_details'] = safe
    has_position = report['message_type'] in POSITION_TYPES and 'latitude' in report and 'longitude' in report
    overrides: _Report = {}
    for key, target in _XNG_ALIASES.items():
        if target in _FIX_FIELDS and not has_position:
            continue
        value = safe.get(key)
        if target in _XNG_RANGES:
            minimum, maximum = _XNG_RANGES[target]
            if isinstance(value, (int, float)) and not isinstance(value, bool) and minimum <= value <= maximum:
                overrides[target] = float(value)
        elif target == 'heading_deg':
            if type(value) is int and 0 <= value < 360:
                overrides[target] = value
        elif target == 'imo':
            if isinstance(value, (int, str)) and re.fullmatch('[0-9]{1,10}', str(value)) and int(value) > 0:
                overrides[target] = str(value)
        elif isinstance(value, str) and value:
            overrides[target] = value
        elif type(value) is int and 0 <= value <= 999_999:
            overrides[target] = value
    if 'latitude' not in overrides or 'longitude' not in overrides:
        overrides.pop('latitude', None)
        overrides.pop('longitude', None)
    if 'speed_over_ground_knots' in overrides and overrides['speed_over_ground_knots'] != report.get('speed_over_ground_knots'):
        report.pop('speed_lower_bound', None)
    report.update(overrides)


class AISReceiver:
    """Decode AIS NMEA and documented AIS-catcher JSON into a vessel store."""

    def __init__(self, *, fragment_ttl: float = _FRAGMENT_TTL,
                 vessel_ttl: float = _VESSEL_TTL, max_assemblies: int = _MAX_ASSEMBLIES,
                 max_vessels: int = _MAX_VESSELS) -> None:
        self.fragment_ttl = fragment_ttl
        self.vessel_ttl = vessel_ttl
        self.max_assemblies = max_assemblies
        self.max_vessels = max_vessels
        self._assemblies: OrderedDict[_AssemblyKey, _Assembly] = OrderedDict()
        self._vessels: OrderedDict[str, _Vessel] = OrderedDict()
        self._next_sweep = 0.0

    def reset_source(self, source_id: str) -> None:
        for key in list(self._assemblies):
            if key[0] == source_id:
                self._assemblies.pop(key)
        for vessel in self._vessels.values():
            vessel.fixes.pop(source_id, None)

    def feed_nmea(self, sentence: str, source_id: str = "default",
                  received_at: float | None = None) -> list[_Report]:
        """Accept one checksum-valid !AIVDM/!AIVDO line and return decoded vessels."""
        result = self.ingest_sentence(sentence, source_id, received_at)
        return [result[0]] if result and result[0] is not None else []

    def ingest_sentence(self, sentence: str, source_id: str, received_at: float | None, *,
                        stream: Hashable | None = None, expected: tuple[str, int] | None = None,
                        details: object = None, history_only: bool = False
                        ) -> tuple[_Report | None, tuple[str, ...]] | None:
        """Return (vessel, original sentences), (None, ()) while pending, or None if invalid."""
        if not isinstance(sentence, str) or len(sentence) > _MAX_SENTENCE_LENGTH:
            return None
        sentence = sentence.rstrip('\r\n')
        match = _SENTENCE.fullmatch(sentence)
        if not match or _xor_checksum(sentence) != int(match["checksum"], 16):
            return None
        total, number = int(match["total"]), int(match["number"])
        if number > total:
            return None
        payload, fill = match["payload"], int(match["fill"])
        if number != total and fill != 0:
            return None
        now = time.time() if received_at is None else received_at
        if isinstance(now, bool) or not isinstance(now, (int, float)) or not 0 <= now < 253402300799:
            return None
        self._purge(now)
        source_id = str(source_id)[:80]
        originals: tuple[str, ...] = (sentence,)
        if total > 1:
            key = (source_id, stream, match["talker"], match["kind"], match["channel"],
                   match["sequence"], total, history_only, expected)
            if number == 1 and key not in self._assemblies:
                self._assemblies[key] = _Assembly(now, {}, 0)
            assembly = self._assemblies.get(key)
            if assembly is None:
                return None
            if number in assembly.fragments and assembly.fragments[number][1] != sentence:
                self._assemblies.pop(key, None)
                return None
            assembly.fragments[number] = (payload, sentence)
            if number == total:
                assembly.fill_bits = fill
            self._assemblies.move_to_end(key)
            while len(self._assemblies) > self.max_assemblies:
                self._assemblies.popitem(last=False)
            if len(assembly.fragments) != total:
                return None, ()
            self._assemblies.pop(key, None)
            parts = [assembly.fragments[i] for i in range(1, total + 1)]
            payload = "".join(part[0] for part in parts)
            originals = tuple(part[1] for part in parts)
            fill = assembly.fill_bits
        try:
            bits = _ais_bits(payload, fill)
            report = _decode_payload(bits, originals, now, source_id)
        except (ValueError, OverflowError, OSError):
            return None
        if expected is not None and expected != (report['mmsi'], report['message_type']):
            return None
        if isinstance(details, dict):
            _add_decoder_details(report, details)
        if history_only:
            report['history_only'] = True
            return report, originals
        if report['message_type'] not in (*POSITION_TYPES, 5, 24):
            return report, originals
        return self._merge(report, now), originals

    def feed_json(self, payload: object, source_id: str = "default", received_at: float | None = None,
                  *, stream: Hashable | None = None, history_only: bool = False) -> list[_Report]:
        """Decode AIS-catcher and xng JSON using their original NMEA.

        AIS-catcher JSON has class ``AIS``, device ``AIS-catcher``, and an
        ``nmea`` array. xng's ``--json`` output is its canonical message
        envelope: ``mode=ais``, ``body.type=ais`` with ``nmea``, ``msg_type``,
        ``mmsi`` and optional decoded ``details``. NMEA is checksum-validated
        in either case; xng details enrich only the matching decoded report.
        """
        if not isinstance(payload, dict):
            return []
        xng_body = None
        if payload.get("mode") == "ais":
            body = payload.get("body")
            if not isinstance(body, dict) or body.get("type") != "ais":
                return []
            xng_body = body
            sentences = body.get("nmea")
        elif payload.get("class") == "AIS" and payload.get("device") == "AIS-catcher":
            sentences = payload.get("nmea")
        else:
            return []
        if isinstance(sentences, str):
            sentences = [sentences]
        if not isinstance(sentences, list) or not 1 <= len(sentences) <= 9:
            return []
        stamp = received_at if received_at is not None else payload.get("rxuxtime")
        if stamp is None:
            stamp = time.time()
        if type(stamp) not in (int, float) or not 0 <= stamp < 253402300799:
            return []
        expected = None
        if xng_body is not None:
            mmsi = xng_body.get('mmsi')
            kind = xng_body.get('msg_type')
            if type(mmsi) is not int or not 1 <= mmsi <= 999_999_999 or type(kind) is not int or not 1 <= kind <= 27:
                return []
            expected = (f'{mmsi:09d}', kind)
        if not all(isinstance(sentence, str) for sentence in sentences):
            return []
        details = xng_body.get('details') if xng_body else None
        results = []
        for sentence in sentences:
            result = self.ingest_sentence(sentence, source_id, float(stamp), stream=stream, expected=expected,
                                          details=details, history_only=history_only)
            if result and result[0] is not None:
                results.append(result[0])
        return results

    def snapshot(self, now: float | None = None) -> list[_Report]:
        self._next_sweep = 0
        stamp = time.time() if now is None else now
        self._purge(stamp)
        return [deepcopy({**vessel.latest, **vessel.current_fix(stamp)}) for vessel in self._vessels.values()]

    def tracks(self, now: float, limit: int = _MAX_VESSELS, *, selected: str = '',
               active: set[str] | None = None) -> list[_Report]:
        self._purge(now)
        tracks = []
        for vessel in reversed(self._vessels.values()):
            row = vessel.latest
            if not 0 <= now - row['last_seen'] <= self.vessel_ttl:
                continue
            track = {key: value for key, value in row.items() if key not in _DETAIL_FIELDS}
            if selected == row['mmsi']:
                track['latest_report'] = {key: deepcopy(row[key]) for key in _DETAIL_FIELDS if key in row}
            fix = vessel.current_fix(now, active)
            track.update(fix)
            track['position_current'] = bool(fix)
            tracks.append(track)
            if len(tracks) >= limit:
                break
        return tracks

    def _merge(self, report: _Report, now: float) -> _Report:
        mmsi = report["mmsi"]
        vessel = self._vessels.get(mmsi)
        if vessel is None:
            vessel = _Vessel()
            self._vessels[mmsi] = vessel
        vessel.record_report(report)
        event = {**vessel.latest, **report} if now == vessel.latest['last_seen'] else report.copy()
        if report['message_type'] in POSITION_TYPES:
            vessel.record_position(report)
            if 'latitude' in report and 'longitude' in report:
                event.update(position_received_at=now, position_source=report['source_id'])
        else:
            fix = vessel.fixes.get(report['source_id'])
            if fix and fix['own_vessel'] == report['own_vessel'] and 0 <= now - fix['position_received_at'] <= _FIX_TTL:
                event.update(fix)
        self._vessels.move_to_end(mmsi)
        while len(self._vessels) > self.max_vessels:
            self._vessels.popitem(last=False)
        return deepcopy(event)

    def _purge(self, now: float) -> None:
        for key, assembly in list(self._assemblies.items()):
            if not 0 <= now - assembly.created <= self.fragment_ttl:
                self._assemblies.pop(key, None)
        if now >= self._next_sweep:
            for identity in [key for key, vessel in self._vessels.items() if now - vessel.latest['last_seen'] > self.vessel_ttl]:
                self._vessels.pop(identity)
            self._next_sweep = now + min(30.0, self.vessel_ttl)
        while self._vessels:
            oldest = next(iter(self._vessels.values()))
            if now - oldest.latest['last_seen'] <= self.vessel_ttl:
                break
            self._vessels.popitem(last=False)
