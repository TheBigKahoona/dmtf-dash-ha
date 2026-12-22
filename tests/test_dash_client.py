"""Unit tests for the vendor-neutral DMTF DASH client."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "dmtf_dash"))

import dash_client as dc  # noqa: E402


class TestPowerMappings(unittest.TestCase):
    def test_power_actions_match_dmtf_codes(self) -> None:
        self.assertEqual(dc.POWER_ACTIONS["on"], "2")
        self.assertEqual(dc.POWER_ACTIONS["cycle"], "5")
        self.assertEqual(dc.POWER_ACTIONS["hardoff"], "6")
        self.assertEqual(dc.POWER_ACTIONS["softoff"], "8")
        self.assertEqual(dc.POWER_ACTIONS["reset"], "10")
        self.assertEqual(dc.POWER_ACTIONS["off"], "12")

    def test_power_state_labels(self) -> None:
        self.assertEqual(dc.POWER_STATES["6"], "Off (Hard)")
        self.assertEqual(dc.POWER_STATES["8"], "Off (Soft)")
        self.assertEqual(dc.POWER_STATES["12"], "Off (Soft Graceful)")


class TestXmlHelpers(unittest.TestCase):
    def test_selectors_to_xml_escapes_special_chars(self) -> None:
        xml = dc._selectors_to_xml({"Name": 'a&b<c>"d"'})
        self.assertIn('Name="Name"', xml)
        self.assertIn("a&amp;b&lt;c&gt;", xml)

    def test_find_text_ignores_namespaces(self) -> None:
        xml = '<s:Envelope xmlns:s="urn:s" xmlns:p="urn:p"><s:Body><p:ReturnValue> 4096 </p:ReturnValue></s:Body></s:Envelope>'
        self.assertEqual(dc._find_text(xml, "ReturnValue"), "4096")

    def test_parse_selectors_from_pull(self) -> None:
        xml = """
        <PullResponse xmlns:w="http://schemas.dmtf.org/wbem/wsman/1/wsman.xsd">
          <ServiceProvided>
            <w:SelectorSet>
              <w:Selector Name="Name">power0</w:Selector>
            </w:SelectorSet>
          </ServiceProvided>
          <ManagedElement>
            <w:SelectorSet>
              <w:Selector Name="Name">system0</w:Selector>
            </w:SelectorSet>
          </ManagedElement>
        </PullResponse>
        """
        svc, cs = dc._parse_selectors_from_pull(xml)
        self.assertEqual(svc, {"Name": "power0"})
        self.assertEqual(cs, {"Name": "system0"})


class TestDashClient(unittest.TestCase):
    def _make_client(self) -> dc.DashClient:
        return dc.DashClient(host="192.0.2.10", username="admin", password="secret")

    def test_title_case_digest_header_parsing(self) -> None:
        client = self._make_client()
        ok = client._parse_www_authenticate(
            {"Www-Authenticate": 'Digest Realm="DASH", Nonce="abc123", Qop="auth"'}
        )
        self.assertTrue(ok)
        header = client._build_digest_header()
        self.assertIsNotNone(header)
        assert header is not None
        self.assertTrue(header.startswith("Digest "))
        self.assertIn('realm="DASH"', header)
        self.assertIn("nc=00000001", header)

    def test_send_power_action_return_values(self) -> None:
        cases = [
            ("0", True, False),
            ("4096", True, True),
            ("2", False, False),
        ]
        for rv, expected_ok, expected_async in cases:
            with self.subTest(return_value=rv):
                client = self._make_client()
                client._svc_selectors = {"Name": "power0"}
                client._cs_selectors = {"Name": "system0"}
                resp_xml = f"<Response><ReturnValue>{rv}</ReturnValue></Response>"
                with patch.object(client, "wsman_call", return_value=(200, resp_xml)):
                    result = client.send_power_action("off")
                self.assertEqual(result["ok"], expected_ok)
                self.assertEqual(result["async_job"], expected_async)
                self.assertEqual(result["return_value"], rv)


class TestCimEnumeration(unittest.TestCase):
    def test_parse_multiple_instances_preserves_boundaries(self) -> None:
        xml = """
        <s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"
                    xmlns:n="http://schemas.xmlsoap.org/ws/2004/09/enumeration"
                    xmlns:w="http://schemas.dmtf.org/wbem/wsman/1/wsman.xsd"
                    xmlns:c="http://schemas.dmtf.org/wbem/wscim/1/cim-schema/2/CIM_SoftwareIdentity">
          <s:Body>
            <n:EnumerateResponse>
              <n:Items>
                <c:CIM_SoftwareIdentity>
                  <c:ElementName>NIC Firmware</c:ElementName>
                  <c:VersionString>4.2.46</c:VersionString>
                </c:CIM_SoftwareIdentity>
                <c:CIM_SoftwareIdentity>
                  <c:ElementName>EC Release</c:ElementName>
                  <c:VersionString>1.17.0</c:VersionString>
                </c:CIM_SoftwareIdentity>
              </n:Items>
            </n:EnumerateResponse>
          </s:Body>
        </s:Envelope>
        """
        items = dc._parse_cim_instances(xml)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["ElementName"], "NIC Firmware")
        self.assertEqual(items[0]["VersionString"], "4.2.46")
        self.assertEqual(items[1]["ElementName"], "EC Release")
        self.assertEqual(items[1]["VersionString"], "1.17.0")


if __name__ == "__main__":
    unittest.main()
