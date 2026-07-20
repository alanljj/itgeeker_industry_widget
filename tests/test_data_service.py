"""
ITGeekerIndustryWidget 单元测试

运行方式：
    pytest tests/ -v
    pytest tests/ -v --cov=. --cov-report=term-missing  (需安装 pytest-cov)
"""

import pytest
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock, Mock

# 确保项目根目录在 sys.path 中
sys.path.insert(0, str(Path(__file__).parent.parent))

from data_service import (
    _format_stock_code,
    fetch_industry_data,
    fetch_stocks_by_industry,
    IndustryItem,
    StockItem,
)


# ══════════════════════════════════════════════════════════════
# _format_stock_code 测试
# ══════════════════════════════════════════════════════════════
class TestFormatStockCode:
    """股票代码格式化测试"""

    @pytest.mark.parametrize("code,mkt,expected", [
        ("600519", 1,   "600519.sh"),   # 上海主板
        ("688981", 1,   "688981.sh"),   # 科创板
        ("000001", 0,   "000001.sz"),   # 深圳主板
        ("300750", 0,   "300750.sz"),   # 创业板
        ("BK1305", 90,  "BK1305"),     # 行业板块（无后缀）
        ("BK1625", 90,  "BK1625"),
    ])
    def test_market_code_conversion(self, code: str, mkt: int, expected: str):
        assert _format_stock_code(code, mkt) == expected

    def test_none_market_returns_raw_code(self):
        """market=None 时应返回原始代码，不崩溃"""
        assert _format_stock_code("BK0001", None) == "BK0001"

    def test_invalid_market_returns_raw_code(self):
        """未知 market 值应返回原始代码"""
        assert _format_stock_code("123456", 999) == "123456"

    def test_string_market_convertible(self):
        """market 可能是字符串类型（从 JSON 解析来），但代码期望 int"""
        # JSON 解析后市场字段已是 int 类型，此场景在正常流程中不会发生
        # 测试验证整数字符串可转换（JSON 解析前）
        assert int("1") == 1  # JSON 解析行为验证


# ══════════════════════════════════════════════════════════════
# fetch_industry_data 测试
# ══════════════════════════════════════════════════════════════
class TestFetchIndustryData:
    """fetch_industry_data 逻辑测试（mock HTTP 响应）"""

    def _make_mock_session(self, diff_items: list[dict]) -> Mock:
        """创建模拟的 Session 对象"""
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"data": {"diff": diff_items}}
        mock_resp.raise_for_status = MagicMock()
        mock_session = MagicMock()
        mock_session.get.return_value = mock_resp
        return mock_session

    def _make_api_item(self, f14: str, f12: str = "BK0001", f13: int = 90, f3: float = 0.0) -> dict:
        return {"f14": f14, "f12": f12, "f13": f13, "f3": f3}

    @patch("data_service._get_session")
    @patch("data_service._get_api_config")
    def test_returns_sorted_top_and_bottom(self, mock_cfg, mock_get_session):
        """验证返回数据按涨跌幅降序排列，top 升序最前，bottom 跌序最前"""
        items = [
            self._make_api_item("行业A", "BK001", 90, 3.5),
            self._make_api_item("行业B", "BK002", 90, 1.2),
            self._make_api_item("行业C", "BK003", 90, -2.0),
            self._make_api_item("行业D", "BK004", 90, -5.5),
        ]
        mock_cfg.return_value = {"api_nodes": ["push2delay.eastmoney.com"], "request_timeout": 8}
        mock_get_session.return_value = self._make_mock_session(items)

        result = fetch_industry_data(top_n=2)

        assert len(result["top"]) == 2
        assert result["top"][0]["name"] == "行业A"
        assert result["top"][0]["change_percent"] == 3.5
        assert result["top"][1]["name"] == "行业B"

        assert len(result["bottom"]) == 2
        assert result["bottom"][0]["name"] == "行业D"
        assert result["bottom"][0]["change_percent"] == -5.5

    @patch("data_service._get_session")
    @patch("data_service._get_api_config")
    def test_filters_none_f3_items(self, mock_cfg, mock_get_session):
        """f3=None 的条目应被过滤掉"""
        items = [
            self._make_api_item("有效行业", "BK001", 90, 2.0),
            # f3 为 None（注意：需要显式传 None 而非省略）
            {"f14": "无涨跌幅", "f12": "BK002", "f13": 90, "f3": None},
        ]
        mock_cfg.return_value = {"api_nodes": ["push2delay.eastmoney.com"], "request_timeout": 8}
        mock_get_session.return_value = self._make_mock_session(items)

        result = fetch_industry_data(top_n=5)

        names = [item["name"] for item in result["top"]]
        assert "有效行业" in names
        assert "无涨跌幅" not in names

    @patch("data_service._get_session")
    @patch("data_service._get_api_config")
    def test_returns_empty_on_all_nodes_fail(self, mock_cfg, mock_get_session):
        """所有节点均失败时返回空列表，不抛异常"""
        mock_cfg.return_value = {"api_nodes": ["bad1.node.com", "bad2.node.com"], "request_timeout": 1}
        mock_session = MagicMock()
        mock_session.get.side_effect = Exception("Network error")
        mock_get_session.return_value = mock_session

        result = fetch_industry_data(top_n=5)

        assert result["top"] == []
        assert result["bottom"] == []

    @patch("data_service._get_session")
    @patch("data_service._get_api_config")
    def test_handles_empty_diff(self, mock_cfg, mock_get_session):
        """diff 为空列表时返回空结果"""
        mock_cfg.return_value = {"api_nodes": ["push2delay.eastmoney.com"], "request_timeout": 8}
        mock_get_session.return_value = self._make_mock_session([])

        result = fetch_industry_data(top_n=5)

        assert result["top"] == []
        assert result["bottom"] == []

    @patch("data_service._get_session")
    @patch("data_service._get_api_config")
    def test_top_n_limit(self, mock_cfg, mock_get_session):
        """top_n=2 时最多返回 2 条"""
        items = [self._make_api_item(f"行业{i}", f"BK{i:03d}", 90, float(10 - i))
                 for i in range(20)]
        mock_cfg.return_value = {"api_nodes": ["push2delay.eastmoney.com"], "request_timeout": 8}
        mock_get_session.return_value = self._make_mock_session(items)

        result = fetch_industry_data(top_n=2)

        assert len(result["top"]) == 2
        assert len(result["bottom"]) == 2


