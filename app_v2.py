# -*- coding: utf-8 -*-
"""منصة هندسة وتحليل البيانات.  التشغيل:  python -m streamlit run app_v2.py"""
import hashlib
import json
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

import engine as en

HERE = Path(__file__).parent
WAREHOUSE = HERE / "warehouse.duckdb"
SAMPLE = HERE / "processed_fact_orders.csv"
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
OTHER = "أخرى"
WIDE = {"width": "stretch"} if tuple(map(int, st.__version__.split(".")[:2])) >= (1, 50) else {"use_container_width": True}

st.set_page_config(page_title="منصة البيانات", page_icon="🛠️", layout="wide")
st.markdown("""<style>
[data-testid="stMainBlockContainer"], [data-testid="stSidebarContent"], [data-baseweb="popover"] {direction: rtl; text-align: right;}
[data-testid="stDataFrame"], [data-testid="stPlotlyChart"], [data-testid="stSlider"], .stCode, .stTextArea textarea[aria-label="SQL"] {direction: ltr; text-align: left;}
[data-testid="stHeading"], [data-testid="stHeading"] * {text-align: right; width: 100%;}
[data-testid="stMarkdownContainer"] ul {padding: 0 1.5rem 0 0; margin: 0;}
[data-testid="stMetricValue"] {direction: ltr; text-align: right;}
</style>""", unsafe_allow_html=True)


# ------------------------------------------------------------------ مساعدات
@st.cache_data(show_spinner="نقرو في الملف...", max_entries=10)
def load(raw, name, opts):
    return en.read_table(raw, name, **json.loads(opts))


@st.cache_data(show_spinner="نطبقو في الخطوات...", max_entries=20)
def process(raw, name, opts, steps):
    return en.apply_steps(load(raw, name, opts)[0], json.loads(steps))


@st.cache_data(show_spinner=False, max_entries=10)
def suggested(raw, name, opts):
    df = load(raw, name, opts)[0]
    clean, _ = en.apply_steps(df, [{"op": "trim"}, {"op": "drop_empty"}])
    return en.suggest_types(clean), en.default_steps(df)


def table(df, **kw):
    """عرض جدول، مع حد أقصى باش المتصفح ما يثقلش."""
    if len(df) > 5000:
        st.caption(f"معروض أول 5,000 صف من {len(df):,}. التصدير ياخذ الكل.")
    cfg = {c: st.column_config.DateColumn(format="YYYY-MM-DD") for c in en.cols_of(df, "date")
           if (df[c].dropna() == df[c].dropna().dt.normalize()).all()}
    st.dataframe(df.head(5000), hide_index=True, column_config=cfg, **WIDE, **kw)


def csv_button(label, df, name, key):
    st.download_button(label, df.to_csv(index=False).encode("utf-8-sig"), name, "text/csv", key=key, disabled=df.empty)


def show(fig, key, height=380):
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=30, b=10), legend_title_text="", bargap=0.25)
    fig.update_xaxes(automargin=True)
    fig.update_yaxes(automargin=True)
    st.plotly_chart(fig, key=key, **WIDE)


def hbar(series, key, label="العدد", fmt=",.0f"):
    """أعمدة أفقية: الأسماء العربية الطويلة تبان كاملة."""
    d = series.iloc[::-1]
    fig = px.bar(x=d.to_numpy(dtype=float), y=d.index.astype(str), orientation="h", labels={"x": label, "y": ""})
    fig.update_traces(marker_color=PALETTE[0], texttemplate="%{x:" + fmt + "}", textposition="outside", cliponaxis=False,
                      hovertemplate="%{y}<br>" + label + ": %{x:" + fmt + "}<extra></extra>")
    fig.update_yaxes(type="category")
    show(fig, key, max(220, 60 + 30 * len(d)))


def top_groups(s, n):
    """أكبر n مجموعات، والباقي ينضم في (أخرى) على مستوى الصفوف باش أي حساب يطلع صح."""
    s = s.map(en._cell).astype("string").replace("", "(فاضي)")
    keep = s.value_counts().index[:n]
    return s.where(s.isin(keep), OTHER)


def filters(df, key):
    """فلاتر لأي عمود. ترجع البيانات بعد الفلترة."""
    with st.expander("🔎 الفلاتر", expanded=False):
        q = st.text_input("بحث في كل الأعمدة النصية", key=f"{key}_q")
        chosen = st.multiselect("أعمدة تبي تفلتر بيها", df.columns, key=f"{key}_cols")
        if q:
            want = en.normalize_name(q)
            hit = pd.Series(False, index=df.index)
            for c in en.cols_of(df, "text"):
                hit |= df[c].map(en.normalize_name).str.contains(want, regex=False).astype(bool)
            df = df[hit]
        for c in chosen:
            s, k = df[c], en.kind(df[c])
            if s.notna().sum() == 0:
                st.caption(f"{c}: ما فيه قيم.")
            elif k == "date":
                lo, hi = s.min().date(), s.max().date()
                r = st.date_input(c, (lo, hi), key=f"{key}_f_{c}")
                if isinstance(r, (tuple, list)) and len(r) == 2:
                    df = df[(s >= pd.Timestamp(r[0])) & (s < pd.Timestamp(r[1]) + pd.Timedelta(days=1))]
            elif k in ("int", "number") and s.nunique() > 15:
                a, b = st.columns(2)
                lo = a.number_input(f"{c}: من", value=float(s.min()), key=f"{key}_lo_{c}")
                hi = b.number_input(f"{c}: إلى", value=float(s.max()), key=f"{key}_hi_{c}")
                df = df[s.astype("float64").between(lo, hi)]
            else:
                v = s.map(en._cell).astype("string").replace("", "(فاضي)")
                pick = st.multiselect(c, v.value_counts().index.tolist(), key=f"{key}_f_{c}", placeholder="الكل")
                if pick:
                    df = df[v.isin(pick)]
        return df


