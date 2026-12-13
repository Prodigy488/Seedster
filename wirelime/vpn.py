"""Find the VPNs installed on this PC, show whether one is connected, and switch it on or off.

How it works, so nothing here is a surprise:

* **Is a VPN on?**  Windows lists its network adapters; a VPN shows up as one (WireGuard, OpenVPN/TAP, NordLynx, a
  built-in Windows VPN, ...).  If a VPN-looking adapter is up, the VPN is on.  No traffic is inspected.
* **Which VPNs are installed?**  Windows' own VPN connections, OpenVPN profiles, and the well-known VPN apps in the
  list of installed programs.
* **Turn on / off.**  Windows' built-in VPNs use ``rasdial``; OpenVPN GUI and several VPN apps (Mullvad, NordVPN,
  ExpressVPN, Private Internet Access, Windscribe) have a command-line switch which is run for you.  Apps with no
  switch (WireGuard, Proton, Surfshark...) can only be *opened*; WireLime says so instead of pretending.
* Nothing is sent anywhere and no VPN password is ever read or stored by WireLime.
"""
from __future__ import annotations

import ctypes
import glob
import json
import os
import re
import subprocess
from ctypes import wintypes
from dataclasses import dataclass, field

NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# words in an adapter's name or description that mark it as a VPN (lower case)
VPN_WORDS = ("wireguard", "wintun", "tap-windows", "tap-nordvpn", "openvpn", "nordlynx", "nordvpn", "protonvpn", "proton vpn",
             "mullvad", "expressvpn", "lightway", "surfshark", "windscribe", "cyberghost", "private internet access",
             "pia ", "ivpn", "hide.me", "tunnelbear", "hotspot shield", "anyconnect", "cisco", "globalprotect", "pangp",
             "fortinet", "forticlient", "softether", "vpn client", "ipvanish", "purevpn", "vyprvpn", "atlas vpn", "vpn")
# things that look tunnel-ish but are not a privacy VPN
NOT_VPN = ("hyper-v", "vmware", "virtualbox", "vethernet", "loopback", "teredo", "isatap", "6to4", "bluetooth",
           "wi-fi direct", "tailscale", "zerotier", "docker", "wsl", "wan miniport", "kernel debug")


def looks_like_vpn(name: str, description: str = "") -> bool:
    text = f"{name} {description}".lower()
    if any(w in text for w in NOT_VPN):
        return False
    return any(w in text for w in VPN_WORDS)


# ------------------------------------------------------------------ adapters (Windows API, no extra packages)
@dataclass
class Adapter:
    name: str
    description: str
    up: bool
    kind: int = 0


class _IPAA(ctypes.Structure):
    pass


_IPAA._fields_ = [
    ("Length", wintypes.ULONG), ("IfIndex", wintypes.DWORD), ("Next", ctypes.POINTER(_IPAA)),
    ("AdapterName", ctypes.c_char_p), ("FirstUnicast", ctypes.c_void_p), ("FirstAnycast", ctypes.c_void_p),
    ("FirstMulticast", ctypes.c_void_p), ("FirstDns", ctypes.c_void_p), ("DnsSuffix", wintypes.LPWSTR),
    ("Description", wintypes.LPWSTR), ("FriendlyName", wintypes.LPWSTR), ("PhysAddr", ctypes.c_ubyte * 8),
    ("PhysLen", wintypes.ULONG), ("Flags", wintypes.ULONG), ("Mtu", wintypes.ULONG), ("IfType", wintypes.ULONG),
    ("OperStatus", wintypes.ULONG),
]


def list_adapters() -> list[Adapter]:
    if os.name != "nt":
        return []
    try:
        fn = ctypes.windll.iphlpapi.GetAdaptersAddresses
        size = wintypes.ULONG(32768)
        for _ in range(3):
            buf = ctypes.create_string_buffer(size.value)
            rc = fn(0, 0x000F, None, buf, ctypes.byref(size))   # skip the address lists, we only need names and state
            if rc != 111:                                                            # 111 = buffer too small
                break
        if rc != 0:
            return []
        out = []
        p = ctypes.cast(buf, ctypes.POINTER(_IPAA))
        while p:
            a = p.contents
            out.append(Adapter(a.FriendlyName or "", a.Description or "", a.OperStatus == 1, int(a.IfType)))
            p = a.Next
        return out
    except Exception:  # noqa: BLE001
        return []


