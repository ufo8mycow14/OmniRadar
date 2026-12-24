"""Airframes account settings and lifecycle of the station's additional radios."""
from __future__ import annotations

import base64
import json
import os
import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TYPE_CHECKING

from .airframes_lookup import AirframesLookup
from .airframes_quota import AirframesQuota
from .config import ConfigError, protect
from .marine_exchange import MarineExchange
from .ship_panel import describe_tracks

if TYPE_CHECKING:
    from .radio_sources import DeviceInventory, Record


class AirframesService:
    def __init__(self, directory: Path | str, bundle: Path | str | None, *,
                 reserved_devices: Callable[[], Iterable[object]], device_inventory: Callable[[], DeviceInventory],
                 receiver_lock: threading.RLock, live_allowed: Callable[[], bool] = lambda: True,
                 ship_alert: Callable[[Record], None] | None = None,
                 station: Callable[[], tuple[float | None, float | None]] = lambda: (None, None)) -> None:
        from .airframes_catalog import AirframesCatalogClient
        from .airframes_upload import AirframesUpload
        from .radio_decoders import decoder_catalog, resolve_decoder, stable_backend_available
        from .radio_sources import RadioSources

        self._lock = threading.RLock()
        self._receiver_lock = receiver_lock
        self._path = Path(directory) / 'airframes-settings.json'
        self._key = ''
        self._sealed_key = ''
        self._revision = 0
        self.share_enabled = False
        self.lookup_enabled = True
        self.settings_error = ''
        try:
            try:
                contents = self._path.read_text(encoding='utf-8')
            except FileNotFoundError:
                contents = None
            if contents is not None:
                saved = json.loads(contents)
                if not isinstance(saved, dict):
                    raise ValueError('Invalid Airframes settings.')
                share_enabled = saved.get('share_enabled', False)
                lookup_enabled = saved.get('lookup_enabled', True)
                self._sealed_key = saved.get('protected_key', '')
                if (type(share_enabled) is not bool or type(lookup_enabled) is not bool
                        or not isinstance(self._sealed_key, str)):
                    raise ValueError('Invalid Airframes settings.')
                self.share_enabled = share_enabled
                self.lookup_enabled = lookup_enabled
                if self._sealed_key:
                    self._key = protect(base64.b64decode(self._sealed_key, validate=True), True).decode('ascii')
                    if not self._key or not AirframesLookup.valid_key(self._key):
                        raise ValueError('Invalid saved key.')
        except (OSError, ValueError, TypeError, AttributeError, RecursionError):
            self.settings_error = 'Airframes settings could not be read. Restore the settings file or explicitly replace or remove the API key.'
            self.share_enabled = self.lookup_enabled = False
            self._key = self._sealed_key = ''
        self.quota = AirframesQuota()
        self.lookup = AirframesLookup(self._key, enabled=self.lookup_enabled, opener=self.quota.open)
        self.catalog_client = AirframesCatalogClient(opener=self.quota)
        self.uploader = AirframesUpload()
        self.marine = MarineExchange(Path(directory), live_allowed=live_allowed)
        self.live_allowed = live_allowed
        self.station = station
        self.sources = RadioSources(directory, bundle=bundle, reserved_devices=reserved_devices,
                                    device_inventory=device_inventory,
                                    device_key_supported=lambda: stable_backend_available(bundle),
                                    decoder_catalog=decoder_catalog, decoder_resolver=resolve_decoder,
                                    marine_output=self._marine_output,
                                    ship_alert=lambda report: ship_alert(report) if ship_alert and self.live_allowed() else None,
                                    share=self.uploader.submit, sharing_enabled=lambda: self.share_enabled and self.live_allowed())

    def _marine_output(self, source: str, lines: tuple[str, ...]) -> None:
        if self.live_allowed():
            self.marine.submit(source, lines)

    def marine_status(self, selected: str = '') -> Record:
        if not self.live_allowed():
            return {'tracks': [], 'messages': [], 'fixes': [], 'profiles': [], 'active': 0, 'weather_card': None,
                    'provider': 'Shipping is paused during playback and practice.', 'remote': 0}
        feed = self.marine.overlay(self.sources.shipping(selected))
        describe_tracks(feed, self.station(), selected)
        return feed

    def configure_marine(self, changes: Record) -> Record:
        with self._lock:
            if self.sources.running:
                raise ConfigError('Stop radio sources before changing partner feeds.')
            profiles = self.sources.settings()['profiles']
            allowed = {row['id'] for row in profiles if row['enabled'] and row['protocol'] == 'ais'
                       and row['source'] == 'serial'}
            return self.marine.configure(changes, allowed)

    def _check_shared_sources(self, previous: object, proposed: object) -> None:
        settings = self.marine.settings()
        assigned = {target['source'] for target in (*settings['destinations'].values(), settings['aprs'])
                    if target['enabled']}
        if not assigned:
            return

        def ports(profiles: object) -> dict[str, object]:
            if not isinstance(profiles, list):
                raise ConfigError('Provide a list of radio sources.')
            return {item['id']: item.get('serial_port') for item in profiles
                    if isinstance(item, dict) and isinstance(item.get('id'), str) and item['id'] in assigned and item.get('enabled')
                    and item.get('protocol') == 'ais' and item.get('source') == 'serial'}

        before = ports(previous)
        if before.keys() != assigned or before != ports(proposed):
            raise ConfigError('Disable partner sharing in Shipping before changing or removing an assigned AIS source.')

    def preferences(self) -> dict[str, bool | int | str]:
        with self._lock:
            return {'share_enabled': self.share_enabled, 'lookup_enabled': self.lookup_enabled,
                    'has_api_key': bool(self._key), 'settings_error': self.settings_error,
                    'lookup_revision': self._revision}

    def selection_status(self) -> dict[str, bool | int]:
        with self._lock:
            return {'lookup_enabled': self.lookup_enabled,
                    'lookup_revision': self._revision, 'sources_running': self.sources.running,
                    'source_revision': self.sources.selection_revision}

    def _aircraft_feed(self, status: Record) -> str:
        from .radio_sources import AIRCRAFT_FEEDS
        profiles = [row for row in status['profiles'] if row['protocol'] in AIRCRAFT_FEEDS]
        if not profiles:
            return 'No aircraft feed. Add VDL2 or ACARS using a separate VHF radio or an existing decoder.'
        if not self.live_allowed():
            return 'Aircraft sharing is paused during playback or practice.'
        if not any(row['enabled'] for row in profiles):
            return 'Aircraft feed disabled. Scan for a free VHF radio or select a decoder, then edit the source to enable it and set a station ID.'
        if not self.share_enabled:
            return 'Aircraft sharing is off. Enable Airframes sharing and save the settings.'
        shared = [row for row in profiles if row['enabled'] and row['share']]
        if not shared:
            return 'Enable a radio source and select sharing in its profile.'
        if not status['running']:
            return 'Aircraft feed configured. Start radio sources when the receiver is available.'
        receiving = [row for row in shared if row['connected']]
        if not receiving:
            return 'Waiting for a decoder connection. Check Radio sources for input errors.'
        accepted = sum(row['accepted'] for row in receiving)
        if not accepted:
            return 'Waiting for live aircraft messages. Check the antenna and local channels.'
        return f'{accepted} aircraft reports decoded locally. Check your Airframes dashboard for station credit.'

    def snapshot(self) -> Record:
        from .radio_sources import MAX_MESSAGES
        status = self.sources.snapshot()
        reports = status['messages']
        for report in self.sources.marine_snapshot():
            if report.get('mmsi'):
                report.update(protocol='ais', profile_id=report.get('source_id', ''))
            reports.append(report)
        reports.sort(key=lambda report: report.get('received_at', 0))
        status['messages'] = reports[-MAX_MESSAGES:]
        status['aircraft_feed'] = self._aircraft_feed(status)
        status['api_quota'] = self.quota.snapshot() if self._key else None
        return {'status': status, 'sharing': self.uploader.snapshot()}

    def settings(self) -> Record:
        return {**self.sources.settings(), 'settings': self.preferences(), **self.snapshot()}

    def configure(self, changes: Record) -> Record:
        if not isinstance(changes, dict) or set(changes) - {'profiles', 'share_enabled', 'lookup_enabled', 'api_key'}:
            raise ConfigError('Unknown Airframes setting.')
        with self._lock:
            sharing = changes.get('share_enabled', self.share_enabled)
            lookup = changes.get('lookup_enabled', self.lookup_enabled)
            if type(sharing) is not bool or type(lookup) is not bool:
                raise ConfigError('Select a valid sharing and aircraft lookup setting.')
            key = changes.get('api_key', self._key)
            if not AirframesLookup.valid_key(key):
                raise ConfigError('Enter a valid Airframes API key.')
            if self.settings_error and 'api_key' not in changes and (sharing or lookup):
                raise ConfigError(self.settings_error)
            if self.sources.running and (sharing != self.share_enabled or
                                         'profiles' in changes and changes['profiles'] != self.sources.settings()['profiles']):
                raise ConfigError('Stop the radio sources before changing receiver profiles or station sharing.')
            sealed = self._sealed_key
            if 'api_key' in changes:
                sealed = base64.b64encode(protect(key.encode('ascii'))).decode('ascii') if key else ''
            settings_changed = (sharing, lookup, sealed) != (self.share_enabled, self.lookup_enabled, self._sealed_key)
            previous_profiles = self.sources.settings()['profiles'] if 'profiles' in changes else None
            if previous_profiles is not None and previous_profiles != changes['profiles']:
                self._check_shared_sources(previous_profiles, changes['profiles'])
                self.sources.configure(changes['profiles'])
            if settings_changed or (self.settings_error and 'api_key' in changes):
                saved = {'share_enabled': sharing, 'lookup_enabled': lookup, 'protected_key': sealed}
                temp = self._path.with_suffix('.tmp')
                try:
                    temp.write_text(json.dumps(saved), encoding='utf-8')
                    os.replace(temp, self._path)
                except OSError:
                    if previous_profiles is not None and previous_profiles != changes['profiles']:
                        self.sources.configure(previous_profiles)
                    raise
                finally:
                    temp.unlink(missing_ok=True)
                if (lookup, key) != (self.lookup_enabled, self._key):
                    self._revision += 1
                if key != self._key:
                    self.quota.reset()
                self._sealed_key, self._key = sealed, key
                self.lookup_enabled, self.share_enabled = lookup, sharing
                self.settings_error = ''
                self.lookup.configure(key, enabled=lookup)
        return self.settings()

    def query(self, operation: str, params: Record) -> Record:
        with self._lock:
            key, revision = self._key, self._revision
        result = self.catalog_client.query(operation, params, key)
        with self._lock:
            if revision != self._revision:
                return {'state': 'error', 'message': 'The Airframes account settings changed.'}
        return result

    def start(self) -> Record:
        with self._receiver_lock, self._lock:
            if self.share_enabled and self.live_allowed():
                self.uploader.start()
            try:
                if self.live_allowed():
                    self.marine.start()
                self.sources.start()
            except Exception:
                if not self.sources.running:
                    self.marine.stop()
                    self.uploader.stop()
                raise
        return self.snapshot()

    def stop(self) -> Record:
        with self._receiver_lock, self._lock:
            try:
                self.sources.stop()
            finally:
                try:
                    self.marine.stop()
                finally:
                    self.uploader.stop()
        return self.snapshot()
