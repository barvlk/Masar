"""Every word the web interface shows, in Arabic and English, all in one place (i18n).

Each text has a KEY ("nav.today") and its two translations side by side, so a missing
translation is easy to spot (and tests/ui/web/test_labels.py checks it anyway).
Templates write {{ t("nav.today") }}; Python code calls t("nav.today", lang).

What is NOT translated: what the user typed (a category they named, a note). It is
shown exactly as written, in any language.

Data never depends on the language: categories and fields are saved under stable
English keys ("Study", "duration"); only what is SHOWN changes.
"""

import re

from tracker import config
from tracker.auth import accounts, rules
from tracker.core import categories, friends, profile, resources, templates, units, validation
from tracker.core.templates import Field


def ltr(text: str) -> str:
    """Wrap left-to-right text (a link, an email) so an Arabic sentence can't scramble it.

    Inside right-to-left text, "http:// أو https://" can come out in a jumbled order
    (the bidi algorithm moves the ":" and "/" around). U+2066 (LEFT-TO-RIGHT ISOLATE)
    ... U+2069 (POP DIRECTIONAL ISOLATE) do what <bdi dir="ltr"> does in HTML, but
    inside the text itself: no HTML in a label means no |safe in a template.
    """
    return f"\u2066{text}\u2069"


LANGUAGES = ("ar", "en")
DEFAULT_LANGUAGE = "ar"
DIRECTIONS = {"ar": "rtl", "en": "ltr"}  # Arabic reads right to left

