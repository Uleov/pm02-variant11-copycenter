import math

PRICE_PER_SHEET = 4


def calc_item_before(pages, copies, mode="duplex"):
    if pages <= 0:
        return {"ok": False, "error": "Отказ: неверное число страниц"}
    if copies <= 0:
        return {"ok": False, "error": "Отказ: неверный тираж"}
    sheets_per_copy = pages if mode == "single" else math.ceil(pages / 2)
    sheets = sheets_per_copy * copies
    return {"ok": True, "sheets": sheets, "cost": sheets * PRICE_PER_SHEET}
