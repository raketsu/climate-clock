"""地点排序测试。"""

import unittest

from climate_clock.models import Location
from climate_clock.ranking import rank


def make(name, match=0, feature="PPL", population=0, admin1="", admin2="",
         latitude=0.0, longitude=0.0, source="local"):
    return Location(
        name=name, latitude=latitude, longitude=longitude,
        admin1=admin1, admin2=admin2, feature=feature,
        population=population, source=source, match=match,
    )


class TestRanking(unittest.TestCase):
    def test_exact_before_prefix(self):
        items = [
            make("三门峡市", match=1, feature="PPLA2"),
            make("三门", match=0, feature="PPLA4"),
        ]
        self.assertEqual(rank(items)[0].name, "三门")

    def test_province_match_wins(self):
        items = [
            make("三门", admin1="河南", latitude=1.0),
            make("三门", admin1="浙江", latitude=2.0),
        ]
        self.assertEqual(rank(items, province="浙江")[0].admin1, "浙江")

    def test_feature_level(self):
        items = [
            make("某地", feature="PPL", latitude=1.0),
            make("某地", feature="PPLA2", latitude=2.0),
        ]
        self.assertEqual(rank(items)[0].feature, "PPLA2")

    def test_dedupe_nearby(self):
        items = [
            make("某地", latitude=29.12341, longitude=121.37341),
            make("某地", latitude=29.12349, longitude=121.37349),
        ]
        self.assertEqual(len(rank(items)), 1)

    def test_limit(self):
        items = [make("A", latitude=1.0), make("B", latitude=2.0)]
        self.assertEqual(len(rank(items, limit=1)), 1)


if __name__ == "__main__":
    unittest.main()
