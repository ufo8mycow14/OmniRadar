# OmniRadar

**Combining Land Air & Sea** · Open-source ADS-B aircraft tracker and AIS ship tracker for Windows

Follow aircraft and vessels **at the same time, on the same map**. Connect an RTL-SDR USB dongle, a marine AIS receiver or an existing network decoder. Compare flight altitude and speed with vessel course, MMSI and voyage details without switching applications. Local reception needs no tracking-site account.

[Quick start](#quick-start) · [Platforms](#supported-platforms) · [USB devices](#usb-receivers) · [Decoder programs](#decoder-programs-and-network-receivers) · [Online services](#online-platforms-and-data-sharing) · [Technical support](#help-and-support)

![OmniRadar Air + sea: six synthetic ADS-B aircraft, four AIS vessels, the aircraft table and the selected ship’s position and movement](docs/images/omniradar-adsb-ais.png)

*Demo data, real desktop interface.* The yellow labels show flight altitude and speed. The blue symbols are ships. The selected ferry’s details appear on the right. Traffic, callsigns, identifiers and readings in these examples are fictional. Map © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright).

> **Current release:** **OmniRadar 2.7.2** — [Download Windows x64 installer (.exe)](#download-for-windows) · [Run from source](#try-the-source-application) · [Changelog](CHANGELOG.md)

## Quick start

1. **Try it without hardware.** [Start Practice](#try-the-source-application) or choose **Support → Practice with dummy data**. Edit sample receiver settings, filter aircraft and preview an alert without sending anything. Practice is a separate sandbox, not the map shown above.
2. **Start aircraft reception.** In **Settings → Receiver and antenna**, choose a supported 1090 MHz RTL-SDR or a Beast, AVR or SBS stream. Save and select **Start receiver**. Press `Ctrl+Shift+H` to check [Station pulse](docs/STATION-PULSE.md).
3. **Add ships.** Select **Air + sea**. In **Settings → USB receivers and decoders**, add a separate AIS serial input, usually at 38,400 baud, or assign another compatible SDR to AIS. Save and start radio sources. The primary aircraft receiver and extra sources have separate controls.
4. **Compare traffic.** Open **Ships → All targets** and the aircraft list. Select a positioned row to inspect it. A report can contain identity without a location. Leave sharing disabled unless you want to contribute.

[Step-by-step setup](docs/USER-GUIDE.md#setup) · [Two-receiver example](docs/USER-GUIDE.md#mixed) · [No aircraft or ships?](docs/USER-GUIDE.md#troubleshoot)

## Three ways to view the same traffic

**ATC Radar** is the default. Pick **Air**, **Air + sea** or **Sea** to control which traffic is visible. Choosing **Sea** opens **Marine Radar** automatically. Returning to air or mixed traffic restores the previous view. Changing views does not stop reception or change what you share.

| Marine Radar | Map 3D |
| --- | --- |
| ![North-up Marine Radar with four dummy AIS tracks, course vectors and nautical-mile rings](docs/images/omniradar-marine-radar.png) | ![Map 3D with six fictional aircraft raised above their ground positions by reported altitude](docs/images/omniradar-map-3d.png) |
| Approximate nautical-mile rings around the map centre. Local and imported positions use different colours. | A tilted map connects aircraft to their ground positions. You can choose this view for mixed traffic too. |

These displays plot reported data, not radar echoes. Positions may be stale, incomplete or unavailable. **Not for navigation, traffic control, collision avoidance or distress monitoring.**

## Supported platforms

| Platform | What works | What to check |
| --- | --- | --- |
| **Windows x64** | Tested native Qt desktop, Windows package build, local radio and network reception, offline help and protected credential storage. | Use the current source or a matching complete build. USB and I/Q decoding need the appropriate native runtime. |
| **Linux x86-64** | Experimental Python source. Practice, Qt views, simulated concurrent serial inputs and reconnects exercised on a virtual display. | No verified Linux installer or physical USB test. [Build limits](BUILDING.md#linux-x86-64-build-path) · [Credential limits](docs/PROVIDERS.md#credential-storage) |
| **Browser / local API** | Optional web controls and [local HTTP API](docs/API.md) when running the server. The desktop does not need Chrome or WebView. | A browser is a client, not a receiver. Keep control endpoints private. |
| **Raspberry Pi and other receiver hosts** | Can supply compatible decoded network streams or run external feeders. | This is not a tested native ARM desktop build. |
| **macOS, Windows ARM, Android and iOS** | No supported native package in this project. | A working network source or browser does not imply native device support. |

## Try the source application

Use **64-bit Python 3.12**. The source UI, help, practice and supported network/serial inputs do not require a bundled USB decoder. USB/IQ decoding, official registration/upload and a complete offline installer require separately prepared native components; see [Building](BUILDING.md).

```powershell
git clone https://github.com/ufo8mycow14/OmniRadar.git OmniRadar
cd OmniRadar
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-desktop.txt
.\.venv\Scripts\python.exe src/launcher.py --practice
```

The practice workspace starts with fictional aircraft and prefilled receiver, filter, alert and storage examples. It creates no profile and makes no network requests. To open the full desktop application:

```powershell
.\.venv\Scripts\pythonw.exe src/launcher.py
```

`pythonw.exe` avoids a persistent console window. A packaged build uses the windowed `OmniRadar.exe`. Choose a source under **Settings → Receiver and antenna**, save, then **Start receiver**. Do not use the example antenna coordinates for a real receiver.

Linux uses the equivalent virtual-environment commands with `python3` and `.venv/bin/python`. A graphical session and Qt system dependencies are required. See [Linux source checks and limitations](BUILDING.md#linux-x86-64-build-path) before connecting a receiver.

## Download for Windows

[Download OmniRadar 2.7.2 — Windows x64 installer (.exe)](https://github.com/ufo8mycow14/OmniRadar/releases/download/v2.7.2/OmniRadar-2.7.2-Windows-x64-Setup.exe)

[All release files and checksums](https://github.com/ufo8mycow14/OmniRadar/releases/tag/v2.7.2) · [Installation guide](docs/RELEASE.md)

Download the installer, run it, then open **OmniRadar** from the Start menu. Python and a browser are not required. Setup includes the app, combined ATC Radar / Marine Radar / Map 3D views, emergency aircraft filters, offline help and offline USB driver components. To share aircraft reception with Flightradar24, select **Install optional Flightradar24 sharing** during setup; that component downloads directly from its vendor and requires internet access. You can also add it by running setup again later.

This release is for **64-bit Windows**. It is unsigned; no verified-publisher certificate is claimed. Linux binaries and a macOS installer are not available yet.

> This community project is not affiliated with or endorsed by Flightradar24 AB or any other listed service. The optional official `fr24feed` component is proprietary and separately licensed; it is obtained directly from Flightradar24, not redistributed in our installer. The app, dependency source archives, build instructions and licences are available with the release.

## USB receivers

Open **Settings → USB receivers and decoders** to add up to eight additional profiles. Mix supported air and sea decoders on separate USB radios, connect a USB serial AIS receiver, or use decoded network inputs. No slot is reserved for FLARM. Each active decoder needs its own compatible device. Australian [FLARM](docs/USER-GUIDE.md#flarm) remains an optional separate setup, not the purpose of a second receiver.

Use a suitable **1090 MHz antenna**. A receiver listing alone does not prove that its tuner or driver can receive aircraft.

| USB device / family | Support status | Driver notes |
| --- | --- | --- |
| **RTL-SDR Blog V4** | Live reception tested on Windows x64 | WinUSB on the SDR interface; the decoder includes Blog V4 support. |
| **A12E RTL2832U ADS-B / Mode-S (`0BDA:2832`)** | Live reception tested on Windows x64 | Single-interface WinUSB setup is supported by the bundled driver helper. |
| **RTL2832U with R820T / R820T2** | Intended compatible family; each other model remains unverified on hardware | Includes common Blog V3-style and generic RTL-SDR dongles when their hardware/IDs are compatible. |
| **USB IDs `0BDA:2832` and `0BDA:2838`** | Composite interface 0; also single-interface `0BDA:2832` | Complete Windows setup checks these devices and preserves an existing working WinUSB binding. Composite parents and other interfaces are excluded. |
| Other receivers with **Beast, AVR or SBS** output | Use the supported network/serial input instead of direct USB | Decoded SBS is display/SBS-forwarding only; it cannot reconstruct raw frames or feed the vendor service. |
| **FlightAware Pro Stick / Pro Stick Plus**, **ADSBExchange Orange / Blue** | Conditional RTL-SDR compatibility, not individually validated | Check the exact USB identity, tuner, driver and antenna. A 1090 MHz filter may block AIS or ACARS. |
| **dAISy** and compatible USB serial NMEA receivers | Supported AIS serial input, not a direct RTL-SDR device | Use the manufacturer’s serial driver, not WinUSB. |

**External decoder required:** Airspy R2 / Mini, Airspy HF+ Discovery, SDRplay RSP and HackRF One are not native USB choices. For LimeSDR, USRP, bladeRF or FUNcube, likewise check that your separate software can deliver an accepted decoded format. Naming a family here does not certify a model, driver or frequency band.

## Decoder programs and network receivers

Already feeding a network? Leave your existing decoder in control of its tuner and connect OmniRadar to a spare **output**. Use the documented format and port for your software and firmware, not the dashboard URL.

| Equipment or program | Connection to OmniRadar | Important distinction |
| --- | --- | --- |
| **dump1090**, **dump1090-fa**, **readsb**, **FlightAware PiAware**, **FlightFeeder** | Beast binary TCP `30005`, AVR TCP `30002` or SBS / BaseStation TCP `30003` where enabled. | Common examples, not universal defaults. SBS cannot reproduce raw frames or timing. |
| **Plane Finder Radar Stick** with **Plane Finder Client** | Use third-party Beast TCP output `30055` where available. | The Plane Finder Radar dashboard is not a Beast stream. |
| **Jetvision Radarcape**, **Air!Squitter**, **Mode-S Beast USB** | Use an available Beast, AVR or SBS network/serial output. Radarcape also offers a read-only HTTP aircraft list. | A snapshot is not a timestamped feeder input. Check your receiver’s documented output. |
| **dAISy** or another USB serial AIS receiver | NMEA 0183 `!AIVDM` on the data COM port or Linux serial device. Match the receiver baud rate. | Serial framing and reconnection tested with simulated inputs; physical dAISy and live AIS reception not verified. |
| **AIS-catcher** and compatible marine decoders | Use decoded AIS NMEA through a matching TCP or UDP profile. | Local decoder output is distinct from AIS-catcher community API access. |
| **Airframes xng**, **acarsdec**, **dumpvdl2**, **vdlm2dec**, **dumphfdl** | Use the matching local decoder or supported decoded JSON lines through a radio-source profile. | Check the producer’s actual schema and transport. Do not send raw I/Q to a JSON or NMEA listener. |
| **Recorded I/Q** | Use a compatible unsigned 8-bit recording and the native decoder. | Playback history stays separate from live reception and does not qualify for sharing. |

[Receiver and protocol guide](docs/USER-GUIDE.md#inputs) · [FlightAware, Flightradar24, OpenSky and Plane Finder hardware](docs/ADSB-RECEIVER-HARDWARE.md) · [Airframes hardware and wiring examples](docs/AIRFRAMES-HARDWARE.md)

## Online platforms and data sharing

**Settings → Data sharing** has five aviation tabs and fourteen marine tabs. A tab is a place to configure or investigate a connection, not proof of an active partnership. **Upload**, **lookup** and **incoming map data** have separate permissions. Check your station assignment, region, account limits and costs before enabling anything.

### Aircraft tracking services

| Platform | Contribute local observations | Retrieve information |
| --- | --- | --- |
| **Flightradar24** (Flight Radar 24 / FR24) | Optional official `fr24feed` component and station key. | Separate Flightradar24 API token, area and limits. |
| **Plane Finder** (PlaneFinder) | Opt-in observation uploads using a receiver code. | Separate API key for positions and named flights; upload responses may include aircraft details. |
| **FlightAware** | External PiAware feeder on the timestamped Beast output. | AeroAPI regional positions and named flights with appropriate access. |
| **OpenSky Network** | External compatible OpenSky feeder. | Regional states where permitted; anonymous or OAuth access. |
| **Airframes** | Supported radio reports, not 1090 MHz ADS-B or 978 MHz UAT uploads. | Aircraft selection lookup, [catalogue](docs/AIRFRAMES-CATALOG.md) and supported message tools. |

Set regional requests, eligible providers and local caps in **Settings → API Data**. Imported aircraft are a display layer, not local radio observations. Provider results do not establish receiver coverage or upload credit. [Provider setup](docs/PROVIDERS.md#aviation) · [Share one receiver with three networks](#share-one-receiver-with-three-networks)

### AIS ship tracking and marine services

| Settings tabs | Available route or prerequisite |
| --- | --- |
| **AISHub** and **AIS-catcher community** | Assigned contribution settings and separate eligible position requests. Automatic requests alternate when both qualify. Local AIS has priority. |
| **VesselFinder**, **MyShipTracking**, **MarineTraffic**, **ShipXplorer**, **PocketMariner / Boat Beacon** | Confirm station approval, protocol, host and assigned port before using a serial AIS relay. No bundled commercial positions API. |
| **aprs.fi** | Opt-in HTTPS position uploads from local serial AIS. Voyage sharing requires separate consent. Not an aprs.fi lookup client. |
| **FleetMon**, **Shiptracker.live**, **CruiseMapper**, **VesselsValue**, **Spire Maritime**, **Kpler** | Configuration references only until the operator confirms your arrangement. No verified general-purpose feed or API access is promised. |

Ordinary UDP relay traffic is **not encrypted** and can include safety messages. Keep destinations off unless approved. Do not upload imported traffic. [Marine partner checklist](docs/PROVIDERS.md#marine) · [Automatic requests](docs/PROVIDERS.md#automatic-marine-requests) · [aprs.fi uploads](docs/PROVIDERS.md#aprsfi-ais-uploads)

## Worldwide emergency aircraft

Select Airborne emergency aircraft to show only matches reported in flight. All emergency aircraft also includes ground and unknown flight states. Emergency signals isolates transponder alerts from service roles such as water bombers, air ambulances, search and rescue, and police aviation.

On Windows, open Tools → Emergency aviation to check the evidence and see matches without positions. Add verified registrations or ICAO addresses under Aircraft register. Callsigns suggest a role, not a confirmed mission. The filter works worldwide but only sees available reports. It does not map fires or incidents.

## Features

- **Aircraft:** identify ADS-B / Mode S traffic by ICAO, callsign, altitude, speed, track and squawk. Search, save filters, inspect paths, airport proximity and aviation waypoints, or detach the list and details panels.
- **Ships:** choose from 28 columns, including MMSI, name, course, speed, dimensions, voyage and receiver information when broadcast. Inspect decoded AIS reports, safety messages and weather separately from aircraft ACARS. **WX** opens a compact weather card at the bottom of the map.
- **Alerts:** watch aircraft and emergency codes or configure independent [ship alerts](docs/USER-GUIDE.md#shipping) for selected MMSIs, proximity, speed, beacons, messages and weather. Quiet hours and cooldowns apply. Aircraft alerts can also use email, ntfy, Discord and HTTPS webhooks.
- **Reception:** follow the past minute in five-second bars, compare tuning samples, review encounters, limit history and rotating logs, and export aircraft or statistics to CSV. **Quiet input** means 30 seconds without an accepted report.
- **Land and other radio reports:** compatible xng profiles include APRS / AX.25, end-of-train telemetry, weather radiosondes, maritime DSC and NAVTEX. Decoding does not imply live road or rail tracking, a map layer for every mode, or a provider upload route. [Additional radio modes](#airframes-and-additional-radio-sources)
- **Privacy:** display filters do not stop sharing. Map tiles, software updates, Airframes lookups and Wikimedia Commons photos can contact external services. Review [network and credential settings](docs/USER-GUIDE.md#privacy) before selecting real traffic.

[Map controls](docs/USER-GUIDE.md#map) · [Aircraft symbols](docs/images/aircraft-symbols.png) · [Waypoints](docs/WAYPOINTS.md) · [Conflict estimates](docs/CONFLICT-ALERTS.md) · [Australian FLARM](docs/FLARM-INTEGRATION.md) · [Practice example](docs/images/practice-alert.png)

## Keep the app up to date

Open **Support → Software updates**, or **Updates** in the bottom bar. The Windows app checks published GitHub releases every 12 hours while running and checks at startup when overdue. Checks can be disabled; no background service runs while the app is closed.

Choose **Download update**, then **Install and restart**, or opt into **Automatically download and install updates**. Automatic installation is off by default, provides a 60-second countdown and a **Postpone this version** option, and waits while settings are being edited. The download's size and SHA-256 digest must match GitHub. Saved settings/history are retained and reception resumes if it was running. Windows elevation prompts still apply. A Git push alone does not distribute an update: publish a stable release with its matching Windows installer.

## Help and support

Open **Support → Setup guide** to connect your first input or **Support → Technical support** to diagnose a problem. `F1` opens the offline manual. Search with `Ctrl+K`, follow a related article and return with `Alt+Left`. **Save full guide** exports the same 50 topics as the [online user guide](docs/USER-GUIDE.md).

![Offline OmniRadar support centre with searchable setup instructions, Air + sea, troubleshooting and Get support shortcuts](docs/images/omniradar-setup.png)

| Symptom | Start here |
| --- | --- |
| Device missing, tuner unavailable or COM port busy | [Check USB and driver assignments](docs/USER-GUIDE.md#usb-faults) |
| Aircraft count increasing but map empty | [Check reception, filters and position](docs/USER-GUIDE.md#reception) |
| No ships, missing names or blank WX | [Check AIS messages, position age and weather](docs/USER-GUIDE.md#ship-faults) |
| Sharing appears connected but no credit | [Check the direction, credential and provider dashboard](docs/USER-GUIDE.md#provider-setup) |
| Moving or upgrading a station | [Back up and recover a matching profile](docs/USER-GUIDE.md#recovery) |

Still stuck? Use **Support → Copy support report template**. Add your device model, software version, steps and expected result. [Remove private information](docs/USER-GUIDE.md#support-request) before [opening an issue](https://github.com/ufo8mycow14/OmniRadar/issues). Do not post keys, coordinates, raw messages, databases or live station screenshots.

[Build and test](BUILDING.md) · [Architecture](docs/ARCHITECTURE.md) · [Local API](docs/API.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

## Share one receiver with three networks

Use a live USB receiver, a Beast TCP/serial stream or receiver-timestamped AVR from your own receiver. The app can supply FlightAware PiAware and the OpenSky feeder with the same timestamped radio messages while its official Flightradar24 feeder runs independently. You can use one supported Linux or Raspberry Pi host for both external clients. An aircraft-data API subscription is unnecessary.

1. Stop the receiver. Open **Settings → Data streams and operation** and enable **Share live Beast data with a feeder**. The dedicated port defaults to **31005**. Choose **Local network** if the clients run on another machine, or **This PC only** for clients that can reach the receiver's loopback address. Save the data settings. The output carries unauthenticated TCP on the selected interface, so use a trusted network.
2. Under **Settings → Data sharing → Aviation → Flightradar24**, enable the official feeder with your existing sharing key or complete registration. For a T-feed contributing to other networks, Flightradar24 asks operators to turn off both FR24 MLAT options. Save and start the receiver. [Flightradar24 T-feed instructions](https://support.fr24.com/support/solutions/articles/3000115339-how-to-disable-mlat-on-t-feeds-)
3. On the **FlightAware** feeder host, configure PiAware with `receiver-type other`, `receiver-host` set to the receiver PC's reachable address and `receiver-port` set to `31005` (or your chosen port). Apply the settings and restart PiAware. Claim the feeder in your FlightAware account if it is new. [PiAware external receiver settings](https://www.flightaware.com/adsb/piaware/advanced_configuration) · [Claim a FlightAware feeder](https://www.flightaware.com/adsb/piaware/claim)
4. On the **OpenSky Network** feeder host, install `opensky-feeder` on Debian or Ubuntu, or run `sudo dpkg-reconfigure opensky-feeder` for an existing installation. Set **Dump1090 Feeder Host** to the receiver PC's address and **Dump1090 Feeder Port** to the same port you chose in the app. If using the SDR Enthusiasts container instead, set `BEASTHOST` and `BEASTPORT` explicitly, enter your OpenSky username and antenna coordinates, supply altitude in metres above sea level and retain the assigned feeder serial across restarts. [OpenSky Debian feeder](https://opensky-network.org/feed/debian) · [OpenSky container settings and initial serial setup](https://github.com/sdr-enthusiasts/docker-opensky-network)

If you already use Docker Desktop with Linux containers on the receiver PC, the SDR Enthusiasts PiAware and OpenSky containers also document external Beast inputs. Use the app's **Local network** setting, set both containers' `BEASTHOST` to `host.docker.internal` and `BEASTPORT` to the configured port. In the PiAware container use its documented `RECEIVER_TYPE=relay` configuration. The containers do not need the USB device. [PiAware container example](https://github.com/sdr-enthusiasts/docker-piaware#example-docker-composeyml-with-external-mode-sbeast-provider) · [Docker Desktop host networking](https://docs.docker.com/desktop/features/networking/networking-how-tos/)

Once aircraft are being received, check each account for recent station data. The app shows local feeder connections, and a single client such as PiAware can open several connections. The connection count cannot establish which provider credited the station. If no clients connect, check the receiver is running with a supported input, the port matches on both ends and the feeder host can reach the selected interface. Recorded I/Q, practice traffic, FLARM tracks, API results, SBS reports and untimestamped AVR messages stay off this dedicated output.

## Airframes and additional radio sources

In the desktop app, select **Settings → Airframes and radio sources…**. Its **Airframes**, **Radio sources** and **Decoded reports** tabs configure sharing, lookup and additional reception. In the browser, open **Settings → Data sharing → Airframes** for account options and **Settings → USB & radio decoders** for sources. Sharing and aircraft lookup are independent controls. New settings enable lookup by default; a saved disabled preference stays disabled. Select a live locally received aircraft to request Airframes identity and a narrowly matched recent flight record for its exact ICAO address and locally observed callsign. Available details can include the provider's flight number, airline only when supplied, origin/destination, and departure/arrival times labelled actual, estimated or scheduled. Retry the lookup or reselect the aircraft to try again. Your local reception data continues to update while the remote lookup runs. A saved read-only account key is optional and only applies where Airframes grants account access; this application does not issue keys. Provider availability and quotas may limit requests. On Windows a saved key is protected using the operating system's credential protection; the web panel does not return it. The [Airframes API catalogue](docs/AIRFRAMES-CATALOG.md) describes the on-demand query browser and its bounds. The optional ACARS decode operation sends the supplied label/text to Airframes. Airframes feed sharing remains a separate opt-in.

Airframes sharing is separate from both public lookups and account API access. It does not require an API key. Choose a unique station ID for each shared profile and enable sharing globally and for that profile. After its first live report creates the station, open [Claim this station](https://app.airframes.io/myip) from the same public internet address used by the feeder. Confirm recent credited data in your Airframes account. A local **sent** status only means the client transmitted; it does not confirm station credit.

The documented Airframes destination routes include ACARS JSON over UDP 5550; VDL2 JSON over UDP 5552 or JSON-lines TCP 5553 (dumpvdl2), and vdlm2dec JSON over UDP 5555; HFDL JSON over TCP or UDP 5556; Inmarsat Aero L JSON over UDP 5571 and Aero C JSON over UDP 5561; Iridium aviation ACARS JSON-lines over TCP 5590; verified AIS JSON batches over HTTP 5599 or received `!AIVDM` NMEA over UDP 5597 (own-vessel `!AIVDO` and GPS stay local); and Airframes-format radiosonde JSON over UDP 5573. Iridium is available in this app as an external aviation ACARS TCP input. The AIS HTTP format accepts a `stationid`; raw NMEA is credited by public IP and cannot carry a custom station ID.

The Airframes xng decoder is optional in source builds and included in the complete Windows package. Its local modes are ADS-B, UAT, ACARS, VDL Mode 2, HFDL, Inmarsat Aero/Aero-C/STD-C (EGC), AIS, COSPAS-SARSAT 406 MHz, maritime DSC, NAVTEX, weather radiosondes, ADS-L, VDES, DME, VOR, ILS, APRS/AX.25, end-of-train telemetry and radio time signals. Airframes feed eligibility is narrower: xng ACARS, VDL2, HFDL, Aero/Aero-C, AIS and radiosonde formats have documented routes. Iridium aviation ACARS is available only as an external TCP JSON-lines source, not a local xng mode. Airframes explicitly does not accept ADS-B or UAT feeds; other locally decoded modes are not automatically Airframes feeds. See the [user guide](docs/USER-GUIDE.md#airframes-radio-sources).

Up to eight additional source profiles are available. The attached USB device selector currently exposes RTL-SDR only. A physical RTL-SDR can be assigned to only one active source and cannot also be assigned to the primary ADS-B/FLARM receiver. The complete Windows package includes verified SoapySDR/RTL-SDR sidecars, the stable RTL port-path selector and app-local Microsoft Visual C++ runtime 14.44.35211 for xng; the selected RTL-SDR still needs WinUSB. The selector uses a unique serial where available and stable port identity for devices with blank or duplicate serials. This lets the same physical tuner remain selected when enumeration order changes. Builds without the verified stable module use the selector behavior their UI reports. A stable identity identifies a USB port; it does not prove radio reception. A dedicated SDR is recommended for ACARS, VDL2 and HFDL when the main ADS-B RF filter blocks those bands. The xng process sets `SOAPY_SDR_ROOT` and its library `PATH` to the bundled sidecar. See [building a complete Windows package](BUILDING.md#complete-windows-package).

## Project status

See the [changelog](CHANGELOG.md) and [build verification notes](BUILDING.md) for version-specific scope. External delivery, MLAT participation and provider credit must be checked separately. An upload counter does not guarantee acceptance.

## Licence and credits

OmniRadar is independent community software. Product names identify compatibility or configuration options, not sponsorship or endorsement.

Copyright © 2026 **Kieran O'Rourke**. Project-authored controller/UI and documentation are open source under the **GNU General Public License, version 3 or later**. See [LICENSE](LICENSE) and [COPYRIGHT](COPYRIGHT).

Third-party code/data retain their own terms. The optional official feeder is proprietary and is **not included** in the public source repository. Qt/PySide6, pyModeS, pyserial, decoder/runtime components, OurAirports and OpenStreetMap are credited in [Third-party notices](THIRD-PARTY-NOTICES.md). Publishing source does not grant rights to redistribute every optional binary dependency.