def guess(cols, *words):
    for w in words:
        for c in cols:
            if w in str(c).lower():
                return c
    return None


def pick(where, label, cols, found, key):
    opts = ["—"] + list(cols)
    v = where.selectbox(label, opts, index=opts.index(found) if found in opts else 0, key=key)
    return None if v == "—" else v


# ------------------------------------------------------------------ الملفات
ss = st.session_state
ss.setdefault("steps", {})
ss.setdefault("rules", {})
ss.setdefault("opts", {})

st.sidebar.title("🛠️ منصة البيانات")
uploads = st.sidebar.file_uploader("ارفع ملف أو أكثر", type=["txt", "csv", "tsv", "xlsx", "xls", "parquet"], accept_multiple_files=True)
files = {}
for u in uploads or []:
    raw = u.getvalue()
    label = u.name if u.name not in files else f"{u.name} ({len(files) + 1})"
    files[label] = (raw, u.name, hashlib.md5(raw + u.name.encode()).hexdigest()[:12])
if not files and SAMPLE.exists():
    raw = SAMPLE.read_bytes()
    files["بيانات تجريبية (طلبيات)"] = (raw, SAMPLE.name, "sample" + hashlib.md5(raw).hexdigest()[:8])
if not files:
    st.title("🛠️ منصة هندسة وتحليل البيانات")
    st.info("ارفع ملف TXT أو CSV أو Excel أو Parquet من القائمة الجانبية باش نبدو.")
    st.stop()

active = st.sidebar.selectbox("الملف الحالي", list(files))
PAGES = ["1️⃣ الاستقبال", "2️⃣ الجودة", "3️⃣ التنظيف", "4️⃣ قواعد التحقق", "5️⃣ الاستكشاف والرسوم",
         "6️⃣ لوحة جاهزة", "7️⃣ مقارنة ملفين", "8️⃣ SQL", "9️⃣ التصدير والتخزين"]
page = st.sidebar.radio("المرحلة", PAGES)


def get(label):
    """البيانات بعد التنظيف لأي ملف مرفوع."""
    raw, name, fid = files[label]
    opts = json.dumps(ss.opts.get(fid, {}))
    raw_df, meta = load(raw, name, opts)
    if raw_df.empty:
        return raw_df, raw_df, meta, pd.DataFrame(), fid, (raw, name, opts)
    if fid not in ss.steps:
        ss.steps[fid] = suggested(raw, name, opts)[1]
    df, log = process(raw, name, opts, json.dumps(ss.steps[fid]))
    return df, raw_df, meta, log, fid, (raw, name, opts)


try:
    df, raw_df, meta, log, fid, src = get(active)
except Exception as e:
    st.error(f"ما قدرناش نقرو الملف: {e}")
    ss.opts.pop(files[active][2], None)
    st.stop()
rules = ss.rules.setdefault(fid, [])
steps = ss.steps.get(fid, [])

st.title(page[page.index(" ") + 1:])
st.caption(f"الملف: {active}  •  {len(df):,} صف  •  {df.shape[1]} عمود بعد التنظيف")
if len(log) and log["الحالة"].str.contains("❌").any():
    st.warning("فيه خطوة تنظيف فشلت. راجع السجل في صفحة التنظيف.")
if raw_df.empty and page != PAGES[0]:
    st.warning("ما فيه بيانات في الملف. راجع إعدادات القراءة في صفحة الاستقبال.")
    st.stop()


# ------------------------------------------------------------------ 1 الاستقبال
if page == PAGES[0]:
    a, b, c, d = st.columns(4)
    a.metric("الصفوف الخام", f"{len(raw_df):,}")
    b.metric("الأعمدة", raw_df.shape[1])
    c.metric("سطور مرفوضة", f"{len(meta['rejected']):,}")
    d.metric("الترميز", meta["encoding"] or "ملف منظم")
    for n in meta["notes"]:
        st.info(n)

    is_text = meta["sep"] is not None
    is_excel = src[1].lower().endswith(("xlsx", "xls"))
    with st.expander("⚙️ إعدادات القراءة (غيرها لو الجدول مش باين صح)", expanded=raw_df.shape[1] < 2):
        with st.form("read"):
            cur, new = ss.opts.get(fid, {}), {}
            SEPS = {None: "تلقائي", "\t": "Tab", ",": "فاصلة ,", ";": "فاصلة منقوطة ;", "|": "خط |", "،": "فاصلة عربية ،",
                    "spaces": "مسافتين أو أكثر", "fixed": "أعمدة بعرض ثابت", "none": "عمود واحد"}
            ENCS = [None, "utf-8", "cp1256", "utf-16", "iso8859_6", "cp720", "cp864"]
            x, y = st.columns(2)
            if is_text:
                new["sep"] = x.selectbox("الفاصل", list(SEPS), format_func=SEPS.get, index=list(SEPS).index(cur.get("sep")))
                new["encoding"] = y.selectbox("الترميز", ENCS, format_func=lambda v: v or "تلقائي", index=ENCS.index(cur.get("encoding")))
            if is_excel:
                sheets = en.excel_sheets(src[0])
                new["sheet"] = x.selectbox("الورقة", sheets, index=sheets.index(cur["sheet"]) if cur.get("sheet") in sheets else 0)
            new["header"] = x.checkbox("أول صف فيه أسماء الأعمدة", value=bool(meta["header"]))
            new["skip"] = int(y.number_input("سطور نتخطوها من فوق", 0, 100, int(meta["skip"])))
            if st.form_submit_button("إعادة القراءة"):
                ss.opts[fid] = new
                ss.steps.pop(fid, None)  # الأنواع تنقترح من جديد
                st.rerun()
    st.subheader("البيانات الخام")
    table(raw_df)
    if len(meta["rejected"]):
        st.subheader("السطور المرفوضة")
        st.caption("خاناتها أكثر من عدد الأعمدة، فعزلناها باش ما تخربش الجدول.")
        table(meta["rejected"])
        csv_button("تحميل المرفوض", meta["rejected"], "rejected.csv", "rej")

