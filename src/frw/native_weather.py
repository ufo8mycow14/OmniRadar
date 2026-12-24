"""Bottom-right airport METAR and locally received AIS weather cards."""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from http.client import HTTPException
import math
import re
import threading
import time
from typing import Any
from urllib.error import HTTPError
import urllib.request

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPaintEvent, QPen, QShowEvent
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from . import __version__
from .api_data_providers import _NoRedirectHandler, read_provider_json

_ICAO_RE = re.compile(r'^[A-Z0-9]{4}$')
METAR_REFRESH_SECONDS = 600

_COMPASS_8 = (
    ('N', 'North'),
    ('NE', 'North-east'),
    ('E', 'East'),
    ('SE', 'South-east'),
    ('S', 'South'),
    ('SW', 'South-west'),
    ('W', 'West'),
    ('NW', 'North-west'),
)


def _measurement(value: object, minimum: float, maximum: float) -> float | None:
    if not isinstance(value, (int, float, str)) or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if minimum <= number <= maximum else None


def wind_to_compass(degrees: object) -> tuple[str, str]:
    """Convert meteorological wind-from degrees into (8-point code, spoken name)."""
    deg = _measurement(degrees, 0, 360)
    if deg is None:
        return '', ''
    idx = int(((deg % 360.0) + 22.5) // 45.0) % 8
    return _COMPASS_8[idx]


def parse_metar_record(raw: Mapping[str, object], units: str = 'aviation') -> dict[str, str]:
    """Parse one AviationWeather.gov JSON METAR record into display-ready weather fields."""
    if not isinstance(raw, dict):
        return {}
    icao = str(raw.get('icaoId') or '').strip().upper()
    wx = str(raw.get('wxString') or '').upper()
    cover = str(raw.get('cover') or '').strip().upper()
    layers = raw.get('clouds')
    if not cover and isinstance(layers, list):
        covers = {str(layer.get('cover', '')).upper() for layer in layers if isinstance(layer, dict)}
        cover = next((key for key in ('OVC', 'BKN', 'SCT', 'FEW', 'CLR', 'SKC', 'CAVOK', 'NCD', 'NSC')
                      if key in covers), '')

    if any(tok in wx for tok in ('TS', 'SQ', 'FC')):
        condition, icon = 'Thunderstorm', 'storm'
    elif any(tok in wx for tok in ('SN', 'SG', 'PL', 'GR', 'GS')):
        condition, icon = 'Snow / hail', 'rain'
    elif any(tok in wx for tok in ('RA', 'DZ', 'SH')):
        condition, icon = 'Rain / showers', 'rain'
    elif any(tok in wx for tok in ('FG', 'BR', 'HZ', 'FU', 'DU', 'SA')):
        condition, icon = 'Fog / haze', 'fog'
    elif cover in ('OVC',):
        condition, icon = 'Overcast', 'cloudy'
    elif cover in ('BKN',):
        condition, icon = 'Mostly cloudy', 'cloudy'
    elif cover in ('SCT', 'FEW'):
        condition, icon = 'Partly cloudy', 'partly'
    elif cover in ('CLR', 'SKC', 'CAVOK', 'NCD', 'NSC'):
        condition, icon = 'Clear', 'sun'
    else:
        condition, icon = 'Sky unavailable', ''

    wdir = raw.get('wdir')
    wspd = _measurement(raw.get('wspd'), 0, 999)
    wgst = _measurement(raw.get('wgst'), 0, 999)
    wind_code = ''
    if wspd in (0, 0.0) and wdir in (0, 0.0, None, ''):
        wind_text = 'Calm winds'
    elif str(wdir).upper() == 'VRB':
        wind_text = f'Variable winds @ {round(wspd)}\u00a0kt' if wspd is not None else 'Variable winds'
    else:
        wind_code, wind_name = wind_to_compass(wdir)
        if wind_name and wspd is not None:
            wind_text = f'{wind_name} winds @ {round(wspd)}\u00a0kt'
        elif wspd is not None:
            wind_text = f'Winds @ {round(wspd)}\u00a0kt'
        elif wind_name:
            wind_text = f'{wind_name} winds'
        else:
            wind_text = 'Wind unavailable'
    if wgst is not None and round(wgst) > 0:
        wind_text += f' (gust {round(wgst)}\u00a0kt)'

    obs_time = _measurement(raw.get('obsTime'), 0, 253402300799)
    obs_text = '—'
    if obs_time is not None:
        try:
            local_dt = dt.datetime.fromtimestamp(obs_time).astimezone()
            obs_text = local_dt.strftime('%I:%M %p').lstrip('0')
        except (ValueError, OverflowError, OSError):
            pass

    temp = _measurement(raw.get('temp'), -150, 100)
    temp_text = f'{temp:g}\u00a0°C' if temp is not None else '—'

    altim = _measurement(raw.get('altim'), 100, 1200)
    pressure_text = f'{round(altim)}\u00a0hPa' if altim is not None else '—'

    vis_raw = raw.get('visib')
    plus = isinstance(vis_raw, str) and vis_raw.strip().endswith('+')
    miles = _measurement(vis_raw.strip().removesuffix('+') if isinstance(vis_raw, str) else vis_raw, 0, 999)
    vis_text = '—'
    if miles is not None:
        magnitude = str(round(miles * 1.60934)) if units == 'metric' else f'{miles:g}'
        vis_text = magnitude + ('+' if plus else '') + ('\u00a0km' if units == 'metric' else '\u00a0mi')

    return {
        'icao': icao,
        'name': str(raw.get('name') or icao)[:64],
        'condition': condition,
        'icon': icon,
        'wind_text': wind_text,
        'wind_code': wind_code,
        'obs_text': obs_text,
        'temp_text': temp_text,
        'pressure_text': pressure_text,
        'vis_text': vis_text,
        'raw_ob': str(raw.get('rawOb') or '')[:160],
    }


def fetch_metar_json(icao: str) -> dict[str, object] | None:
    """Fetch latest public METAR for one 4-letter ICAO airport code (no coords sent)."""
    code = str(icao or '').strip().upper()
    if not _ICAO_RE.fullmatch(code):
        return None
    url = f'https://aviationweather.gov/api/data/metar?ids={code}&format=json'
    req = urllib.request.Request(
        url,
        headers={
            'Accept': 'application/json',
            'User-Agent': f'OmniRadar-Windows/{__version__} (airport METAR weather)',
        },
    )
    opener = urllib.request.build_opener(_NoRedirectHandler())
    try:
        with opener.open(req, timeout=10) as resp:
            if resp.status == 204:
                return None
            rows = read_provider_json(resp, 262144)
    except HTTPError as error:
        error.close()
        raise
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict) and str(row.get('icaoId', '')).strip().upper() == code:
                return row
    return None


