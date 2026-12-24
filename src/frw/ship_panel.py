"""Shared vessel columns and expanded details for the local clients."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any

from .display import distance_bearing


COLUMNS = (
    ('vessel', 'Vessel'), ('mmsi', 'MMSI'), ('callsign', 'Call sign'), ('ship_type', 'Type'),
    ('navigation_status_name', 'Navigation'), ('speed_over_ground_knots', 'Speed (kt)'),
    ('course_over_ground_deg', 'Course (°)'), ('heading_deg', 'Heading (°)'), ('range_nm', 'Range (NM)'),
    ('bearing_deg', 'Bearing (°T)'), ('latitude', 'Latitude'), ('longitude', 'Longitude'),
    ('destination', 'Destination'), ('eta', 'ETA (UTC)'), ('imo', 'IMO'), ('length_m', 'Length (m)'),
    ('beam_m', 'Beam (m)'), ('draught_metres', 'Draught (m)'), ('rate_of_turn_deg_per_min', 'Turn (°/min)'),
    ('position', 'Position'), ('emergency', 'Beacon'), ('reports', 'Reports'), ('channel', 'Channel'),
    ('data_source', 'Source'), ('receiver', 'Receiver'), ('last_utc', 'Last seen (UTC)'),
    ('first_utc', 'First seen (UTC)'), ('title', 'Last report'),
)


def _utc(stamp: float) -> str:
    return datetime.fromtimestamp(stamp, timezone.utc).strftime('%Y-%m-%d %H:%M:%S')


def vessel_name(row: dict[str, Any]) -> str:
    name = row.get('name') or row.get('callsign') or row.get('target') or row['mmsi']
    return f"{row.get('emergency', '')} {name}".strip()


def display_value(row: dict[str, Any], key: str) -> str:
    value = vessel_name(row) if key == 'vessel' else row.get(key)
    if value is None:
        return '—'
    if isinstance(value, float):
        value = round(value, 6 if key in ('latitude', 'longitude') else 2)
    if key == 'speed_over_ground_knots' and row.get('speed_lower_bound'):
        return f'≥{value}'
    if key == 'draught_metres' and value == 25.5 and row.get('data_source') == 'AIS':
        return f'≥{value}'
    return str(value)


def describe_tracks(feed: dict[str, Any], station: tuple[float | None, float | None], selected: str) -> None:
    profiles = {profile['id']: profile['name'] for profile in feed['profiles']}
    feed['columns'] = COLUMNS
    for row in feed['tracks']:
        row['vessel'] = vessel_name(row)
        row['position'] = 'Current' if row['position_current'] else 'No current fix'
        if row.get('position_delayed'):
            row['position'] = 'Reported delay >5 s'
        if row.get('position_time_estimated'):
            row['position'] = 'Last reported · fix time unknown'
        source = row.get('position_source', row.get('source_id'))
        if source in profiles:
            row['receiver'] = profiles[source]
        if source != row.get('source_id') and row.get('source_id') in profiles:
            row['last_report_receiver'] = profiles[row['source_id']]
        if 'position_channel' in row and row['position_channel'] != row.get('channel'):
            row['last_report_channel'] = row['channel']
            row['channel'] = row['position_channel']
        if row['position_current']:
            vector = distance_bearing(station, row)
            if vector:
                row.update(range_nm=round(vector[0], 2), bearing_deg=vector[1])
        for key, first, second, cap in (('length_m', 'to_bow', 'to_stern', 511), ('beam_m', 'to_port', 'to_starboard', 63)):
            if all(type(row.get(field)) in (int, float) and 0 <= row[field] <= cap for field in (first, second)):
                total = row[first] + row[second]
                if total > 0:
                    row[key] = total
                    if row[first] == cap or row[second] == cap:
                        row[key.replace('_m', '_lower_bound')] = True
        for field, key in (('first_seen', 'first_utc'), ('last_seen', 'last_utc'),
                           ('position_received_at', 'position_utc'), ('identity_received_at', 'identity_utc')):
            if field in row and not (key == 'position_utc' and row.get('position_time_estimated')):
                row[key] = _utc(row[field])
        eta = row.get('eta_utc')
        if isinstance(eta, dict):
            parts = [str(eta.get(key, '—')).zfill(2) for key in ('month', 'day', 'hour', 'minute')]
            row['eta'] = f'{parts[0]}-{parts[1]} {parts[2]}:{parts[3]}'
        elif eta:
            row['eta'] = str(eta)
        if row['mmsi'] == selected:
            feed['selected_mmsi'] = selected
            feed['selected_details'] = detail_text(row, feed['messages'])


def detail_text(row: dict[str, Any], messages: list[dict[str, Any]]) -> str:
    if not row:
        return ''
    groups = (
        ('Identity', 'vessel mmsi callsign imo ship_type vessel_class transponder_type country target emergency own_vessel'),
        ('Position & movement', 'position latitude longitude range_nm bearing_deg speed_over_ground_knots course_over_ground_deg heading_deg rate_of_turn_deg_per_min navigation_status_name navigation_status position_utc'),
        ('Voyage & dimensions', 'destination bound_for eta length_m beam_m draught_metres to_bow to_stern to_port to_starboard'),
        ('Reception', 'data_source receiver channel title last_report_receiver last_report_channel message_type reports first_utc last_utc identity_source identity_utc'),
    )
    labels = dict(COLUMNS)
    lines: list[str] = []
    shown = {'source_id', 'position_source', 'first_seen', 'last_seen', 'received_at', 'position_received_at', 'speed_lower_bound',
             'identity_received_at', 'position_current', 'position_time_estimated', 'position_channel', 'utc', 'latest_report'}
    for title, fields in groups:
        values = []
        for key in fields.split():
            if key in row:
                shown.add(key)
                values.append(f"{labels.get(key, key.replace('_', ' ').capitalize())}: {display_value(row, key)}")
        if values:
            lines.extend([title.upper(), *values, ''])
    extra = {key: value for key, value in row.items() if key not in shown}
    if extra:
        lines.extend(['ADDITIONAL FIELDS', json.dumps(extra, ensure_ascii=False, indent=2), ''])
    if row.get('latest_report'):
        lines.extend(['LAST DECODED REPORT · not a live fix', json.dumps(row['latest_report'], ensure_ascii=False, indent=2), ''])
    recent = [item for item in messages if item.get('mmsi') == row['mmsi']]
    if recent:
        lines.append('RECENT LOCAL REPORTS · UTC')
        for item in recent:
            lines.append(f"{item.get('utc', '')[11:19]}  {item.get('title', '')}  {item.get('text', '')}")
    return '\n'.join(lines).strip()