# ------------------------------------------------------------------ 2 الجودة
elif page == PAGES[1]:
    q, res = en.quality(df), en.run_rules(df, rules)
    a, b, c = st.columns(3)
    a.metric("اكتمال البيانات", f"{q['complete']:.1f}%", help="نسبة الخلايا اللي فيها قيمة")
    b.metric("صفوف غير مكررة", f"{q['unique']:.1f}%", help=f"{q['dups']:,} صف مكرر بالكامل")
    applied = [r for r in res if r["mask"] is not None]
    c.metric("قواعد سليمة", f"{sum(not r['failed'] for r in applied)} / {len(res)}" if res else "ما فيش قواعد")
    st.subheader("ملخص")
    st.markdown("\n".join(f"- {l}" for l in en.summary(df, res)))
    p = en.profile(df)
    st.subheader("فحص الأعمدة")
    table(p)
    miss = df.isna().sum()
    miss = miss[miss > 0].sort_values(ascending=False)[:20]
    if len(miss):
        st.subheader("القيم الناقصة لكل عمود")
        hbar(miss, "miss")
    st.subheader("القيم الشاذة")
    st.caption("قيم بعيدة عن أغلب البيانات (قاعدة 1.5×IQR). تستاهل مراجعة، ومش معناها غلط بالضرورة.")
    numeric = p.loc[p["قيم شاذة"] > 0, "العمود"].tolist()
    if numeric:
        col = st.selectbox("العمود", numeric)
        table(df[en.outlier_mask(df[col]).fillna(False).astype(bool)].sort_values(col, ascending=False))
    else:
        st.success("ما فيش قيم شاذة.")

# ------------------------------------------------------------------ 3 التنظيف
elif page == PAGES[2]:
    st.caption("كل تعديل يتسجل كخطوة. الملف الأصلي ما يتغيرش، وتقدر تحذف أي خطوة أو تعيد نفس الخطوات على ملف جديد.")
    st.subheader("سجل الخطوات")
    st.dataframe(log, hide_index=True, **WIDE)
    x, y, z = st.columns([2, 1, 1], vertical_alignment="bottom")
    which = x.selectbox("خطوة", range(len(steps)), format_func=lambda i: f"{i + 1}. {en.STEP_NAMES[steps[i]['op']]}") if steps else None
    if y.button("🗑️ حذف الخطوة", disabled=which is None, **WIDE):
        steps.pop(which)
        st.rerun()
    if z.button("↩️ رجوع للافتراضي", **WIDE):
        ss.steps.pop(fid)
        st.rerun()

    st.subheader("إضافة خطوة")
    op = st.selectbox("نوع الخطوة", list(en.STEP_NAMES), format_func=en.STEP_NAMES.get, index=list(en.STEP_NAMES).index("cast"))
    cols, new = list(df.columns), {"op": op}
    if op == "cast":
        hints, now = suggested(*src)[0], []
        TYPES = {"نص": "text", "عدد صحيح": "int", "رقم عشري": "number", "تاريخ (تلقائي)": "date"} | {f"تاريخ {f}": f"date:{f}" for f in en.DATE_FORMATS}
        names = {v: k for k, v in TYPES.items()}
        now = [en.kind(df[c]) for c in cols]
        ed = st.data_editor(pd.DataFrame({"العمود": cols, "النوع الحالي": [names[t] for t in now], "النوع الجديد": [names[t] for t in now],
                                          "ملاحظة": [hints.get(c, ("", ""))[1] for c in cols]}),
                            disabled=["العمود", "النوع الحالي", "ملاحظة"], hide_index=True, key=f"cast_{fid}_{len(steps)}",
                            column_config={"النوع الجديد": st.column_config.SelectboxColumn(options=list(TYPES), required=True)}, **WIDE)
        st.caption("%d يوم، %m شهر، %Y سنة. لو ترتيب اليوم والشهر غلط، احذف خطوة الأنواع وضيفها من جديد بالصيغة الصح.")
        new["types"] = {r["العمود"]: TYPES[r["النوع الجديد"]] for _, r in ed.iterrows() if r["النوع الجديد"] != r["النوع الحالي"]}
        ready = bool(new["types"])
    elif op == "dedupe":
        new["cols"] = st.multiselect("الأعمدة اللي تحدد التكرار (فاضي = الصف كامل)", cols)
        new["keep"] = st.radio("نخلو", ["first", "last"], format_func={"first": "الأول", "last": "الأخير"}.get, horizontal=True)
        ready = True
    elif op == "fill":
        new["col"] = st.selectbox("العمود", cols)
        HOW = {"value": "قيمة نكتبها", "mode": "القيمة الأكثر تكرار", "ffill": "القيمة اللي فوقها"}
        if en.kind(df[new["col"]]) in ("int", "number"):
            HOW |= {"median": "الوسيط", "mean": "المتوسط"}
        new["how"] = st.selectbox("الطريقة", list(HOW), format_func=HOW.get)
        ready = True
        if new["how"] == "value":
            new["value"] = st.text_input("القيمة")
            ready = bool(new["value"])
    elif op in ("drop_missing", "drop_cols", "mask"):
        new["cols"] = st.multiselect("الأعمدة", cols)
        if op == "mask":
            new["keep"] = int(st.number_input("كم خانة من الآخر نخلوها باينة", 0, 6, 3))
        ready = bool(new["cols"])
    elif op == "rename":
        new["col"], new["new"] = st.selectbox("العمود", cols), st.text_input("الاسم الجديد").strip()
        ready = bool(new["new"])
    elif op in ("replace", "unify_letters"):
        texts = en.cols_of(df, "text")
        new["col"] = st.selectbox("العمود", texts)
        ready = new["col"] is not None
        if op == "replace" and ready:
            vc = df[new["col"]].value_counts().head(1000)
            new["old"] = st.selectbox("القيمة الحالية", vc.index.tolist(), format_func=lambda v: f"{v} ({vc[v]:,})")
            new["new"] = st.text_input("القيمة الجديدة (فاضي = نمسحوها)")
            ready = new["old"] is not None
    elif op == "date_parts":
        new["col"] = st.selectbox("عمود التاريخ", en.cols_of(df, "date"))
        ready = new["col"] is not None
    else:
        ready = True
    if ready:
        _, prev = en.apply_steps(df, [new])
        st.info(f"المعاينة: {prev['النتيجة'].iloc[0]}")
        ready = "✅" in prev["الحالة"].iloc[0]
    if st.button("➕ تطبيق الخطوة", type="primary", disabled=not ready):
        steps.append(new)
        st.rerun()

    up = st.file_uploader("أو حمل وصفة جاهزة (recipe.json) من ملف سابق", type="json")
    if up and st.button("تطبيق الوصفة"):
        try:
            r = json.loads(up.getvalue().decode("utf-8"))
            assert all(s["op"] in en.STEP_NAMES for s in r["steps"]) and all(x["type"] in en.RULE_NAMES for x in r.get("rules", []))
            ss.steps[fid], ss.rules[fid] = r["steps"], r.get("rules", [])
            ss.opts[fid] = {k: v for k, v in r.get("read", {}).items() if k in ("sep", "encoding", "header", "skip", "sheet")}
            st.rerun()
        except Exception:
            st.error("الملف هذا مش وصفة صالحة.")
    st.subheader("النتيجة")
    table(df)

