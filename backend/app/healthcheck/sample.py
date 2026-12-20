"""Sample CSV generator for trying out the health check.

Produces a site export the way a real EMS / gateway would: one main meter and
seven sub-meters, local timestamps without offset, readings sorted by time.
Each meter carries one "illness" a real portfolio has, so the health report
has something to find. The injected problems are returned as an answer key.
"""
from __future__ import annotations

import csv
import io
import math
import random
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone

INTERVAL = timedelta(minutes=15)


@dataclass
class SampleMeter:
    meter_id: str
    name: str
    max_rated_kw: float
    parent_meter_id: str | None
    is_main_meter: bool
    register_max: float
    start_register: float


METERS = [
    SampleMeter("MAIN-A", "A棟 總錶", 600, None, True, 9_999_999.9, 3_482_910.0),
    SampleMeter("HVAC-1", "冰水主機", 250, "MAIN-A", False, 9_999_999.9, 812_334.0),
    SampleMeter("HVAC-2", "空調箱 AHU", 120, "MAIN-A", False, 999_999.9, 145_220.0),
    SampleMeter("LIGHT-1", "照明迴路", 100, "MAIN-A", False, 999_999.9, 233_871.0),
    SampleMeter("PLUG-1", "插座迴路", 80, "MAIN-A", False, 999_999.9, 98_112.0),
    SampleMeter("ELEV-1", "電梯", 60, "MAIN-A", False, 99_999.9, 0.0),  # set so it rolls over
    SampleMeter("DATA-1", "機房", 90, "MAIN-A", False, 999_999.9, 402_558.0),
    SampleMeter("PUMP-1", "給水泵浦", 40, "MAIN-A", False, 999_999.9, 31_090.0),
    SampleMeter("FAN-1", "排風機", 30, "MAIN-A", False, 999_999.9, 54_310.0),       # healthy
    SampleMeter("EV-1", "電動車充電樁", 60, "MAIN-A", False, 999_999.9, 12_775.0),  # healthy
]


@dataclass
class Injection:
    meter_id: str
    metric: str
    kind: str
    when: str
    detail: str


def _occ(h: float, a: float, b: float, ramp: float = 0.6) -> float:
    return 1 / (1 + math.exp(-(h - a) / (ramp / 4))) * 1 / (1 + math.exp((h - b) / (ramp / 4)))


def _bell(h: float, c: float, w: float) -> float:
    return math.exp(-(((h - c) / w) ** 2))


def _profile(mid: str, h: float, wd: bool, i: int, rng: random.Random) -> float:
    if mid == "HVAC-1":
        v = 30 + (40 * _occ(h, 7, 19) + 140 * _bell(h, 14.5, 3.2) if wd else 60 * _bell(h, 14.5, 3.5))
        return v * (1 + rng.gauss(0, 0.04))
    if mid == "HVAC-2":
        v = 8 + (30 * _occ(h, 7, 19) + 12 * _bell(h, 14, 3) if wd else 6 * _occ(h, 9, 17))
        return v * (1 + rng.gauss(0, 0.04))
    if mid == "LIGHT-1":
        v = 10 + (50 * _occ(h, 7.5, 19.5, 0.8) if wd else 10 * _occ(h, 9, 17))
        return v * (1 + rng.gauss(0, 0.03))
    if mid == "PLUG-1":
        v = 8 + (30 * _occ(h, 8, 18) if wd else 4)
        return v * (1 + rng.gauss(0, 0.05))
    if mid == "ELEV-1":
        v = 3 + (12 * _occ(h, 7, 20) if wd else 4 * _occ(h, 9, 18))
        return max(1.0, v * (1 + rng.gauss(0, 0.15)))
    if mid == "DATA-1":
        return (55 + 3 * math.sin(2 * math.pi * (h - 15) / 24)) * (1 + rng.gauss(0, 0.02))
    if mid == "PUMP-1":
        on = (i % 8) < 2 and 6 <= h < 22  # 30 min on every 2 h during the day
        return (2 + (25 if on else 0)) * (1 + rng.gauss(0, 0.05))
    if mid == "FAN-1":
        return (6 + (8 * _occ(h, 7, 20) if wd else 2)) * (1 + rng.gauss(0, 0.04))
    if mid == "EV-1":
        return (0.6 + (36 * _occ(h, 18, 22.5) if wd else 12 * _occ(h, 10, 16))) * (1 + rng.gauss(0, 0.05))
    raise ValueError(mid)


def window(days: int, now: datetime | None = None, tz_offset_minutes: int = 480) -> tuple[datetime, datetime]:
    tz = timezone(timedelta(minutes=tz_offset_minutes))
    local_now = (now or datetime.now(timezone.utc)).astimezone(tz)
    end_local = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    return end_local - timedelta(days=days), end_local


