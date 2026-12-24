"""Automated release, packaging, hygiene and parity invariant checks."""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]


def _check_qt_pin(errors: list[str]) -> None:
    req = (ROOT / 'requirements-desktop.txt').read_text(encoding='utf-8')
    pins = dict(line.split('==', 1) for line in req.splitlines() if '==' in line and not line.startswith('#'))
    expected = pins.get('PySide6-Essentials')
    desktoplibs = ROOT / 'work/desktoplibs'
    if expected and desktoplibs.is_dir():
        found = sorted(p.name for p in desktoplibs.glob('pyside6_essentials-*.dist-info'))
        if found and not any(expected in name for name in found):
            errors.append(f'work/desktoplibs Qt mismatch: expected {expected}, found {found}')


def _check_release_scripts(errors: list[str]) -> None:
    gh = (ROOT / 'work/github_release.py')
    if gh.is_file():
        text = gh.read_text(encoding='utf-8')
        if "'FlightRadar24 '" in text:
            errors.append("work/github_release.py still uses stale 'FlightRadar24 ' release title")
        if "tag_ref['type'] == 'tag'" not in text:
            errors.append("work/github_release.py does not dereference annotated tags (type == 'tag')")
    pub = ROOT / 'work/publish_public_source.py'
    if pub.is_file():
        text = pub.read_text(encoding='utf-8')
        if '100755' not in text:
            errors.append('work/publish_public_source.py does not preserve mode 100755 for *.sh')
        if 'planefinder-sharecode*' not in text or 'flarm-settings.json*' not in text:
            errors.append('work/publish_public_source.py deny-list missing planefinder-sharecode*/flarm-settings.json*')
    prep = ROOT / 'scripts/prepare-public-source.py'
    if prep.is_file():
        text = prep.read_text(encoding='utf-8')
        if 'allow-orphan-root' not in text:
            errors.append('scripts/prepare-public-source.py lacks --allow-orphan-root guard')
        if '100755' not in text:
            errors.append('scripts/prepare-public-source.py does not preserve mode 100755 for *.sh')


def _check_build_and_installer(errors: list[str]) -> None:
    build = (ROOT / 'build.py').read_text(encoding='utf-8')
    if '--version-file' not in build:
        errors.append('build.py does not pass --version-file to PyInstaller')
    if 'codex-rejected-cas.pem' in build:
        errors.append('build.py still auto-copies codex-rejected-cas.pem')
    iss = (ROOT / 'installer/OmniRadar.iss').read_text(encoding='utf-8')
    for directive in ('VersionInfoVersion=', 'VersionInfoProductName=', 'VersionInfoCompany='):
        if directive not in iss:
            errors.append(f'installer/OmniRadar.iss missing {directive}')
    fn_match = re.search(r'function GetInstallDirectory.*?\nend;', iss, flags=re.S)
    if not fn_match or 'IsIsolatedInstall' not in fn_match.group(0):
        errors.append('installer/OmniRadar.iss GetInstallDirectory() is not guarded with not IsIsolatedInstall')
    usb = (ROOT / 'installer/Install-UsbDriver.ps1').read_text(encoding='utf-8')
    pin_match = re.search(r"\$ExpectedHelperSha256\s*=\s*'([0-9a-fA-F]{64})'", usb)
    if not pin_match:
        errors.append('installer/Install-UsbDriver.ps1 missing hardcoded $ExpectedHelperSha256')
    else:
        manifest = ROOT / 'work/runtime/drivers/winusb/manifest.json'
        if manifest.is_file():
            expected = json.loads(manifest.read_text(encoding='utf-8'))['helper_sha256']
            if pin_match.group(1).lower() != expected.lower():
                errors.append('Install-UsbDriver.ps1 $ExpectedHelperSha256 mismatches winusb/manifest.json')
    apply_ps1 = (ROOT / 'src/frw/data/Apply-Update.ps1').read_text(encoding='utf-8')
    if '$result.success -and $parentExited' not in apply_ps1:
        errors.append('src/frw/data/Apply-Update.ps1 must not relaunch when update verification/setup failed')


def _check_docs_and_urls(errors: list[str], *, skip_network: bool, expected_version: str | None) -> None:
    readme = (ROOT / 'README.md').read_text(encoding='utf-8')
    release_md = (ROOT / 'docs/RELEASE.md').read_text(encoding='utf-8')
    rm_match = re.search(r'releases/tag/v(\d+\.\d+\.\d+)', readme)
    dr_match = re.search(r'releases/tag/v(\d+\.\d+\.\d+)', release_md)
    if not rm_match or not dr_match:
        errors.append('README.md or docs/RELEASE.md missing release tag link')
        return
    if rm_match.group(1) != dr_match.group(1):
        errors.append(f'README.md (v{rm_match.group(1)}) and docs/RELEASE.md (v{dr_match.group(1)}) release tags differ')
    if expected_version and rm_match.group(1) != expected_version:
        errors.append(f'README.md points to v{rm_match.group(1)}, expected v{expected_version}')
    if not skip_network:
        urls = sorted(set(re.findall(
            r'https://github\.com/ufo8mycow14/OmniRadar/releases/(?:tag|download)/[^\s)\]]+',
            readme + '\n' + release_md,
        )))
        for url in urls:
            req = urllib.request.Request(url, method='HEAD', headers={'User-Agent': 'OmniRadar-check-release'})
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    if resp.status >= 400:
                        errors.append(f'Release URL returned HTTP {resp.status}: {url}')
            except urllib.error.HTTPError as exc:
                errors.append(f'Release URL returned HTTP {exc.code}: {url}')
            except Exception as exc:
                errors.append(f'Release URL check failed ({exc}): {url}')