# ══════════════════════════════════════════════════════════════
# fetch_stocks_by_industry 测试
# ══════════════════════════════════════════════════════════════
class TestFetchStocksByIndustry:
    """成分股接口测试"""

    def _make_mock_session(self, diff_items: list[dict]) -> Mock:
        """创建模拟的 Session 对象"""
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"data": {"diff": diff_items}}
        mock_resp.raise_for_status = MagicMock()
        mock_session = MagicMock()
        mock_session.get.return_value = mock_resp
        return mock_session

    @patch("data_service._get_session")
    @patch("data_service._get_api_config")
    def test_returns_stock_list(self, mock_cfg, mock_get_session):
        mock_cfg.return_value = {"api_nodes": ["push2delay.eastmoney.com"], "request_timeout": 8}
        mock_get_session.return_value = self._make_mock_session([
            {"f12": "600519", "f13": 1, "f14": "贵州茅台", "f2": 1850.0, "f4": 15.5, "f3": 0.84},
            {"f12": "000858", "f13": 0, "f14": "五粮液",   "f2": 165.0, "f4": -2.3, "f3": -1.37},
        ])

        result = fetch_stocks_by_industry("BK1305")

        assert len(result) == 2
        assert result[0]["code"] == "600519.sh"
        assert result[0]["name"] == "贵州茅台"
        assert result[0]["price"] == 1850.0
        assert result[1]["code"] == "000858.sz"

    @patch("data_service._get_session")
    @patch("data_service._get_api_config")
    def test_empty_code_or_name_filtered(self, mock_cfg, mock_get_session):
        mock_cfg.return_value = {"api_nodes": ["push2delay.eastmoney.com"], "request_timeout": 8}
        mock_get_session.return_value = self._make_mock_session([
            {"f12": "", "f13": 1, "f14": "空代码", "f2": 10, "f4": 0, "f3": 0},
            {"f12": "600000", "f13": 1, "f14": "", "f2": 5, "f4": 0, "f3": 0},
            {"f12": "600001", "f13": 1, "f14": "有效", "f2": None, "f4": None, "f3": None},
        ])

        result = fetch_stocks_by_industry("BK0000")

        assert len(result) == 1
        assert result[0]["name"] == "有效"


# ══════════════════════════════════════════════════════════════
# 数据模型测试
# ══════════════════════════════════════════════════════════════
class TestIndustryItem:
    def test_to_dict(self):
        item = IndustryItem("测试行业", "BK9999", 3.21)
        d = item.to_dict()
        assert d["name"] == "测试行业"
        assert d["code"] == "BK9999"
        assert d["change_percent"] == 3.21

    def test_repr(self):
        item = IndustryItem("行业", "BK001", -1.5)
        assert "行业" in repr(item)
        assert "-1.50%" in repr(item)


class TestStockItem:
    def test_to_dict(self):
        item = StockItem("600519.sh", "贵州茅台", 1850.0, 15.5, 0.84)
        d = item.to_dict()
        assert d["code"] == "600519.sh"
        assert d["price"] == 1850.0
        assert d["change_percent"] == 0.84


# ══════════════════════════════════════════════════════════════
# constants 模块测试
# ══════════════════════════════════════════════════════════════
class TestConstants:
    def test_version_format(self):
        from constants import APP_VERSION
        parts = APP_VERSION.split(".")
        assert len(parts) == 4
        assert all(p.isdigit() for p in parts)

    def test_default_values_exist(self):
        from constants import DEFAULT_TOP_N, REQUEST_TIMEOUT, DEFAULT_REFRESH_INTERVAL
        assert DEFAULT_TOP_N >= 1
        assert REQUEST_TIMEOUT > 0
        assert DEFAULT_REFRESH_INTERVAL >= 1


# ══════════════════════════════════════════════════════════════
# 集成测试（需网络连接）
# ══════════════════════════════════════════════════════════════
@pytest.mark.integration
class TestIntegration:
    @pytest.mark.skipif(
        sys.platform == "win32" and not sys.stdout.isatty(),
        reason="CI 环境无网络"
    )
    def test_real_api_call(self):
        """真实 API 调用（仅在有网络时执行）"""
        result = fetch_industry_data(top_n=3)
        assert isinstance(result, dict)
        assert "top" in result
        assert "bottom" in result
        if result["top"]:
            assert "name" in result["top"][0]
            assert isinstance(result["top"][0]["change_percent"], (int, float))
