"""Vendor-neutral DMTF DASH (WS-Man over HTTPS) client.

Designed for direct import by Home Assistant (dmtf-dash-ha) and standalone CLI use.
Handles common embedded NIC quirks:
  - OpenSSL 3 legacy TLS renegotiation (OP_LEGACY_SERVER_CONNECT), SECLEVEL=0,
    and OP_IGNORE_UNEXPECTED_EOF
  - Case-insensitive HTTP Digest auth header parsing (e.g., Marvell AQC107 Title Case)
  - Dynamic SelectorSet discovery from CIM_AssociatedPowerManagementService
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import http.client
import os
import re
import ssl
import sys
import threading
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any
from xml.sax.saxutils import escape, quoteattr

ASSOC_URI = "http://schemas.dmtf.org/wbem/wscim/1/cim-schema/2/CIM_AssociatedPowerManagementService"
PWR_URI = "http://schemas.dmtf.org/wbem/wscim/1/cim-schema/2/CIM_PowerManagementService"
CS_URI = "http://schemas.dmtf.org/wbem/wscim/1/cim-schema/2/CIM_ComputerSystem"

ENUMERATE_ACTION = "http://schemas.xmlsoap.org/ws/2004/09/enumeration/Enumerate"
PULL_ACTION = "http://schemas.xmlsoap.org/ws/2004/09/enumeration/Pull"
POWER_CHANGE_ACTION = f"{PWR_URI}/RequestPowerStateChange"

POWER_STATES: dict[str, str] = {
    "2": "On",
    "3": "Sleep (Light)",
    "4": "Sleep (Deep)",
    "5": "Power Cycle",
    "6": "Off (Hard)",
    "7": "Hibernate",
    "8": "Off (Soft)",
    "10": "Reset",
    "12": "Off (Soft Graceful)",
}

POWER_ACTIONS: dict[str, str] = {
    "on": "2",
    "off": "12",        # Off (Soft Graceful)
    "softoff": "8",     # Off (Soft)
    "hardoff": "6",     # Off (Hard)
    "reset": "10",
    "cycle": "5",
}


class DashError(Exception):
    """Base exception for DMTF DASH client errors."""


def _build_legacy_ssl_context() -> ssl.SSLContext:
    """Create an SSL context compatible with older embedded DASH TLS stacks."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
    except ssl.SSLError:
        ctx.set_ciphers("DEFAULT")
    ctx.options |= getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4)
    ctx.options |= getattr(ssl, "OP_IGNORE_UNEXPECTED_EOF", 0)
    return ctx


