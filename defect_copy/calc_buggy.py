import math

PRICE_PER_SHEET = 4


def calc_item_buggy(pages, copies, mode="duplex"):
    if not isinstance(pages, int) or pages <= 0:
        return {"ok": False, "error": "Отказ: неверное число страниц"}
    if not isinstance(copies, int) or copies <= 0:
        return {"ok": False, "error": "Отказ: неверный тираж"}
    if mode == "single":
        sheets = pages * copies
    elif mode == "duplex":
        sheets = math.ceil((pages * copies) / 2)
    else:
        return {"ok": False, "error": "Отказ: неверный режим печати"}
    return {"ok": True, "sheets": sheets, "cost": sheets * PRICE_PER_SHEET}
