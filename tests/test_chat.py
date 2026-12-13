import json
import unittest

from wirelime import chat


class FakeDht:
    """A shared in-memory stand-in for the DHT: every room's backend reads and writes the same store."""
    store: dict = {}

    def __init__(self, shared):
        self.store = shared
        self.rooms = []

    def dht_get(self, pub, salt):
        if salt in self.store:
            for r in self.rooms:
                r.on_item(salt, self.store[salt])

    def dht_put(self, priv, pub, data, salt):
        assert len(data) <= 1000
        self.store[salt] = data


class Clock:
    t = 1_800_000_000.0

    def __call__(self):
        return self.t


def pair():
    shared, clock = {}, Clock()
    a, b = FakeDht(shared), FakeDht(shared)
    ra, rb = chat.ChatRoom(a, clock), chat.ChatRoom(b, clock)
    a.rooms, b.rooms = [ra, rb], [ra, rb]
    return ra, rb, clock


def run(rooms, clock, seconds):
    for _ in range(int(seconds)):
        clock.t += 1
        for r in rooms:
            r.tick()


class KeyTests(unittest.TestCase):
    def test_room_key_is_stable_and_well_formed(self):
        pub, priv = chat.room_keys()
        self.assertEqual((len(pub), len(priv)), (32, 64))
        self.assertEqual(chat.room_keys(), (pub, priv))


class TextTests(unittest.TestCase):
    def test_clean_strips_control_and_bidi_and_clips(self):
        self.assertEqual(chat.clean("a\x00b‮c\n", 10), "abc")
        self.assertEqual(len(chat.clean("x" * 500, chat.MAX_TEXT)), chat.MAX_TEXT)

    def test_censor_masks_but_keeps_other_words(self):
        self.assertEqual(chat.censor("well shit then"), "well s*** then")
        self.assertEqual(chat.censor("hello there"), "hello there")


class RoomTests(unittest.TestCase):
    def test_message_travels_between_two_clients(self):
        a, b, clock = pair()
        mid, why = a.send("Alice", "hello world")
        self.assertTrue(mid)
        run([a, b], clock, 60)
        self.assertIn("hello world", [r[3] for r in b.recent()])
        self.assertEqual(a.pending(), 0, "the sender should see its message come back and stop retrying")

    def test_two_writers_to_the_same_mailbox_keep_both_messages(self):
        a, b, clock = pair()
        mid = "00aa01"
        a.send("Alice", "first")
        clock.t += 4
        b.send("Bob", "second")
        run([a, b], clock, 120)
        texts = {r[3] for r in a.recent()} | {r[3] for r in b.recent()}
        self.assertEqual(texts, {"first", "second"})

    def test_rate_limit_and_empty_and_nickname(self):
        a, _, clock = pair()
        self.assertTrue(a.send("A", "one")[0])
        self.assertEqual(a.send("A", "two")[1], "Slow down a little.")
        clock.t += 4
        self.assertTrue(a.send("A", "three")[0])
        self.assertEqual(a.send("", "x")[1], "Pick a nickname first.")
        self.assertEqual(a.send("A", "   ")[0], "")

    def test_junk_and_old_items_are_ignored(self):
        a, _, clock = pair()
        now = clock()
        rows = [[now, "ok", "fine", "0a0b0c"], [now - 99999, "old", "too old", "0a0b0d"],
                [now, "", "no nick", "0a0b0e"], [now, "x", "bad id", "zzzz"], "junk", [1]]
        a.on_item(b"s", json.dumps(rows).encode())
        a.on_item(b"s", b"not json at all")
        a.on_item(b"s", b"{}")
        self.assertEqual([r[3] for r in a.recent()], ["fine"])

    def test_slot_never_exceeds_the_dht_limit(self):
        a, _, clock = pair()
        for i in range(60):
            clock.t += 4
            a.msgs[f"{i:06x}"] = (clock.t, "n" * 20, "m" * 200, )
        salt = chat.slot_salt(clock.t, "000001")
        self.assertLessEqual(len(a._slot_content(salt)), chat.SLOT_MAX)

    def test_messages_expire_from_view(self):
        a, _, clock = pair()
        a.send("A", "soon gone")
        clock.t += chat.HISTORY + 5
        self.assertEqual(a.recent(), [])


if __name__ == "__main__":
    unittest.main()


class SpectrumTests(unittest.TestCase):
    def test_a_tone_lights_the_matching_band_and_silence_does_not(self):
        import math
        from array import array
        from wirelime.visualizer import Spectrum
        sp = Spectrum(32)
        pcm = array("h", [int(12000 * math.sin(2 * math.pi * 1000 * i / 44100)) for i in range(2048)])
        sp.feed(pcm.tobytes(), "h", 1, 44100)
        for _ in range(12):
            lv = sp.step(True)
        loud = lv.index(max(lv))
        freq = 45 * (14000 / 45) ** (loud / 31)
        self.assertLess(abs(freq - 1000) / 1000, 0.25)
        self.assertGreater(max(lv), 0.5)
        sp2 = Spectrum(32)
        sp2.feed(array("h", [0] * 2048).tobytes(), "h", 2, 44100)
        self.assertLess(max(sp2.step(True)), 0.05)


class ColorTests(unittest.TestCase):
    def test_clean_and_readable(self):
        from wirelime import chat
        self.assertEqual(chat.clean_color("#A6E22E"), "#a6e22e")
        for bad in ("red", "#12345", "#12345g", "javascript:1", "#1234567", ""):
            self.assertEqual(chat.clean_color(bad), "")
        dark, light = "#0e1018", "#f4f4f0"
        for c in ("#000000", "#101030", "#ffffff", "#a6e22e", "#808080"):
            self.assertGreaterEqual(chat.contrast(chat.readable(c, dark), dark), 4.4)
            self.assertGreaterEqual(chat.contrast(chat.readable(c, light), light), 4.4)
        self.assertEqual(chat.readable("nope", dark), "")

    def test_color_travels_with_message(self):
        from wirelime import chat
        class B:
            def dht_get(self, *a): pass
            def dht_put(self, *a): self.last = a[2]
        a, b = chat.ChatRoom(B()), chat.ChatRoom(B())
        mid, _ = a.send("al", "hi", "#ff00aa")
        salt = chat.slot_salt(a.msgs[mid][0], mid)
        b.on_item(salt, a._slot_content(salt))
        self.assertEqual(b.colors.get(mid), "#ff00aa")
        self.assertEqual(b.msgs[mid][2], "hi")
        # an old client ignoring the 5th field, and a hostile colour, both cope
        b.on_item(salt, b'[[%d,"x","yo","ab12","<script>"]]' % int(a.msgs[mid][0]))
        self.assertNotIn("ab12", b.colors)
