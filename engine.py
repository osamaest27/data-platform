# -*- coding: utf-8 -*-
"""محرك البيانات: قراءة -> فحص -> تنظيف -> تحقق -> مقارنة -> تخزين وتصدير.

ما فيه أي شي يخص الواجهة، فتقدر تستعمله من app_v2.py أو من etl_run.py أو في اختبارات.
"""
import csv
import difflib
import io
import re
from collections import Counter
from datetime import datetime

import pandas as pd
from pandas.api import types as pt

# ------------------------------------------------------------------ أدوات نصية
DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")
NULLS = {"", "nan", "null", "none", "n/a", "#n/a", "-", "--", "nat", "<na>"}
_MARKS = re.compile("[\u064b-\u065f\u0670\u0640\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
_LETTERS = str.maketrans("أإآٱىةؤئ", "اااايهوي")
ID_NAME = re.compile(
    r"(^|[_\s\-])(id|code|no|num|phone|mobile|zip|iban|account)$|رقم|كود|رمز|هاتف|جوال|وطني|حساب", re.I)


def normalize_name(value):
    """توحيد كتابة الاسم للمطابقة فقط: الهمزات والتاء المربوطة والتشكيل والمسافات و(عبد ال)."""
    if pd.isna(value):
        return ""
    s = _MARKS.sub("", str(value)).translate(DIGITS).translate(_LETTERS).lower()
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return re.sub(r"\bعبد ال", "عبدال", s)


# ------------------------------------------------------------------ القراءة
def decode_bytes(raw, encoding=None):
    """يرجع (النص، الترميز). يجرب BOM ثم UTF-16 ثم UTF-8 ثم Windows-1256."""
    if encoding:
        return raw.decode(encoding, errors="replace"), encoding
    if raw[:3] == b"\xef\xbb\xbf":
        return raw.decode("utf-8-sig"), "utf-8-sig"
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace"), "utf-16"
    head = raw[:4000]
    # UTF-16 من غير BOM: البايت العالي يتكرر (00 للاتيني، 06 للعربي)
    if len(head) > 20:
        for enc, hi in (("utf-16-le", head[1::2]), ("utf-16-be", head[0::2])):
            if sum(b in (0, 6) for b in hi) / len(hi) > 0.9:
                return raw.decode(enc, errors="replace"), enc
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return raw.decode("cp1256", errors="replace"), "cp1256"


def detect_separator(text):
    """الفاصل اللي يعطي نفس عدد الأعمدة في أغلب السطور."""
    lines = [l for l in text.splitlines()[:300] if l.strip()][:200]
    best, best_score = None, 0
    for sep in ("\t", ",", ";", "|", "،"):
        counts = [len(r) for r in csv.reader(lines, delimiter=sep)]
        if not counts:
            continue
        width, freq = Counter(counts).most_common(1)[0]
        score = freq / len(counts)
        if width > 1 and score > best_score + 0.05:
            best, best_score = sep, score
    if best_score < 0.6:
        counts = [len(re.split(r"\s{2,}", l.strip())) for l in lines]
        if counts:
            width, freq = Counter(counts).most_common(1)[0]
            if width > 1 and freq / len(counts) > max(best_score, 0.6):
                return "spaces"
    return best or "none"


def _cell(v):
    """خلية Excel/Parquet إلى نص من غير ما نخربو الأرقام والتواريخ."""
    if v is None or (not isinstance(v, (list, dict)) and pd.isna(v)):
        return ""
    if isinstance(v, (pd.Timestamp, datetime)):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _rows_from_text(text, sep, notes):
    text = text.replace("\x00", "")
    if sep == "none":
        return [[l] for l in text.splitlines()]
    if sep == "spaces":
        return [re.split(r"\s{2,}", l.strip()) for l in text.splitlines()]
    if sep == "fixed":
        fwf = pd.read_fwf(io.StringIO(text), header=None, dtype=str, infer_nrows=1000)
        return [[_cell(v) for v in r] for r in fwf.itertuples(index=False)]
    quoting = csv.QUOTE_MINIMAL
    if text.count('"') % 2:
        quoting = csv.QUOTE_NONE
        notes.append('فيه علامة تنصيص " ناقصة، فقرينا العلامات كنص عادي.')
    csv.field_size_limit(10_000_000)
    return list(csv.reader(io.StringIO(text, newline=""), delimiter=sep, quoting=quoting))


def excel_sheets(raw):
    return pd.ExcelFile(io.BytesIO(raw)).sheet_names


def read_table(raw, name, sep=None, encoding=None, header=None, skip=None, sheet=0):
    """يقرا أي ملف كنصوص (طبقة خام) باش ما يضيعش صفر على اليسار ولا رقم طويل.

    يرجع (df, meta). السطور اللي أعمدتها أكثر من المتوقع تمشي لـ meta['rejected'] بدل ما تضيع.
    """
    notes, ext = [], name.lower().rsplit(".", 1)[-1]
    meta = {"name": name, "encoding": None, "sep": None}
    if ext in ("xlsx", "xlsm", "xls"):
        x = pd.read_excel(io.BytesIO(raw), sheet_name=sheet, header=None, dtype=object)
        rows = [[_cell(v) for v in r] for r in x.itertuples(index=False)]
    elif ext == "parquet":
        p = pd.read_parquet(io.BytesIO(raw))
        rows = [list(map(str, p.columns))] + [[_cell(v) for v in r] for r in p.itertuples(index=False)]
        header, skip = True, 0
    else:
        text, meta["encoding"] = decode_bytes(raw, encoding)
        if "\ufffd" in text:
            notes.append("فيه حروف ما انقرتش صح. جرب ترميز ثاني.")
        meta["sep"] = sep or detect_separator(text)
        rows = _rows_from_text(text, meta["sep"], notes)

    numbered = [(i, r) for i, r in enumerate(rows, 1) if any(c.strip() for c in r)]
    if not numbered:
        meta.update(notes=["الملف فاضي."], rejected=pd.DataFrame(), short_rows=0, skip=0, header=False)
        return pd.DataFrame(), meta

    filled = [sum(bool(c.strip()) for c in r) for _, r in numbered]
    width = Counter(len(r) for _, r in numbered[:2000]).most_common(1)[0][0]
    if skip is None:  # عناوين تقرير فوق الجدول
        typical = Counter(filled[:2000]).most_common(1)[0][0]
        skip = 0
        while skip < min(15, len(filled) - 1) and filled[skip] < typical / 2:
            skip += 1
        if skip:
            notes.append(f"تخطينا {skip} سطر فوق الجدول لأنها تبان عنوان.")
    numbered = numbered[skip:]
    if header is None:
        header = _looks_like_header([r for _, r in numbered[:200]])
        if not header:
            notes.append("ما لقيناش صف عناوين، فسمينا الأعمدة عمود_1، عمود_2...")
    meta.update(skip=skip, header=header)

    names = [c.strip() for c in numbered[0][1]] if header and numbered else []
    while names and not names[-1] and len(names) > width:
        names.pop()
    body = numbered[1:] if header else numbered
    width = max(width, len(names))
    names += [""] * (width - len(names))
    good, bad, short = [], [], 0
    for line, r in body:
        while len(r) > width and not r[-1].strip():
            r = r[:-1]
        if len(r) > width:
            bad.append({"السطر": line, "المحتوى": " | ".join(r), "السبب": f"{len(r)} خانة بدل {width}"})
            continue
        if len(r) < width:
            short += 1
            r = r + [""] * (width - len(r))
        good.append(r)
    if short:
        notes.append(f"{short:,} سطر خاناته ناقصة، وكملناها فاضية. راجعها لو البيانات مزحزحة.")
    df = pd.DataFrame(good, columns=_unique_names(names), dtype="string")
    df = df.map(lambda v: pd.NA if v is pd.NA or v.strip().lower() in NULLS else v).astype("string")
    meta.update(notes=notes, rejected=pd.DataFrame(bad), short_rows=short)
    return df, meta


def _unique_names(names):
    out, seen = [], Counter()
    for i, n in enumerate(names, 1):
        n = re.sub(r"\s+", " ", _MARKS.sub("", n)).strip() or f"عمود_{i}"
        seen[n] += 1
        new = n if seen[n] == 1 else f"{n}_{seen[n]}"
        while new in out:
            new += "_"
        out.append(new)
    return out


def _looks_like_header(rows):
    if len(rows) < 2:
        return True
    first = [c.strip().translate(DIGITS) for c in rows[0]]
    if any(re.fullmatch(r"[\d\s/.:,\-]+", c) for c in first if c):
        return False
    filled = [c for c in first if c]
    if len(set(filled)) < len(filled):
        return False
    # عنوان نصي فوق عمود أرقام أو تواريخ = صف عناوين أكيد
    for i, c in enumerate(first):
        below = [r[i].strip().translate(DIGITS) for r in rows[1:] if len(r) > i and r[i].strip()]
        if c and below and sum(bool(re.fullmatch(r"[\d\s/.:,\-]+", v)) for v in below) / len(below) > 0.8:
            return True
    # قيمة الصف الأول تتكرر تحته = بيانات مش عنوان
    for i, c in enumerate(first):
        if c and sum(len(r) > i and r[i].strip() == rows[0][i].strip() for r in rows[1:]) >= 2:
            return False
    return True


# ------------------------------------------------------------------ الأنواع
DATE_FORMATS = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y/%m/%d",
                "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%m/%d/%Y", "%m-%d-%Y",
                "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M"]
