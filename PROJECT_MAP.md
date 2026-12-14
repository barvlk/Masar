# 🗺️ خريطة مشروع مسار

هذي الخريطة توريك **وين كل ملف**، **وش وظيفته**، و**وش حالته**.
تتحدّث بعد كل خطوة نخلصها.

> 📊 **الإنجاز الحالي: 50%** · ✅ المرحلة 1 · ✅ المرحلة 2 (مع المراجعة) · ✅ إصلاح المراجعة الخارجية: 5 من 5 · الجاي: المرحلة 3 (بعد ما تقول "انتقل للمرحلة 3")

---

## 🏷️ معاني العلامات

| العلامة | المعنى |
|---|---|
| ✅ | **خلص**، ومختبر، وصار على GitHub |
| ⏳ | **الخطوة الجاية** |
| ⬜ | **لاحقًا**. المرحلة مكتوبة جنبه |
| 🔐 | ملف **أمني حساس**. أي تعديل فيه يحتاج انتباه |
| 🧪 | ملف **اختبارات** |
| 🚫 | **ما يرتفع على GitHub أبدًا**، لأنه في `.gitignore` |
| 📝 | ملف **توثيق**، تقراه أنت أو Claude |

---

## 🌳 شجرة المشروع

```
personal-tracker/
│
├── 📝 CLAUDE.md ............... ✅ قواعد المشروع ومراحله (دستور المشروع)
├── 📝 PROGRESS.md ............. ✅ وين وصلنا + كل قرار اتخذناه وليش
├── 📝 PROJECT_MAP.md .......... ✅ هذا الملف: خريطة المشروع
├── 📝 README.md ............... ✅ تعريف المشروع لزوار GitHub
├── 📝 IDEAS.md ................ ✅ أفكار مؤجلة (عشان ما تشتتنا)
├── requirements.txt ........... ✅ المكتبات: bcrypt, pytest, ruff, tzdata, pandas, matplotlib
├── pyproject.toml ............. ✅ إعدادات pytest و ruff + تثبيت الحزمة وأمر masar
├── .gitignore ................. ✅ قائمة الأشياء اللي ما ترتفع
├── .env.example ............... ✅ مثال لملف الأسرار (بدون أسرار حقيقية)
├── 🚫 .env .................... ⬜ الأسرار الحقيقية (المرحلة 4: مفتاح Claude API)
├── 🚫 venv/ ................... ✅ صندوق المكتبات الخاص بالمشروع
│
├── src/tracker/ ............... 📦 كود التطبيق كله هنا
│   ├── __init__.py ............ ✅ يخلي المجلد "حزمة" بايثون تقدر تستورد منها
│   ├── config.py .............. ✅ لوحة الإعدادات: المسارات وكل الأرقام الثابتة
│   ├── main.py ................ ✅ نقطة تشغيل البرنامج (أمر `masar`)
│   │
│   ├── auth/ .................. 🔐 الأمان والحسابات
│   │   ├── rules.py ........... ✅ 🔐 حارس البوابة: شروط اسم المستخدم وكلمة المرور
│   │   ├── passwords.py ....... ✅ 🔐 آلة البصمة: bcrypt hash + verify
│   │   ├── recovery.py ........ ✅ 🔐 رموز الاسترداد: توليد (secrets) + بصمة + بحث بوقت ثابت
│   │   └── accounts.py ........ ✅ 🔐 الاستقبال: إنشاء حساب، دخول، قفل، تغيير كلمة المرور،
│   │                                 استرداد، حذف الحساب نهائيًا
│   │
│   ├── core/ .................. 🧩 منطق التطبيق
│   │   ├── templates.py ....... ✅ كتالوج الأقسام الجاهزة (Study, Gym, Sleep...)
│   │   ├── validation.py ...... ✅ مفتش الجودة: يتحقق من القيم ويحوّلها
│   │   ├── categories.py ...... ✅ أقسام كل مستخدم (من القوالب أو خاصة) + الأرشفة والإرجاع
│   │   ├── entries.py ......... ✅ التسجيلات اليومية: إضافة، عرض، تعديل، حذف
│   │   ├── export.py .......... ✅ 🔐 تصدير كل بيانات المستخدم (التسجيلات والمكتبة) في ZIP + حماية من CSV Injection
│   │   └── resources.py ....... ✅ 🔐 مكتبة المصادر: إضافة، عرض مرتب، تقييم، حذف · روابط http(s) بس
│   │
│   ├── storage/ ............... 💾 الحفظ والقراءة
│   │   ├── file_storage.py .... ✅ 🔐 أمين المستودع: JSON و CSV و ZIP + حماية المسارات + حذف مجلد مستخدم
│   │   └── database.py ........ ⬜ قاعدة البيانات (المرحلة 3)
│   │
│   ├── algorithms/ ............ 🧠 الخوارزميات
│   │   ├── streaks.py ......... ✅ عداد الأيام المتتالية: السلسلة الحالية وأطول سلسلة
│   │   ├── stats.py ........... ✅ التجميع الأسبوعي (groupby)، الجدول العريض (pivot)، نسبة التغير
│   │   ├── correlation.py ..... ✅ الارتباط بين حقلين (r)، مع حد أدنى للأيام وهل النتيجة واضحة
│   │   ├── ranking.py ......... ✅ ترتيب المصادر: الأعلى تقييم، ثم العنوان، واللي بدون تقييم آخر شي
│   │   └── prediction.py ...... ⬜ توقع التقدم (المرحلة 4)
│   │
│   ├── analysis/ .............. 📊 التقارير والرسومات
│   │   ├── reports.py ......... ✅ التقرير الأسبوعي: بيانات (WeeklyReport) مو نص، تخدم التيرمنال والويب و Claude
│   │   └── charts.py .......... ✅ الرسومات: تطوّر حقل (خط) وتوزيع الوقت (أعمدة)، ترجع Figure مو ملف
│   │
│   ├── ai/ .................... 🤖 الذكاء الاصطناعي
│   │   └── weekly_summary.py .. ⬜ مراجعة أسبوعية من Claude (المرحلة 4)
│   │
│   └── ui/ .................... 🖥️ الواجهات
│       ├── cli.py ............. ✅ البداية + قائمة البداية + القائمة الرئيسية (توزّع على الشاشات)
│       ├── prompts.py ......... ✅ أدوات مشتركة: choose, ask_yes_no, ask_new_password
│       ├── entries_menu.py .... ✅ شاشات التسجيل وآخر التسجيلات
│       ├── categories_menu.py . ✅ شاشات إدارة الأقسام
│       ├── account_menu.py .... ✅ شاشات الحساب
│       ├── reports_menu.py .... ✅ التقرير الأسبوعي كنص، الرسومات PNG، الارتباط
│       ├── library_menu.py .... ✅ المكتبة: تصفح، إضافة، تقييم، حذف
│       ├── texts.py ........... ✅ كل نصوص الواجهة في مكان واحد (للترجمة)
│       ├── console.py ......... ✅ قناة الكلام مع المستخدم (ask / ask_secret / show)
│       └── web/ ............... ⬜ واجهة Streamlit (المرحلة 3)
│
├── tests/ ..................... 🧪 الاختبارات (نفس تقسيم src)
│   ├── conftest.py ............ ✅ 🧪 إعدادات مشتركة: bcrypt سريع + مجلد بيانات مؤقت
│   ├── test_config.py ......... ✅ 🧪
│   ├── auth/
│   │   ├── test_rules.py ...... ✅ 🧪
│   │   ├── test_passwords.py .. ✅ 🧪
│   │   ├── test_recovery.py ... ✅ 🧪
│   │   └── test_accounts.py ... ✅ 🧪
│   ├── algorithms/
│   │   ├── test_streaks.py .... ✅ 🧪
│   │   ├── test_stats.py ...... ✅ 🧪
│   │   ├── test_correlation.py  ✅ 🧪
│   │   └── test_ranking.py .... ✅ 🧪
│   ├── analysis/
│   │   ├── test_reports.py .... ✅ 🧪
│   │   └── test_charts.py ..... ✅ 🧪
│   ├── core/
│   │   ├── test_templates.py .. ✅ 🧪
│   │   ├── test_validation.py . ✅ 🧪
│   │   ├── test_categories.py . ✅ 🧪
│   │   ├── test_entries.py .... ✅ 🧪
│   │   ├── test_export.py ..... ✅ 🧪
│   │   └── test_resources.py .. ✅ 🧪
│   ├── storage/
│   │   └── test_file_storage.py ✅ 🧪
│   ├── ui/
│   │   ├── conftest.py ........ ✅ 🧪 fixture `ali` لاختبارات الواجهة
│   │   ├── test_cli.py ........ ✅ 🧪 جلسات كاملة بأجوبة جاهزة
│   │   ├── test_categories_menu.py ✅ 🧪
│   │   ├── test_reports_menu.py ✅ 🧪
│   │   └── test_library_menu.py ✅ 🧪
│   └── support/
│       └── cli_session.py ..... ✅ 🧪 FakeConsole و run_session وأرقام القوائم (مشتركة)
│
└── 🚫 data/ ................... بيانات المستخدمين (تنسوى لما تشغّل البرنامج)
    ├── users.json ............. 🔐 الحسابات: اسم + بصمة كلمة المرور + بصمات رموز الاسترداد + عداد المحاولات
    └── users/<username>/ ...... مجلد خاص لكل مستخدم
        ├── config.json ........ أقسامه (النشطة والمؤرشفة) + منطقته الزمنية
        └── entries.csv ........ تسجيلاته (Long Format)
```

