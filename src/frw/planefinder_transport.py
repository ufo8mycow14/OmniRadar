"""Write-only HTTPS transport for current local Plane Finder observations.

This deliberately identifies OmniRadar as the sender. It does not implement
Plane Finder's streaming protocol, registration flow, API reads, redirects or
client-control messages.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from itertools import islice
import gzip
import json
import math
import platform
import re
import ssl
import sys
import time
from urllib.error import HTTPError
from urllib.request import OpenerDirector, Request

from . import __version__
from .api_data_providers import Headers
from .planefinder_registration import check_existing_code, registration_opener


ENDPOINT = 'https://pfclient-upload.planefinder.net/ng-client/share.php'
TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 1_048_576
MAX_REQUEST_BYTES = 512_000
MAX_ROWS = 100
MAX_OBSERVATION_AGE = 30
MAX_RETRY_AFTER_SECONDS = float(sys.maxsize)
_ICAO = re.compile(r'^[0-9A-F]{6}$')
_DATA_FORMAT = {'beast-tcp': 1, 'beast-serial': 1, 'avr-tcp': 4}

# Conservative, direct field mappings only. In particular, ground track is not
# relabelled as heading and derived values are not manufactured.
_FIELDS = (
    ('callsign', 'callsign', 'text'),
    ('latitude', 'lat', 'latitude'),
    ('longitude', 'lon', 'longitude'),
    ('altitude_baro', 'altitude', 'altitude'),
    ('groundspeed', 'speed', 'speed'),
    ('heading', 'heading', 'heading'),
    ('baro_vertical_rate', 'vert_rate', 'vertical_rate'),
    ('squawk', 'squawk', 'text'),
    ('category', 'category', 'text'),
    ('on_ground', 'is_on_ground', 'boolean'),
    ('altitude_gnss', 'geometric_altitude', 'altitude'),
    ('nac_p', 'nac_p', 'integer'),
    ('nac_v', 'nac_v', 'integer'),
    ('sil', 'sil', 'integer'),
    ('sda', 'sda', 'integer'),
    ('gva', 'gva', 'integer'),
)


@dataclass(frozen=True)
class UploadResult:
    status_code: int
    accepted: bool
    sent_count: int
    metadata: list[dict[str, str]] | None = None
    retry_after: float | None = None


class PlaneFinderTransportError(RuntimeError):
    """An HTTP or response error, without including private response contents."""

    def __init__(self, message: str, *, status_code: int | None = None,
                 retry_after: float | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


def _default_opener() -> OpenerDirector:
    return registration_opener(context=ssl.create_default_context())


def _finite_number(value: object, *, low: float | None = None, high: float | None = None) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not -sys.float_info.max <= value <= sys.float_info.max:
        return None
    if low is not None and value < low or high is not None and value > high:
        return None
    return value


def _wire_value(value: object, kind: str) -> str | float | bool | None:
    if kind == 'boolean':
        return value if type(value) is bool else None
    if kind == 'text':
        if not isinstance(value, str):
            return None
        clean = ''.join(ch for ch in value.strip() if ch.isprintable())[:64]
        return clean or None
    ranges = {
        'latitude': (-90, 90),
        'longitude': (-180, 180),
        'altitude': (-2000, 100000),
        'speed': (0, 2000),
        'heading': (0, 360),
        'vertical_rate': (-20000, 20000),
    }
    low, high = ranges.get(kind, (None, None))
    number = _finite_number(value, low=low, high=high)
    if number is None:
        return None
    if kind == 'integer':
        if int(number) != number or not 0 <= number <= 255:
            return None
        return int(number)
    return number


def _row_fields(observation: Mapping[str, object], now: float) -> dict[str, str | float | bool]:
    ages = observation.get('field_ages')
    timestamp = _finite_number(observation.get('timestamp'))
    if not isinstance(ages, dict) or timestamp is None:
        return {}
    elapsed = max(0.0, now - timestamp)
    result: dict[str, str | float | bool] = {}
    for source, target, kind in _FIELDS:
        if source not in observation or source not in ages:
            continue
        age = _finite_number(ages[source], low=0)
        if age is None or age + elapsed > MAX_OBSERVATION_AGE:
            continue
        value = _wire_value(observation[source], kind)
        if value is not None:
            result[target] = value
    if ('lat' in result) != ('lon' in result):
        result.pop('lat', None)
        result.pop('lon', None)
    if 'speed' in result:
        result['speed_type'] = 1  # PFC.SpeedType.GROUND_SPEED
    if 'vert_rate' in result:
        result['vert_rate_geometric'] = False
    if result:
        result['last_seen_time'] = int(timestamp)
        if 'lat' in result and 'lon' in result:
            position_age = max(float(ages['latitude']), float(ages['longitude']))
            result['pos_update_time'] = int(timestamp - position_age)
    return result


def _metadata_records(value: object, allowed_icao: set[str]) -> list[dict[str, str]] | None:
    """Decode only the response fields the native client maps to aircraft."""
    if not isinstance(value, dict):
        return None
    records = []
    for icao, values in islice(value.items(), MAX_ROWS):
        if not isinstance(icao, str):
            continue
        icao = icao.upper()
        if not _ICAO.fullmatch(icao) or icao not in allowed_icao or not isinstance(values, list):
            continue
        fields = ['', '', '', '']
        valid = True
        for index, item in enumerate(values[:4]):
            if item is None:
                continue
            if not isinstance(item, str):
                valid = False
                break
            clean = ''.join(ch for ch in item.strip() if ch.isprintable())[:128]
            fields[index] = clean
        if not valid or not any(fields):
            continue
        records.append({
            'icao': icao,
            'reg': fields[0],
            'flight_number': fields[1],
            'route': fields[2],
            'type': fields[3],
        })
    return records


def _retry_after(headers: Headers | None, now: float | None = None) -> float | None:
    if headers is None:
        return None
    raw = headers.get('Retry-After')
    if not isinstance(raw, str):
        return None
    raw = raw.strip()
    if raw.isascii() and raw.isdigit():
        digits = raw.lstrip('0') or '0'
        if len(digits) > 19:
            return MAX_RETRY_AFTER_SECONDS
        seconds = float(int(digits))
    else:
        try:
            when = parsedate_to_datetime(raw)
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            seconds = when.timestamp() - (time.time() if now is None else now)
        except (TypeError, ValueError, OverflowError, OSError):
            return None
    if not math.isfinite(seconds) or seconds < 0:
        return None
    return min(seconds, MAX_RETRY_AFTER_SECONDS)


class PlaneFinderTransport:
    """Send bounded batches of current local observations over verified HTTPS."""

    def __init__(self, share_code: str, *, opener: OpenerDirector | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        if not isinstance(share_code, str) or not share_code.strip():
            raise ValueError('A receiver share code is required.')
        self._share_code = share_code.strip()
        self._opener = opener or _default_opener()
        self._clock = clock
        self._started_at = int(clock())

    def confirm_station(self, location: tuple[float, float]) -> bool:
        return check_existing_code(self._share_code, *location, opener=self._opener)

    def submit_observations(self, observations: list[dict[str, object]], *,
                            receiver_location: tuple[float, float], receiver_format: str) -> UploadResult:
        if not isinstance(observations, list):
            raise ValueError('Observations must be a list.')
        if (not isinstance(receiver_location, (tuple, list)) or len(receiver_location) < 2):
            raise ValueError('A valid receiver location is required.')
        lat = _finite_number(receiver_location[0], low=-90, high=90)
        lon = _finite_number(receiver_location[1], low=-180, high=180)
        if lat is None or lon is None:
            raise ValueError('A valid receiver location is required.')
        if not isinstance(receiver_format, str) or not receiver_format or len(receiver_format) > 32:
            raise ValueError('A valid receiver format is required.')

        now = self._clock()
        aircraft = {}
        for observation in observations[:MAX_ROWS]:
            if not isinstance(observation, dict):
                continue
            address = observation.get('icao')
            if not isinstance(address, str):
                continue
            address = address.strip().upper()
            if not _ICAO.fullmatch(address):
                continue
            timestamp = _finite_number(observation.get('timestamp'))
            if timestamp is None or not now - MAX_OBSERVATION_AGE <= timestamp <= now + 5:
                continue
            row = _row_fields(observation, now)
            if row:
                aircraft[address] = row
        if not aircraft:
            return UploadResult(status_code=0, accepted=True, sent_count=0, metadata=[])

        metadata = {
            'sharecode': self._share_code,
            'client_version': f'OmniRadar Windows {__version__}',
            'client_architecture': platform.machine().lower()[:32] or 'unknown',
            'start_time': self._started_at,
            'lat': lat,
            'lon': lon,
            'utc_ts': int(now),
        }
        data_format = _DATA_FORMAT.get(receiver_format)
        if data_format is not None:
            metadata['data_format'] = data_format
        body = json.dumps(
            {'aircraft_list': aircraft, 'metadata': metadata},
            ensure_ascii=False, separators=(',', ':'), allow_nan=False,
        ).encode('utf-8')
        if len(body) > MAX_REQUEST_BYTES:
            raise ValueError('Plane Finder upload batch exceeds the size limit.')
        wire_body = gzip.compress(body, mtime=0)
        request = Request(
            ENDPOINT, data=wire_body, method='POST',
            headers={
                'Accept': 'application/json',
                'Content-Type': 'text/json',
                'Content-Encoding': 'gzip',
                'User-Agent': f'OmniRadar-Windows/{__version__} (independent ADS-B data sharer)',
            },
        )
        try:
            with self._opener.open(request, timeout=TIMEOUT_SECONDS) as response:
                status = response.getcode()
                headers = response.headers
                payload = response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as error:
            status = error.code
            headers = error.headers
            error.close()
            payload = b''
        except HTTPException:
            raise PlaneFinderTransportError('Plane Finder upload response was interrupted.') from None
        if 300 <= status < 500:
            return UploadResult(status, False, 0, retry_after=_retry_after(headers, now))
        if not 200 <= status < 300:
            raise PlaneFinderTransportError(
                'Plane Finder upload returned an unsuccessful HTTP status.',
                status_code=status, retry_after=_retry_after(headers, now),
            )
        if len(payload) > MAX_RESPONSE_BYTES:
            raise PlaneFinderTransportError('Plane Finder upload response exceeded the size limit.', status_code=status)
        length = headers.get('Content-Length') if headers else None
        if length is not None and length.strip() != str(len(payload)):
            raise PlaneFinderTransportError('Plane Finder upload response was incomplete.')
        try:
            decoded = json.loads(payload.decode('utf-8'))
        except (UnicodeError, ValueError, RecursionError):
            raise PlaneFinderTransportError('Plane Finder upload returned an invalid response.', status_code=status) from None
        if not isinstance(decoded, dict) or decoded.get('success') is not True:
            return UploadResult(status, False, 0, retry_after=_retry_after(headers, now))
        payload_object = decoded.get('payload')
        received = payload_object.get('aircraft_metadata') if isinstance(payload_object, dict) else None
        return UploadResult(
            status_code=status,
            accepted=True,
            sent_count=len(aircraft),
            metadata=_metadata_records(received, set(aircraft)) or [],
        )
