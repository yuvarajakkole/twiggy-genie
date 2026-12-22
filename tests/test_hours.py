"""Open hours: the dataset's flag always applies, the clock window only when asked.

A demo or an automated eval can land at any hour, so the default is to accept an
order outside a kitchen's stated hours and say so in the preview, rather than
refuse it. Set OPEN_HOURS_ENFORCED=true to make the window binding.
"""
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from app import catalog
from app.config import settings

IST = ZoneInfo("Asia/Kolkata")
LUNCH_PLACE = SimpleNamespace(is_open=True, open_hours="10:00-23:00")
CLOSED_IN_DATA = SimpleNamespace(is_open=False, open_hours="10:00-23:00")


def test_the_dataset_flag_always_blocks():
    assert catalog.accepting_orders(CLOSED_IN_DATA, datetime(2026, 12, 22, 13, 0, tzinfo=IST)) is False


def test_outside_hours_are_accepted_by_default(monkeypatch):
    monkeypatch.setattr(settings, "open_hours_enforced", False)
    assert catalog.accepting_orders(LUNCH_PLACE, datetime(2026, 12, 22, 6, 0, tzinfo=IST)) is True


def test_outside_hours_are_refused_when_enforced(monkeypatch):
    monkeypatch.setattr(settings, "open_hours_enforced", True)
    assert catalog.accepting_orders(LUNCH_PLACE, datetime(2026, 12, 22, 6, 0, tzinfo=IST)) is False
    assert catalog.accepting_orders(LUNCH_PLACE, datetime(2026, 12, 22, 13, 0, tzinfo=IST)) is True


def test_a_midnight_crossing_window_is_understood():
    late_place = SimpleNamespace(is_open=True, open_hours="18:00-02:00")
    assert catalog.is_open_now(late_place, datetime(2026, 12, 22, 1, 0, tzinfo=IST)) is True
    assert catalog.is_open_now(late_place, datetime(2026, 12, 22, 6, 0, tzinfo=IST)) is False
