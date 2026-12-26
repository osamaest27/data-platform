# -*- coding: utf-8 -*-
"""تشغيل نفس خطوات التنظيف على ملف جديد من غير واجهة:

    python etl_run.py new_file.csv recipe.json -o clean.csv

recipe.json ينزل من صفحة "التصدير والتخزين". يرجع كود 1 لو فشلت خطوة أو قاعدة تحقق.
"""
import argparse
import json
import sys
from pathlib import Path

import engine as en


def main():
    p = argparse.ArgumentParser()
    p.add_argument("file")
    p.add_argument("recipe")
    p.add_argument("-o", "--out", default="clean.csv")
    a = p.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    recipe = json.loads(Path(a.recipe).read_text(encoding="utf-8"))
    raw, meta = en.read_table(Path(a.file).read_bytes(), a.file, **recipe.get("read", {}))
    df, log = en.apply_steps(raw, recipe["steps"])
    print(log.to_string(index=False))
    results = en.run_rules(df, recipe.get("rules", []))
    if results:
        print(en.rules_table(results).to_string(index=False))
    if len(meta["rejected"]):
        print(f"سطور مرفوضة: {len(meta['rejected'])}")
    if a.out.lower().endswith(".parquet"):
        df.to_parquet(a.out, index=False)
    elif a.out.lower().endswith(".xlsx"):
        Path(a.out).write_bytes(en.to_excel({"البيانات": df}))
    else:
        df.to_csv(a.out, index=False, encoding="utf-8-sig")
    print(f"انحفظ {len(df):,} صف في {a.out}")
    failed = log["الحالة"].str.contains("❌").any() or any(r["failed"] or r["mask"] is None for r in results)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