_NUM = r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)?(?:\.\d+)?"


def parse_number(s):
    t = s.astype("string").str.translate(DIGITS).str.replace(r"د\.ل\.?|دينار|LYD|\$|€", "", regex=True).str.strip()
    ok = t.str.fullmatch(_NUM).fillna(False).astype(bool) & t.str.contains(r"\d").fillna(False).astype(bool)
    return pd.to_numeric(t.where(ok).str.replace(",", ""), errors="coerce").astype("float64")


def parse_date(s, fmt):
    t = s.astype("string").str.translate(DIGITS).str.strip()
    return pd.to_datetime(t, format=fmt, errors="coerce")


def best_date_format(s):
    """يرجع (الصيغة، عدد الناجح، هل ترتيب اليوم والشهر غير مؤكد)."""
    v = s.dropna()
    probe = v.head(3000)
    counts = {f: int(parse_date(probe, f).notna().sum()) for f in DATE_FORMATS}
    fmt = max(DATE_FORMATS, key=lambda f: counts[f])  # عند التعادل: اليوم قبل الشهر
    swap = fmt.replace("%d", "@").replace("%m", "%d").replace("@", "%m")
    ambiguous = not fmt.startswith("%Y") and counts.get(swap) == counts[fmt] > 0
    return fmt, int(parse_date(v, fmt).notna().sum()), ambiguous