# key: (Arabic, English). {name}-style placeholders are filled by t(..., name=...).
TEXTS: dict[str, tuple[str, str]] = {
    # ---- general ----
    "app.name": ("مسار", "Masar"),
    "save": ("حفظ", "Save"),
    "saved": ("انحفظ", "Saved"),
    "close": ("إغلاق", "Close"),
    "cancel": ("إلغاء", "Cancel"),
    "undo": ("تراجع", "Undo"),
    "yes": ("نعم", "Yes"),
    "no": ("لا", "No"),
    "logout": ("خروج", "Log out"),
    "logout.full": ("تسجيل خروج", "Log out"),
    # ---- navigation ----
    "nav.label": ("القائمة الرئيسية", "Main menu"),
    "nav.today": ("اليوم", "Today"),
    "nav.categories": ("مساراتي", "My paths"),
    "nav.library": ("المكتبة", "Library"),
    "nav.reports": ("التقارير", "Reports"),
    "nav.friends": ("الأصحاب", "Friends"),
    "nav.settings": ("الإعدادات", "Settings"),
    "nav.soon": ("قريبًا", "Soon"),
    # ---- friends page ----
    "friends.title": ("الأصحاب", "Friends"),
    "friends.lead": (
        "أصحابك ما يشوفون شي من بياناتك إلا اللي تشاركه بنفسك.",
        "Friends see nothing of your data except what you choose to share.",
    ),
    "friends.add": ("أضف صاحب", "Add a friend"),
    "friends.username": ("اسم المستخدم حق صاحبك", "Their username"),
    "friends.hint": (
        "هو الاسم اللي يدخل فيه الموقع. اسمك أنت تلقاه في",
        "The name they log in with. You can find yours in",
    ),
    "friends.hint_link": ("الإعدادات", "Settings"),
    "friends.send": ("أرسل الطلب", "Send request"),
    # The same sentence whether the name exists or not (see core/friends.py).
    "friends.sent": (
        "إذا فيه حساب باسم {name}، بيوصله طلبك.",
        "If {name} has an account, they will get your request.",
    ),
    "friends.name_missing": ("اكتب اسم المستخدم حق صاحبك.", "Type your friend's username."),
    "friends.too_many": (
        "أرسلت طلبات كثيرة. جرّب بعد ساعة.",
        "You sent many requests. Try again in an hour.",
    ),
    "friends.requests": ("طلبات جاتك", "Requests for you"),
    "friends.accept": ("قبول", "Accept"),
    "friends.accept_aria": ("اقبل طلب {name}", "Accept {name}'s request"),
    "friends.decline": ("رفض", "Decline"),
    "friends.decline_aria": ("ارفض طلب {name}", "Decline {name}'s request"),
    "friends.declined": ("انرفض الطلب", "Request declined"),
    "friends.added": ("انضاف {name} لأصحابك", "{name} is now your friend"),
    "friends.mine": ("أصحابك", "Your friends"),
    "friends.empty": ("ما عندك أصحاب هنا للحين.", "No friends here yet."),
    "friends.empty_text": (
        "اطلب من صاحبك اسم المستخدم حقه، وأرسل له طلب.",
        "Ask a friend for their username, and send them a request.",
    ),
    "friends.remove": ("احذف", "Remove"),
    "friends.remove_aria": ("احذف {name} من أصحابك", "Remove {name} from your friends"),
    "friends.remove_confirm": (
        "تحذف {name} من أصحابك؟ بتوقف كل مشاركة بينكم.",
        "Remove {name} from your friends? Everything shared between you stops.",
    ),
    "friends.removed": ("انحذف {name} من أصحابك", "{name} was removed from your friends"),
    "friends.open": ("المشاركة", "Sharing"),
    "friends.open_aria": ("المشاركة مع {name}", "Sharing with {name}"),
    # ---- one friend's page (sharing) ----
    "sharing.back": ("ارجع للأصحاب", "Back to friends"),
    "sharing.mine": ("اللي تشاركه أنت", "What you share"),
    "sharing.mine_text": (
        "اللي يطلع عند {name} من المسار اللي تشاركه: العنوان والرابط والنوع والمادة وتقييمك. "
        "ملاحظاتك وتسجيلاتك وأهدافك ما تطلع أبدًا.",
        "For a path you share, {name} sees: title, link, kind, subject and your rating. "
        "Your notes, entries and goals are never shown.",
    ),
    "sharing.no_paths": ("ما عندك مسارات للحين.", "You have no paths yet."),
    "sharing.on": ("مشارك", "Shared"),
    "sharing.share": ("شارك", "Share"),
    "sharing.share_aria": ("شارك مصادر {path}", "Share the resources of {path}"),
    "sharing.stop": ("أوقف المشاركة", "Stop sharing"),
    "sharing.stop_aria": ("أوقف مشاركة {path}", "Stop sharing {path}"),
    "sharing.started": ("صارت مصادر {path} تطلع عند {name}", "{name} can now see your {path}"),
    "sharing.stopped": ("وقفت مشاركة {path} مع {name}", "{name} no longer sees your {path}"),
    "sharing.theirs": ("اللي ينشارك معك", "Shared with you"),
    "sharing.nothing": ("ما فيه شي مشارك معك للحين.", "Nothing is shared with you yet."),
    "sharing.empty_path": ("المسار ما فيه مصادر للحين.", "No resources in this path yet."),
    # ---- reports page (R1: the weekly summary) ----
    "reports.title": ("التقارير", "Reports"),
    "reports.lead": (
        "كيف كان أسبوعك، مقارنة بالأسبوع اللي قبله.",
        "How your week went, compared with the week before.",
    ),
    "reports.no_older": ("ما فيه أسابيع قبل هذا", "No earlier weeks"),
    "reports.previous": ("الأسبوع اللي قبله", "Previous week"),
    "reports.next": ("الأسبوع اللي بعده", "Next week"),
    "reports.so_far": ("هذا الأسبوع، للحين", "This week, so far"),
    "reports.so_far_note": (
        "الأسبوع ما خلص، فالأرقام والمقارنة بتتغير.",
        "The week isn't over: the numbers and the comparison will change.",
    ),
    "reports.days": ("{days} من {total} أيام", "{days} of {total} days"),
    "reports.per_day": ("تقريبًا {value} باليوم", "about {value} a day"),
    "reports.out_of_5": ("{value} من 5", "{value} out of 5"),
    "reports.yes_share": ("{percent}% من الأيام", "{percent}% of days"),
    "reports.nothing": ("ما سجلت", "Nothing logged"),
    "reports.no_compare": ("ما فيه أسبوع قبله للمقارنة", "Nothing to compare with"),
    "reports.same": ("نفس الأسبوع اللي قبله تقريبًا", "About the same as last week"),
    "reports.change_aria": ("التغير عن الأسبوع اللي قبله", "Change from last week"),
    "reports.empty_week": ("ما سجلت في هذا المسار هالأسبوع.", "Nothing logged here this week."),
    "reports.day_goal": ("وصلت هدفك {days} من {total}", "Goal reached on {days} of {total}"),
    "reports.day_goal_none": (
        "ما وصلت هدفك اليومي هالأسبوع",
        "Daily goal not reached this week",
    ),
    "reports.week_goal": ("هدف الأسبوع: {done} من {goal}", "Weekly goal: {done} of {goal}"),
    "reports.week_goal_reached": (
        "وصلت هدف الأسبوع: {done} من {goal} ✓",
        "Weekly goal reached: {done} of {goal} ✓",
    ),
    "reports.streak": (
        "السلسلة الآن: {current} · الأطول: {longest}",
        "Streak now: {current} · longest: {longest}",
    ),
    # ---- where the time went (R3) ----
    "split.title": ("وين راح وقتك", "Where your time went"),
    "split.lead": (
        "الوقت اللي سجلته في كل مسار هالأسبوع: {total}.",
        "The time you logged in each path this week: {total}.",
    ),
    "split.row": ("{time} · {percent}", "{time} · {percent}"),
    # ---- the link between two fields (R4) ----
    "link.title": ("العلاقة بين حقلين", "Link between two fields"),
    "link.lead": (
        "هل يمشون مع بعض؟ مثلًا: لما تنام أكثر، هل يصير تركيزك أحسن؟",
        "Do they move together? Like: when you sleep more, is your focus better?",
    ),
    "link.first": ("الحقل الأول", "First field"),
    "link.second": ("الحقل الثاني", "Second field"),
    "link.and": ("مع", "with"),
    "link.same": ("اختر حقلين مختلفين عشان نقارن بينهم.", "Pick two different fields to compare."),
    "link.few": (
        "نحتاج {need} يوم سجلت فيها الحقلين مع بعض، وعندك للحين {have}.",
        "We need {need} days with both fields logged; you have {have} so far.",
    ),
    "link.flat": (
        "واحد من الحقلين نفس الرقم كل يوم، فما فيه شي نقارنه.",
        "One of the fields is the same every day, so there is nothing to compare.",
    ),
    "link.none": ("ما فيه علاقة واضحة بين {x} و{y}.", "No clear link between {x} and {y}."),
    "link.together": (
        "علاقة {size}: لما يزيد {x}، يزيد {y} غالبًا.",
        "A {size} link: when {x} goes up, {y} tends to go up too.",
    ),
    "link.opposite": (
        "علاقة {size} عكسية: لما يزيد {x}، يقل {y} غالبًا.",
        "A {size} opposite link: when {x} goes up, {y} tends to go down.",
    ),
    "link.strong": ("قوية", "strong"),
    "link.moderate": ("متوسطة", "moderate"),
    "link.weak": ("ضعيفة", "weak"),
    "link.detail": (
        "r = {r}، من {days} يوم سجلت فيها الحقلين.",
        "r = {r}, from {days} days with both fields.",
    ),
    "link.luck": (
        "على هالعدد من الأيام ممكن تكون صدفة. كمّل تسجيل وتتضح أكثر.",
        "With this many days it could be luck. Keep logging and it will get clearer.",
    ),
    "link.not_cause": (
        "العلاقة ما تعني إن واحد يسبب الثاني: ممكن شي ثالث يأثر على الاثنين.",
        "A link doesn't mean one causes the other: a third thing may affect both.",
    ),
    "link.dot": ("{day}: {x} {x_value}، {y} {y_value}", "{day}: {x} {x_value}, {y} {y_value}"),
    "link.chart_aria": (
        "نقطة لكل يوم: {x} أفقيًا و{y} عموديًا",
        "One dot per day: {x} across, {y} up",
    ),
    # ---- the trend chart (R2) ----
    "trend.title": ("تطوّر الأسابيع", "Week by week"),
    "trend.lead": ("آخر 12 أسبوع لحقل واحد تختاره.", "The last 12 weeks of one field you pick."),
    "trend.pick": ("الحقل", "Field"),
    "trend.show": ("اعرض", "Show"),
    "trend.week_of": ("أسبوع {day}", "Week of {day}"),
    "trend.goal": ("الهدف {goal}", "Goal {goal}"),
    "trend.scale_caption": ("متوسط التقييم من 5", "Average rating, out of 5"),
    "trend.unit": ("الوحدة: {unit}", "Unit: {unit}"),
    "trend.empty": ("لا يوجد تقرير", "No report yet"),
    "trend.empty_text": (
        "ما سجلت في هذا الحقل شي في آخر 12 أسبوع.",
        "Nothing was logged in this field in the last 12 weeks.",
    ),
    "trend.table": ("اعرض الأرقام", "Show the numbers"),
    "trend.week": ("الأسبوع", "Week"),
    "trend.value": ("الرقم", "Value"),
    "trend.chart_aria": ("{title}، آخر 12 أسبوع", "{title}, the last 12 weeks"),
    "reports.no_paths": (
        "ما عندك مسارات للحين. أضف مسار وسجّل فيه، وبعدها يطلع تقريرك هنا.",
        "You have no paths yet. Add one and log in it, and your report shows up here.",
    ),
    # ---- today ----
    "today.title": ("اليوم", "Today"),
    "today.page_title": ("نظام التصميم", "Design system"),
    "welcome.title": ("أهلًا {name}!", "Welcome, {name}!"),
    "welcome.text": (
        "هذا مسارك. ابدأ بأول تسجيل، وكل يوم تسجّل فيه يطوّل خطّك.",
        "This is your path. Log your first entry: every day you log makes it longer.",
    ),
    "quote.next": ("اقتباس جديد", "New quote"),
    "week.title": ("أسبوعك", "Your week"),
    "entries.open_aria": (
        "تسجيلات اليوم في {name}: {summary}",
        "Today's entries in {name}: {summary}",
    ),
    "week.count": ("{done} من {total} أيام", "{done} of {total} days"),
    "week.aria": (
        "سجّلت {days} من {total} هذا الأسبوع",
        "Logged {days} of {total} this week",
    ),
    "today.my_categories": ("مساراتي", "My paths"),
    "today.streak": ("سلسلة {days}", "Streak: {days}"),
    "today.empty_text": (
        "أضف أول مسار، وابدأ تسجّل يومك بضغطتين.",
        "Add your first path and start logging your day in two taps.",
    ),
    "quicklog.aria": ("تسجيل سريع", "Quick log"),
    "quicklog.button": ("تسجيل: {name}", "Log: {name}"),
    "quicklog.other": ("رقم آخر", "Other number"),
    "quicklog.other_placeholder": ("اكتب الرقم", "Type the number"),
    "quicklog.more": ("تفاصيل أكثر", "More details"),
    "quicklog.nothing_today": ("ما سجّلت اليوم", "Nothing logged today"),
    "quicklog.today": ("اليوم: {value}", "Today: {value}"),
    "quicklog.times": ("سجّلت {times}", "Logged {times}"),
    "week.stat": ("الأسبوع: {value}", "This week: {value}"),
    "week.stat_labeled": ("الأسبوع، {label}: {amount}", "This week, {label}: {amount}"),
    "week.stat_days": ("الأسبوع: {days}", "This week: {days}"),
    "quicklog.today_labeled": ("اليوم، {label}: {amount}", "Today, {label}: {amount}"),
    "quicklog.need_value": (
        "اختر قيمة أو عبّ حقل واحد على الأقل.",
        "Pick a value or fill in at least one field.",
    ),
    "quicklog.edit_title": ("تعديل: {name}", "Edit: {name}"),
    "goal.progress": ("{done} من {goal}", "{done} of {goal}"),
    "goal.progress_week": ("{done} من {goal} هالأسبوع", "{done} of {goal} this week"),
    "goal.reached": ("حققت هدف اليوم", "Goal reached"),
    "goal.reached_week": ("حققت هدف الأسبوع", "Weekly goal reached"),
    "goal.set_hint": ("حدد هدف", "Set a goal"),
    "goal.daily": ("الهدف", "Goal"),
    "goal.daily_value": ("الهدف: {goal} {per}", "Goal: {goal} {per}"),
    "goal.none": ("بدون هدف", "No goal"),
    "goal.period": ("كل", "Every"),
    "goal.period.day": ("يوم", "day"),
    "goal.period.week": ("أسبوع", "week"),
    "goal.field": ("يحسب", "Counts"),
    "goal.per_week": ("بالأسبوع", "per week"),
    "goal.edit": ("تعديل الهدف", "Edit goal"),
    "goal.add": ("حدد هدف", "Set a goal"),
    "goal.remove": ("شيل الهدف", "Remove goal"),
    "goal.per_day": ("باليوم", "per day"),
    "goal.over_limit": (
        "هدفك الحالي أكبر من الحد ({maximum} {unit} {per}). يبقى مثل ما هو لين تعدّله.",
        "Your goal is above the limit ({maximum} {unit} {per}). It stays until you change it.",
    ),
    "quicklog.sleep_hint": (
        "سجّل نومك بيوم صحيانك: نوم ليلة الخميس ينحسب ليوم الجمعة.",
        "Log your sleep on the day you woke up: Thursday night counts for Friday.",
    ),
    "goal.form_title": ("الهدف: {name}", "Goal: {name}"),
    "goal.explain": (
        "كم تبي توصل كل يوم أو كل أسبوع؟ التطبيق يجمع تسجيلاتك ويقول لك إذا حققته.",
        "How much do you want each day, or each week? Your entries are added up for you.",
    ),
    "goal.saved": ("انحفظ الهدف", "Goal saved"),
    "goal.removed": ("انشال الهدف", "Goal removed"),
    "entries.title": ("تسجيلات اليوم: {name}", "Today's entries: {name}"),
    "entries.open": ("تسجيلات اليوم", "Today's entries"),
    "entries.none": ("ما فيه تسجيلات اليوم.", "No entries today."),
    "entries.log_now": ("سجّل الحين", "Log now"),
    "entries.edit": ("تعديل", "Edit"),
    "entries.delete": ("حذف", "Delete"),
    "entries.delete_confirm": (
        "تحذف هذا التسجيل؟ ما تقدر ترجّعه.",
        "Delete this entry? This can't be undone.",
    ),
    "entries.deleted": ("انحذف التسجيل", "Entry deleted"),
    "entries.updated": ("انحفظ التعديل", "Changes saved"),
    "entries.undone": ("اتلغى التسجيل", "Entry undone"),
    "entries.back": ("رجوع", "Back"),
    "quicklog.bad_value": ("قيمة غير صحيحة في: {field}", "Invalid value in: {field}"),
    # The allowed range, so the user knows what to type instead (limits: core/units.py).
    "quicklog.number_range": (
        "{field}: اكتب رقم من 0 إلى {maximum} {unit}",
        "{field}: enter a number from 0 to {maximum} {unit}",
    ),
    # Time units: 0 is refused (0 minutes would still count the day in the streak).
    "quicklog.number_range_positive": (
        "{field}: اكتب رقم أكبر من 0 وحتى {maximum} {unit}",
        "{field}: enter a number above 0, up to {maximum} {unit}",
    ),
    # The hint inside an empty number box.
    "quicklog.range_hint": ("0 – {maximum}", "0 – {maximum}"),
    "quicklog.range_hint_positive": ("أكبر من 0 وحتى {maximum}", "above 0, up to {maximum}"),
    "quicklog.scale_range": (
        "{field}: اختر رقم من {low} إلى {high}",
        "{field}: choose a number from {low} to {high}",
    ),
    "quicklog.text_too_long": (
        "{field}: النص بحد أقصى {maximum} حرف",
        "{field}: at most {maximum} characters",
    ),
    "quicklog.daily_total": (
        "مجموع {field} في هذا اليوم بيصير {total} {unit}، واليوم ما يتحمل أكثر من {maximum}"
        " (مسجّل قبل: {already})",
        "{field} for this day would add up to {total} {unit}, but a day holds at most"
        " {maximum} (already logged: {already})",
    ),
    "goal.range": (
        "الهدف لازم يكون أكبر من 0 وبحد أقصى {maximum} {unit} {per}",
        "The goal must be above 0 and at most {maximum} {unit} {per}",
    ),
    "buttons.title": ("الأزرار", "Buttons"),
    "buttons.new_category": ("مسار جديد", "New path"),
    "buttons.search": ("بحث", "Search"),
    "buttons.disabled": ("معطّل", "Disabled"),
    # ---- settings ----
    "settings.title": ("الإعدادات", "Settings"),
    "settings.look": ("المظهر", "Appearance"),
    "settings.theme": ("الوضع", "Theme"),
    "settings.theme.system": ("تلقائي", "Automatic"),
    "settings.theme.dark": ("ليلي", "Dark"),
    "settings.theme.light": ("نهاري", "Light"),
    "settings.theme.light_aria": ("الوضع النهاري", "Light theme"),
    "settings.theme.dark_aria": ("الوضع الليلي", "Dark theme"),
    "settings.font": ("حجم الخط", "Text size"),
    "settings.font.small": ("صغير", "Small"),
    "settings.font.medium": ("وسط", "Medium"),
    "settings.font.large": ("كبير", "Large"),
    "settings.language": ("اللغة", "Language"),
    "settings.unsaved": ("عندك تغييرات ما انحفظت", "You have unsaved changes"),
    "settings.unsaved_leave": (
        "لو طلعت الحين، تضيع التغييرات اللي سويتها في المظهر.",
        "If you leave now, your changes to the look are lost.",
    ),
    "settings.save_and_go": ("احفظ وكمّل", "Save and go"),
    "settings.discard_and_go": ("تجاهل وكمّل", "Discard and go"),
    "settings.stay": ("ارجع", "Stay"),
    "settings.account": ("الحساب", "Account"),
    "password.change": ("تغيير كلمة المرور", "Change password"),
    "password.current_missing": ("اكتب كلمة المرور الحالية.", "Type your current password."),
    "password.current": ("كلمة المرور الحالية", "Current password"),
    "password.new": ("كلمة المرور الجديدة", "New password"),
    "password.save": ("غيّر كلمة المرور", "Change password"),
    "password.logout_note": (
        "بعد التغيير بنطلّعك من كل الأجهزة، وبنرسل لإيميلك تنبيه.",
        "After the change, every device is logged out and we email you a warning.",
    ),
    "settings.name": ("الاسم", "Name"),
    "settings.age": ("العمر", "Age"),
    "settings.gender": ("الجنس", "Gender"),
    "settings.login_name": ("اسم الدخول", "Login name"),
    "settings.accent": ("لون التمييز", "Accent color"),
    # The names of the swatches (read by screen readers and shown on hover).
    "settings.accent.amber": ("كهرماني", "Amber"),
    "settings.accent.red": ("أحمر", "Red"),
    "settings.accent.orange": ("برتقالي", "Orange"),
    "settings.accent.yellow": ("أصفر", "Yellow"),
    "settings.accent.green": ("أخضر", "Green"),
    "settings.accent.teal": ("تركوازي", "Teal"),
    "settings.accent.blue": ("أزرق", "Blue"),
    "settings.accent.purple": ("بنفسجي", "Purple"),
    "settings.accent.pink": ("وردي", "Pink"),
    "gender.male": ("ذكر", "Male"),
    "gender.female": ("أنثى", "Female"),
    # ---- account pages ----
    "auth.features.log": ("سجّل بضغطتين.", "Log in two taps."),
    "auth.features.log_text": (
        "مذاكرة، نادي، نوم… أي شي يهمك.",
        "Study, gym, sleep… anything you care about.",
    ),
    "auth.features.streak": ("سلسلة أيامك تحفّزك.", "Your streak keeps you going."),
    "auth.features.streak_text": (
        "كل يوم تسجّل فيه يطوّل مسارك.",
        "Every day you log makes your path longer.",
    ),
    "auth.features.progress": ("شوف تقدمك.", "See your progress."),
    "auth.features.progress_text": (
        "أسبوع بأسبوع، بأرقام واضحة.",
        "Week by week, in clear numbers.",
    ),
    "auth.language": ("English", "العربية"),  # the switch shows the OTHER language
    "login.page_title": ("تسجيل الدخول", "Log in"),
    "login.headline": ("أهلًا فيك من جديد", "Welcome back"),
    "login.lead": (
        "كل يوم خطوة صغيرة. كمّل من حيث وقفت، ومسارك يكبر معك.",
        "One small step a day. Pick up where you left off, and watch your path grow.",
    ),
    "login.title": ("تسجيل الدخول", "Log in"),
    "login.username": ("اسم الدخول", "Login name"),
    "login.password": ("كلمة المرور", "Password"),
    "login.submit": ("دخول", "Log in"),
    "login.busy": ("جاري الدخول…", "Logging in…"),
    "login.new_here": ("أول مرة هنا؟", "New here?"),
    "login.start": ("ابدأ مسارك", "Start your path"),
    "login.missing": ("اكتب اسم المستخدم وكلمة المرور.", "Type your username and password."),
    "login.failed": ("اسم المستخدم أو كلمة المرور غلط.", "Wrong username or password."),
    "login.locked": (
        f"محاولات غلط كثيرة. جرّب بعد {config.LOCKOUT_MINUTES} دقيقة.",
        f"Too many failed attempts. Try again in {config.LOCKOUT_MINUTES} minutes.",
    ),
    "rate_limited": (
        "طلبات كثيرة من جهازك. انتظر شوي وجرّب مرة ثانية.",
        "Too many requests from your device. Wait a little and try again.",
    ),
    "signup.page_title": ("حساب جديد", "New account"),
    "signup.headline": ("مرحبًا فيك في مسار", "Welcome to Masar"),
    "signup.lead": (
        "ابدأ اليوم: اختر اللي يهمك، سجّل بضغطتين، وخلّ أيامك المتتالية تحفّزك.",
        "Start today: pick what matters to you, log in two taps, and let your streak motivate you.",
    ),
    "signup.title": ("حساب جديد", "New account"),
    "signup.display_name": ("وش نناديك؟", "What should we call you?"),
    "signup.display_name_example": ("مثلًا: مجيد", "e.g. Sam"),
    "signup.age": ("العمر", "Age"),
    "signup.gender": ("الجنس", "Gender"),
    "signup.username_hint": (
        "للدخول بس، ما يشوفه غيرك. من 3 إلى 20: حروف إنجليزية وأرقام و _",
        "For logging in only, nobody else sees it. 3 to 20: English letters, digits and _",
    ),
    "signup.password_hint": (
        "من 8 إلى 64، فيها حرف ورقم على الأقل",
        "8 to 64, with at least one letter and one digit",
    ),
    "signup.password_again": ("أعد كتابة كلمة المرور", "Type the password again"),
    "signup.submit": ("ابدأ مسارك", "Start your path"),
    "signup.busy": ("جاري إنشاء الحساب…", "Creating your account…"),
    "signup.have_account": ("عندك حساب؟", "Have an account?"),
    "signup.login": ("سجّل دخول", "Log in"),
    "signup.passwords_differ": ("كلمتا المرور مو متطابقتين.", "The two passwords don't match."),
    "signup.email": ("الإيميل", "Email"),
    "signup.email_hint": (
        "بنرسل لك عليه رابط تأكيد، وهو طريقتك لو نسيت كلمة المرور.",
        "We'll send a confirmation link to it. It's how you get back in if you forget "
        "your password.",
    ),
    "login.forgot": ("نسيت كلمة المرور؟", "Forgot your password?"),
    "login.password_changed": (
        "تغيّرت كلمة المرور، وطلّعناك من كل الأجهزة. ادخل بالجديدة.",
        "Password changed, and every device was logged out. Log in with the new one.",
    ),
    "pending.page_title": ("أكّد إيميلك", "Confirm your email"),
    "pending.headline": ("خطوة وحدة وتبدأ", "One step to go"),
    "pending.lead": (
        "تأكيد الإيميل يحمي حسابك، وهو طريقتك ترجع له لو نسيت كلمة المرور.",
        "Confirming your email protects your account, and gets you back in if you forget "
        "your password.",
    ),
    "pending.title": ("افتح إيميلك", "Check your inbox"),
    "pending.text": ("أرسلنا رابط تأكيد إلى:", "We sent a confirmation link to:"),
    "pending.open": (
        "افتحه من هذا الجهاز أو أي جهاز ثاني.",
        "Open it on this device or any other.",
    ),
    "pending.spam": (
        f"ما وصلك؟ شيّك على مجلد الرسائل غير المرغوب فيها ({ltr('Spam')}).",
        "Nothing yet? Check your spam folder.",
    ),
    "pending.resend": ("أرسل الرابط مرة ثانية", "Send the link again"),
    "pending.busy": ("جاري الإرسال…", "Sending…"),
    "pending.sent": (
        "أرسلنا رابط جديد. الروابط القديمة ما عادت تشتغل.",
        "A new link is on its way. Older links no longer work.",
    ),
    "pending.change_title": ("كتبت الإيميل غلط؟", "Typed the wrong email?"),
    "pending.new_email": ("الإيميل الصحيح", "The right email"),
    "pending.change": ("غيّره وأرسل الرابط", "Change it and send the link"),
    "pending.changed": (
        "غيّرنا الإيميل، وأرسلنا رابط للعنوان الجديد.",
        "Email changed, and a link is on its way to the new address.",
    ),
    "pending.link_invalid": (
        "هذا الرابط قديم أو انتهت مدته. استخدم آخر إيميل وصلك، أو اطلب رابط جديد.",
        "That link is old or has expired. Use the newest email you got, or ask for a new link.",
    ),
    "confirm.page_title": ("تأكيد الإيميل", "Confirm email"),
    "confirm.headline": ("آخر خطوة", "Last step"),
    "confirm.lead": (
        "اضغط الزر وبيتأكد إيميلك على طول.",
        "Press the button and your email is confirmed.",
    ),
    "confirm.title": ("أكّد إيميلك", "Confirm your email"),
    "confirm.submit": ("أكّد إيميلي", "Confirm my email"),
    "confirm.done_title": ("تأكد إيميلك!", "Your email is confirmed!"),
    "confirm.done_text": (
        "كذا حسابك جاهز. سجّل دخول وابدأ مسارك.",
        "Your account is ready. Log in and start your path.",
    ),
    "confirm.invalid_title": ("الرابط ما يشتغل", "This link doesn't work"),
    "confirm.invalid_text": (
        "يمكن انتهت مدته، أو استخدمته قبل، أو وصلك رابط أحدث منه. سجّل دخول واطلب رابط جديد.",
        "It may have expired, been used already, or been replaced by a newer one. "
        "Log in and ask for a new link.",
    ),
    "forgot.page_title": ("نسيت كلمة المرور", "Forgot password"),
    "forgot.headline": ("ولا يهمك", "No worries"),
    "forgot.lead": (
        "اكتب إيميل حسابك، ونرسل لك رابط تختار منه كلمة مرور جديدة.",
        "Type your account's email, and we'll send you a link to choose a new password.",
    ),
    "forgot.title": ("نسيت كلمة المرور", "Forgot your password"),
    "forgot.email": ("إيميل حسابك", "Your account's email"),
    "forgot.submit": ("أرسل الرابط", "Send the link"),
    "forgot.sent_title": ("شيّك إيميلك", "Check your email"),
    "forgot.sent": (
        "إذا كان الإيميل مسجل عندنا، بيوصلك رابط لتغيير كلمة المرور. الرابط يشتغل {minutes} دقيقة.",
        "If this email is registered, a link to reset your password is on its way. "
        "It works for {minutes} minutes.",
    ),
    "forgot.back": ("رجوع لتسجيل الدخول", "Back to log in"),
    "reset.page_title": ("كلمة مرور جديدة", "New password"),
    "reset.headline": ("كلمة مرور جديدة", "A new password"),
    "reset.lead": (
        "بعد ما تغيّرها، بنطلّعك من كل الأجهزة ونرسل لك إيميل تنبيه.",
        "After the change, every device is logged out and we email you a notice.",
    ),
    "reset.title": ("اختر كلمة مرور جديدة", "Choose a new password"),
    "reset.password": ("كلمة المرور الجديدة", "New password"),
    "reset.submit": ("غيّر كلمة المرور", "Change password"),
    "reset.busy": ("جاري التغيير…", "Changing…"),
    "reset.invalid_title": ("الرابط ما يشتغل", "This link doesn't work"),
    "reset.invalid_text": (
        "يمكن انتهت مدته ({minutes} دقيقة)، أو استخدمته قبل، أو طلبت رابط أحدث منه.",
        "It may have expired ({minutes} minutes), been used already, or been replaced by a "
        "newer one.",
    ),
    "reset.new_link": ("اطلب رابط جديد", "Ask for a new link"),
    "already.title": ("أنت داخل باسم {name}", "You are logged in as {name}"),
    "already.text": (
        "هذا الجهاز فاتح حساب {name}. إذا هذا مو حسابك، اطلع منه أول.",
        "This device has {name}'s account open. If it isn't yours, log out first.",
    ),
    "already.continue": ("كمّل كـ {name}", "Continue as {name}"),
    "already.not_you": ("مو أنت؟ سجّل خروج", "Not you? Log out"),
    "csrf.page_title": ("الصفحة قديمة", "Old page"),
    "csrf.title": ("هذي الصفحة قديمة", "This page is out of date"),
    "csrf.text": (
        "انرسل النموذج من صفحة قديمة (مثلًا بعد التحديث أو الرجوع للخلف)، فما سوّينا أي تغيير.",
        "The form was sent from an old page (after a refresh or going back), "
        "so nothing was changed.",
    ),
    "csrf.back": ("رجوع لمسار", "Back to Masar"),
    # ---- error pages (errors.py): 404, 5xx, and every other status ----
    "error.not_found.title": ("الصفحة مو موجودة", "Page not found"),
    "error.not_found.text": (
        "يمكن الرابط فيه غلط، أو الشي اللي تدوّره انحذف.",
        "The link may be wrong, or what you're looking for was deleted.",
    ),
    "error.server.title": ("صار خطأ عندنا", "Something went wrong on our side"),
    "error.server.text": (
        "مو منك. جرّب مرة ثانية بعد شوي.",
        "It's not you. Please try again in a moment.",
    ),
    "error.other.title": ("ما قدرنا نكمل الطلب", "We couldn't complete that request"),
    "error.other.text": (
        "ارجع وجرّب مرة ثانية من الصفحة نفسها.",
        "Go back and try again from the page itself.",
    ),
    "error.back": ("ارجع للرئيسية", "Back to home"),
    # ---- the "are you sure?" window (base.html, app.js setupConfirm) ----
    "sure.title": ("متأكد؟", "Are you sure?"),
    "sure.yes": ("تأكيد", "Confirm"),
    "sure.cancel": ("إلغاء", "Cancel"),
    "sure.delete": ("احذف", "Delete"),
    "sure.delete_forever": ("احذف نهائيًا", "Delete for good"),
    "sure.archive": ("أرشفه", "Archive it"),
    # ---- categories page ----
    "library.title": ("المكتبة", "Library"),
    "library.lead": (
        "الشروحات والتمارين والأشخاص اللي تتعلم منهم، مرتبة من الأفضل عندك.",
        "Videos, exercises and people you learn from, your best first.",
    ),
    "library.filter": ("اختر المسار", "Choose a path"),
    "library.all": ("الكل", "All"),
    "library.show_archived": ("اعرض المؤرشفة", "Show archived"),
    "library.hide_archived": ("اخفِ المؤرشفة", "Hide archived"),
    "library.archived": ("مؤرشف", "archived"),
    "library.archived_path": ("{name} (مؤرشف)", "{name} (archived)"),
    "library.same_title": (
        "عندك مصدر بنفس الاسم في هذا المسار. تبي تحفظه مع ذلك؟",
        "You already have a resource with this title in this path. Save it anyway?",
    ),
    "library.same_title_archived": (
        "عندك مصدر بنفس الاسم في هذا المسار (في الأرشيف). تبي تحفظه مع ذلك؟",
        "You already have a resource with this title in this path (archived). Save it anyway?",
    ),
    "library.save_anyway": ("احفظه مع ذلك", "Save anyway"),
    "library.rating": ("التقييم {rating} من 5", "Rated {rating} out of 5"),
    "library.unrated": ("بدون تقييم", "Not rated"),
    "library.empty": ("مكتبتك فاضية للحين.", "Your library is empty."),
    "library.empty_text": (
        "احفظ هنا أي شرح أو تمرين أو شخص يفيدك، وقيّمه بعد ما تجربه.",
        "Save any video, exercise or person that helps you, and rate it once you've tried it.",
    ),
    "library.none_here": ("ما فيه مصادر هنا.", "No resources here."),
    "library.add": ("أضف مصدر", "Add a resource"),
    "library.add_first": ("أضف أول مصدر", "Add your first resource"),
    "library.needs_path": (
        "كل مصدر يكون لمسار، وما عندك مسارات للحين.",
        "Every resource belongs to a path, and you have none yet.",
    ),
    "library.go_paths": ("روح لمساراتي", "Go to My paths"),
    "library.path": ("المسار", "Path"),
    "library.res_title": ("العنوان", "Title"),
    "library.title_example": ("مثل: شرح التفاضل - القناة الفلانية", "e.g. Calculus explained"),
    "library.link": ("الرابط", "Link"),
    "library.your_rating": ("تقييمك", "Your rating"),
    "library.not_yet": ("ما جربته", "Not yet"),
    "library.note": ("ملاحظة", "Note"),
    "library.note_example": ("وش أعجبك فيه، أو وين وقفت", "What you liked, or where you stopped"),
    "library.added": ("انضاف «{title}» للمكتبة", "“{title}” added to your library"),
    "library.pick_path": ("اختر واحد من مساراتك.", "Pick one of your paths."),
    "library.edit": ("عدّل المصدر", "Edit the resource"),
    "library.edit_aria": ("عدّل «{title}»", "Edit “{title}”"),
    "library.delete_aria": ("احذف «{title}»", "Delete “{title}”"),
    "library.delete_confirm": (
        "تحذف «{title}» نهائيًا؟ ملاحظتك بتنحذف معه.",
        "Delete “{title}” for good? Its note goes with it.",
    ),
    "library.rate_as": ("قيّمه {rating} من 5", "Rate it {rating} out of 5"),
    "library.updated": ("انحفظت التعديلات", "Changes saved"),
    "library.rated": ("انحفظ تقييمك", "Rating saved"),
    "library.deleted": ("انحذف «{title}» نهائيًا", "“{title}” deleted for good"),
    "library.archive_aria": ("أرشف «{title}»", "Archive “{title}”"),
    "library.restore_aria": ("رجّع «{title}» للمكتبة", "Restore “{title}”"),
    "library.archived_toast": ("انتقل «{title}» للأرشيف", "“{title}” moved to the archive"),
    "library.restored": ("رجع «{title}» للمكتبة", "“{title}” is back in your library"),
    "library.archive_view": (
        "هنا المؤرشفة: رجّعها للمكتبة، أو احذفها نهائيًا.",
        "The archive: restore a resource, or delete it for good.",
    ),
    "library.kind": ("النوع", "Kind"),
    "library.no_kind": ("بدون", "None"),
    "library.all_kinds": ("كل الأنواع", "All kinds"),
    "library.kind_filter": ("اختر النوع", "Choose a kind"),
    "library.subject": ("المادة", "Subject"),
    "library.subject_example": ("مثل: رياضيات", "e.g. Math"),
    "library.subject_of": ("المادة: {subject}", "Subject: {subject}"),
    "library.best": ("الأفضل لكل مادة", "Best for each subject"),
    "library.to_try": ("أبي أجربه", "To try"),
    "library.to_try_text": (
        "مصادر ما قيّمتها للحين. جربت واحد؟ قيّمه بالنجوم.",
        "Not rated yet. Tried one? Rate it with the stars.",
    ),
    "library.try_prompt": ("جربته؟ قيّمه", "Tried it? Rate it"),
    "library.from_friends": ("من أصحابك", "From your friends"),
    "library.from_friends_text": (
        "مصادر شاركها أصحابك معك. انسخ اللي يعجبك لمكتبتك.",
        "Resources your friends share with you. Copy the ones you like.",
    ),
    "library.from_friend": ("من {name} · {path}", "From {name} · {path}"),
    "library.copy": ("انسخه لمكتبتي", "Copy to my library"),
    "library.copy_aria": ("انسخ «{title}» لمكتبتي", "Copy “{title}” to my library"),
    "library.copied_from": (
        "نسخة من مكتبة {name}. عدّل اللي تبي، وقيّمه بعد ما تجربه.",
        "A copy from {name}'s library. Change what you like, and rate it once you try it.",
    ),
    "library.search": ("ابحث", "Search"),
    # Short on purpose: the box is narrow, and a longer text was cut in the middle.
    "library.search_placeholder": ("ابحث في المكتبة", "Search the library"),
    "library.clear_search": ("امسح البحث", "Clear the search"),
    "library.no_results": ("ما لقينا شي فيه «{query}».", "Nothing matches “{query}”."),
    "library.used": ("استخدمته {count} · آخر مرة {when}", "Used {count} · last {when}"),
    "library.today": ("اليوم", "today"),
    "library.yesterday": ("أمس", "yesterday"),
    "library.days_ago": ("قبل {days}", "{days} ago"),
    "library.resource": ("المصدر اللي استخدمته", "Resource you used"),
    "optional": ("(اختياري)", "(optional)"),
    "categories.title": ("مساراتي", "My paths"),
    "categories.lead": (
        "اختر اللي تبي تتابعه، أو سوّ مسارك الخاص بحقولك.",
        "Pick what you want to track, or build your own.",
    ),
    "categories.mine": ("مساراتك", "Your paths"),
    "categories.archive_aria": ("أرشفة {name}", "Archive {name}"),
    "categories.archive_confirm": (
        "تنقل «{name}» للأرشيف؟ تسجيلاتك فيه تبقى محفوظة، وتقدر ترجّعه متى ما بغيت.",
        "Move “{name}” to the archive? Its entries are kept, and you can bring it back any time.",
    ),
    "categories.empty": ("ما عندك مسارات للحين.", "No paths yet."),
    "categories.empty_text": (
        "اختر من الاقتراحات تحت، أو اكتب أي شي تبي تتابعه.",
        "Pick a suggestion below, or type anything you want to track.",
    ),
    "categories.add": ("أضف مسار", "Add a path"),
    "categories.search_label": ("ابحث عن مسار", "Search for a path"),
    "categories.search_placeholder": (
        "وش تبي تتابع؟ مثلًا: قراءة، نوم، مشي…",
        "What do you want to track? e.g. reading, sleep, walking…",
    ),
    "categories.found": ("لقينا لك:", "Found for you:"),
    "categories.not_found": (
        "ما عندنا قالب جاهز لـ«{query}». سوّه مسار خاص بحقولك، يمديك.",
        "No ready template for “{query}”. Build it as your own path.",
    ),
    "categories.suggested": ("مقترح لك", "Suggested for you"),
    "categories.taken": ("عندك", "Added"),
    "categories.query_taken": (
        "عندك مسار اسمه «{query}». تلقاه فوق في مساراتك.",
        "You already have a path named “{query}”. It's above, in your paths.",
    ),
    "categories.custom_named": (
        "سوّ «{query}» مسار خاص بحقولك",
        "Build “{query}” as your own path",
    ),
    "categories.custom": ("سوّ مسار خاص بحقولك", "Build your own path"),
    "categories.archive": ("الأرشيف", "Archive"),
    "categories.restore": ("رجّعه", "Restore"),
    "categories.added": ("انضاف {name}", "{name} added"),
    "categories.archived": ("{name} انتقل للأرشيف", "{name} moved to the archive"),
    "categories.restored": ("رجع {name}", "{name} restored"),
    "categories.deleted": ("انحذف {name} نهائيًا", "{name} was deleted for good"),
    "categories.delete": ("احذف نهائيًا", "Delete for good"),
    "categories.delete_aria": ("احذف {name} نهائيًا", "Delete {name} for good"),
    "categories.delete_confirm": (
        "تحذف {name} نهائيًا؟ بتنحذف معه كل تسجيلاته ومصادره في المكتبة، وما تقدر ترجّعها.",
        "Delete {name} for good? All its entries and its library resources go with it, "
        "and they can't be brought back.",
    ),
    "builder.title": ("مسار خاص", "Your own path"),
    "builder.name": ("اسم المسار", "Path name"),
    "builder.name_example": ("مثلًا: تعلّم لغة", "e.g. Learning a language"),
    "builder.fields": ("الحقول: وش تبي تسجّل كل مرة؟", "Fields: what do you log each time?"),
    "builder.field_name": ("اسم الحقل", "Field name"),
    # Short, so it fits the narrow box; its name is read out by aria-label (builder.field_name).
    "builder.field_example": ("مثلًا: عدد الكلمات", "e.g. new words"),
    "builder.field_type": ("نوع الحقل", "Field type"),
    "builder.unit": ("الوحدة", "Unit"),
    "builder.unit_example": ("الوحدة، مثلًا: صفحة", "Unit, e.g. pages"),
    "builder.remove_field": ("شيل الحقل", "Remove field"),
    "builder.add_field": ("حقل", "Field"),
    "builder.hint": (
        "أول حقل رقمي يطلع لك في التسجيل السريع بأزرار جاهزة.",
        "The first number field shows up in the quick log with ready-made buttons.",
    ),
    "builder.name_missing": ("اكتب اسم المسار.", "Type a name for the path."),
    "builder.field_name_missing": (
        "اكتب اسم الحقل، أو شيل الحقل.",
        "Type a field name, or remove the field.",
    ),
    # The only row can't be removed (a path needs a field), so don't suggest it.
    "builder.field_name_missing_only": ("اكتب اسم الحقل.", "Type a field name."),
    "builder.keep_one_field": (
        "المسار يحتاج حقل واحد على الأقل",
        "A path needs at least one field",
    ),
    "builder.submit": ("أضف المسار", "Add path"),
    "categories.restore_now": ("رجّعه من الأرشيف", "Restore it"),
}