# ------------------------------------------------------------------ 4 القواعد
elif page == PAGES[3]:
    st.caption("حدد شن هي البيانات السليمة، والأداة تطلعلك كل صف مخالف.")
    x, y = st.columns(2)
    col = x.selectbox("العمود", df.columns)
    k = en.kind(df[col])
    allowed = [t for t in en.RULE_NAMES if not (t == "range" and k not in ("int", "number")) and not (t == "not_future" and k != "date")]
    t = y.selectbox("القاعدة", allowed, format_func=en.RULE_NAMES.get)
    new, ready = {"type": t, "col": col}, True
    if t == "range":
        s = df[col].dropna().astype("float64")
        new["min"] = x.number_input("الحد الأدنى", value=float(s.min()) if len(s) else 0.0)
        new["max"] = y.number_input("الحد الأعلى", value=float(s.max()) if len(s) else 0.0)
    elif t == "allowed":
        vals = df[col].map(en._cell)
        new["values"] = st.multiselect("القيم المسموحة", vals[vals != ""].value_counts().index.tolist()[:500])
        ready = bool(new["values"])
    elif t == "length":
        new["n"] = int(st.number_input("عدد الخانات", 1, 100, 12))
    elif t == "regex":
        new["pattern"] = st.text_input("النمط", placeholder=r"\d{12}")
        ready = bool(new["pattern"])
    if st.button("➕ إضافة القاعدة", type="primary", disabled=not ready or new in rules):
        rules.append(new)
        st.rerun()
    if rules:
        res = en.run_rules(df, rules)
        st.subheader("النتائج")
        st.dataframe(en.rules_table(res), hide_index=True, **WIDE)
        i = st.selectbox("قاعدة", range(len(rules)), format_func=lambda i: res[i]["label"])
        if st.button("🗑️ حذف القاعدة"):
            rules.pop(i)
            st.rerun()
        if res[i]["failed"]:
            st.subheader("الصفوف المخالفة")
            table(df[res[i]["mask"]])
            csv_button("تحميل المخالفات", df[res[i]["mask"]], "violations.csv", "viol")
    else:
        st.info("ما فيش قواعد لتوا. مثال: الرقم الوطني لازم ما يكونش فاضي، وما يتكررش، وطوله 12 خانة.")

