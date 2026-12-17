import argparse
import os
import random
import shutil
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from api.service import CopyCenterService
from db.database import init_v1, migrate_to_v2


def seed_small_v1(db_path):
    if os.path.exists(db_path):
        os.remove(db_path)
    init_v1(db_path)
    svc = CopyCenterService(db_path)
    svc.add_paper("master", "master1", {"code": "P1", "format": "A4", "gsm": 80, "initial_stock": 150})
    svc.add_paper("master", "master1", {"code": "P2", "format": "A3", "gsm": 120, "initial_stock": 40})
    _, o1 = svc.create_order(
        "client",
        "C4",
        {
            "client_code": "C4",
            "due_date": "2026-04-08 13:00",
            "rule_version": "V1",
            "items": [{"paper_code": "P1", "pages": 5, "copies": 3, "mode": "single"}],
        },
    )
    svc.reserve_order("operator", "op1", o1["caseId"], {"expected_version": 1})
    svc.print_order("operator", "op1", o1["caseId"], {"expected_version": 2})

    _, o2 = svc.create_order(
        "client",
        "C1",
        {
            "client_code": "C1",
            "due_date": "2026-04-09 10:00",
            "rule_version": "V1",
            "items": [{"paper_code": "P2", "pages": 4, "copies": 2, "mode": "single"}],
        },
    )
    svc.reserve_order("operator", "op1", o2["caseId"], {"expected_version": 1})
    print(f"База V1 создана: {db_path}")


def seed_mass_v2(db_path, seed_num=42):
    if os.path.exists(db_path):
        os.remove(db_path)
    init_v1(db_path)
    migrate_to_v2(db_path)
    svc = CopyCenterService(db_path)
    rng = random.Random(seed_num)
    svc.add_paper("master", "master1", {"code": "P1", "format": "A4", "gsm": 80, "initial_stock": 5000})
    svc.add_paper("master", "master1", {"code": "P2", "format": "A3", "gsm": 120, "initial_stock": 3000})
    svc.add_paper("master", "master1", {"code": "P3", "format": "A4", "gsm": 160, "initial_stock": 2000})

    clients = ["C1", "C2", "C3", "C4", "C5"]
    papers = ["P1", "P2", "P3"]
    for i in range(35):
        cl = rng.choice(clients)
        p = rng.choice(papers)
        pages = rng.randint(1, 9)
        copies = rng.randint(1, 5)
        mode = rng.choice(["single", "duplex"])
        day = 8 + (i % 10)
        due = f"2026-04-{day:02d} 12:00"
        _, res = svc.create_order(
            "client",
            cl,
            {
                "client_code": cl,
                "due_date": due,
                "rule_version": "V2" if mode == "duplex" else "V1",
                "items": [{"paper_code": p, "pages": pages, "copies": copies, "mode": mode}],
            },
        )
        oid = res["caseId"]
        svc.reserve_order("operator", "op1", oid, {"expected_version": 1})
        if i % 5 == 0:
            svc.cancel_order("operator", "op1", oid, {"expected_version": 2})
        else:
            svc.print_order("operator", "op1", oid, {"expected_version": 2})
            _, detail = svc.get_order("inspector", "insp1", oid)
            item_id = detail["order"]["items"][0]["id"]
            if i % 4 == 0 and copies > 1:
                svc.inspect_item(
                    "inspector",
                    "insp1",
                    oid,
                    {
                        "expected_version": 3,
                        "item_id": item_id,
                        "good_delta": copies - 1,
                        "defect_delta": 1,
                        "reason": "Полоса при печати",
                        "request_reprint": True,
                    },
                )
            else:
                svc.inspect_item(
                    "inspector",
                    "insp1",
                    oid,
                    {
                        "expected_version": 3,
                        "item_id": item_id,
                        "good_delta": copies,
                        "defect_delta": 0,
                    },
                )
                svc.issue_item("inspector", "insp1", oid, {"expected_version": 4, "item_id": item_id, "issue_delta": copies})
    _, ev = svc.list_events({"page": 1, "page_size": 1})
    print(f"Массовая база V2 создана: {db_path} (событий: {ev['total']}, seed={seed_num})")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["small", "mass", "all"], default="all")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    db_dir = os.path.join(ROOT_DIR, "db")
    snap_v1 = os.path.join(db_dir, "snapshot_v1.db")
    main_db = os.path.join(db_dir, "copycenter.db")
    mass_db = os.path.join(db_dir, "mass_v2.db")

    if args.mode in ("small", "all"):
        seed_small_v1(snap_v1)
        shutil.copyfile(snap_v1, main_db)
        migrate_to_v2(main_db)
        print(f"Рабочая база V2 обновлена из снимка V1: {main_db}")
    if args.mode in ("mass", "all"):
        seed_mass_v2(mass_db, args.seed)


if __name__ == "__main__":
    main()
