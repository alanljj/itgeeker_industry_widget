"""
ITGeekerIndustryWidget 市场交易时间判断 单元测试
"""

import pytest
import datetime
from market_schedule import (
    is_trading_time,
    get_market_status,
    get_market_status_text,
    format_last_fetch_time,
    _is_workday,
    _is_in_trading_session,
    ALL_HOLIDAYS,
    ALL_WORKDAYS,
)


class TestIsWorkday:
    def test_weekday_normal(self):
        """普通工作日（非节假日）应为 True"""
        # 2024-04-01 是周一，不在节假日列表中
        dt = datetime.datetime(2024, 4, 1, 10, 0)
        assert _is_workday(dt) is True

    def test_weekend_normal(self):
        """普通周末应为 False"""
        dt = datetime.datetime(2024, 4, 6, 10, 0)  # 周六
        assert _is_workday(dt) is False

    def test_holiday_weekday(self):
        """工作日但法定节假日应为 False"""
        # 2024-05-01 劳动节（周三）
        dt = datetime.datetime(2024, 5, 1, 10, 0)
        assert _is_workday(dt) is False

    def test_weekend_makeup_workday(self):
        """周末但调休上班日应为 True"""
        # 2024-04-07 周日但调休上班
        dt = datetime.datetime(2024, 4, 7, 10, 0)
        assert dt.weekday() == 6  # 周日
        assert _is_workday(dt) is True


class TestIsInTradingSession:
    def test_morning_session(self):
        assert _is_in_trading_session(datetime.time(9, 30)) is True
        assert _is_in_trading_session(datetime.time(11, 0)) is True
        assert _is_in_trading_session(datetime.time(11, 30)) is True

    def test_afternoon_session(self):
        assert _is_in_trading_session(datetime.time(13, 0)) is True
        assert _is_in_trading_session(datetime.time(14, 30)) is True
        assert _is_in_trading_session(datetime.time(15, 0)) is True

    def test_morning_boundary_before(self):
        assert _is_in_trading_session(datetime.time(9, 14)) is False

    def test_morning_open_exact(self):
        assert _is_in_trading_session(datetime.time(9, 15)) is True

    def test_lunch_break(self):
        assert _is_in_trading_session(datetime.time(12, 0)) is False

    def test_afternoon_close_exact(self):
        assert _is_in_trading_session(datetime.time(15, 0)) is True

    def test_after_close(self):
        assert _is_in_trading_session(datetime.time(15, 1)) is False


class TestIsTradingTime:
    def test_trading_time_workday(self):
        """工作日上午 10 点应处于交易时段"""
        dt = datetime.datetime(2024, 4, 1, 10, 0)  # 周一
        assert is_trading_time(dt) is True

    def test_trading_time_afternoon(self):
        """工作日下午 14 点应处于交易时段"""
        dt = datetime.datetime(2024, 4, 1, 14, 0)
        assert is_trading_time(dt) is True

    def test_non_trading_time_workday_early(self):
        """工作日早上 8 点不应处于交易时段"""
        dt = datetime.datetime(2024, 4, 1, 8, 0)
        assert is_trading_time(dt) is False

    def test_non_trading_time_holiday(self):
        """节假日不应处于交易时段"""
        dt = datetime.datetime(2024, 10, 1, 10, 0)  # 国庆节
        assert is_trading_time(dt) is False

    def test_non_trading_time_weekend(self):
        """周末不应处于交易时段"""
        dt = datetime.datetime(2024, 4, 6, 10, 0)  # 周六
        assert is_trading_time(dt) is False

    def test_makeup_workday_trading(self):
        """调休周末工作日交易时段应返回 True"""
        dt = datetime.datetime(2024, 4, 7, 10, 0)  # 周日调休
        assert is_trading_time(dt) is True

    def test_makeup_workday_non_trading(self):
        """调休周末工作日非交易时段应返回 False"""
        dt = datetime.datetime(2024, 4, 7, 20, 0)  # 周日调休晚上
        assert is_trading_time(dt) is False


