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
from client_b.app import ClientBApp
from client_c.app import ClientCApp
from db.database import init_v1, migrate_to_v2
from shared.http_client import ApiClient


class TestUiClients(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="copycenter_ui_")
        self.db_path = os.path.join(self.tmp_dir, "ui.db")
        init_v1(self.db_path)
        migrate_to_v2(self.db_path)
        self.server, _ = create_server(self.db_path, "127.0.0.1", 0)
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        m = ApiClient(self.url, role="master", author="master1")
        m.post("/papers", {"code": "P1", "format": "A4", "gsm": 80, "initial_stock": 20})
        self.root = tk.Tk()
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_ui_a_success_create(self):
        app = ClientAApp(self.root, api_url=self.url, client_code="C4", draft_file=os.path.join(self.tmp_dir, "d.json"))
        app.paper_var.set("P1")
        app.pages_var.set("5")
        app.copies_var.set("3")
        app.mode_var.set("duplex")
        app.add_draft_item()
        res = app.submit_order()
        self.assertTrue(res["ok"])
        self.assertIn(res["caseId"], app.tree_orders.get_children())

    def test_02_ui_a_fail_keeps_input(self):
        app = ClientAApp(self.root, api_url=self.url, client_code="C4", draft_file=os.path.join(self.tmp_dir, "d.json"))
        app.pages_var.set("5")
        app.copies_var.set("0")
        app.add_draft_item()
        self.assertIn("Отказ", app.a2_error_var.get())
        self.assertEqual(app.pages_var.get(), "5")
        self.assertEqual(app.copies_var.get(), "0")

    def test_03_ui_b_success_reserve(self):
        a = ApiClient(self.url, role="client", author="C4")
        _, o = a.post(
            "/orders",
            {"client_code": "C4", "due_date": "2026-04-08 13:00", "items": [{"paper_code": "P1", "pages": 5, "copies": 2, "mode": "single"}]},
        )
        app = ClientBApp(self.root, api_url=self.url, role="operator", author="op1")
        app.b2_id_var.set(o["caseId"])
        app.load_b2_by_id()
        app.reserve_current()
        self.assertEqual(app.current_order["status"], "reserved")

    def test_04_ui_b_fail_insufficient_paper(self):
        a = ApiClient(self.url, role="client", author="C4")
        _, o = a.post(
            "/orders",
            {"client_code": "C4", "due_date": "2026-04-08 13:00", "items": [{"paper_code": "P1", "pages": 15, "copies": 2, "mode": "single"}]},
        )
        app = ClientBApp(self.root, api_url=self.url, role="operator", author="op1")
        app.b2_id_var.set(o["caseId"])
        app.load_b2_by_id()
        app.reserve_current()
        self.assertEqual(app.current_order["status"], "draft")
        self.assertIn("Не хватает бумаги", app.status_var.get())

    def test_05_ui_c_success_inspect_and_issue(self):
        a = ApiClient(self.url, role="client", author="C4")
        op = ApiClient(self.url, role="operator", author="op1")
        _, o = a.post(
            "/orders",
            {"client_code": "C4", "due_date": "2026-04-08 13:00", "items": [{"paper_code": "P1", "pages": 5, "copies": 2, "mode": "single"}]},
        )
        oid = o["caseId"]
        op.post(f"/orders/{oid}/reserve", {"expected_version": 1})
        op.post(f"/orders/{oid}/print", {"expected_version": 2})

        app = ClientCApp(self.root, api_url=self.url, author="insp1")
        app.load_order(oid)
        app.good_var.set("2")
        app.defect_var.set("0")
        app.submit_good_only()
        app.issue_var.set("2")
        app.issue_selected()
        self.assertEqual(app.current_order["status"], "issued")

    def test_06_ui_c_fail_over_issue_keeps_input(self):
        a = ApiClient(self.url, role="client", author="C4")
        op = ApiClient(self.url, role="operator", author="op1")
        _, o = a.post(
            "/orders",
            {"client_code": "C4", "due_date": "2026-04-08 13:00", "items": [{"paper_code": "P1", "pages": 5, "copies": 2, "mode": "single"}]},
        )
        oid = o["caseId"]
        op.post(f"/orders/{oid}/reserve", {"expected_version": 1})
        op.post(f"/orders/{oid}/print", {"expected_version": 2})

        app = ClientCApp(self.root, api_url=self.url, author="insp1")
        app.load_order(oid)
        app.issue_var.set("5")
        app.issue_selected()
        self.assertIn("Нельзя выдать", app.c4_issue_msg.get())
        self.assertEqual(app.issue_var.get(), "5")


if __name__ == "__main__":
    unittest.main()
