# OmniRadar receiver and provider connections

Receiving, contributing and requesting API data are three different actions. No website signup or account benefit is implied by selecting a provider. Ask the network to confirm the station, data rights and access plan. Keep private keys in the relevant settings panel, not in a script, URL, screenshot or environment template.

## Credential storage

On Windows, OmniRadar uses the current user's Windows Data Protection API (DPAPI). The experimental Linux source build cannot save credentials in **API Data**, a Plane Finder sharing code or an Airframes API key. OpenSky requests without a login are separate from authenticated requests. A successful test with a simulated provider does not mean you can save a provider key on Linux.

The separate Flightradar24 sharing key and API token, marine settings and alert credentials use private files on Linux, not Windows encryption. Keep the entire profile private, including backups. You do not need any of these credentials to use Practice or monitor local serial AIS input.

## Aviation

In the desktop app, open **Settings → Data sharing → Aviation** and select Flightradar24, Plane Finder, FlightAware, OpenSky Network or Airframes. The browser lists these under **Settings → Data sharing**. The FlightAware and OpenSky tabs edit the same contributor output; configure the separate clients against that one port. Incoming API requests have separate controls under **Settings → API Data**.

| Service | Send observations | Display data and limits |
| --- | --- | --- |
| Flightradar24 | Optional official feeder and station sharing key. The vendor-free installer does not contain the proprietary feeder. | Separate [FR24 API](https://fr24api.flightradar24.com/) token, area, refresh and result limits. Native catalogue requests are manual. Not a fallback for other providers. |
| Plane Finder | Opt-in sharing with the receiver code. Returned metadata is optional and can be absent. | Separate API key for regional positions and named flights. A receiver code is not an API key. [Receiver account](https://planefinder.net/account/receivers). |
| FlightAware / PiAware | Connect the separate [PiAware client](https://github.com/flightaware/piaware) to the timestamped Beast output. PiAware is the feeder, not a second data provider. | [AeroAPI](https://www.flightaware.com/commercial/aeroapi/) key for regional positions and named flights. Check plan and endpoint entitlement first. |
| OpenSky Network | Use a separately provisioned compatible feeder on the Beast output. | [OpenSky states](https://openskynetwork.github.io/opensky-api/rest.html): regional positions, anonymous where available or OAuth client ID and secret. No named-flight operation in this adapter. |

The dedicated contributor port defaults to TCP 31005. Keep it off unless required. Limit access to the intended client and trusted network. Do not expose it to the internet. Use timestamped live input, not an SBS position list, imported traffic or practice playback. Check each provider dashboard for accepted uploads. A connected client is not proof of acceptance, MLAT participation, plan eligibility or billing credit. See [receiver sharing](../README.md#share-one-receiver-with-three-networks).

In **API Data**, choose eligible operations, provider spacing and daily/monthly caps. Automatic updates request regional positions only. Balanced requests rotate eligible providers and can fall back. To use only one supplier for a manual request, select it explicitly. A local attempt counter is not a currency or credit meter; providers can bill different amounts per query or page.

## Marine

Open **Settings → Data sharing → Marine** for individual partner tabs. On Windows you can also jump to a partner by name. Use Left and Right on the tabs or, in the browser, Home and End. Drafts stay separate while you switch partners. **Save** applies only to the selected partner. **Discard edits** reloads all destinations. Changes to a shared serial source require stopping the sources and disabling any partner using it first.

For local reception choose **Air + sea** or **Sea**, then **Shipping → AIS sources**. Configure a serial AIS profile, usually 38,400 baud. A physical USB serial device and driver are required. Optional GGA/RMC fixes and own-vessel VDO stay local. Radio reception does not require a contributor account.

**Settings → Data sharing → Marine** has fourteen partner tabs. A tab does not register your station or confirm support. Only enable a partner-assigned public UDP destination after the partner confirms it accepts this transport. UDP sends received AIVDM sentences, including safety messages, unencrypted. The aprs.fi tab also offers a separate HTTPS sender. Leave any unconfirmed destination off. A partner may disclose your position or coverage publicly.

Before changing the serial port, disabling the source or deleting it, stop the sources and disable every destination assigned to that source. Save, make the change, then check the new assignment before opting back in. This prevents a replacement receiver from silently inheriting an upload agreement.

| Partner | What to confirm before enabling |
| --- | --- |
| [AISHub](https://www.aishub.net/join-us) | Check station coverage and public location terms. Registration alone does not qualify for [API access](https://www.aishub.net/api). |
| [AIS-catcher community](https://www.aiscatcher.org/addstation) | For a separate serial receiver choose the non-AIS-catcher UDP option. Use only your assigned host and port, and only what your antenna actually receives. The API key is separate. |
| [VesselFinder](https://stations.vesselfinder.com/become-partner) | Confirm the assigned feed. A Premium website account is not proof of API access. |
| [MyShipTracking](https://api.myshiptracking.com/api-pricing) | Obtain a station assignment and endpoint. The advertised trial credits do not establish an ongoing free contributor API allowance. |
| MarineTraffic | Use a current station assignment. A contributor stream of your own data is not a network-wide REST key. Do not feed a return stream back to a provider. |
| [ShipXplorer](https://www.shipxplorer.com/addcoverage) | Confirm NMEA over UDP and the assigned endpoint in the coverage process. |
| [PocketMariner / Boat Beacon](https://pocketmariner.com/ais-ship-tracking/cover-your-area/set-up-and-ais-shore-station/) | Confirm the UDP destination or request a dedicated station port. A station web view is not a contributor API contract. |
| FleetMon | Confirm current service and station arrangements before using a historical destination. |
| [aprs.fi](https://aprs.fi/page/ais_feeding) | Confirm your account supports JSON AIS submission over HTTPS. Follow the [AIS upload steps](#aprsfi-ais-uploads). The [lookup API](https://aprs.fi/page/api) is separate and not used. |
| Shiptracker.live, CruiseMapper, VesselsValue | No verified self-service receiver or contributor API contract here. Keep disabled pending confirmation. |
| Spire Maritime, Kpler | Ask the current partner network about station provisioning. Do not assume a commercial feed is included. |

### aprs.fi AIS uploads

1. Check the [station instructions](https://aprs.fi/page/ais_feeding) and confirm permission to publish local reception. This sender follows the [GNUAIS JSON AIS format](https://github.com/rubund/gnuais/blob/master/src/out_json.c). It uses only HTTPS on `aprs.fi`, not HTTP, ShipPlotter, a custom URL or an account login. If the assigned submission method differs, leave it off. Compatibility has been tested with synthetic reports, not a live partner account.
2. Stop radio sources. Open **Settings → Data sharing → Marine → aprs.fi**. Select one enabled serial AIS receiver, a public station name and a posting interval of 60–300 seconds. Enter only the **AIS upload password**. Leave it blank to retain a saved password. Do not paste the submission URL. The password is part of the HTTPS request path, so keep it out of screenshots, logs and support requests.
3. **Send by HTTPS** publishes the station name, reception time, MMSI, position and available motion or navigation status from Types 1, 2, 3 and 18. **Also share vessel identity and voyage** permits Type 5 information including name, call sign, IMO number, ship type, destination and draught. Both options start off. GPS, own-vessel reports, raw NMEA, safety messages, network inputs and imported positions are excluded. Do not enable a separate aprs.fi UDP relay at the same time.
4. Save the partner and restart radio sources. **Refresh status** reads local counters only. Posted means HTTP success, not acceptance or station credit. Confirm reception with the partner. Failed batches are discarded. Redirects and most client errors pause sharing until restart. Rate limits delay new batches for an hour; other temporary failures wait five minutes.
5. To withdraw, stop radio sources, clear **Send by HTTPS** and save. **Remove saved password** also disables HTTPS when saved. It does not revoke the password at the provider. Closing Settings discards unsaved HTTPS edits.

### Automatic marine requests

Enable automatic position requests on each eligible tab separately. With both enabled, OmniRadar chooses the least recently queried provider that is due. It leaves at least one minute between scheduled position requests. A service in cooldown is skipped; the other can continue on its own schedule. One provider never receives the other provider’s key or filters. **Get positions** requests only the selected provider. The aviation scheduler is independent.

Only use the contributor benefits approved for your account. No billing or trial service is selected automatically. No imported positions are sent back to either service. The map and Ships panel prefer current local fixes, then the most recent unexpired provider report per vessel. A provider’s last-heard time may not be the time of a GPS fix. These volunteer reports are not for navigation.

### AIS-catcher community

1. Register the real station with the [community map](https://www.aiscatcher.org/addstation). After at least two weeks of genuine reception, the owner may request a key under **Edit your station → API**. Approval is separate. Never forward practice data, replays, another receiver’s internet stream or provider results.
2. After confirming no-cost access, select **Settings → Data sharing → Marine → AIS-catcher**. Confirm eligibility and enter the approved **API key**, not the station sharing code. Leave uploads off if another client already supplies the station. Save either a box no larger than 4° per side or 1–100 comma-separated nine-digit MMSIs, not both.
3. Choose an age of 1–10 minutes and an interval of 120–86,400 seconds. Enable voyage details if wanted. Save, then use **Get positions** or enable automatic requests. Each request uses one page of up to 100 rows. More pages wait for another request. Smaller areas help on busy coasts.
4. The [community API](https://www.aiscatcher.org/community-api) allows 30 calls per hour per key. Allow for other clients. OmniRadar uses incremental polling in the current session and preserves its local cooldown after restarting. If the key is exposed, revoke it on the station page. **Remove the saved key** stops these automatic reads when saved; it does not revoke the key or change a UDP assignment.

### AISHub

1. Stop radio sources and open **Settings → Data sharing → Marine → AISHub**. Save a contributor key. An assigned UDP feed is separate and is not required to check a station.
2. For **Get positions**, save a small area or enter up to 20 comma-separated nine-digit MMSIs or seven-digit IMO numbers per list. Set the maximum age (1–10 minutes) separately from the automatic request interval (60–86,400 seconds). The voyage option controls which identity and voyage fields are retained for display, not which fields the provider transmits. Requests use saved filters, not the open draft.
3. For **Check station**, enter the numeric ID from the station page. This manual check does not require vessel filters and does not save the ID. It shows the last update in UTC, the number of ships received and how many were heard only by that station. This is not proof that this computer delivered data. It does not replace the position list.

Both operations share a one-minute minimum wait. A provider error can extend the wait. The app keeps the automatic interval across restarts. A failed refresh does not discard a still-current position. Fresh local fixes take precedence, and the latest eligible provider report for a vessel can fill a gap. In vessel details, **Identity source** identifies fields retained from local AIS. A provider position never becomes receiver input or triggers a local ship alert. See the [AISHub API and Stations API](https://www.aishub.net/api) for the external field definitions and request limits.

For fields, failure behaviour and request examples see the [local API](API.md). For display settings see [Shipping, messages and weather](USER-GUIDE.md#shipping-messages-and-marine-weather).