# ---- names of saved things (keys never change; only their display does) ----

# The templates' shown names live in core (they are part of a path's name, see
# core/templates.TEMPLATE_TITLES); this is the same dict, not a copy.
CATEGORY_NAMES: dict[str, tuple[str, str]] = templates.TEMPLATE_TITLES

TEMPLATE_BLURBS: dict[str, tuple[str, str]] = {
    "Study": ("وقت المذاكرة، المادة، وتركيزك.", "Study time, subject and focus."),
    "Gym": ("تمرينك ومدته وشدته.", "Your workout, its length and intensity."),
    "Sleep": ("ساعات نومك وجودته.", "Hours slept and how well."),
    "Courses": ("الدروس اللي خلصتها ووقتها.", "Lessons finished and time spent."),
    "Gaming": ("وقت اللعب، عشان يبقى بحدود.", "Play time, to keep it in check."),
    "Outings": ("طلعاتك ومدتها واستمتاعك.", "Your outings, how long and how fun."),
    "Reading": ("الكتاب والصفحات ومتعتك.", "The book, the pages, the enjoyment."),
    "Water": ("كم كوب شربت اليوم.", "How many cups you drank today."),
    "Walking": ("خطواتك ووقت المشي.", "Your steps and walking time."),
    "Period": ("الغزارة والألم والمزاج كل يوم.", "Flow, pain and mood, day by day."),
}