def _check_git_sh_modes(errors: list[str], ref: str | None) -> None:
    if not ref:
        return
    proc = subprocess.run(['git', '-C', str(ROOT), 'ls-tree', '-r', ref, 'scripts'],
                          capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        errors.append(f'git ls-tree failed for {ref}: {proc.stderr.strip()}')
        return
    for line in proc.stdout.splitlines():
        if line.endswith('.sh') and not line.startswith('100755 '):
            errors.append(f'Script missing executable bit in {ref}: {line}')


def _check_pe_version(exe_path: Path, expected_version: str, errors: list[str]) -> None:
    if sys.platform != 'win32':
        errors.append(f'PE inspection requires Windows: {exe_path}')
        return
    api = ctypes.WinDLL('version', use_last_error=True)
    ignored = wintypes.DWORD()
    size = api.GetFileVersionInfoSizeW(str(exe_path), ctypes.byref(ignored))
    if not size:
        errors.append(f'PE VersionInfo missing: {exe_path}')
        return
    buf = ctypes.create_string_buffer(size)
    if not api.GetFileVersionInfoW(str(exe_path), 0, size, ctypes.byref(buf)):
        errors.append(f'Could not read PE VersionInfo: {exe_path}')
        return
    ptr = ctypes.c_void_p()
    length = wintypes.UINT()
    translations: list[str] = []
    if api.VerQueryValueW(ctypes.byref(buf), r'\VarFileInfo\Translation',
                          ctypes.byref(ptr), ctypes.byref(length)) and ptr and length.value >= 4:
        raw = ctypes.string_at(ptr, length.value)
        for off in range(0, len(raw) - (len(raw) % 4), 4):
            lang, codepage = struct.unpack_from('<HH', raw, off)
            translations.append(f'{lang:04X}{codepage:04X}')
    for code in (*translations, '040904B0', '000004B0'):
        if api.VerQueryValueW(ctypes.byref(buf), rf'\StringFileInfo\{code}\ProductVersion',
                              ctypes.byref(ptr), ctypes.byref(length)) and ptr and length.value:
            value = ctypes.wstring_at(ptr).strip()
            if not value or not value.startswith(expected_version):
                errors.append(f'PE ProductVersion mismatch on {exe_path}: got {value!r}, expected {expected_version!r}')
            return
    errors.append(f'PE ProductVersion missing: {exe_path}')


def _check_wave2_gates(errors: list[str]) -> None:
    sys.path.insert(0, str(ROOT / 'src'))
    from frw.aircraft_symbols import SERVICE_ROLES, aircraft_key
    key_text = json.dumps(aircraft_key())
    for role in SERVICE_ROLES:
        if role not in key_text:
            errors.append(f'SERVICE_ROLES entry missing from aircraft_key(): {role}')
    help_text = (ROOT / 'src/frw/data/help.json').read_text(encoding='utf-8')
    if 'Esri' in help_text:
        errors.append('src/frw/data/help.json still references removed Esri aerial imagery')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skip-network', action='store_true')
    parser.add_argument('--expected-version')
    parser.add_argument('--check-ref', help='Verify *.sh mode 100755 in git ref')
    parser.add_argument('--pe', action='append', type=Path, default=[], help='PE binary to check VersionInfo on')
    parser.add_argument('--strict-wave2', action='store_true', help='Enforce Wave 2 parity & help gates')
    args = parser.parse_args()

    errors: list[str] = []
    _check_qt_pin(errors)
    _check_release_scripts(errors)
    _check_build_and_installer(errors)
    _check_docs_and_urls(errors, skip_network=args.skip_network, expected_version=args.expected_version)
    _check_git_sh_modes(errors, args.check_ref)
    if args.pe and not args.expected_version:
        sys.path.insert(0, str(ROOT / 'src'))
        from frw import __version__
        ver = __version__
    else:
        ver = args.expected_version or ''
    for exe in args.pe:
        _check_pe_version(exe, ver, errors)
    if args.strict_wave2:
        _check_wave2_gates(errors)

    if errors:
        for err in errors:
            print('FAIL:', err, file=sys.stderr)
        return 1
    print('OK: all release checks passed.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
