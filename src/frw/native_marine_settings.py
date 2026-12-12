"""Partner-specific AIS output and contributor input controls."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QScrollArea, QSpinBox, QTabBar, QVBoxLayout, QWidget)
from shiboken6 import isValid

from .ais_community import NAME as COMMUNITY
from .aprs_ais import NAME as APRS


ResultHandler = Callable[[dict[str, Any] | None, str | None], None]
Dispatcher = Callable[[str, dict[str, Any] | None, ResultHandler], None]


def _label(text: str = '') -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


class _CommunitySettings(QWidget):
    def __init__(self, bounds: Callable[[], Iterable[float]] | None) -> None:
        super().__init__()
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.addRow(_label('AIS-catcher community · display only'))
        form.addRow(_label('Use the approved API key, not the station sharing code. Choose either an area up to 4° on each side or up to 100 comma-separated MMSIs. Only this filter goes to AIS-catcher.'))
        access = QLabel('<a style="color:#9fd1ff" href="https://www.aiscatcher.org/community-api">Contributor access and limits</a>')
        access.setOpenExternalLinks(True)
        access.setMinimumHeight(44)
        form.addRow(access)
        self.approved = QCheckBox('I have approved no-cost contributor access')
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setMaxLength(1024)
        self.clear_key = QCheckBox('Remove the saved key')
        self.bounds = QLineEdit()
        self.bounds.setPlaceholderText('north,south,west,east')
        use_map = QPushButton('Use map bounds')
        use_map.setEnabled(bounds is not None)
        if bounds is not None:
            use_map.clicked.connect(lambda: self.bounds.setText(','.join(map(str, bounds()))))
        self.mmsi = QLineEdit()
        self.mmsi.setMaxLength(999)
        self.mmsi.setPlaceholderText('Nine-digit MMSIs')
        self.age = QSpinBox()
        self.age.setRange(1, 10)
        self.interval = QSpinBox()
        self.interval.setRange(120, 86400)
        self.voyage = QCheckBox('Include voyage and identity details')
        self.auto = QCheckBox('Request automatically while running')
        form.addRow(self.approved)
        form.addRow('AIS-catcher API key', self.key)
        form.addRow(self.clear_key)
        form.addRow('Bounds', self.bounds)
        form.addRow(use_map)
        form.addRow('MMSIs', self.mmsi)
        form.addRow('Maximum age (minutes)', self.age)
        form.addRow('Refresh interval (seconds)', self.interval)
        form.addRow(self.voyage)
        form.addRow(self.auto)
        form.addRow(_label('One page of up to 100 reports per request, at most 30 per hour. Enable automatic requests on both tabs to alternate eligible providers. Each uses its own filters and interval.'))

    def load(self, settings: dict[str, Any]) -> None:
        self.key.clear()
        self.key.setPlaceholderText('Saved · leave blank to keep' if settings.get('has_key') else 'No key saved')
        self.clear_key.setChecked(False)
        self.approved.setChecked(settings.get('approved', False))
        self.bounds.setText(settings.get('bounds', ''))
        self.mmsi.setText(settings.get('mmsi', ''))
        self.age.setValue(settings.get('max_age_minutes', 10))
        self.interval.setValue(settings.get('interval_seconds', 300))
        self.voyage.setChecked(settings.get('voyage', True))
        self.auto.setChecked(settings.get('automatic', False))

    def changes(self) -> dict[str, Any]:
        remove = self.clear_key.isChecked()
        fields: dict[str, Any] = dict(bounds=self.bounds.text().strip(), mmsi=self.mmsi.text().strip(),
                                      approved=not remove and self.approved.isChecked(), max_age_minutes=self.age.value(),
                                      interval_seconds=self.interval.value(), automatic=not remove and self.auto.isChecked(),
                                      voyage=self.voyage.isChecked())
        if remove or self.key.text():
            fields['api_key'] = '' if remove else self.key.text()
        return fields


class _AprsSettings(QWidget):
    def __init__(self) -> None:
        super().__init__()
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.addRow(_label('aprs.fi · JSON AIS over HTTPS'))
        form.addRow(_label('Share your station name, vessel MMSIs, positions and motion with aprs.fi for public display. No safety text, GPS or own-vessel reports. Choose HTTPS or an assigned UDP relay, not both.'))
        self.status = _label()
        form.addRow(self.status)
        self.source = QComboBox()
        self.source.setPlaceholderText('Select a local AIS receiver')
        self.station = QLineEdit()
        self.station.setPlaceholderText('Letters, digits, - or _')
        self.station.setMaxLength(24)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setMaxLength(128)
        self.clear_password = QCheckBox('Remove saved password and stop HTTPS')
        self.interval = QSpinBox()
        self.interval.setRange(60, 300)
        self.voyage = QCheckBox('Also share vessel identity and voyage (Type 5)')
        self.enabled = QCheckBox('Send by HTTPS when radio sources run')
        form.addRow('Serial AIS receiver', self.source)
        form.addRow('Public station name', self.station)
        form.addRow('Posting interval (seconds)', self.interval)
        form.addRow(_label('Use only the AIS upload password from aprs.fi, not your login or a URL. Closing Settings discards unsaved HTTPS edits.'))
        form.addRow('AIS upload password', self.password)
        form.addRow(self.clear_password)
        form.addRow(self.voyage)
        form.addRow(self.enabled)
        self.clear_password.toggled.connect(self._remove)

    def _remove(self, remove: bool) -> None:
        self.password.setDisabled(remove)
        self.enabled.setDisabled(remove)
        if remove:
            self.password.clear()
            self.enabled.setChecked(False)

    def show_status(self, settings: dict[str, Any]) -> None:
        state = 'Running' if settings.get('running') else 'Not running'
        self.status.setText(f"{state} · Pending {settings.get('pending', 0)} · Posted {settings.get('posted', 0)} · "
                            f"Failed {settings.get('failed', 0)} · Dropped {settings.get('dropped', 0)}. "
                            f"{settings.get('status', '')} HTTP success does not confirm acceptance.")

    def load(self, settings: dict[str, Any]) -> None:
        self.password.clear()
        self.password.setPlaceholderText('Saved · leave blank to keep' if settings.get('has_password') else 'No password saved')
        self.clear_password.setChecked(False)
        self.station.setText(settings.get('station', ''))
        self.source.setCurrentIndex(self.source.findData(settings.get('source', '')))
        self.interval.setValue(settings.get('interval_seconds', 60))
        self.voyage.setChecked(settings.get('voyage', False))
        self.enabled.setChecked(settings.get('enabled', False))
        self.show_status(settings)

    def changes(self) -> dict[str, Any]:
        remove = self.clear_password.isChecked()
        fields: dict[str, Any] = dict(enabled=not remove and self.enabled.isChecked(), source=self.source.currentData() or '',
                                      station=self.station.text().strip(), interval_seconds=self.interval.value(),
                                      voyage=self.voyage.isChecked())
        if remove or self.password.text():
            fields['password'] = '' if remove else self.password.text()
        return fields


class MarineSettings(QWidget):
    def __init__(self, invoke: Dispatcher, bounds: Callable[[], Iterable[float]] | None,
                 profiles: list[dict[str, Any]] | None, parent: QWidget) -> None:
        super().__init__(parent)
        self.invoke = invoke
        self.setWindowTitle('Shipping · connections')
        self.saved: dict[str, Any] = {}
        self.drafts: dict[str, dict[str, Any]] = {}
        self.current = ''
        self.pending_partner = ''
        self.started = profiles is not None
        self.poll = QTimer(self)
        self.poll.setSingleShot(True)
        self.poll.timeout.connect(self._check_request)
        self.polls_remaining = 0
        layout = QVBoxLayout(self)
        self.sites = QTabBar()
        self.sites.setAccessibleName('Marine sharing partners')
        self.sites.setUsesScrollButtons(True)
        self.sites.setExpanding(False)
        self.sites.setElideMode(Qt.TextElideMode.ElideNone)
        layout.addWidget(self.sites)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.body = QWidget()
        scroll.setWidget(self.body)
        layout.addWidget(scroll)
        form = QFormLayout(self.body)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.addRow(_label('Stop radio sources before editing. Save each partner separately.'))
        self.partner = QComboBox()
        self.note = _label()
        self.source = QComboBox()
        self.aprs = _AprsSettings()
        self._sources(profiles or [])
        self.host = QLineEdit()
        self.port = QSpinBox()
        self.port.setRange(0, 65535)
        self.port.setSpecialValueText('Not assigned')
        self.enable = QCheckBox('Send to this assigned UDP destination')
        form.addRow('Jump to partner', self.partner)
        form.addRow(self.aprs)
        self.aprs.hide()
        form.addRow(_label('Assigned UDP relay · unencrypted'))
        form.addRow(_label('Use only a destination assigned to you. UDP sends local AIVDM reports, including safety text, when radio sources run. GPS and own-vessel reports stay local.'))
        form.addRow(self.note)
        form.addRow('Serial AIS source', self.source)
        form.addRow('Host', self.host)
        form.addRow('UDP port', self.port)
        form.addRow(self.enable)
        self.hub = QWidget()
        form.addRow(self.hub)
        self.community = _CommunitySettings(bounds)
        form.addRow(self.community)
        self.community.hide()
        form = QFormLayout(self.hub)
        form.setContentsMargins(0, 0, 0, 0)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.addRow(_label('AISHub · display only'))
        form.addRow(_label('Save a contributor key and choose an area or vessel list. Position requests send these filters to AISHub. Enter up to 20 comma-separated numbers in each list.'))
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.clear_key = QCheckBox('Remove the saved key')
        self.bounds = QLineEdit()
        self.bounds.setPlaceholderText('north,south,west,east')
        use_map = QPushButton('Use map bounds')
        use_map.setEnabled(bounds is not None)
        if bounds is not None:
            use_map.clicked.connect(lambda: self.bounds.setText(','.join(map(str, bounds()))))
        self.identities = QLineEdit()
        self.identities.setMaxLength(199)
        self.identities.setPlaceholderText('Nine-digit MMSIs')
        self.imo = QLineEdit()
        self.imo.setMaxLength(159)
        self.imo.setPlaceholderText('Seven-digit IMO numbers')
        self.max_age = QSpinBox()
        self.max_age.setRange(1, 10)
        self.interval = QSpinBox()
        self.interval.setRange(60, 86400)
        self.voyage = QCheckBox('Include voyage and identity details')
        self.auto = QCheckBox('Request automatically while the app runs')
        form.addRow('AISHub API key', self.key)
        form.addRow(self.clear_key)
        form.addRow('Bounds', self.bounds)
        form.addRow(use_map)
        form.addRow('MMSIs', self.identities)
        form.addRow('IMO numbers', self.imo)
        form.addRow('Maximum age (minutes)', self.max_age)
        form.addRow('Refresh interval (seconds)', self.interval)
        form.addRow(self.voyage)
        form.addRow(self.auto)
        form.addRow(_label('Enable automatic requests here and on AIS-catcher to alternate eligible providers. Each uses its own filters and interval.'))
        self.station_id = QLineEdit()
        self.station_id.setPlaceholderText('Numeric AISHub station ID')
        self.check_station = QPushButton('Check station')
        self.check_station.clicked.connect(self._station)
        form.addRow(_label('Check station sends only the ID and saved key, not the position filters. The ID is not saved. Both requests share the one-minute limit.'))
        form.addRow('Station ID', self.station_id)
        form.addRow(self.check_station)
        self.status = _label('Reading settings…')
        layout.addWidget(self.status)
        controls = QHBoxLayout()
        self.save = QPushButton('Save')
        self.save.setObjectName('primaryButton')
        self.request = QPushButton('Get positions')
        self.request.setToolTip('Request positions using the saved AISHub filters')
        self.reload = QPushButton('Discard edits')
        self.reload.setToolTip('Discard draft changes and reload all saved shipping settings')
        for button in (self.save, self.request, self.reload):
            button.setAutoDefault(False)
            controls.addWidget(button)
        layout.addLayout(controls)
        self.partner.currentIndexChanged.connect(self.sites.setCurrentIndex)
        self.sites.currentChanged.connect(self._switch)
        self.save.clicked.connect(self._save)
        self.request.clicked.connect(self._positions)
        self.reload.clicked.connect(self._load)
        self._enable(False)
        if self.started:
            self._call('/api/marine/settings', None)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if not self.started:
            self._load()

    def _sources(self, profiles: list[dict[str, Any]]) -> None:
        self.source.clear()
        self.aprs.source.clear()
        for profile in profiles:
            if profile['source'] == 'serial' and profile['enabled'] and profile.get('protocol', 'ais') == 'ais':
                self.source.addItem(profile['name'], profile['id'])
                self.aprs.source.addItem(profile['name'], profile['id'])

    def discard_aprs_draft(self) -> None:
        self.aprs.load(self.saved.get('aprs', {}))

    def _load(self) -> None:
        self.started = True
        self._enable(False)
        self.reload.setEnabled(False)
        self.status.setText('Reading AIS sources…')
        self.discard_aprs_draft()

        def received(feed: dict[str, Any] | None, error: str | None) -> None:
            if not isValid(self):
                return
            if error or feed is None:
                self.status.setText(error or 'AIS sources unavailable.')
                self.reload.setEnabled(True)
                return
            self._sources(feed['profiles'])
            self.saved = {}
            self.drafts.clear()
            self.key.clear()
            self.community.key.clear()
            self.station_id.clear()
            self._call('/api/marine/settings', None)

        self.invoke('/api/marine', None, received)

    def _target(self) -> dict[str, Any]:
        return dict(host=self.host.text().strip(), port=self.port.value(),
                    source=self.source.currentData(), enabled=self.enable.isChecked())

    def _switch(self, index: int) -> None:
        if self.current:
            self.drafts[self.current] = self._target()
        self.partner.setCurrentIndex(index)
        self._selected()

    def select_partner(self, name: str) -> None:
        if self.sites.isEnabled():
            self.partner.setCurrentText(name)
        else:
            self.pending_partner = name

    def _selected(self) -> None:
        name = self.partner.currentText()
        self.current = name
        self.hub.setVisible(name == 'AISHub')
        self.community.setVisible(name == COMMUNITY)
        self.aprs.setVisible(name == APRS)
        self.request.setVisible(name in ('AISHub', COMMUNITY, APRS))
        self._request_state(not self.saved.get('blocked', True))
        self.save.setText('Save partner')
        self.save.setAccessibleName('Save ' + name)
        target = self.drafts.get(name, self.saved['destinations'].get(name, {}))
        counts = self.saved['counts'].get(name, {})
        self.note.setText(self.saved['partners'][name] + f" Sent: {counts.get('sent', 0)} · Failed: {counts.get('failed', 0)} · Dropped: {counts.get('dropped', 0)}. UDP delivery is not confirmed.")
        self.host.setText(target.get('host', ''))
        self.port.setValue(target.get('port', 0))
        self.source.setCurrentIndex(self.source.findData(target['source']) if target else 0)
        self.enable.setChecked(target.get('enabled', False))

    def _save(self) -> None:
        targets = self.saved['destinations'].copy()
        name = self.current
        if self.host.text().strip() or self.enable.isChecked():
            targets[name] = self._target()
        else:
            targets.pop(name, None)
        patch = dict(destinations=targets, revision=self.saved['revision'])
        if name == 'AISHub':
            patch.update(bounds=self.bounds.text().strip(), mmsi=self.identities.text().strip(),
                         imo=self.imo.text().strip(), max_age_minutes=self.max_age.value(),
                         interval_seconds=self.interval.value(), automatic=self.auto.isChecked(), voyage=self.voyage.isChecked())
            if self.clear_key.isChecked() or self.key.text():
                patch['api_key'] = '' if self.clear_key.isChecked() else self.key.text()
        elif name == COMMUNITY:
            patch['catcher'] = self.community.changes()
        elif name == APRS:
            patch['aprs'] = self.aprs.changes()
        self._call('/api/marine/settings', patch)

    def _enable(self, enabled: bool) -> None:
        self.sites.setEnabled(enabled)
        self.body.setEnabled(enabled)
        self.save.setEnabled(enabled)
        self._request_state(enabled)
        self.check_station.setEnabled(enabled and bool(self.saved.get('has_key')))

    def _request_state(self, enabled: bool) -> None:
        self.request.setText('Refresh status' if self.current == APRS else 'Get positions')
        if self.current == APRS:
            self.request.setToolTip('Read the local uploader counters without contacting aprs.fi')
            self.request.setEnabled(enabled)
            return
        settings = self.saved.get('catcher', {}) if self.current == COMMUNITY else self.saved
        self.request.setToolTip(f'Request positions using the saved {self.current} filters')
        self.request.setEnabled(enabled and bool(settings.get('has_key')) and
                                any(settings.get(key) for key in ('bounds', 'mmsi', 'imo')))

    def _positions(self) -> None:
        if self.current == APRS:
            self._call('/api/marine/settings', None, status_only=True)
        else:
            self._call('/api/marine/refresh', {'provider': COMMUNITY} if self.current == COMMUNITY else {})

    def _station(self) -> None:
        identity = self.station_id.text().strip()
        if not identity:
            self.status.setText('Enter your AISHub station ID first.')
            self.station_id.setFocus()
            return
        self._call('/api/marine/refresh', {'station_id': identity})

    def _call(self, path: str, data: dict[str, Any] | None, *, status_only: bool = False) -> None:
        self._enable(False)
        self.reload.setEnabled(False)
        self.refreshing = path == '/api/marine/refresh'
        self.status_only = status_only
        self.polls_remaining = 30
        self.invoke(path, data, self._result)

    def _check_request(self) -> None:
        self.invoke('/api/marine/settings', None, self._result)

    def _result(self, value: dict[str, Any] | None, error: str | None) -> None:
        if not isValid(self):
            return
        if self.refreshing and value and value.get('request_pending') and not error and self.polls_remaining:
            self.status.setText(value['message'])
            self.polls_remaining -= 1
            self.poll.start(500)
            return
        self.reload.setEnabled(True)
        if error or value is None:
            self.status.setText(error or 'Shipping settings unavailable.')
            self._enable(bool(self.saved) and not self.saved['blocked'])
            return
        self.status.setText(value['message'] + (' · Automatic balancing on' if value.get('balanced') else ''))
        if self.refreshing or self.status_only:
            if self.status_only:
                self.aprs.show_status(value.get('aprs', {}))
            elif value.get('request_pending'):
                self.status.setText('The provider is still working. Check the Ships panel for the result.')
            if value['blocked']:
                self.saved['blocked'] = True
            self._enable(not value['blocked'])
            return
        initial = not self.saved
        self.saved = value
        self._enable(not value['blocked'])
        if not self.partner.count():
            self.partner.addItems(list(value['partners']))
            for name in value['partners']:
                self.sites.addTab(name)
        self.drafts.pop(self.current, None)
        self._selected()
        if self.pending_partner and not value['blocked']:
            self.select_partner(self.pending_partner)
            self.pending_partner = ''
        if initial or self.current == COMMUNITY:
            self.community.load(value.get('catcher', {}))
        if initial or self.current == APRS:
            self.discard_aprs_draft()
        if not initial and self.current != 'AISHub':
            return
        self.key.clear()
        self.key.setPlaceholderText('Saved · leave blank to keep' if value['has_key'] else 'No key saved')
        self.clear_key.setChecked(False)
        self.bounds.setText(value['bounds'])
        self.identities.setText(value['mmsi'])
        self.imo.setText(value['imo'])
        self.max_age.setValue(value['max_age_minutes'])
        self.interval.setValue(value['interval_seconds'])
        self.auto.setChecked(value['automatic'])
        self.voyage.setChecked(value['voyage'])
