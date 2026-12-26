# -*- coding: utf-8 -*-
"""اختبارات المحرك على بيانات وهمية:  python test_engine.py"""
import os
import sqlite3
import tempfile

import pandas as pd

import engine as en

TXT = "الرقم الوطني\tالاسم\tالإدارة\tالمرتب\tتاريخ التعيين\n" + "\n".join([
    "012345678901\tأحمد  علي\tالمالية\t1,200.50\t25/03/2010", "012345678902\tفاطمة عبد الله\tالماليه\t٩٥٠\t01/02/2015",
    "012345678903\tمنى سالم\tالإدارة\t\t13/07/2018", "012345678903\tمنى سالم\tالإدارة\t\t13/07/2018",
    "012345678904\tعلي عمر\tالإدارة\t700\t05/05/2020"]) + "\n"


def test_encodings():
    for enc in ("utf-8", "utf-8-sig", "cp1256", "utf-16", "utf-16-le"):
        t = TXT.replace("٩٥٠", "950") if enc == "cp1256" else TXT
        df, m = en.read_table(t.encode(enc), "a.txt")
        assert df.shape == (5, 5) and df.columns[1] == "الاسم", (enc, m, df)


def test_types_and_steps():
    df, _ = en.read_table(TXT.encode(), "a.txt")
    d, log = en.apply_steps(df, en.default_steps(df) + [{"op": "dedupe"}])
    assert len(d) == 4 and d["الرقم الوطني"].iloc[0] == "012345678901"
    assert d["المرتب"].sum() == 1200.5 + 950 + 700
    assert d["تاريخ التعيين"].iloc[1] == pd.Timestamp(2015, 2, 1)
    assert d["الاسم"].iloc[0] == "أحمد علي"
    d2, log2 = en.apply_steps(df, [{"op": "drop_cols", "cols": ["غير موجود"]}, {"op": "dedupe"}])
    assert "❌" in log2["الحالة"][0] and len(d2) == 4


def test_every_step():
    df, _ = en.read_table(TXT.encode(), "a.txt")
    base = en.default_steps(df)
    for s in [{"op": "digits"}, {"op": "fill", "col": "المرتب", "how": "median"}, {"op": "fill", "col": "المرتب", "how": "value", "value": "5"},
              {"op": "fill", "col": "الإدارة", "how": "mode"}, {"op": "drop_missing", "cols": ["المرتب"]},
              {"op": "rename", "col": "المرتب", "new": "م"}, {"op": "drop_cols", "cols": ["المرتب"]},
              {"op": "replace", "col": "الإدارة", "old": "الماليه", "new": "المالية"}, {"op": "unify_letters", "col": "الإدارة"},
              {"op": "mask", "cols": ["الرقم الوطني"], "keep": 3}, {"op": "date_parts", "col": "تاريخ التعيين"},
              {"op": "dedupe", "cols": ["الرقم الوطني"], "keep": "last"}]:
        d, log = en.apply_steps(df, base + [s])
        assert "✅" in log["الحالة"].iloc[-1], log.to_string()
    d, _ = en.apply_steps(df, base + [{"op": "mask", "cols": ["الرقم الوطني"]}])
    assert d["الرقم الوطني"].iloc[0] == "****901"


def test_messy_rows():
    df, m = en.read_table("تقرير\n\na,b,c\n1,2,3\n4,5\n6,7,8,9\n1,2,4\n1,3,3\n".encode(), "a.csv")
    assert list(df.columns) == ["a", "b", "c"] and len(df) == 4 and m["short_rows"] == 1
    assert m["rejected"]["السطر"].tolist() == [6]
    df, m = en.read_table("1,x\n2,y\n3,z\n".encode(), "a.csv")
    assert not m["header"] and len(df) == 3


def test_rules():
    df, _ = en.read_table(TXT.encode(), "a.txt")
    d, _ = en.apply_steps(df, en.default_steps(df))
    r = en.run_rules(d, [{"type": "not_null", "col": "المرتب"}, {"type": "unique", "col": "الرقم الوطني"},
                         {"type": "range", "col": "المرتب", "min": 800, "max": 5000}, {"type": "length", "col": "الرقم الوطني", "n": 12},
                         {"type": "allowed", "col": "الإدارة", "values": ["المالية", "الإدارة"]},
                         {"type": "regex", "col": "الرقم الوطني", "pattern": r"0\d+"}, {"type": "not_future", "col": "تاريخ التعيين"},
                         {"type": "range", "col": "الاسم", "min": 1, "max": 2}])
    assert [x["failed"] for x in r] == [2, 2, 1, 0, 1, 0, 0, None]
    en.rules_table(r)


def test_compare():
    a = pd.DataFrame({"الاسم": ["أحمد علي", "فاطمة عبد الله", "منى سالم المبروك", None]})
    b = pd.DataFrame({"name": ["احمد علي", "فاطمه عبدالله", "منى سالم المبروكك", "زائد"]})
    r = en.compare(a, b, ["الاسم"], ["name"])
    assert len(r["both"]) == 2 and len(r["only_a"]) == 1 and len(r["only_b"]) == 2 and len(r["nokey_a"]) == 1
    assert len(en.near_matches(r)) == 1


def test_exports():
    df = pd.DataFrame({"n": pd.array([1, None], "Int64"), "t": pd.array(["it's =x", "=1+1"], "string"),
                       "d": pd.to_datetime(["2024-01-02", None]), "f": [1.5, None]})
    con = sqlite3.connect(":memory:")
    con.executescript(en.to_sql(df, "جدول", "SQLite"))
    assert con.execute('select * from "جدول"').fetchall() == [(1, "it's =x", "2024-01-02 00:00:00", 1.5), (None, "=1+1", None, None)]
    x = pd.read_excel(__import__("io").BytesIO(en.to_excel({"س": df})))
    assert x["t"].tolist() == ["it's =x", "=1+1"]


def test_duckdb():
    df = pd.DataFrame({"id": pd.array(["a", "b"], "string"), "v": pd.array([1, None], "Int64")})
    assert en.run_query({"data": df}, "select count(*) n, count(v) v from data").iloc[0].tolist() == [2, 1]
    try:
        en.run_query({"data": df}, "select * from read_csv('/etc/passwd')")
        raise SystemExit("external access!")
    except Exception:
        pass
    path = os.path.join(tempfile.mkdtemp(), "w.duckdb")
    assert en.warehouse_save(path, "t1", df) == 2
    new = pd.DataFrame({"id": pd.array(["b", "c"], "string"), "v": pd.array([5, 6], "Int64")})
    assert en.warehouse_save(path, "t1", new, "upsert", "id") == 3
    try:
        en.warehouse_save(path, "t1", new.rename(columns={"v": "w"}), "append")
        raise SystemExit("schema drift accepted")
    except ValueError:
        pass
    assert len(en.warehouse_info(path)) == 2


if __name__ == "__main__":
    for name, f in list(globals().items()):
        if name.startswith("test_"):
            f()
            print("OK ", name)
