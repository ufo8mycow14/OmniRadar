"""Compact Qt dialogs for provider health, community feeds, and portable profiles."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .community_feeds import COMMUNITY_ADSB_PRESETS, aiscatcher_geojson_endpoint
from .profile_bundle import export_profile_bundle, import_profile_bundle
from .provider_health import AIRFRAMES_EXCLUSION_NOTE, build_provider_health


class ProviderHealthDialog(QDialog):
    """Read-only unified view of aviation/marine provider health and USB faults."""

    def __init__(self, snapshot: Callable[[], dict[str, Any]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._snapshot = snapshot
        self.setWindowTitle('Provider health & SDR clarity')
        self.resize(680, 420)
        layout = QVBoxLayout(self)

        note = QLabel(AIRFRAMES_EXCLUSION_NOTE)
        note.setWordWrap(True)
        layout.addWidget(note)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(['Provider', 'State', 'Details'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        layout.addWidget(self.table, 1)

        self.usb_label = QLabel()
        self.usb_label.setWordWrap(True)
        layout.addWidget(self.usb_label)

        buttons = QHBoxLayout()
        refresh = QPushButton('Refresh')
        refresh.clicked.connect(self.refresh)
        copy_btn = QPushButton('Copy summary')
        copy_btn.clicked.connect(self._copy_summary)
        close = QPushButton('Close')
        close.clicked.connect(self.close)
        buttons.addWidget(refresh)
        buttons.addWidget(copy_btn)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addLayout(buttons)

        self.refresh()

    def refresh(self) -> None:
        health = build_provider_health(self._snapshot())
        providers = health['providers']
        self.table.setRowCount(len(providers))
        for row_idx, item in enumerate(providers):
            details_parts: list[str] = []
            if 'mlat_active' in item:
                details_parts.append('MLAT active' if item['mlat_active'] else 'MLAT inactive')
            if item.get('last_status') is not None:
                details_parts.append(f"HTTP {item['last_status']}")
            quota = item.get('quota')
            if isinstance(quota, dict) and quota.get('message'):
                details_parts.append(str(quota['message']))
            self.table.setItem(row_idx, 0, QTableWidgetItem(str(item.get('label') or item.get('id'))))
            self.table.setItem(row_idx, 1, QTableWidgetItem(str(item.get('state') or 'unknown')))
            self.table.setItem(row_idx, 2, QTableWidgetItem(' · '.join(details_parts) or '—'))
        faults = int(health['usb_error_433_count'])
        self.usb_label.setText(f'Observed USB read error 433 count in current session log: {faults}')

    def _copy_summary(self) -> None:
        lines = [self.usb_label.text()]
        for row_idx in range(self.table.rowCount()):
            cols: list[str] = []
            for col in range(3):
                cell = self.table.item(row_idx, col)
                cols.append(cell.text() if cell is not None else '')
            lines.append(' · '.join(cols))
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText('\n'.join(lines))


class CommunityFeedsDialog(QDialog):
    """Opt-in open community ADS-B relay presets and AIS-catcher GeoJSON helper."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle('Open community feeds')
        self.resize(720, 460)
        layout = QVBoxLayout(self)

        intro = QLabel(
            'These community feeds are strictly opt-in and disabled by default. '
            'Use your local Beast TCP output (default port 31005) if you choose to relay separately.'
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.table = QTableWidget(len(COMMUNITY_ADSB_PRESETS), 4)
        self.table.setHorizontalHeaderLabels(['Network', 'Protocol', 'Host', 'Port'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        for row_idx, preset in enumerate(COMMUNITY_ADSB_PRESETS):
            self.table.setItem(row_idx, 0, QTableWidgetItem(str(preset['name'])))
            self.table.setItem(row_idx, 1, QTableWidgetItem(str(preset['protocol'])))
            self.table.setItem(row_idx, 2, QTableWidgetItem(str(preset['host'])))
            self.table.setItem(row_idx, 3, QTableWidgetItem(str(preset['port'])))
        layout.addWidget(self.table, 1)

        form = QFormLayout()
        self.host_edit = QLineEdit('127.0.0.1')
        self.host_edit.setAccessibleName('AIS-catcher GeoJSON host')
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(8100)
        self.port_spin.setAccessibleName('AIS-catcher GeoJSON port')
        self.hint_label = QLabel()
        self.hint_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.hint_label.setWordWrap(True)
        validate_btn = QPushButton('Build AIS-catcher GeoJSON hint')
        validate_btn.clicked.connect(self._validate_geojson)
        form.addRow('AIS-catcher host', self.host_edit)
        form.addRow('AIS-catcher TCP port', self.port_spin)
        form.addRow(validate_btn, self.hint_label)
        layout.addLayout(form)

        close = QPushButton('Close')
        close.clicked.connect(self.close)
        layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
        self._validate_geojson()

    def _validate_geojson(self) -> None:
        try:
            endpoint = aiscatcher_geojson_endpoint(self.host_edit.text(), int(self.port_spin.value()))
        except ValueError as error:
            self.hint_label.setText(str(error))
            return
        self.hint_label.setText(f"{endpoint['host']}:{endpoint['port']} · AIS-catcher CLI: {endpoint['cli_hint']}")


class ProfileBundleDialog(QDialog):
    """Export or restore a portable profile ZIP without machine-bound DPAPI blobs."""

    def __init__(self, profile_dir: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._profile_dir = Path(profile_dir)
        self.setWindowTitle('Portable profile export / import')
        self.resize(560, 220)
        layout = QVBoxLayout(self)

        note = QLabel(
            'Exports preferences and an optional consistent SQLite history backup. '
            'Machine-bound credentials (.dpapi/.key/.pem) are excluded and listed in credentials-checklist.txt.'
        )
        note.setWordWrap(True)
        layout.addWidget(note)

        self.include_history = QCheckBox('Include SQLite history backup (airspace.sqlite3)')
        self.include_history.setChecked(True)
        layout.addWidget(self.include_history)

        self.status = QLabel('Select an action below.')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        buttons = QHBoxLayout()
        export_btn = QPushButton('Export bundle…')
        export_btn.clicked.connect(self._export)
        import_btn = QPushButton('Import into folder…')
        import_btn.clicked.connect(self._import)
        close = QPushButton('Close')
        close.clicked.connect(self.close)
        buttons.addWidget(export_btn)
        buttons.addWidget(import_btn)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addLayout(buttons)

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, 'Export OmniRadar portable profile', 'omniradar-profile.zip', 'ZIP archives (*.zip)'
        )
        if not path:
            return
        try:
            result = export_profile_bundle(
                self._profile_dir, path, include_history=self.include_history.isChecked()
            )
        except (OSError, ValueError, RuntimeError) as error:
            QMessageBox.warning(self, 'Export failed', str(error))
            return
        self.status.setText(
            f"Exported {len(result['files'])} file(s); {len(result['excluded_secrets'])} credential item(s) listed in checklist."
        )

    def _import(self) -> None:
        archive, _ = QFileDialog.getOpenFileName(
            self, 'Select OmniRadar portable profile bundle', '', 'ZIP archives (*.zip)'
        )
        if not archive:
            return
        target = QFileDialog.getExistingDirectory(self, 'Choose destination profile folder')
        if not target:
            return
        try:
            result = import_profile_bundle(archive, target, overwrite=False)
        except (OSError, ValueError, RuntimeError) as error:
            QMessageBox.warning(self, 'Import failed', str(error))
            return
        self.status.setText(
            f"Restored {len(result['restored'])} file(s), skipped {len(result['skipped'])} existing file(s) in {result['destination']}."
        )
