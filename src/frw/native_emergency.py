"""Worldwide response aircraft monitor. Never writes to the receiver or its feeds."""
from __future__ import annotations

from pathlib import Path
import time
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout,
                               QLabel, QPlainTextEdit, QPushButton, QTabWidget, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from .activity import quiet_now
from .aircraft_symbols import FIREFIGHTING_ROLES, SERVICE_ROLES
from .display import emergency_text
from .emergency_aviation import (
    FILTERS, Row, classify, matches_service, parse_register_csv_or_json, registry, supplements, tail,
)
from .native_map import _position

if TYPE_CHECKING:
    from .desktop import OmniRadarWindow


def table(labels: list[str]) -> QTableWidget:
    widget = QTableWidget(0, len(labels))
    widget.setHorizontalHeaderLabels(labels)
    widget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    widget.horizontalHeader().setStretchLastSection(True)
    widget.setAccessibleName(' · '.join(labels))
    return widget


def populate(widget: QTableWidget, rows: list[list[str]]) -> None:
    widget.setRowCount(len(rows))
    for index, values in enumerate(rows):
        for column, value in enumerate(values):
            item = widget.item(index, column)
            if item is None:
                item = QTableWidgetItem()
                widget.setItem(index, column, item)
            if item.text() != value:
                item.setText(value)
                item.setToolTip(value)
    widget.resizeColumnsToContents()


def description(row: Row) -> str:
    service = FILTERS.get(row.get('service_role') or '', '') if row.get('service_role') else ''
    return ' · '.join(filter(None, (emergency_text(row), service))) or 'Unclassified'


