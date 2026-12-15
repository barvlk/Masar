"""Tests for core/quotes.py: one quote per day, in each language."""

from datetime import date, timedelta

import pytest

from tracker.core.quotes import QUOTES, quote_for

DAY = date(2026, 12, 15)


def test_same_quote_all_day() -> None:
    assert quote_for(DAY, "ar") == quote_for(DAY, "ar")


def test_tomorrow_brings_the_next_quote() -> None:
    assert quote_for(DAY, "ar")[0] != quote_for(DAY + timedelta(days=1), "ar")[0]


def test_tapping_moves_to_another_quote() -> None:
    assert quote_for(DAY, "en", offset=1)[0] != quote_for(DAY, "en")[0]


def test_every_quote_comes_round() -> None:
    """Over as many days as there are quotes, each one is shown once."""
    shown = {quote_for(DAY + timedelta(days=n), "ar")[0] for n in range(len(QUOTES["ar"]))}
    assert shown == set(QUOTES["ar"])


@pytest.mark.parametrize("offset", [-1, 0, 10, 10_000_000])
def test_any_offset_is_safe(offset: int) -> None:
    assert quote_for(DAY, "ar", offset)[0] in QUOTES["ar"]


def test_both_languages_have_quotes_and_no_source_lines() -> None:
    for lang in ("ar", "en"):
        assert len(QUOTES[lang]) >= 7
        assert all(quote.strip() and "—" not in quote for quote in QUOTES[lang])
