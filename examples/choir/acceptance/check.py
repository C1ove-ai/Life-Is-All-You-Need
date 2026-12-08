"""Check the independent synthetic request against expectations fixed from the interview."""
import csv
import sys
from pathlib import Path


EXPECTED = [
    ["排练日期", "姓名", "声部", "到场情况"],
    ["2027-01-14", "韩秋", "女低音", "到场"],
    ["2027-01-14", "刘岳", "男高音", "待确认"],
    ["2027-01-14", "苏航", "男低音", "到场"],
    ["2027-01-14", "周遥", "女高音", "到场"],
    ["2027-01-14", "试听唐青", "女高音", "到场"],
]


def main(csv_path, message_path):
    with Path(csv_path).open(encoding="utf-8-sig", newline="") as source:
        rows = list(csv.reader(source))
    message = Path(message_path).read_text(encoding="utf-8-sig").strip()
    if rows != EXPECTED:
        raise SystemExit("CSV 与封存的列名、顺序、日期、姓名、声部或状态不符。")
    if "".join(message.split()).rstrip("。") != "正式团员到场3人":
        raise SystemExit("交给指挥的正式团员人数消息不符。")
    print("PASS: UTF-8 CSV, header, all five ordered rows, and attendance message.")


if __name__ == "__main__":
    main(*sys.argv[1:])
