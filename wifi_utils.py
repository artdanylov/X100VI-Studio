"""Windows Wi-Fi helpers (netsh / ipconfig) used by the X100VI remote."""

from __future__ import annotations

import socket
import subprocess
import tempfile
import time
from pathlib import Path
from xml.sax.saxutils import escape

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run(args: list[str], timeout: float = 15.0) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            args,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            creationflags=_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(args, 1, "", str(exc))


def _iter_interfaces() -> list[dict[str, str]]:
    r = run(["netsh", "wlan", "show", "interfaces"])
    out: list[dict[str, str]] = []
    cur: dict[str, str] = {}
    for line in r.stdout.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k, v = k.strip(), v.strip()
        if k == "Name":
            if cur:
                out.append(cur)
            cur = {}
        cur.setdefault(k, v)
    if cur:
        out.append(cur)
    return out


def list_wifi_adapters() -> list[tuple[str, str]]:
    """[(interface_name, description)] from `netsh wlan show interfaces`."""
    adapters = [(i.get("Name", ""), i.get("Description", "")) for i in _iter_interfaces() if i.get("Name")]
    return adapters or [("WiFi", "Default")]


def adapter_has_internet(adapter: str) -> bool:
    """True if adapter is connected to a non-camera network with a Default Gateway."""
    state, ssid, _sig = adapter_state(adapter)
    if state.lower() != "connected":
        return False
    if ssid.upper().startswith("FUJIFILM"):
        return False
    r = run(["ipconfig"])
    in_sec = False
    header = f"adapter {adapter}:"
    for line in r.stdout.splitlines():
        if line and not line.startswith(" "):
            in_sec = line.strip().endswith(header) or line.strip().lower().endswith(header.lower())
            continue
        if in_sec and "Default Gateway" in line and ":" in line:
            gw = line.split(":", 1)[1].strip()
            if gw and gw != "192.168.0.1":
                return True
    return False


def list_wifi_adapter_details() -> list[dict[str, object]]:
    """Return detailed info for each Wi-Fi adapter, including internet status."""
    out: list[dict[str, object]] = []
    for i in _iter_interfaces():
        name = i.get("Name", "")
        if not name:
            continue
        state = i.get("State", "")
        ssid = i.get("SSID", "")
        has_inet = adapter_has_internet(name) if state.lower() == "connected" else False
        out.append(
            {
                "name": name,
                "description": i.get("Description", ""),
                "state": state,
                "ssid": ssid,
                "has_internet": has_inet,
            }
        )
    if not out:
        out.append({"name": "WiFi", "description": "Default", "state": "", "ssid": "", "has_internet": False})
    return out


def pick_camera_adapter(details: list[dict[str, object]] | None = None) -> tuple[str, bool]:
    """Choose default camera adapter: single adapter -> use it; 2+ -> prefer no-internet & ask user."""
    items = details if details is not None else list_wifi_adapter_details()
    if len(items) <= 1:
        return str(items[0]["name"]), False
    # Prefer an adapter already on FUJIFILM, else one without internet, else first.
    for d in items:
        if str(d.get("ssid", "")).upper().startswith("FUJIFILM"):
            return str(d["name"]), True
    for d in items:
        if not d.get("has_internet", False):
            return str(d["name"]), True
    return str(items[0]["name"]), True


def adapter_state(adapter: str) -> tuple[str, str, str]:
    """(state, ssid, signal) for one interface."""
    for i in _iter_interfaces():
        if i.get("Name") == adapter:
            return i.get("State", ""), i.get("SSID", ""), i.get("Signal", "")
    return "", "", ""


def get_adapter_camera_ip(adapter: str, prefix: str = "192.168.0.") -> str:
    """Local IPv4 (camera subnet) of the given adapter, or '' if not connected."""
    r = run(["ipconfig"])
    in_sec = False
    header = f"adapter {adapter}:"
    for line in r.stdout.splitlines():
        if line and not line.startswith(" "):
            in_sec = line.strip().endswith(header) or line.strip().lower().endswith(header.lower())
            continue
        if in_sec and "IPv4" in line and ":" in line:
            ip_val = line.split(":", 1)[1].strip().split("(")[0].strip()
            if ip_val.startswith(prefix):
                return ip_val
    return ""


