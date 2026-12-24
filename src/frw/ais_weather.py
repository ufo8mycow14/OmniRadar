"""Normalise AIS marine observations without turning missing readings into measurements."""
from __future__ import annotations

from typing import Any


def met_hydro(fields: dict[str, Any], function: int) -> dict[str, Any]:
    wind_max = 120 if function == 11 else 126
    sea_max = 25.0 if function == 11 else 25.1
    limits = {
        'wspeed': ('wind_knots', 0, wind_max), 'wgust': ('gust_knots', 0, wind_max),
        'wdir': ('wind_deg', 0, 359), 'cspeed': ('current_knots', 0, sea_max),
        'cdir': ('current_deg', 0, 359), 'waveheight': ('wave_metres', 0, sea_max),
        'waveperiod': ('wave_seconds', 0, 60), 'wavedir': ('wave_deg', 0, 359),
        'swellheight': ('swell_metres', 0, sea_max), 'airtemp': ('air_celsius', -60, 60),
        'watertemp': ('water_celsius', -10, 50), 'pressure': ('pressure_hpa', 800, 1200),
        'humidity': ('humidity_percent', 0, 100), 'waterlevel': ('level_metres', -10, 30),
        'dewpoint': ('dew_point_celsius', -20, 50), 'wgustdir': ('gust_deg', 0, 359),
        'swellperiod': ('swell_seconds', 0, 60), 'swelldir': ('swell_deg', 0, 359),
        'cspeed2': ('current_2_knots', 0, sea_max), 'cdir2': ('current_2_deg', 0, 359),
        'cspeed3': ('current_3_knots', 0, sea_max), 'cdir3': ('current_3_deg', 0, 359),
        'cdepth2': ('current_2_depth_metres', 0, 30), 'cdepth3': ('current_3_depth_metres', 0, 30),
        'seastate': ('sea_state_beaufort', 0, 12),
        'salinity': ('salinity_ppt', 0, 50.0 if function == 11 else 50.1),
        'visibility': ('visibility_nm', 0, 25.0 if function == 11 else 12.6),
    }
    weather = {label: fields[field] for field, (label, lower, upper) in limits.items()
               if field in fields and lower <= fields[field] <= upper}
    if function in (11, 31):
        for field, label in (('leveltrend', 'level_trend'), ('pressuretend', 'pressure_trend')):
            if fields.get(field) in (0, 1, 2):
                weather[label] = ('Steady', 'Falling', 'Rising')[fields[field]]
    if function == 31:
        precipitation = {1: 'Rain', 2: 'Thunderstorm', 3: 'Freezing rain', 4: 'Mixed/ice', 5: 'Snow'}
        if fields.get('preciptype') in precipitation:
            weather['precipitation'] = precipitation[fields['preciptype']]
        if fields.get('ice') in (0, 1):
            weather['ice'] = bool(fields['ice'])
    if function in (21, 31):
        if 'visibility_nm' in weather:
            weather['visibility_exceeded'] = bool(fields.get('vislimit') or fields.get('visgreater'))
        conditions = ('Clear', 'Cloudy', 'Rain', 'Fog', 'Snow', 'Typhoon or hurricane', 'Monsoon', 'Thunderstorm')
        if function == 21 and 0 <= fields.get('weather', 8) < len(conditions):
            weather['conditions'] = conditions[fields['weather']]
        if fields.get('pressure') in (799, 1201):
            weather['pressure_limit_hpa'] = '≤799' if fields['pressure'] == 799 else '≥1201'
        limits_reached = [label for field, (label, _, upper) in limits.items()
                          if upper in (126, 25.1, 50.1) and fields.get(field) == upper]
        if limits_reached:
            weather['lower_bounds'] = limits_reached
    return weather


