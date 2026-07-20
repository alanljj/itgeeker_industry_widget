"""
ITGeekerIndustryWidget A 股交易时间判断模块

提供中国 A 股市场的开市/休市判断：
- 交易日：周一至周五（排除法定节假日）
- 交易时段：09:15 - 11:30, 13:00 - 15:00
- 法定节假日内置 2024-2027 年数据

使用方式：
    from market_schedule import is_trading_time, get_market_status_text
    if is_trading_time():
        fetch_data()
"""

import datetime
from typing import Literal

# ══════════════════════════════════════════════════════════════
# A 股交易时段（北京时间）
# ══════════════════════════════════════════════════════════════
MORNING_OPEN = datetime.time(9, 15)
MORNING_CLOSE = datetime.time(11, 30)
AFTERNOON_OPEN = datetime.time(13, 0)
AFTERNOON_CLOSE = datetime.time(15, 0)

# ══════════════════════════════════════════════════════════════
# A 股法定节假日（周末已通过 weekday 排除，这里只存工作日调休放假）
# 格式：set of "YYYY-MM-DD"
# 数据来源：国务院办公厅发布
# ══════════════════════════════════════════════════════════════
# 2024 年
HOLIDAYS_2024 = {
    # 元旦
    "2024-01-01",
    # 春节
    "2024-02-09", "2024-02-10", "2024-02-11", "2024-02-12", "2024-02-13",
    "2024-02-14", "2024-02-15", "2024-02-16",
    # 清明节
    "2024-04-04", "2024-04-05", "2024-04-06",
    # 劳动节
    "2024-05-01", "2024-05-02", "2024-05-03", "2024-05-04", "2024-05-05",
    # 端午节
    "2024-06-08", "2024-06-09", "2024-06-10",
    # 中秋节
    "2024-09-15", "2024-09-16", "2024-09-17",
    # 国庆节
    "2024-10-01", "2024-10-02", "2024-10-03", "2024-10-04",
    "2024-10-05", "2024-10-06", "2024-10-07",
}

# 2025 年
HOLIDAYS_2025 = {
    # 元旦
    "2025-01-01",
    # 春节
    "2025-01-28", "2025-01-29", "2025-01-30", "2025-01-31", "2025-02-01",
    "2025-02-02", "2025-02-03", "2025-02-04",
    # 清明节
    "2025-04-04", "2025-04-05", "2025-04-06",
    # 劳动节
    "2025-05-01", "2025-05-02", "2025-05-03", "2025-05-04", "2025-05-05",
    # 端午节
    "2025-05-31", "2025-06-01", "2025-06-02",
    # 中秋 + 国庆
    "2025-10-01", "2025-10-02", "2025-10-03", "2025-10-04",
    "2025-10-05", "2025-10-06", "2025-10-07", "2025-10-08",
}

# 2026 年
HOLIDAYS_2026 = {
    # 元旦
    "2026-01-01", "2026-01-02", "2026-01-03",
    # 春节（预估）
    "2026-02-16", "2026-02-17", "2026-02-18", "2026-02-19", "2026-02-20",
    # 清明节（预估）
    "2026-04-04", "2026-04-05", "2026-04-06",
    # 劳动节（预估）
    "2026-05-01", "2026-05-02", "2026-05-03", "2026-05-04", "2026-05-05",
    # 端午节（预估）
    "2026-06-19", "2026-06-20", "2026-06-21",
    # 中秋节（预估）
    "2026-09-25", "2026-09-26", "2026-09-27",
    # 国庆节（预估）
    "2026-10-01", "2026-10-02", "2026-10-03", "2026-10-04",
    "2026-10-05", "2026-10-06", "2026-10-07",
}

# 2027 年（预估）
HOLIDAYS_2027 = {
    # 元旦
    "2027-01-01",
    # 春节（预估）
    "2027-02-06", "2027-02-07", "2027-02-08", "2027-02-09", "2027-02-10",
}

# 合并所有年份
ALL_HOLIDAYS = HOLIDAYS_2024 | HOLIDAYS_2025 | HOLIDAYS_2026 | HOLIDAYS_2027

