import argparse
import json
import os
import sys
import tkinter as tk
from tkinter import messagebox, ttk
import uuid

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from shared.calc import calc_item, calc_order
from shared.http_client import ApiClient
from shared.models import MODES, STATUSES


class ClientAApp:
    def __init__(self, root, api_url="http://127.0.0.1:8765", client_code="C4", draft_file=None):
        self.root = root
        self.root.title(f"Проект A: Заказы на тираж ({client_code})")
        self.root.geometry("1040x700")
        self.client_code = client_code
        self.api = ApiClient(api_url, role="client", author=client_code)
        self.draft_file = draft_file or os.path.join(os.path.dirname(os.path.abspath(__file__)), "local_drafts.json")
        self.papers = []
        self.draft_items = []
        self.editing_order = None
        self.active_command_id = None
        self.current_page = 1
        self.page_size = 20
        self.dirty = False

        self.root.bind("<Escape>", lambda e: self.clear_status())
        self._build_ui()
        self.refresh_papers()
        self.refresh_orders()
        self.refresh_local_drafts()

    def _build_ui(self):
        top = ttk.Frame(self.root, padding=6)
        top.pack(fill="x")
        ttk.Label(top, text="Клиент:").pack(side="left")
        self.client_var = tk.StringVar(value=self.client_code)
        ent_cl = ttk.Entry(top, textvariable=self.client_var, width=10)
        ent_cl.pack(side="left", padx=4)
        ttk.Button(top, text="Сменить профиль", command=self.change_client).pack(side="left", padx=4)
        self.status_var = tk.StringVar(value="Готово")
        ttk.Label(top, textvariable=self.status_var).pack(side="right", padx=8)

        self.nb = ttk.Notebook(self.root)
        self.nb.pack(fill="both", expand=True, padx=6, pady=4)

        self.tab_a1 = ttk.Frame(self.nb, padding=8)
        self.tab_a2 = ttk.Frame(self.nb, padding=8)
        self.tab_a3 = ttk.Frame(self.nb, padding=8)
        self.tab_a4 = ttk.Frame(self.nb, padding=8)
        self.nb.add(self.tab_a1, text="A1. Материалы")
        self.nb.add(self.tab_a2, text="A2. Смета")
        self.nb.add(self.tab_a3, text="A3. Согласование")
        self.nb.add(self.tab_a4, text="A4. Получение заказа")

        self._build_a1()
        self._build_a2()
        self._build_a3()
        self._build_a4()

    def clear_status(self):
        self.status_var.set("Готово")

    def change_client(self):
        self.client_code = self.client_var.get().strip() or "C4"
        self.api.author = self.client_code
        self.root.title(f"Проект A: Заказы на тираж ({self.client_code})")
        self.refresh_orders()

    def _build_a1(self):
        bar = ttk.Frame(self.tab_a1)
        bar.pack(fill="x", pady=4)
        ttk.Button(bar, text="Обновить материалы", command=self.refresh_papers).pack(side="left")
        ttk.Button(bar, text="Выбрать для сметы", command=self.pick_paper_to_a2).pack(side="left", padx=6)

        cols = ("code", "format", "gsm", "free", "reserved")
        self.tree_papers = ttk.Treeview(self.tab_a1, columns=cols, show="headings", height=12)
        headers = [
            ("code", "Код"),
            ("format", "Формат"),
            ("gsm", "Плотность (г/м2)"),
            ("free", "Доступно (л.)"),
            ("reserved", "В резерве (л.)"),
        ]
        for k, h in headers:
            self.tree_papers.heading(k, text=h)
            self.tree_papers.column(k, width=140)
        self.tree_papers.pack(fill="both", expand=True, pady=4)

    def _build_a2(self):
        form = ttk.LabelFrame(self.tab_a2, text="Параметры позиции", padding=6)
        form.pack(fill="x")

        ttk.Label(form, text="Бумага:").grid(row=0, column=0, sticky="w", padx=4)
        self.paper_var = tk.StringVar(value="P1")
        self.cmb_paper = ttk.Combobox(form, textvariable=self.paper_var, width=10)
        self.cmb_paper.grid(row=0, column=1, padx=4)

        ttk.Label(form, text="Страниц (шт.):").grid(row=0, column=2, sticky="w", padx=4)
        self.pages_var = tk.StringVar(value="5")
        self.ent_pages = ttk.Entry(form, textvariable=self.pages_var, width=8)
        self.ent_pages.grid(row=0, column=3, padx=4)

        ttk.Label(form, text="Тираж (экз.):").grid(row=0, column=4, sticky="w", padx=4)
        self.copies_var = tk.StringVar(value="3")
        self.ent_copies = ttk.Entry(form, textvariable=self.copies_var, width=8)
        self.ent_copies.grid(row=0, column=5, padx=4)

        ttk.Label(form, text="Режим:").grid(row=0, column=6, sticky="w", padx=4)
        self.mode_var = tk.StringVar(value="duplex")
        self.cmb_mode = ttk.Combobox(form, textvariable=self.mode_var, values=["single", "duplex"], width=10, state="readonly")
        self.cmb_mode.grid(row=0, column=7, padx=4)

        ttk.Label(form, text="Срок (ГГГГ-ММ-ДД ЧЧ:ММ):").grid(row=1, column=0, columnspan=2, sticky="w", padx=4, pady=4)
        self.due_var = tk.StringVar(value="2026-04-08 13:00")
        self.ent_due = ttk.Entry(form, textvariable=self.due_var, width=20)
        self.ent_due.grid(row=1, column=2, columnspan=2, sticky="w", padx=4, pady=4)

        ttk.Button(form, text="Добавить позицию", command=self.add_draft_item).grid(row=1, column=4, columnspan=2, padx=4)
        ttk.Button(form, text="Переключить режим выбранной", command=self.toggle_selected_mode).grid(row=1, column=6, columnspan=2, padx=4)

        self.a2_error_var = tk.StringVar(value="")
        ttk.Label(self.tab_a2, textvariable=self.a2_error_var).pack(anchor="w", pady=2)

        cols = ("paper", "pages", "copies", "mode", "sheets_v1", "cost_v1", "sheets_v2", "cost_v2")
        self.tree_draft = ttk.Treeview(self.tab_a2, columns=cols, show="headings", height=8)
        for k, h in [
            ("paper", "Бумага"),
            ("pages", "Стр."),
            ("copies", "Тираж"),
            ("mode", "Режим"),
            ("sheets_v1", "V1 листов"),
            ("cost_v1", "V1 сумма (руб.)"),
            ("sheets_v2", "V2 листов"),
            ("cost_v2", "V2 сумма (руб.)"),
        ]:
            self.tree_draft.heading(k, text=h)
            self.tree_draft.column(k, width=110)
        self.tree_draft.pack(fill="both", expand=True, pady=4)

        self.estimate_var = tk.StringVar(value="Итого по выбранным режимам: 0 л., 0 руб.")
        ttk.Label(self.tab_a2, textvariable=self.estimate_var).pack(anchor="w", pady=2)

        btns = ttk.Frame(self.tab_a2)
        btns.pack(fill="x", pady=4)
        ttk.Button(btns, text="Удалить позицию", command=self.remove_draft_item).pack(side="left")
        ttk.Button(btns, text="Очистить смету", command=self.clear_draft_items).pack(side="left", padx=4)
        ttk.Button(btns, text="Сохранить черновик локально", command=self.save_local_draft).pack(side="left", padx=4)
        ttk.Button(btns, text="Отправить в работу (B)", command=self.submit_order).pack(side="right")

        loc_frame = ttk.LabelFrame(self.tab_a2, text="Локальные черновики (офлайн очередь)", padding=4)
        loc_frame.pack(fill="x", pady=4)
        self.list_local = tk.Listbox(loc_frame, height=4)
        self.list_local.pack(side="left", fill="x", expand=True)
        ttk.Button(loc_frame, text="Отправить локальные", command=self.send_local_drafts).pack(side="right", padx=6)

    def _build_a3(self):
        flt = ttk.Frame(self.tab_a3)
        flt.pack(fill="x", pady=4)
        ttk.Label(flt, text="Поиск:").pack(side="left")
        self.a3_search_var = tk.StringVar()
        ttk.Entry(flt, textvariable=self.a3_search_var, width=16).pack(side="left", padx=4)
        ttk.Label(flt, text="Сортировка:").pack(side="left", padx=4)
        self.a3_sort_var = tk.StringVar(value="due_date")
        ttk.Combobox(flt, textvariable=self.a3_sort_var, values=["due_date", "total_cost", "id"], width=12, state="readonly").pack(side="left")
        ttk.Button(flt, text="Применить", command=self.refresh_orders).pack(side="left", padx=4)
        ttk.Button(flt, text="Сбросить", command=self.reset_a3_filters).pack(side="left", padx=4)
        self.a3_count_var = tk.StringVar(value="Совпадений: 0")
        ttk.Label(flt, textvariable=self.a3_count_var).pack(side="right")

        cols = ("id", "due", "status", "version", "cost", "reason")
        self.tree_orders = ttk.Treeview(self.tab_a3, columns=cols, show="headings", height=10)
        for k, h in [
            ("id", "Номер дела"),
            ("due", "Срок"),
            ("status", "Статус"),
            ("version", "Версия"),
            ("cost", "Смета (руб.)"),
            ("reason", "Замечание B"),
        ]:
            self.tree_orders.heading(k, text=h)
            self.tree_orders.column(k, width=150)
        self.tree_orders.pack(fill="both", expand=True, pady=4)
        self.tree_orders.bind("<<TreeviewSelect>>", lambda e: self.show_order_revisions())

        act = ttk.Frame(self.tab_a3)
        act.pack(fill="x", pady=4)
        ttk.Button(act, text="Загрузить в A2 на правку", command=self.load_selected_for_edit).pack(side="left")
        ttk.Button(act, text="Обновить", command=self.refresh_orders).pack(side="left", padx=4)

        self.txt_rev = tk.Text(self.tab_a3, height=6)
        self.txt_rev.pack(fill="x", pady=4)

    def _build_a4(self):
        bar = ttk.Frame(self.tab_a4)
        bar.pack(fill="x", pady=4)
        ttk.Button(bar, text="Обновить готовность", command=self.refresh_orders).pack(side="left")
        ttk.Button(bar, text="Подтвердить получение позиции", command=self.confirm_selected_receipt).pack(side="left", padx=6)

        cols = ("order_id", "item_id", "paper", "copies", "issued", "confirmed")
        self.tree_receipt = ttk.Treeview(self.tab_a4, columns=cols, show="headings", height=12)
        for k, h in [
            ("order_id", "Заказ"),
            ("item_id", "Позиция"),
            ("paper", "Бумага"),
            ("copies", "Заказано (экз.)"),
            ("issued", "Выдано (экз.)"),
            ("confirmed", "Подтверждено"),
        ]:
            self.tree_receipt.heading(k, text=h)
            self.tree_receipt.column(k, width=140)
        self.tree_receipt.pack(fill="both", expand=True, pady=4)

    def refresh_papers(self):
        st, res = self.api.get("/papers")
        self.tree_papers.delete(*self.tree_papers.get_children())
        if st != 200:
            self.status_var.set(res.get("error", "Ошибка загрузки материалов"))
            return
        self.papers = res.get("papers", [])
        codes = []
        for p in self.papers:
            codes.append(p["code"])
            self.tree_papers.insert("", "end", values=(p["code"], p["format"], p["gsm"], p["free"], p["reserved"]))
        self.cmb_paper["values"] = codes
        if codes and not self.paper_var.get():
            self.paper_var.set(codes[0])
        self.status_var.set(f"Материалы загружены: {len(codes)}")

    def pick_paper_to_a2(self):
        sel = self.tree_papers.selection()
        if not sel:
            return
        vals = self.tree_papers.item(sel[0], "values")
        self.paper_var.set(vals[0])
        self.nb.select(self.tab_a2)

    def add_draft_item(self):
        self.a2_error_var.set("")
        paper = self.paper_var.get().strip()
        try:
            pages = int(self.pages_var.get().strip())
        except Exception:
            self.a2_error_var.set("Ошибка в поле Страниц: введите целое число")
            return
        try:
            copies = int(self.copies_var.get().strip())
        except Exception:
            self.a2_error_var.set("Ошибка в поле Тираж: введите целое число")
            return
        mode = self.mode_var.get().strip()
        chk = calc_item(pages, copies, mode)
        if not chk["ok"]:
            self.a2_error_var.set(chk["error"])
            return
        self.draft_items.append({"paper_code": paper, "pages": pages, "copies": copies, "mode": mode})
        self.active_command_id = None
        self.dirty = True
        self._redraw_draft_table()

    def toggle_selected_mode(self):
        sel = self.tree_draft.selection()
        if not sel:
            return
        idx = self.tree_draft.index(sel[0])
        cur = self.draft_items[idx]["mode"]
        self.draft_items[idx]["mode"] = "single" if cur == "duplex" else "duplex"
        self.active_command_id = None
        self._redraw_draft_table()

    def remove_draft_item(self):
        sel = self.tree_draft.selection()
        if not sel:
            return
        idx = self.tree_draft.index(sel[0])
        self.draft_items.pop(idx)
        self.active_command_id = None
        self._redraw_draft_table()

    def clear_draft_items(self):
        self.draft_items = []
        self.editing_order = None
        self.active_command_id = None
        self.dirty = False
        self._redraw_draft_table()

    def _redraw_draft_table(self):
        self.tree_draft.delete(*self.tree_draft.get_children())
        for it in self.draft_items:
            v1 = calc_item(it["pages"], it["copies"], "single")
            v2 = calc_item(it["pages"], it["copies"], "duplex")
            self.tree_draft.insert(
                "",
                "end",
                values=(
                    it["paper_code"],
                    it["pages"],
                    it["copies"],
                    MODES.get(it["mode"], it["mode"]),
                    v1["sheets"],
                    v1["cost"],
                    v2["sheets"],
                    v2["cost"],
                ),
            )
        if self.draft_items:
            res = calc_order(self.draft_items)
            if res["ok"]:
                self.estimate_var.set(f"Итого по выбранным режимам: {res['total_sheets']} л., {res['total_cost']} руб.")
        else:
            self.estimate_var.set("Итого по выбранным режимам: 0 л., 0 руб.")

    def _load_local_drafts_list(self):
        if not os.path.exists(self.draft_file):
            return []
        try:
            with open(self.draft_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []

    def _save_local_drafts_list(self, drafts):
        with open(self.draft_file, "w", encoding="utf-8") as f:
            json.dump(drafts, f, ensure_ascii=False, indent=2)

    def refresh_local_drafts(self):
        self.list_local.delete(0, tk.END)
        for d in self._load_local_drafts_list():
            self.list_local.insert(
                tk.END,
                f"{d['command_id'][:8]} | {d['client_code']} | {d['due_date']} | позиций: {len(d['items'])} | {d.get('delivery_status', 'ожидает')}",
            )

    def save_local_draft(self):
        if not self.draft_items:
            self.a2_error_var.set("Добавьте хотя бы одну позицию перед сохранением")
            return
        drafts = self._load_local_drafts_list()
        drafts.append(
            {
                "command_id": str(uuid.uuid4()),
                "client_code": self.client_code,
                "due_date": self.due_var.get().strip(),
                "items": list(self.draft_items),
                "delivery_status": "ожидает отправки",
            }
        )
        self._save_local_drafts_list(drafts)
        self.refresh_local_drafts()
        self.status_var.set("Черновик сохранён локально")

    def send_local_drafts(self):
        drafts = self._load_local_drafts_list()
        sent = 0
        for d in drafts:
            if d.get("delivery_status", "").startswith("доставлен"):
                continue
            st, res = self.api.post(
                "/orders",
                {
                    "command_id": d["command_id"],
                    "client_code": d["client_code"],
                    "due_date": d["due_date"],
                    "items": d["items"],
                },
            )
            if st in (200, 201):
                d["delivery_status"] = f"доставлен ({res['caseId']})"
                sent += 1
            else:
                d["delivery_status"] = f"ошибка: {res.get('error', st)}"
        self._save_local_drafts_list(drafts)
        self.refresh_local_drafts()
        self.refresh_orders()
        self.status_var.set(f"Отправлено локальных черновиков: {sent}")
        return sent

    def submit_order(self):
        self.a2_error_var.set("")
        if not self.draft_items:
            self.a2_error_var.set("Смета пуста: добавьте позиции")
            return None
        if not self.active_command_id:
            self.active_command_id = str(uuid.uuid4())
        payload = {
            "command_id": self.active_command_id,
            "client_code": self.client_code,
            "due_date": self.due_var.get().strip(),
            "items": list(self.draft_items),
        }
        if self.editing_order:
            payload["expected_version"] = self.editing_order["version"]
            st, res = self.api.put(f"/orders/{self.editing_order['id']}", payload)
        else:
            st, res = self.api.post("/orders", payload)

        if st in (200, 201):
            self.status_var.set(f"Отправлено: {res['caseId']} v{res['version']}")
            self.clear_draft_items()
            self.refresh_orders()
            return res
        self.a2_error_var.set(res.get("error", f"Ошибка отправки ({st})"))
        self.status_var.set(self.a2_error_var.get())
        return res

    def reset_a3_filters(self):
        self.a3_search_var.set("")
        self.a3_sort_var.set("due_date")
        self.refresh_orders()

    def refresh_orders(self):
        st, res = self.api.get(
            "/orders",
            params={
                "client_code": self.client_code,
                "search": self.a3_search_var.get().strip(),
                "sort_by": self.a3_sort_var.get(),
                "page": self.current_page,
                "page_size": self.page_size,
            },
        )
        self.tree_orders.delete(*self.tree_orders.get_children())
        self.tree_receipt.delete(*self.tree_receipt.get_children())
        if st != 200:
            self.status_var.set(res.get("error", "Нет связи с сервисом"))
            return
        orders = res.get("orders", [])
        self.a3_count_var.set(f"Совпадений: {res.get('total', 0)}")
        for o in orders:
            self.tree_orders.insert(
                "",
                "end",
                iid=o["id"],
                values=(
                    o["id"],
                    o["due_date"],
                    STATUSES.get(o["status"], o["status"]),
                    o["version"],
                    o["total_cost"],
                    o["return_reason"],
                ),
            )
            for it in o.get("items", []):
                self.tree_receipt.insert(
                    "",
                    "end",
                    values=(
                        o["id"],
                        it["id"],
                        it["paper_code"],
                        it["copies"],
                        it["issued_copies"],
                        "Да" if it.get("client_confirmed") else "Нет",
                    ),
                )

    def show_order_revisions(self):
        sel = self.tree_orders.selection()
        self.txt_rev.delete("1.0", tk.END)
        if not sel:
            return
        oid = sel[0]
        st, res = self.api.get(f"/orders/{oid}")
        if st != 200:
            return
        order = res["order"]
        lines = [f"Заказ {order['id']} | Статус: {STATUSES.get(order['status'], order['status'])} | Версия: {order['version']}"]
        if order["return_reason"]:
            lines.append(f"Причина возврата: {order['return_reason']}")
        lines.append("Редакции:")
        for rev in order.get("revisions", []):
            lines.append(f"  v{rev['version']} ({rev['created_at']}, {rev['author']}): {rev['snapshot_json']}")
        self.txt_rev.insert("1.0", "\n".join(lines))

    def load_selected_for_edit(self):
        sel = self.tree_orders.selection()
        if not sel:
            return
        oid = sel[0]
        st, res = self.api.get(f"/orders/{oid}")
        if st != 200:
            self.status_var.set(res.get("error", "Ошибка загрузки"))
            return
        order = res["order"]
        if order["status"] not in ("draft", "returned"):
            self.status_var.set("Редактировать можно только черновик или возвращённый заказ")
            return
        self.editing_order = order
        self.due_var.set(order["due_date"])
        self.draft_items = [
            {
                "paper_code": it["paper_code"],
                "pages": it["pages"],
                "copies": it["copies"],
                "mode": it["mode"],
            }
            for it in order["items"]
        ]
        self.active_command_id = None
        self._redraw_draft_table()
        self.nb.select(self.tab_a2)
        self.status_var.set(f"Открыт заказ {oid} v{order['version']} на исправление")

    def confirm_selected_receipt(self):
        sel = self.tree_receipt.selection()
        if not sel:
            return
        vals = self.tree_receipt.item(sel[0], "values")
        oid, item_id = vals[0], int(vals[1])
        st, res = self.api.post(f"/orders/{oid}/confirm-receipt", {"item_id": item_id})
        if st == 200:
            self.status_var.set(f"Получение позиции {item_id} подтверждено")
            self.refresh_orders()
        else:
            self.status_var.set(res.get("error", "Ошибка подтверждения"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8765")
    parser.add_argument("--client", default="C4")
    args = parser.parse_args()
    root = tk.Tk()
    ClientAApp(root, api_url=args.api, client_code=args.client)
    print(f"Клиент A запущен (клиент={args.client}, API={args.api})")
    root.mainloop()


if __name__ == "__main__":
    main()