# ------------------------------------------------------------------ 5 الاستكشاف
elif page == PAGES[4]:
    d = filters(df, "ex")
    st.caption(f"{len(d):,} صف بعد الفلترة")
    if d.empty:
        st.warning("ما فيش صفوف تطابق الفلاتر.")
        st.stop()
    AGG = {"count": "عدد الصفوف", "sum": "المجموع", "mean": "المتوسط", "median": "الوسيط", "min": "الأدنى", "max": "الأعلى", "nunique": "عدد القيم المختلفة"}
    nums = en.cols_of(d, "int", "number")
    t1, t2, t3 = st.tabs(["📊 رسم", "🧮 جدول محوري", "📋 البيانات"])

    def measure(where, key):
        a = where.selectbox("الحساب", list(AGG), format_func=AGG.get, key=f"{key}_agg")
        if a == "count":
            return a, None, "عدد الصفوف"
        c = where.selectbox("العمود المحسوب", list(d.columns) if a == "nunique" else nums, key=f"{key}_val")
        return a, c, f"{AGG[a]}: {c}"

    with t1:
        form = st.radio("نوع الرسم", ["أعمدة", "خط زمني", "توزيع رقم", "علاقة بين رقمين"], horizontal=True)
        a, b = st.columns(2)
        if form == "أعمدة":
            first = next((i for i, c in enumerate(d.columns) if en.kind(d[c]) == "text" and 2 <= d[c].nunique() <= 30), 0)
            g = a.selectbox("التجميع حسب", d.columns, index=first)
            n = a.slider("كم مجموعة نعرضو", 3, 30, 12)
            agg, val, lab = measure(b, "bar")
            if agg == "count" or val:
                x = d.assign(__g=top_groups(d[g], n))
                r = x.groupby("__g").size() if agg == "count" else x.groupby("__g")[val].agg(agg).dropna()
                r = r.astype(float).sort_values(ascending=False)
                r = pd.concat([r.drop(OTHER, errors="ignore"), r[r.index == OTHER]])
                hbar(r, "bar", lab, ",.0f" if agg in ("count", "nunique") else ",.2f")
        elif form == "خط زمني":
            dates = en.cols_of(d, "date")
            if dates:
                g = a.selectbox("عمود التاريخ", dates)
                FREQ = {"h": "ساعة", "D": "يوم", "W-SAT": "أسبوع", "MS": "شهر", "YS": "سنة"}
                span = (d[g].max() - d[g].min()).days
                f = a.selectbox("الفترة", list(FREQ), format_func=FREQ.get, index=1 if span < 90 else 3 if span < 3000 else 4)
                agg, val, lab = measure(b, "line")
                cats = [c for c in en.cols_of(d, "text") if 2 <= d[c].nunique() <= 200]
                split = pick(b, "تقسيم حسب", cats, None, "split")
                if agg == "count" or val:
                    x = d.dropna(subset=[g])
                    x = x.assign(__s=top_groups(x[split], 5) if split else lab)
                    grp = x.groupby(["__s", pd.Grouper(key=g, freq=f)], observed=True)
                    r = grp.size() if agg == "count" else grp[val].agg(agg)
                    r = r.unstack("__s")
                    if len(r):
                        r = r.reindex(pd.date_range(r.index.min(), r.index.max(), freq=f))
                    if agg in ("count", "sum", "nunique"):
                        r = r.astype(float).fillna(0)
                    order = [c for c in (x["__s"].value_counts().index) if c != OTHER] + ([OTHER] if OTHER in r else [])
                    long = r[order].astype(float).rename_axis("t").reset_index().melt("t", var_name="s", value_name="v")
                    fig = px.line(long, x="t", y="v", color="s", markers=len(r) <= 60, labels={"t": "", "v": lab, "s": ""},
                                  color_discrete_map={c: "#8a8a8a" if c == OTHER else PALETTE[i % 8] for i, c in enumerate(order)})
                    fig.update_layout(showlegend=bool(split), hovermode="x unified")
                    fig.update_yaxes(rangemode="tozero")
                    show(fig, "line")
                    st.caption("أول وآخر فترة ممكن تكون مش كاملة، فانخفاضها مش بالضرورة حقيقي.")
            else:
                st.info("ما فيش عمود تاريخ. حدد النوع من صفحة التنظيف.")
        elif form == "توزيع رقم":
            if nums:
                g = a.selectbox("العمود", nums)
                bins = b.slider("عدد الفئات", 5, 60, 25)
                fig = px.histogram(x=d[g].dropna().astype(float), nbins=bins, labels={"x": g})
                fig.update_traces(marker_color=PALETTE[0])
                fig.update_layout(yaxis_title="عدد الصفوف")
                show(fig, "hist")
            else:
                st.info("ما فيش أعمدة رقمية.")
        elif len(nums) >= 2:
            gx, gy = a.selectbox("الأفقي", nums), b.selectbox("العمودي", nums, index=1)
            x = pd.DataFrame({"x": d[gx].astype("float64"), "y": d[gy].astype("float64")}).dropna()
            part = x.sample(3000, random_state=1) if len(x) > 3000 else x
            fig = px.scatter(part, x="x", y="y", labels={"x": gx, "y": gy}, opacity=0.55)
            fig.update_traces(marker=dict(color=PALETTE[0], size=8))
            show(fig, "scatter")
            if len(x) > 2 and x["x"].nunique() > 1 and x["y"].nunique() > 1:
                st.caption(f"معامل الارتباط {x['x'].corr(x['y']):.2f} على {len(x):,} صف" + ("، والرسم عينة من 3,000" if len(x) > 3000 else "") + ". الارتباط مش دليل سبب.")
        else:
            st.info("نحتاجو عمودين رقميين على الأقل.")

    with t2:
        a, b = st.columns(2)
        idx = a.multiselect("الصفوف", d.columns, placeholder="اختار عمود أو أكثر")
        rest = [c for c in d.columns if c not in idx and d[c].nunique() <= 50]
        across = pick(a, "الأعمدة", rest, None, "pv_c")
        agg, val, lab = measure(b, "pv")
        if idx and (agg == "count" or val):
            keys = idx + ([across] if across else [])
            grp = d.groupby(keys, dropna=False)
            r = grp.size() if agg == "count" else grp[val].agg(agg)
            r = r.unstack(across) if across else r.rename(lab).to_frame()
            if agg == "count":
                r = r.fillna(0)
            r.columns = [en._cell(c) or "(فاضي)" for c in r.columns]
            r = r.reset_index()
            table(r)
            csv_button("تحميل الجدول", r, "pivot.csv", "pvdl")
        else:
            st.info("اختار عمود واحد على الأقل في الصفوف.")
    with t3:
        table(d)
        csv_button("تحميل البيانات المفلترة", d, "filtered.csv", "fdl")

