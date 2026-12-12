"""Observed airport flight paths matched to bundled OurAirports runway geometry.

Pure Python (no Qt, no network). Reconstructs locally recorded aircraft tracks
from SQLite ``samples`` and groups them by arrival/departure/overflight flow,
runway end, and headwind quadrant. Observations reflect local receiver coverage
only and are never official ATC procedures or filed routes.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import closing
from functools import lru_cache
import json
import math
from pathlib import Path
import sqlite3
import time
from typing import NotRequired, TypeGuard, TypedDict

from .aircraft import distance_nm

WIND_DIRECTIONS = (
    ('ALL', 'All winds', None),
    ('N', 'N · 000°', 0.0),
    ('NE', 'NE · 045°', 45.0),
    ('E', 'E · 090°', 90.0),
    ('SE', 'SE · 135°', 135.0),
    ('S', 'S · 180°', 180.0),
    ('SW', 'SW · 225°', 225.0),
    ('W', 'W · 270°', 270.0),
    ('NW', 'NW · 315°', 315.0),
)
WIND_DEGREES = {code: deg for code, _label, deg in WIND_DIRECTIONS if deg is not None}


class AirportEntry(TypedDict):
    code: str
    name: str
    latitude: float
    longitude: float
    city: NotRequired[str]
    country: NotRequired[str]
    iata: NotRequired[str]


class RunwayRecord(TypedDict):
    le: str
    he: NotRequired[str]
    lh: float
    hh: float
    ft: NotRequired[int]
    c: NotRequired[list[float]]


class RunwayPair(TypedDict):
    pair: str
    le: str
    he: str
    lh: float
    hh: float
    ft: int | None
    coords: NotRequired[list[float]]


class RunwayEnd(TypedDict):
    ident: str
    pair: str
    heading: float
    ft: int | None
    lat: NotRequired[float]
    lon: NotRequired[float]
    other_lat: NotRequired[float]
    other_lon: NotRequired[float]


class _Point(TypedDict):
    t: float
    icao: str
    callsign: str
    lat: float
    lon: float
    dist: float
    alt: float | None
    track: float | None
    vr: float | None
    on_ground: int | None


class _Track(TypedDict):
    icao: str
    callsign: str
    kind: str
    runway: str
    flow_heading: float | None
    last_t: float
    min_alt: int | None
    points: list[list[float]]


def _finite(value: object) -> TypeGuard[float]:
    if not isinstance(value, (float, int)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _position(lat: object, lon: object) -> bool:
    return _finite(lat) and -90 <= lat <= 90 and _finite(lon) and -180 <= lon <= 180


def _longitude_delta(longitude: float, origin: float) -> float:
    delta = longitude - origin
    return delta if -180 <= delta <= 180 else (delta + 180) % 360 - 180


def angle_diff(a: float, b: float) -> float:
    """Smallest unsigned angular difference in degrees [0, 180]."""
    return abs((a - b + 180.0) % 360.0 - 180.0)


def _bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    a, b = math.radians(lat1), math.radians(lat2)
    dlon = math.radians(lon2 - lon1)
    x = math.sin(dlon) * math.cos(b)
    y = math.cos(a) * math.sin(b) - math.sin(a) * math.cos(b) * math.cos(dlon)
    return math.degrees(math.atan2(x, y)) % 360.0


def _valid_runway(entry: object) -> TypeGuard[RunwayRecord]:
    if not isinstance(entry, dict) or not isinstance(entry.get('le'), str) or not entry['le']:
        return False
    if not isinstance(entry.get('he', ''), str):
        return False
    if not all(_finite(entry.get(key)) and 0 <= entry[key] <= 360 for key in ('lh', 'hh')):
        return False
    if 'ft' in entry and (type(entry['ft']) is not int or entry['ft'] <= 0):
        return False
    if 'c' not in entry:
        return True
    coords = entry['c']
    return (isinstance(coords, list) and len(coords) == 4 and _position(coords[0], coords[1])
            and _position(coords[2], coords[3]))


@lru_cache(maxsize=1)
def _runways(path: Path, modified_ns: int, size: int) -> dict[str, list[RunwayRecord]]:
    data: object = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        return {}
    result = {}
    for code, rows in data.items():
        if isinstance(rows, list):
            valid = [row for row in rows if _valid_runway(row)]
            if valid:
                result[code] = valid
    return result


def load_runways() -> dict[str, list[RunwayRecord]]:
    """Load the bundled OurAirports runway geometry catalog (mtime-cached)."""
    path = Path(__file__).parent / 'data' / 'runways.json'
    try:
        stat = path.stat()
        return _runways(path, stat.st_mtime_ns, stat.st_size)
    except (OSError, ValueError, RecursionError):
        return {}


def _valid_airport(entry: object) -> TypeGuard[AirportEntry]:
    return (isinstance(entry, dict) and isinstance(entry.get('code'), str) and bool(entry['code'])
            and isinstance(entry.get('name'), str) and bool(entry['name'])
            and all(isinstance(entry.get(key, ''), str) for key in ('city', 'country', 'iata'))
            and _position(entry.get('latitude'), entry.get('longitude')))


@lru_cache(maxsize=1)
def _airports(path: Path, modified_ns: int, size: int) -> list[AirportEntry]:
    data: object = json.loads(path.read_text(encoding='utf-8'))
    return [entry for entry in data if _valid_airport(entry)] if isinstance(data, list) else []


def load_airport_catalog() -> list[AirportEntry]:
    """Load bundled OurAirports airports list (mtime-cached)."""
    path = Path(__file__).parent / 'data' / 'airports.json'
    try:
        stat = path.stat()
        return _airports(path, stat.st_mtime_ns, stat.st_size)
    except (OSError, ValueError, RecursionError):
        return []


def nearest_bundled_airports(latitude: float, longitude: float, limit: int = 8) -> list[dict[str, str | float]]:
    """Return nearest bundled airports to a coordinate (for quick defaults)."""
    catalog = load_airport_catalog()
    if not catalog:
        return []
    ranked = []
    for entry in catalog:
        d = distance_nm(latitude, longitude, entry['latitude'], entry['longitude'])
        if d <= 150.0:
            ranked.append((d, entry))
    ranked.sort(key=lambda item: item[0])
    return [
        {
            'code': item['code'],
            'name': item['name'],
            'latitude': item['latitude'],
            'longitude': item['longitude'],
            'radius_nm': 10.0,
            'distance_nm': round(dist, 1),
        }
        for dist, item in ranked[:limit]
    ]


def airport_runways(code: str) -> tuple[list[RunwayPair], list[RunwayEnd]]:
    """Return ``(pairs, ends)`` for an airport ICAO/ident code."""
    entries = load_runways().get(str(code or '').strip().upper(), ())
    pairs: list[RunwayPair] = []
    ends: list[RunwayEnd] = []
    for raw in entries:
        le = raw.get('le', '')
        he = raw.get('he', '')
        lh = raw['lh']
        hh = raw['hh']
        coords = raw.get('c')
        ft = raw.get('ft')
        pair_name = f'{le}/{he}' if le and he else (le or he)
        pair_item: RunwayPair = {'pair': pair_name, 'le': le, 'he': he, 'lh': lh, 'hh': hh, 'ft': ft}
        if coords is not None:
            pair_item['coords'] = list(coords)
        pairs.append(pair_item)
        for ident, heading, start, other in ((le, lh, 0, 2), (he, hh, 2, 0)):
            if not ident:
                continue
            end: RunwayEnd = {'ident': ident, 'pair': pair_name, 'heading': heading, 'ft': ft}
            if coords is not None:
                end['lat'], end['lon'] = coords[start], coords[start + 1]
                end['other_lat'], end['other_lon'] = coords[other], coords[other + 1]
            ends.append(end)
    return pairs, ends


def runways_for_wind(ends: Sequence[RunwayEnd], wind_code: str) -> list[str]:
    """Return runway end idents aligned into ``wind_code`` (headwind preference)."""
    wind_code = str(wind_code or 'ALL').upper()
    if wind_code == 'ALL' or wind_code not in WIND_DEGREES:
        return [e['ident'] for e in ends]
    wind_deg = WIND_DEGREES[wind_code]
    primary = [e['ident'] for e in ends if angle_diff(e['heading'], wind_deg) <= 60.0]
    if primary:
        return primary
    # Crosswind fallback for single-runway airfields perpendicular to chosen wind.
    return [e['ident'] for e in ends if angle_diff(e['heading'], wind_deg) <= 90.0]


def track_matches_filter(track: Mapping[str, object], *, filter_mode: str = 'all', runway: str = 'ALL',
                         wind: str = 'ALL', runway_ends: Sequence[RunwayEnd] | None = None,
                         show_arrivals: bool = True, show_departures: bool = True,
                         show_overflights: bool = True) -> bool:
    """Evaluate whether a reconstructed track passes flow, runway, or wind filters."""
    kind = track.get('kind', 'overflight')
    if kind == 'arrival' and not show_arrivals:
        return False
    if kind == 'departure' and not show_departures:
        return False
    if kind == 'overflight' and not show_overflights:
        return False
    mode = (filter_mode or 'all').lower()
    if mode == 'all':
        return True
    if mode == 'runway':
        rwy = str(runway or 'ALL').upper()
        if rwy == 'ALL':
            return True
        if kind == 'overflight':
            return False
        return str(track.get('runway') or '').upper() == rwy
    if mode == 'wind':
        w = str(wind or 'ALL').upper()
        if w == 'ALL' or w not in WIND_DEGREES:
            return True
        if kind == 'overflight':
            return False
        ends = runway_ends or []
        tr_rwy = str(track.get('runway') or '').upper()
        if tr_rwy and ends:
            return tr_rwy in set(runways_for_wind(ends, w))
        flow_hdg = track.get('flow_heading')
        if _finite(flow_hdg):
            return angle_diff(flow_hdg, WIND_DEGREES[w]) <= 60.0
        return False
    return True


def _cross_track_nm(lat: float, lon: float, rwy_lat: float, rwy_lon: float, rwy_hdg: float) -> float:
    """Approximate perpendicular distance (NM) from a point to a runway extended centreline."""
    dist = distance_nm(rwy_lat, rwy_lon, lat, lon)
    if dist < 1e-4:
        return 0.0
    brg = _bearing_deg(rwy_lat, rwy_lon, lat, lon)
    return abs(dist * math.sin(math.radians(brg - rwy_hdg)))


def _rdp(points: list[tuple[float, float]], epsilon: float = 0.0007) -> list[list[float]]:
    """Iterative Ramer-Douglas-Peucker polyline simplification (in decimal degrees)."""
    n = len(points)
    if n <= 2:
        return [[round(lat, 5), round(lon, 5)] for lat, lon in points]
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    eps_sq = epsilon * epsilon
    while stack:
        start, end = stack.pop()
        lat1, lon1 = points[start]
        lat2, lon2 = points[end]
        dx = lon2 - lon1
        dy = lat2 - lat1
        denom = dx * dx + dy * dy
        max_d2 = -1.0
        split = -1
        for i in range(start + 1, end):
            plat, plon = points[i]
            if denom <= 1e-18:
                d2 = (plat - lat1) ** 2 + (plon - lon1) ** 2
            else:
                t = max(0.0, min(1.0, ((plon - lon1) * dx + (plat - lat1) * dy) / denom))
                proj_lon = lon1 + t * dx
                proj_lat = lat1 + t * dy
                d2 = (plat - proj_lat) ** 2 + (plon - proj_lon) ** 2
            if d2 > max_d2:
                max_d2 = d2
                split = i
        if max_d2 > eps_sq and split > 0:
            keep[split] = True
            stack.append((start, split))
            stack.append((split, end))
    return [[round(points[i][0], 5), round(points[i][1], 5)] for i in range(n) if keep[i]]


def _terminal_heading(pts: list[_Point], kind: str) -> tuple[float | None, tuple[float, float] | None]:
    """Compute representative final-approach or initial-climb true heading and reference point."""
    if len(pts) < 2:
        return None, None
    # Arrivals end near the airport; departures begin near the airport.
    segment = pts[-5:] if kind == 'arrival' else pts[:5]
    # Prefer consecutive points within 8 NM of the airport end of the segment.
    near = [p for p in segment if p['dist'] <= 8.5]
    if len(near) < 2:
        near = segment[-3:] if kind == 'arrival' else segment[:3]
    sin_sum = cos_sum = 0.0
    for idx in range(len(near) - 1):
        p1, p2 = near[idx], near[idx + 1]
        leg = distance_nm(p1['lat'], p1['lon'], p2['lat'], p2['lon'])
        if leg >= 0.08:
            brg = _bearing_deg(p1['lat'], p1['lon'], p2['lat'], p2['lon'])
            weight = 1.0 / (0.5 + min(p1['dist'], p2['dist']))
            sin_sum += math.sin(math.radians(brg)) * weight
            cos_sum += math.cos(math.radians(brg)) * weight
    if abs(sin_sum) + abs(cos_sum) > 1e-6:
        hdg = math.degrees(math.atan2(sin_sum, cos_sum)) % 360.0
    else:
        tracks = [p['track'] for p in near if p['track'] is not None]
        if not tracks:
            return None, None
        s = sum(math.sin(math.radians(t)) for t in tracks)
        c = sum(math.cos(math.radians(t)) for t in tracks)
        hdg = math.degrees(math.atan2(s, c)) % 360.0
    ref = min(near, key=lambda p: p['dist'])
    return round(hdg, 1), (ref['lat'], ref['lon'])


def _match_runway(pts: list[_Point], kind: str, ends: list[RunwayEnd]) -> tuple[str, float | None]:
    hdg, ref = _terminal_heading(pts, kind)
    if hdg is None or not ends:
        return '', hdg
    best_ident = ''
    best_score = math.inf
    for end in ends:
        dh = angle_diff(hdg, end['heading'])
        if dh > 38.0:
            continue
        score = dh
        if ref is not None and 'lat' in end and 'lon' in end:
            xt = _cross_track_nm(ref[0], ref[1], end['lat'], end['lon'], end['heading'])
            if xt > 2.4:
                continue
            score += xt * 14.0
        if score < best_score:
            best_score = score
            best_ident = end['ident']
    return best_ident, hdg


def _classify_segment(pts: list[_Point], radius_nm: float, ends: list[RunwayEnd]) -> list[_Track]:
    """Classify one continuous aircraft track relative to an airport.

    Returns 0, 1, or 2 classified flow records (splitting clean touch-and-go /
    turnaround circuits into arrival + departure halves).
    """
    if len(pts) < 3:
        return []
    cpa_idx = min(range(len(pts)), key=lambda i: pts[i]['dist'])
    min_dist = pts[cpa_idx]['dist']
    capture_nm = max(radius_nm, 8.0)
    if min_dist > capture_nm:
        return []

    near = [p for p in pts if p['dist'] <= 6.0]
    near_alts = [p['alt'] for p in near if p['alt'] is not None]
    min_near_alt = min(near_alts) if near_alts else None
    near_ground = any(p.get('on_ground') == 1 for p in near)

    def make_record(seg: list[_Point], kind: str) -> _Track:
        rwy, flow_hdg = ('', None) if kind == 'overflight' else _match_runway(seg, kind, ends)
        alts = [p['alt'] for p in seg if p['alt'] is not None]
        callsign = next((p['callsign'] for p in reversed(seg) if p.get('callsign')), '')
        return {
            'icao': seg[0]['icao'],
            'callsign': callsign,
            'kind': kind,
            'runway': rwy,
            'flow_heading': flow_hdg,
            'last_t': seg[-1]['t'],
            'min_alt': round(min(alts)) if alts else None,
            'points': _rdp([(p['lat'], p['lon']) for p in seg]),
        }

    is_terminal = min_dist <= 5.5 and (near_ground or (min_near_alt is not None and min_near_alt <= 5500.0))
    if not is_terminal:
        return [make_record(pts, 'overflight')] if min_dist <= radius_nm else []

    cpa_alt = pts[cpa_idx]['alt']
    pre = pts[:cpa_idx + 1]
    post = pts[cpa_idx:]
    pre_alts = [p['alt'] for p in pre if p['alt'] is not None]
    post_alts = [p['alt'] for p in post if p['alt'] is not None]
    base_alt = cpa_alt if cpa_alt is not None else min_near_alt
    pre_drop = (max(pre_alts) - base_alt) if (pre_alts and base_alt is not None) else 0.0
    post_gain = (max(post_alts) - base_alt) if (post_alts and base_alt is not None) else 0.0
    pre_span = pre[0]['dist'] if pre else 0.0
    post_span = post[-1]['dist'] if post else 0.0
    # Pass-through check: an aircraft still descending well past this airport
    # (headed to a neighbouring airport) or already climbing well before it
    # (departed a neighbouring airport) is an overflight here, not terminal.
    post_end_alt = next((p['alt'] for p in reversed(post) if p['alt'] is not None), None)
    pre_start_alt = next((p['alt'] for p in pre if p['alt'] is not None), None)
    if (not near_ground and base_alt is not None and base_alt > 1200.0):
        if post_span >= 5.5 and post_end_alt is not None and post_end_alt <= base_alt - 400.0:
            return [make_record(pts, 'overflight')] if min_dist <= radius_nm else []
        if pre_span >= 5.5 and pre_start_alt is not None and pre_start_alt <= base_alt - 400.0:
            return [make_record(pts, 'overflight')] if min_dist <= radius_nm else []

    # Split clean approach + climb-out (circuit / touch-and-go / turnaround).
    if (len(pre) >= 3 and len(post) >= 3 and pre_span >= 4.0 and post_span >= 4.0
            and pre_drop >= 800.0 and post_gain >= 800.0):
        return [make_record(pre, 'arrival'), make_record(post, 'departure')]

    if post_span <= 3.5 and pre_span >= 2.5:
        return [make_record(pts, 'arrival')]
    if pre_span <= 3.5 and post_span >= 2.5:
        return [make_record(pts, 'departure')]
    if pre_drop >= 500.0 and pre_drop > post_gain + 300.0:
        return [make_record(pts, 'arrival')]
    if post_gain >= 500.0 and post_gain > pre_drop + 300.0:
        return [make_record(pts, 'departure')]

    # Vertical rate tiebreaker when low near the airport.
    vrs = [p['vr'] for p in near if p['vr'] is not None]
    if vrs:
        avg_vr = sum(vrs) / len(vrs)
        if avg_vr <= -200.0:
            return [make_record(pts, 'arrival')]
        if avg_vr >= 200.0:
            return [make_record(pts, 'departure')]
    if near_ground or (min_near_alt is not None and min_near_alt <= 2500.0):
        return [make_record(pts, 'arrival' if pre_span >= post_span else 'departure')]
    return [make_record(pts, 'overflight')] if min_dist <= radius_nm else []


def extract_airport_paths(db_path: Path, airport: Mapping[str, str | float], *, hours: int = 168,
                          mode: str = 'live', now: float | None = None,
                          max_tracks: int = 360) -> dict[str, object]:
    """Reconstruct observed arrival, departure and overflight tracks for one airport."""
    now = time.time() if now is None else float(now)
    cutoff = now - hours * 3600.0
    code = str(airport.get('code') or '').strip().upper()
    alat = float(airport['latitude'])
    alon = float(airport['longitude'])
    radius_nm = float(airport.get('radius_nm', 10.0))
    corridor_nm = max(35.0, min(60.0, radius_nm * 3.5))
    pairs, ends = airport_runways(code)

    empty: dict[str, object] = {
        'airport': {'code': code, 'name': airport.get('name', code),
                    'latitude': alat, 'longitude': alon, 'radius_nm': radius_nm},
        'mode': mode, 'hours': hours, 'generated': now,
        'runways': pairs,
        'runway_ends': [{**e, 'tracks': 0, 'arrivals': 0, 'departures': 0} for e in ends],
        'wind_counts': {w: 0 for w in WIND_DEGREES},
        'counts': {'total': 0, 'arrival': 0, 'departure': 0, 'overflight': 0},
        'tracks': [],
    }
    if not db_path.is_file():
        return empty

    dlat = corridor_nm / 60.0
    cos_lat = max(0.15, math.cos(math.radians(alat)))
    dlon = corridor_nm / (60.0 * cos_lat)
    lat_lo, lat_hi = max(-90.0, alat - dlat), min(90.0, alat + dlat)
    lon_lo, lon_hi = alon - dlon, alon + dlon

    classified: list[_Track] = []
    segment: list[_Point] = []
    with closing(sqlite3.connect(f'{db_path.resolve().as_uri()}?mode=ro', uri=True, timeout=3)) as conn:
        cols = {row[1] for row in conn.execute('PRAGMA table_info(samples)')}
        if not {'t', 'mode', 'icao', 'lat', 'lon', 'alt', 'track'} <= cols:
            return empty
        sel_vr = 'vr' if 'vr' in cols else 'NULL'
        sel_og = 'on_ground' if 'on_ground' in cols else 'NULL'
        sel_cs = 'callsign' if 'callsign' in cols else 'NULL'
        if lon_lo < -180.0:
            longitude_clause = '(lon >= ? OR lon <= ?)'
            lon_lo += 360.0
        elif lon_hi > 180.0:
            longitude_clause = '(lon >= ? OR lon <= ?)'
            lon_hi -= 360.0
        else:
            longitude_clause = 'lon BETWEEN ? AND ?'
        sql = (f'SELECT t,icao,lat,lon,alt,track,{sel_vr},{sel_og},{sel_cs} FROM samples '
               f'WHERE mode=? AND t>=? AND lat BETWEEN ? AND ? AND {longitude_clause} ORDER BY icao,t')
        params = (mode, cutoff, lat_lo, lat_hi, lon_lo, lon_hi)
        for t_val, icao, lat, lon, alt, track, vr, on_ground, callsign in conn.execute(sql, params):
            if not isinstance(icao, str) or not _finite(t_val) or not _position(lat, lon):
                continue
            dy_nm = (lat - alat) * 60.0
            dx_nm = _longitude_delta(lon, alon) * 60.0 * cos_lat
            dist = math.hypot(dx_nm, dy_nm)
            if dist > corridor_nm:
                continue
            if segment:
                previous = segment[-1]
                dt_s = t_val - previous['t']
                dy_s = (lat - previous['lat']) * 60.0
                dx_s = _longitude_delta(lon, previous['lon']) * 60.0 * cos_lat
                step_nm = math.hypot(dx_s, dy_s)
                if (previous['icao'] != icao or dt_s > 600.0 or dt_s < 0
                        or (dt_s < 60.0 and step_nm > 25.0) or (dt_s > 0 and step_nm * 3600 > 950 * dt_s)):
                    classified.extend(_classify_segment(segment, radius_nm, ends))
                    segment = []
            segment.append({
                't': t_val, 'icao': icao, 'lat': lat, 'lon': lon,
                'alt': alt if _finite(alt) else None, 'track': track if _finite(track) else None,
                'vr': vr if _finite(vr) else None,
                'on_ground': on_ground, 'callsign': callsign if isinstance(callsign, str) else '', 'dist': dist,
            })
        if segment:
            classified.extend(_classify_segment(segment, radius_nm, ends))

    # Prioritise terminal arrivals/departures first, then overflights, newest first.
    classified.sort(key=lambda tr: (tr['kind'] == 'overflight', -tr['last_t']))
    if len(classified) > max_tracks:
        # Preserve balanced representation across runways before trimming to cap.
        selected: list[_Track] = []
        seen_ids: set[int] = set()
        by_rwy: dict[str, list[int]] = {}
        for idx, tr in enumerate(classified):
            if tr['kind'] != 'overflight':
                by_rwy.setdefault(tr['runway'], []).append(idx)
        per_rwy_quota = max(12, max_tracks // max(1, len(by_rwy) + 1))
        for idxs in by_rwy.values():
            for idx in idxs[:per_rwy_quota]:
                if len(selected) < max_tracks:
                    selected.append(classified[idx])
                    seen_ids.add(idx)
        for idx, tr in enumerate(classified):
            if idx not in seen_ids and len(selected) < max_tracks:
                selected.append(tr)
        classified = selected

    counts = {'total': len(classified), 'arrival': 0, 'departure': 0, 'overflight': 0}
    end_stats = {e['ident']: {'tracks': 0, 'arrivals': 0, 'departures': 0} for e in ends}
    wind_counts = {w: 0 for w in WIND_DEGREES}
    wind_rwy_sets = {w: set(runways_for_wind(ends, w)) for w in WIND_DEGREES}

    for tr in classified:
        kind = tr['kind']
        counts[kind] = counts.get(kind, 0) + 1
        rwy = tr['runway']
        if rwy in end_stats:
            end_stats[rwy]['tracks'] += 1
            if kind == 'arrival':
                end_stats[rwy]['arrivals'] += 1
            elif kind == 'departure':
                end_stats[rwy]['departures'] += 1
        if kind != 'overflight':
            for w, deg in WIND_DEGREES.items():
                if (rwy and ends and rwy in wind_rwy_sets[w]) or (
                    not (rwy and ends) and tr['flow_heading'] is not None
                    and angle_diff(tr['flow_heading'], deg) <= 60.0
                ):
                    wind_counts[w] += 1

    enriched_ends = [{**e, **end_stats[e['ident']]} for e in ends]
    return {
        'airport': empty['airport'],
        'mode': mode,
        'hours': hours,
        'generated': now,
        'runways': pairs,
        'runway_ends': enriched_ends,
        'wind_counts': wind_counts,
        'counts': counts,
        'tracks': classified,
    }


def classify_live_flow(row: Mapping[str, object],
                       airports: Sequence[Mapping[str, str | float]] | None = None) -> str:
    """Estimate live flight phase ('arrival', 'departure', 'ground', or '') from observed data.

    Uses received on_ground, altitude, vertical_rate, track, and proximity to
    monitored airports. Never fabricates confirmed ATC clearances or routes.
    """
    if not isinstance(row, dict):
        return ''
    if row.get('on_ground') is True:
        return 'ground'
    vr = row.get('vertical_rate')
    alt = row.get('altitude')
    if alt is None:
        alt = row.get('altitude_baro')
    if alt is None:
        alt = row.get('altitude_gnss')
    if not _finite(vr) or (alt is not None and not _finite(alt)):
        return ''
    if alt is not None and alt > 18000.0:
        return ''

    lat, lon = row.get('latitude'), row.get('longitude')
    near_airport = False
    if airports and _finite(lat) and _finite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180:
        for apt in airports:
            try:
                airport_lat = float(apt['latitude'])
                airport_lon = float(apt['longitude'])
                radius = float(apt.get('radius_nm', 10.0))
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if not _position(airport_lat, airport_lon) or not math.isfinite(radius) or radius < 0:
                continue
            if distance_nm(lat, lon, airport_lat, airport_lon) <= max(35.0, radius * 2.5):
                near_airport = True
                break

    vr_threshold = 250.0 if near_airport else 300.0
    alt_ceiling = 18000.0 if near_airport else 15000.0
    if alt is not None and alt > alt_ceiling:
        return ''
    if vr <= -vr_threshold:
        return 'arrival'
    if vr >= vr_threshold:
        return 'departure'
    return ''