class EmergencyMonitor(QDialog):
    def __init__(self, window: OmniRadarWindow) -> None:
        super().__init__(window)
        self.host = window
        self.setWindowTitle('Emergency aviation · Worldwide')
        self.resize(940, 590)
        self.seen: dict[tuple[str, str], float] = {}
        self.fleet: dict[str, str] = {}
        self.targets: list[Row] = []
        layout = QVBoxLayout(self)
        intro = QLabel('Worldwide · Emergency signals and possible response aircraft. A role is not proof of dispatch. '
                       'Only received reports and configured sources are available. Not for operational decisions.')
        intro.setWordWrap(True)
        layout.addWidget(intro)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.mode = QComboBox()
        self.mode.setAccessibleName('Emergency aviation category')
        for key, label in FILTERS.items():
            if key:
                self.mode.addItem(label, key)
        bar.addWidget(self.mode)
        apply_filter = QPushButton('Filter map and list')
        apply_filter.clicked.connect(self.apply_filter)
        bar.addWidget(apply_filter)
        restore = QPushButton('Clear emergency filter')
        restore.clicked.connect(lambda: window.emergency_filter.setCurrentIndex(0))
        bar.addWidget(restore)
        self.alert = QCheckBox('Desktop alerts · all roles')
        self.alert.setToolTip('Session only. New local matches, ten-minute cooldown, respects quiet hours.')
        bar.addWidget(self.alert)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self.watch = table(['ICAO', 'Callsign', 'Registration', 'Signal / service', 'Flight state', 'Evidence', 'Position source'])
        self.missing = table(['ICAO', 'Callsign', 'Registration', 'Signal / service', 'Last seen'])
        self.tabs.addTab(self.watch, 'Emergency aircraft')
        self.tabs.addTab(self.missing, 'No local position')
        self.watch.cellActivated.connect(self.locate)
        editor = QWidget()
        self.tabs.addTab(editor, 'Aircraft register')
        editing = QVBoxLayout(editor)
        instructions = QLabel('Local worldwide register · one registration or ICAO address and role per line. '
                              'Examples only: VH-ABC,water_bomber or ICAO:ABC123,medical. Verify assignments yourself. '
                              'Clear and save to reset. Roles: ' + ', '.join((*FIREFIGHTING_ROLES, *SERVICE_ROLES)))
        instructions.setWordWrap(True)
        editing.addWidget(instructions)
        self.editor = QPlainTextEdit()
        self.editor.setAccessibleName('Emergency aircraft registration and role list')
        editing.addWidget(self.editor)
        self.feedback = QLabel()
        editing.addWidget(self.feedback)
        register_actions = QHBoxLayout()
        import_btn = QPushButton('Import CSV/JSON…')
        import_btn.clicked.connect(self.import_registry)
        register_actions.addWidget(import_btn)
        save = QPushButton('Save local register')
        save.clicked.connect(self.save_registry)
        register_actions.addWidget(save)
        editing.addLayout(register_actions)
        self.editor.setPlainText(str(window._ui_settings.value('emergency/register', '') or ''))
        try:
            self.fleet = registry(self.editor.toPlainText())
        except ValueError as error:
            self.feedback.setText(str(error))
        footer = QHBoxLayout()
        layout.addLayout(footer)
        self.external = QCheckBox('Include recent API positions')
        self.external.setToolTip('Existing API Data results only. Display only, maximum age two minutes. No new requests.')
        footer.addWidget(self.external)
        api = QPushButton('API Data…')
        api.clicked.connect(window.open_api_data)
        footer.addWidget(api)
        close = QPushButton('Close')
        close.clicked.connect(self.close)
        footer.addWidget(close)
        self.mode.currentIndexChanged.connect(window._refresh_airspace)
        self.external.toggled.connect(window._refresh_airspace)

    def import_registry(self, path: str | Path | None = None) -> None:
        selected = str(path) if path else QFileDialog.getOpenFileName(
            self, 'Import emergency aircraft register', '', 'CSV or JSON (*.csv *.json *.txt);;All files (*)'
        )[0]
        if not selected:
            return
        try:
            text = Path(selected).read_text(encoding='utf-8-sig')
            imported = parse_register_csv_or_json(text)
        except (OSError, UnicodeDecodeError, ValueError) as error:
            self.feedback.setText(f'Import failed: {error}')
            return
        self.editor.setPlainText('\n'.join(f'{key},{role}' for key, role in imported.items()))
        self.save_registry()

    def save_registry(self) -> None:
        try:
            values = registry(self.editor.toPlainText())
        except ValueError as error:
            self.feedback.setText(str(error))
            return
        self.host._ui_settings.setValue('emergency/register', self.editor.toPlainText())
        self.host._ui_settings.sync()
        self.fleet = values
        self.feedback.setText(f'{len(values)} assignments in this profile.')
        self.host._refresh_airspace()

    def apply_filter(self) -> None:
        if self.host.traffic.currentData() == 'sea':
            self.host.traffic.setCurrentIndex(self.host.traffic.findData('both'))
        self.host.emergency_filter.setCurrentIndex(self.host.emergency_filter.findData(self.mode.currentData()))
        self.hide()

    def locate(self, index: int, column: int) -> None:
        if 0 <= index < len(self.targets):
            row = self.targets[index]
            if _position(row.get('latitude'), row.get('longitude')):
                self.host.map.canvas.set_center(row['latitude'], row['longitude'])
                self.hide()

    def update_rows(self, rows: list[Row], playback: bool) -> None:
        now = time.time()
        imports: list[Row] = []
        service = getattr(self.host.receiver, '_api_data', None)
        if self.external.isChecked() and not playback and service is not None:
            imports = supplements(rows, self.fleet, service.provider_results('positions'), now)
        canvas = self.host.map.canvas
        canvas.service_points = [row for row in imports if matches_service(row, self.host.emergency_filter.currentData())]
        local = self.host.rows
        if not playback and self.alert.isChecked() and not quiet_now(self.host.features, now):
            self.seen = {key: stamp for key, stamp in self.seen.items() if now - stamp < 600}
            notices = []
            for raw in local:
                row = classify(raw, self.fleet)
                if not matches_service(row, 'all') or row.get('source') in ('fr24-api', 'radarcape-http'):
                    continue
                key = (str(row['icao']), description(row))
                if key not in self.seen:
                    notices.append(' · '.join(key))
                    self.seen[key] = now
            if notices:
                self.host._notify({'title': f'Emergency aviation · {len(notices)} new matches',
                                   'body': '\n'.join(notices[:3]), 'channels': ['desktop']})
        if not self.isVisible():
            return
        imported = {row['icao'] for row in imports}
        self.targets = [row for row in rows if str(row.get('icao')).upper() not in imported
                        and matches_service(row, self.mode.currentData())]
        self.targets.extend(row for row in imports if matches_service(row, self.mode.currentData()))
        positioned = []
        for row in self.targets:
            source = 'Playback' if playback else str(row.get('source') or 'Receiver')
            if row.get('fr24_position'):
                source = 'FR24 API'
            if not _position(row.get('latitude'), row.get('longitude')):
                source = 'No position'
            positioned.append([str(row['icao']), str(row.get('callsign') or '—'), tail(row) or '—', description(row),
                               'Airborne' if row.get('on_ground') is False else 'Ground' if row.get('on_ground') is True else 'Unknown',
                               str(row.get('role_basis') or 'Transponder'), source])
        populate(self.watch, positioned)
        missing = [classify(row, self.fleet) for row in local if not _position(row.get('latitude'), row.get('longitude'))]
        missing = [row for row in missing if matches_service(row, self.mode.currentData())]
        populate(self.missing, [[str(row['icao']), str(row.get('callsign') or '—'), tail(row) or '—', description(row),
                                 f"{row['seen']:.0f} s" if isinstance(row.get('seen'), (int, float)) else '—'] for row in missing])
        self.tabs.setTabText(0, f'Emergency aircraft ({len(positioned)})')
        self.tabs.setTabText(1, f'No local position ({len(missing)})')