# ------------------------------------------------------------------ 6 لوحات جاهزة
elif page == PAGES[5]:
    texts, nums, dates = en.cols_of(df, "text"), en.cols_of(df, "int", "number"), en.cols_of(df, "date")
    orders_like = guess(df.columns, "order", "طلب", "driver", "سائق")
    mode = st.radio("نوع البيانات", ["📦 طلبيات وتوصيل", "👥 موظفين"], horizontal=True, index=0 if orders_like else 1)

    if mode.startswith("📦"):
        with st.expander("ربط الأعمدة", expanded=not orders_like):
            a, b, c = st.columns(3)
            status = pick(a, "الحالة", texts, guess(texts, "status", "حالة"), "o1")
            fee = pick(a, "القيمة", nums, guess(nums, "fee", "amount", "price", "total", "قيمة", "رسوم", "مبلغ"), "o2")
            when = pick(b, "وقت الطلب", dates, guess(dates, "timestamp", "time", "date", "تاريخ"), "o3")
            driver = pick(b, "السائق", texts, guess(texts, "driver", "سائق", "مندوب"), "o4")
            lat = pick(c, "خط العرض", nums, guess(nums, "lat", "عرض"), "o5")
            lon = pick(c, "خط الطول", nums, guess(nums, "lon", "lng", "طول"), "o6")
            done = cancel = []
            if status:
                vals = df[status].dropna().unique().tolist()
                done = a.multiselect("حالات التسليم", vals, [v for v in vals if any(w in v.lower() for w in ("deliver", "تسليم", "مكتمل"))])
                cancel = a.multiselect("حالات الإلغاء", vals, [v for v in vals if any(w in v.lower() for w in ("cancel", "ملغ", "الغاء", "إلغاء"))])
        d = filters(df, "or")
        if d.empty:
            st.warning("ما فيش صفوف تطابق الفلاتر.")
            st.stop()
        m = st.columns(5)
        m[0].metric("الطلبيات", f"{len(d):,}")
        if status:
            m[1].metric("نسبة التسليم", f"{100 * d[status].isin(done).mean():.1f}%")
            m[2].metric("نسبة الإلغاء", f"{100 * d[status].isin(cancel).mean():.1f}%")
        if fee:
            m[3].metric("إجمالي القيمة", f"{d[fee].sum():,.0f}")
            if status:
                m[4].metric("قيمة المسلّم فقط", f"{d.loc[d[status].isin(done), fee].sum():,.0f}")
        a, b = st.columns(2)
        if when:
            t = d.dropna(subset=[when])
            with a:
                st.subheader("الطلبيات حسب اليوم")
                r = t.groupby(t[when].dt.normalize()).size()
                fig = px.line(x=r.index, y=r.to_numpy(), markers=True, labels={"x": "", "y": "الطلبيات"})
                fig.update_traces(line_color=PALETTE[0])
                fig.update_yaxes(rangemode="tozero")
                show(fig, "day", 320)
                st.caption("أول وآخر يوم ممكن يكونو مش كاملين.")
            with b:
                st.subheader("الطلبيات حسب الساعة")
                r = t.groupby(t[when].dt.hour).size().reindex(range(24), fill_value=0)
                fig = px.bar(x=r.index, y=r.to_numpy(), labels={"x": "الساعة", "y": "الطلبيات"})
                fig.update_traces(marker_color=PALETTE[0])
                show(fig, "hour", 320)
        if driver:
            st.subheader("أداء السائقين")
            g = d.groupby(driver)
            r = pd.DataFrame({"الطلبيات": g.size()})
            if status:
                r["التسليم %"] = (100 * d[status].isin(done).groupby(d[driver]).mean()).round(1)
                r["الإلغاء %"] = (100 * d[status].isin(cancel).groupby(d[driver]).mean()).round(1)
            if fee:
                r["القيمة"], r["متوسط القيمة"] = g[fee].sum().round(2), g[fee].mean().round(2)
            table(r.sort_values("الطلبيات", ascending=False).reset_index())
            st.caption("الفروق الصغيرة بين السائقين ممكن تكون صدفة، خصوصًا لما الطلبيات قليلة.")
        if lat and lon:
            pts = d[[lat, lon]].astype("float64").rename(columns={lat: "lat", lon: "lon"}).dropna()
            pts = pts[pts["lat"].between(-90, 90) & pts["lon"].between(-180, 180)]
            if len(pts) and st.checkbox("🗺️ عرض الخريطة (تحتاج إنترنت)"):
                st.map(pts.sample(min(len(pts), 3000), random_state=1), size=25, color="#257de099")
    else:
        with st.expander("ربط الأعمدة", expanded=not guess(df.columns, "إدارة", "ادارة", "قسم", "dep", "مرتب", "راتب")):
            a, b = st.columns(2)
            dept = pick(a, "الإدارة / القسم", texts, guess(texts, "إدارة", "ادارة", "الادار", "قسم", "وحدة", "dep", "unit", "section"), "e1")
            grade = pick(a, "الدرجة / الرتبة", df.columns, guess(df.columns, "درجة", "رتبة", "grade", "rank"), "e2")
            pay = pick(b, "المرتب", nums, guess(nums, "مرتب", "راتب", "salary", "صافي"), "e3")
            hired = pick(b, "تاريخ التعيين", dates, guess(dates, "تعيين", "مباشرة", "hire", "join"), "e4")
            ident = pick(a, "الرقم الوطني / الوظيفي", df.columns, guess(df.columns, "وطني", "وظيفي", "national", "employee_id", "رقم"), "e5")
            must = b.multiselect("أعمدة لازم تكون معبية", df.columns, [c for c in (ident, dept, grade, pay) if c])
        d = filters(df, "em")
        if d.empty:
            st.warning("ما فيش صفوف تطابق الفلاتر.")
            st.stop()
        lacking = d[d[must].isna().any(axis=1)] if must else d.iloc[:0]
        dup = d[d[ident].notna() & d[ident].duplicated(keep=False)] if ident else d.iloc[:0]
        m = st.columns(5)
        m[0].metric("السجلات", f"{len(d):,}")
        m[1].metric("سجلات ناقصة", f"{len(lacking):,}")
        m[2].metric("سجلات برقم مكرر", f"{len(dup):,}")
        if pay:
            m[3].metric("إجمالي المرتبات", f"{d[pay].sum():,.0f}")
            m[4].metric("وسيط المرتب", f"{d[pay].median():,.0f}" if d[pay].notna().any() else "—", help="القيمة اللي في النص، وما تتأثرش بالمرتبات العالية هلبا")
        a, b = st.columns(2)
        for where, col, title in ((a, dept, "حسب الإدارة"), (b, grade, "حسب الدرجة")):
            if col:
                with where:
                    st.subheader(title)
                    r = top_groups(d[col], 15).value_counts()
                    hbar(pd.concat([r.drop(OTHER, errors="ignore"), r[r.index == OTHER]]), f"em_{title}")
        if dept and pay:
            st.subheader("المرتبات حسب الإدارة")
            r = d.groupby(dept)[pay].agg(["count", "sum", "median", "min", "max"]).astype(float).round(2).reset_index()
            r.columns = [dept, "عدد المرتبات المسجلة", "المجموع", "الوسيط", "الأدنى", "الأعلى"]
            table(r.sort_values("المجموع", ascending=False))
        if hired and d[hired].notna().any():
            st.subheader("التعيينات حسب السنة")
            r = d[hired].dt.year.value_counts().sort_index()
            r = r.reindex(range(int(r.index.min()), int(r.index.max()) + 1), fill_value=0)
            fig = px.bar(x=r.index, y=r.to_numpy(), labels={"x": "السنة", "y": "العدد"})
            fig.update_traces(marker_color=PALETTE[0])
            show(fig, "hire", 320)
        if len(lacking):
            st.subheader("السجلات الناقصة")
            table(lacking)
            csv_button("تحميل السجلات الناقصة", lacking, "incomplete.csv", "lack")
        if len(dup):
            st.subheader("سجلات بنفس الرقم")
            table(dup.sort_values(ident))
            csv_button("تحميل المكرر", dup.sort_values(ident), "duplicates.csv", "dupdl")