CATEGORY_ICONS = {
    "Study": "book-open",
    "Gym": "dumbbell",
    "Sleep": "moon",
    "Courses": "graduation-cap",
    "Gaming": "gamepad-2",
    "Outings": "map-pin",
    "Reading": "book-marked",
    "Water": "droplet",
    "Walking": "footprints",
    "Period": "calendar-heart",
}
DEFAULT_CATEGORY_ICON = "sparkles"  # a category the user built themselves

FIELD_LABELS: dict[str, tuple[str, str]] = {
    "duration": ("المدة", "Duration"),
    "subject": ("المادة", "Subject"),
    "focus": ("التركيز", "Focus"),
    "goal_met": ("حققت الهدف؟", "Goal met?"),
    "workout": ("التمرين", "Workout"),
    "intensity": ("الشدة", "Intensity"),
    "hours": ("الساعات", "Hours"),
    "quality": ("جودة النوم", "Sleep quality"),
    "course": ("الدورة", "Course"),
    "lessons": ("الدروس", "Lessons"),
    "game": ("اللعبة", "Game"),
    "place": ("المكان", "Place"),
    "enjoyment": ("الاستمتاع", "Enjoyment"),
    "book": ("الكتاب", "Book"),
    "pages": ("الصفحات", "Pages"),
    "cups": ("الأكواب", "Cups"),
    "steps": ("الخطوات", "Steps"),
    "flow": ("الغزارة", "Flow"),
    "pain": ("الألم", "Pain"),
    "mood": ("المزاج", "Mood"),
    "note": ("ملاحظة", "Note"),
}

