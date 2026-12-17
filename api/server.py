import argparse
import json
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from api.service import CopyCenterService
from db.database import init_v1, migrate_to_v2
from shared.calc import calc_order


def make_handler(service):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _send_json(self, status_code, payload):
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self):
            length = int(self.headers.get("Content-Length", 0))
            if length == 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8")
            return json.loads(raw)

        def _role_author(self):
            role = self.headers.get("X-Role", "client").strip()
            author = self.headers.get("X-Author", "user1").strip()
            return role, author

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            params = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items()}
            role, author = self._role_author()

            if path == "/health":
                st, body = service.health()
            elif path == "/papers":
                st, body = service.list_papers()
            elif path == "/orders":
                st, body = service.list_orders(role, author, params)
            elif path.startswith("/orders/"):
                oid = path.split("/")[2]
                st, body = service.get_order(role, author, oid)
            elif path == "/replenishments":
                st, body = service.list_replenishments()
            elif path == "/summary":
                st, body = service.summary(params)
            elif path.startswith("/snapshots/") and path.endswith("/csv"):
                code = path.split("/")[2]
                st, body = service.export_snapshot_csv(role, code)
            elif path.startswith("/snapshots/"):
                code = path.split("/")[2]
                st, body = service.get_snapshot(code)
            elif path == "/events":
                st, body = service.list_events(params)
            else:
                st, body = 404, {"ok": False, "error": "Маршрут не найден"}
            self._send_json(st, body)

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            role, author = self._role_author()
            data = self._read_json()

            if path == "/calc/preview":
                res = calc_order(data.get("items") or [])
                st, body = (200 if res["ok"] else 400), res
            elif path == "/papers":
                st, body = service.add_paper(role, author, data)
            elif path == "/papers/import":
                st, body = service.import_papers_csv(role, author, data)
            elif path == "/orders":
                st, body = service.create_order(role, author, data)
            elif path.startswith("/orders/") and path.endswith("/return"):
                oid = path.split("/")[2]
                st, body = service.return_order(role, author, oid, data)
            elif path.startswith("/orders/") and path.endswith("/reserve"):
                oid = path.split("/")[2]
                st, body = service.reserve_order(role, author, oid, data)
            elif path.startswith("/orders/") and path.endswith("/cancel"):
                oid = path.split("/")[2]
                st, body = service.cancel_order(role, author, oid, data)
            elif path.startswith("/orders/") and path.endswith("/print"):
                oid = path.split("/")[2]
                st, body = service.print_order(role, author, oid, data)
            elif path.startswith("/orders/") and path.endswith("/inspect"):
                oid = path.split("/")[2]
                st, body = service.inspect_item(role, author, oid, data)
            elif path.startswith("/orders/") and path.endswith("/reprint"):
                oid = path.split("/")[2]
                st, body = service.reprint_order(role, author, oid, data)
            elif path.startswith("/orders/") and path.endswith("/issue"):
                oid = path.split("/")[2]
                st, body = service.issue_item(role, author, oid, data)
            elif path.startswith("/orders/") and path.endswith("/confirm-receipt"):
                oid = path.split("/")[2]
                st, body = service.confirm_receipt(role, author, oid, data)
            elif path == "/replenishments/calc":
                st, body = service.calc_replenishment_for_drafts(role, data)
            elif path == "/replenishments":
                st, body = service.create_replenishment(role, author, data)
            elif path.startswith("/replenishments/") and path.endswith("/deliver"):
                rep_id = int(path.split("/")[2])
                st, body = service.deliver_replenishment(role, author, rep_id)
            elif path == "/snapshots":
                st, body = service.save_snapshot(role, author, data)
            else:
                st, body = 404, {"ok": False, "error": "Маршрут не найден"}
            self._send_json(st, body)

        def do_PUT(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            role, author = self._role_author()
            data = self._read_json()

            if path.startswith("/orders/"):
                oid = path.split("/")[2]
                st, body = service.update_order(role, author, oid, data)
            else:
                st, body = 404, {"ok": False, "error": "Маршрут не найден"}
            self._send_json(st, body)

    return Handler


def create_server(db_path, host="127.0.0.1", port=8765):
    service = CopyCenterService(db_path)
    return ThreadingHTTPServer((host, port), make_handler(service)), service


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=os.path.join(ROOT_DIR, "db", "copycenter.db"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--init-v1", action="store_true")
    parser.add_argument("--migrate-v2", action="store_true")
    args = parser.parse_args()

    if args.init_v1 or not os.path.exists(args.db):
        init_v1(args.db)
    if args.migrate_v2:
        migrate_to_v2(args.db)

    server, _ = create_server(args.db, args.host, args.port)
    print(f"Сервис API запущен на http://{args.host}:{args.port} (БД: {args.db})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Сервис API остановлен")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