class TestGetMarketStatus:
    def test_trading(self):
        dt = datetime.datetime(2024, 4, 1, 10, 0)
        assert get_market_status(dt) == "trading"

    def test_closed_before_open(self):
        dt = datetime.datetime(2024, 4, 1, 8, 0)
        assert get_market_status(dt) == "closed"

    def test_closed_lunch(self):
        dt = datetime.datetime(2024, 4, 1, 12, 30)
        assert get_market_status(dt) == "closed"

    def test_closed_after_close(self):
        dt = datetime.datetime(2024, 4, 1, 16, 0)
        assert get_market_status(dt) == "closed"

    def test_holiday(self):
        dt = datetime.datetime(2024, 5, 1, 10, 0)
        assert get_market_status(dt) == "holiday"

    def test_weekend(self):
        """2024-04-06 是周六且清明假期，优先判定为 holiday"""
        dt = datetime.datetime(2024, 4, 6, 10, 0)
        assert get_market_status(dt) == "holiday"


class TestGetMarketStatusText:
    def test_trading_text(self):
        dt = datetime.datetime(2024, 4, 1, 10, 0)
        assert get_market_status_text(dt) == "交易中"

    def test_weekend_text(self):
        """2024-04-06 是周六且清明假期，显示节假日休市"""
        dt = datetime.datetime(2024, 4, 6, 10, 0)
        assert get_market_status_text(dt) == "节假日休市"

    def test_holiday_text(self):
        dt = datetime.datetime(2024, 10, 1, 10, 0)
        assert get_market_status_text(dt) == "节假日休市"

    def test_before_open_text(self):
        dt = datetime.datetime(2024, 4, 1, 8, 0)
        assert get_market_status_text(dt) == "未开盘"

    def test_lunch_text(self):
        dt = datetime.datetime(2024, 4, 1, 12, 30)
        assert get_market_status_text(dt) == "午间休市"

    def test_after_close_text(self):
        dt = datetime.datetime(2024, 4, 1, 16, 0)
        assert get_market_status_text(dt) == "已收盘"


class TestFormatLastFetchTime:
    def test_none(self):
        assert format_last_fetch_time(None) == "暂无数据"

    def test_valid_time(self):
        dt = datetime.datetime(2024, 4, 1, 10, 30, 45)
        assert format_last_fetch_time(dt) == "10:30:45"

    def test_midnight(self):
        dt = datetime.datetime(2024, 4, 1, 0, 0, 0)
        assert format_last_fetch_time(dt) == "00:00:00"


class TestHolidayDataIntegrity:
    def test_2025_spring_festival(self):
        """2025 春节包含调休后完整假期"""
        for d in ["2025-01-28", "2025-01-29", "2025-01-30",
                   "2025-01-31", "2025-02-01", "2025-02-02",
                   "2025-02-03", "2025-02-04"]:
            assert d in ALL_HOLIDAYS, f"2025 春节缺少 {d}"

    def test_2025_national_day(self):
        """2025 国庆节假期"""
        for d in ["2025-10-01", "2025-10-02", "2025-10-03", "2025-10-04",
                   "2025-10-05", "2025-10-06", "2025-10-07", "2025-10-08"]:
            assert d in ALL_HOLIDAYS, f"2025 国庆节缺少 {d}"

    def test_no_overlap_between_holidays_and_workdays(self):
        """节假日和调休上班日不应重叠"""
        assert not (ALL_HOLIDAYS & ALL_WORKDAYS), "节假日与调休上班日有重叠"

    def test_current_year_has_data(self):
        """当前年份应有节假日数据"""
        current_year = datetime.datetime.now().year
        year_str = str(current_year)
        has_data = any(d.startswith(year_str) for d in ALL_HOLIDAYS)
        assert has_data, f"缺少 {current_year} 年的节假日数据"