def any_camera_ip(prefix: str = "192.168.0.") -> str:
    """Fallback: any local IPv4 in the camera subnet."""
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = str(info[4][0])
            if ip.startswith(prefix) and ip != "192.168.0.1":
                return ip
    except OSError:
        pass
    return ""


def tcp_probe(host: str, port: int, src_ip: str = "", timeout: float = 1.5) -> bool:
    try:
        src = (src_ip, 0) if src_ip else None
        with socket.create_connection((host, port), timeout=timeout, source_address=src):
            return True
    except OSError:
        return False


def build_profile_xml(ssid: str, pwd: str, hidden: bool = True) -> str:
    return f"""<?xml version="1.0"?>
<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">
  <name>{escape(ssid)}</name>
  <SSIDConfig>
    <SSID><name>{escape(ssid)}</name></SSID>
    <nonBroadcast>{'true' if hidden else 'false'}</nonBroadcast>
  </SSIDConfig>
  <connectionType>ESS</connectionType>
  <connectionMode>manual</connectionMode>
  <MSM>
    <security>
      <authEncryption>
        <authentication>WPA2PSK</authentication>
        <encryption>AES</encryption>
        <useOneX>false</useOneX>
      </authEncryption>
      <sharedKey>
        <keyType>passPhrase</keyType>
        <protected>false</protected>
        <keyMaterial>{escape(pwd)}</keyMaterial>
      </sharedKey>
    </security>
  </MSM>
</WLANProfile>"""


_added_profiles: set[tuple[str, str, str]] = set()


def add_profile(ssid: str, pwd: str, adapter: str, force: bool = False) -> str:
    pwd_clean = (pwd or "").strip()
    if len(pwd_clean) < 8:
        return f"Using saved Windows Wi-Fi profile for {ssid} on {adapter}."
    key = (adapter, ssid, pwd_clean)
    if not force and key in _added_profiles:
        return f"Profile {ssid} already ready on {adapter}."
    with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False, encoding="utf-8") as f:
        f.write(build_profile_xml(ssid, pwd_clean))
        xml_path = f.name
    try:
        r = run(["netsh", "wlan", "add", "profile", f"filename={xml_path}", f"interface={adapter}"])
        out = (r.stdout or r.stderr).strip()
        if r.returncode == 0:
            _added_profiles.add(key)
        return out
    finally:
        Path(xml_path).unlink(missing_ok=True)


def connect(ssid: str, adapter: str, profile: str | None = None) -> str:
    r = run(["netsh", "wlan", "connect", f"name={profile or ssid}", f"ssid={ssid}", f"interface={adapter}"])
    return (r.stdout or r.stderr).strip()


def connect_profile(profile: str, adapter: str) -> str:
    r = run(["netsh", "wlan", "connect", f"name={profile}", f"interface={adapter}"])
    return (r.stdout or r.stderr).strip()


def disconnect(adapter: str) -> str:
    r = run(["netsh", "wlan", "disconnect", f"interface={adapter}"])
    return (r.stdout or r.stderr).strip()


def wait_connected(ssid: str, adapter: str, timeout: float = 16.0, log=None) -> str:
    """Wait until `adapter` is associated with `ssid` and has a camera-subnet IP."""
    deadline = time.monotonic() + timeout
    attempt = 0
    reissued_count = 0
    while time.monotonic() < deadline:
        attempt += 1
        time.sleep(0.5)
        state, cur_ssid, signal = adapter_state(adapter)
        low_state = state.lower()
        if log and (attempt <= 3 or attempt % 2 == 0 or low_state == "connected"):
            log(f"  [{adapter} #{attempt}] State={state} SSID='{cur_ssid}' Signal={signal}")
        if low_state == "connected" and cur_ssid == ssid:
            for _ in range(6):
                ip = get_adapter_camera_ip(adapter) or any_camera_ip()
                if ip:
                    return ip
                time.sleep(0.25)
        elif low_state == "disconnected" and attempt in (6, 14) and reissued_count < 2:
            reissued_count += 1
            if log:
                log(f"  re-issuing netsh connect #{reissued_count} (adapter missed hidden-SSID probe)")
            connect(ssid, adapter)
        elif low_state in ("associating", "authenticating") and attempt == 14 and reissued_count == 0:
            reissued_count += 1
            if log:
                log("  re-issuing netsh connect (association stalled)")
            connect(ssid, adapter)
    return ""