# Each field type: its name on screen, and the small icon next to it.
FIELD_TYPES: dict[str, tuple[tuple[str, str], str]] = {
    "number": (("رقم", "Number"), "hash"),
    "scale": (("تقييم من 1 إلى 5", "Score from 1 to 5"), "star"),
    "yes/no": (("نعم / لا", "Yes / no"), "toggle-left"),
    "text": (("نص", "Text"), "type"),
}

UNIT_LABELS: dict[str, tuple[str, str]] = {
    "minutes": ("دقيقة", "min"),
    "hours": ("ساعة", "h"),
    "lessons": ("درس", "lessons"),
    "pages": ("صفحة", "pages"),
    "cups": ("كوب", "cups"),
    "steps": ("خطوة", "steps"),
}


# How to count things, for formatting.count_phrase.
# Arabic: (one, two, three-to-ten, eleven-and-more, feminine?). "يوم واحد" but
# "دقيقة واحدة": the word for "one" follows the noun's gender.
# English: (one, many). Minutes and hours stay short ("45 min", "7.5 h").
COUNT_FORMS: dict[str, dict[str, tuple]] = {
    "day": {"ar": ("يوم", "يومين", "أيام", "يوم", False), "en": ("day", "days")},
    "resource": {"ar": ("مصدر", "مصدرين", "مصادر", "مصدر", False), "en": ("resource", "resources")},
    "time": {"ar": ("مرة", "مرتين", "مرات", "مرة", True), "en": ("time", "times")},
    "minutes": {"ar": ("دقيقة", "دقيقتين", "دقائق", "دقيقة", True), "en": ("min", "min")},
    "hours": {"ar": ("ساعة", "ساعتين", "ساعات", "ساعة", True), "en": ("h", "h")},
    "lessons": {"ar": ("درس", "درسين", "دروس", "درس", False), "en": ("lesson", "lessons")},
    "pages": {"ar": ("صفحة", "صفحتين", "صفحات", "صفحة", True), "en": ("page", "pages")},
    "cups": {"ar": ("كوب", "كوبين", "أكواب", "كوب", False), "en": ("cup", "cups")},
    "steps": {"ar": ("خطوة", "خطوتين", "خطوات", "خطوة", True), "en": ("step", "steps")},
}


