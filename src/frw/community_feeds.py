"""Opt-in open community ADS-B relay presets and AIS-catcher GeoJSON helpers."""
from __future__ import annotations

from typing import Any

COMMUNITY_ADSB_PRESETS: tuple[dict[str, Any], ...] = (
    {
        'id': 'adsb-lol',
        'name': 'adsb.lol',
        'protocol': 'beast_tcp',
        'host': 'in.adsb.lol',
        'port': 30004,
        'enabled_by_default': False,
        'description': 'Unfiltered community ADS-B feed (requires explicit opt-in and local Beast output).',
        'url': 'https://www.adsb.lol/',
    },
    {
        'id': 'adsb-fi',
        'name': 'adsb.fi',
        'protocol': 'beast_tcp',
        'host': 'feed.adsb.fi',
        'port': 30004,
        'enabled_by_default': False,
        'description': 'Community ADS-B Beast TCP feed (requires explicit opt-in).',
        'url': 'https://adsb.fi/',
    },
    {
        'id': 'airplanes-live',
        'name': 'airplanes.live',
        'protocol': 'beast_tcp',
        'host': 'feed.airplanes.live',
        'port': 30004,
        'enabled_by_default': False,
        'description': 'Community unfiltered ADS-B feed (requires explicit opt-in).',
        'url': 'https://airplanes.live/',
    },
)


def aiscatcher_geojson_endpoint(host: str, port: int) -> dict[str, Any]:
    """Validate and describe a local AIS-catcher GeoJSON HTTP/TCP bridge endpoint."""
    cleaned = str(host or '').strip()
    if not cleaned or any(ch.isspace() for ch in cleaned):
        raise ValueError('Enter a valid AIS-catcher host.')
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('Enter a TCP port between 1 and 65535.')
    return {'host': cleaned, 'port': port, 'mode': 'geojson', 'cli_hint': f'-N {port} geojson on'}