def suggest_type(s):
    """يقترح نوع العمود: (النوع، ملاحظة). النوع: text / int / number / date:<format>."""
    v = s.dropna().astype("string").str.strip()
    if v.empty:
        return "text", "فاضي"
    d = v.str.translate(DIGITS)
    digits = d.str.fullmatch(r"\d+").fillna(False)
    if digits.mean() > 0.9:
        if ID_NAME.search(str(s.name)):
            return "text", "رقم تعريفي، ما ينجمعش"
        if d.str.match(r"0\d").any():
            return "text", "فيه أصفار على اليسار"
        if d.str.len().max() >= 12:
            return "text", "أرقام طويلة"
    n = parse_number(v)
    if n.notna().mean() >= 0.9:
        failed = int(n.isna().sum())
        note = f"{failed:,} قيمة مش رقم وحتولي فاضية" if failed else ""
        return ("int" if (n.dropna() % 1 == 0).all() and not d.str.contains(".", regex=False).any() else "number"), note
    if d.str.contains(r"\d{4}").mean() >= 0.9:
        fmt, ok, amb = best_date_format(v)
        if ok / len(v) >= 0.9:
            note = "ترتيب اليوم والشهر غير مؤكد، راجعه" if amb else ""
            if ok < len(v):
                note = (note + "، " if note else "") + f"{len(v) - ok:,} قيمة حتولي فاضية"
            return f"date:{fmt}", note
    return "text", ""


def suggest_types(df):
    return {c: suggest_type(df[c]) for c in df.columns}


def kind(s):
    if pt.is_datetime64_any_dtype(s):
        return "date"
    if pt.is_bool_dtype(s):
        return "text"
    if pt.is_numeric_dtype(s):
        return "int" if pt.is_integer_dtype(s) else "number"
    return "text"


def cols_of(df, *kinds):
    return [c for c in df.columns if kind(df[c]) in kinds]


# ------------------------------------------------------------------ خطوات التنظيف
STEP_NAMES = {
    "trim": "تنظيف المسافات والرموز المخفية", "digits": "توحيد الأرقام العربية إلى 0-9",
    "drop_empty": "حذف الصفوف والأعمدة الفاضية", "cast": "تحديد أنواع الأعمدة",
    "dedupe": "حذف المكرر", "fill": "تعبئة القيم الناقصة", "drop_missing": "حذف صفوف فيها نقص",
    "rename": "تغيير اسم عمود", "drop_cols": "حذف أعمدة", "replace": "استبدال قيمة",
    "unify_letters": "توحيد حروف عمود (أ/إ/ا، ة/ه، ى/ي)", "mask": "إخفاء بيانات حساسة",
    "date_parts": "استخراج السنة والشهر واليوم من تاريخ",
}


