import math
from shared.models import PRICE_PER_SHEET


def calc_item(pages, copies, mode="single"):
    if not isinstance(pages, int) or isinstance(pages, bool) or pages <= 0:
        return {"ok": False, "code": "BAD_PAGES", "error": "Отказ: неверное число страниц"}
    if not isinstance(copies, int) or isinstance(copies, bool) or copies <= 0:
        return {"ok": False, "code": "BAD_COPIES", "error": "Отказ: неверный тираж"}
    if mode == "single":
        sheets_per_copy = pages
        rule_version = "V1"
    elif mode == "duplex":
        sheets_per_copy = math.ceil(pages / 2)
        rule_version = "V2"
    else:
        return {"ok": False, "code": "BAD_MODE", "error": "Отказ: неверный режим печати"}
    sheets = sheets_per_copy * copies
    cost = sheets * PRICE_PER_SHEET
    return {
        "ok": True,
        "pages": pages,
        "copies": copies,
        "mode": mode,
        "rule_version": rule_version,
        "sheets_per_copy": sheets_per_copy,
        "sheets": sheets,
        "cost": cost,
    }


def calc_order(items):
    total_sheets = 0
    total_cost = 0
    by_paper = {}
    results = []
    for item in items:
        res = calc_item(item["pages"], item["copies"], item.get("mode", "single"))
        if not res["ok"]:
            return res
        paper = item["paper_code"]
        by_paper[paper] = by_paper.get(paper, 0) + res["sheets"]
        total_sheets += res["sheets"]
        total_cost += res["cost"]
        results.append(
            {
                "paper_code": paper,
                "pages": item["pages"],
                "copies": item["copies"],
                "mode": res["mode"],
                "sheets": res["sheets"],
                "cost": res["cost"],
                "rule_version": res["rule_version"],
            }
        )
    return {
        "ok": True,
        "items": results,
        "by_paper": by_paper,
        "total_sheets": total_sheets,
        "total_cost": total_cost,
    }


def calc_replenishment(stock, reserved, needed):
    available = stock - reserved
    deficit = needed - available
    if deficit < 0:
        deficit = 0
    return {
        "stock": stock,
        "reserved": reserved,
        "available": available,
        "needed": needed,
        "buy": deficit,
    }
