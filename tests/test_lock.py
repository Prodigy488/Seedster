import unittest

from seedster.lock import AdultLock, valid_pin


class LockTests(unittest.TestCase):
    def make(self):
        self.now = [0.0]
        cfg = {}
        return cfg, AdultLock(cfg, clock=lambda: self.now[0])

    def test_pin_rules(self):
        for ok in ("1234", "123456789012"):
            self.assertTrue(valid_pin(ok))
        for bad in ("", "123", "12a4", "1234567890123", "12 34", "١٢٣٤"):
            self.assertFalse(valid_pin(bad))

    def test_set_unlock_relock(self):
        cfg, lk = self.make()
        self.assertFalse(lk.locked)                       # no PIN: nothing to unlock
        lk.set_pin("4821")
        self.assertTrue(lk.locked)
        self.assertNotIn("4821", str(cfg))                # only a hash is stored
        self.assertEqual(lk.unlock("0000"), (False, 0))
        self.assertTrue(lk.locked)
        self.assertEqual(lk.unlock("4821"), (True, 0))
        self.assertFalse(lk.locked)
        lk.relock()
        self.assertTrue(lk.locked)
        self.assertTrue(AdultLock(cfg).locked)            # a restart starts locked

    def test_lockout_after_five_wrong(self):
        cfg, lk = self.make()
        lk.set_pin("4821")
        for _ in range(4):
            self.assertEqual(lk.verify("1111"), (False, 0))
        ok, wait = lk.verify("1111")
        self.assertFalse(ok)
        self.assertEqual(wait, 60)
        self.assertEqual(lk.verify("4821")[0], False)     # even the right PIN waits
        self.now[0] = 61
        self.assertEqual(lk.verify("4821"), (True, 0))

    def test_turn_off_needs_pin(self):
        cfg, lk = self.make()
        lk.set_pin("4821")
        self.assertFalse(lk.turn_off("1")[0])
        self.assertTrue(lk.enabled)
        self.assertTrue(lk.turn_off("4821")[0])
        self.assertFalse(lk.enabled)
        with self.assertRaises(ValueError):
            lk.set_pin("12")


if __name__ == "__main__":
    unittest.main()