def wmo_ship(data: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Read the 304-bit WMO variant of IMO SN.1/Circ.289 table 10.2."""
    observation: dict[str, Any] = {}
    weather: dict[str, Any] = {}

    def raw(start: int, width: int) -> int:
        return int(data[start:start + width], 2)

    for key, start, width, lower, upper, scale, offset in (
        ('longitude', 1, 16, 0, 36000, 0.01, -180), ('latitude', 17, 15, 0, 18000, 0.01, -90),
        ('month', 32, 4, 1, 12, 1, 0), ('day', 36, 6, 1, 31, 1, 0), ('hour', 42, 5, 0, 23, 1, 0),
        ('minute', 47, 3, 0, 5, 10, 0), ('course_deg', 50, 7, 1, 72, 5, 0),
        ('speed_mps', 57, 5, 0, 30, 0.5, 0), ('heading_deg', 62, 7, 1, 72, 5, 0),
    ):
        value = raw(start, width)
        if lower <= value <= upper:
            observation[key] = round(value * scale + offset, 2)
    if raw(50, 7) == 0:
        observation['stopped'] = True
    if raw(57, 5) == 30:
        observation['speed_lower_bound'] = True
    for key, start, width, upper in (
        ('pressure_tendency_code', 90, 4, 8), ('humidity_percent', 149, 7, 100),
        ('present_weather_code', 171, 9, 510), ('past_weather_1_code', 180, 5, 30),
        ('past_weather_2_code', 185, 5, 30), ('low_cloud_amount_code', 194, 4, 14),
        ('low_cloud_type_code', 198, 6, 62), ('middle_cloud_type_code', 204, 6, 62),
        ('high_cloud_type_code', 210, 6, 62), ('wave_seconds', 223, 5, 30),
        ('swell_seconds', 240, 5, 30), ('swell_2_seconds', 257, 5, 30),
        ('ice_deposit_cm', 268, 7, 126), ('ice_accretion_rate_code', 275, 3, 6),
        ('ice_accretion_cause_code', 278, 3, 6), ('ice_concentration_code', 281, 5, 30),
        ('ice_type_code', 286, 4, 14), ('ice_situation_code', 290, 5, 30), ('ice_development_code', 295, 5, 30),
    ):
        value = raw(start, width)
        if value <= upper:
            weather[key] = value
    for key, start, width, degrees in (
        ('wind', 94, 7, 5), ('relative_wind', 109, 7, 5), ('gust', 132, 7, 5),
        ('swell', 234, 6, 10), ('swell_2', 251, 6, 10), ('ice_edge', 300, 4, 45),
    ):
        direction = raw(start, width) * degrees
        if 0 < direction <= 360:
            weather[key + '_deg'] = direction
        elif direction == 0 and key != 'ice_edge':
            weather[key + '_calm'] = True
    for key, start, width, upper, factor, shift in (
        ('pressure_hpa', 69, 11, 2000, 0.1, 900), ('pressure_change_hpa', 80, 10, 1000, 0.1, -50),
        ('wind_knots', 101, 8, 254, 1800 / 1852, 0), ('relative_wind_mps', 116, 8, 254, 0.5, 0),
        ('gust_knots', 124, 8, 254, 1800 / 1852, 0), ('air_celsius', 139, 10, 1000, 0.1, -50.15),
        ('water_celsius', 156, 9, 500, 0.1, -5.15), ('cloud_cover_percent', 190, 4, 10, 10, 0),
        ('wave_metres', 228, 6, 60, 0.5, 0), ('swell_metres', 245, 6, 60, 0.5, 0),
        ('swell_2_metres', 262, 6, 60, 0.5, 0),
    ):
        value = raw(start, width)
        if value <= upper:
            weather[key] = round(value * factor + shift, 2)
    visibility, height = raw(165, 6), raw(216, 7)
    if visibility <= 62:
        weather['visibility_nm'] = round(visibility ** 2 * 13.073 / 1852, 2)
    if height <= 125:
        weather['cloud_base_metres'] = round(height ** 2 * 0.16, 2)
    elif height == 126:
        weather['cloud_base_over_2500_metres'] = True
    return weather, observation


def weather_summary(weather: dict[str, Any]) -> str:
    parts = [weather['conditions']] if 'conditions' in weather else []
    if weather.get('ice'):
        parts.append('Ice reported')
    if 'precipitation' in weather:
        parts.append(weather['precipitation'])
    for key, label, unit in (('wind_knots', 'Wind', 'kt'), ('gust_knots', 'Gust', 'kt'),
                             ('wave_metres', 'Waves', 'm'), ('current_knots', 'Current', 'kt'),
                             ('level_metres', 'Level', 'm'), ('visibility_nm', 'Visibility', 'NM'),
                             ('air_celsius', 'Air', '°C'), ('water_celsius', 'Water', '°C'),
                             ('pressure_hpa', 'Pressure', 'hPa'), ('humidity_percent', 'Humidity', '%'),
                             ('swell_metres', 'Swell', 'm')):
        if key in weather:
            limit = '≥' if key in weather.get('lower_bounds', []) else ''
            if key == 'visibility_nm' and weather.get('visibility_exceeded'):
                limit = '>'
            parts.append(f'{label} {limit}{weather[key]:g}\u00a0{unit}')
    return ' · '.join(parts) or ('Marine weather' if weather else 'Marine weather · no readings available')
