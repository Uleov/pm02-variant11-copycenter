import argparse
import os
import sys
import tkinter as tk
from tkinter import filedialog, ttk
import uuid

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from shared.http_client import ApiClient
from shared.models import MODES, ROLES, STATUSES


class ClientBApp:
    def __init__(self, root, api_url="http://127.0.0.1:8765", role="master", author="master1"):
        self.root = root
        self.root.title("Проект B: Производственный стол")
        self.root.geometry("1120x740")
        self.api = ApiClient(api_url, role=role, author=author)
        self.selected_order_id = None
        self.current_order = None
        self.page = 1
        self.page_size = 20

        self.root.bind("<Escape>", lambda e: self.status_var.set("Готово"))
        self._build_ui()
        self.refresh_diagnostics()
        self.refresh_queue()

    def _build_ui(self):
        top = ttk.Frame(self.root, padding=6)
        top.pack(fill="x")
        ttk.Label(top, text="Профиль B:").pack(side="left")
        self.role_var = tk.StringVar(value=self.api.role)
        cmb = ttk.Combobox(top, textvariable=self.role_var, values=["operator", "master"], width=12, state="readonly")
        cmb.pack(side="left", padx=4)
        cmb.bind("<<ComboboxSelected>>", lambda e: self.switch_role())

        self.diag_var = tk.StringVar(value="Диагностика API: проверка...")
        ttk.Label(top, textvariable=self.diag_var).pack(side="left", padx=12)
        ttk.Button(top, text="Проверить API", command=self.refresh_diagnostics).pack(side="right")

        self.status_var = tk.StringVar(value="Готово")
        ttk.Label(self.root, textvariable=self.status_var, padding=(8, 2)).pack(anchor="w")

        self.nb = ttk.Notebook(self.root)
        self.nb.pack(fill="both", expand=True, padx=6, pady=4)

        self.tab_b1 = ttk.Frame(self.nb, padding=8)
        self.tab_b2 = ttk.Frame(self.nb, padding=8)
        self.tab_b3 = ttk.Frame(self.nb, padding=8)
        self.tab_b4 = ttk.Frame(self.nb, padding=8)
        self.nb.add(self.tab_b1, text="B1. Очередь печати")
        self.nb.add(self.tab_b2, text="B2. Разбор заявки")
        self.nb.add(self.tab_b3, text="B3. Проверка и проведение")
        self.nb.add(self.tab_b4, text="B4. История операции")

        self._build_b1()
        self._build_b2()
        self._build_b3()
        self._build_b4()

    def switch_role(self):
        r = self.role_var.get()
        self.api.role = r
        self.api.author = "master1" if r == "master" else "op1"
        self.status_var.set(f"Активный профиль: {ROLES.get(r, r)}")
        self.refresh_queue()

    def refresh_diagnostics(self):
        st, res = self.api.get("/health")
        if st == 200:
            self.diag_var.set(
                f"API: {res['status']} | Схема: V{res['schema_version']} | Команда: {res['last_command_id'][:8] or '-'} | Ошибка: {res['last_error'] or 'нет'}"
            )
        else:
            self.diag_var.set(f"API недоступен: {res.get('error', st)}")

    def _build_b1(self):
        flt = ttk.Frame(self.tab_b1)
        flt.pack(fill="x", pady=4)
        ttk.Label(flt, text="Клиент:").pack(side="left")
        self.b1_client_var = tk.StringVar()
        ttk.Entry(flt, textvariable=self.b1_client_var, width=10).pack(side="left", padx=4)

        ttk.Label(flt, text="Срок:").pack(side="left")
        self.b1_due_var = tk.StringVar()
        ttk.Entry(flt, textvariable=self.b1_due_var, width=12).pack(side="left", padx=4)

        ttk.Label(flt, text="Статус:").pack(side="left")
        self.b1_status_var = tk.StringVar(value="")
        ttk.Combobox(
            flt,
            textvariable=self.b1_status_var,
            values=["", "draft", "returned", "reserved", "printed", "checked", "reprint_needed", "issued", "cancelled"],
            width=14,
            state="readonly",
        ).pack(side="left", padx=4)

        ttk.Label(flt, text="Сортировка:").pack(side="left")
        self.b1_sort_var = tk.StringVar(value="due_date")
        ttk.Combobox(flt, textvariable=self.b1_sort_var, values=["due_date", "total_cost", "id"], width=10, state="readonly").pack(side="left", padx=4)

        ttk.Button(flt, text="Отбор", command=self.refresh_queue).pack(side="left", padx=4)
        ttk.Button(flt, text="Сбросить", command=self.reset_b1_filters).pack(side="left", padx=4)
        self.b1_count_var = tk.StringVar(value="Совпадений: 0")
        ttk.Label(flt, textvariable=self.b1_count_var).pack(side="right")

        cols = ("id", "client", "due", "status", "version", "rule", "cost")
        self.tree_queue = ttk.Treeview(self.tab_b1, columns=cols, show="headings", height=14)
        for k, h in [
            ("id", "Заказ"),
            ("client", "Клиент"),
            ("due", "Срок"),
            ("status", "Статус"),
            ("version", "Версия"),
            ("rule", "Правило"),
            ("cost", "Смета (руб.)"),
        ]:
            self.tree_queue.heading(k, text=h)
            self.tree_queue.column(k, width=130)
        self.tree_queue.pack(fill="both", expand=True, pady=4)

        bar = ttk.Frame(self.tab_b1)
        bar.pack(fill="x")
        ttk.Button(bar, text="Открыть в B2", command=self.open_selected_in_b2).pack(side="left")
        ttk.Button(bar, text="Пред. стр.", command=self.prev_page).pack(side="right", padx=4)
        ttk.Button(bar, text="След. стр.", command=self.next_page).pack(side="right", padx=4)

    def _build_b2(self):
        top = ttk.Frame(self.tab_b2)
        top.pack(fill="x", pady=4)
        ttk.Label(top, text="Номер дела:").pack(side="left")
        self.b2_id_var = tk.StringVar()
        ttk.Entry(top, textvariable=self.b2_id_var, width=14).pack(side="left", padx=4)
        ttk.Button(top, text="Загрузить", command=self.load_b2_by_id).pack(side="left", padx=4)
        ttk.Button(top, text="Передать в B3", command=self.goto_b3).pack(side="left", padx=6)
        ttk.Button(top, text="Назад в B1", command=self.back_to_b1).pack(side="right")

        self.b2_info_var = tk.StringVar(value="Выберите заказ в B1 или введите номер дела")
        ttk.Label(self.tab_b2, textvariable=self.b2_info_var).pack(anchor="w", pady=4)

        cols = ("item_id", "paper", "pages", "copies", "mode", "sheets", "cost", "free")
        self.tree_b2 = ttk.Treeview(self.tab_b2, columns=cols, show="headings", height=10)
        for k, h in [
            ("item_id", "Позиция"),
            ("paper", "Бумага"),
            ("pages", "Стр."),
            ("copies", "Тираж"),
            ("mode", "Режим"),
            ("sheets", "Листов"),
            ("cost", "Сумма (руб.)"),
            ("free", "Свободно бумаги (л.)"),
        ]:
            self.tree_b2.heading(k, text=h)
            self.tree_b2.column(k, width=120)
        self.tree_b2.pack(fill="both", expand=True, pady=4)

        ret = ttk.Frame(self.tab_b2)
        ret.pack(fill="x", pady=6)
        ttk.Label(ret, text="Причина возврата клиенту:").pack(side="left")
        self.return_reason_var = tk.StringVar()
        ttk.Entry(ret, textvariable=self.return_reason_var, width=40).pack(side="left", padx=6)
        ttk.Button(ret, text="Вернуть на исправление", command=self.return_current_order).pack(side="left")

    def _build_b3(self):
        ops = ttk.LabelFrame(self.tab_b3, text="Операции по выбранному заказу", padding=6)
        ops.pack(fill="x", pady=4)
        self.b3_order_var = tk.StringVar(value="Заказ не выбран")
        ttk.Label(ops, textvariable=self.b3_order_var).pack(anchor="w", pady=2)

        row1 = ttk.Frame(ops)
        row1.pack(fill="x", pady=4)
        ttk.Button(row1, text="Подтвердить и зарезервировать", command=self.reserve_current).pack(side="left", padx=4)
        ttk.Button(row1, text="Печать (списать резерв)", command=self.print_current).pack(side="left", padx=4)
        ttk.Button(row1, text="Отменить заказ", command=self.cancel_current).pack(side="left", padx=4)
        ttk.Button(row1, text="Перепечатать брак (Мастер)", command=self.reprint_current).pack(side="left", padx=4)

        row2 = ttk.Frame(ops)
        row2.pack(fill="x", pady=4)
        ttk.Label(row2, text="Изменить тираж первой позиции (до печати):").pack(side="left")
        self.new_copies_var = tk.StringVar(value="1")
        ttk.Entry(row2, textvariable=self.new_copies_var, width=8).pack(side="left", padx=4)
        ttk.Button(row2, text="Применить тираж", command=self.change_copies_current).pack(side="left", padx=4)

        master_box = ttk.LabelFrame(self.tab_b3, text="Инструменты Мастера смены (CSV, Пополнение, Отчёт)", padding=6)
        master_box.pack(fill="x", pady=6)
        r3 = ttk.Frame(master_box)
        r3.pack(fill="x", pady=4)
        ttk.Button(r3, text="Импорт запасов из CSV", command=self.import_csv_dialog).pack(side="left", padx=4)
        ttk.Button(r3, text="Заявка на пополнение по черновикам", command=self.replenish_drafts).pack(side="left", padx=4)

        r4 = ttk.Frame(master_box)
        r4.pack(fill="x", pady=4)
        ttk.Label(r4, text="Код снимка C для выгрузки:").pack(side="left")
        self.snap_code_var = tk.StringVar(value="SNAP-1")
        ttk.Entry(r4, textvariable=self.snap_code_var, width=14).pack(side="left", padx=4)
        ttk.Button(r4, text="Выгрузить report.csv", command=self.export_snapshot_csv).pack(side="left", padx=4)

        self.b3_log = tk.Text(self.tab_b3, height=12)
        self.b3_log.pack(fill="both", expand=True, pady=4)

    def _build_b4(self):
        bar = ttk.Frame(self.tab_b4)
        bar.pack(fill="x", pady=4)
        ttk.Label(bar, text="Поиск по журналу:").pack(side="left")
        self.b4_search_var = tk.StringVar()
        ttk.Entry(bar, textvariable=self.b4_search_var, width=20).pack(side="left", padx=4)
        ttk.Button(bar, text="Показать историю", command=self.refresh_events).pack(side="left", padx=4)

        cols = ("no", "moment", "profile", "obj", "action", "old", "new", "details")
        self.tree_events = ttk.Treeview(self.tab_b4, columns=cols, show="headings", height=15)
        for k, h in [
            ("no", "№"),
            ("moment", "Момент"),
            ("profile", "Профиль"),
            ("obj", "Объект"),
            ("action", "Действие"),
            ("old", "Было"),
            ("new", "Стало"),
            ("details", "Основание"),
        ]:
            self.tree_events.heading(k, text=h)
            self.tree_events.column(k, width=120)
        self.tree_events.pack(fill="both", expand=True, pady=4)

    def _log_b3(self, text):
        self.b3_log.insert(tk.END, text + "\n")
        self.b3_log.see(tk.END)

    def reset_b1_filters(self):
        self.b1_client_var.set("")
        self.b1_due_var.set("")
        self.b1_status_var.set("")
        self.b1_sort_var.set("due_date")
        self.page = 1
        self.refresh_queue()

    def prev_page(self):
        if self.page > 1:
            self.page -= 1
            self.refresh_queue()

    def next_page(self):
        self.page += 1
        self.refresh_queue()

    def refresh_queue(self):
        st, res = self.api.get(
            "/orders",
            params={
                "client_code": self.b1_client_var.get().strip(),
                "due_date": self.b1_due_var.get().strip(),
                "status": self.b1_status_var.get().strip(),
                "sort_by": self.b1_sort_var.get(),
                "page": self.page,
                "page_size": self.page_size,
            },
        )
        self.tree_queue.delete(*self.tree_queue.get_children())
        if st != 200:
            self.status_var.set(res.get("error", "Ошибка загрузки очереди"))
            return
        orders = res.get("orders", [])
        total = res.get("total", 0)
        self.b1_count_var.set(f"Совпадений: {total} (стр. {self.page})")
        for o in orders:
            self.tree_queue.insert(
                "",
                "end",
                iid=o["id"],
                values=(
                    o["id"],
                    o["client_code"],
                    o["due_date"],
                    STATUSES.get(o["status"], o["status"]),
                    o["version"],
                    o["rule_version"],
                    o["total_cost"],
                ),
            )
        if self.selected_order_id and self.tree_queue.exists(self.selected_order_id):
            self.tree_queue.selection_set(self.selected_order_id)
        if total == 0:
            self.status_var.set("Ничего не найдено: измените условия отбора")
        self.refresh_diagnostics()

    def open_selected_in_b2(self):
        sel = self.tree_queue.selection()
        if not sel:
            return
        self.selected_order_id = sel[0]
        self.b2_id_var.set(self.selected_order_id)
        self.load_b2_by_id()
        self.nb.select(self.tab_b2)

    def back_to_b1(self):
        self.nb.select(self.tab_b1)
        self.refresh_queue()

    def load_b2_by_id(self):
        oid = self.b2_id_var.get().strip()
        if not oid:
            return
        st, res = self.api.get(f"/orders/{oid}")
        if st != 200:
            self.status_var.set(res.get("error", "Заказ не найден"))
            return
        self.current_order = res["order"]
        self.selected_order_id = oid
        _, p_res = self.api.get("/papers")
        paper_free = {p["code"]: p["free"] for p in p_res.get("papers", [])}

        self.b2_info_var.set(
            f"Заказ {oid} | Клиент: {self.current_order['client_code']} | Статус: {STATUSES.get(self.current_order['status'])} | Версия: {self.current_order['version']} | Смета: {self.current_order['total_cost']} руб."
        )
        self.b3_order_var.set(self.b2_info_var.get())
        self.tree_b2.delete(*self.tree_b2.get_children())
        for it in self.current_order["items"]:
            self.tree_b2.insert(
                "",
                "end",
                values=(
                    it["id"],
                    it["paper_code"],
                    it["pages"],
                    it["copies"],
                    MODES.get(it["mode"], it["mode"]),
                    it["sheets"],
                    it["cost"],
                    paper_free.get(it["paper_code"], 0),
                ),
            )
        self.refresh_events(object_id=oid)

    def goto_b3(self):
        if self.current_order:
            self.nb.select(self.tab_b3)

    def return_current_order(self):
        if not self.current_order:
            return
        reason = self.return_reason_var.get().strip()
        st, res = self.api.post(
            f"/orders/{self.current_order['id']}/return",
            {"reason": reason, "expected_version": self.current_order["version"]},
        )
        self.status_var.set("Заявка возвращена клиенту" if st == 200 else res.get("error", "Ошибка"))
        if st == 200:
            self.load_b2_by_id()
            self.refresh_queue()

    def reserve_current(self):
        if not self.current_order:
            return
        st, res = self.api.post(
            f"/orders/{self.current_order['id']}/reserve",
            {"command_id": str(uuid.uuid4()), "expected_version": self.current_order["version"]},
        )
        self._log_b3(f"Резерв {self.current_order['id']}: {res}")
        self.status_var.set("Зарезервировано" if st == 200 else res.get("error", "Ошибка"))
        self.load_b2_by_id()
        self.refresh_queue()

    def print_current(self):
        if not self.current_order:
            return
        st, res = self.api.post(
            f"/orders/{self.current_order['id']}/print",
            {"command_id": str(uuid.uuid4()), "expected_version": self.current_order["version"]},
        )
        self._log_b3(f"Печать {self.current_order['id']}: {res}")
        self.status_var.set("Напечатано" if st == 200 else res.get("error", "Ошибка"))
        self.load_b2_by_id()
        self.refresh_queue()

    def cancel_current(self):
        if not self.current_order:
            return
        st, res = self.api.post(
            f"/orders/{self.current_order['id']}/cancel",
            {"expected_version": self.current_order["version"]},
        )
        self._log_b3(f"Отмена {self.current_order['id']}: {res}")
        self.status_var.set("Отменено" if st == 200 else res.get("error", "Ошибка"))
        self.load_b2_by_id()
        self.refresh_queue()

    def change_copies_current(self):
        if not self.current_order or not self.current_order["items"]:
            return
        try:
            new_c = int(self.new_copies_var.get().strip())
        except Exception:
            self.status_var.set("Введите целое число для тиража")
            return
        items = [
            {
                "paper_code": it["paper_code"],
                "pages": it["pages"],
                "copies": new_c if idx == 0 else it["copies"],
                "mode": it["mode"],
            }
            for idx, it in enumerate(self.current_order["items"])
        ]
        st, res = self.api.put(
            f"/orders/{self.current_order['id']}",
            {"expected_version": self.current_order["version"], "items": items},
        )
        self._log_b3(f"Изменение тиража: {res}")
        self.status_var.set("Тираж обновлён" if st == 200 else res.get("error", "Ошибка"))
        self.load_b2_by_id()
        self.refresh_queue()

    def reprint_current(self):
        if not self.current_order:
            return
        reqs = [r for r in self.current_order.get("reprint_requests", []) if r["status"] == "requested"]
        if not reqs:
            self.status_var.set("Нет открытых запросов на перепечатку")
            return
        req = reqs[0]
        st, res = self.api.post(
            f"/orders/{self.current_order['id']}/reprint",
            {
                "command_id": str(uuid.uuid4()),
                "expected_version": self.current_order["version"],
                "reprint_request_id": req["id"],
            },
        )
        self._log_b3(f"Перепечатка {self.current_order['id']}: {res}")
        self.status_var.set("Перепечатка выполнена" if st == 200 else res.get("error", "Ошибка"))
        self.load_b2_by_id()
        self.refresh_queue()

    def import_csv_dialog(self):
        path = filedialog.askopenfilename(title="Выберите CSV файл запасов", filetypes=[("CSV", "*.csv")])
        if not path:
            return
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()
        st, res = self.api.post("/papers/import", {"filename": os.path.basename(path), "content": content})
        self._log_b3(f"Импорт {os.path.basename(path)}: {res}")
        self.status_var.set(res.get("message") or res.get("error", "Готово"))
        self.refresh_diagnostics()

    def replenish_drafts(self):
        st, q = self.api.get("/orders", params={"status": "draft", "page_size": 100})
        if st != 200:
            return
        ids = [o["id"] for o in q.get("orders", [])]
        st2, res = self.api.post("/replenishments", {"order_ids": ids})
        self._log_b3(f"Пополнение по черновикам {ids}: {res}")
        self.status_var.set("Расчёт пополнения выполнен" if st2 in (200, 201) else res.get("error", "Ошибка"))

    def export_snapshot_csv(self):
        code = self.snap_code_var.get().strip()
        st, res = self.api.get(f"/snapshots/{code}/csv")
        if st != 200:
            self._log_b3(f"Ошибка выгрузки {code}: {res}")
            self.status_var.set(res.get("error", "Ошибка"))
            return
        out_path = os.path.join(ROOT_DIR, "report.csv")
        with open(out_path, "w", encoding="utf-8", newline="") as f:
            f.write(res["csv"])
        self._log_b3(f"Снимок {code} v{res['version']} выгружен в {out_path}")
        self.status_var.set(f"Выгружено в report.csv (v{res['version']})")

    def refresh_events(self, object_id=""):
        st, res = self.api.get(
            "/events",
            params={
                "object_id": object_id,
                "search": self.b4_search_var.get().strip(),
                "page": 1,
                "page_size": 50,
            },
        )
        self.tree_events.delete(*self.tree_events.get_children())
        if st != 200:
            return
        for e in res.get("events", []):
            self.tree_events.insert(
                "",
                "end",
                values=(e["event_no"], e["moment"], e["profile"], e["object_id"], e["action"], e["old_state"], e["new_state"], e["details"]),
            )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8765")
    parser.add_argument("--role", choices=["operator", "master"], default="master")
    args = parser.parse_args()
    root = tk.Tk()
    ClientBApp(root, api_url=args.api, role=args.role, author="master1" if args.role == "master" else "op1")
    print(f"Клиент B запущен (роль={args.role}, API={args.api})")
    root.mainloop()


if __name__ == "__main__":
    main()
