import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from defect_copy.calc_buggy import calc_item_buggy
from shared.calc import calc_item


def main():
    ok_res = calc_item(5, 3, "duplex")
    bug_res = calc_item_buggy(5, 3, "duplex")
    print(f"Вход: страниц=5, тираж=3, режим=duplex")
    print(f"Исправный расчёт (по экземплярам): листов={ok_res['sheets']}, сумма={ok_res['cost']} руб.")
    print(f"Дефектный расчёт (округление сразу на весь тираж): листов={bug_res['sheets']}, сумма={bug_res['cost']} руб.")
    print(f"Расхождение: {ok_res['sheets'] - bug_res['sheets']} лист(а), {ok_res['cost'] - bug_res['cost']} руб.")


if __name__ == "__main__":
    main()
