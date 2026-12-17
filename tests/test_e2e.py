import os
import shutil
import sys
import tempfile
import threading
import tkinter as tk
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from api.server import create_server
from client_a.app import ClientAApp
from db.database import init_v1, migrate_to_v2
from shared.http_client import ApiClient


class TestEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="copycenter_e2e_")
        self.db_path = os.path.join(self.tmp_dir, "e2e.db")
        init_v1(self.db_path)
        migrate_to_v2(self.db_path)
        self._start_server()
        self.client_m.post("/papers", {"code": "P1", "format": "A4", "gsm": 80, "initial_stock": 150})

    def _start_server(self, port=0):
        self.server, _ = create_server(self.db_path, "127.0.0.1", port)
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.client_a = ApiClient(self.url, role="client", author="C4")
        self.client_op = ApiClient(self.url, role="operator", author="op1")
        self.client_m = ApiClient(self.url, role="master", author="master1")
        self.client_c = ApiClient(self.url, role="inspector", author="insp1")

    def _stop_server(self):
        self.server.shutdown()
        self.server.server_close()

    def tearDown(self):
        self._stop_server()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_full_cycle_p07(self):
        st, created = self.client_a.post(
            "/orders",
            {
                "client_code": "C4",
                "due_date": "2026-04-08 13:00",
                "items": [{"paper_code": "P1", "pages": 5, "copies": 3, "mode": "duplex"}],
            },
        )
        self.assertEqual(st, 201)
        oid = created["caseId"]

        st_ret, _ = self.client_op.post(f"/orders/{oid}/return", {"reason": "Уточните тираж", "expected_version": 1})
        self.assertEqual(st_ret, 200)

        st_fix, fixed = self.client_a.put(
            f"/orders/{oid}",
            {
                "expected_version": 2,
                "items": [{"paper_code": "P1", "pages": 5, "copies": 2, "mode": "duplex"}],
            },
        )
        self.assertEqual(st_fix, 200)
        self.assertEqual(fixed["version"], 3)

        self.client_op.post(f"/orders/{oid}/reserve", {"expected_version": 3})
        self.client_op.post(f"/orders/{oid}/print", {"expected_version": 4})

        _, detail = self.client_c.get(f"/orders/{oid}")
        item_id = detail["order"]["items"][0]["id"]
        self.client_c.post(
            f"/orders/{oid}/inspect",
            {"expected_version": 5, "item_id": item_id, "good_delta": 2, "defect_delta": 0},
        )
        self.client_c.post(
            f"/orders/{oid}/issue",
            {"expected_version": 6, "item_id": item_id, "issue_delta": 2},
        )
        _, final_a = self.client_a.get(f"/orders/{oid}")
        self.assertEqual(final_a["order"]["caseId"], oid)
        self.assertEqual(final_a["order"]["status"], "issued")
        self.assertEqual(len(final_a["order"]["revisions"]), 2)

    def test_02_offline_drafts_p08(self):
        draft_file = os.path.join(self.tmp_dir, "drafts_p08.json")
        saved_port = self.port
        self._stop_server()

        root1 = tk.Tk()
        root1.withdraw()
        app1 = ClientAApp(root1, api_url=self.url, client_code="C4", draft_file=draft_file)
        app1.draft_items = [{"paper_code": "P1", "pages": 5, "copies": 2, "mode": "duplex"}]
        app1.save_local_draft()
        app1.draft_items = [{"paper_code": "P1", "pages": 7, "copies": 1, "mode": "duplex"}]
        app1.save_local_draft()
        root1.destroy()

        self._start_server(port=saved_port)
        root2 = tk.Tk()
        root2.withdraw()
        app2 = ClientAApp(root2, api_url=self.url, client_code="C4", draft_file=draft_file)
        sent = app2.send_local_drafts()
        root2.destroy()
        self.assertEqual(sent, 2)
        _, orders = self.client_a.get("/orders", params={"client_code": "C4"})
        self.assertEqual(orders["total"], 2)

    def test_03_snapshots_p12(self):
        _, o = self.client_a.post(
            "/orders",
            {"client_code": "C4", "due_date": "2026-04-08 13:00", "items": [{"paper_code": "P1", "pages": 5, "copies": 2, "mode": "duplex"}]},
        )
        oid = o["caseId"]
        self.client_op.post(f"/orders/{oid}/reserve", {"expected_version": 1})
        st1, s1 = self.client_c.post("/snapshots", {"code": "REP-1", "filter": {"paper_code": "P1"}})
        self.assertEqual(st1, 200)
        self.assertEqual(s1["version"], 1)
        self.assertEqual(s1["rows"][0]["reserved_sheets"], 6)

        self.client_op.post(f"/orders/{oid}/print", {"expected_version": 2})
        st_exp, exp = self.client_m.get("/snapshots/REP-1/csv")
        self.assertEqual(st_exp, 200)
        self.assertEqual(exp["version"], 1)
        self.assertIn(";6;0;", exp["csv"])

        st2, s2 = self.client_c.post("/snapshots", {"code": "REP-1", "filter": {"paper_code": "P1"}})
        self.assertEqual(st2, 200)
        self.assertEqual(s2["version"], 2)
        self.assertEqual(s2["rows"][0]["print_sheets"], 6)

    def test_04_mandatory_scenario_and_f25_concurrent_defect(self):
        _, o = self.client_a.post(
            "/orders",
            {
                "client_code": "C4",
                "due_date": "2026-04-08 13:00",
                "rule_version": "V1",
                "items": [{"paper_code": "P1", "pages": 5, "copies": 3, "mode": "single"}],
            },
        )
        oid = o["caseId"]
        self.assertEqual(o["total_cost"], 60)
        self.client_op.post(f"/orders/{oid}/reserve", {"expected_version": 1})
        self.client_op.post(f"/orders/{oid}/print", {"expected_version": 2})

        _, detail = self.client_c.get(f"/orders/{oid}")
        item_id = detail["order"]["items"][0]["id"]
        base_ver = detail["order"]["version"]

        st_win1, res1 = self.client_c.post(
            f"/orders/{oid}/inspect",
            {
                "expected_version": base_ver,
                "item_id": item_id,
                "good_delta": 2,
                "defect_delta": 1,
                "reason": "Замятие листа",
                "request_reprint": True,
            },
        )
        st_win2, res2 = self.client_c.post(
            f"/orders/{oid}/inspect",
            {
                "expected_version": base_ver,
                "item_id": item_id,
                "good_delta": 2,
                "defect_delta": 1,
                "reason": "Повтор из второго окна",
                "request_reprint": True,
            },
        )
        self.assertEqual(st_win1, 200)
        self.assertEqual(st_win2, 409)
        self.assertEqual(res2["code"], "VERSION_CONFLICT")

        st_rep, rep = self.client_m.post(
            f"/orders/{oid}/reprint",
            {
                "expected_version": res1["version"],
                "reprint_request_id": res1["reprint_request_id"],
            },
        )
        self.assertEqual(st_rep, 200)
        self.assertEqual(rep["mode"], "single")
        self.assertEqual(rep["sheets_spent"], 5)
        self.assertEqual(rep["client_extra_cost"], 0)

        st_chk, chk = self.client_c.post(
            f"/orders/{oid}/inspect",
            {"expected_version": rep["version"], "item_id": item_id, "good_delta": 1, "defect_delta": 0},
        )
        self.assertEqual(st_chk, 200)
        st_iss, iss = self.client_c.post(
            f"/orders/{oid}/issue",
            {"expected_version": chk["version"], "item_id": item_id, "issue_delta": 3},
        )
        self.assertEqual(st_iss, 200)
        self.assertEqual(iss["status"], "issued")

        _, final_a = self.client_a.get(f"/orders/{oid}")
        self.assertEqual(final_a["order"]["total_cost"], 60)
        _, p_res = self.client_m.get("/papers")
        p1 = [p for p in p_res["papers"] if p["code"] == "P1"][0]
        self.assertEqual(p1["consumed_print"], 15)
        self.assertEqual(p1["consumed_reprint"], 5)
        self.assertEqual(p1["free"], 130)


if __name__ == "__main__":
    unittest.main()
