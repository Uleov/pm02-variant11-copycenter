import math

PRICE_PER_SHEET = 4
DISCOUNT_THRESHOLD = 100
DISCOUNT_PERCENT = 10


def calc_item_after(pages, copies, mode="duplex"):
    if pages <= 0:
        return {"ok": False, "error": "Отказ: неверное число страниц"}
    if copies <= 0:
        return {"ok": False, "error": "Отказ: неверный тираж"}
    sheets_per_copy = pages if mode == "single" else math.ceil(pages / 2)
    sheets = sheets_per_copy * copies
    cost = sheets * PRICE_PER_SHEET
    if sheets >= DISCOUNT_THRESHOLD:
        cost = (cost * (100 - DISCOUNT_PERCENT)) // 100
    return {"ok": True, "sheets": sheets, "cost": cost}