def clean_language(choice: str | None) -> str:
    """Return a supported language. Anything else (or a tampered cookie) means Arabic."""
    return choice if choice in LANGUAGES else DEFAULT_LANGUAGE


def t(key: str, lang: str, **params: object) -> str:
    """The text for `key` in `lang`, with {placeholders} filled from `params`.

    A missing key raises KeyError on purpose: a typo should fail loudly in tests,
    never show a blank button to a user.
    """
    text = _pick(TEXTS[key], lang)
    return text.format(**params) if params else text


# Gregorian month names (the app's dates are Gregorian, like the rest of the site).
MONTH_NAMES: dict[str, tuple[str, ...]] = {
    "ar": (
        "يناير",
        "فبراير",
        "مارس",
        "أبريل",
        "مايو",
        "يونيو",
        "يوليو",
        "أغسطس",
        "سبتمبر",
        "أكتوبر",
        "نوفمبر",
        "ديسمبر",
    ),
    "en": ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
}


def month_name(month: int, lang: str) -> str:
    """A month's name (1 = January) in `lang`."""
    return MONTH_NAMES["en" if lang == "en" else "ar"][month - 1]


def category_name(key: str, lang: str) -> str:
    """A template's name in `lang`, or the user's own category name unchanged."""
    names = CATEGORY_NAMES.get(key)
    return _pick(names, lang) if names else key


