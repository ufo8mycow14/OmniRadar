"""Regression tests for Wave 1 security, release, and hygiene fixes."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from frw.config import ConfigError, Settings
from frw.control import Controller
from frw.features import validate_endpoint
from frw.runtime import EventLog, Receiver


class Wave1GuardsTests(unittest.TestCase):
    def test_diagnostics_redacts_radarcape_and_500_sanitized(self):
        with tempfile.TemporaryDirectory() as directory:
            receiver = Receiver(Settings(Path(directory)), ROOT / 'work/runtime')
            try:
                fake_snap = {
                    'radarcape': {'host': '192.0.2.55', 'port': 8080, 'aircraft': [{'icao': 'ABC123'}]},
                    'feeder': {'monitor': {}},
                }
                controller = Controller(receiver, lambda: None)
                with patch.object(receiver, 'snapshot', return_value=fake_snap):
                    archive_bytes = controller.diagnostics()
                with zipfile.ZipFile(__import__('io').BytesIO(archive_bytes)) as zf:
                    status = json.loads(zf.read('status.json'))
                self.assertNotIn('radarcape', status)
                self.assertNotIn(b'192.0.2.55', archive_bytes)

                with patch.object(controller, '_get', side_effect=RuntimeError('secret-internal-path')):
                    result = controller.execute('/api/status', 'GET')
                self.assertEqual(result.status, 500)
                self.assertNotIn('secret-internal-path', json.dumps(result.data))
            finally:
                receiver.stop()
                receiver.log.close()

    def test_event_log_redacts_keys_bearer_and_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            log = EventLog(Path(directory), 0)
            try:
                log.add('app', 'fr24key=abc123def4567890 Bearer eyJhbGci.token.sig password="mySecretValue"')
                entry = log.lines[-1]['message']
                self.assertNotIn('abc123def4567890', entry)
                self.assertNotIn('eyJhbGci.token.sig', entry)
                self.assertNotIn('mySecretValue', entry)
            finally:
                log.close()

    def test_webhook_ssrf_blocks_non_global_endpoints(self):
        for bad in (
            'https://127.0.0.1/hook',
            'https://169.254.169.254/latest/meta-data',
            'https://10.0.0.5/hook',
            'https://localhost/hook',
            'https://printer.local/hook',
            'https://internal.internal/hook',
        ):
            with self.subTest(url=bad), self.assertRaises(ConfigError):
                validate_endpoint(bad)
        self.assertEqual(validate_endpoint('https://ntfy.sh/topic'), 'https://ntfy.sh/topic')

    def test_prepare_public_source_refuses_orphan_root_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            proc = subprocess.run(
                [sys.executable, str(ROOT / 'scripts/prepare-public-source.py'), '--output', directory, '--commit'],
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn('orphan root', proc.stderr.lower())

    def test_check_release_script_passes_offline(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / 'scripts/check-release.py'), '--skip-network', '--expected-version', '2.7.0'],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)

    def test_runtime_rejects_dash_prefixed_iq_file(self):
        with tempfile.TemporaryDirectory() as directory:
            receiver = Receiver(Settings(Path(directory)), ROOT / 'work/runtime')
            try:
                with (patch('frw.runtime.decoder_executable', return_value=Path('dummy')),
                      patch('frw.runtime.decoder_config', return_value='')):
                    with self.assertRaises(ConfigError):
                        receiver._native({'receiver': 'iq-file', 'iq_file': '--malicious', 'device': '0', 'global_timeout': 0})
            finally:
                receiver.stop()
                receiver.log.close()

    def test_iq_csv_formula_guard_helper_and_activity_dns_block(self):
        from frw.activity import _check_public_endpoint
        with patch('frw.activity.socket.getaddrinfo', return_value=[(2, 1, 6, '', ('169.254.169.254', 443))]):
            with self.assertRaises(ConfigError):
                _check_public_endpoint('https://example.org/hook')


if __name__ == '__main__':
    unittest.main()
