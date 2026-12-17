import os
import shutil
import sys
import tempfile
import threading
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from api.server import create_server
from db.database import connect, get_schema_version, init_v1, migrate_to_v2
from shared.http_client import ApiClient


class TestApiAndDb(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="copycenter_api_")
        self.db_path = os.path.join(self.tmp_dir, "test.db")
        init_v1(self.db_path)
        migrate_to_v2(self.db_path)
        self._start_server()

    def _start_server(self):
        self.server, self.service = create_server(self.db_path, "127.0.0.1", 0)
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

    def _read_csv(self, name):
        with open(os.path.join(ROOT_DIR, "csv_data", name), "r", encoding="utf-8") as f:
            return f.read()

    def test_01_restart_persistence(self):
        self.client_m.post("/papers", {"code": "P1", "format": "A4", "gsm": 80, "initial_stock": 100})
        st, created = self.client_a.post(
            "/orders",
            {
                "client_code": "C4",
                "due_date": "2026-04-08 13:00",
                "items": [{"paper_code": "P1", "pages": 5, "copies": 3, "mode": "single"}],
            },
        )
        self.assertEqual(st, 201)
        oid = created["caseId"]
        self._stop_server()
        self._start_server()
        st2, fetched = self.client_m.get(f"/orders/{oid}")
        self.assertEqual(st2, 200)
        self.assertEqual(fetched["order"]["total_cost"], 60)

    def test_02_operator_cannot_import(self):
        st, res = self.client_op.post(
            "/papers/import",
            {"filename": "input.csv", "content": self._read_csv("input.csv")},
        )
        self.assertEqual(st, 403)
        self.assertFalse(res["ok"])

    def test_03_migration_idempotent(self):
        v1_db = os.path.join(self.tmp_dir, "v1.db")
        init_v1(v1_db)
        conn = connect(v1_db)
        conn.execute("INSERT INTO papers(code, format, gsm, initial_stock, active) VALUES ('P1', 'A4', 80, 150, 1)")
        conn.commit()
        conn.close()
        self.assertEqual(get_schema_version(v1_db), "1")
        migrate_to_v2(v1_db)
        migrate_to_v2(v1_db)
        self.assertEqual(get_schema_version(v1_db), "2")
        conn = connect(v1_db)
        cnt = conn.execute("SELECT COUNT(*) AS c FROM papers WHERE code = 'P1'").fetchone()["c"]
        conn.close()
        self.assertEqual(cnt, 1)

    def test_04_import_valid_csv(self):
        st, res = self.client_m.post(
            "/papers/import",
            {"filename": "input.csv", "content": self._read_csv("input.csv")},
        )
        self.assertEqual(st, 200)
        self.assertEqual(res["accepted"], 2)
        _, p_res = self.client_m.get("/papers")
        self.assertEqual(len(p_res["papers"]), 2)

    def test_05_repeat_import_and_conflict(self):
        self.client_m.post("/papers/import", {"filename": "input.csv", "content": self._read_csv("input.csv")})
        st2, res2 = self.client_m.post(
            "/papers/import",
            {"filename": "input.csv", "content": self._read_csv("input.csv")},
        )
        self.assertEqual(st2, 200)
        self.assertEqual(res2["accepted"], 0)
        self.assertEqual(res2["skipped"], 2)
        conflict_csv = "paper;format;gsm;stock\nP1;A4;80;999\n"
        st3, res3 = self.client_m.post(
            "/papers/import",
            {"filename": "conflict.csv", "content": conflict_csv},
        )
        self.assertEqual(st3, 400)
        self.assertEqual(res3.get("existing_id"), "P1")

    def test_06_invalid_csv_rollback(self):
        st, res = self.client_m.post(
            "/papers/import",
            {"filename": "invalid.csv", "content": self._read_csv("invalid.csv")},
        )
        self.assertEqual(st, 400)
        self.assertEqual(res["line"], 4)
        self.assertEqual(res["field"], "stock")
        _, p_res = self.client_m.get("/papers")
        self.assertEqual(len(p_res["papers"]), 0)

    def test_07_injected_failure_p05_rollback(self):
        st, res = self.client_m.post(
            "/papers/import",
            {
                "filename": "input.csv",
                "content": self._read_csv("input.csv"),
                "fail_after_first_write": True,
            },
        )
        self.assertEqual(st, 500)
        conn = connect(self.db_path)
        papers_cnt = conn.execute("SELECT COUNT(*) AS c FROM papers").fetchone()["c"]
        ev_cnt = conn.execute("SELECT COUNT(*) AS c FROM events WHERE action = 'import_paper'").fetchone()["c"]
        conn.close()
        self.assertEqual(papers_cnt, 0)
        self.assertEqual(ev_cnt, 0)
        st2, res2 = self.client_m.post(
            "/papers/import",
            {"filename": "input.csv", "content": self._read_csv("input.csv")},
        )
        self.assertEqual(st2, 200)
        self.assertEqual(res2["accepted"], 2)

    def test_08_idempotent_command_repeat_p09(self):
        self.client_m.post("/papers", {"code": "P1", "format": "A4", "gsm": 80, "initial_stock": 100})
        payload = {
            "command_id": "cmd-p09-1",
            "client_code": "C4",
            "due_date": "2026-04-08 13:00",
            "items": [{"paper_code": "P1", "pages": 5, "copies": 3, "mode": "single"}],
            "hide_response": True,
        }
        st1, _ = self.client_a.post("/orders", payload)
        self.assertEqual(st1, 503)
        payload["hide_response"] = False
        st2, res2 = self.client_a.post("/orders", payload)
        self.assertEqual(st2, 201)
        st3, res3 = self.client_a.post("/orders", payload)
        self.assertEqual(st3, 201)
        self.assertEqual(res2["caseId"], res3["caseId"])

    def test_09_command_body_conflict_p09(self):
        self.client_m.post("/papers", {"code": "P1", "format": "A4", "gsm": 80, "initial_stock": 100})
        p1 = {
            "command_id": "cmd-p09-conflict",
            "client_code": "C4",
            "due_date": "2026-04-08 13:00",
            "items": [{"paper_code": "P1", "pages": 5, "copies": 3, "mode": "single"}],
        }
        st1, _ = self.client_a.post("/orders", p1)
        self.assertEqual(st1, 201)
        p2 = {
            "command_id": "cmd-p09-conflict",
            "client_code": "C4",
            "due_date": "2026-04-08 13:00",
            "items": [{"paper_code": "P1", "pages": 5, "copies": 4, "mode": "single"}],
        }
        st2, res2 = self.client_a.post("/orders", p2)
        self.assertEqual(st2, 409)
        self.assertEqual(res2["code"], "COMMAND_CONFLICT")

    def test_10_stale_version_conflict_p10_and_p06(self):
        self.client_m.post("/papers", {"code": "P1", "format": "A4", "gsm": 80, "initial_stock": 20})
        _, o = self.client_a.post(
            "/orders",
            {
                "client_code": "C4",
                "due_date": "2026-04-08 13:00",
                "items": [
                    {"paper_code": "P1", "pages": 15, "copies": 1, "mode": "single"},
                    {"paper_code": "P1", "pages": 10, "copies": 1, "mode": "single"},
                ],
            },
        )
        oid = o["caseId"]
        st_fail, _ = self.client_op.post(f"/orders/{oid}/reserve", {"expected_version": 1})
        self.assertEqual(st_fail, 400)
        _, upd = self.client_a.put(
            f"/orders/{oid}",
            {
                "expected_version": 1,
                "items": [{"paper_code": "P1", "pages": 10, "copies": 1, "mode": "single"}],
            },
        )
        self.assertEqual(upd["version"], 2)
        st_stale, res_stale = self.client_op.post(f"/orders/{oid}/reserve", {"expected_version": 1})
        self.assertEqual(st_stale, 409)
        self.assertEqual(res_stale["code"], "VERSION_CONFLICT")


if __name__ == "__main__":
    unittest.main()