class _WeatherIcon(QWidget):
    """Crisp custom-painted sky condition tile (no external image downloads)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._kind = 'sun'
        self.setFixedSize(56, 56)

    def set_kind(self, kind: str) -> None:
        self._kind = kind or 'sun'
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        grad = QLinearGradient(0, 0, 0, self.height())
        if self._kind == 'storm':
            grad.setColorAt(0.0, QColor('#1e293b'))
            grad.setColorAt(1.0, QColor('#475569'))
        elif self._kind in ('cloudy', 'rain', 'fog'):
            grad.setColorAt(0.0, QColor('#334155'))
            grad.setColorAt(1.0, QColor('#64748b'))
        else:
            grad.setColorAt(0.0, QColor('#0284c7'))
            grad.setColorAt(1.0, QColor('#38bdf8'))
        path = QPainterPath()
        path.addRoundedRect(rect, 6, 6)
        painter.fillPath(path, grad)
        painter.setClipPath(path)

        if self._kind in ('sun', 'partly'):
            cx, cy = (34, 21) if self._kind == 'sun' else (36, 19)
            painter.setPen(QPen(QColor(255, 247, 179, 210), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for i in range(8):
                ang = i * math.pi / 4.0
                painter.drawLine(
                    QPointF(cx + math.cos(ang) * 11, cy + math.sin(ang) * 11),
                    QPointF(cx + math.cos(ang) * 16, cy + math.sin(ang) * 16),
                )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#fef08a'))
            painter.drawEllipse(QPointF(cx, cy), 9, 9)
            painter.setBrush(QColor('#ffffff'))
            painter.drawEllipse(QPointF(cx, cy), 5, 5)

        if self._kind in ('partly', 'cloudy', 'rain', 'storm'):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#e2e8f0' if self._kind != 'storm' else '#94a3b8'))
            painter.drawEllipse(QRectF(10, 23, 20, 16))
            painter.drawEllipse(QRectF(21, 18, 22, 20))
            painter.drawRoundedRect(QRectF(12, 29, 32, 11), 5, 5)

        if self._kind == 'rain':
            painter.setPen(QPen(QColor('#7dd3fc'), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for x in (17, 25, 33, 40):
                painter.drawLine(QPointF(x, 42), QPointF(x - 2, 49))
        elif self._kind == 'storm':
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#facc15'))
            bolt = QPainterPath()
            bolt.moveTo(29, 38)
            bolt.lineTo(23, 47)
            bolt.lineTo(28, 47)
            bolt.lineTo(25, 54)
            bolt.lineTo(35, 44)
            bolt.lineTo(30, 44)
            bolt.closeSubpath()
            painter.drawPath(bolt)
        elif self._kind == 'fog':
            painter.setPen(QPen(QColor('#e2e8f0'), 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for y in (19, 28, 37, 45):
                painter.drawLine(QPointF(10, y), QPointF(46, y))
        painter.end()


class _FetchBridge(QObject):
    finished = Signal(str, object, str)


class WeatherOverlay(QScrollArea):
    def __init__(self, width: int, parent: QWidget | None) -> None:
        super().__init__(parent)
        self.preferred_width = width
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.content = QFrame()
        self.content.setObjectName('overlayPanel')
        self.body = QVBoxLayout(self.content)
        self.setWidget(self.content)

    def fit_card(self, width: int, height: int) -> None:
        width = max(1, min(width, self.preferred_width))
        natural = max(self.body.totalHeightForWidth(width), self.content.minimumSizeHint().height())
        self.resize(width, max(1, min(height, natural)))


class WeatherCard(WeatherOverlay):
    """Compact bottom-right airport Weather overlay card with one-click wind-flow link."""

    closeRequested = Signal()
    windFlowRequested = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(284, parent)
        self.setAccessibleName('Airport weather')
        self._units = 'aviation'
        self._airports: list[dict[str, str]] = []
        self._current_icao = ''
        self._raw_cache: dict[str, dict[str, object]] = {}
        self._last_request: dict[str, float] = {}
        self._current_wind_code = ''
        self._inflight = False
        self._closed = False
        self._playback = False
        self._bridge = _FetchBridge(self)
        self._bridge.finished.connect(self._on_fetch_done)

        layout = self.body
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(4)
        title = QLabel('Weather')
        title.setObjectName('panelTitle')
        header.addWidget(title)
        self.airport_combo = QComboBox()
        self.airport_combo.setAccessibleName('Weather airport')
        self.airport_combo.setMinimumWidth(82)
        self.airport_combo.setMaximumWidth(120)
        self.airport_combo.currentIndexChanged.connect(self._airport_changed)
        header.addWidget(self.airport_combo, 1)
        self.refresh_button = QPushButton('↻')
        self.refresh_button.setAccessibleName('Refresh airport weather')
        self.refresh_button.setToolTip('Refresh METAR observation')
        self.refresh_button.setFixedSize(26, 26)
        self.refresh_button.clicked.connect(lambda: self.refresh(force=True))
        header.addWidget(self.refresh_button)
        self.close_button = QPushButton('×')
        self.close_button.setAccessibleName('Hide weather card')
        self.close_button.setToolTip('Hide weather card (re-open via WX button)')
        self.close_button.setFixedSize(26, 26)
        self.close_button.clicked.connect(self.closeRequested.emit)
        header.addWidget(self.close_button)
        layout.addLayout(header)

        top = QHBoxLayout()
        top.setSpacing(8)
        summary_col = QVBoxLayout()
        summary_col.setSpacing(2)
        self.condition_label = QLabel('Waiting for weather…')
        self.condition_label.setTextFormat(Qt.TextFormat.PlainText)
        self.condition_label.setWordWrap(True)
        font = QFont(self.condition_label.font())
        font.setBold(True)
        self.condition_label.setFont(font)
        self.wind_label = QLabel('—')
        self.wind_label.setTextFormat(Qt.TextFormat.PlainText)
        self.wind_label.setWordWrap(True)
        summary_col.addWidget(self.condition_label)
        summary_col.addWidget(self.wind_label)
        summary_col.addStretch(1)
        top.addLayout(summary_col, 1)
        self.icon_widget = _WeatherIcon(self)
        self.icon_widget.hide()
        top.addWidget(self.icon_widget, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top)

        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setStyleSheet('border-top: 1px dotted #45647a; max-height: 1px;')
        layout.addWidget(divider)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(3)
        grid.setColumnStretch(0, 1)
        self.value_labels: dict[str, QLabel] = {}
        for row_idx, (key, caption) in enumerate((
            ('obs_text', 'Observation Time'),
            ('temp_text', 'Temperature'),
            ('pressure_text', 'Pressure'),
            ('vis_text', 'Visibility'),
        )):
            name_lbl = QLabel(caption)
            name_lbl.setStyleSheet('color: #a8b9cb;')
            val_lbl = QLabel('—')
            val_lbl.setTextFormat(Qt.TextFormat.PlainText)
            val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(name_lbl, row_idx, 0)
            grid.addWidget(val_lbl, row_idx, 1)
            self.value_labels[key] = val_lbl
        layout.addLayout(grid)

        self.wind_action_button = QPushButton('Show wind flight paths')
        self.wind_action_button.setAccessibleName('Show airport flight paths for current wind')
        self.wind_action_button.setToolTip('Switch Airport Flight Paths to this airport and current wind direction')
        self.wind_action_button.clicked.connect(self._emit_wind_flow)
        self.wind_action_button.hide()
        layout.addWidget(self.wind_action_button)

        self.note_label = QLabel('')
        self.note_label.setObjectName('helpText')
        self.note_label.setTextFormat(Qt.TextFormat.PlainText)
        self.note_label.setWordWrap(True)
        self.note_label.setStyleSheet('font-size: 8pt; color: #9ab0c4;')
        self.note_label.hide()
        layout.addWidget(self.note_label)

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(METAR_REFRESH_SECONDS * 1000)
        self._timer.timeout.connect(self._refresh_visible)
        self._timer.start()

    def _refresh_visible(self) -> None:
        if self.isVisible():
            self.refresh()

    def set_units(self, units: str) -> None:
        self._units = 'metric' if units == 'metric' else 'aviation'
        if self._current_icao in self._raw_cache:
            self._render_parsed(parse_metar_record(self._raw_cache[self._current_icao], self._units))

    def set_playback(self, playback: bool) -> None:
        self._playback = bool(playback)

    def set_airports(self, airports: Sequence[Mapping[str, object]]) -> None:
        """Update selectable ICAO airports for METAR weather."""
        candidates = []
        seen = set()
        for apt in airports or ():
            code = str(apt.get('code') or '').strip().upper()
            if _ICAO_RE.fullmatch(code) and code not in seen:
                seen.add(code)
                candidates.append({'code': code, 'name': str(apt.get('name') or code)})
        if candidates and candidates == self._airports:
            return
        previous = self._current_icao
        self._airports = candidates
        self.airport_combo.blockSignals(True)
        self.airport_combo.clear()
        for candidate in candidates:
            self.airport_combo.addItem(candidate['code'], candidate['code'])
        self._raw_cache = {code: raw for code, raw in self._raw_cache.items() if code in seen}
        self._last_request = {code: tick for code, tick in self._last_request.items() if code in seen}
        if previous and previous in seen:
            self.airport_combo.setCurrentIndex(self.airport_combo.findData(previous))
            self._current_icao = previous
        elif candidates:
            # Prefer YPAD / major civil airport if present, else first entry
            self.airport_combo.setCurrentIndex(0)
            self._current_icao = candidates[0]['code']
        else:
            self._current_icao = ''
        self.airport_combo.blockSignals(False)
        self.airport_combo.setVisible(bool(candidates))
        self._airport_changed()

    def select_airport(self, code: str) -> None:
        code = str(code or '').strip().upper()
        idx = self.airport_combo.findData(code)
        if idx >= 0 and idx != self.airport_combo.currentIndex():
            self.airport_combo.setCurrentIndex(idx)

    def _airport_changed(self) -> None:
        code = self.airport_combo.currentData() or ''
        self._current_icao = str(code).upper()
        self.note_label.hide()
        self.refresh_button.setEnabled(bool(code) and not self._inflight)
        if self._current_icao in self._raw_cache:
            self._render_parsed(parse_metar_record(self._raw_cache[self._current_icao], self._units))
        else:
            self._render_empty(f'Waiting for {code}…' if code else 'Add an airport to view METAR weather')
        if self._current_icao and self.isVisible():
            self.refresh(force=False)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self._current_icao:
            self.refresh(force=False)

    def refresh(self, *, force: bool = False) -> None:
        if self._closed or self._inflight or not self._current_icao:
            return
        if self._playback and not force:
            return
        code = self._current_icao
        now = time.monotonic()
        if not force and code in self._last_request:
            remaining = METAR_REFRESH_SECONDS - (now - self._last_request[code])
            if remaining > 0:
                self._timer.start(math.ceil(remaining * 1000))
                if code not in self._raw_cache:
                    self._render_empty('Weather unavailable · retry pending')
                return
        # Never perform unsolicited external HTTP calls in offscreen unit tests.
        app = QApplication.instance()
        if not force and isinstance(app, QApplication) and app.platformName() == 'offscreen':
            return
        self._last_request[code] = now
        self._timer.start(METAR_REFRESH_SECONDS * 1000)
        self._inflight = True
        self.refresh_button.setEnabled(False)
        if code not in self._raw_cache:
            self.condition_label.setText(f'Loading {code}…')
            self.wind_label.setText('Fetching public METAR')

        def worker() -> None:
            try:
                raw = self._fetch_metar(code)
                err = '' if raw is not None else f'No METAR reported for {code}'
            except (HTTPException, OSError, ValueError, RecursionError, OverflowError):
                raw = None
                err = 'Weather offline or unavailable'
            if not self._closed:
                try:
                    import shiboken6
                    if shiboken6.isValid(self._bridge):
                        self._bridge.finished.emit(code, raw, err)
                except RuntimeError:
                    pass

        threading.Thread(target=worker, daemon=True, name='airport-weather').start()

    def _fetch_metar(self, code: str) -> dict[str, object] | None:
        return fetch_metar_json(code)

    def _on_fetch_done(self, code: str, raw: object, error: str) -> None:
        self._inflight = False
        if self._closed:
            return
        self.refresh_button.setEnabled(bool(self._current_icao))
        if code != self._current_icao:
            self._refresh_visible()
            return
        if isinstance(raw, dict) and str(raw.get('icaoId', '')).strip().upper() == code:
            self._raw_cache[code] = raw
            self._render_parsed(parse_metar_record(raw, self._units))
            self.note_label.hide()
        else:
            if code not in self._raw_cache:
                self._render_empty(error or 'Weather unavailable')
            else:
                self.note_label.setText((error or 'Refresh failed') + ' · showing cached METAR')
                self.note_label.show()

    def _render_empty(self, message: str) -> None:
        self.note_label.hide()
        self.icon_widget.hide()
        self.condition_label.setText(message)
        self.wind_label.setText('—')
        self._current_wind_code = ''
        self.wind_action_button.hide()
        for lbl in self.value_labels.values():
            lbl.setText('—')
        self.setToolTip(message)

    def _render_parsed(self, parsed: Mapping[str, str]) -> None:
        self.condition_label.setText(parsed.get('condition') or '—')
        self.wind_label.setText(parsed.get('wind_text') or '—')
        self.icon_widget.setVisible(bool(parsed.get('icon')))
        self.icon_widget.set_kind(parsed.get('icon') or 'sun')
        for key, lbl in self.value_labels.items():
            lbl.setText(parsed.get(key) or '—')
        self._current_wind_code = parsed.get('wind_code') or ''
        if self._current_wind_code and self._current_icao:
            self.wind_action_button.setText(f'Show {self._current_wind_code} wind paths ({self._current_icao})')
            self.wind_action_button.show()
        else:
            self.wind_action_button.hide()
        raw_ob = parsed.get('raw_ob') or ''
        self.setToolTip(f"{parsed.get('name', self._current_icao)}\n{raw_ob}\nSource: NOAA AviationWeather.gov METAR".strip())

    def _emit_wind_flow(self) -> None:
        if self._current_icao and self._current_wind_code:
            self.windFlowRequested.emit(self._current_icao, self._current_wind_code)

    def finish(self) -> None:
        self._closed = True
        self._timer.stop()


class MarineWeatherCard(WeatherOverlay):
    closeRequested = Signal()
    messagesRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(294, parent)
        self.setAccessibleName('Last received AIS weather')
        layout = self.body
        layout.setContentsMargins(12, 8, 12, 10)
        layout.setSpacing(5)
        header = QHBoxLayout()
        self.title = QLabel('Marine weather')
        self.title.setObjectName('panelTitle')
        self.close_button = QPushButton('×')
        self.close_button.setAccessibleName('Hide marine weather card')
        self.close_button.setFixedSize(44, 44)
        self.close_button.clicked.connect(self.closeRequested.emit)
        header.addWidget(self.title, 1)
        header.addWidget(self.close_button)
        layout.addLayout(header)
        self.source = QLabel()
        self.summary = QLabel()
        self.received = QLabel()
        for label in (self.title, self.source, self.summary, self.received):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            if label is not self.title:
                layout.addWidget(label)
        self.messages = QPushButton('Shipping messages')
        self.messages.setAccessibleName('Shipping messages')
        self.messages.setMinimumHeight(44)
        self.messages.clicked.connect(self.messagesRequested.emit)
        layout.addWidget(self.messages)
        self.set_feed({})

    def fit_card(self, width: int, height: int) -> None:
        self.messages.setText('Messages' if width < 205 else 'Shipping messages')
        super().fit_card(width, height)

    def set_feed(self, feed: Mapping[str, Any]) -> None:
        card = feed.get('weather_card') if not feed.get('error') else None
        if card:
            source = f"MMSI {card['mmsi']} · AIS {card['channel']}".strip()
            if not card['connected']:
                source += ' · Disconnected'
            received = f"Received {card['received_utc']} UTC"
            title, text = card['title'], card['summary']
        else:
            title, source, received = 'Marine weather', '', ''
            text = feed.get('error') or ('Waiting for an AIS weather or tide report.' if feed.get('active')
                                         else 'Connect an AIS source to receive marine weather and tides.')
        self.title.setText(title)
        self.source.setText(source)
        self.summary.setText(text)
        self.received.setText(received)
        self.source.setVisible(bool(source))
        self.received.setVisible(bool(received))
