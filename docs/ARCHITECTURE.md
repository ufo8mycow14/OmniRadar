# OmniRadar architecture

One receiver profile has one owner. The normal desktop uses Qt Widgets and calls the controller in process. It does not need a browser or an HTTP listener. Optional headless mode serves a bundled browser client over authenticated loopback. Both clients consume the same receiver and shipping snapshots; switching views does not restart or reconfigure a radio.

```mermaid
flowchart LR
    radio[ADS-B / Mode S inputs] --> receiver[Receiver and aircraft store]
    radio --> stream[Opt-in timestamped Beast stream]
    stream --> clients[External PiAware or OpenSky client]
    receiver --> local[(Local history and statistics)]
    receiver --> send[Opt-in feeder and Plane Finder]
    ais[Serial NMEA] --> serial[Framing, checksum, fragment assembly]
    serial --> decoder[AIS fields and application framing]
    decoder -->|Complete weather data| observations[Normalise WMO and met/hydro observations]
    observations --> parser[AIS message and vessel stores]
    decoder -->|Other reports or binary fallback| parser
    serial -->|Opt-in received VDM only| partners[Assigned UDP partners]
    serial -->|One opted-in receiver| allowed[Revalidate original VDM group]
    allowed -->|Positions and optional Type 5 only| batches[Bounded latest reports per MMSI]
    batches -->|Live gate and fixed HTTPS endpoint| aprs[aprs.fi JSON AIS]
    extra[Additional radio sources] --> decoder
    extra --> acars[Aircraft message store]
    parser --> fixes[One fix per vessel and receiver, including speed limits]
    fixes -->|Newest connected fix up to ten minutes old| ships[Shipping display merge]
    parser -->|Recent local VDM weather only| wx[Latest report in memory]
    wx -->|One hour maximum| ships
    parser -->|Fresh local AIS only| watches[Ship watches and session events]
    watches --> controller
    schedule[Marine request scheduler] -->|Separate filters and reservation| aishub[AISHub contributor API]
    schedule -->|One page per slot| community[AIS-catcher community API]
    aishub -->|Expiring full listing| remote[Newest eligible report per MMSI]
    community -->|Bounded pages then incremental polls| remote
    remote -->|Never replace a current local fix| ships
    aishub -->|Manual station summary only| controller
    controller -->|Explicit provider or automatic tick| schedule
    provider[Aircraft API adapters] -->|Display only| results[Cached results]
    local --> controller[Controller]
    receiver --> controller
    ships --> controller
    acars --> controller
    results --> controller
    controller --> qt[Qt workers and QPainter map]
    metar[Airport METAR by ICAO code] -->|Separate airport card| qt
    controller --> http[Loopback HTTP adapter]
    http -->|Standard JSON| tools[Local API clients]
    http -->|Opt-in grouped aircraft status| browser[Browser panels and Leaflet map]
```

## Data flow and failure boundaries

- The loopback adapter shares simultaneous status polls only within the same response format. A write disconnects pending reads from subsequent callers. The browser reconstructs field times, ages and sources before rendering. Other clients retain the default JSON format, and the native desktop bypasses the HTTP adapter entirely.
- `native_settings.py` hosts a parent-owned, screen-bounded Qt dialog. Settings pages are distinct from `NativeWorkspacePages`; only monitoring panels participate in docking. The browser uses a native modal dialog with a narrow section selector. Neither client creates a new live receiver when opening settings.
- `ship_panel.py` defines the 28 ship columns and optional per-MMSI detail. `ship_alerts.py` evaluates fresh local reports before the display-only provider merge, independent of the selected projection, filters and panel visibility. Watch preferences use a revision and atomic file replacement. Recent events, rate limits and acknowledgements are session-local. There is no marine forwarding to aircraft alert services.