def _local_name(tag: str) -> str:
    """Strip XML namespace prefix from an ElementTree tag."""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _find_text(xml_text: str, local_name: str) -> str | None:
    """Return stripped text of the first XML element matching local_name."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None

    for elem in root.iter():
        if _local_name(elem.tag) == local_name and elem.text is not None:
            text = elem.text.strip()
            if text:
                return text
    return None


def _parse_selectors_from_pull(xml_text: str) -> tuple[dict[str, str], dict[str, str]]:
    """Extract Service and ManagedElement SelectorSets from a PullResponse."""
    svc_selectors: dict[str, str] = {}
    cs_selectors: dict[str, str] = {}

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return svc_selectors, cs_selectors

    for elem in root.iter():
        name = _local_name(elem.tag)
        if name not in ("ServiceProvided", "ManagedElement"):
            continue

        extracted: dict[str, str] = {}
        for sel in elem.iter():
            if _local_name(sel.tag) == "Selector" and "Name" in sel.attrib and sel.text:
                extracted[sel.attrib["Name"]] = sel.text.strip()

        if name == "ServiceProvided" and extracted:
            svc_selectors = extracted
        elif name == "ManagedElement" and extracted:
            cs_selectors = extracted

    return svc_selectors, cs_selectors


def _parse_cim_instances(xml_text: str) -> list[dict[str, Any]]:
    """Parse WS-Man Enumerate/Pull responses into one dict per CIM instance."""
    instances: list[dict[str, Any]] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return instances

    for elem in root.iter():
        if _local_name(elem.tag) != "Items":
            continue
        for item in list(elem):
            props: dict[str, Any] = {}
            namespace = item.tag.split("}", 1)[0].lstrip("{") if "}" in item.tag else None
            if namespace:
                props["_namespace"] = namespace
            props["_class"] = _local_name(item.tag)

            for child in list(item):
                key = _local_name(child.tag)
                selectors: dict[str, str] = {}
                for sel in child.iter():
                    if _local_name(sel.tag) == "Selector" and "Name" in sel.attrib and sel.text:
                        selectors[sel.attrib["Name"]] = sel.text.strip()
                if selectors:
                    props[key] = selectors
                elif child.text is not None:
                    val = child.text.strip()
                    if val:
                        props[key] = val
            if props:
                instances.append(props)

    return instances


def _selectors_to_xml(selectors: dict[str, str]) -> str:
    """Serialize a SelectorSet dict with proper XML escaping."""
    return "".join(
        f"<w:Selector Name={quoteattr(key)}>{escape(val)}</w:Selector>"
        for key, val in selectors.items()
    )


@dataclass
class DashClient:
    """Thread-safe DMTF DASH WS-Man client."""

    host: str
    username: str
    password: str
    port: int = 664
    timeout: float = 15.0
    path: str = "/wsman"
    _ssl_ctx: ssl.SSLContext = field(default_factory=_build_legacy_ssl_context, init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _realm: str | None = field(default=None, init=False, repr=False)
    _nonce: str | None = field(default=None, init=False, repr=False)
    _qop: str | None = field(default=None, init=False, repr=False)
    _nc: int = field(default=0, init=False, repr=False)
    _svc_selectors: dict[str, str] | None = field(default=None, init=False, repr=False)
    _cs_selectors: dict[str, str] | None = field(default=None, init=False, repr=False)

    def _build_digest_header(self, method: str = "POST") -> str | None:
        if not self._realm or not self._nonce:
            return None

        self._nc += 1
        nc_hex = f"{self._nc:08x}"
        cnonce = uuid.uuid4().hex[:8]
        ha1 = hashlib.md5(f"{self.username}:{self._realm}:{self.password}".encode("utf-8")).hexdigest()
        ha2 = hashlib.md5(f"{method}:{self.path}".encode("utf-8")).hexdigest()

        if self._qop:
            response = hashlib.md5(
                f"{ha1}:{self._nonce}:{nc_hex}:{cnonce}:auth:{ha2}".encode("utf-8")
            ).hexdigest()
            return (
                f'Digest username="{self.username}", realm="{self._realm}", '
                f'nonce="{self._nonce}", uri="{self.path}", qop=auth, '
                f'nc={nc_hex}, cnonce="{cnonce}", response="{response}"'
            )

        response = hashlib.md5(f"{ha1}:{self._nonce}:{ha2}".encode("utf-8")).hexdigest()
        return (
            f'Digest username="{self.username}", realm="{self._realm}", '
            f'nonce="{self._nonce}", uri="{self.path}", response="{response}"'
        )

    def _parse_www_authenticate(self, headers: dict[str, str]) -> bool:
        wa = ""
        for k, v in headers.items():
            if k.lower() == "www-authenticate":
                wa = v
                break
        if not wa or "digest" not in wa.lower():
            return False

        realm_m = re.search(r'(?i)realm="([^"]+)"', wa)
        nonce_m = re.search(r'(?i)nonce="([^"]+)"', wa)
        qop_m = re.search(r'(?i)qop="([^"]+)"', wa)
        if not realm_m or not nonce_m:
            return False

        self._realm = realm_m.group(1)
        self._nonce = nonce_m.group(1)
        self._qop = qop_m.group(1) if qop_m else "auth"
        self._nc = 0
        return True

    def _post(self, body: bytes, auth: str | None = None) -> tuple[int, dict[str, str], str]:
        conn = http.client.HTTPSConnection(
            self.host, self.port, context=self._ssl_ctx, timeout=self.timeout
        )
        headers = {
            "Content-Type": "application/soap+xml;charset=UTF-8",
            "Content-Length": str(len(body)),
            "Connection": "close",
        }
        if auth:
            headers["Authorization"] = auth

        try:
            conn.request("POST", self.path, body=body, headers=headers)
            resp = conn.getresponse()
            data = resp.read().decode("utf-8", errors="replace")
            return resp.status, dict(resp.getheaders()), data
        finally:
            conn.close()

    def wsman_call(self, action: str, inner_body: str, uri: str, selectors: str = "") -> tuple[int, str]:
        sel_xml = f"<w:SelectorSet>{selectors}</w:SelectorSet>" if selectors else ""
        to_url = escape(f"https://{self.host}:{self.port}{self.path}")
        body = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
            'xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
            'xmlns:w="http://schemas.dmtf.org/wbem/wsman/1/wsman.xsd" '
            'xmlns:n="http://schemas.xmlsoap.org/ws/2004/09/enumeration">'
            f"<s:Header><a:To>{to_url}</a:To>"
            f"<w:ResourceURI>{escape(uri)}</w:ResourceURI>{sel_xml}"
            f"<a:Action>{escape(action)}</a:Action>"
            f"<a:MessageID>uuid:{uuid.uuid4()}</a:MessageID>"
            "<a:ReplyTo><a:Address>http://schemas.xmlsoap.org/ws/2004/08/addressing/role/anonymous</a:Address></a:ReplyTo>"
            f"</s:Header><s:Body>{inner_body}</s:Body></s:Envelope>"
        ).encode("utf-8")

        with self._lock:
            auth = self._build_digest_header()
            status, headers, data = self._post(body, auth=auth)

            # On 401 (first call or expired nonce), parse challenge and retry once.
            if status == 401:
                if not self._parse_www_authenticate(headers):
                    return status, data
                auth = self._build_digest_header()
                status, headers, data = self._post(body, auth=auth)

        return status, data

    def enumerate_instances(self, uri: str, max_elements: int = 100) -> tuple[int, list[dict[str, Any]], str]:
        """Enumerate CIM instances for a ResourceURI using OptimizeEnumeration.

        Returns (http_status, instances, raw_xml).
        """
        inner = (
            "<n:Enumerate>"
            "<w:OptimizeEnumeration/>"
            f"<w:MaxElements>{int(max_elements)}</w:MaxElements>"
            "</n:Enumerate>"
        )
        status, xml_text = self.wsman_call(ENUMERATE_ACTION, inner, uri)
        if status != 200:
            return status, [], xml_text
        return status, _parse_cim_instances(xml_text), xml_text


    def _pull_associated_power_service(self) -> tuple[int, str]:
        status, enum_xml = self.wsman_call(ENUMERATE_ACTION, "<n:Enumerate/>", ASSOC_URI)
        ctx = _find_text(enum_xml, "EnumerationContext")
        if not ctx:
            return status, enum_xml

        pull_body = f"<n:Pull><n:EnumerationContext>{escape(ctx)}</n:EnumerationContext></n:Pull>"
        status, pull_xml = self.wsman_call(PULL_ACTION, pull_body, ASSOC_URI)

        svc_sel, cs_sel = _parse_selectors_from_pull(pull_xml)
        with self._lock:
            if svc_sel:
                self._svc_selectors = svc_sel
            if cs_sel:
                self._cs_selectors = cs_sel

        return status, pull_xml

    def get_power_status(self) -> dict[str, Any]:
        """Query the target's live power state."""
        status, pull_xml = self._pull_associated_power_service()
        code = _find_text(pull_xml, "PowerState")
        if status != 200 or not code:
            return {
                "ok": False,
                "status": status,
                "code": None,
                "state": "Unknown",
                "raw": pull_xml,
            }

        with self._lock:
            svc = dict(self._svc_selectors) if self._svc_selectors else None
            cs = dict(self._cs_selectors) if self._cs_selectors else None

        return {
            "ok": True,
            "status": status,
            "code": code,
            "state": POWER_STATES.get(code, f"Unknown ({code})"),
            "selectors": {
                "service": svc,
                "system": cs,
            },
        }

    def send_power_action(self, command: str) -> dict[str, Any]:
        """Send a DASH power control command (on, off, softoff, hardoff, reset, cycle)."""
        cmd = command.lower()
        if cmd not in POWER_ACTIONS:
            raise ValueError(f"Unsupported command '{command}'. Choose from: {', '.join(POWER_ACTIONS)}")

        with self._lock:
            has_selectors = bool(self._svc_selectors and self._cs_selectors)
        if not has_selectors:
            self._pull_associated_power_service()

        with self._lock:
            svc_selectors = dict(self._svc_selectors) if self._svc_selectors else {
                "Name": "power0",
                "SystemCreationClassName": "CIM_ComputerSystem",
                "SystemName": "system0",
                "CreationClassName": "CIM_PowerManagementService",
            }
            cs_selectors = dict(self._cs_selectors) if self._cs_selectors else {
                "Name": "system0",
                "CreationClassName": "CIM_ComputerSystem",
            }

        code = POWER_ACTIONS[cmd]
        body = (
            f'<p:RequestPowerStateChange_INPUT xmlns:p="{PWR_URI}">'
            f"<p:PowerState>{escape(code)}</p:PowerState>"
            "<p:ManagedElement>"
            "<a:Address>http://schemas.xmlsoap.org/ws/2004/08/addressing/role/anonymous</a:Address>"
            f"<a:ReferenceParameters><w:ResourceURI>{CS_URI}</w:ResourceURI>"
            f"<w:SelectorSet>{_selectors_to_xml(cs_selectors)}</w:SelectorSet>"
            "</a:ReferenceParameters></p:ManagedElement></p:RequestPowerStateChange_INPUT>"
        )

        status, resp_xml = self.wsman_call(
            POWER_CHANGE_ACTION, body, PWR_URI, _selectors_to_xml(svc_selectors)
        )
        return_value = _find_text(resp_xml, "ReturnValue")
        accepted_async = status == 200 and return_value == "4096"
        ok = status == 200 and return_value in ("0", "4096")

        return {
            "ok": ok,
            "async_job": accepted_async,
            "status": status,
            "command": cmd,
            "return_value": return_value,
            "raw": resp_xml,
        }


