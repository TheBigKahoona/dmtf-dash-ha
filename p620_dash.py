import hashlib, http.client, re, ssl, sys, uuid

HOST, PORT, USER = "192.168.1.30", 664, "admin"
PASS = sys.argv[1]
CMD = sys.argv[2].lower() if len(sys.argv) > 2 else "status"

ASSOC_URI = "http://schemas.dmtf.org/wbem/wscim/1/cim-schema/2/CIM_AssociatedPowerManagementService"
PWR_URI = "http://schemas.dmtf.org/wbem/wscim/1/cim-schema/2/CIM_PowerManagementService"
CS_URI = "http://schemas.dmtf.org/wbem/wscim/1/cim-schema/2/CIM_ComputerSystem"

STATES = {"2": "On", "3": "Sleep (Light)", "4": "Sleep (Deep)", "5": "Power Cycle", "6": "Off (Hard)", "7": "Hibernate", "8": "Off (Soft)", "10": "Reset", "12": "Off (Soft)"}
ACTIONS = {"on": "2", "off": "12", "hardoff": "8", "reset": "10", "cycle": "5"}

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE
ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
ctx.options |= getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4)

def wsman(action, inner_body, uri, selectors=""):
    sel_xml = f"<w:SelectorSet>{selectors}</w:SelectorSet>" if selectors else ""
    body = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        f'xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
        f'xmlns:w="http://schemas.dmtf.org/wbem/wsman/1/wsman.xsd" '
        f'xmlns:n="http://schemas.xmlsoap.org/ws/2004/09/enumeration">'
        f'<s:Header><a:To>https://{HOST}:{PORT}/wsman</a:To>'
        f'<w:ResourceURI>{uri}</w:ResourceURI>{sel_xml}'
        f'<a:Action>{action}</a:Action>'
        f'<a:MessageID>uuid:{uuid.uuid4()}</a:MessageID>'
        f'<a:ReplyTo><a:Address>http://schemas.xmlsoap.org/ws/2004/08/addressing/role/anonymous</a:Address></a:ReplyTo>'
        f'</s:Header><s:Body>{inner_body}</s:Body></s:Envelope>'
    ).encode("utf-8")

    def post(auth=None):
        c = http.client.HTTPSConnection(HOST, PORT, context=ctx, timeout=10)
        h = {"Content-Type": "application/soap+xml;charset=UTF-8", "Content-Length": str(len(body)), "Connection": "close"}
        if auth: h["Authorization"] = auth
        c.request("POST", "/wsman", body=body, headers=h)
        r = c.getresponse()
        d = r.read().decode("utf-8", errors="replace")
        c.close()
        return r.status, dict(r.getheaders()), d

    s, hdr, d = post()
    if s == 401:
        wa = hdr.get("WWW-Authenticate") or hdr.get("www-authenticate", "")
        realm = re.search(r'(?i)realm="([^"]+)"', wa).group(1)
        nonce = re.search(r'(?i)nonce="([^"]+)"', wa).group(1)
        ha1 = hashlib.md5(f"{USER}:{realm}:{PASS}".encode()).hexdigest()
        ha2 = hashlib.md5(b"POST:/wsman").hexdigest()
        resp = hashlib.md5(f"{ha1}:{nonce}:00000001:0a4f113b:auth:{ha2}".encode()).hexdigest()
        auth = f'Digest username="{USER}", realm="{realm}", nonce="{nonce}", uri="/wsman", qop=auth, nc=00000001, cnonce="0a4f113b", response="{resp}"'
        s, hdr, d = post(auth)
    return s, d

if CMD == "status":
    s, ex = wsman("http://schemas.xmlsoap.org/ws/2004/09/enumeration/Enumerate", "<n:Enumerate/>", ASSOC_URI)
    m = re.search(r"<[^>]*EnumerationContext[^>]*>([^<]+)</", ex)
    if not m:
        print(f"Error (HTTP {s}): {ex}")
        sys.exit(1)
    s, px = wsman("http://schemas.xmlsoap.org/ws/2004/09/enumeration/Pull", f"<n:Pull><n:EnumerationContext>{m.group(1)}</n:EnumerationContext></n:Pull>", ASSOC_URI)
    ps = re.search(r"<[^>]*PowerState[^>]*>([^<]+)</", px)
    print(f"P620 PowerState: {STATES.get(ps.group(1), ps.group(1)) if ps else 'Unknown'} (HTTP {s})")
elif CMD in ACTIONS:
    code = ACTIONS[CMD]
    selectors = (
        '<w:Selector Name="Name">power0</w:Selector>'
        '<w:Selector Name="SystemCreationClassName">CIM_ComputerSystem</w:Selector>'
        '<w:Selector Name="SystemName">system0</w:Selector>'
        '<w:Selector Name="CreationClassName">CIM_PowerManagementService</w:Selector>'
    )
    body = (
        f'<p:RequestPowerStateChange_INPUT xmlns:p="{PWR_URI}">'
        f'<p:PowerState>{code}</p:PowerState>'
        f'<p:ManagedElement>'
        f'<a:Address>http://schemas.xmlsoap.org/ws/2004/08/addressing/role/anonymous</a:Address>'
        f'<a:ReferenceParameters><w:ResourceURI>{CS_URI}</w:ResourceURI>'
        f'<w:SelectorSet><w:Selector Name="Name">system0</w:Selector>'
        f'<w:Selector Name="CreationClassName">CIM_ComputerSystem</w:Selector></w:SelectorSet>'
        f'</a:ReferenceParameters></p:ManagedElement></p:RequestPowerStateChange_INPUT>'
    )
    s, rx = wsman(f"{PWR_URI}/RequestPowerStateChange", body, PWR_URI, selectors)
    rv = re.search(r"<[^>]*ReturnValue[^>]*>([^<]+)</", rx)
    print(f"Command '{CMD}' sent -> HTTP {s} | ReturnValue: {rv.group(1) if rv else 'none'}")
    if not rv or rv.group(1) != "0":
        print(rx)
else:
    print("Usage: python3 ~/p620_dash.py <password> [status|on|off|hardoff|reset|cycle]")