---

## 🔗 مين يستخدم مين؟

الأسهم تعني "يعتمد على". **الطبقات العليا تستخدم السفلى، والعكس ما يصير أبدًا.**

```
              ┌──────────────────────────┐
              │   ui/cli.py  (الخطوة 9)    │   ← الواجهة: تسأل المستخدم وتعرض النتائج
              └────────────┬─────────────┘
                           ↓
   ┌───────────────────────┴───────────────────────┐
   │  auth/accounts.py          core/entries.py    │   ← المنطق: وش المسموح ووش لا
   │      ↓       ↓               ↓        ↓       │
   │  rules.py  passwords.py  categories  validation│
   │                              ↓                │
   │                          templates            │
   └───────────────────────┬───────────────────────┘
                           ↓
              ┌────────────┴─────────────┐
              │ storage/file_storage.py  │   ← الحفظ: الوحيد اللي يلمس الملفات
              └────────────┬─────────────┘
                           ↓
                     📁 data/ (ملفات)

          config.py ← الكل يقرأ منه الإعدادات
```

**ليش هذا مهم؟** في المرحلة 3 بنبدّل `file_storage.py` بقاعدة بيانات، وباقي الملفات **ما تتغيّر**. وبنبدّل `cli.py` بـ Streamlit، والمنطق **ما يتغيّر**.