# ------------------------------------------------------------------ the VPNs we know how to find
@dataclass
class Vpn:
    id: str
    name: str
    kind: str                                   # "windows", "openvpn", "app"
    words: tuple[str, ...] = ()                 # lower-case words that identify this VPN's adapter
    connect: list[str] | None = None            # command to switch it on (None: this one can only be opened)
    disconnect: list[str] | None = None
    exe: str = ""                               # the app, to open it
    note: str = ""

    @property
    def can_switch(self) -> bool:
        return bool(self.connect and self.disconnect)


# app name pattern, adapter words, CLI path (under Program Files), connect args, disconnect args
KNOWN = [
    ("Mullvad VPN", r"mullvad", ("mullvad",), r"Mullvad VPN\resources\mullvad.exe", ["connect"], ["disconnect"]),
    ("NordVPN", r"nordvpn", ("nordlynx", "nordvpn", "tap-nordvpn"), r"NordVPN\NordVPN.exe", ["-c"], ["-d"]),
    ("ExpressVPN", r"expressvpn", ("expressvpn", "lightway"), r"ExpressVPN\services\ExpressVPN.CLI.exe", ["connect"], ["disconnect"]),
    ("Private Internet Access", r"private internet access", ("private internet access", "pia"),
     r"Private Internet Access\piactl.exe", ["connect"], ["disconnect"]),
    ("Windscribe", r"windscribe", ("windscribe",), r"Windscribe\windscribe-cli.exe", ["connect"], ["disconnect"]),
    ("Proton VPN", r"proton ?vpn", ("proton", "wireguard tunnel"), r"Proton\VPN\ProtonVPN.Launcher.exe", None, None),
    ("Surfshark", r"surfshark", ("surfshark",), r"Surfshark\Surfshark.exe", None, None),
    ("WireGuard", r"^wireguard", ("wireguard", "wintun"), r"WireGuard\wireguard.exe", None, None),
    ("CyberGhost", r"cyberghost", ("cyberghost",), r"CyberGhost 8\CyberGhost.exe", None, None),
    ("IPVanish", r"ipvanish", ("ipvanish",), r"IPVanish VPN\IPVanish VPN.exe", None, None),
    ("Cisco AnyConnect", r"anyconnect", ("anyconnect", "cisco"), r"Cisco\Cisco AnyConnect Secure Mobility Client\vpnui.exe", None, None),
    ("GlobalProtect", r"globalprotect", ("globalprotect", "pangp"), r"Palo Alto Networks\GlobalProtect\PanGPA.exe", None, None),
]
NO_SWITCH_NOTE = "This VPN has no command-line switch, so WireLime can show whether it is on but you turn it on or off in its own app."


def _program_dirs() -> list[str]:
    return [d for d in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                        os.environ.get("ProgramW6432"), os.environ.get("LOCALAPPDATA")) if d]


def _find_exe(rel: str) -> str:
    for base in _program_dirs():
        p = os.path.join(base, rel)
        if os.path.isfile(p):
            return p
    return ""


def _installed_program_names() -> list[str]:
    if os.name != "nt":
        return []
    import winreg
    names: list[str] = []
    for hive, sub in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                      (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                      (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")):
        try:
            with winreg.OpenKey(hive, sub) as k:
                for i in range(winreg.QueryInfoKey(k)[0]):
                    try:
                        with winreg.OpenKey(k, winreg.EnumKey(k, i)) as s:
                            names.append(str(winreg.QueryValueEx(s, "DisplayName")[0]))
                    except OSError:
                        continue
        except OSError:
            continue
    return names


def _run(cmd: list[str], timeout: float = 20.0) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW,
                          encoding="utf-8", errors="replace")


def windows_connections() -> list[str]:
    """Names of the VPN connections set up in Windows' own Settings → Network → VPN."""
    if os.name != "nt":
        return []
    try:
        r = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                  "$a=@(Get-VpnConnection -ErrorAction SilentlyContinue); "
                  "$a+=@(Get-VpnConnection -AllUserConnection -ErrorAction SilentlyContinue); "
                  "$a | Select-Object -ExpandProperty Name | ConvertTo-Json -Compress"], timeout=25)
        text = r.stdout.strip()
        if not text:
            return []
        data = json.loads(text)
        return sorted({data} if isinstance(data, str) else {str(x) for x in data if x})
    except Exception:  # noqa: BLE001
        return []