- `runtime.py` owns the receiver lifecycle. Adapters provide decoded reports or raw messages. A decoded position is not a timestamped raw frame. Display-only results cannot become contributions, statistics, alert evidence or new local reception.
- `radio_sources.py` isolates radio profiles. `ais_reports.py` keeps one identity and latest report per MMSI, plus at most eight sets of position and movement fields, one per receiver. `ais_messages.py` decodes AIS type-specific fields. Text, maritime weather and GPS are distinct from aircraft ACARS.
- The display selects a whole fix, never a mix of coordinates and movement from different reports. A reconnect clears only that receiver’s fix and fragments. Static reports do not refresh positions. Falling back to another connected receiver takes precedence over an imported position and never generates an alert or upload. After the last fix expires, identity and history can remain readable without a marker.
- `marine_exchange.py` keeps UDP output, HTTPS output and the inbound API worker separate. An accepted socket write is not a delivery receipt. The station and vessel requests share one worker and reserve a persisted cooldown before network I/O. A reservation or cooldown write failure stops queued transfers. Only vessel requests advance the automatic schedule. Station checks never replace vessel rows. Configuration changes use a revision and require stopped sources. The overlay retains only unexpired fixes, identifies local identity fields and never enters the outbound queues or local alert engine.
- `aprs_ais.py` decodes only the selected serial receiver’s complete `!AIVDM` group, never a merged track. It keeps the latest valid position and optionally one identity per MMSI, with at most 512 entries total. Older entries are evicted. The sender drops future timestamps and reports older than the posting interval plus five seconds. Stop clears the memory queue. There is no disk spool, redirect, plaintext fallback or retry of a failed batch. The AIS password is used only for the fixed HTTPS submission path; only counters and generic status reach the UI. This output never participates in API rotation.
- `server.py` authenticates every browser request before sharing an in-progress `/api/status` read. Concurrent callers receive the same encoded snapshot. The server detaches that read on completion or after a POST, so new polls do not reuse a completed or pre-write response. No response cache is written to disk.
- `api_data.py` selects eligible aviation adapters by operation, configured caps, spacing and cooldown. A named operation cannot silently incur a charge on another service. The separate Flightradar24 catalogue and map subscription are not part of this rotation.
- `control.py` serialises mutations. Read-only snapshots and long lookups have separate paths. `server.py` checks the host, origin when supplied, bearer token, request framing and JSON shape before dispatch. The native client does not send controller requests over the network.
- `reception.py` keeps the status trend and a session-only change journal. The widgets can lose contact independently. A missing receiver snapshot clears stale traffic; a failed side panel must not imply receiver failure. Pausing a reading view is not a command to stop reception.

## Three map views, one position

The native map tests the pointer against the painted centres, after projection and altitude adjustment. Each symbol has a 44 × 44 logical-pixel target. The nearest centre wins; equal distances follow reverse paint order. Aircraft labels are a fallback. For 64 or more visible ships, the first lookup builds a grid with 44-pixel cells. Subsequent lookups examine at most four cells. Redraws and filter or view changes invalidate the grid. This is a display index, not a second receiver cache.

The browser uses one Leaflet icon builder for aircraft, FLARM and ships. It compensates for the Map 3D vertical scale in the marker size and anchor so the focus rectangle rises with the aircraft. The coordinates and trail remain at ground level. Crowded or overlapping positions can also be selected from the lists.

Traffic selection is separate from the projection. Entering Sea selects Marine Radar once; a feed refresh never resets the display. Leaving Sea restores the earlier Air or Air + sea view. The desktop and browser keep those preferences locally. No display choice starts an input or shares observations.

Marine WX reads one summary from the same local AIS snapshot as the ship list. A monotonic expiry keeps the card independent of clock changes and message list churn. The station reports disconnection rather than implying new measurements. No provider request or sharing queue is involved. The desktop airport card separately caches observations by ICAO code. Automatic requests are spaced ten minutes apart per listed airport; an explicit refresh bypasses that wait. A late reply cannot replace the newly selected airport’s reading.

Marine Radar uses the same flat Web Mercator positions as ATC Radar. A north-up bearing scale and three or four rings use the local map scale at the viewport centre, not an assumed own-ship position. Distances are approximate, especially at high latitudes and wide zooms. The overlay moves with the viewport; the antenna and AIS markers stay at their geographic coordinates. The short course stroke has a fixed length, not a time or distance prediction. Missing positions do not create contacts.

ATC Radar is the default for a fresh workspace and for the old flat-map preference. Its labels show reported values, not predictions. Map 3D is an oblique orthographic view: ground distances in the screen's vertical direction are compressed to 80%, with a separate visual lift of one pixel per 400 ft, capped at 108 pixels. Missing, ground and non-positive altitudes get no lift. Vessels remain on the ground plane. Stems end at reported coordinates, not the elevated aircraft icons. This is not a terrain model, navigation display or air traffic control system.

Projection and traffic scope are separate preferences. The local view choice survives reopening. The workspace owns docking and panel visibility; the receiver owns observations. Tiles are a background dependency, not a position source. Tile providers can see the requested area. The range radar is an offline alternative.

## Upgrades and rollback

The launcher, installer, display names and shortcuts use OmniRadar. Older profile paths, single-instance names and the installer upgrade identifier are compatibility keys. Keep them stable to avoid a second empty profile or two processes writing one history database. Do not rename external providers. For an upgrade, close the owner normally, preserve the existing program and closed profile, verify package hashes, install into the existing directory and confirm fresh local reception. Roll back with the matching prior installer and closed backup if validation fails. Never put profiles, session files, logs, captures, keys or station coordinates in a release archive.

See [API contracts](API.md), [provider boundaries](PROVIDERS.md), [Station pulse](STATION-PULSE.md) and [build instructions](../BUILDING.md).
