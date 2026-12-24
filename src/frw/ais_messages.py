"""AIS wire fields, application messages and presentation units. No transport or I/O."""
from __future__ import annotations

from datetime import datetime, timezone
import math
from typing import Any

from pyais import decode
from pyais.bit_vector import bit_vector
from pyais.exceptions import AISBaseException
from pyais.messages import MessageType6, MessageType8

from .ais_weather import met_hydro, weather_summary, wmo_ship


NAMES = (
    '', 'Class A position', 'Class A assigned', 'Class A response', 'Base station',
    'Voyage', 'Addressed binary', 'Acknowledgement', 'Broadcast binary', 'SAR aircraft',
    'UTC inquiry', 'UTC response', 'Addressed safety text', 'Safety acknowledgement',
    'Broadcast safety text', 'Interrogation', 'Assignment', 'DGNSS correction',
    'Class B position', 'Class B extended', 'Slot allocation', 'Aid to navigation',
    'Channel management', 'Group assignment', 'Identity', 'Single-slot binary',
    'Multi-slot binary', 'Long-range position',
)
MIN_BITS = (0, 168, 168, 168, 168, 424, 88, 72, 56, 168, 72, 168, 72, 72, 40,
            88, 96, 80, 168, 312, 70, 272, 168, 160, 160, 40, 64, 96)
SENSOR_BITS = 112
SENSOR_BATCH_BITS = 5 * SENSOR_BITS
BEACONS = {'970': 'AIS-SART', '972': 'MOB', '974': 'EPIRB-AIS'}
NAVIGATION = ('Under way using engine', 'At anchor', 'Not under command', 'Restricted manoeuvrability',
              'Constrained by draught', 'Moored', 'Aground', 'Fishing', 'Under sail', 'Reserved',
              'Reserved', 'Towing astern', 'Pushing or towing alongside', 'Reserved', 'Active beacon', 'Unknown')
POSITION_TYPES = (1, 2, 3, 4, 9, 11, 18, 19, 21, 27)


def turn_rate(code: int) -> float | None:
    return math.copysign((code / 4.733) ** 2, code) if -126 <= code <= 126 else None


def _safe(value: Any) -> Any:
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, dict):
        return {key: _safe(item) for key, item in value.items() if item is not None}
    if isinstance(value, (list, tuple)):
        return [_safe(item) for item in value]
    return value