---

## 🚶 رحلة تسجيلة وحدة (من الكيبورد إلى الملف)

لما تكتب "ذاكرت 45 دقيقة":

| # | الملف | وش يصير |
|---|---|---|
| 1 | `ui/cli.py` ✅ | يسألك: `duration (minutes):`، وأنت تكتب `45` |
| 2 | `core/entries.py` ✅ | `add_entry("ali", "Study", {"duration": "45"})` |
| 3 | `core/categories.py` ✅ | "عند ali قسم Study؟ إيه، وفيه حقل duration نوعه number" |
| 4 | `core/validation.py` ✅ | `"45"` رقم صحيح وموجب ← `45.0` |
| 5 | `core/entries.py` ✅ | يولّد `entry_id` عشوائي، ويحوّل `45.0` ← `"45"` |
| 6 | `storage/file_storage.py` ✅ | يتأكد إن المسار داخل مجلد ali، ويكتب `entries.csv` بأمان |

---

## 🔍 "أبي أعرف/أعدّل..." ← روح لـ

| تبي... | الملف |
|---|---|
| تغيّر طول كلمة المرور، أو مدة القفل، أو عدد المحاولات | [config.py](src/tracker/config.py) |
| تشوف كيف تنحفظ كلمة المرور | [passwords.py](src/tracker/auth/passwords.py) |
| تفهم حماية تسجيل الدخول (الرسالة العامة، هجوم التوقيت، القفل) | [accounts.py](src/tracker/auth/accounts.py) |
| تفهم ليش تغيير كلمة المرور يستخدم `login()` | [accounts.py](src/tracker/auth/accounts.py) (دالة `change_password`) |
| تفهم القفل المشترك بين الدخول والاسترداد | [accounts.py](src/tracker/auth/accounts.py) (دالة `_check_with_lockout`) |
| تفهم رموز الاسترداد وليش `secrets` مو `random` | [recovery.py](src/tracker/auth/recovery.py) |
| تضيف قالب جديد أو تغيّر حقول قالب | [templates.py](src/tracker/core/templates.py) |
| تغيّر وش يُقبل في الأرقام أو yes/no | [validation.py](src/tracker/core/validation.py) |
| تفهم حماية المسارات (Path Traversal) | [file_storage.py](src/tracker/storage/file_storage.py) (دالة `user_file`) |
| تفهم الأرشفة وليش ما نحذف الأقسام | [categories.py](src/tracker/core/categories.py) (دوال `archive_category` و `_set_archived`) |
| تفهم الحماية من CSV Injection (تحقق عند الإدخال، ونظّف عند الإخراج) | [export.py](src/tracker/core/export.py) (دالة `neutralize_cell`) |
| تفهم ليش نقبل روابط http(s) بس (`javascript:` و XSS) | [resources.py](src/tracker/core/resources.py) (دالة `validate_url`) |
| تفهم ليش نحذف المجلد قبل الحساب | [accounts.py](src/tracker/auth/accounts.py) (دالة `delete_account`) |
| تفهم الحفظ الآمن (ملف مؤقت ثم `os.replace`) | [file_storage.py](src/tracker/storage/file_storage.py) (دالة `_atomic_write`) |
| تعرف ليش اتخذنا قرار معيّن | [PROGRESS.md](PROGRESS.md) (قسم Design decisions) |
| تشغّل البرنامج | `masar` في التيرمنال، بعد ما تفعّل الـ venv |
| تغيّر أي نص يظهر في التيرمنال | [texts.py](src/tracker/ui/texts.py) |
| تفهم كيف نختبر الواجهة بدون ما أحد يكتب | [console.py](src/tracker/ui/console.py) و [cli_session.py](tests/support/cli_session.py) |
| تشغّل الاختبارات | `python -m pytest` في التيرمنال، بعد ما تفعّل الـ venv |
| تفحص ترتيب الكود | `ruff check .` و `ruff format .` |

