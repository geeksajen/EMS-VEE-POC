"""Taipower time-of-use tariff for high-voltage customers (高壓電力, 11.4 / 22.8 kV).

When Taipower changes its prices, add a Tariff in front of the current one; bills
use the one in force on the first day of the month.

Sources (www.taipower.com.tw refuses automated downloads, so the figures come from
publications that quote it and agree with each other; compare with the original
https://www.taipower.com.tw/media/05klpxyd/1140930_114%E5%B9%B410%E6%9C%88%E9%9B%BB%E5%83%B9%E5%85%AC%E5%91%8A.pdf before relying on them):
* prices: solargarden.com.tw/press/2524, yenprotek.com/km-factory-electricity-bill
* contract types, hours: weaving.org.tw copy of the 2024-04 tariff
* off-peak days: ghangtech.com/code-cards/tariff-offpeak-days
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

PEAK, SEMI, SAT, OFF = "PEAK", "SEMI", "SAT", "OFF"
BANDS = (PEAK, SEMI, SAT, OFF)
BAND_LABELS = {PEAK: "尖峰", SEMI: "半尖峰", SAT: "週六半尖峰", OFF: "離峰"}

HV2, HV3 = "HV2", "HV3"
PLAN_LABELS = {HV2: "高壓二段式", HV3: "高壓三段式（尖峰時間固定）"}

SUMMER_FIRST, SUMMER_LAST = (5, 16), (10, 15)  # high voltage; low voltage differs


@dataclass(frozen=True)
class Season:
    energy: dict[str, dict[str, float]]  # plan -> band -> NT$/kWh
    basic: dict[str, float]              # contract type -> NT$/kW/month


@dataclass(frozen=True)
class Tariff:
    name: str
    valid_from: date
    summer: Season
    winter: Season


# NT$ including 5 % business tax. In HV2 the second contract is called 非夏月契約,
# it only exists outside summer; in HV3 it is the 半尖峰契約.
TARIFFS = [
    Tariff(
        name="114 年 10 月 1 日起實施", valid_from=date(2025, 10, 1),
        summer=Season(
            energy={HV2: {PEAK: 6.75, SAT: 2.77, OFF: 2.71}, HV3: {PEAK: 9.39, SEMI: 5.85, SAT: 2.60, OFF: 2.53}},
            basic={PEAK: 223.60, SEMI: 166.90, SAT: 44.70, OFF: 44.70},
        ),
        winter=Season(
            energy={HV2: {PEAK: 6.37, SAT: 2.54, OFF: 2.46}, HV3: {SEMI: 5.47, SAT: 2.41, OFF: 2.32}},
            basic={PEAK: 166.90, SEMI: 166.90, SAT: 33.30, OFF: 33.30},
        ),
    ),
]

# Days billed as off-peak all day, besides Sundays. Not the same as the office
# calendar: substitute holidays (補假) are ordinary working days for Taipower.
OFF_PEAK_DAYS: dict[int, set[tuple[int, int]]] = {
    2026: {(1, 1), (2, 16), (2, 17), (2, 18), (2, 19), (2, 20), (2, 21), (2, 28), (4, 4), (5, 1), (6, 19),
           (9, 25), (9, 28), (10, 10), (12, 25)},
    2027: {(1, 1), (2, 4), (2, 5), (2, 6), (2, 8), (2, 9), (2, 10), (4, 5), (5, 1), (6, 9), (9, 15), (9, 28),
           (10, 25), (12, 25)},
}


def tariff_for(day: date) -> Tariff:
    return next((t for t in TARIFFS if t.valid_from <= day), TARIFFS[-1])


def is_summer(day: date) -> bool:
    return SUMMER_FIRST <= (day.month, day.day) <= SUMMER_LAST


def band(plan: str, day: date, hour: int) -> str:
    """Price band of the hour that starts at `hour` local time."""
    if day.weekday() == 6 or (day.month, day.day) in OFF_PEAK_DAYS.get(day.year, ()):
        return OFF
    summer = is_summer(day)
    busy = hour >= 9 if summer else 6 <= hour < 11 or hour >= 14
    if not busy:
        return OFF
    if day.weekday() == 5:
        return SAT
    if plan == HV2:
        return PEAK
    return PEAK if summer and 16 <= hour < 22 else SEMI