# ------------------------------------------------------------------ 7 المقارنة
elif page == PAGES[6]:
    others = [f for f in files if f != active]
    if not others:
        st.info("ارفع ملفين أو أكثر من القائمة الجانبية. مثال: كشف الموظفين مع كشف الملفات، وتطلعلك الأداة من ليس له ملف.")
        st.stop()
    second = st.selectbox("الملف الثاني", others)
    try:
        df2 = get(second)[0]
    except Exception as e:
        st.error(f"ما قدرناش نقرو الملف الثاني: {e}")
        st.stop()
    if df2.empty:
        st.warning("الملف الثاني فاضي.")
        st.stop()
    a, b = st.columns(2)
    hint = lambda d: guess(d.columns, "وطني", "وظيفي", "_id", "رقم", "اسم", "name")
    ka = a.multiselect(f"عمود المطابقة في: {active}", df.columns, [hint(df)] if hint(df) else [], key=f"ka{fid}")
    kb = b.multiselect(f"عمود المطابقة في: {second}", df2.columns, [hint(df2)] if hint(df2) else [], key=f"kb{files[second][2]}")
    names = a.checkbox("توحيد كتابة الأسماء (أ/إ/ا، ة/ه، ى/ي، عبد الله/عبدالله)", True)
    zeros = b.checkbox("تجاهل الأصفار على اليسار", False)
    if not ka or len(ka) != len(kb):
        st.info("اختار نفس عدد الأعمدة من الملفين، وبنفس الترتيب.")
        st.stop()
    r = en.compare(df, df2, ka, kb, names, zeros)
    m = st.columns(3)
    m[0].metric("موجودين في الاثنين", f"{len(r['both']):,}")
    m[1].metric("في الأول بس", f"{len(r['only_a']):,}")
    m[2].metric("في الثاني بس", f"{len(r['only_b']):,}")
    if len(r["dup_a"]) or len(r["dup_b"]):
        st.warning(f"المفتاح مكرر في {len(r['dup_a']):,} صف من الأول و{len(r['dup_b']):,} من الثاني. لو تطابق بالاسم، ممكن يكونو أشخاص مختلفين بنفس الاسم. الرقم الوطني أدق.")
    if len(r["nokey_a"]) or len(r["nokey_b"]):
        st.warning(f"صفوف مفتاحها فاضي وما دخلتش في المقارنة: {len(r['nokey_a']):,} من الأول و{len(r['nokey_b']):,} من الثاني.")
    parts = [("في الأول بس", "only_a"), ("في الثاني بس", "only_b"), ("موجودين في الاثنين", "both"),
             ("مفتاح مكرر (الأول)", "dup_a"), ("مفتاح مكرر (الثاني)", "dup_b"), ("مفتاح فاضي (الأول)", "nokey_a"), ("مفتاح فاضي (الثاني)", "nokey_b")]
    for tab, (title, k) in zip(st.tabs([p[0] for p in parts]), parts):
        with tab:
            table(r[k])
            csv_button("تحميل", r[k], f"{k}.csv", f"cmp_{k}")
    st.subheader("أسماء متشابهة تحتاج مراجعة")
    st.caption("يقارن أول 300 قيمة ما لقاتش مطابق، ويقترح القريب منها لو أول كلمة نفسها. القرار النهائي ليك.")
    if st.button("🔍 دور على المتشابه"):
        near = en.near_matches(r)
        if near.empty:
            st.info("ما لقيناش أسماء متشابهة.")
        else:
            table(near)