def template_blurb(key: str, lang: str) -> str:
    """The one-line description of a template, or "" for anything else."""
    blurb = TEMPLATE_BLURBS.get(key)
    return _pick(blurb, lang) if blurb else ""


def field_title(field: Field, lang: str) -> str:
    """What a field is called on screen: the user's own label, else the translated key."""
    return field.label or field_label(field.name, lang)


def field_label(name: str, lang: str) -> str:
    """A template field's label in `lang`, or the key with "_" shown as spaces."""
    labels = FIELD_LABELS.get(name)
    return _pick(labels, lang) if labels else name.replace("_", " ")


def field_type_label(field_type: str, lang: str) -> str:
    """How a field type is called on screen ("رقم" / "Number")."""
    names, _icon = FIELD_TYPES[field_type]
    return _pick(names, lang)


def field_type_icon(field_type: str) -> str:
    """The icon of a field type, the same in every language."""
    return FIELD_TYPES[field_type][1]


def amount_word(field: Field, lang: str) -> str:
    """The word after a number of this field: its unit, or (no unit) the field's own name.

    "8 ساعة باليوم", and for a field "كتب" with no unit "2 كتب باليوم" instead of
    "2 باليوم", which read as if a word was missing.
    """
    # One word for the same unit, however the path was made: "ساعات" typed as a unit, or
    # a field with no unit called "الساعات", both read "ساعة باليوم" like the template.
    key = units.unit_key(units.field_unit(field))
    if key:
        return unit_label(key, lang)
    return unit_label(field.unit, lang) or field_title(field, lang)


def unit_label(unit: str | None, lang: str) -> str:
    """A unit in `lang`, or the unit as the user typed it, or "" when there is none."""
    if unit is None:
        return ""
    labels = UNIT_LABELS.get(unit)
    return _pick(labels, lang) if labels else unit


# ---------------- messages from auth/ and core/ ----------------
# Those modules speak English (shared with the English CLI). In English they are shown
# as they are; in Arabic they are translated here. An unknown message is shown as it
# is rather than hidden.

_ACCOUNT_MESSAGES_AR = {
    rules.USERNAME_LENGTH_ERROR: (
        f"اسم المستخدم لازم يكون من {config.USERNAME_MIN_LENGTH} "
        f"إلى {config.USERNAME_MAX_LENGTH} حرف."
    ),
    rules.USERNAME_CHARS_ERROR: "اسم المستخدم: حروف إنجليزية وأرقام و _ بس.",
    rules.PASSWORD_LENGTH_ERROR: (
        f"كلمة المرور لازم تكون من {config.PASSWORD_MIN_LENGTH} "
        f"إلى {config.PASSWORD_MAX_LENGTH} حرف."
    ),
    rules.PASSWORD_BYTES_ERROR: "كلمة المرور طويلة. قلّل الحروف العربية أو الإيموجي.",
    rules.PASSWORD_LETTER_ERROR: "كلمة المرور لازم فيها حرف واحد على الأقل.",
    rules.PASSWORD_DIGIT_ERROR: "كلمة المرور لازم فيها رقم واحد على الأقل.",
    accounts.USERNAME_TAKEN_MESSAGE: "اسم المستخدم هذا مأخوذ. جرّب اسم ثاني.",
    rules.EMAIL_ERROR: f"اكتب إيميل صحيح، مثل {ltr('name@example.com')}",
    accounts.EMAIL_TAKEN_MESSAGE: "هذا الإيميل مستخدم في حساب ثاني.",
    accounts.RESET_LINK_INVALID_MESSAGE: "الرابط انتهى أو استُخدم قبل. اطلب رابط جديد.",
    accounts.ALREADY_VERIFIED_MESSAGE: "إيميلك متأكد من قبل.",
    accounts.LOGIN_FAILED_MESSAGE: TEXTS["login.failed"][0],
    accounts.ACCOUNT_LOCKED_MESSAGE: TEXTS["login.locked"][0],
    accounts.WRONG_CURRENT_PASSWORD_MESSAGE: "كلمة المرور الحالية غلط.",
    accounts.SAME_PASSWORD_MESSAGE: "كلمة المرور الجديدة لازم تختلف عن الحالية.",
    profile.DISPLAY_NAME_ERROR: f"الاسم لازم يكون من 1 إلى {config.DISPLAY_NAME_MAX_LENGTH} حرف.",
    profile.DISPLAY_NAME_CHARS_ERROR: "الاسم فيه رموز مخفية ما نقبلها.",
    profile.AGE_ERROR: f"العمر رقم صحيح من {config.AGE_MIN} إلى {config.AGE_MAX}.",
    profile.GENDER_ERROR: "اختر الجنس.",
}

# core/categories.py messages, some with a {name} inside ("You already have a category
# named Gym."). Each English pattern is turned into a regex, so the name is found and
# put into the Arabic sentence.
_CATEGORY_MESSAGES_AR = (
    (categories.CATEGORY_NAME_ERROR, f"اسم المسار من 1 إلى {config.CATEGORY_NAME_MAX_LENGTH} حرف."),
    (categories.CATEGORY_NAME_CHARS_ERROR, "اسم المسار فيه رموز مخفية ما نقبلها."),
    (categories.CATEGORY_EXISTS_ERROR, "عندك مسار اسمه {name}."),
    (categories.CATEGORY_IN_ARCHIVE_ERROR, "{name} في الأرشيف. رجّعه بدل ما تضيفه من جديد."),
    (categories.CATEGORY_NOT_FOUND_ERROR, "ما عندك مسار اسمه {name}."),
    (categories.ALREADY_ARCHIVED_ERROR, "{name} في الأرشيف أصلًا."),
    (categories.NOT_ARCHIVED_ERROR, "{name} مو في الأرشيف."),
    (categories.FIELD_COUNT_ERROR, f"المسار يحتاج من 1 إلى {config.MAX_FIELDS_PER_CATEGORY} حقول."),
    (
        categories.FIELD_LABEL_ERROR,
        f"كل حقل يحتاج اسم من 1 إلى {config.FIELD_NAME_MAX_LENGTH} حرف.",
    ),
    (categories.FIELD_LABEL_DUPLICATE_ERROR, "فيه حقلين بنفس الاسم: {name}."),
    (categories.GOAL_NEEDS_NUMBER_ERROR, "الهدف اليومي لمسار حقله الأساسي رقم."),
    (categories.FIELD_TYPE_ERROR, "اختر نوع كل حقل."),
    (
        categories.FIELD_UNIT_ERROR,
        f"الوحدة للأرقام بس، وبحد أقصى {config.FIELD_NAME_MAX_LENGTH} حرف.",
    ),
)