def _need(df, cols):
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise KeyError("أعمدة غير موجودة: " + "، ".join(missing))


def _step(df, step):
    op = step["op"]
    text = [c for c in df.columns if kind(df[c]) == "text"]
    if op in ("trim", "digits"):
        changed = 0
        for c in text:
            new = df[c].astype("string")
            if op == "trim":
                new = new.str.replace(_MARKS.pattern.replace("\u064b-\u065f\u0670\u0640", ""), "", regex=True)
                new = new.str.replace(r"\s+", " ", regex=True).str.strip()
            else:
                new = new.str.translate(DIGITS)
            new = new.mask(new == "")
            changed += int((new.fillna("\0") != df[c].astype("string").fillna("\0")).sum())
            df[c] = new
        return df, f"تغيرت {changed:,} خلية"
    if op == "drop_empty":
        a = df.shape
        df = df.dropna(how="all").dropna(axis=1, how="all")
        return df, f"انحذف {a[0] - df.shape[0]:,} صف و{a[1] - df.shape[1]} عمود"
    if op == "cast":
        _need(df, step["types"])
        lost = []
        for c, t in step["types"].items():
            before = int(df[c].notna().sum())
            raw = df[c] if kind(df[c]) == "text" else df[c].map(_cell).astype("string").replace("", pd.NA)
            if t == "text":
                df[c] = raw.astype("string")
            elif t.startswith("date"):
                df[c] = parse_date(raw, t.split(":", 1)[1] if ":" in t else best_date_format(raw)[0])
            else:
                n = parse_number(raw)
                if t == "int":
                    n = n.where(n % 1 == 0).astype("Int64")
                df[c] = n
            gone = before - int(df[c].notna().sum())
            if gone:
                lost.append(f"{c}: {gone:,}")
        return df, "قيم ما تحولتش وولت فاضية: " + "، ".join(lost) if lost else "كل القيم تحولت"
    if op == "dedupe":
        cols = step.get("cols") or None
        _need(df, cols or [])
        n = len(df)
        if cols:  # مفتاح فاضي مش دليل تكرار
            dup = df.duplicated(cols, keep=step.get("keep", "first")) & df[cols].notna().all(axis=1)
            df = df[~dup]
        else:
            df = df.drop_duplicates(keep=step.get("keep", "first"))
        return df, f"انحذف {n - len(df):,} صف"
    if op == "fill":
        c, how = step["col"], step["how"]
        _need(df, [c])
        n = int(df[c].isna().sum())
        if how in ("mean", "median"):
            if kind(df[c]) not in ("int", "number"):
                raise ValueError(f"{c} مش عمود رقمي")
            df[c] = df[c].astype("float64")
            df[c] = df[c].fillna(getattr(df[c], how)())
        elif how == "mode":
            m = df[c].mode()
            if len(m):
                df[c] = df[c].fillna(m.iloc[0])
        elif how == "ffill":
            df[c] = df[c].ffill()
        else:
            val = step.get("value", "")
            k = kind(df[c])
            if k in ("int", "number"):
                val = float(str(val).translate(DIGITS))
                val = int(val) if k == "int" and val % 1 == 0 else val
                if k == "int" and isinstance(val, float):
                    df[c] = df[c].astype("float64")
            elif k == "date":
                val = pd.Timestamp(val)
            df[c] = df[c].fillna(val)
        return df, f"تعبت {n - int(df[c].isna().sum()):,} خلية"
    if op == "drop_missing":
        _need(df, step["cols"])
        n = len(df)
        df = df.dropna(subset=step["cols"])
        return df, f"انحذف {n - len(df):,} صف"
    if op == "rename":
        _need(df, [step["col"]])
        if step["new"] in df.columns and step["new"] != step["col"]:
            raise ValueError(f"فيه عمود اسمه {step['new']} من قبل")
        return df.rename(columns={step["col"]: step["new"]}), f"{step['col']} ← {step['new']}"
    if op == "drop_cols":
        _need(df, step["cols"])
        return df.drop(columns=step["cols"]), f"انحذف {len(step['cols'])} عمود"
    if op == "replace":
        c = step["col"]
        _need(df, [c])
        hit = (df[c].astype("string") == str(step["old"])).fillna(False).astype(bool)
        if kind(df[c]) != "text":
            raise ValueError("الاستبدال للأعمدة النصية بس")
        df[c] = df[c].mask(hit, step["new"] if step["new"] != "" else pd.NA)
        return df, f"تغيرت {int(hit.sum()):,} خلية"
    if op == "unify_letters":
        _need(df, [step["col"]])
        old = df[step["col"]].nunique()
        df[step["col"]] = df[step["col"]].map(lambda v: normalize_name(v) or pd.NA).astype("string")
        return df, f"القيم المختلفة: من {old:,} إلى {df[step['col']].nunique():,}"
    if op == "mask":
        _need(df, step["cols"])
        k = int(step.get("keep", 3))
        for c in step["cols"]:
            df[c] = df[c].map(lambda v: pd.NA if pd.isna(v) else "****" + (_cell(v)[-k:] if k and len(_cell(v)) > k else "")).astype("string")
        return df, "انخفت: " + "، ".join(step["cols"])
    if op == "date_parts":
        c = step["col"]
        _need(df, [c])
        if kind(df[c]) != "date":
            raise ValueError(f"{c} مش عمود تاريخ")
        df[f"{c}_سنة"], df[f"{c}_شهر"] = df[c].dt.year.astype("Int64"), df[c].dt.month.astype("Int64")
        df[f"{c}_يوم_الأسبوع"] = df[c].dt.dayofweek.map(dict(enumerate(WEEKDAYS))).astype("string")
        return df, "انضافو 3 أعمدة"
    raise ValueError(f"خطوة غير معروفة: {op}")


WEEKDAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]


def apply_steps(raw_df, steps):
    """يطبق الخطوات بالترتيب ويرجع (df, السجل). الخطوة اللي تفشل تتسجل وما توقفش الباقي."""
    df, log = raw_df.copy(), []
    for i, step in enumerate(steps, 1):
        before = len(df)
        try:
            df, msg = _step(df.copy(), step)
            ok = True
        except Exception as e:
            msg, ok = str(e.args[0] if e.args else e), False
        log.append({"#": i, "الخطوة": STEP_NAMES.get(step["op"], step["op"]), "الحالة": "✅ تمت" if ok else "❌ فشلت",
                    "صفوف قبل": before, "صفوف بعد": len(df), "النتيجة": msg})
    return df.reset_index(drop=True), pd.DataFrame(log)


def default_steps(raw_df):
    base = [{"op": "trim"}, {"op": "drop_empty"}]
    clean, _ = apply_steps(raw_df, base)
    return base + [{"op": "cast", "types": {c: t for c, (t, _) in suggest_types(clean).items()}}]


# ------------------------------------------------------------------ الفحص والجودة
def outlier_mask(s):
    v = s.astype("float64")
    q1, q3 = v.quantile(0.25), v.quantile(0.75)
    iqr = q3 - q1
    if not iqr > 0:
        return pd.Series(False, index=s.index)
    return (v < q1 - 1.5 * iqr) | (v > q3 + 1.5 * iqr)


TYPE_AR = {"text": "نص", "int": "عدد صحيح", "number": "رقم عشري", "date": "تاريخ"}


def profile(df):
    out = []
    for c in df.columns:
        s, k = df[c], kind(df[c])
        miss, uniq, issues = int(s.isna().sum()), int(s.nunique()), []
        nonnull = len(s) - miss
        if len(s) and miss / len(s) > 0.2:
            issues.append("نقص عالي")
        if uniq == 1 and nonnull > 1:
            issues.append("قيمة وحدة في كل الصفوف")
        out_n = int(outlier_mask(s).sum()) if k in ("int", "number") and not ID_NAME.search(c) else 0
        if out_n:
            issues.append("قيم شاذة")
        if k == "date" and (s > pd.Timestamp.now()).any():
            issues.append("تواريخ في المستقبل")
        if k == "text" and 1 < uniq <= 5000:
            merged = s.dropna().drop_duplicates().map(normalize_name).nunique()
            if merged < uniq:
                issues.append(f"{uniq - merged} قيمة مكتوبة بأكثر من شكل")
        lo, hi = (s.min(), s.max()) if k != "text" and nonnull else ("", "")
        out.append({"العمود": c, "النوع": TYPE_AR[k], "الناقص": miss,
                    "الناقص %": round(100 * miss / len(s), 1) if len(s) else 0.0, "قيم مختلفة": uniq,
                    "قيم شاذة": out_n, "الأدنى": _cell(lo).replace(" 00:00:00", ""), "الأعلى": _cell(hi).replace(" 00:00:00", ""),
                    "مثال": _cell(s.dropna().iloc[0]).replace(" 00:00:00", "")[:60] if nonnull else "", "ملاحظات": "، ".join(issues)})
    return pd.DataFrame(out)


