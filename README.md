# dmtf-dash-ha

Out-of-band power control and status monitoring for **DMTF DASH** workstations over WS-Man/HTTPS (port 664), built to evolve into a native **Home Assistant (HACS)** integration with downstream **Bitfocus Companion** support.

## Status
- **Current Release:** v0.1.0 — Working standalone Python CLI (status, on, off, hardoff, reset, cycle).
- **Verified Hardware:** Lenovo ThinkStation P620 (onboard Marvell AQC107 DASH NIC).
- **Roadmap:** Dynamic selector parsing for cross-vendor DASH (Realtek, Broadcom, Qualcomm), connection/nonce caching, and a UI-configured HACS integration (`custom_components/dmtf_dash`).

## Hardware Quirks Handled
- OpenSSL 3 legacy TLS renegotiation (`OP_LEGACY_SERVER_CONNECT`) and `DEFAULT:@SECLEVEL=0`
- Case-insensitive `WWW-Authenticate: Digest` parsing (handles non-standard Title Case `Realm`, `Nonce`, `Qop`)
- Full WS-Man `Enumerate` -> `Pull` sequence for live power state queries

## Usage

    python3 p620_dash.py "<DASH_PASSWORD>" status
    python3 p620_dash.py "<DASH_PASSWORD>" on
    python3 p620_dash.py "<DASH_PASSWORD>" off
    python3 p620_dash.py "<DASH_PASSWORD>" hardoff
    python3 p620_dash.py "<DASH_PASSWORD>" reset
    python3 p620_dash.py "<DASH_PASSWORD>" cycle

Edit `HOST`, `PORT`, and `USER` at the top of `p620_dash.py` to match your target machine.
