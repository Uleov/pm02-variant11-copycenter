import csv
import hashlib
import io
import json
import uuid
from datetime import datetime, timezone
from db.database import connect, get_schema_version
from shared.calc import calc_item, calc_order, calc_replenishment


def now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def make_hash(payload):
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class CopyCenterService:
    def __init__(self, db_path):
        self.db_path = db_path
        self.last_command_id = ""
        self.last_error = ""

    def health(self):
        ver = get_schema_version(self.db_path)
        return 200, {
            "ok": True,
            "status": "работает",
            "schema_version": ver,
            "last_command_id": self.last_command_id,
            "last_error": self.last_error,
        }

    def _log_event(self, conn, profile, object_id, action, old_state, new_state, details="", base_ref=""):
        conn.execute(
            "INSERT INTO events(moment, profile, object_id, action, old_state, new_state, details, base_ref) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (now_iso(), profile, object_id, action, old_state, new_state, details, base_ref),
        )

    def _check_command(self, conn, command_id, action, payload):
        if not command_id:
            return None
        row = conn.execute(
            "SELECT action, request_hash, response_json, status_code FROM commands WHERE command_id = ?",
            (command_id,),
        ).fetchone()
        if not row:
            return None
        req_hash = make_hash(payload)
        if row["request_hash"] != req_hash or row["action"] != action:
            err = {
                "ok": False,
                "code": "COMMAND_CONFLICT",
                "error": "Конфликт: код команды уже использован с другими данными",
            }
            self.last_error = err["error"]
            return 409, err
        return row["status_code"], json.loads(row["response_json"])

    def _save_command(self, conn, command_id, action, payload, status_code, response):
        if not command_id:
            return
        self.last_command_id = command_id
        conn.execute(
            "INSERT OR IGNORE INTO commands(command_id, action, request_hash, response_json, status_code, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                command_id,
                action,
                make_hash(payload),
                json.dumps(response, ensure_ascii=False),
                status_code,
                now_iso(),
            ),
        )

    def _paper_stats(self, conn, paper_code=None):
        where = "WHERE p.code = ?" if paper_code else ""
        params = (paper_code,) if paper_code else ()
        is_v2 = get_schema_version(self.db_path) == "2"
        delivered_sql = (
            "COALESCE((SELECT SUM(delivered_sheets) FROM replenishments r WHERE r.paper_code = p.code AND r.status = 'delivered'), 0)"
            if is_v2
            else "0"
        )
        rows = conn.execute(
            f"SELECT p.code, p.format, p.gsm, p.initial_stock, p.active, "
            f"{delivered_sql} AS delivered, "
            f"COALESCE((SELECT SUM(sheets) FROM consumptions c WHERE c.paper_code = p.code AND c.reason = 'print'), 0) AS consumed_print, "
            f"COALESCE((SELECT SUM(sheets) FROM consumptions c WHERE c.paper_code = p.code AND c.reason = 'reprint'), 0) AS consumed_reprint, "
            f"COALESCE((SELECT SUM(sheets) FROM reserves rv WHERE rv.paper_code = p.code AND rv.state = 'active'), 0) AS reserved "
            f"FROM papers p {where} ORDER BY p.code",
            params,
        ).fetchall()
        result = []
        for r in rows:
            physical = r["initial_stock"] + r["delivered"] - r["consumed_print"] - r["consumed_reprint"]
            free = physical - r["reserved"]
            result.append(
                {
                    "code": r["code"],
                    "format": r["format"],
                    "gsm": r["gsm"],
                    "initial_stock": r["initial_stock"],
                    "delivered": r["delivered"],
                    "consumed_print": r["consumed_print"],
                    "consumed_reprint": r["consumed_reprint"],
                    "reserved": r["reserved"],
                    "physical": physical,
                    "free": free,
                    "active": bool(r["active"]),
                }
            )
        return result

    def list_papers(self):
        conn = connect(self.db_path)
        try:
            return 200, {"ok": True, "papers": self._paper_stats(conn)}
        finally:
            conn.close()

    def add_paper(self, role, author, data):
        if role != "master":
            return 403, {"ok": False, "error": "Недостаточно прав: требуется Мастер смены"}
        code = str(data.get("code", "")).strip()
        fmt = str(data.get("format", "")).strip()
        try:
            gsm = int(data.get("gsm"))
            stock = int(data.get("initial_stock"))
        except Exception:
            return 400, {"ok": False, "error": "Плотность и запас должны быть целыми числами"}
        if not code or not fmt or gsm <= 0 or stock < 0:
            return 400, {"ok": False, "error": "Проверьте код, формат, плотность (>0) и запас (>=0)"}
        conn = connect(self.db_path)
        try:
            existing = conn.execute("SELECT code FROM papers WHERE code = ?", (code,)).fetchone()
            if existing:
                return 409, {"ok": False, "error": f"Бумага уже существует: {existing['code']}", "existing_id": existing["code"]}
            conn.execute(
                "INSERT INTO papers(code, format, gsm, initial_stock, active) VALUES (?, ?, ?, ?, 1)",
                (code, fmt, gsm, stock),
            )
            self._log_event(conn, author, code, "add_paper", "", "active", f"{fmt} {gsm} г/м2 запас {stock}")
            conn.commit()
            return 201, {"ok": True, "code": code}
        finally:
            conn.close()

    def import_papers_csv(self, role, author, data):
        if role != "master":
            return 403, {"ok": False, "error": "Запрещено: импорт доступен только профилю Мастер смены"}
        filename = str(data.get("filename", "input.csv"))
        content = data.get("content", "")
        fail_after_first = bool(data.get("fail_after_first_write", False))
        reader = csv.DictReader(io.StringIO(content), delimiter=";")
        expected_fields = ["paper", "format", "gsm", "stock"]
        if reader.fieldnames != expected_fields:
            return 400, {"ok": False, "error": f"Неверные заголовки CSV. Ожидаются: {';'.join(expected_fields)}"}

        parsed_rows = []
        for idx, row in enumerate(reader, start=2):
            code = (row.get("paper") or "").strip()
            fmt = (row.get("format") or "").strip()
            gsm_raw = (row.get("gsm") or "").strip()
            stock_raw = (row.get("stock") or "").strip()
            if not code:
                return self._record_import_error(filename, author, idx, "paper", "Пустой код бумаги")
            if not fmt:
                return self._record_import_error(filename, author, idx, "format", "Пустой формат бумаги")
            try:
                gsm = int(gsm_raw)
            except Exception:
                return self._record_import_error(filename, author, idx, "gsm", "Плотность должна быть целым числом")
            if gsm <= 0:
                return self._record_import_error(filename, author, idx, "gsm", "Плотность должна быть больше 0")
            try:
                stock = int(stock_raw)
            except Exception:
                return self._record_import_error(filename, author, idx, "stock", "Запас должен быть целым числом")
            if stock < 0:
                return self._record_import_error(
                    filename,
                    author,
                    idx,
                    "stock",
                    "Количество листов в начале смены не может быть отрицательным",
                )
            parsed_rows.append((idx, code, fmt, gsm, stock))

        conn = connect(self.db_path)
        accepted = 0
        skipped = 0
        try:
            conn.execute("BEGIN")
            seen_in_file = {}
            for idx, code, fmt, gsm, stock in parsed_rows:
                if code in seen_in_file:
                    conn.rollback()
                    return self._record_import_error(filename, author, idx, "paper", f"Дубль кода {code} внутри файла")
                seen_in_file[code] = True
                ex = conn.execute(
                    "SELECT code, format, gsm, initial_stock FROM papers WHERE code = ?", (code,)
                ).fetchone()
                if ex:
                    if ex["format"] == fmt and ex["gsm"] == gsm and ex["initial_stock"] == stock:
                        skipped += 1
                        continue
                    conn.rollback()
                    return self._record_import_error(
                        filename,
                        author,
                        idx,
                        "paper",
                        f"Конфликт по ключу {ex['code']}: другие значения для существующей записи",
                        existing_id=ex["code"],
                    )
                conn.execute(
                    "INSERT INTO papers(code, format, gsm, initial_stock, active) VALUES (?, ?, ?, ?, 1)",
                    (code, fmt, gsm, stock),
                )
                self._log_event(conn, author, code, "import_paper", "", "active", f"из {filename}")
                accepted += 1
                if fail_after_first and accepted == 1:
                    raise RuntimeError("Искусственный сбой внутри операции импорта")
            conn.execute(
                "INSERT INTO import_logs(filename, author, accepted, skipped, error_reason, created_at) "
                "VALUES (?, ?, ?, ?, '', ?)",
                (filename, author, accepted, skipped, now_iso()),
            )
            conn.commit()
            return 200, {
                "ok": True,
                "filename": filename,
                "accepted": accepted,
                "skipped": skipped,
                "message": f"Импорт завершён: добавлено {accepted}, пропущено {skipped}",
            }
        except RuntimeError as exc:
            conn.rollback()
            self.last_error = str(exc)
            return 500, {"ok": False, "code": "INJECTED_FAILURE", "error": str(exc)}
        finally:
            conn.close()

    def _record_import_error(self, filename, author, line_no, field, reason, existing_id=None):
        full_msg = f"Строка {line_no}, поле {field}: {reason}"
        self.last_error = full_msg
        conn = connect(self.db_path)
        try:
            ver = get_schema_version(self.db_path)
            if ver == "2":
                conn.execute(
                    "INSERT INTO import_logs(filename, author, accepted, skipped, error_reason, created_at) "
                    "VALUES (?, ?, 0, 0, ?, ?)",
                    (filename, author, full_msg, now_iso()),
                )
                conn.commit()
        finally:
            conn.close()
        resp = {
            "ok": False,
            "code": "IMPORT_VALIDATION_ERROR",
            "line": line_no,
            "field": field,
            "reason": reason,
            "error": full_msg,
        }
        if existing_id:
            resp["existing_id"] = existing_id
        return 400, resp

    def _next_order_id(self, conn):
        row = conn.execute("SELECT COUNT(*) AS cnt FROM orders").fetchone()
        n = row["cnt"] + 1
        while True:
            cid = f"ORD-{n:04d}"
            exists = conn.execute("SELECT 1 FROM orders WHERE id = ?", (cid,)).fetchone()
            if not exists:
                return cid
            n += 1

    def _allowed_actions(self, status, role):
        actions = []
        if role == "client":
            if status in ("draft", "returned"):
                actions.append("edit")
            if status in ("checked", "issued"):
                actions.append("confirm_receipt")
        elif role in ("operator", "master"):
            if status in ("draft", "returned"):
                actions.extend(["reserve", "return", "cancel"])
            if status == "reserved":
                actions.extend(["change_copies", "print", "cancel"])
            if status == "reprint_needed" and role == "master":
                actions.append("reprint")
        elif role == "inspector":
            if status in ("printed", "reprint_needed", "checked"):
                actions.extend(["inspect", "issue"])
        return actions

    def _build_order_dict(self, conn, order_row, role):
        oid = order_row["id"]
        items = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM order_items WHERE order_id = ? ORDER BY id", (oid,)
            ).fetchall()
        ]
        reserves = [
            dict(r)
            for r in conn.execute(
                "SELECT rv.* FROM reserves rv JOIN order_items oi ON oi.id = rv.item_id WHERE oi.order_id = ? ORDER BY rv.id",
                (oid,),
            ).fetchall()
        ]
        consumptions = [
            dict(r)
            for r in conn.execute(
                "SELECT c.* FROM consumptions c JOIN order_items oi ON oi.id = c.item_id WHERE oi.order_id = ? ORDER BY c.id",
                (oid,),
            ).fetchall()
        ]
        defects = [
            dict(r)
            for r in conn.execute(
                "SELECT d.* FROM defect_acts d JOIN order_items oi ON oi.id = d.item_id WHERE oi.order_id = ? ORDER BY d.id",
                (oid,),
            ).fetchall()
        ]
        reprints = []
        if get_schema_version(self.db_path) == "2":
            reprints = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM reprint_requests WHERE order_id = ? ORDER BY id", (oid,)
                ).fetchall()
            ]
        revisions = [
            dict(r)
            for r in conn.execute(
                "SELECT version, snapshot_json, author, created_at FROM order_revisions WHERE order_id = ? ORDER BY version",
                (oid,),
            ).fetchall()
        ]
        events = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM events WHERE object_id = ? ORDER BY moment, event_no", (oid,)
            ).fetchall()
        ]
        res = {
            "id": oid,
            "caseId": oid,
            "client_code": order_row["client_code"],
            "due_date": order_row["due_date"],
            "created_at": order_row["created_at"],
            "status": order_row["status"],
            "version": order_row["version"],
            "rule_version": order_row["rule_version"],
            "total_cost": order_row["total_cost"],
            "return_reason": order_row["return_reason"],
            "author": order_row["author"],
            "items": items,
            "revisions": revisions,
            "allowed_actions": self._allowed_actions(order_row["status"], role),
        }
        if role != "client":
            res["reserves"] = reserves
            res["consumptions"] = consumptions
            res["defect_acts"] = defects
            res["reprint_requests"] = reprints
            res["events"] = events
        else:
            res["events"] = [
                {
                    "event_no": e["event_no"],
                    "moment": e["moment"],
                    "action": e["action"],
                    "old_state": e["old_state"],
                    "new_state": e["new_state"],
                }
                for e in events
            ]
        return res

    def list_orders(self, role, author, params):
        conn = connect(self.db_path)
        try:
            where = ["active = 1"]
            args = []
            if role == "client":
                client_filter = params.get("client_code") or author
                where.append("client_code = ?")
                args.append(client_filter)
            elif params.get("client_code"):
                where.append("client_code LIKE ?")
                args.append(f"%{params['client_code']}%")

            if params.get("status"):
                where.append("status = ?")
                args.append(params["status"])
            if params.get("due_date"):
                where.append("due_date LIKE ?")
                args.append(f"%{params['due_date']}%")
            if params.get("search"):
                s = f"%{params['search']}%"
                where.append("(id LIKE ? OR client_code LIKE ? OR due_date LIKE ?)")
                args.extend([s, s, s])

            sort_map = {
                "due_date": "due_date",
                "created_at": "created_at",
                "id": "id",
                "total_cost": "total_cost",
            }
            sort_col = sort_map.get(params.get("sort_by", "due_date"), "due_date")
            sort_dir = "DESC" if str(params.get("sort_dir", "asc")).lower() == "desc" else "ASC"
            page = max(1, int(params.get("page", 1)))
            page_size = max(1, min(100, int(params.get("page_size", 20))))
            offset = (page - 1) * page_size

            where_sql = " AND ".join(where)
            total = conn.execute(f"SELECT COUNT(*) AS cnt FROM orders WHERE {where_sql}", args).fetchone()["cnt"]
            rows = conn.execute(
                f"SELECT * FROM orders WHERE {where_sql} ORDER BY {sort_col} {sort_dir}, id ASC LIMIT ? OFFSET ?",
                args + [page_size, offset],
            ).fetchall()
            out = []
            for r in rows:
                item_rows = conn.execute(
                    "SELECT * FROM order_items WHERE order_id = ? ORDER BY id", (r["id"],)
                ).fetchall()
                d = dict(r)
                d["caseId"] = r["id"]
                d["items"] = [dict(it) for it in item_rows]
                d["allowed_actions"] = self._allowed_actions(r["status"], role)
                out.append(d)
            return 200, {
                "ok": True,
                "total": total,
                "page": page,
                "page_size": page_size,
                "orders": out,
            }
        finally:
            conn.close()

    def get_order(self, role, author, order_id):
        conn = connect(self.db_path)
        try:
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            if not row:
                return 404, {"ok": False, "error": f"Заказ {order_id} не найден"}
            if role == "client" and row["client_code"] != author and row["author"] != author:
                return 403, {"ok": False, "error": "Нет доступа к чужому заказу"}
            return 200, {"ok": True, "order": self._build_order_dict(conn, row, role)}
        finally:
            conn.close()

    def create_order(self, role, author, data):
        if role not in ("client", "operator", "master"):
            return 403, {"ok": False, "error": "Роль не может создавать заказы"}
        command_id = data.get("command_id") or str(uuid.uuid4())
        payload_for_hash = {
            "client_code": data.get("client_code"),
            "due_date": data.get("due_date"),
            "items": data.get("items"),
            "rule_version": data.get("rule_version"),
        }
        conn = connect(self.db_path)
        try:
            cached = self._check_command(conn, command_id, "create_order", payload_for_hash)
            if cached:
                return cached
            client_code = str(data.get("client_code") or author).strip()
            due_date = str(data.get("due_date") or "").strip()
            items = data.get("items") or []
            if not client_code or not due_date or not items:
                return 400, {"ok": False, "error": "Укажите клиента, срок и хотя бы одну позицию"}

            calc = calc_order(items)
            if not calc["ok"]:
                self.last_error = calc["error"]
                return 400, calc

            for it in calc["items"]:
                p = conn.execute("SELECT code FROM papers WHERE code = ? AND active = 1", (it["paper_code"],)).fetchone()
                if not p:
                    return 400, {"ok": False, "error": f"Бумага {it['paper_code']} не найдена"}

            conn.execute("BEGIN")
            oid = self._next_order_id(conn)
            ts = now_iso()
            rule_ver = data.get("rule_version") or ("V2" if any(i["mode"] == "duplex" for i in calc["items"]) else "V1")
            conn.execute(
                "INSERT INTO orders(id, client_code, due_date, created_at, status, version, rule_version, total_cost, return_reason, author, active) "
                "VALUES (?, ?, ?, ?, 'draft', 1, ?, ?, '', ?, 1)",
                (oid, client_code, due_date, ts, rule_ver, calc["total_cost"], author),
            )
            for it in calc["items"]:
                conn.execute(
                    "INSERT INTO order_items(order_id, paper_code, pages, copies, mode, sheets, cost) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (oid, it["paper_code"], it["pages"], it["copies"], it["mode"], it["sheets"], it["cost"]),
                )
            snap = {"client_code": client_code, "due_date": due_date, "items": calc["items"], "total_cost": calc["total_cost"]}
            conn.execute(
                "INSERT INTO order_revisions(order_id, version, snapshot_json, author, created_at) VALUES (?, 1, ?, ?, ?)",
                (oid, json.dumps(snap, ensure_ascii=False), author, ts),
            )
            self._log_event(conn, author, oid, "create_order", "", "draft", f"Смета {calc['total_cost']} руб.")
            resp = {
                "ok": True,
                "caseId": oid,
                "id": oid,
                "version": 1,
                "status": "draft",
                "total_cost": calc["total_cost"],
                "total_sheets": calc["total_sheets"],
                "command_id": command_id,
            }
            self._save_command(conn, command_id, "create_order", payload_for_hash, 201, resp)
            conn.commit()
            if data.get("hide_response"):
                return 503, {"ok": False, "code": "SIMULATED_DROP", "error": "Учебный режим: ответ скрыт после сохранения"}
            return 201, resp
        finally:
            conn.close()

    def update_order(self, role, author, order_id, data):
        command_id = data.get("command_id") or str(uuid.uuid4())
        expected_version = data.get("expected_version")
        payload_for_hash = {
            "order_id": order_id,
            "due_date": data.get("due_date"),
            "items": data.get("items"),
            "expected_version": expected_version,
        }
        conn = connect(self.db_path)
        try:
            cached = self._check_command(conn, command_id, "update_order", payload_for_hash)
            if cached:
                return cached
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            if not row:
                return 404, {"ok": False, "error": "Заказ не найден"}
            if role == "client" and row["client_code"] != author and row["author"] != author:
                return 403, {"ok": False, "error": "Нет доступа к чужому заказу"}
            if expected_version is not None and int(expected_version) != row["version"]:
                return 409, {
                    "ok": False,
                    "code": "VERSION_CONFLICT",
                    "error": f"Данные устарели: ожидалась версия {expected_version}, текущая {row['version']}",
                    "current_order": self._build_order_dict(conn, row, role),
                }

            items = data.get("items") or []
            due_date = str(data.get("due_date") or row["due_date"]).strip()
            calc = calc_order(items)
            if not calc["ok"]:
                self.last_error = calc["error"]
                return 400, calc

            if row["status"] in ("draft", "returned"):
                conn.execute("BEGIN")
                new_ver = row["version"] + 1
                conn.execute("DELETE FROM order_items WHERE order_id = ?", (order_id,))
                for it in calc["items"]:
                    conn.execute(
                        "INSERT INTO order_items(order_id, paper_code, pages, copies, mode, sheets, cost) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (order_id, it["paper_code"], it["pages"], it["copies"], it["mode"], it["sheets"], it["cost"]),
                    )
                conn.execute(
                    "UPDATE orders SET due_date = ?, status = 'draft', version = ?, total_cost = ?, return_reason = '' WHERE id = ?",
                    (due_date, new_ver, calc["total_cost"], order_id),
                )
                snap = {"client_code": row["client_code"], "due_date": due_date, "items": calc["items"], "total_cost": calc["total_cost"]}
                conn.execute(
                    "INSERT INTO order_revisions(order_id, version, snapshot_json, author, created_at) VALUES (?, ?, ?, ?, ?)",
                    (order_id, new_ver, json.dumps(snap, ensure_ascii=False), author, now_iso()),
                )
                self._log_event(conn, author, order_id, "update_order", row["status"], "draft", f"Редакция v{new_ver}")
                resp = {"ok": True, "caseId": order_id, "version": new_ver, "status": "draft", "total_cost": calc["total_cost"]}
                self._save_command(conn, command_id, "update_order", payload_for_hash, 200, resp)
                conn.commit()
                return 200, resp

            if row["status"] == "reserved":
                if role not in ("operator", "master"):
                    return 403, {"ok": False, "error": "Изменять тираж после резерва может только оператор или мастер"}
                cur_reserves = {}
                for rv in conn.execute(
                    "SELECT rv.paper_code, SUM(rv.sheets) AS s FROM reserves rv "
                    "JOIN order_items oi ON oi.id = rv.item_id WHERE oi.order_id = ? AND rv.state = 'active' GROUP BY rv.paper_code",
                    (order_id,),
                ).fetchall():
                    cur_reserves[rv["paper_code"]] = rv["s"]

                deficits = {}
                for paper_code, needed in calc["by_paper"].items():
                    st = self._paper_stats(conn, paper_code)
                    if not st:
                        return 400, {"ok": False, "error": f"Бумага {paper_code} не найдена"}
                    available_with_release = st[0]["free"] + cur_reserves.get(paper_code, 0)
                    if needed > available_with_release:
                        deficits[paper_code] = needed - available_with_release
                if deficits:
                    self.last_error = f"Нехватка бумаги при изменении тиража: {deficits}"
                    return 400, {
                        "ok": False,
                        "code": "INSUFFICIENT_PAPER",
                        "deficits": deficits,
                        "error": f"Не хватает бумаги: {deficits}",
                    }
                conn.execute("BEGIN")
                conn.execute(
                    "UPDATE reserves SET state = 'released' WHERE state = 'active' AND item_id IN (SELECT id FROM order_items WHERE order_id = ?)",
                    (order_id,),
                )
                conn.execute("DELETE FROM reserves WHERE item_id IN (SELECT id FROM order_items WHERE order_id = ?)", (order_id,))
                conn.execute("DELETE FROM order_items WHERE order_id = ?", (order_id,))
                new_ver = row["version"] + 1
                for it in calc["items"]:
                    cur = conn.execute(
                        "INSERT INTO order_items(order_id, paper_code, pages, copies, mode, sheets, cost) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (order_id, it["paper_code"], it["pages"], it["copies"], it["mode"], it["sheets"], it["cost"]),
                    )
                    conn.execute(
                        "INSERT INTO reserves(item_id, paper_code, sheets, state) VALUES (?, ?, ?, 'active')",
                        (cur.lastrowid, it["paper_code"], it["sheets"]),
                    )
                conn.execute(
                    "UPDATE orders SET version = ?, total_cost = ? WHERE id = ?",
                    (new_ver, calc["total_cost"], order_id),
                )
                snap = {"client_code": row["client_code"], "due_date": row["due_date"], "items": calc["items"], "total_cost": calc["total_cost"]}
                conn.execute(
                    "INSERT INTO order_revisions(order_id, version, snapshot_json, author, created_at) VALUES (?, ?, ?, ?, ?)",
                    (order_id, new_ver, json.dumps(snap, ensure_ascii=False), author, now_iso()),
                )
                self._log_event(conn, author, order_id, "change_copies", "reserved", "reserved", f"Новый тираж, v{new_ver}")
                resp = {"ok": True, "caseId": order_id, "version": new_ver, "status": "reserved", "total_cost": calc["total_cost"]}
                self._save_command(conn, command_id, "update_order", payload_for_hash, 200, resp)
                conn.commit()
                return 200, resp

            return 400, {"ok": False, "error": f"Нельзя изменить заказ в статусе {row['status']}"}
        finally:
            conn.close()

    def return_order(self, role, author, order_id, data):
        if role not in ("operator", "master"):
            return 403, {"ok": False, "error": "Нет прав на возврат заявки"}
        reason = str(data.get("reason", "")).strip()
        if not reason:
            return 400, {"ok": False, "error": "Укажите причину возврата"}
        expected_version = data.get("expected_version")
        conn = connect(self.db_path)
        try:
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            if not row:
                return 404, {"ok": False, "error": "Заказ не найден"}
            if expected_version is not None and int(expected_version) != row["version"]:
                return 409, {
                    "ok": False,
                    "code": "VERSION_CONFLICT",
                    "error": "Данные устарели",
                    "current_order": self._build_order_dict(conn, row, role),
                }
            if row["status"] not in ("draft", "returned"):
                return 400, {"ok": False, "error": "Вернуть на правку можно только черновик"}
            new_ver = row["version"] + 1
            conn.execute("BEGIN")
            conn.execute(
                "UPDATE orders SET status = 'returned', return_reason = ?, version = ? WHERE id = ?",
                (reason, new_ver, order_id),
            )
            self._log_event(conn, author, order_id, "return_order", row["status"], "returned", reason)
            conn.commit()
            return 200, {"ok": True, "caseId": order_id, "version": new_ver, "status": "returned", "reason": reason}
        finally:
            conn.close()

    def reserve_order(self, role, author, order_id, data):
        if role not in ("operator", "master"):
            return 403, {"ok": False, "error": "Нет прав на резервирование"}
        command_id = data.get("command_id") or str(uuid.uuid4())
        expected_version = data.get("expected_version")
        payload_for_hash = {"order_id": order_id, "expected_version": expected_version}
        conn = connect(self.db_path)
        try:
            cached = self._check_command(conn, command_id, "reserve_order", payload_for_hash)
            if cached:
                return cached
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            if not row:
                return 404, {"ok": False, "error": "Заказ не найден"}
            if expected_version is not None and int(expected_version) != row["version"]:
                return 409, {
                    "ok": False,
                    "code": "VERSION_CONFLICT",
                    "error": "Данные устарели",
                    "current_order": self._build_order_dict(conn, row, role),
                }
            if row["status"] != "draft":
                return 400, {"ok": False, "error": "Резервировать можно только черновик"}

            items = conn.execute("SELECT * FROM order_items WHERE order_id = ?", (order_id,)).fetchall()
            needed_by_paper = {}
            for it in items:
                needed_by_paper[it["paper_code"]] = needed_by_paper.get(it["paper_code"], 0) + it["sheets"]

            deficits = {}
            for pcode, need in needed_by_paper.items():
                st = self._paper_stats(conn, pcode)[0]
                if need > st["free"]:
                    deficits[pcode] = need - st["free"]
            if deficits:
                self.last_error = f"Недостаточно бумаги для резерва: {deficits}"
                return 400, {
                    "ok": False,
                    "code": "INSUFFICIENT_PAPER",
                    "deficits": deficits,
                    "error": f"Не хватает бумаги: {deficits}. Заказ остаётся в черновике",
                }

            conn.execute("BEGIN")
            for it in items:
                conn.execute(
                    "INSERT INTO reserves(item_id, paper_code, sheets, state) VALUES (?, ?, ?, 'active')",
                    (it["id"], it["paper_code"], it["sheets"]),
                )
            new_ver = row["version"] + 1
            conn.execute("UPDATE orders SET status = 'reserved', version = ? WHERE id = ?", (new_ver, order_id))
            self._log_event(conn, author, order_id, "reserve_order", "draft", "reserved", f"Резерв: {needed_by_paper}")
            resp = {"ok": True, "caseId": order_id, "version": new_ver, "status": "reserved"}
            self._save_command(conn, command_id, "reserve_order", payload_for_hash, 200, resp)
            conn.commit()
            return 200, resp
        finally:
            conn.close()

    def cancel_order(self, role, author, order_id, data):
        if role not in ("operator", "master"):
            return 403, {"ok": False, "error": "Нет прав на отмену заказа"}
        expected_version = data.get("expected_version")
        conn = connect(self.db_path)
        try:
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            if not row:
                return 404, {"ok": False, "error": "Заказ не найден"}
            if expected_version is not None and int(expected_version) != row["version"]:
                return 409, {
                    "ok": False,
                    "code": "VERSION_CONFLICT",
                    "error": "Данные устарели",
                    "current_order": self._build_order_dict(conn, row, role),
                }
            if row["status"] not in ("draft", "returned", "reserved"):
                return 400, {"ok": False, "error": "Напечатанный заказ нельзя отменить как черновик"}
            conn.execute("BEGIN")
            conn.execute(
                "UPDATE reserves SET state = 'released' WHERE state = 'active' AND item_id IN (SELECT id FROM order_items WHERE order_id = ?)",
                (order_id,),
            )
            new_ver = row["version"] + 1
            conn.execute("UPDATE orders SET status = 'cancelled', version = ? WHERE id = ?", (new_ver, order_id))
            self._log_event(conn, author, order_id, "cancel_order", row["status"], "cancelled", "Резерв снят")
            conn.commit()
            return 200, {"ok": True, "caseId": order_id, "version": new_ver, "status": "cancelled"}
        finally:
            conn.close()

    def print_order(self, role, author, order_id, data):
        if role not in ("operator", "master"):
            return 403, {"ok": False, "error": "Нет прав на печать заказа"}
        command_id = data.get("command_id") or str(uuid.uuid4())
        expected_version = data.get("expected_version")
        payload_for_hash = {"order_id": order_id, "expected_version": expected_version}
        conn = connect(self.db_path)
        try:
            cached = self._check_command(conn, command_id, "print_order", payload_for_hash)
            if cached:
                return cached
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            if not row:
                return 404, {"ok": False, "error": "Заказ не найден"}
            if expected_version is not None and int(expected_version) != row["version"]:
                return 409, {
                    "ok": False,
                    "code": "VERSION_CONFLICT",
                    "error": "Данные устарели",
                    "current_order": self._build_order_dict(conn, row, role),
                }
            if row["status"] != "reserved":
                return 400, {"ok": False, "error": "Печатать можно только зарезервированный заказ"}

            items = conn.execute("SELECT * FROM order_items WHERE order_id = ?", (order_id,)).fetchall()
            ts = now_iso()
            conn.execute("BEGIN")
            for it in items:
                conn.execute(
                    "UPDATE reserves SET state = 'consumed' WHERE item_id = ? AND state = 'active'",
                    (it["id"],),
                )
                conn.execute(
                    "INSERT INTO consumptions(item_id, paper_code, sheets, moment, reason) VALUES (?, ?, ?, ?, 'print')",
                    (it["id"], it["paper_code"], it["sheets"], ts),
                )
                conn.execute(
                    "UPDATE order_items SET printed_copies = copies WHERE id = ?",
                    (it["id"],),
                )
            new_ver = row["version"] + 1
            conn.execute("UPDATE orders SET status = 'printed', version = ? WHERE id = ?", (new_ver, order_id))
            self._log_event(conn, author, order_id, "print_order", "reserved", "printed", "Резерв переведён в расход")
            resp = {"ok": True, "caseId": order_id, "version": new_ver, "status": "printed"}
            self._save_command(conn, command_id, "print_order", payload_for_hash, 200, resp)
            conn.commit()
            return 200, resp
        finally:
            conn.close()

    def inspect_item(self, role, author, order_id, data):
        if role != "inspector":
            return 403, {"ok": False, "error": "Контроль тиража доступен только Приёмщику тиража"}
        command_id = data.get("command_id") or str(uuid.uuid4())
        expected_version = data.get("expected_version")
        item_id = int(data.get("item_id", 0))
        good_delta = int(data.get("good_delta", 0))
        defect_delta = int(data.get("defect_delta", 0))
        reason = str(data.get("reason", "")).strip()
        request_reprint = bool(data.get("request_reprint", False))
        payload_for_hash = {
            "order_id": order_id,
            "item_id": item_id,
            "good_delta": good_delta,
            "defect_delta": defect_delta,
            "reason": reason,
            "request_reprint": request_reprint,
            "expected_version": expected_version,
        }
        conn = connect(self.db_path)
        try:
            cached = self._check_command(conn, command_id, "inspect_item", payload_for_hash)
            if cached:
                return cached
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            if not row:
                return 404, {"ok": False, "error": "Заказ не найден"}
            if expected_version is not None and int(expected_version) != row["version"]:
                return 409, {
                    "ok": False,
                    "code": "VERSION_CONFLICT",
                    "error": "Данные устарели: версия заказа уже изменена",
                    "current_order": self._build_order_dict(conn, row, role),
                }
            if row["status"] not in ("printed", "checked", "reprint_needed"):
                return 400, {"ok": False, "error": "Заказ не готов к контролю"}
            it = conn.execute("SELECT * FROM order_items WHERE id = ? AND order_id = ?", (item_id, order_id)).fetchone()
            if not it:
                return 404, {"ok": False, "error": "Позиция не найдена"}
            if good_delta < 0 or defect_delta < 0 or (good_delta + defect_delta) <= 0:
                return 400, {"ok": False, "error": "Укажите положительное число проверенных экземпляров"}
            unchecked = it["printed_copies"] - it["good_copies"] - it["defect_copies"]
            if good_delta + defect_delta > unchecked:
                return 400, {"ok": False, "error": f"Нельзя проверить больше непроверенных экземпляров ({unchecked})"}
            if defect_delta > 0 and not reason:
                return 400, {"ok": False, "error": "Для брака обязательно укажите причину"}

            ts = now_iso()
            conn.execute("BEGIN")
            new_good = it["good_copies"] + good_delta
            new_defect = it["defect_copies"] + defect_delta
            conn.execute(
                "UPDATE order_items SET good_copies = ?, defect_copies = ? WHERE id = ?",
                (new_good, new_defect, item_id),
            )
            defect_act_id = None
            reprint_id = None
            if defect_delta > 0:
                decision = "reprint" if request_reprint else "defect_only"
                cur = conn.execute(
                    "INSERT INTO defect_acts(item_id, copies, reason, decision, author, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (item_id, defect_delta, reason, decision, author, ts),
                )
                defect_act_id = cur.lastrowid
                if request_reprint and get_schema_version(self.db_path) == "2":
                    cur2 = conn.execute(
                        "INSERT INTO reprint_requests(order_id, item_id, defect_act_id, copies, mode, status, created_at, author) "
                        "VALUES (?, ?, ?, ?, ?, 'requested', ?, ?)",
                        (order_id, item_id, defect_act_id, defect_delta, it["mode"], ts, author),
                    )
                    reprint_id = cur2.lastrowid

            new_status = "reprint_needed" if request_reprint and defect_delta > 0 else "checked"
            if new_status == "checked" and get_schema_version(self.db_path) == "2":
                open_rep = conn.execute(
                    "SELECT COUNT(*) AS c FROM reprint_requests WHERE order_id = ? AND status = 'requested'",
                    (order_id,),
                ).fetchone()["c"]
                if open_rep > 0:
                    new_status = "reprint_needed"
            new_ver = row["version"] + 1
            conn.execute("UPDATE orders SET status = ?, version = ? WHERE id = ?", (new_status, new_ver, order_id))
            self._log_event(
                conn,
                author,
                order_id,
                "inspect_item",
                row["status"],
                new_status,
                f"Позиция {item_id}: годных +{good_delta}, брак +{defect_delta}",
                base_ref=f"defect_act:{defect_act_id}" if defect_act_id else "",
            )
            resp = {
                "ok": True,
                "caseId": order_id,
                "version": new_ver,
                "status": new_status,
                "defect_act_id": defect_act_id,
                "reprint_request_id": reprint_id,
            }
            self._save_command(conn, command_id, "inspect_item", payload_for_hash, 200, resp)
            conn.commit()
            return 200, resp
        finally:
            conn.close()

    def reprint_order(self, role, author, order_id, data):
        if role != "master":
            return 403, {"ok": False, "error": "Перепечатка доступна только Мастеру смены"}
        if get_schema_version(self.db_path) != "2":
            return 400, {"ok": False, "error": "Операция перепечатки доступна только в V2"}
        command_id = data.get("command_id") or str(uuid.uuid4())
        expected_version = data.get("expected_version")
        item_id = int(data.get("item_id", 0))
        copies = int(data.get("copies", 0))
        reprint_request_id = data.get("reprint_request_id")
        fail_after_first = bool(data.get("fail_after_first_write", False))
        payload_for_hash = {
            "order_id": order_id,
            "item_id": item_id,
            "copies": copies,
            "reprint_request_id": reprint_request_id,
            "expected_version": expected_version,
        }
        conn = connect(self.db_path)
        try:
            cached = self._check_command(conn, command_id, "reprint_order", payload_for_hash)
            if cached:
                return cached
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            if not row:
                return 404, {"ok": False, "error": "Заказ не найден"}
            if expected_version is not None and int(expected_version) != row["version"]:
                return 409, {
                    "ok": False,
                    "code": "VERSION_CONFLICT",
                    "error": "Данные устарели",
                    "current_order": self._build_order_dict(conn, row, role),
                }
            if reprint_request_id:
                req_row = conn.execute(
                    "SELECT * FROM reprint_requests WHERE id = ? AND order_id = ? AND status = 'requested'",
                    (reprint_request_id, order_id),
                ).fetchone()
                if not req_row:
                    return 400, {"ok": False, "error": "Запрос на перепечатку не найден или уже выполнен"}
                item_id = req_row["item_id"]
                copies = req_row["copies"]
            it = conn.execute("SELECT * FROM order_items WHERE id = ? AND order_id = ?", (item_id, order_id)).fetchone()
            if not it:
                return 404, {"ok": False, "error": "Позиция не найдена"}
            if copies <= 0:
                return 400, {"ok": False, "error": "Число экземпляров перепечатки должно быть больше 0"}
            if it["reprinted_copies"] + copies > it["copies"]:
                self.last_error = "Превышен лимит перепечатки по исходному тиражу"
                return 400, {
                    "ok": False,
                    "code": "REPRINT_LIMIT",
                    "error": f"Нельзя перепечатать больше исходного тиража ({it['copies']}). Уже перепечатано: {it['reprinted_copies']}",
                }
            calc = calc_item(it["pages"], copies, it["mode"])
            sheets_needed = calc["sheets"]
            st = self._paper_stats(conn, it["paper_code"])[0]
            if sheets_needed > st["free"]:
                self.last_error = f"Нехватка бумаги {it['paper_code']} для перепечатки"
                return 400, {
                    "ok": False,
                    "code": "INSUFFICIENT_PAPER",
                    "error": f"Не хватает бумаги {it['paper_code']}: нужно {sheets_needed}, свободно {st['free']}",
                }

            ts = now_iso()
            conn.execute("BEGIN")
            conn.execute(
                "INSERT INTO consumptions(item_id, paper_code, sheets, moment, reason) VALUES (?, ?, ?, ?, 'reprint')",
                (it["id"], it["paper_code"], sheets_needed, ts),
            )
            if fail_after_first:
                raise RuntimeError("Искусственный сбой после списания бумаги при перепечатке")
            conn.execute(
                "UPDATE order_items SET reprinted_copies = reprinted_copies + ?, printed_copies = printed_copies + ? WHERE id = ?",
                (copies, copies, it["id"]),
            )
            if reprint_request_id:
                conn.execute("UPDATE reprint_requests SET status = 'done' WHERE id = ?", (reprint_request_id,))
            else:
                conn.execute(
                    "UPDATE reprint_requests SET status = 'done' WHERE item_id = ? AND status = 'requested'",
                    (it["id"],),
                )
            new_ver = row["version"] + 1
            conn.execute("UPDATE orders SET status = 'printed', version = ? WHERE id = ?", (new_ver, order_id))
            self._log_event(
                conn,
                author,
                order_id,
                "reprint_order",
                row["status"],
                "printed",
                f"Перепечатано {copies} экз. по режиму {it['mode']}, списано {sheets_needed} л., доплата 0 руб.",
                base_ref=f"reprint:{reprint_request_id}" if reprint_request_id else "",
            )
            resp = {
                "ok": True,
                "caseId": order_id,
                "version": new_ver,
                "status": "printed",
                "sheets_spent": sheets_needed,
                "mode": it["mode"],
                "client_extra_cost": 0,
            }
            self._save_command(conn, command_id, "reprint_order", payload_for_hash, 200, resp)
            conn.commit()
            return 200, resp
        except RuntimeError as exc:
            conn.rollback()
            self.last_error = str(exc)
            return 500, {"ok": False, "code": "INJECTED_FAILURE", "error": str(exc)}
        finally:
            conn.close()

    def issue_item(self, role, author, order_id, data):
        if role != "inspector":
            return 403, {"ok": False, "error": "Выдача доступна только Приёмщику тиража"}
        expected_version = data.get("expected_version")
        item_id = int(data.get("item_id", 0))
        issue_delta = int(data.get("issue_delta", 0))
        conn = connect(self.db_path)
        try:
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            if not row:
                return 404, {"ok": False, "error": "Заказ не найден"}
            if expected_version is not None and int(expected_version) != row["version"]:
                return 409, {
                    "ok": False,
                    "code": "VERSION_CONFLICT",
                    "error": "Данные устарели",
                    "current_order": self._build_order_dict(conn, row, role),
                }
            it = conn.execute("SELECT * FROM order_items WHERE id = ? AND order_id = ?", (item_id, order_id)).fetchone()
            if not it:
                return 404, {"ok": False, "error": "Позиция не найдена"}
            if issue_delta <= 0:
                return 400, {"ok": False, "error": "Укажите положительное число экземпляров к выдаче"}
            if it["issued_copies"] + issue_delta > it["good_copies"]:
                return 400, {"ok": False, "error": f"Нельзя выдать больше годных экземпляров ({it['good_copies'] - it['issued_copies']})"}
            if it["issued_copies"] + issue_delta > it["copies"]:
                return 400, {"ok": False, "error": f"Нельзя выдать больше оплаченного тиража ({it['copies']})"}

            conn.execute("BEGIN")
            conn.execute(
                "UPDATE order_items SET issued_copies = issued_copies + ? WHERE id = ?",
                (issue_delta, item_id),
            )
            all_items = conn.execute("SELECT copies, issued_copies FROM order_items WHERE order_id = ?", (order_id,)).fetchall()
            all_done = all(x["issued_copies"] >= x["copies"] for x in all_items)
            new_status = "issued" if all_done else row["status"]
            new_ver = row["version"] + 1
            conn.execute("UPDATE orders SET status = ?, version = ? WHERE id = ?", (new_status, new_ver, order_id))
            self._log_event(
                conn,
                author,
                order_id,
                "issue_item",
                row["status"],
                new_status,
                f"Выдано +{issue_delta} экз. по позиции {item_id}",
            )
            conn.commit()
            return 200, {"ok": True, "caseId": order_id, "version": new_ver, "status": new_status}
        finally:
            conn.close()

    def confirm_receipt(self, role, author, order_id, data):
        if role != "client":
            return 403, {"ok": False, "error": "Подтверждать получение может только клиент"}
        if get_schema_version(self.db_path) != "2":
            return 400, {"ok": False, "error": "Доступно в V2"}
        item_id = int(data.get("item_id", 0))
        conn = connect(self.db_path)
        try:
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            if not row:
                return 404, {"ok": False, "error": "Заказ не найден"}
            if row["client_code"] != author and row["author"] != author:
                return 403, {"ok": False, "error": "Нет доступа к чужому заказу"}
            it = conn.execute("SELECT * FROM order_items WHERE id = ? AND order_id = ?", (item_id, order_id)).fetchone()
            if not it or it["issued_copies"] <= 0:
                return 400, {"ok": False, "error": "Позиция ещё не выдана"}
            conn.execute("BEGIN")
            conn.execute("UPDATE order_items SET client_confirmed = 1 WHERE id = ?", (item_id,))
            self._log_event(conn, author, order_id, "confirm_receipt", row["status"], row["status"], f"Клиент подтвердил позицию {item_id}")
            conn.commit()
            return 200, {"ok": True, "caseId": order_id, "item_id": item_id}
        finally:
            conn.close()

    def calc_replenishment_for_drafts(self, role, data):
        if role != "master":
            return 403, {"ok": False, "error": "Расчёт пополнения доступен только Мастеру смены"}
        order_ids = data.get("order_ids") or []
        conn = connect(self.db_path)
        try:
            needed_by_paper = {}
            for oid in order_ids:
                row = conn.execute("SELECT status FROM orders WHERE id = ?", (oid,)).fetchone()
                if not row or row["status"] != "draft":
                    continue
                for it in conn.execute("SELECT paper_code, sheets FROM order_items WHERE order_id = ?", (oid,)).fetchall():
                    needed_by_paper[it["paper_code"]] = needed_by_paper.get(it["paper_code"], 0) + it["sheets"]
            plan = []
            for pcode, needed in sorted(needed_by_paper.items()):
                st = self._paper_stats(conn, pcode)[0]
                calc = calc_replenishment(st["physical"], st["reserved"], needed)
                calc["paper_code"] = pcode
                plan.append(calc)
            return 200, {"ok": True, "plan": plan}
        finally:
            conn.close()

    def create_replenishment(self, role, author, data):
        if role != "master":
            return 403, {"ok": False, "error": "Заявки на пополнение создаёт только Мастер смены"}
        status_code, calc_res = self.calc_replenishment_for_drafts(role, data)
        if status_code != 200:
            return status_code, calc_res
        conn = connect(self.db_path)
        created = []
        try:
            conn.execute("BEGIN")
            ts = now_iso()
            for row in calc_res["plan"]:
                if row["buy"] > 0:
                    cur = conn.execute(
                        "INSERT INTO replenishments(paper_code, requested_sheets, delivered_sheets, status, created_at, author) "
                        "VALUES (?, ?, 0, 'open', ?, ?)",
                        (row["paper_code"], row["buy"], ts, author),
                    )
                    created.append({"id": cur.lastrowid, "paper_code": row["paper_code"], "buy": row["buy"]})
                    self._log_event(conn, author, row["paper_code"], "create_replenishment", "", "open", f"Закупка {row['buy']} л.")
            conn.commit()
            return 201, {"ok": True, "created": created, "plan": calc_res["plan"]}
        finally:
            conn.close()

    def list_replenishments(self):
        conn = connect(self.db_path)
        try:
            if get_schema_version(self.db_path) != "2":
                return 200, {"ok": True, "replenishments": []}
            rows = [dict(r) for r in conn.execute("SELECT * FROM replenishments ORDER BY id DESC").fetchall()]
            return 200, {"ok": True, "replenishments": rows}
        finally:
            conn.close()

    def deliver_replenishment(self, role, author, rep_id):
        if role != "master":
            return 403, {"ok": False, "error": "Приёмку поставки выполняет Мастер смены"}
        conn = connect(self.db_path)
        try:
            row = conn.execute("SELECT * FROM replenishments WHERE id = ?", (rep_id,)).fetchone()
            if not row:
                return 404, {"ok": False, "error": "Заявка на пополнение не найдена"}
            if row["status"] == "delivered":
                return 400, {"ok": False, "error": "Поставка уже проведена"}
            conn.execute("BEGIN")
            conn.execute(
                "UPDATE replenishments SET status = 'delivered', delivered_sheets = requested_sheets WHERE id = ?",
                (rep_id,),
            )
            self._log_event(
                conn,
                author,
                row["paper_code"],
                "deliver_replenishment",
                "open",
                "delivered",
                f"Поставлено {row['requested_sheets']} л.",
            )
            conn.commit()
            return 200, {"ok": True, "id": rep_id, "delivered_sheets": row["requested_sheets"]}
        finally:
            conn.close()

    def summary(self, params):
        conn = connect(self.db_path)
        try:
            paper_filter = params.get("paper_code", "").strip()
            papers = self._paper_stats(conn, paper_filter or None)
            rows = []
            for p in papers:
                paid_row = conn.execute(
                    "SELECT COALESCE(SUM(oi.cost), 0) AS paid FROM order_items oi "
                    "JOIN orders o ON o.id = oi.order_id "
                    "WHERE oi.paper_code = ? AND o.status IN ('printed','checked','reprint_needed','issued')",
                    (p["code"],),
                ).fetchone()
                primary_rows = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT o.id AS order_id, o.client_code, o.status, oi.pages, oi.copies, oi.mode, oi.sheets, oi.cost "
                        "FROM order_items oi JOIN orders o ON o.id = oi.order_id "
                        "WHERE oi.paper_code = ? ORDER BY o.id, oi.id",
                        (p["code"],),
                    ).fetchall()
                ]
                rows.append(
                    {
                        "paper_code": p["code"],
                        "format": p["format"],
                        "gsm": p["gsm"],
                        "reserved_sheets": p["reserved"],
                        "print_sheets": p["consumed_print"],
                        "reprint_sheets": p["consumed_reprint"],
                        "remaining_sheets": p["free"],
                        "paid_sum_rub": paid_row["paid"],
                        "primary_rows": primary_rows,
                    }
                )
            return 200, {"ok": True, "rows": rows}
        finally:
            conn.close()

    def save_snapshot(self, role, author, data):
        if role not in ("inspector", "master"):
            return 403, {"ok": False, "error": "Сохранять снимок сводки могут Приёмщик или Мастер"}
        code = str(data.get("code", "")).strip()
        if not code:
            return 400, {"ok": False, "error": "Укажите код снимка"}
        flt = data.get("filter") or {}
        _, sum_res = self.summary(flt)
        conn = connect(self.db_path)
        try:
            ex = conn.execute("SELECT version FROM report_snapshots WHERE code = ?", (code,)).fetchone()
            ver = (ex["version"] + 1) if ex else 1
            conn.execute("BEGIN")
            if ex:
                conn.execute(
                    "UPDATE report_snapshots SET version = ?, filter_json = ?, rows_json = ?, author = ?, created_at = ? WHERE code = ?",
                    (ver, json.dumps(flt, ensure_ascii=False), json.dumps(sum_res["rows"], ensure_ascii=False), author, now_iso(), code),
                )
            else:
                conn.execute(
                    "INSERT INTO report_snapshots(code, version, filter_json, rows_json, author, created_at) VALUES (?, 1, ?, ?, ?, ?)",
                    (code, json.dumps(flt, ensure_ascii=False), json.dumps(sum_res["rows"], ensure_ascii=False), author, now_iso()),
                )
            self._log_event(conn, author, code, "save_snapshot", "", f"v{ver}", json.dumps(flt, ensure_ascii=False))
            conn.commit()
            return 200, {"ok": True, "code": code, "version": ver, "rows": sum_res["rows"]}
        finally:
            conn.close()

    def get_snapshot(self, code):
        conn = connect(self.db_path)
        try:
            row = conn.execute("SELECT * FROM report_snapshots WHERE code = ?", (code,)).fetchone()
            if not row:
                return 404, {"ok": False, "error": f"Снимок {code} не найден"}
            return 200, {
                "ok": True,
                "code": row["code"],
                "version": row["version"],
                "filter": json.loads(row["filter_json"]),
                "rows": json.loads(row["rows_json"]),
                "author": row["author"],
                "created_at": row["created_at"],
            }
        finally:
            conn.close()

    def export_snapshot_csv(self, role, code):
        if role != "master":
            return 403, {"ok": False, "error": "Выгрузка отчёта доступна только Мастеру смены"}
        st, snap = self.get_snapshot(code)
        if st != 200:
            return st, snap
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";", lineterminator="\n")
        writer.writerow(
            [
                "Код бумаги",
                "Формат",
                "Плотность (г/м2)",
                "В резерве (л.)",
                "Расход печать (л.)",
                "Расход брак (л.)",
                "Остаток свободный (л.)",
                "Оплаченная сумма (руб.)",
            ]
        )
        for r in snap["rows"]:
            writer.writerow(
                [
                    r["paper_code"],
                    r["format"],
                    r["gsm"],
                    r["reserved_sheets"],
                    r["print_sheets"],
                    r["reprint_sheets"],
                    r["remaining_sheets"],
                    r["paid_sum_rub"],
                ]
            )
        return 200, {"ok": True, "code": code, "version": snap["version"], "csv": buf.getvalue()}

    def list_events(self, params):
        conn = connect(self.db_path)
        try:
            where = ["1=1"]
            args = []
            if params.get("object_id"):
                where.append("object_id = ?")
                args.append(params["object_id"])
            if params.get("search"):
                s = f"%{params['search']}%"
                where.append("(object_id LIKE ? OR action LIKE ? OR profile LIKE ? OR details LIKE ?)")
                args.extend([s, s, s, s])
            sort_col = "moment" if params.get("sort_by") == "moment" else "event_no"
            sort_dir = "DESC" if str(params.get("sort_dir", "asc")).lower() == "desc" else "ASC"
            page = max(1, int(params.get("page", 1)))
            page_size = max(1, min(100, int(params.get("page_size", 20))))
            offset = (page - 1) * page_size
            where_sql = " AND ".join(where)
            total = conn.execute(f"SELECT COUNT(*) AS cnt FROM events WHERE {where_sql}", args).fetchone()["cnt"]
            rows = [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM events WHERE {where_sql} ORDER BY {sort_col} {sort_dir}, event_no {sort_dir} LIMIT ? OFFSET ?",
                    args + [page_size, offset],
                ).fetchall()
            ]
            return 200, {"ok": True, "total": total, "page": page, "page_size": page_size, "events": rows}
        finally:
            conn.close()
