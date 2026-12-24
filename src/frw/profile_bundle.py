"""Portable OmniRadar profile export/import excluding machine-bound secrets."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import tempfile
from typing import Any
import zipfile

CONFIG_FILES = (
    'settings.json',
    'ui-state.ini',
    'features.json',
    'airframes-settings.json',
    'planefinder-settings.json',
    'airport-paths-ui.json',
    'waypoints.json',
)
SECRET_FILES_CHECKLIST = (
    ('sharing-key.dpapi', 'Flightradar24 feeder sharing key'),
    ('planefinder-sharecode.dpapi', 'Plane Finder receiver share code'),
    ('airframes-settings.json', 'Airframes optional API key (re-enter if configured)'),
    ('features.json', 'Alert SMTP / webhook secrets (re-enter if configured)'),
    ('marine.dpapi', 'Marine contributor / aprs.fi secrets'),
)
_EXCLUDED_SUFFIXES = frozenset({'.dpapi', '.key', '.pem', '.log'})


def export_profile_bundle(profile_dir: Path | str, output_zip: Path | str,
                          *, include_history: bool = True) -> dict[str, Any]:
    """Export non-secret preferences and an optional consistent SQLite backup."""
    profile = Path(profile_dir)
    target = Path(output_zip)
    target.parent.mkdir(parents=True, exist_ok=True)
    exported: list[str] = []
    excluded_secrets: list[str] = []

    with tempfile.TemporaryDirectory(prefix='omniradar-export-') as td:
        tmp_zip = Path(td) / 'bundle.zip'
        with zipfile.ZipFile(tmp_zip, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for name in CONFIG_FILES:
                src = profile / name
                if src.is_file():
                    zf.write(src, f'profile/{name}')
                    exported.append(name)
            if include_history:
                db = profile / 'airspace.sqlite3'
                if db.is_file():
                    snap = Path(td) / 'airspace.sqlite3'
                    src_con = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
                    dst_con = sqlite3.connect(snap)
                    try:
                        src_con.backup(dst_con)
                        dst_con.commit()
                    finally:
                        dst_con.close()
                        src_con.close()
                    zf.write(snap, 'profile/airspace.sqlite3')
                    exported.append('airspace.sqlite3')
            for filename, label in SECRET_FILES_CHECKLIST:
                if (profile / filename).is_file():
                    excluded_secrets.append(f'{filename}: {label}')
            checklist = [
                'OmniRadar Portable Profile Bundle',
                'Machine-bound credentials (.dpapi/.key/.pem) are intentionally excluded.',
                '',
                'Re-enter on destination machine if used:',
                *(f'- {item}' for item in (excluded_secrets or ['(none detected)'])),
            ]
            zf.writestr('credentials-checklist.txt', '\n'.join(checklist) + '\n')
            manifest = {'schema_version': 1, 'files': exported, 'excluded_secrets_count': len(excluded_secrets)}
            zf.writestr('manifest.json', json.dumps(manifest, indent=2) + '\n')
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_zip.replace(target)
    return {'bundle': str(target), 'files': exported, 'excluded_secrets': excluded_secrets}


def import_profile_bundle(bundle_zip: Path | str, destination_dir: Path | str,
                          *, overwrite: bool = False) -> dict[str, Any]:
    """Validate and restore non-secret files from an OmniRadar portable bundle."""
    archive_path = Path(bundle_zip)
    dest = Path(destination_dir)
    dest.mkdir(parents=True, exist_ok=True)
    allowed = set(CONFIG_FILES) | {'airspace.sqlite3'}
    restored: list[str] = []
    skipped: list[str] = []
    with zipfile.ZipFile(archive_path, 'r') as zf:
        for info in zf.infolist():
            name = info.filename
            if not name.startswith('profile/') or '..' in name or name.endswith('/'):
                continue
            rel = name.removeprefix('profile/')
            if rel not in allowed or Path(rel).suffix.lower() in _EXCLUDED_SUFFIXES:
                raise ValueError(f'Bundle contains disallowed entry: {name}')
            target = dest / rel
            if target.exists() and not overwrite:
                skipped.append(rel)
                continue
            temp = target.with_name(f'.{rel}.import.tmp')
            temp.write_bytes(zf.read(info))
            temp.replace(target)
            restored.append(rel)
    return {'destination': str(dest), 'restored': restored, 'skipped': skipped}
