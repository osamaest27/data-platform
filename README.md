<div dir="rtl">

# منصة البيانات

أداة عربية لهندسة وتحليل البيانات. ترفع ملفاً غير مرتب، فتقرأه وتفحصه وتنظفه وتتحقق منه، وتطلعه جاهزاً.

![لوحة جاهزة](screenshots/dashboard.png)

## شن تدير

| المرحلة | الفائدة |
|---|---|
| الاستقبال | يقرأ TXT و CSV و Excel و Parquet، ويكتشف الترميز والفاصل بنفسه، ويعزل السطور المعطوبة بدل ما تضيع |
| الجودة | نسبة الاكتمال والتكرار والقيم الشاذة وفحص لكل عمود |
| التنظيف | كل تعديل يتسجل كخطوة تقدر تحذفها أو تعيدها، والملف الأصلي ما يتغيرش |
| قواعد التحقق | تحدد شروط البيانات السليمة، والأداة تطلع كل صف مخالف |
| الاستكشاف واللوحات | رسوم وجداول محورية ولوحات جاهزة للطلبيات والموظفين |
| مقارنة ملفين | يطابق الأسماء العربية حتى لو اختلفت الهمزات والتاء المربوطة |
| SQL | استعلامات DuckDB على الملفات المرفوعة |
| التصدير | Excel و CSV و Parquet و SQL، أو التخزين في DuckDB |

## التشغيل

</div>

```bash
pip install -r requirements.txt
python -m streamlit run app_v2.py
```

<div dir="rtl">

على ويندوز شغّل `run_app.bat`. الأداة تفتح على بيانات طلبيات وهمية (`processed_fact_orders.csv`) لين ترفع ملفك.

إعادة نفس التنظيف على ملف جديد بدون واجهة:

</div>

```bash
python etl_run.py new_file.csv recipe.json -o clean.csv
```

<div dir="rtl">

الاختبارات:

</div>

```bash
python test_engine.py
```

| | |
|---|---|
| ![الجودة](screenshots/quality.png) | ![التنظيف](screenshots/clean.png) |
| ![الاستكشاف](screenshots/explore.png) | ![الاستقبال](screenshots/intake.png) |

Python, Streamlit, pandas, DuckDB, Plotly
