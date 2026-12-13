import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wirelime import vpn  # noqa: E402
from wirelime.automation import in_window, parse_hhmm, power_command  # noqa: E402


class VpnTests(unittest.TestCase):
    def test_which_adapters_are_vpns(self):
        for name, desc in (("NordLynx", ""), ("Local Area Connection", "TAP-Windows Adapter V9"), ("Mullvad", "Wintun"),
                           ("Work", "Cisco AnyConnect Secure Mobility Client Virtual Miniport Adapter")):
            self.assertTrue(vpn.looks_like_vpn(name, desc), name)
        for name, desc in (("Wi-Fi", "Killer(TM) Wi-Fi 7 BE1750w"), ("vEthernet (Default Switch)", "Hyper-V Virtual Ethernet Adapter"),
                           ("Teredo Tunneling Pseudo-Interface", "Teredo Tunneling Pseudo-Interface"), ("Ethernet", "Realtek")):
            self.assertFalse(vpn.looks_like_vpn(name, desc), name)

    def test_status_only_counts_adapters_that_are_up(self):
        down = [vpn.Adapter("Wi-Fi", "Intel", True), vpn.Adapter("NordLynx", "NordLynx Tunnel", False)]
        self.assertFalse(vpn.status(down).on)
        up = down + [vpn.Adapter("WireGuard Tunnel", "WireGuard Tunnel", True)]
        st = vpn.status(up)
        self.assertTrue(st.on)
        self.assertEqual(st.names, ["WireGuard Tunnel"])
        mine = vpn.Vpn("x", "Nord", "app", ("nordlynx",))
        self.assertFalse(vpn.status(up, mine).on)        # a specific VPN counts only its own adapter

    def test_switch_runs_the_vpns_own_command(self):
        ok = vpn.Vpn("a", "Fake", "app", connect=[sys.executable, "-c", "print('connected')"],
                     disconnect=[sys.executable, "-c", "import sys; print('nope'); sys.exit(3)"])
        self.assertEqual(vpn.switch(ok, True), (True, "Fake: connecting…"))
        good, msg = vpn.switch(ok, False)
        self.assertFalse(good)
        self.assertIn("nope", msg)
        only_open = vpn.Vpn("b", "Opener", "app")
        self.assertFalse(only_open.can_switch)
        self.assertFalse(vpn.switch(only_open, True)[0])

    def test_scan_never_crashes(self):
        self.assertIsInstance(vpn.scan(), list)


class AutomationTests(unittest.TestCase):
    def test_time_windows_cross_midnight(self):
        s, e = parse_hhmm("22:00"), parse_hhmm("07:00")
        self.assertTrue(in_window(23 * 60, s, e))
        self.assertTrue(in_window(3 * 60, s, e))
        self.assertFalse(in_window(12 * 60, s, e))
        self.assertTrue(in_window(9 * 60, parse_hhmm("08:30"), parse_hhmm("17:00")))
        self.assertFalse(in_window(60, 600, 600))
        self.assertEqual(parse_hhmm("bad", 5), 5)

    def test_power_commands(self):
        self.assertEqual(power_command("shutdown")[:2], ["shutdown", "/s"])
        self.assertEqual(power_command("hibernate"), ["shutdown", "/h"])
        self.assertIsNone(power_command("close"))


if __name__ == "__main__":
    unittest.main()