def _pack(bits: str) -> bytes:
    if not bits:
        return b''
    return (int(bits, 2) << (-len(bits) % 8)).to_bytes((len(bits) + 7) // 8, 'big')


def _windows(data: str, legacy: bool) -> dict[str, Any]:
    width = 93 if legacy else 88
    windows = []
    for start in range(9, min(len(data) - width + 1, 9 + 3 * width), width):
        record = data[start:start + width]
        vector = bit_vector.from_bytes(_pack(record))
        if legacy:
            latitude = vector.get_signed(0, 27) / 600000
            longitude = vector.get_signed(27, 28) / 600000
            speed = vector.get(86, 7)
        else:
            longitude = vector.get_signed(0, 25) / 60000
            latitude = vector.get_signed(25, 24) / 60000
            speed = vector.get(80, 8)
        offset = 55 if legacy else 49
        direction = vector.get(offset + 22, 9)
        entry: dict[str, Any] = {'latitude': latitude if abs(latitude) <= 90 else None,
                                 'longitude': longitude if abs(longitude) <= 180 else None,
                                 'direction_deg': direction if direction < 360 else None,
                                 'speed_knots': speed / 10 if speed <= (126 if legacy else 251) else None}
        if not legacy and speed == 251:
            entry['speed_lower_bound'] = True
        for name, index in (('from_utc', offset), ('to_utc', offset + 11)):
            hour, minute = vector.get(index, 5), vector.get(index + 5, 6)
            entry[name] = f'{hour:02d}:{minute:02d}' if hour < 24 and minute < 60 else None
        windows.append(entry)
    month, day = int(data[:4], 2), int(data[4:9], 2)
    return {'month': month if 1 <= month <= 12 else None, 'day': day or None, 'windows': windows}


def _tide_summary(tide: dict[str, Any]) -> str:
    parts = []
    for window in tide['windows']:
        readings = []
        if window['from_utc'] and window['to_utc']:
            readings.append(f"{window['from_utc']}–{window['to_utc']} UTC")
        if window['speed_knots'] is not None:
            limit = '≥' if window.get('speed_lower_bound') else ''
            readings.append(f"{limit}{window['speed_knots']:g} kt")
        if window['direction_deg'] is not None:
            readings.append(f"{window['direction_deg']}°")
        if readings:
            parts.append(' '.join(readings))
    return ' · '.join(['Tidal window', *parts])


def _application_data(report: dict[str, Any], bits: str) -> str:
    kind = report['message_type']
    fields = report['fields']
    addressed = kind in (25, 26) and bits[38] == '1'
    start = 72 if kind == 6 or addressed else 40
    end = len(bits)
    if kind == 25 and end > 168:
        raise ValueError('Single-slot message exceeds one slot.')
    if kind == 26:
        if end % 8 == 0:
            end -= 24
        elif not addressed and end % 8 == 4:
            end -= 20
            report['unaligned_tail'] = True
        else:
            raise ValueError('Invalid multi-slot message alignment.')
        fields['radio'] = int(bits[-20:], 2)
    structured = kind in (6, 8) or bits[39] == '1'
    if end < start + (16 if structured else 0):
        raise ValueError('Truncated binary application.')
    if kind in (25, 26):
        fields.pop('app_id', None)
        if structured:
            fields['app_id'] = int(bits[start:start + 16], 2)
    if structured:
        report['dac'] = int(bits[start:start + 10], 2)
        report['fi'] = int(bits[start + 10:start + 16], 2)
        start += 16
    data = bits[start:end]
    report.update(binary_hex=_pack(data).hex(), binary_bits=len(data))
    if kind in (25, 26):
        fields['data'] = report['binary_hex']
    return data


def _complete_application(function: int, size: int) -> bool:
    if function == 26:
        return SENSOR_BITS <= size <= 8 * SENSOR_BITS and size % SENSOR_BITS == 0
    if function in (22, 23):
        areas, padding = divmod(size - 55, 87)
        return 1 <= areas <= 10 and padding in (0, -(55 + 87 * areas) % 8)
    return size >= {11: 296, 13: 412, 14: 102, 21: 304, 31: 304, 32: 97}.get(function, 0)


def _binary(report: dict[str, Any], bits: str, message: Any) -> None:
    kind = report['message_type']
    data = _application_data(report, bits)
    if report.get('dac') != 1:
        return
    function = report['fi']
    if not _complete_application(function, len(data)):
        if kind in (6, 8):
            header_keys = ('msg_type', 'repeat', 'mmsi', 'seqno', 'dest_mmsi', 'retransmit', 'dac', 'fid')
            report['fields'] = {key: value for key, value in report['fields'].items() if key in header_keys}
            report['fields']['data'] = report['binary_hex']
        return
    if function in (14, 32):
        tide = _windows(data, function == 14)
        report.update(category='Weather', title='Tidal window', tide=tide, summary=_tide_summary(tide))
    elif function == 13:
        vector = bit_vector.from_bytes(_pack(data))
        closure = {field: vector.get_str(offset, 120).strip('@ ') for field, offset in (
            ('reason', 0), ('from', 120), ('to', 240))}
        report.update(category='Notices', title='Fairway closed', closure=closure)
        radius = vector.get(360, 10)
        if radius <= 1000:
            report.update(radius=radius, unit=('m', 'km', 'nm', 'cbl')[vector.get(370, 2)])
        report['summary'] = ' · '.join(['Fairway closed', *filter(None, closure.values())])
        for key, offset in (('start_local', 372), ('end_local', 392)):
            report[key] = {name: value for name, value, lower, upper in (
                ('day', vector.get(offset, 5), 1, 31), ('month', vector.get(offset + 5, 4), 1, 12),
                ('hour', vector.get(offset + 9, 5), 0, 23), ('minute', vector.get(offset + 14, 6), 0, 59))
                if lower <= value <= upper}
    elif function == 21 and data[0] == '1':
        weather, observation = wmo_ship(data)
        report.update(category='Weather', title='Ship weather · WMO', weather=weather,
                      observation=observation, summary=weather_summary(weather))
    elif function == 26:
        header = '001000' + bits[6:38] + '00' + f'{1:010b}{function:06b}'
        sensors = []
        for start in range(0, len(data), SENSOR_BATCH_BITS):
            block = header + data[start:start + SENSOR_BATCH_BITS]
            section: Any = MessageType8.from_vector(bit_vector.from_bytes(_pack(block)))
            sensors.extend(_safe(section.reports))
        if kind == 8:
            report['fields']['reports_data'] = report['binary_hex']
        labels = [f"Site {sensor['site']}: {sensor['sensor_str']}" for sensor in sensors]
        report.update(category='Weather', title='Environmental sensors', sensors=sensors, summary=' · '.join(labels))
    elif function in (11, 31, 21, 22, 23):
        if kind in (25, 26) or (kind == 6 and function != 23):
            body = f'{1:010b}{function:06b}' + data
            if function == 23 and report.get('addressed_to'):
                envelope = '000110' + bits[6:38] + '00' + bits[40:70] + '00' + body
                message = MessageType6.from_vector(bit_vector.from_bytes(_pack(envelope)))
            else:
                envelope = '001000' + bits[6:38] + '00' + body
                message = MessageType8.from_vector(bit_vector.from_bytes(_pack(envelope)))
        fields = _safe(message.asdict(enum_as_int=True))
        if function in (11, 31, 21) and 'wspeed' in fields:
            weather = met_hydro(fields, function)
            report.update(category='Weather', title='Marine weather', weather=weather, summary=weather_summary(weather))
        elif function in (22, 23) and 'notice' in fields:
            areas = _safe(message.sub_areas)
            cancelled = fields['notice'] == 126 or fields.get('duration') == 0
            title = 'Area notice cancelled' if cancelled else 'Waterway area notice'
            parts = [title, f"Code {fields['notice']}", f"Link {fields['linkage']}"]
            parts.extend(area['text'] for area in areas if area.get('text'))
            report.update(category='Notices', title=title, notice=fields['notice'], linkage=fields['linkage'],
                          areas=areas, cancelled=cancelled, summary=' · '.join(parts))
            if fields.get('duration') not in (None, 262143):
                report['duration_minutes'] = fields['duration']


def decode_message(bits: str, sentences: tuple[str, ...], stamp: float, source_id: str) -> dict[str, Any]:
    if not 38 <= len(bits) <= 1064:
        raise ValueError('Invalid AIS frame size.')
    kind = int(bits[:6], 2)
    identity = int(bits[8:38], 2)
    if not 1 <= kind <= 27 or len(bits) < MIN_BITS[kind] or not 1 <= identity <= 999999999:
        raise ValueError('Unsupported or truncated AIS message.')
    if kind == 24 and (bits[38:40] not in ('00', '01') or (bits[39] == '1' and len(bits) < 168)):
        raise ValueError('Invalid static data part.')
    try:
        message = decode(*sentences, error_if_checksum_invalid=True)
        fields = _safe(message.asdict(enum_as_int=True))
    except (AISBaseException, TypeError, AttributeError, IndexError, OverflowError, KeyError) as error:
        raise ValueError('Invalid AIS fields.') from error
    header = sentences[0].split(',')
    mmsi = f'{identity:09d}'
    report: dict[str, Any] = {
        'mmsi': mmsi, 'message_type': kind, 'title': NAMES[kind], 'fields': fields,
        'received_at': stamp, 'utc': datetime.fromtimestamp(stamp, timezone.utc).isoformat(),
        'source_id': source_id, 'data_source': 'AIS', 'channel': header[4],
        'own_vessel': header[0].endswith('VDO'), 'raw_nmea': '\r\n'.join(sentences),
        'category': 'Positions' if kind in POSITION_TYPES else 'Identity' if kind in (5, 24) else 'Network',
    }
    if mmsi[:3] in BEACONS:
        report['emergency'] = BEACONS[mmsi[:3]]
    if kind in (1, 2, 3, 27):
        report['navigation_status_name'] = NAVIGATION[fields['status']]
    if kind in (4, 9, 11, 21):
        report['target'] = {4: 'Base station', 9: 'SAR aircraft', 11: 'UTC station',
                            21: 'Virtual aid' if fields.get('virtual_aid') else 'Physical aid'}[kind]
        if abs(fields['lat']) <= 90 and abs(fields['lon']) <= 180:
            report.update(latitude=fields['lat'], longitude=fields['lon'])
        if 'accuracy' in fields:
            report['position_accuracy'] = bool(fields['accuracy'])
        if kind == 9:
            if fields['alt'] < 4095:
                report['altitude_metres'] = fields['alt']
            if fields['speed'] < 1023:
                report['speed_over_ground_knots'] = fields['speed']
                if fields['speed'] == 1022:
                    report['speed_lower_bound'] = True
            if fields['course'] < 360:
                report['course_over_ground_deg'] = fields['course']
        if kind == 21:
            report.update(aid_type=fields['aid_type'], name=fields.get('full_name') or fields.get('name', ''))
    if kind in (5, 19, 21, 24):
        for key in ('to_bow', 'to_stern', 'to_port', 'to_starboard', 'mothership_mmsi'):
            value = fields.get(key)
            if key == 'mothership_mmsi':
                if value:
                    report[key] = value
            elif type(value) is int and 0 <= value <= (511 if key in ('to_bow', 'to_stern') else 63):
                report[key] = value
        if kind == 5:
            report['eta_utc'] = {key: fields[key] for key, lower, upper in (
                ('month', 1, 12), ('day', 1, 31), ('hour', 0, 23), ('minute', 0, 59))
                if lower <= fields[key] <= upper}
    if kind in (12, 14):
        report.update(category='Safety', text=fields.get('text', ''))
    if fields.get('dest_mmsi'):
        report['addressed_to'] = f"{fields['dest_mmsi']:09d}"
    if kind in (6, 8, 25, 26):
        report['category'] = 'Binary'
        try:
            _binary(report, bits, message)
        except (AISBaseException, TypeError, AttributeError, IndexError, OverflowError, KeyError) as error:
            raise ValueError('Invalid AIS application fields.') from error
    return report