def openvpn_profiles() -> list[tuple[str, str]]:
    """(profile name, exe) for each OpenVPN profile OpenVPN GUI knows about."""
    exe = _find_exe(r"OpenVPN\bin\openvpn-gui.exe")
    if not exe:
        return []
    dirs = [os.path.join(os.path.expanduser("~"), "OpenVPN", "config"), os.path.join(os.path.dirname(os.path.dirname(exe)), "config")]
    seen: dict[str, str] = {}
    for d in dirs:
        for f in glob.glob(os.path.join(d, "**", "*.ovpn"), recursive=True):
            seen.setdefault(os.path.splitext(os.path.basename(f))[0], exe)
    return sorted(seen.items())


def scan() -> list[Vpn]:
    """Everything switchable or at least recognisable. Slow (a second or two): run it off the GUI thread."""
    found: list[Vpn] = []
    for name in windows_connections():
        found.append(Vpn(f"win:{name}", f"{name} (Windows VPN)", "windows", (name.lower(),),
                         ["rasdial", name], ["rasdial", name, "/disconnect"]))
    for prof, exe in openvpn_profiles():
        found.append(Vpn(f"ovpn:{prof}", f"OpenVPN · {prof}", "openvpn", ("openvpn", "tap-windows", "wintun", prof.lower()),
                         [exe, "--command", "connect", prof], [exe, "--command", "disconnect", prof], exe))
    programs = [p.lower() for p in _installed_program_names()]
    for name, pat, words, rel, con, dis in KNOWN:
        exe = _find_exe(rel)
        if not exe and not any(re.search(pat, p) for p in programs):
            continue
        if con and exe:
            found.append(Vpn(f"app:{name}", name, "app", words, [exe, *con], [exe, *dis], exe))
        else:
            found.append(Vpn(f"app:{name}", name, "app", words, None, None, exe, NO_SWITCH_NOTE))
    return found


# ------------------------------------------------------------------ status
@dataclass
class VpnStatus:
    on: bool
    names: list[str] = field(default_factory=list)       # which adapters are up

    @property
    def text(self) -> str:
        return "VPN: on" if self.on else "VPN: off"


def status(adapters: list[Adapter] | None = None, vpn: Vpn | None = None) -> VpnStatus:
    """Is a VPN connected? With ``vpn`` given, only that one counts; otherwise any VPN-looking adapter that is up."""
    adapters = list_adapters() if adapters is None else adapters
    up = []
    for a in adapters:
        if not a.up:
            continue
        text = f"{a.name} {a.description}".lower()
        if vpn is not None and vpn.words:
            if any(w in text for w in vpn.words) and not any(w in text for w in NOT_VPN):
                up.append(a.name)
        elif looks_like_vpn(a.name, a.description):
            up.append(a.name)
    return VpnStatus(bool(up), up)


def switch(vpn: Vpn, on: bool) -> tuple[bool, str]:
    """Run the VPN's own connect or disconnect command. Returns (worked, message)."""
    cmd = vpn.connect if on else vpn.disconnect
    if not cmd:
        return False, vpn.note or NO_SWITCH_NOTE
    try:
        r = _run(cmd, timeout=90)
    except FileNotFoundError:
        return False, f"Couldn't find {vpn.name} any more. Scan again."
    except subprocess.TimeoutExpired:
        return False, f"{vpn.name} didn't answer in time."
    out = (r.stdout.strip() or r.stderr.strip()).splitlines()
    tail = out[-1] if out else ""
    if r.returncode != 0:
        return False, f"{vpn.name} said: {tail or 'it could not do that'}"
    return True, f"{vpn.name}: {'connecting…' if on else 'disconnected'}"


def open_app(vpn: Vpn) -> bool:
    if vpn.exe and os.path.isfile(vpn.exe):
        try:
            subprocess.Popen([vpn.exe])
            return True
        except OSError:
            return False
    return False
