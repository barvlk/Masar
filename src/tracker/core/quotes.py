"""Quotes for the Today page: the same one all day, a new one tomorrow.

Short and without a source line (the user asked for none). One list per language;
the user's own quotes are an idea for later (IDEAS.md).

Pure functions: a date and a language in, a quote out. No files, no randomness:
"random" would change the quote on every page load, and the quote should stay the
same all day.
"""

from datetime import date

QUOTES: dict[str, tuple[str, ...]] = {
    "ar": (
        "من جدّ وجد، ومن زرع حصد.",
        "قليلٌ دائم خيرٌ من كثيرٍ منقطع.",
        "الخطوة الصغيرة كل يوم تصنع فرقًا كبيرًا.",
        "العلم في الصغر كالنقش على الحجر.",
        "الاستمرار أهم من السرعة.",
        "ما لا يُدرك كله لا يُترك جلّه.",
        "كل يوم صفحة جديدة، اكتبها زين.",
        "اللي يبدأ اليوم يسبق اللي ينتظر بكرة.",
        "لا تؤجل عمل اليوم إلى الغد.",
        "التقدم البطيء يبقى تقدّم.",
    ),
    "en": (
        "Small steps every day add up to big results.",
        "A little every day beats a lot once in a while.",
        "Progress, not perfection.",
        "Consistency beats intensity.",
        "Every day is a new page.",
        "Slow progress is still progress.",
        "Show up, even on the hard days.",
        "Done is better than perfect.",
        "Today is a good day to start.",
        "You don't have to be great to start, but you have to start to be great.",
    ),
}


def quote_for(day: date, lang: str, offset: int = 0) -> tuple[str, int]:
    """Return (quote, offset) for `day` in `lang`.

    toordinal() numbers the days (1 Jan of year 1 = 1, and so on), so day N shows
    quote N, wrapping around the list: everyone sees the same quote all day, and
    tomorrow brings the next one. `offset` > 0 means "tapped for another one".
    Any offset is valid, even a negative or huge one: % keeps it inside the list.
    """
    quotes = QUOTES[lang]
    return quotes[(day.toordinal() + offset) % len(quotes)], offset
