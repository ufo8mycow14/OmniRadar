# Windows download and source files

[Download the latest verified Windows x64 installer — OmniRadar 2.8.0](https://github.com/ufo8mycow14/OmniRadar/releases/download/v2.8.0/OmniRadar-2.8.0-Windows-x64-Setup.exe)

OmniRadar 2.8.0 delivers the combined **ATC Radar**, **Marine Radar** and **Map 3D** desktop interface, simultaneous ADS-B aircraft and AIS vessel reception, offline searchable help (`F1`), worldwide emergency aircraft filters with CSV/JSON register import, portable profile export/import, provider health diagnostics, opt-in community feed presets, SQLite WAL history, enriched marine weather, Airframes xng 0.35.1, rebuilt hardened Windows decoders/helpers and stable RTL-SDR selection. See the [changelog](../CHANGELOG.md) for version-by-version changes.

## Install and start

1. Download `OmniRadar-2.8.0-Windows-x64-Setup.exe` from [Releases](https://github.com/ufo8mycow14/OmniRadar/releases/tag/v2.8.0).
2. Run setup. The app, offline help and supported USB driver components are included. An existing healthy WinUSB binding is preserved. Windows elevation and driver-signature checks still apply.
3. If you want to send received aircraft to Flightradar24, select **Install optional Flightradar24 sharing**. Setup downloads its unchanged component from `repo-feed.flightradar24.com` over HTTPS and checks both the archive and executable against pinned SHA-256 values. This step needs internet access and Windows `tar.exe` (Windows 10 version 1803 or later).
4. Open **OmniRadar** from the Start menu. Configure your source and actual antenna location in **Settings → Receiver and antenna**, save, then start reception. Press `F1` for the offline guide.
5. Sharing remains disabled until you configure your own account/sharing key and enable it. A sharing-component download does not register an account, start a feeder or upload aircraft.

You may leave optional sharing unselected and use local reception, maps, filters, alerts and statistics. Rerun setup later and select the optional sharing task to add it. If that download fails, local reception remains available and setup reports the failure; retry when the connection is available. Setup never overwrites a different pre-existing feeder executable.

The installer is unsigned. Check the file name, download location and published checksum; no Microsoft verified-publisher identity or WHQL certification is claimed. Windows x64 is the tested build architecture. App upgrades retain the established per-user settings, protected secrets and history directory. Close the app normally before upgrading.

## Release files

| File | Purpose |
| --- | --- |
| `OmniRadar-2.8.0-Windows-x64-Setup.exe` | App, receiver runtime, offline help, notices and offline driver setup, with optional vendor sharing download. |
| `OmniRadar-2.8.0-source.zip` | Project source, tests, installer source, current native patches and build instructions as of this release. |
| `OmniRadar-2.8.0-corresponding-source.zip` | Exact dependency source archives, the app source ZIP, helper source/overlays, notices and source index. |
| `OmniRadar-2.8.0-Windows-x64-Portable.zip` | Extract-and-run receiver; USB drivers and optional sharing require the installer. |
| `SHA256SUMS.txt` | SHA-256 digests for the four release files. |

All source downloads are available at no charge from the same release page. Sources and binaries retain their own licences. The corresponding-source archive contains the upstream decoder plus the current Windows patch, Blink plus its current Windows patch, terminal-supervisor/guest-helper source, complete libwdi source/overlays, Cygwin 3.6.12-1, GCC 14.4.0-1 runtime source package, pyModeS 3.7.0, pyserial 3.5, pyais 3.3.1, attrs 26.1.0, PyInstaller 6.22.3, PySide6/Shiboken 6.12.1, QtBase 6.12.1, QtSvg 6.12.1, QtImageFormats 6.12.1, Airframes xng 0.35.1 and the SoapySDR/RTL-SDR/stable-selector build materials. The selected Qt libraries/plugins remain separate replaceable DLLs; the package does not use Qt WebEngine.

The [dependency index](RELEASE-SOURCES.json) records the indexed upstream archives. The corresponding-source download also includes the source and build materials for the FLARM helper and the Airframes xng and SoapySDR receiver components. The bundled source archives are the primary corresponding-source download; upstream URLs provide additional provenance. `BUILDING.md` and the libwdi source `BUILD.md` explain compiler/toolchain versions and local changes. The decoder's Tor-derived smartlist notice and supplementary ZIP licence are retained with their upstream attribution.

The official proprietary `fr24feed` executable, user profiles, keys, receiver history, diagnostic logs and private repository history are excluded from these public files. The installer obtains the vendor component only if the person installing chooses optional sharing.

## In-app updates

**Support → Software updates** offers manual installation and optional automatic installation. Checks run every 12 hours while the Windows app is open and catch up at startup if overdue. Automatic installation is off by default. Downloads require the expected repository (`ufo8mycow14/OmniRadar`), a stable newer version, the `OmniRadar-<version>-Windows-x64-Setup.exe` installer name/size and a matching GitHub SHA-256 digest. A restart countdown can be postponed; saved settings/history and prior receiver state are preserved. Windows elevation may still prompt. No service runs while the app is closed.

## Verification scope

The optional worldwide waypoint layer contains 119,716 historical fixes (cycle 2013.10). The yellow dotted aircraft guide suggests fixes ahead of the observed ground track; it does not show or imply a filed route. Local imports, selection and aircraft warning colours remain available. Not for navigation.

Worldwide emergency aircraft filters use received squawk codes, callsign hints and an optional user-maintained local register. Matches are monitoring aids only and do not represent confirmed emergency dispatches, incident feeds or fire mapping.

The A12E RTL2832U single-interface receiver driver fix and RTL-SDR Blog V4 live Windows reception were verified previously; the 2.5.1 decoder update rejects an unidentified tuner before gain setup. The public installer excludes the proprietary vendor executable and offers its optional verified download.

Past account-side upload confirmation covers the development station only. It does not guarantee acceptance for another receiver, antenna or account. [Linux source checks](../BUILDING.md#linux-x86-64-build-path) used a virtual display and simulated serial devices, not a Linux package or physical receiver. Physical serial AIS, multi-monitor hardware, active vendor MLAT, external email/phone receipt and screen-reader conformance remain unverified. No driver rebinding is performed merely to test an already working device.
