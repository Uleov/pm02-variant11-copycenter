import argparse
import os
import sys
import tkinter as tk
from tkinter import ttk
import uuid

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from shared.http_client import ApiClient
from shared.models import MODES, STATUSES


class ClientCApp:
    def __init__(self, root, api_url="http://127.0.0.1:8765", author="insp1"):
        self.root = root
        self.root.title("Проект C: Контроль тиража")
        self.root.geometry("1100x720")
        self.api = ApiClient(api_url, role="inspector", author=author)
        self.current_order = None
        self.selected_item = None
        self.page = 1
        self.page_size = 20

        self.root.bind("<Escape>", lambda e: self.status_var.set("Готово"))
        self._build_ui()
        self.refresh_batches()
        self.refresh_summary()

    def _build_ui(self):
        top = ttk.Frame(self.root, padding=6)
        top.pack(fill="x")
        ttk.Label(top, text=f"Профиль: Приёмщик тиража ({self.api.author})").pack(side="left")
        self.status_var = tk.StringVar(value="Готово")
        ttk.Label(top, textvariable=self.status_var).pack(side="right", padx=8)

        self.nb = ttk.Notebook(self.root)
        self.nb.pack(fill="both", expand=True, padx=6, pady=4)

        self.tab_c1 = ttk.Frame(self.nb, padding=8)
        self.tab_c2 = ttk.Frame(self.nb, padding=8)
        self.tab_c3 = ttk.Frame(self.nb, padding=8)
        self.tab_c4 = ttk.Frame(self.nb, padding=8)
        self.nb.add(self.tab_c1, text="C1. Партии в работе")
        self.nb.add(self.tab_c2, text="C2. Контроль экземпляров")
        self.nb.add(self.tab_c3, text="C3. Брак и повтор")
        self.nb.add(self.tab_c4, text="C4. Выдача и сводка")

        self._build_c1()
        self._build_c2()
        self._build_c3()
        self._build_c4()

    def _build_c1(self):
        flt = ttk.Frame(self.tab_c1)
        flt.pack(fill="x", pady=4)
        ttk.Label(flt, text="Срок:").pack(side="left")
        self.c1_due_var = tk.StringVar()
        ttk.Entry(flt, textvariable=self.c1_due_var, width=14).pack(side="left", padx=4)
        ttk.Label(flt, text="Поиск:").pack(side="left")
        self.c1_search_var = tk.StringVar()
        ttk.Entry(flt, textvariable=self.c1_search_var, width=14).pack(side="left", padx=4)
        ttk.Label(flt, text="Сортировка:").pack(side="left")
        self.c1_sort_var = tk.StringVar(value="due_date")
        ttk.Combobox(flt, textvariable=self.c1_sort_var, values=["due_date", "id"], width=10, state="readonly").pack(side="left", padx=4)
        ttk.Button(flt, text="Отобрать", command=self.refresh_batches).pack(side="left", padx=4)
        ttk.Button(flt, text="Сбросить", command=self.reset_c1).pack(side="left", padx=4)

        cols = ("id", "client", "due", "status", "version", "cost")
        self.tree_c1 = ttk.Treeview(self.tab_c1, columns=cols, show="headings", height=14)
        for k, h in [
            ("id", "Заказ"),
            ("client", "Клиент"),
            ("due", "Срок"),
            ("status", "Статус"),
            ("version", "Версия"),
            ("cost", "Смета (руб.)"),
        ]:
            self.tree_c1.heading(k, text=h)
            self.tree_c1.column(k, width=150)
        self.tree_c1.pack(fill="both", expand=True, pady=4)

        bar = ttk.Frame(self.tab_c1)
        bar.pack(fill="x")
        ttk.Button(bar, text="Открыть на контроль (C2)", command=self.open_selected_batch).pack(side="left")

    def _build_c2(self):
        self.c2_header_var = tk.StringVar(value="Выберите заказ в C1")
        ttk.Label(self.tab_c2, textvariable=self.c2_header_var).pack(anchor="w", pady=4)

        cols = ("item_id", "paper", "mode", "copies", "printed", "good", "defect", "unchecked", "issued")
        self.tree_c2 = ttk.Treeview(self.tab_c2, columns=cols, show="headings", height=7)
        for k, h in [
            ("item_id", "Позиция"),
            ("paper", "Бумага"),
            ("mode", "Режим печати"),
            ("copies", "Тираж"),
            ("printed", "Напечатано"),
            ("good", "Годных"),
            ("defect", "Брак"),
            ("unchecked", "Непроверено"),
            ("issued", "Выдано"),
        ]:
            self.tree_c2.heading(k, text=h)
            self.tree_c2.column(k, width=105)
        self.tree_c2.pack(fill="x", pady=4)
        self.tree_c2.bind("<<TreeviewSelect>>", lambda e: self._select_c2_item())

        self.breakdown_var = tk.StringVar(value="Разложение: годные 0 | брак 0 | непроверено 0")
        ttk.Label(self.tab_c2, textvariable=self.breakdown_var).pack(anchor="w", pady=2)

        frm = ttk.Frame(self.tab_c2)
        frm.pack(fill="x", pady=6)
        ttk.Label(frm, text="Годных (+экз.):").pack(side="left")
        self.good_var = tk.StringVar(value="1")
        ttk.Entry(frm, textvariable=self.good_var, width=8).pack(side="left", padx=4)
        ttk.Label(frm, text="Брак (+экз.):").pack(side="left")
        self.defect_var = tk.StringVar(value="0")
        ttk.Entry(frm, textvariable=self.defect_var, width=8).pack(side="left", padx=4)
        ttk.Button(frm, text="Зафиксировать годные", command=self.submit_good_only).pack(side="left", padx=6)
        ttk.Button(frm, text="Перейти в C3 (Брак и повтор)", command=lambda: self.nb.select(self.tab_c3)).pack(side="left", padx=4)
        ttk.Button(frm, text="Обновить заказ", command=self.reload_current_order).pack(side="right")

        self.c2_error_var = tk.StringVar(value="")
        ttk.Label(self.tab_c2, textvariable=self.c2_error_var).pack(anchor="w", pady=2)

        self.txt_history = tk.Text(self.tab_c2, height=8)
        self.txt_history.pack(fill="both", expand=True, pady=4)

    def _build_c3(self):
        self.c3_info_var = tk.StringVar(value="Выберите позицию в C2 для оформления брака")
        ttk.Label(self.tab_c3, textvariable=self.c3_info_var).pack(anchor="w", pady=4)

        frm = ttk.Frame(self.tab_c3)
        frm.pack(fill="x", pady=6)
        ttk.Label(frm, text="Число бракованных (экз.):").grid(row=0, column=0, sticky="w", padx=4)
        self.c3_def_var = tk.StringVar(value="1")
        ttk.Entry(frm, textvariable=self.c3_def_var, width=8).grid(row=0, column=1, padx=4)

        ttk.Label(frm, text="Причина брака:").grid(row=0, column=2, sticky="w", padx=4)
        self.c3_reason_var = tk.StringVar(value="Смазывание текста")
        ttk.Entry(frm, textvariable=self.c3_reason_var, width=35).grid(row=0, column=3, padx=4)

        ttk.Button(frm, text="Запросить перепечатку", command=self.request_reprint).grid(row=0, column=4, padx=6)

        self.c3_msg_var = tk.StringVar(value="")
        ttk.Label(self.tab_c3, textvariable=self.c3_msg_var).pack(anchor="w", pady=4)

        self.txt_defects = tk.Text(self.tab_c3, height=12)
        self.txt_defects.pack(fill="both", expand=True, pady=4)

    def _build_c4(self):
        issue_box = ttk.LabelFrame(self.tab_c4, text="Выдача годных экземпляров клиенту", padding=6)
        issue_box.pack(fill="x", pady=4)
        ttk.Label(issue_box, text="Выдать экземпляров (шт.):").pack(side="left")
        self.issue_var = tk.StringVar(value="1")
        ttk.Entry(issue_box, textvariable=self.issue_var, width=8).pack(side="left", padx=4)
        ttk.Button(issue_box, text="Выдать часть / закрыть тираж", command=self.issue_selected).pack(side="left", padx=6)
        self.c4_issue_msg = tk.StringVar(value="")
        ttk.Label(issue_box, textvariable=self.c4_issue_msg).pack(side="left", padx=8)

        sum_box = ttk.LabelFrame(self.tab_c4, text="Сводка по видам бумаги (Ф-09) и снимки", padding=6)
        sum_box.pack(fill="both", expand=True, pady=4)

        bar = ttk.Frame(sum_box)
        bar.pack(fill="x", pady=4)
        ttk.Label(bar, text="Фильтр бумага:").pack(side="left")
        self.sum_paper_var = tk.StringVar()
        ttk.Entry(bar, textvariable=self.sum_paper_var, width=10).pack(side="left", padx=4)
        ttk.Button(bar, text="Показать сводку", command=self.refresh_summary).pack(side="left", padx=4)

        ttk.Label(bar, text="Код снимка:").pack(side="left", padx=(16, 4))
        self.snap_code_var = tk.StringVar(value="SNAP-1")
        ttk.Entry(bar, textvariable=self.snap_code_var, width=12).pack(side="left", padx=4)
        ttk.Button(bar, text="Сохранить снимок", command=self.save_snapshot).pack(side="left", padx=4)

        cols = ("paper", "fmt", "gsm", "res", "prt", "rep", "rem", "paid")
        self.tree_sum = ttk.Treeview(sum_box, columns=cols, show="headings", height=7)
        for k, h in [
            ("paper", "Бумага"),
            ("fmt", "Формат"),
            ("gsm", "Плотн."),
            ("res", "Резерв (л.)"),
            ("prt", "Печать (л.)"),
            ("rep", "Брак (л.)"),
            ("rem", "Остаток (л.)"),
            ("paid", "Оплачено (руб.)"),
        ]:
            self.tree_sum.heading(k, text=h)
            self.tree_sum.column(k, width=110)
        self.tree_sum.pack(fill="both", expand=True, pady=4)
        self.tree_sum.bind("<<TreeviewSelect>>", lambda e: self.show_primary_rows())

        self.txt_primary = tk.Text(sum_box, height=5)
        self.txt_primary.pack(fill="x", pady=2)
        self.summary_rows = []

    def reset_c1(self):
        self.c1_due_var.set("")
        self.c1_search_var.set("")
        self.c1_sort_var.set("due_date")
        self.refresh_batches()

    def refresh_batches(self):
        st, res = self.api.get(
            "/orders",
            params={
                "due_date": self.c1_due_var.get().strip(),
                "search": self.c1_search_var.get().strip(),
                "sort_by": self.c1_sort_var.get(),
                "page": self.page,
                "page_size": self.page_size,
            },
        )
        self.tree_c1.delete(*self.tree_c1.get_children())
        if st != 200:
            self.status_var.set(res.get("error", "Ошибка загрузки"))
            return
        for o in res.get("orders", []):
            if o["status"] in ("printed", "checked", "reprint_needed", "issued"):
                self.tree_c1.insert(
                    "",
                    "end",
                    iid=o["id"],
                    values=(o["id"], o["client_code"], o["due_date"], STATUSES.get(o["status"], o["status"]), o["version"], o["total_cost"]),
                )

    def open_selected_batch(self):
        sel = self.tree_c1.selection()
        if not sel:
            return
        self.load_order(sel[0])
        self.nb.select(self.tab_c2)

    def load_order(self, oid):
        st, res = self.api.get(f"/orders/{oid}")
        if st != 200:
            self.status_var.set(res.get("error", "Ошибка"))
            return
        self.current_order = res["order"]
        self.c2_header_var.set(
            f"Заказ {oid} | Клиент: {self.current_order['client_code']} | Статус: {STATUSES.get(self.current_order['status'])} | Версия: {self.current_order['version']} | Смета: {self.current_order['total_cost']} руб."
        )
        self.tree_c2.delete(*self.tree_c2.get_children())
        for it in self.current_order["items"]:
            unchecked = it["printed_copies"] - it["good_copies"] - it["defect_copies"]
            self.tree_c2.insert(
                "",
                "end",
                iid=str(it["id"]),
                values=(
                    it["id"],
                    it["paper_code"],
                    MODES.get(it["mode"], it["mode"]),
                    it["copies"],
                    it["printed_copies"],
                    it["good_copies"],
                    it["defect_copies"],
                    unchecked,
                    it["issued_copies"],
                ),
            )
        if self.current_order["items"]:
            first_id = str(self.current_order["items"][0]["id"])
            self.tree_c2.selection_set(first_id)
            self._select_c2_item()

        self.txt_history.delete("1.0", tk.END)
        lines = ["История повторов и актов брака:"]
        for d in self.current_order.get("defect_acts", []):
            lines.append(f"  Акт #{d['id']}: позиция {d['item_id']}, брак {d['copies']} экз., причина: {d['reason']} ({d['decision']})")
        for r in self.current_order.get("reprint_requests", []):
            lines.append(f"  Повтор #{r['id']}: позиция {r['item_id']}, {r['copies']} экз., режим {r['mode']}, статус {r['status']}")
        self.txt_history.insert("1.0", "\n".join(lines))

        self.txt_defects.delete("1.0", tk.END)
        self.txt_defects.insert("1.0", "\n".join(lines))

    def reload_current_order(self):
        if self.current_order:
            self.load_order(self.current_order["id"])

    def _select_c2_item(self):
        sel = self.tree_c2.selection()
        if not sel or not self.current_order:
            return
        iid = int(sel[0])
        for it in self.current_order["items"]:
            if it["id"] == iid:
                self.selected_item = it
                unchecked = it["printed_copies"] - it["good_copies"] - it["defect_copies"]
                self.breakdown_var.set(
                    f"Позиция {iid} ({it['paper_code']}, {MODES.get(it['mode'])}): годные {it['good_copies']} | брак {it['defect_copies']} | непроверено {unchecked} | выдано {it['issued_copies']}/{it['copies']}"
                )
                self.c3_info_var.set(self.breakdown_var.get())
                break

    def submit_good_only(self):
        self.c2_error_var.set("")
        if not self.current_order or not self.selected_item:
            return
        try:
            g = int(self.good_var.get().strip())
            d = int(self.defect_var.get().strip())
        except Exception:
            self.c2_error_var.set("Введите целые числа")
            return
        st, res = self.api.post(
            f"/orders/{self.current_order['id']}/inspect",
            {
                "command_id": str(uuid.uuid4()),
                "expected_version": self.current_order["version"],
                "item_id": self.selected_item["id"],
                "good_delta": g,
                "defect_delta": d,
                "reason": self.c3_reason_var.get().strip() if d > 0 else "",
                "request_reprint": False,
            },
        )
        if st == 200:
            self.status_var.set(f"Контроль записан (v{res['version']})")
            self.load_order(self.current_order["id"])
            self.refresh_batches()
        else:
            self.c2_error_var.set(res.get("error", "Ошибка"))
            self.status_var.set(self.c2_error_var.get())

    def request_reprint(self):
        self.c3_msg_var.set("")
        if not self.current_order or not self.selected_item:
            return
        try:
            d = int(self.c3_def_var.get().strip())
        except Exception:
            self.c3_msg_var.set("Введите целое число брака")
            return
        reason = self.c3_reason_var.get().strip()
        st, res = self.api.post(
            f"/orders/{self.current_order['id']}/inspect",
            {
                "command_id": str(uuid.uuid4()),
                "expected_version": self.current_order["version"],
                "item_id": self.selected_item["id"],
                "good_delta": 0,
                "defect_delta": d,
                "reason": reason,
                "request_reprint": True,
            },
        )
        if st == 200:
            self.c3_msg_var.set(f"Запрос на перепечатку отправлен в B (v{res['version']})")
            self.load_order(self.current_order["id"])
            self.refresh_batches()
        else:
            self.c3_msg_var.set(res.get("error", "Ошибка отправки на повтор"))
            self.status_var.set(self.c3_msg_var.get())

    def issue_selected(self):
        self.c4_issue_msg.set("")
        if not self.current_order or not self.selected_item:
            self.c4_issue_msg.set("Сначала выберите позицию в C2")
            return
        try:
            cnt = int(self.issue_var.get().strip())
        except Exception:
            self.c4_issue_msg.set("Введите целое число")
            return
        st, res = self.api.post(
            f"/orders/{self.current_order['id']}/issue",
            {
                "expected_version": self.current_order["version"],
                "item_id": self.selected_item["id"],
                "issue_delta": cnt,
            },
        )
        if st == 200:
            self.c4_issue_msg.set(f"Выдано +{cnt} экз., статус: {STATUSES.get(res['status'], res['status'])}")
            self.load_order(self.current_order["id"])
            self.refresh_batches()
            self.refresh_summary()
        else:
            self.c4_issue_msg.set(res.get("error", "Ошибка выдачи"))

    def refresh_summary(self):
        st, res = self.api.get("/summary", params={"paper_code": self.sum_paper_var.get().strip()})
        self.tree_sum.delete(*self.tree_sum.get_children())
        if st != 200:
            return
        self.summary_rows = res.get("rows", [])
        for r in self.summary_rows:
            self.tree_sum.insert(
                "",
                "end",
                iid=r["paper_code"],
                values=(
                    r["paper_code"],
                    r["format"],
                    r["gsm"],
                    r["reserved_sheets"],
                    r["print_sheets"],
                    r["reprint_sheets"],
                    r["remaining_sheets"],
                    r["paid_sum_rub"],
                ),
            )

    def show_primary_rows(self):
        sel = self.tree_sum.selection()
        self.txt_primary.delete("1.0", tk.END)
        if not sel:
            return
        pcode = sel[0]
        for r in self.summary_rows:
            if r["paper_code"] == pcode:
                lines = [f"Первичные строки по бумаге {pcode}:"]
                for pr in r.get("primary_rows", []):
                    lines.append(
                        f"  {pr['order_id']} | клиент {pr['client_code']} | {pr['status']} | {pr['pages']} стр. x {pr['copies']} экз. ({pr['mode']}) = {pr['sheets']} л., {pr['cost']} руб."
                    )
                self.txt_primary.insert("1.0", "\n".join(lines))
                break

    def save_snapshot(self):
        code = self.snap_code_var.get().strip()
        flt = {}
        if self.sum_paper_var.get().strip():
            flt["paper_code"] = self.sum_paper_var.get().strip()
        st, res = self.api.post("/snapshots", {"code": code, "filter": flt})
        if st == 200:
            self.status_var.set(f"Снимок {code} v{res['version']} сохранён")
        else:
            self.status_var.set(res.get("error", "Ошибка сохранения снимка"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8765")
    args = parser.parse_args()
    root = tk.Tk()
    ClientCApp(root, api_url=args.api)
    print(f"Клиент C запущен (API={args.api})")
    root.mainloop()


if __name__ == "__main__":
    main()