# ══════════════════════════════════════════════════════════════
# 调休上班日（周末但股市开盘）
# 格式：set of "YYYY-MM-DD"
# ══════════════════════════════════════════════════════════════
# 2024 年
WORKDAYS_2024 = {
    "2024-02-04", "2024-02-18",  # 春节调休
    "2024-04-07",                   # 清明调休
    "2024-04-28",                   # 劳动节调休
    "2024-05-11",                   # 劳动节调休
    "2024-09-14",                   # 中秋调休
    "2024-09-29",                   # 国庆调休
    "2024-10-12",                   # 国庆调休
}

# 2025 年
WORKDAYS_2025 = {
    "2025-01-26",  # 春节调休
    "2025-02-08",  # 春节调休
    "2025-04-27",  # 劳动节调休
    "2025-09-28",  # 国庆调休
    "2025-10-11",  # 国庆调休
}

# 2026 年（预估）
WORKDAYS_2026 = {
    "2026-02-14",  # 春节调休（预估）
    "2026-02-15",  # 春节调休（预估）
    "2026-10-10",  # 国庆调休（预估，周六）
}

ALL_WORKDAYS = WORKDAYS_2024 | WORKDAYS_2025 | WORKDAYS_2026


# ══════════════════════════════════════════════════════════════
# 核心判断函数
# ══════════════════════════════════════════════════════════════
def _is_workday(dt: datetime.datetime | datetime.date) -> bool:
    """
    判断指定日期是否为工作日（考虑周末 + 法定节假日 + 调休）。
    周末默认休市，除非在调休上班日列表中。
    工作日默认开市，除非在法定节假日列表中。
    """
    date_str = dt.strftime("%Y-%m-%d")
    weekday = dt.weekday()  # 0=周一, 6=周日

    if weekday >= 5:
        # 周末：检查是否为调休上班日
        return date_str in ALL_WORKDAYS
    else:
        # 工作日：检查是否为法定节假日
        return date_str not in ALL_HOLIDAYS


def _is_in_trading_session(t: datetime.time) -> bool:
    """判断当前时间是否在 A 股交易时段内"""
    return (MORNING_OPEN <= t <= MORNING_CLOSE) or (AFTERNOON_OPEN <= t <= AFTERNOON_CLOSE)


def is_trading_time(now: datetime.datetime | None = None) -> bool:
    """
    综合判断当前时刻是否在 A 股可交易时段内。

    Args:
        now: 可选的 datetime 对象，默认使用当前时间（用于测试注入）

    Returns:
        True 表示当前处于交易时段，应拉取数据
    """
    if now is None:
        now = datetime.datetime.now()

    return _is_workday(now) and _is_in_trading_session(now.time())


def get_market_status(now: datetime.datetime | None = None) -> Literal["trading", "closed", "holiday", "weekend"]:
    """
    获取当前市场状态的详细分类。

    Returns:
        "trading": 交易时段
        "closed": 交易日但非交易时段（盘前/午休/盘后）
        "holiday": 法定节假日
        "weekend": 周末（非调休）
    """
    if now is None:
        now = datetime.datetime.now()

    date_str = now.strftime("%Y-%m-%d")
    weekday = now.weekday()
    t = now.time()

    # 法定节假日
    if date_str in ALL_HOLIDAYS:
        return "holiday"

    # 周末
    if weekday >= 5 and date_str not in ALL_WORKDAYS:
        return "weekend"

    # 工作日
    if _is_in_trading_session(t):
        return "trading"
    return "closed"


def get_market_status_text(now: datetime.datetime | None = None) -> str:
    """
    获取面向用户显示的市场状态文字。

    Returns:
        "交易中" / "已收盘" / "午间休市" / "未开盘" / "周末休市" / "节假日休市"
    """
    if now is None:
        now = datetime.datetime.now()

    status = get_market_status(now)
    t = now.time()

    if status == "trading":
        return "交易中"

    if status == "holiday":
        return "节假日休市"

    if status == "weekend":
        return "周末休市"

    # status == "closed" — 交易日但非交易时段
    if t < MORNING_OPEN:
        return "未开盘"
    if MORNING_CLOSE < t < AFTERNOON_OPEN:
        return "午间休市"
    return "已收盘"


def format_last_fetch_time(dt: datetime.datetime | None) -> str:
    """
    格式化最后拉取时间用于 UI 显示。
    输入 None 时返回 "暂无数据"。
    """
    if dt is None:
        return "暂无数据"
    return dt.strftime("%H:%M:%S")
