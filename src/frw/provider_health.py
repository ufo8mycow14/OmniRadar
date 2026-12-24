"""Unified provider health, single-SDR Airframes clarity, and USB fault summary."""
from __future__ import annotations

from typing import Any

AIRFRAMES_EXCLUSION_NOTE = (
    'Airframes does not ingest 1090 MHz ADS-B or 978 MHz UAT directly. '
    'Keep your primary SDR dedicated to ADS-B and assign a separate VHF tuner '
    'or external JSON relay for ACARS/VDL2/HFDL/AIS.'
)


def build_provider_health(status: dict[str, Any]) -> dict[str, Any]:
    """Build a read-only, secret-free provider health snapshot for UI/diagnostics."""
    providers: list[dict[str, Any]] = []
    feeder = status.get('feeder') or {}
    if isinstance(feeder, dict):
        providers.append({
            'id': 'flightradar24',
            'label': 'Flightradar24',
            'state': str(feeder.get('state') or 'stopped'),
            'mlat_active': bool(feeder.get('monitor', {}).get('mlat_problem') == '') if isinstance(feeder.get('monitor'), dict) else False,
        })
    pf = status.get('planefinder') or {}
    if isinstance(pf, dict):
        providers.append({
            'id': 'planefinder',
            'label': 'Plane Finder',
            'state': str(pf.get('state') or 'disabled'),
            'last_status': pf.get('last_http_status'),
        })
    af = status.get('airframes') or {}
    if isinstance(af, dict):
        sharing = af.get('sharing') or {}
        quota = (af.get('status') or {}).get('api_quota') if isinstance(af.get('status'), dict) else None
        providers.append({
            'id': 'airframes',
            'label': 'Airframes',
            'state': str(sharing.get('state') or 'stopped') if isinstance(sharing, dict) else 'stopped',
            'quota': quota if isinstance(quota, dict) else None,
            'note': AIRFRAMES_EXCLUSION_NOTE,
        })
    log_lines = status.get('log') or []
    usb_faults = sum(
        1 for entry in log_lines
        if isinstance(entry, dict) and '433' in str(entry.get('message') or '')
    )
    return {
        'providers': providers,
        'usb_error_433_count': usb_faults,
        'single_sdr_note': AIRFRAMES_EXCLUSION_NOTE,
    }
