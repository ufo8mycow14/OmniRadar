"""Run source-only tests without native/vendor payloads or external destinations."""
import argparse
from collections.abc import Iterator
from pathlib import Path
import os
import sys
import unittest

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root/'tests'), str(root/'src')]
sys.path.extend([str(root/'work/desktoplibs'), str(root/'work/applibs')])
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
HARDWARE_ONLY_TESTS = frozenset({
    'test_flarm_helper_cli',
    'test_flarm_end_to_end',
})
names = sorted(
    path.stem
    for path in (root / 'tests').glob('test_*.py')
    if path.stem not in HARDWARE_ONLY_TESTS
)


def cases(suite: unittest.TestSuite) -> Iterator[unittest.TestCase]:
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from cases(item)
        else:
            yield item


def check_desktop_runtime() -> None:
    import PySide6
    import shiboken6
    from PySide6.QtCore import qVersion

    pins = dict(line.split('==', 1) for line in (root / 'requirements-desktop.txt').read_text().splitlines()
                if '==' in line and not line.startswith('#'))
    versions = {'PySide6-Essentials': PySide6.__version__, 'shiboken6': shiboken6.__version__}
    if any(pins[name] != version for name, version in versions.items()) or qVersion() != PySide6.__version__:
        raise SystemExit(f'Desktop dependency mismatch: {versions}, Qt {qVersion()}. '
                         'Use the environment with requirements-desktop.txt installed.')
    print(f'PySide6 {PySide6.__version__}, Qt {qVersion()}, shiboken6 {shiboken6.__version__}', flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shard', metavar='INDEX/TOTAL', help='Run one part of the suite, numbered from 1.')
    args = parser.parse_args()
    check_desktop_runtime()
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    if args.shard is not None:
        try:
            index, total = map(int, args.shard.split('/'))
        except ValueError:
            parser.error('Expected a shard such as 1/4.')
        count = suite.countTestCases()
        if not 1 <= index <= total <= count:
            parser.error(f'Expected 1 <= index <= total <= {count}.')
        suite = unittest.TestSuite(list(cases(suite))[index - 1::total])
        print(f'Shard {index}/{total}: {suite.countTestCases()} of {count} tests', flush=True)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return int(not result.wasSuccessful())


if __name__ == '__main__':
    raise SystemExit(main())