def quality(df):
    cells = df.size or 1
    return {"complete": 100 * (1 - df.isna().sum().sum() / cells),
            "unique": 100 * (1 - df.duplicated().sum() / (len(df) or 1)),
            "dups": int(df.duplicated().sum()), "missing": int(df.isna().sum().sum())}


RULE_NAMES = {"not_null": "لازم ما يكونش فاضي", "unique": "لازم ما يتكررش", "range": "بين حدين",
              "allowed": "من قائمة قيم", "length": "طول ثابت", "regex": "يطابق نمط (Regex)",
              "not_future": "تاريخ مش في المستقبل"}


def run_rules(df, rules):
    """كل قاعدة ترجع عدد المخالفات وقناع الصفوف المخالفة. mask=None يعني القاعدة ما قدرتش تتطبق."""
    res = []
    for r in rules:
        c, t, mask, err = r["col"], r["type"], None, ""
        try:
            _need(df, [c])
            s, has = df[c], df[c].notna()
            txt = s.map(_cell).astype("string") if t in ("allowed", "length", "regex") else None
            if t == "not_null":
                mask = ~has
            elif t == "unique":
                mask = has & s.duplicated(keep=False)
            elif t == "range":
                if kind(s) not in ("int", "number"):
                    raise ValueError("العمود مش رقمي")
                mask = has & ~s.astype("float64").between(float(r["min"]), float(r["max"]))
            elif t == "allowed":
                mask = has & ~txt.isin([str(v) for v in r["values"]])
            elif t == "length":
                mask = has & (txt.str.len() != int(r["n"]))
            elif t == "regex":
                mask = has & ~txt.str.fullmatch(r["pattern"]).fillna(False)
            elif t == "not_future":
                if kind(s) != "date":
                    raise ValueError("العمود مش تاريخ")
                mask = has & (s > pd.Timestamp.now())
            mask = mask.fillna(False).astype(bool)
        except Exception as e:
            err, mask = str(e.args[0] if e.args else e), None
        res.append({"rule": r, "label": f"{c}: {rule_text(r)}", "mask": mask, "error": err,
                    "failed": int(mask.sum()) if mask is not None else None})
    return res


def rule_text(r):
    extra = {"range": lambda: f" {r['min']:g} و {r['max']:g}", "allowed": lambda: " (" + "، ".join(map(str, r["values"])) + ")",
             "length": lambda: f" ({r['n']} خانة)", "regex": lambda: f" ({r['pattern']})"}
    return RULE_NAMES[r["type"]] + extra.get(r["type"], lambda: "")()


def rules_table(results):
    return pd.DataFrame([{"القاعدة": r["label"],
                          "الحالة": "⚠️ ما تطبقتش" if r["mask"] is None else ("✅ سليمة" if not r["failed"] else "❌ فيها مخالفات"),
                          "المخالفات": r["failed"], "ملاحظة": r["error"]} for r in results])


# ------------------------------------------------------------------ المقارنة
def make_key(df, cols, names=True, strip_zeros=False):
    parts = []
    for c in cols:
        s = df[c].map(_cell).astype("string")
        s = s.map(normalize_name) if names else s.str.translate(DIGITS).str.strip()
        s = s.astype("string").fillna("")
        if strip_zeros:
            s = s.str.replace(r"^0+(?=\d)", "", regex=True)
        parts.append(s)
    key, empty = parts[0], parts[0] == ""
    for p in parts[1:]:
        key, empty = key + "|" + p, empty | (p == "")
    return key.mask(empty)


def compare(a, b, ka, kb, names=True, strip_zeros=False):
    x, y = make_key(a, ka, names, strip_zeros), make_key(b, kb, names, strip_zeros)
    in_b, in_a = x.isin(set(y.dropna())), y.isin(set(x.dropna()))
    first_b = b.assign(__k=y).dropna(subset=["__k"]).drop_duplicates("__k")
    extra = first_b.rename(columns={c: f"{c} (الثاني)" for c in b.columns})
    both = a.assign(__k=x)[in_b & x.notna()].merge(extra, on="__k", how="left").drop(columns="__k")
    return {"both": both, "only_a": a[~in_b & x.notna()], "only_b": b[~in_a & y.notna()],
            "nokey_a": a[x.isna()], "nokey_b": b[y.isna()],
            "dup_a": a[x.duplicated(keep=False) & x.notna()], "dup_b": b[y.duplicated(keep=False) & y.notna()],
            "keys_a": x, "keys_b": y}


