"""Track chooser rules and the search cache."""
import os
import sys
import unittest
from pathlib import Path

from PySide6.QtCore import Qt

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from seedster import sources  # noqa: E402
from seedster.engine import playable_pool  # noqa: E402


def f(i, path, size=1000, pad=False):
    return {"index": i, "path": path, "size": size, "pad": pad}


class PoolTests(unittest.TestCase):
    def test_discography_is_in_track_order_and_skips_art(self):
        pool = playable_pool([f(0, "A/10 j.mp3"), f(1, "A/2 b.flac"), f(2, "A/cover.jpg"), f(3, "A/1 a.mp3"), f(4, "x", pad=True)])
        self.assertEqual([p["path"] for p in pool], ["A/1 a.mp3", "A/2 b.flac", "A/10 j.mp3"])

    def test_movie_ignores_samples_and_extras(self):
        pool = playable_pool([f(0, "M/movie.mkv", 5_000_000), f(1, "M/Sample/movie-sample.mkv", 50_000),
                              f(2, "M/ost.mp3", 4000)])
        self.assertEqual([p["index"] for p in pool], [0])

    def test_season_lists_every_episode(self):
        pool = playable_pool([f(i, f"S/Show.S01E0{i}.mkv", 700_000) for i in range(1, 5)])
        self.assertEqual(len(pool), 4)


class PickerTests(unittest.TestCase):
    def test_double_click_plays_that_track_and_the_rest(self):
        from PySide6.QtWidgets import QApplication
        from seedster.playerui import TrackPicker
        app = QApplication.instance() or QApplication([])
        pool = [f(i, f"Band\\Album {a}\\0{i} t.mp3") for a in (1, 2) for i in (1, 2)]
        pool = [dict(p, index=n) for n, p in enumerate(pool)]
        d = TrackPicker(None, "Band", pool)
        self.assertEqual(len(d.leaves), 4)
        d._double(d.leaves[1], 0)
        self.assertEqual([q["index"] for q in d.queue], [1, 2, 3])
        d.queue = []
        d.filter.setText("album 2")
        d._play_all()
        self.assertEqual([q["index"] for q in d.queue], [2, 3])
        d.queue = []
        d.filter.setText("")
        d.leaves[0].setCheckState(0, Qt.Checked)
        d.leaves[3].setCheckState(0, Qt.Checked)
        d._play_selected()
        self.assertEqual([q["index"] for q in d.queue], [0, 3], "checked tracks, and only those, play")
        d.queue = []
        d.tree.topLevelItem(1).setCheckState(0, Qt.Checked)   # ticking an album takes all its tracks
        self.assertEqual(sorted(it.data(0, Qt.UserRole) for it in d._checked()), [0, 2, 3])
        del app


class ImageCategoryTests(unittest.TestCase):
    def test_images_are_recognised(self):
        self.assertIn("Images", sources.CATEGORIES)
        self.assertEqual(sources.categorize("603", "x"), "Images")
        self.assertEqual(sources.categorize("", "4K Nature Wallpapers Pack"), "Images")
        self.assertEqual(sources.categorize("image", "Old maps"), "Images")
        self.assertEqual(sources.categorize("", "Adobe Photoshop 2025 x64"), "Software")
        self.assertEqual(sources.categorize("", "Ubuntu 24.04 ISO image"), "Software")


class VideoCategoryTests(unittest.TestCase):
    def test_video_category(self):
        self.assertIn("Video", sources.CATEGORIES)
        self.assertEqual(sources.categorize("299", "x"), "Video")
        self.assertEqual(sources.categorize("", "Nature Documentary Collection"), "Video")
        self.assertEqual(sources.categorize("", "Python Tutorial Videos 2025"), "Video")
        self.assertEqual(sources.categorize("", "Dune 2021 1080p BluRay x264"), "Movies")
        self.assertEqual(sources.categorize("movies", "x"), "Movies")


class CacheTests(unittest.TestCase):
    def test_repeat_search_is_served_from_memory(self):
        calls = []

        class Fake(sources.Source):
            def search(self, query, limit=60):
                calls.append(query)
                return [sources.Result("t", "Fake", "magnet:?xt=urn:btih:" + "a" * 40)]

        sources.SOURCE_TYPES["fake"] = Fake
        try:
            cfg = {"type": "fake", "name": "Fake", "id": "fake-1", "url": "x"}
            a = sources.cached_search(cfg, "Linux")
            b = sources.cached_search(cfg, " linux ")
            self.assertEqual(len(calls), 1)
            self.assertEqual(a[0].title, b[0].title)
        finally:
            del sources.SOURCE_TYPES["fake"]


if __name__ == "__main__":
    unittest.main()
