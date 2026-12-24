"""Display-only worldwide emergency aircraft identification."""
from __future__ import annotations

import re
from typing import Any

from .aircraft_symbols import FIREFIGHTING_ROLES, SERVICE_ROLES, firefighting_role
from .display import emergency_text

FILTERS = {'': 'All aircraft', 'all': 'All emergency aircraft', 'distress': 'Emergency signals',
           'airborne': 'Airborne emergency aircraft',
           'fire': 'All firefighting', **{key: value['label'] for key, value in FIREFIGHTING_ROLES.items()},
           **{key: value[0] for key, value in SERVICE_ROLES.items()}}
PREFIXES = {'medical': 'MEDEVAC|MEDIVAC|LIFEGUARD|HEMS|MEDSTAR|LIFEFLIGHT|RFDS|AIRMED',
            'rescue': 'RESCUE|RESQ|SAR', 'police': 'POLICE|POLAIR|NPAS'}
Row = dict[str, Any]


def registration(value: object) -> str:
    text = str(value or '').strip().upper()
    if re.fullmatch(r'[A-Z0-9]{1,3}-?[A-Z0-9]{2,6}', text) and not text.isdigit():
        return text.replace('-', '')
    return ''


def registry(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        key, _, value = line.partition(',')
        key = key.strip().upper()
        if not re.fullmatch('ICAO:[0-9A-F]{6}', key) or key in ('ICAO:000000', 'ICAO:FFFFFF'):
            key = registration(key)
        role = value.strip().lower()
        if not key or role not in (*FIREFIGHTING_ROLES, *SERVICE_ROLES) or key in result or len(result) >= 5000:
            raise ValueError(f'Check line {number}: unique registration or ICAO:ABC123,role required (limit 5000).')
        result[key] = role
    return result


def parse_register_csv_or_json(text: str) -> dict[str, str]:
    """Import a verified emergency aircraft register from CSV lines or JSON."""
    raw = text.strip()
    if not raw:
        return {}
    if raw.startswith(('{', '[')):
        import json
        parsed = json.loads(raw)
        lines: list[str] = []
        if isinstance(parsed, dict):
            for key, role in parsed.items():
                if not isinstance(key, str) or not isinstance(role, str):
                    raise ValueError('JSON register entries must map identifier strings to role strings.')
                lines.append(f'{key},{role}')
        elif isinstance(parsed, list):
            for entry in parsed:
                if not isinstance(entry, dict):
                    raise ValueError('JSON register array items must be objects.')
                ident = entry.get('icao') or entry.get('registration') or entry.get('id')
                role = entry.get('role')
                if isinstance(entry.get('icao'), str) and not entry['icao'].upper().startswith('ICAO:'):
                    ident = 'ICAO:' + entry['icao']
                if not isinstance(ident, str) or not isinstance(role, str):
                    raise ValueError('Each JSON register entry requires icao/registration and role.')
                lines.append(f'{ident},{role}')
        else:
            raise ValueError('JSON register must be an object or array.')
        return registry('\n'.join(lines))
    cleaned_lines = []
    for line in raw.splitlines():
        if line.strip().lower().startswith(('id,role', 'icao,role', 'registration,role')):
            continue
        cleaned_lines.append(line)
    return registry('\n'.join(cleaned_lines))


def tail(row: Row) -> str:
    if row.get('registration_conflict'):
        return ''
    values = [row.get('registration'), row.get('airframes_registration')]
    for field in ('planefinder', 'fr24_data', 'radio_source'):
        data = row.get(field)
        if isinstance(data, dict):
            values.extend((data.get('registration'), data.get('reg')))
    found = {registration(value) for value in values if value}
    if found:
        return next(iter(found)) if len(found) == 1 else ''
    return ''


def classify(row: Row, fleet: dict[str, str]) -> Row:
    role = firefighting_role(row)
    callsign = str(row.get('callsign') or '').strip().upper()
    if not role:
        role = next((key for key, pattern in PREFIXES.items()
                     if re.fullmatch(rf'(?:{pattern})(?:[ -]?[0-9]{{1,4}}[A-Z]?)?', callsign)), None)
    basis = 'Callsign hint'
    if role and row.get('firefighting_role') == role and not row.get('role_basis'):
        basis = 'Reported role'
    elif fleet and not row.get('registration_conflict'):
        by_address = fleet.get('ICAO:' + str(row.get('icao') or '').upper())
        by_tail = fleet.get(tail(row))
        if by_address and by_tail and by_address != by_tail:
            return row
        if by_tail or by_address:
            role, basis = by_tail or by_address, 'Local register'
        elif not tail(row) and registration(callsign) in fleet:
            role, basis = fleet[registration(callsign)], 'Callsign matches register'
    if not role:
        return row
    if role == row.get('service_role') and basis == row.get('role_basis'):
        return row
    result = {**row, 'service_role': role, 'role_basis': basis}
    if role in FIREFIGHTING_ROLES:
        result['firefighting_role'] = role
    return result


def matches_service(row: Row, mode: str) -> bool:
    if not mode:
        return True
    role = row.get('service_role') or firefighting_role(row)
    if mode == 'airborne':
        return row.get('on_ground') is False and bool(role or emergency_text(row))
    if mode == 'all':
        return bool(role or emergency_text(row))
    if mode == 'distress':
        return bool(emergency_text(row))
    return role in FIREFIGHTING_ROLES if mode == 'fire' else role == mode


def fresh(value: object, now: float) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and now - 120 <= value <= now


def supplements(rows: list[Row], fleet: dict[str, str], results: tuple[tuple[str, Row], ...], now: float) -> list[Row]:
    local = {str(row.get('icao')).upper(): row for row in rows}
    additions: dict[str, Row] = {}
    for provider, result in results:
        if provider not in ('opensky', 'flightaware', 'planefinder') or not fresh(result.get('received_at'), now):
            continue
        for record in result.get('rows') or []:
            if not isinstance(record, dict) or not fresh(record.get('timestamp'), now):
                continue
            address = str(record.get('icao') or '').upper()
            if not re.fullmatch('[0-9A-F]{6}', address) or address in ('000000', 'FFFFFF'):
                continue
            original = local.get(address, {})
            if original.get('latitude') is not None and original.get('longitude') is not None:
                continue
            if address in additions and additions[address]['timestamp'] >= record['timestamp']:
                continue
            if any(type(record.get(name)) not in (int, float) or not -limit <= record[name] <= limit
                   for name, limit in [('latitude', 90), ('longitude', 180)]):
                continue
            if tail(original) and tail(record) and tail(original) != tail(record):
                continue
            candidate = classify({'icao': address, **{key: record.get(key) for key in (
                'callsign', 'registration', 'latitude', 'longitude', 'timestamp', 'squawk', 'emergency_state')}}, fleet)
            candidate['on_ground'] = original.get('on_ground', record.get('on_ground'))
            if not matches_service(candidate, 'all') and not matches_service(original, 'all'):
                continue
            if emergency_text(original):
                candidate.update(squawk=original.get('squawk'), emergency_state=original.get('emergency_state'))
            orig_role = original.get('service_role')
            if orig_role:
                chosen_role, chosen_basis = orig_role, original.get('role_basis')
            else:
                chosen_role, chosen_basis = candidate.get('service_role'), candidate.get('role_basis')
            additions[address] = {**candidate, 'source': provider, 'service_role': chosen_role,
                                  'role_basis': chosen_basis}
    return list(additions.values())