def near_matches(res, limit=300, cutoff=0.88):
    """أسماء غير متطابقة لكن قريبة هلبا (أول كلمة نفسها). اقتراح للمراجعة اليدوية، مش قرار."""
    xa = res["keys_a"].loc[res["only_a"].index].drop_duplicates().tolist()[:limit]
    buckets = {}
    for k in res["keys_b"].loc[res["only_b"].index].drop_duplicates():
        buckets.setdefault(k.split(" ")[0], []).append(k)
    out = []
    for k in xa:
        for m in difflib.get_close_matches(k, buckets.get(k.split(" ")[0], []), n=1, cutoff=cutoff):
            out.append({"في الأول": k, "في الثاني": m,
                        "نسبة التشابه %": round(100 * difflib.SequenceMatcher(None, k, m).ratio(), 1)})
    if not out:
        return pd.DataFrame()
    return pd.DataFrame(out).sort_values("نسبة التشابه %", ascending=False, ignore_index=True)


# ------------------------------------------------------------------ الملخص
def summary(df, rule_results=None):
    q = quality(df)
    L = [f"الملف فيه {len(df):,} صف و{df.shape[1]} عمود.",
         f"نسبة اكتمال البيانات {q['complete']:.1f}%، والصفوف المكررة بالكامل {q['dups']:,}."]
    miss = df.isna().sum().sort_values(ascending=False)
    if len(miss) and miss.iloc[0]:
        L.append(f"أكثر عمود ناقص: {miss.index[0]} ({miss.iloc[0]:,} قيمة، {100 * miss.iloc[0] / len(df):.1f}%).")
    for c in cols_of(df, "date")[:2]:
        if df[c].notna().any():
            L.append(f"{c}: من {df[c].min():%Y-%m-%d} إلى {df[c].max():%Y-%m-%d}.")
    cats = [c for c in cols_of(df, "text") if 2 <= df[c].nunique() <= 30]
    for c in cats[:4]:
        vc = df[c].value_counts()
        L.append(f"{c}: الأكثر «{vc.index[0]}» بعدد {vc.iloc[0]:,} ({100 * vc.iloc[0] / vc.sum():.1f}% من القيم المسجلة).")
    for c in [c for c in cols_of(df, "number", "int") if not ID_NAME.search(c)][:4]:
        s = df[c].dropna().astype("float64")
        if len(s):
            L.append(f"{c}: المتوسط {s.mean():,.2f}، الوسيط {s.median():,.2f}، من {s.min():,.2f} إلى {s.max():,.2f}.")
    bad = [r for r in rule_results or [] if r["failed"]]
    if rule_results:
        L.append(f"قواعد التحقق: {len(bad)} من {len(rule_results)} فيها مخالفات.")
    return L


# ------------------------------------------------------------------ التصدير
_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def to_excel(sheets):
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl") as w:
        for name, d in sheets.items():
            if len(d) > 1_048_575:
                raise ValueError("عدد الصفوف أكبر من حد Excel. استعمل CSV أو Parquet.")
            d = d.copy()
            for c in d.columns:
                if kind(d[c]) == "text":
                    d[c] = d[c].astype(object).map(lambda v: None if pd.isna(v) else _ILLEGAL.sub("", str(v)))
            d.to_excel(w, index=False, sheet_name=name[:31])
            ws = w.sheets[name[:31]]
            ws.sheet_view.rightToLeft, ws.freeze_panes, ws.auto_filter.ref = True, "A2", ws.dimensions
            for cell in ws[1]:
                cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1B64BE")
            for row in ws.iter_rows(min_row=2):  # نص يبدا بـ = ما يولّيش معادلة
                for cell in row:
                    if cell.data_type == "f":
                        cell.data_type = "s"
            for i, c in enumerate(d.columns, 1):
                size = max([len(str(c))] + [len(_cell(v)) for v in d[c].head(200)])
                ws.column_dimensions[get_column_letter(i)].width = min(60, max(10, size + 3))
    return out.getvalue()


SQL_TYPES = {"PostgreSQL": {"int": "BIGINT", "number": "DOUBLE PRECISION", "date": "TIMESTAMP", "text": "TEXT"},
             "MySQL": {"int": "BIGINT", "number": "DOUBLE", "date": "DATETIME", "text": "TEXT"},
             "SQLite": {"int": "INTEGER", "number": "REAL", "date": "TEXT", "text": "TEXT"}}


