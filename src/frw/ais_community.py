"""Display-only AIS-catcher contributor queries with one bounded page per reserved slot."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
import json
import re
from typing import Any, TypeGuard
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, build_opener

from .ais_messages import BEACONS
from .api_data_providers import _NoRedirectHandler
from .config import ConfigError
from .fr24_api import validate_api_settings


NAME = 'AIS-catcher'
ENDPOINT = 'https://api.aiscatcher.org/v1/vessels'
MIN_INTERVAL = 120
PAGE_SIZE = 100
MAX_BYTES = 1024 * 1024
DEFAULTS: dict[str, Any] = dict(api_key='', approved=False, bounds='', mmsi='', max_age_minutes=10,
                                interval_seconds=300, automatic=False, voyage=True)


def validate(settings: dict[str, Any]) -> None:
    if not isinstance(settings, dict) or set(settings) != set(DEFAULTS):
        raise ConfigError('Unknown AIS-catcher setting.')
    if any(type(settings[key]) is not bool for key in ('automatic', 'approved', 'voyage')):
        raise ConfigError('Choose valid AIS-catcher options.')
    key = settings['api_key']
    if not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9._~+/-]{0,1024}={0,2}', key) or key.startswith('='):
        raise ConfigError('Enter the AIS-catcher API key, not the station sharing code.')
    if key and not settings['approved']:
        raise ConfigError('Confirm your approved no-cost contributor access before saving the key.')
    interval = settings['interval_seconds']
    if type(interval) is not int or not MIN_INTERVAL <= interval <= 86400:
        raise ConfigError('Choose an AIS-catcher interval from 120 to 86,400 seconds.')
    age = settings['max_age_minutes']
    if type(age) is not int or not 1 <= age <= 10:
        raise ConfigError('Choose an AIS-catcher maximum age from 1 to 10 minutes.')
    identities = settings['mmsi']
    if (not isinstance(identities, str) or not re.fullmatch(r'(?:[0-9]{9}(?:,[0-9]{9}){0,99})?', identities)
            or '000000000' in identities.split(',')):
        raise ConfigError('Use up to 100 comma-separated nine-digit AIS-catcher MMSIs.')
    bounds = validate_api_settings({'bounds': settings['bounds']})['bounds']
    if bounds:
        north, south, west, east = map(float, bounds.split(','))
        if not (0 < north - south <= 4 and 0 < east - west <= 4):
            raise ConfigError('Zoom in: AIS-catcher accepts up to four degrees on each side.')
        if identities:
            raise ConfigError('For AIS-catcher choose either an area or MMSIs, not both.')
    settings['bounds'] = bounds
    if settings['automatic'] and not (key and (bounds or identities)):
        raise ConfigError('Automatic AIS-catcher requests need an approved key and one saved filter.')


@dataclass(frozen=True)
class Page:
    rows: list[dict[str, Any]]
    cursor: str
    another_page: bool
    replace: bool
    expire: int
    exhausted: bool


def _cursor(link: object) -> str:
    if not isinstance(link, str) or not link.startswith(ENDPOINT + '?') or len(link) > 4096:
        raise ValueError('Invalid community continuation.')
    parsed = urlsplit(link)
    query = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=20)
    values = query.get('cursor', [])
    if parsed.fragment or len(values) != 1 or not re.fullmatch(r'[a-zA-Z0-9._~-]{1,512}', values[0]):
        raise ValueError('Invalid community cursor.')
    return values[0]


def _between(value: object, minimum: float, maximum: float) -> TypeGuard[float | int]:
    return isinstance(value, (float, int)) and not isinstance(value, bool) and minimum <= value <= maximum


def _track(entry: Any, now: float, settings: dict[str, Any], expire: int) -> dict[str, Any] | None:
    if not isinstance(entry, dict):
        return None
    identity = str(entry.get('mmsi', ''))
    if not re.fullmatch(r'[0-9]{1,9}', identity) or not int(identity):
        return None
    identity = identity.zfill(9)
    latitude, longitude = entry.get('lat'), entry.get('lon')
    if not _between(latitude, -90, 90) or not _between(longitude, -180, 180):
        return None
    if settings['mmsi'] and identity not in settings['mmsi'].split(','):
        return None
    if settings['bounds']:
        north, south, west, east = map(float, settings['bounds'].split(','))
        if not (south <= latitude <= north and west <= longitude <= east):
            return None
    stamp = entry.get('last_seen')
    if not isinstance(stamp, str) or not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)', stamp):
        return None
    try:
        observed = datetime.fromisoformat(stamp.replace('Z', '+00:00')).timestamp()
    except (ValueError, OSError, OverflowError):
        return None
    if not _between(entry.get('age_s'), 0, expire) or not -5 <= now - observed <= expire:
        return None
    row: dict[str, Any] = dict(mmsi=identity, data_source=NAME, latitude=latitude, longitude=longitude,
                              last_seen=observed, position_received_at=observed, position_current=True,
                              position_time_estimated=True)
    if identity[:3] in BEACONS:
        row['emergency'] = BEACONS[identity[:3]]
    for key, field, ceiling in (('speed_kn', 'speed_over_ground_knots', 102.3),
                                ('course_deg', 'course_over_ground_deg', 360), ('heading_deg', 'heading_deg', 360)):
        value = entry.get(key)
        if _between(value, 0, ceiling) and value < ceiling:
            row[field] = value
    status = entry.get('nav_status')
    if isinstance(status, str) and re.fullmatch(r'[a-z_]{1,48}', status):
        row['navigation_status_name'] = status.replace('_', ' ').capitalize()
    if settings['voyage']:
        for key, field in (('name','name'), ('callsign','callsign'), ('destination','destination'),
                           ('class','vessel_class'), ('transponder_type','transponder_type'),
                           ('country','country'), ('bound_for','bound_for')):
            text = entry.get(key)
            if isinstance(text, str) and text.isprintable() and text.strip(' @'):
                row[field] = text.strip(' @')[:80]
        for key, limit in (('length_m', 1022), ('beam_m', 126)):
            if _between(entry.get(key), 0.01, limit):
                row[key] = entry[key]
        kind = entry.get('ship_type')
        if type(kind) is int and (1 <= kind <= 99 or 1000 <= kind <= 9999):
            row['ship_type'] = kind
    return row


def fetch(settings: dict[str, Any], clock: Callable[[], float], cursor: str, paging: bool) -> Page:
    params = {'limit': str(PAGE_SIZE)}
    if settings['bounds']:
        north, south, west, east = settings['bounds'].split(',')
        params['bbox'] = ','.join((west, south, east, north))
    else:
        params['mmsi'] = settings['mmsi']
    if cursor:
        params['cursor'] = cursor
    request = Request(ENDPOINT + '?' + urlencode(params), headers={
        'Accept': 'application/json', 'Authorization': 'Bearer ' + settings['api_key']})
    with build_opener(_NoRedirectHandler()).open(request, timeout=12) as response:
        body = response.read(MAX_BYTES + 1)
        exhausted = response.headers.get('X-RateLimit-Remaining') == '0'
    if len(body) > MAX_BYTES:
        raise ValueError('Oversized community response.')
    document = json.loads(body)
    if not isinstance(document, dict):
        raise ValueError('Invalid community response.')
    data, meta = document.get('data'), document.get('meta')
    if (not isinstance(data, list) or len(data) > PAGE_SIZE or not isinstance(meta, dict)
            or type(meta.get('full')) is not bool or type(meta.get('expire_s')) is not int
            or meta['expire_s'] <= 0 or type(meta.get('count')) is not int or meta['count'] != len(data)):
        raise ValueError('Invalid community listing.')
    poll = _cursor(meta['poll']) if meta.get('poll') is not None else ''
    more = meta.get('next') is not None
    complete = meta.get('complete', not more)
    if type(complete) is not bool or complete == more:
        raise ValueError('Incomplete community continuation.')
    following = _cursor(meta['next']) if more else poll
    expire = min(meta['expire_s'], settings['max_age_minutes'] * 60)
    now = clock()
    rows = [row for entry in data if (row := _track(entry, now, settings, expire)) is not None]
    return Page(rows, following, more, meta['full'] and not paging, expire, exhausted)
