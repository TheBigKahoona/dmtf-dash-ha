# dmtf-dash-ha

Out-of-band power control and status monitoring for **DMTF DASH** devices over WS-Man/HTTPS (port 664) — built for **Home Assistant Marketplace** (formerly HACS) and standalone CLI use.

## Status
- **Current Release:** `v0.3.0` — Home Assistant integration scaffold (`custom_components/dmtf_dash`) backed by a vendor-neutral `DashClient` engine (`status`, `on`, `off`, `hardoff`, `reset`, `cycle`).
- **Verified Hardware:** Lenovo ThinkStation P620 (onboard Marvell AQC107 DASH NIC).
- **Target Compatibility:** Any DMTF DASH-compliant endpoint (AMD PRO, Marvell AQC107/AQC113, Realtek RTL8111FP/RTL8168FP/RTL8125BP, Broadcom NetXtreme BCM5762, Qualcomm Snapdragon X).

## Prerequisites (Per Machine)
Before using this integration, you must configure the target computer itself:
1. Update the motherboard BIOS and NIC firmware to the latest version.
2. Enable **DMTF DASH** / out-of-band management in BIOS/UEFI.
3. Create a DASH username and password using your vendor's provisioning tool (each user manages their own credentials per machine).
4. Ensure port **664** (HTTPS/WS-Man) is reachable from your Home Assistant host.

## Installation (Home Assistant)
1. Open **Settings -> Marketplace** (formerly HACS) in Home Assistant.
2. Choose **Add from link** and paste: `https://github.com/TheBigKahoona/dmtf-dash-ha`
3. Install **DMTF DASH**.
4. Go to **Settings -> Devices & Services -> Add Integration -> DMTF DASH**.
5. Enter your **Host/IP**, **Port** (prefilled `664`), **Username**, and **Password**.
   - Setup runs a live `HTTP 200` connection test (first handshake can take 15-30 seconds on some NICs).
   - If the test fails, you can fix the details and retry, or check **Save anyway** to troubleshoot later.

## Entities Created
- **Sensors:** `Power State`, `Command Status`
- **Buttons:** `Query Status`, `Power ON`, `Power Off (Soft)`, `Power Off (Hard)`, `Reset`, `Power Cycle`

## Hardware Quirks Handled
- OpenSSL 3 legacy TLS renegotiation (`OP_LEGACY_SERVER_CONNECT`) and `DEFAULT:@SECLEVEL=0`
- Case-insensitive `WWW-Authenticate: Digest` parsing (handles non-standard Title Case `Realm`, `Nonce`, `Qop`)
- Dynamic `SelectorSet` discovery from `CIM_AssociatedPowerManagementService` with P620 fallbacks
- Digest nonce and `nc` counter caching

## Standalone CLI Usage

    python custom_components/dmtf_dash/dash_client.py --host 192.168.1.30 --user admin --password "<DASH_PASSWORD>" status
    python custom_components/dmtf_dash/dash_client.py --host 192.168.1.30 --user admin --password "<DASH_PASSWORD>" on
    python custom_components/dmtf_dash/dash_client.py --host 192.168.1.30 --user admin --password "<DASH_PASSWORD>" off
    python custom_components/dmtf_dash/dash_client.py --host 192.168.1.30 --user admin --password "<DASH_PASSWORD>" hardoff
    python custom_components/dmtf_dash/dash_client.py --host 192.168.1.30 --user admin --password "<DASH_PASSWORD>" reset
    python custom_components/dmtf_dash/dash_client.py --host 192.168.1.30 --user admin --password "<DASH_PASSWORD>" cycle