def account_message(message: str, lang: str) -> str:
    """A message from auth/ or core/profile.py, in `lang`."""
    if lang == "en":
        return message
    return _ACCOUNT_MESSAGES_AR.get(message, message)


# core/friends.py messages a user can see (the others end in a 404, see routes/friends.py).
_FRIEND_MESSAGES_AR = {
    friends.INVALID_NAME_ERROR: (
        f"اسم المستخدم من {config.USERNAME_MIN_LENGTH} إلى {config.USERNAME_MAX_LENGTH} حرف: "
        "إنجليزي وأرقام و _ بس."
    ),
    friends.YOURSELF_ERROR: "هذا اسمك أنت.",
    friends.ALREADY_FRIENDS_ERROR: "هذا الشخص من أصحابك أصلًا.",
}


def friend_message(message: str, lang: str) -> str:
    """A message from core/friends.py, in `lang`."""
    if lang == "en":
        return message
    return _FRIEND_MESSAGES_AR.get(message, message)


# core/resources.py messages, in Arabic. The rating one starts with "rating: " followed
# by the scale's own message, so it is matched by its start (see resource_message).
_RESOURCE_MESSAGES_AR = {
    resources.TITLE_EMPTY_ERROR: "اكتب عنوان للمصدر.",
    resources.TITLE_TOO_LONG_ERROR: f"العنوان بحد أقصى {config.RESOURCE_TITLE_MAX_LENGTH} حرف.",
    resources.URL_SCHEME_ERROR: f"الرابط لازم يبدأ بـ {ltr('http://')} أو {ltr('https://')}",
    resources.URL_INVALID_ERROR: f"هذا ما يبدو رابط كامل، مثل {ltr('https://example.com')}",
    resources.URL_TOO_LONG_ERROR: f"الرابط بحد أقصى {config.URL_MAX_LENGTH} حرف.",
    resources.NOTE_TOO_LONG_ERROR: f"الملاحظة بحد أقصى {config.TEXT_MAX_LENGTH} حرف.",
    resources.RESOURCE_NOT_FOUND_ERROR: "ما لقينا هذا المصدر.",
    resources.KIND_ERROR: "اختر واحد من الأنواع.",
    resources.SUBJECT_TOO_LONG_ERROR: f"المادة بحد أقصى {config.SUBJECT_MAX_LENGTH} حرف.",
    resources.SUBJECT_NOT_ALLOWED_ERROR: "المادة لمسار فيه حقل «المادة» بس (مثل المذاكرة).",
    resources.ARCHIVED_RESOURCE_ERROR: "هذا المصدر مؤرشف: رجّعه أول.",
    resources.DELETE_ACTIVE_ERROR: "أرشف المصدر أول، وبعدها تقدر تحذفه نهائيًا.",
    resources.OTHER_PATH_ERROR: "هذا المصدر لمسار ثاني.",
}

# What each resource kind is called, and its icon (config.RESOURCE_KINDS has the keys).
RESOURCE_KIND_NAMES: dict[str, tuple[str, str]] = {
    "explainer": ("شرح", "Explainer"),
    "exercise": ("تمرين", "Exercise"),
    "person": ("شخص", "Person"),
    "book": ("كتاب", "Book"),
}
RESOURCE_KIND_ICONS: dict[str, str] = {
    "explainer": "monitor-play",
    "exercise": "dumbbell",
    "person": "user",
    "book": "book-open",
}


def kind_name(kind: str, lang: str) -> str:
    """A resource kind's name in `lang` ("book" -> "كتاب")."""
    return _pick(RESOURCE_KIND_NAMES[kind], lang)


_RATING_MESSAGE_AR = "التقييم من 1 إلى 5، أو «ما جربته»."
_RATING_MESSAGE_EN = "The rating is 1 to 5, or “Not yet”."


# The examples in the add-a-resource window, per template: (title, note), each in
# (Arabic, English). A path the user built gets the general library.title_example /
# library.note_example. Shown as placeholders only: never saved.
LIBRARY_EXAMPLES: dict[str, tuple[tuple[str, str], tuple[str, str]]] = {
    "Study": (
        ("شرح التفاضل - قناة الرياضيات", "Calculus explained - a math channel"),
        ("الدرس الثالث أوضح شرح لقيته", "Lesson 3 is the clearest one I found"),
    ),
    "Gym": (
        ("طريقة السكوات الصحيحة", "Proper squat form"),
        ("خلّ الظهر مستقيم، وانزل ببطء", "Keep the back straight, go down slowly"),
    ),
    "Sleep": (
        ("روتين هادي قبل النوم", "A calm bedtime routine"),
        ("جربته أسبوع ونومي صار أعمق", "Tried it for a week, I sleep deeper"),
    ),
    "Courses": (
        ("دورة بايثون للمبتدئين", "Python for beginners"),
        ("وصلت الدرس 12", "I'm at lesson 12"),
    ),
    "Gaming": (
        ("دليل المرحلة الأخيرة", "Final level walkthrough"),
        ("الجزء الثاني فيه الحل", "Part two has the answer"),
    ),
    "Outings": (
        ("مقهى هادي للمذاكرة", "A quiet café to study in"),
        ("زحمة بعد العصر، الصبح أحسن", "Busy in the afternoon, mornings are better"),
    ),
    "Reading": (
        ("كتاب العادات الذرية", "Atomic Habits"),
        ("وقفت عند الفصل الخامس", "Stopped at chapter 5"),
    ),
    "Water": (
        ("تطبيق يذكّرني أشرب ماء", "A water reminder app"),
        ("يذكرني كل ساعتين", "Reminds me every two hours"),
    ),
    "Walking": (
        ("مسار مشي حول الحي", "A walking route around the neighborhood"),
        ("تقريبًا 3 كيلو، وأحسن وقت المغرب", "About 3 km, best at sunset"),
    ),
    "Period": (
        ("مقال عن تخفيف ألم الدورة", "An article on easing period pain"),
        ("المشروبات الدافية تفيدني", "Warm drinks help me"),
    ),
}


def library_examples(path_name: str, lang: str) -> tuple[str, str]:
    """The (title, note) examples for a resource of this path, in `lang`."""
    examples = LIBRARY_EXAMPLES.get(path_name)
    if examples is None:
        return t("library.title_example", lang), t("library.note_example", lang)
    title, note = examples
    return _pick(title, lang), _pick(note, lang)


def resource_message(message: str, lang: str) -> str:
    """A message from core/resources.py in `lang`; anything else (a path that is gone)
    goes to category_message."""
    if message.startswith("rating:"):
        return _RATING_MESSAGE_EN if lang == "en" else _RATING_MESSAGE_AR
    if message in _RESOURCE_MESSAGES_AR:
        return message if lang == "en" else _RESOURCE_MESSAGES_AR[message]
    return category_message(message, lang)


def category_message(message: str, lang: str) -> str:
    """A message from core/categories.py, in `lang` (template names translated too).

    core/ says "category" (it is shared with the CLI); the English web interface calls
    them "paths", so English gets the same sentence with that one word changed.
    """
    for english, arabic in _CATEGORY_MESSAGES_AR:
        # "{name}" in the English pattern becomes "(?P<name>.+)": "any text, call it name".
        pattern = re.escape(english).replace(re.escape("{name}"), "(?P<name>.+)")
        match = re.fullmatch(pattern, message)
        if match:
            name = match.groupdict().get("name")
            wanted = _as_paths(english) if lang == "en" else arabic
            return wanted.format(name=category_name(name, lang)) if name else wanted
    return _as_paths(message) if lang == "en" else message


def goal_message(error: categories.GoalValueError, lang: str) -> str:
    """The goal's allowed range in `lang`: "... at most 24 ساعة باليوم" / "168 h per week"."""
    maximum = validation.format_limit(error.maximum)
    per = t("goal.per_week" if error.period == "week" else "goal.per_day", lang)
    unit = unit_label(units.unit_key(error.unit) or error.unit, lang)
    return tidy(t("goal.range", lang, maximum=maximum, unit=unit, per=per))


def tidy(text: str) -> str:
    """One space between words: a message with no unit has none left over ("24  (")."""
    return " ".join(text.split())


def _as_paths(text: str) -> str:
    """The same English sentence, saying "path" where core/ says "category"."""
    return text.replace("category", "path").replace("Category", "Path")


def _pick(pair: tuple[str, str], lang: str) -> str:
    """The Arabic or English half of a (Arabic, English) pair."""
    arabic, english = pair
    return english if lang == "en" else arabic