def _main() -> int:
    parser = argparse.ArgumentParser(description="DMTF DASH power control CLI")
    parser.add_argument("--host", required=True, help="Target DASH IP or hostname")
    parser.add_argument("--port", type=int, default=664, help="DASH HTTPS port (default: 664)")
    parser.add_argument("--user", required=True, help="DASH username")
    parser.add_argument(
        "--password",
        default=os.environ.get("DASH_PASSWORD"),
        help="DASH password (omit to prompt securely, or set DASH_PASSWORD env var)",
    )
    parser.add_argument("--timeout", type=float, default=15.0, help="Request timeout in seconds")
    parser.add_argument(
        "command",
        nargs="?",
        default="status",
        choices=["status", *POWER_ACTIONS.keys()],
        help="Action to run (default: status)",
    )
    args = parser.parse_args()

    password = args.password or getpass.getpass("DASH Password: ")

    client = DashClient(
        host=args.host,
        port=args.port,
        username=args.user,
        password=password,
        timeout=args.timeout,
    )

    if args.command == "status":
        result = client.get_power_status()
        if result["ok"]:
            print(f"PowerState: {result['state']} (HTTP {result['status']})")
            return 0
        print(f"Error (HTTP {result['status']}): {result['raw']}")
        return 1

    result = client.send_power_action(args.command)
    suffix = " (job accepted asynchronously)" if result.get("async_job") else ""
    print(f"Command '{args.command}' sent -> HTTP {result['status']} | ReturnValue: {result['return_value'] or 'none'}{suffix}")
    if not result["ok"]:
        print(result["raw"])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_main())
