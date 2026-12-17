import os
import sys
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from k4_change.calc_after import calc_item_after
from k4_change.calc_before import calc_item_before


class TestK4Change(unittest.TestCase):
    def test_new_discount_case(self):
        before = calc_item_before(5, 40, "duplex")
        after = calc_item_after(5, 40, "duplex")
        self.assertEqual(before["sheets"], 120)
        self.assertEqual(before["cost"], 480)
        self.assertEqual(after["sheets"], 120)
        self.assertEqual(after["cost"], 432)

    def test_neighbor_no_regression(self):
        before = calc_item_before(5, 3, "duplex")
        after = calc_item_after(5, 3, "duplex")
        self.assertEqual(before["sheets"], after["sheets"])
        self.assertEqual(before["cost"], after["cost"])


if __name__ == "__main__":
    unittest.main()