---

## ✅ كل ملف ومين يختبره

| ملف الكود | ملف الاختبار | عدد الاختبارات |
|---|---|---|
| `config.py` | `tests/test_config.py` | 8 |
| `auth/rules.py` | `tests/auth/test_rules.py` | 28 |
| `auth/passwords.py` | `tests/auth/test_passwords.py` | 12 |
| `auth/recovery.py` | `tests/auth/test_recovery.py` | 11 |
| `auth/accounts.py` | `tests/auth/test_accounts.py` | 56 |
| `core/templates.py` | `tests/core/test_templates.py` | 28 |
| `core/validation.py` | `tests/core/test_validation.py` | 75 |
| `core/categories.py` | `tests/core/test_categories.py` | 41 |
| `core/entries.py` | `tests/core/test_entries.py` | 29 |
| `core/export.py` | `tests/core/test_export.py` | 23 |
| `core/resources.py` | `tests/core/test_resources.py` | 62 |
| `storage/file_storage.py` | `tests/storage/test_file_storage.py` | 50 |
| `ui/` (كل الشاشات) + `main.py` | `tests/ui/test_cli.py` | 18 |
| `ui/reports_menu.py` | `tests/ui/test_reports_menu.py` | 19 |
| `ui/library_menu.py` | `tests/ui/test_library_menu.py` | 15 |
| `ui/categories_menu.py` | `tests/ui/test_categories_menu.py` | 6 |
| `algorithms/streaks.py` | `tests/algorithms/test_streaks.py` | 23 |
| `algorithms/stats.py` | `tests/algorithms/test_stats.py` | 31 |
| `algorithms/correlation.py` | `tests/algorithms/test_correlation.py` | 26 |
| `algorithms/ranking.py` | `tests/algorithms/test_ranking.py` | 12 |
| `analysis/reports.py` | `tests/analysis/test_reports.py` | 26 |
| `analysis/charts.py` | `tests/analysis/test_charts.py` | 35 |
| **المجموع** | | **634** |
