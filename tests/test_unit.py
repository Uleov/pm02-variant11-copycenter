import os
import sys
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from defect_copy.calc_buggy import calc_item_buggy
from shared.calc import calc_item, calc_order, calc_replenishment


class TestCalcUnit(unittest.TestCase):
    def test_01_v1_case_a(self):
        res = calc_item(5, 3, "single")
        self.assertTrue(res["ok"])
        self.assertEqual(res["sheets"], 15)
        self.assertEqual(res["cost"], 60)

    def test_02_v1_case_b(self):
        res = calc_item(1, 1, "single")
        self.assertTrue(res["ok"])
        self.assertEqual(res["sheets"], 1)
        self.assertEqual(res["cost"], 4)

    def test_03_v1_case_c(self):
        res = calc_item(5, 0, "single")
        self.assertFalse(res["ok"])
        self.assertEqual(res["code"], "BAD_COPIES")

    def test_04_v2_case_a(self):
        res = calc_item(5, 3, "duplex")
        self.assertTrue(res["ok"])
        self.assertEqual(res["sheets"], 9)
        self.assertEqual(res["cost"], 36)

    def test_05_v2_case_b(self):
        res = calc_item(1, 1, "duplex")
        self.assertTrue(res["ok"])
        self.assertEqual(res["sheets"], 1)
        self.assertEqual(res["cost"], 4)

    def test_06_v2_case_c(self):
        res = calc_item(5, 0, "duplex")
        self.assertFalse(res["ok"])
        self.assertEqual(res["code"], "BAD_COPIES")

    def test_07_v2_case_d(self):
        res = calc_item(7, 2, "duplex")
        self.assertTrue(res["ok"])
        self.assertEqual(res["sheets"], 8)
        self.assertEqual(res["cost"], 32)

    def test_08_custom_boundary(self):
        bad_pages = calc_item(0, 2, "duplex")
        self.assertFalse(bad_pages["ok"])
        self.assertEqual(bad_pages["code"], "BAD_PAGES")
        items = [{"paper_code": "P1", "pages": 3, "copies": 2, "mode": "duplex"}]
        snap = list(items)
        order = calc_order(items)
        self.assertEqual(items, snap)
        self.assertEqual(order["total_sheets"], 4)
        self.assertEqual(order["total_cost"], 16)

    def test_09_replenishment_f07(self):
        r1 = calc_replenishment(30, 12, 25)
        self.assertEqual(r1["available"], 18)
        self.assertEqual(r1["buy"], 7)
        r2 = calc_replenishment(37, 12, 25)
        self.assertEqual(r2["buy"], 0)
        r3 = calc_replenishment(50, 5, 10)
        self.assertEqual(r3["buy"], 0)

    def test_10_control_defect_f26(self):
        good = calc_item(5, 3, "duplex")
        buggy = calc_item_buggy(5, 3, "duplex")
        self.assertEqual(good["sheets"], 9)
        self.assertEqual(buggy["sheets"], 8)
        self.assertNotEqual(good["sheets"], buggy["sheets"])


if __name__ == "__main__":
    unittest.main()