def generate(days: int = 30, seed: int = 7, tz_offset_minutes: int = 480, now: datetime | None = None):
    """Return (readings_csv, meters_csv, injections)."""
    if not 14 <= days <= 90:
        raise ValueError("days must be between 14 and 90")
    rng = random.Random(seed)
    start_local, _ = window(days, now, tz_offset_minutes)
    n = days * 96
    times = [start_local + i * INTERVAL for i in range(n + 1)]  # +1: register baseline
    inj: list[Injection] = []

    def day_at(frac: float, hh: int, mm: int = 0) -> int:
        return int(frac * days) * 96 + hh * 4 + mm // 15

    def fmt(i: int) -> str:
        return times[i].strftime("%Y-%m-%d %H:%M")

    # ---- true load -----------------------------------------------------------
    kw: dict[str, list[float]] = {m.meter_id: [] for m in METERS}
    for i in range(n + 1):
        t = times[i]
        h, wd = t.hour + t.minute / 60, t.weekday() < 5
        subtotal = 0.0
        for m in METERS[1:]:
            v = _profile(m.meter_id, h, wd, i, rng)
            kw[m.meter_id].append(v)
            subtotal += v
        kw["MAIN-A"].append(subtotal * 1.04 + 6 + rng.gauss(0, 2))  # ~4 % losses + unmetered loads

    # ELEV-1 register starts so that it overflows around 15 % into the period
    elev_daily = sum(kw["ELEV-1"][:96]) * 0.25
    elev = next(m for m in METERS if m.meter_id == "ELEV-1")
    starts = {m.meter_id: m.start_register for m in METERS}
    starts["ELEV-1"] = round(elev.register_max - elev_daily * max(2, 0.15 * days), 1)

    reg: dict[str, list[float]] = {}
    for m in METERS:
        r, acc = [], starts[m.meter_id]
        for i in range(n + 1):
            if i > 0:
                acc += kw[m.meter_id][i] * 0.25
            r.append(acc)
        reg[m.meter_id] = r

    obs_kw = {k: list(v) for k, v in kw.items()}
    obs_reg = {k: list(v) for k, v in reg.items()}
    missing: dict[str, set[int]] = {m.meter_id: set() for m in METERS}

    # ---- illnesses -------------------------------------------------------------
    # ELEV-1: register overflow (happens by construction)
    wrap = elev.register_max + 0.1
    for i in range(n + 1):
        obs_reg["ELEV-1"][i] = reg["ELEV-1"][i] % wrap
    k = next(i for i in range(1, n + 1) if obs_reg["ELEV-1"][i] < obs_reg["ELEV-1"][i - 1])
    inj.append(Injection("ELEV-1", "kWh", "暫存器溢位", fmt(k), f"累積值超過上限 {elev.register_max:,.1f} 後從 0 重新計數"))

    # HVAC-1: meter exchange + a few out-of-range kW readings
    k = day_at(0.3, 10, 30)
    off = reg["HVAC-1"][k - 1]
    for i in range(k, n + 1):
        obs_reg["HVAC-1"][i] = reg["HVAC-1"][i] - off
    inj.append(Injection("HVAC-1", "kWh", "換表", fmt(k), f"新錶從 0 起算（舊錶最後讀數約 {off:,.0f}）"))
    k = day_at(0.67, 14, 0)
    for i, v in zip(range(k, k + 3), (288.4, 317.9, 301.2)):
        obs_kw["HVAC-1"][i] = v
    inj.append(Injection("HVAC-1", "kW", "超過額定", fmt(k), "連續 3 筆超過 250 kW"))

    # HVAC-2: CT ratio misconfigured from 60 % into the period -> everything x2
    k = day_at(0.6, 9, 0)
    base_reg = reg["HVAC-2"][k - 1]
    for i in range(k, n + 1):
        obs_kw["HVAC-2"][i] = kw["HVAC-2"][i] * 2
        obs_reg["HVAC-2"][i] = base_reg + 2 * (reg["HVAC-2"][i] - base_reg)
    inj.append(Injection("HVAC-2", "kWh + kW", "CT 倍率設定錯誤", fmt(k), "倍率設錯，之後讀值全部變成 2 倍；總分錶平衡也會因此失衡"))

    # LIGHT-1: two flatlines (kW frozen, register keeps counting)
    for frac, hh, length in ((0.17, 8, 24), (0.73, 9, 32)):
        k = day_at(frac, hh)
        frozen = obs_kw["LIGHT-1"][k]
        for i in range(k, k + length):
            obs_kw["LIGHT-1"][i] = frozen
        inj.append(Injection("LIGHT-1", "kW", "凍結值", fmt(k), f"kW 連續 {length // 4} 小時固定為 {frozen:.3f}"))

    # PLUG-1: chronically sick – many short drop-outs + one multi-day outage
    for _ in range(max(6, days // 2)):
        k = rng.randrange(96, n - 96)
        for i in range(k, k + rng.randint(4, 12)):
            missing["PLUG-1"].add(i)
    k = day_at(0.47, 9)
    length = 2 * 96 + 12 * 4
    missing["PLUG-1"].update(range(k, min(n, k + length)))
    inj.append(Injection("PLUG-1", "kWh + kW", "長期不穩定", "整段期間", f"約 {max(6, days // 2)} 次 1–3 小時斷線"))
    inj.append(Injection("PLUG-1", "kWh + kW", "長時間斷線", fmt(k), "連續斷線 2 天 12 小時"))

    # MAIN-A: 3 h comm outage, restore spike on kW
    k = day_at(0.4, 13)
    missing["MAIN-A"].update(range(k, k + 12))
    obs_kw["MAIN-A"][k + 12] = kw["MAIN-A"][k + 12] * 3.5
    inj.append(Injection("MAIN-A", "kWh + kW", "斷線 + 恢復尖峰", fmt(k), "斷線 3 小時，恢復當下 kW 暴衝 3.5 倍"))

    # PUMP-1: firmware update switches the export unit to Wh
    k = day_at(0.83, 2)
    for i in range(k, n + 1):
        obs_reg["PUMP-1"][i] = reg["PUMP-1"][i] * 1000
    inj.append(Injection("PUMP-1", "kWh", "單位錯誤", fmt(k), "韌體更新後 kWh 欄位改送 Wh，數值變成 1000 倍"))

    # ---- rows -------------------------------------------------------------------
    rows: list[list[str]] = []
    for m in METERS:
        mid = m.meter_id
        for i in range(n + 1):
            if i in missing[mid]:
                continue
            ts = fmt(i) + ":00"
            rows.append([ts, mid, "kWh_import", f"{obs_reg[mid][i]:.3f}"])
            if i > 0:
                rows.append([ts, mid, "kW_demand", f"{obs_kw[mid][i]:.3f}"])

    # DATA-1: gateway re-sends, clock drift and off-grid timestamps
    data_rows = [r for r in rows if r[1] == "DATA-1"]
    dup_same = rng.sample(data_rows, max(20, len(data_rows) // 100))
    dup_conf = [list(r) for r in rng.sample([r for r in data_rows if r[2] == "kW_demand"], 15)]
    for r in dup_conf:
        r[3] = f"{float(r[3]) * 1.05:.3f}"
    for r in rng.sample(data_rows, max(10, len(data_rows) // 200)):
        r[0] = r[0][:-5] + f"{int(r[0][-5:-3]) + 1:02d}:00"  # hh:mm -> mm + 1
    for r in rng.sample(data_rows, 5):
        r[0] = r[0][:-5] + f"{(int(r[0][-5:-3]) + 7) % 60:02d}:00"
    rows += [list(r) for r in dup_same] + dup_conf
    inj.append(Injection("DATA-1", "kWh + kW", "重複與時間偏移", "整段期間",
                         f"{len(dup_same)} 筆重送、15 筆數值衝突的重複、少量時間偏移 1 分鐘與 5 筆偏移 7 分鐘"))

    # malformed rows on the main meter
    main_rows = [r for r in rows if r[1] == "MAIN-A" and r[2] == "kW_demand"]
    for r in rng.sample(main_rows, 6):
        r[3] = "ERR"
    for r in rng.sample(main_rows, 4):
        r[3] = ""
    for r in rng.sample(main_rows, 2):
        r[0] = "N/A"
    inj.append(Injection("MAIN-A", "kW", "格式錯誤", "零星", "6 筆數值為 ERR、4 筆空值、2 筆時間為 N/A"))

    rows.sort(key=lambda r: (r[0], r[1], r[2]))
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["timestamp", "meter_id", "metric_type", "value"])
    w.writerows(rows)

    mbuf = io.StringIO()
    mw = csv.writer(mbuf, lineterminator="\n")
    mw.writerow(["meter_id", "name", "max_rated_kw", "parent_meter_id", "is_main_meter", "register_max"])
    for m in METERS:
        mw.writerow([m.meter_id, m.name, m.max_rated_kw, m.parent_meter_id or "", "true" if m.is_main_meter else "false", m.register_max])

    return buf.getvalue(), mbuf.getvalue(), [asdict(x) for x in inj]
