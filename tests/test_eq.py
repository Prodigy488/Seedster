import math
import sys
import time
import unittest
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from seedster import eq  # noqa: E402

RATE = 44100


def tone(freq, secs=0.5, amp=8000, ch=2):
    n = int(RATE * secs)
    a = array("h")
    for i in range(n):
        v = int(amp * math.sin(2 * math.pi * freq * i / RATE))
        a.extend([v] * ch)
    return a.tobytes()


def rms(raw, skip=0.1):
    a = array("h")
    a.frombytes(raw)
    xs = a[::2][int(RATE * skip):]
    return math.sqrt(sum(x * x for x in xs) / len(xs))


class EqTests(unittest.TestCase):
    def gain_db(self, gains, freq):
        e = eq.Equalizer()
        e.set_gains(gains)
        src = tone(freq)
        out = e.process(src, "h", 2, RATE)
        return 20 * math.log10(rms(out) / rms(src))

    def test_flat_does_nothing(self):
        e = eq.Equalizer()
        self.assertIsNone(e.process(tone(1000), "h", 2, RATE))

    def test_a_boosted_band_is_louder_than_its_neighbours(self):
        g = [0] * 10
        g[5] = 10                                                  # 1 kHz up by 10 dB
        at_1k, at_100, at_8k = self.gain_db(g, 1000), self.gain_db(g, 100), self.gain_db(g, 8000)
        self.assertGreater(at_1k, at_100 + 4)
        self.assertGreater(at_1k, at_8k + 4)

    def test_cut_and_bass_shelf(self):
        g = [0] * 10
        g[0] = -10
        self.assertLess(self.gain_db(g, 40), -6)                   # low shelf cuts the lows
        self.assertAlmostEqual(self.gain_db(g, 4000), 0, delta=1)  # and leaves the highs alone

    def test_output_is_same_length_and_never_exceeds_the_format(self):
        e = eq.Equalizer()
        e.set_gains([12] * 10)
        src = tone(300, amp=32000)
        out = e.process(src, "h", 2, RATE)
        self.assertEqual(len(out), len(src))
        a = array("h")
        a.frombytes(out)
        self.assertLessEqual(max(a), 32767)
        self.assertGreaterEqual(min(a), -32768)

    def test_chunks_join_up_smoothly(self):
        e1, e2 = eq.Equalizer(), eq.Equalizer()
        g = [3, 2, 0, -2, 0, 4, 0, -3, 2, 5]
        e1.set_gains(g)
        e2.set_gains(g)
        src = tone(700, 0.3)
        whole = e1.process(src, "h", 2, RATE)
        cut = len(src) // 2 // 4 * 4
        parts = e2.process(src[:cut], "h", 2, RATE) + e2.process(src[cut:], "h", 2, RATE)
        self.assertEqual(whole, parts)                             # filter memory carries across chunks

    def test_float_and_mono_and_odd_input(self):
        e = eq.Equalizer()
        e.set_gains([0, 0, 0, 0, 0, 6, 0, 0, 0, 0])
        a = array("f", [0.2 * math.sin(i / 5) for i in range(4000)])
        out = e.process(a.tobytes(), "f", 1, RATE)
        self.assertEqual(len(out), len(a.tobytes()))
        self.assertIsNone(e.process(b"\x00" * 100, "B", 2, RATE))  # 8-bit audio is left alone
        e.process(b"\x01\x02\x03", "h", 2, RATE)                   # a ragged tail must not crash

    def test_fast_enough_for_live_playback(self):
        e = eq.Equalizer()
        e.set_gains([4, 3, 2, 1, 0, -1, -2, 2, 4, 5])
        src = tone(440, 1.0)
        t = time.perf_counter()
        e.process(src, "h", 2, RATE)
        self.assertLess(time.perf_counter() - t, 0.5)              # one second of audio in well under a second


if __name__ == "__main__":
    unittest.main()