# ------------------------------------------------------------------ 8 SQL
elif page == PAGES[7]:
    tables, legend = {}, []
    for i, f in enumerate(files, 1):
        try:
            t = df if f == active else get(f)[0]
        except Exception:
            continue
        if not t.empty:
            tables[f"t{i}"] = t
            legend.append(f"`t{i}` = {f}")
    me = f"t{list(files).index(active) + 1}"
    st.caption("  •  ".join(legend) + "  •  الاستعلام يشتغل على نسخة في الذاكرة، فما يغيرش ملفاتك.")
    st.caption('أسماء الأعمدة العربية أو اللي فيها مسافات تنكتب بين علامتين: "اسم العمود"')
    cat = next((c for c in en.cols_of(df, "text") if 2 <= df[c].nunique() <= 50), df.columns[0])
    q = st.text_area("SQL", f'SELECT "{cat}", count(*) AS n\nFROM {me}\nGROUP BY 1\nORDER BY n DESC', height=170, key=f"sql_{fid}")
    if st.button("▶️ تشغيل", type="primary"):
        try:
            ss.sql_out = (fid, en.run_query(tables, q))
        except Exception as e:
            ss.pop("sql_out", None)
            st.error(str(e))
    if ss.get("sql_out", ("",))[0] == fid:
        out = ss.sql_out[1]
        st.caption(f"{len(out):,} صف")
        table(out)
        csv_button("تحميل النتيجة", out, "query.csv", "sqldl")

# ------------------------------------------------------------------ 9 التصدير
else:
    st.subheader("تحميل ملف")
    KINDS = {"Excel كامل (بيانات، فحص، سجل)": "xlsx", "CSV": "csv", "Parquet": "parquet", "SQL": "sql"}
    a, b, c = st.columns(3)
    fmt = KINDS[a.selectbox("النوع", list(KINDS))]
    tname, dialect = "clean_data", "PostgreSQL"
    if fmt == "sql":
        dialect, tname = b.selectbox("قاعدة البيانات", list(en.SQL_TYPES)), c.text_input("اسم الجدول", tname)
    sig = (fid, src[2], fmt, tname, dialect, json.dumps(steps), json.dumps(rules))
    if st.button("⚙️ تجهيز الملف", type="primary"):
        try:
            with st.spinner("نجهزو في الملف..."):
                if fmt == "xlsx":
                    res = en.run_rules(df, rules)
                    sheets = {"البيانات": df, "الملخص": pd.DataFrame({"الملخص": en.summary(df, res)}), "فحص الأعمدة": en.profile(df), "سجل التنظيف": log}
                    if rules:
                        sheets["قواعد التحقق"] = en.rules_table(res)
                    data = en.to_excel(sheets)
                elif fmt == "csv":
                    data = df.to_csv(index=False).encode("utf-8-sig")
                elif fmt == "parquet":
                    data = df.to_parquet(index=False)
                else:
                    data = en.to_sql(df, tname, dialect).encode("utf-8")
            ss.export = (sig, data)
        except Exception as e:
            st.error(str(e))
    if ss.get("export", (None,))[0] == sig:
        st.download_button(f"📥 تحميل clean_data.{fmt}", ss.export[1], f"clean_data.{fmt}")

    st.divider()
    st.subheader("وصفة التنظيف")
    st.caption("تحفظ إعدادات القراءة والخطوات والقواعد. حملها في صفحة التنظيف على ملف جديد، أو شغلها من etl_run.py.")
    recipe = {"read": ss.opts.get(fid, {}), "steps": steps, "rules": rules}
    st.download_button("📥 تحميل recipe.json", json.dumps(recipe, ensure_ascii=False, indent=2).encode("utf-8"), "recipe.json")

    st.divider()
    st.subheader("المستودع المحلي (DuckDB)")
    st.caption(f"ينحفظ على جهازك في الملف {WAREHOUSE.name} جنب الأداة، من غير تشفير.")
    a, b, c = st.columns(3)
    tab = a.text_input("الجدول", "orders" if guess(df.columns, "order") else "my_table")
    MODES = {"replace": "استبدال الجدول", "append": "إضافة صفوف", "upsert": "تحديث حسب المفتاح"}
    how = b.selectbox("طريقة التحميل", list(MODES), format_func=MODES.get)
    key = c.selectbox("المفتاح", df.columns) if how == "upsert" else None
    if how == "replace":
        st.caption("⚠️ لو فيه جدول بنفس الاسم، بياناته القديمة حتنمسح.")
    if st.button("💾 حفظ في المستودع"):
        try:
            total = en.warehouse_save(WAREHOUSE, tab, df, how, key, active)
            st.success(f"تم. الجدول {tab} فيه توا {total:,} صف.")
        except Exception as e:
            st.error(f"ما تحفظش شي: {e}")
    if WAREHOUSE.exists():
        try:
            st.dataframe(en.warehouse_info(WAREHOUSE), hide_index=True, **WIDE)
        except Exception as e:
            st.caption(f"ما قدرناش نقرو سجل المستودع: {e}")