def to_sql(df, table, dialect="PostgreSQL"):
    q = "`" if dialect == "MySQL" else '"'
    ident = lambda n: q + str(n).replace(q, q * 2) + q

    def lit(v, k):
        if pd.isna(v):
            return "NULL"
        if k in ("int", "number"):
            return _cell(v)
        s = _cell(v)
        if dialect == "MySQL":
            s = s.replace("\\", "\\\\")
        return "'" + s.replace("'", "''") + "'"

    kinds = [kind(df[c]) for c in df.columns]
    defs = ",\n".join(f"    {ident(c)} {SQL_TYPES[dialect][k]}" for c, k in zip(df.columns, kinds))
    out = [f"CREATE TABLE IF NOT EXISTS {ident(table)} (\n{defs}\n);\n"]
    rows = ["(" + ", ".join(lit(v, k) for v, k in zip(r, kinds)) + ")" for r in df.itertuples(index=False)]
    head = f"INSERT INTO {ident(table)} ({', '.join(map(ident, df.columns))}) VALUES\n"
    out += [head + ",\n".join(rows[i:i + 500]) + ";" for i in range(0, len(rows), 500)]
    return "\n".join(out)


# ------------------------------------------------------------------ DuckDB
def _plain(df):
    return df.astype({c: object for c in cols_of(df, "text")}).where(lambda d: d.notna(), None) if len(df) else df


def run_query(tables, sql):
    """يشغل SQL على نسخة في الذاكرة من غير وصول لملفات الجهاز أو الشبكة."""
    import duckdb
    con = duckdb.connect()
    try:
        for name, d in tables.items():
            _load(con, name, d)
        con.execute("SET enable_external_access=false")
        return con.execute(sql).df()
    finally:
        con.close()


_DUCK = {"int": "BIGINT", "number": "DOUBLE", "date": "TIMESTAMP", "text": "VARCHAR"}


def _load(con, name, df, temp=False):
    con.register("__src", _plain(df))
    ident = lambda n: '"' + str(n).replace('"', '""') + '"'
    cols = ", ".join(f"CAST({ident(c)} AS {_DUCK[kind(df[c])]}) AS {ident(c)}" for c in df.columns)
    con.execute(f"CREATE {'TEMP ' if temp else ''}TABLE {ident(name)} AS SELECT {cols} FROM __src")
    con.unregister("__src")


def warehouse_save(path, table, df, mode="replace", key=None, source=""):
    """replace: استبدال، append: إضافة، upsert: تحديث حسب المفتاح. كلها داخل معاملة وحدة."""
    import duckdb
    if not re.fullmatch(r"[^\W\d]\w{0,62}", table):
        raise ValueError("اسم الجدول لازم حروف وأرقام و_ بس، ويبدا بحرف.")
    con = duckdb.connect(str(path))
    try:
        con.execute("BEGIN")
        con.execute("CREATE TABLE IF NOT EXISTS _load_log(loaded_at TIMESTAMP, table_name VARCHAR, mode VARCHAR, source VARCHAR, rows_in BIGINT, rows_total BIGINT)")
        exists = con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name=?", [table]).fetchall()[0][0]
        _load(con, "__new", df, temp=True)
        if mode == "replace" or not exists:
            con.execute(f'DROP TABLE IF EXISTS "{table}"')
            con.execute(f'CREATE TABLE "{table}" AS SELECT * FROM __new')
        else:
            have = [r[0] for r in con.execute(f'DESCRIBE "{table}"').fetchall()]
            if set(have) != set(df.columns):
                diff = "، ".join(map(str, set(have) ^ set(df.columns)))
                raise ValueError(f"أعمدة الملف تختلف عن الجدول المخزن: {diff}")
            if mode == "upsert":
                if not key or df[key].isna().any() or df[key].duplicated().any():
                    raise ValueError("المفتاح لازم يكون موجود وغير فاضي وغير مكرر.")
                k = '"' + key.replace('"', '""') + '"'
                con.execute(f'DELETE FROM "{table}" WHERE {k} IN (SELECT {k} FROM __new)')
            con.execute(f'INSERT INTO "{table}" BY NAME SELECT * FROM __new')
        total = con.execute(f'SELECT count(*) FROM "{table}"').fetchall()[0][0]
        con.execute("INSERT INTO _load_log VALUES (?,?,?,?,?,?)", [datetime.now(), table, mode, source, len(df), total])
        con.execute("DROP TABLE __new")
        con.execute("COMMIT")
        return total
    finally:
        con.close()


def warehouse_info(path):
    import duckdb
    con = duckdb.connect(str(path), read_only=True)
    try:
        return con.execute('SELECT loaded_at "الوقت", table_name "الجدول", mode "الطريقة", source "المصدر", '
                           'rows_in "صفوف داخلة", rows_total "إجمالي الجدول" FROM _load_log ORDER BY 1 DESC').df()
    finally:
        con.close()
