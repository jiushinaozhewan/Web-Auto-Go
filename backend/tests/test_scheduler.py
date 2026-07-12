from datetime import datetime, timedelta
import sys
import types
from types import SimpleNamespace

from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger

playwright_module = types.ModuleType("playwright")
playwright_async_api_module = types.ModuleType("playwright.async_api")
playwright_async_api_module.async_playwright = lambda: None
playwright_async_api_module.Page = object
sys.modules.setdefault("playwright", playwright_module)
sys.modules.setdefault("playwright.async_api", playwright_async_api_module)

from app.tasks.scheduler import build_schedule_trigger


def _site(**overrides):
    values = {
        "schedule_type": "daily",
        "schedule_time": "06:00",
        "schedule_interval_minutes": None,
        "schedule_date": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _cron_field(trigger: CronTrigger, name: str) -> str:
    return next(str(field) for field in trigger.fields if field.name == name)


def test_builds_daily_trigger_for_legacy_sites():
    trigger = build_schedule_trigger(_site(schedule_type=None, schedule_time="06:30"))

    assert isinstance(trigger, CronTrigger)
    assert _cron_field(trigger, "hour") == "6"
    assert _cron_field(trigger, "minute") == "30"


def test_builds_interval_trigger_with_start_time_anchor():
    trigger = build_schedule_trigger(
        _site(
            schedule_type="interval",
            schedule_time="08:10",
            schedule_interval_minutes=30,
        ),
        reference_datetime=datetime(2026, 7, 9, 8, 0),
    )

    assert isinstance(trigger, IntervalTrigger)
    assert trigger.interval == timedelta(minutes=30)
    assert trigger.start_date.hour == 8
    assert trigger.start_date.minute == 10


def test_builds_once_trigger_for_specific_day_and_time():
    trigger = build_schedule_trigger(
        _site(
            schedule_type="once",
            schedule_date="2026-07-15",
            schedule_time="06:45",
        )
    )

    assert isinstance(trigger, DateTrigger)
    assert trigger.run_date.year == 2026
    assert trigger.run_date.month == 7
    assert trigger.run_date.day == 15
    assert trigger.run_date.hour == 6
    assert trigger.run_date.minute == 45
