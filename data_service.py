"""
ITGeekerIndustryWidget 数据服务层

职责：
- 与东方财富 API 通信，获取行业板块及成分股数据
- 错误可观测（日志完整）、支持热更新 API 节点
"""

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import urllib3

from constants import (
    REQUEST_TIMEOUT,
    REQUEST_HEADERS,
    INDUSTRY_API_PARAMS,
    load_api_config,
    save_api_config,
    ApiConfig,
)
from logger import get_logger

# ── 模块级 logger ─────────────────────────────────────────────
logger = get_logger("itgeeker.data_service")

# 禁用 SSL 证书验证警告
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ══════════════════════════════════════════════════════════════
# Session 配置（带重试，专为 PyInstaller 打包优化）
# ══════════════════════════════════════════════════════════════

def _create_session() -> requests.Session:
    """
    创建配置好的 requests Session。
    专为 PyInstaller 打包后运行优化：
    - 禁用环境变量代理（避免系统代理干扰）
    - 使用 certifi 提供的 CA 证书（兼容打包后缺少系统证书的情况）
    - 自动处理 SSL，降级到 HTTP/1.1 兼容模式
    """
    session = requests.Session()

    # 禁用系统代理，避免打包后代理配置导致连接失败
    session.trust_env = False

    # 使用 certifi 证书（requests 依赖），兼容打包后环境
    try:
        import certifi
        session.verify = certifi.where()
    except (ImportError, Exception):
        # 降级：禁用 SSL 验证
        session.verify = False
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    adapter = HTTPAdapter(
        max_retries=Retry(
            total=3,
            backoff_factor=0.5,
            status_forcelist=[502, 503, 504],
            allowed_methods=["GET"],
            raise_on_status=False,
        ),
        pool_connections=4,
        pool_maxsize=8,
        pool_block=False,
    )
    session.mount("https://", adapter)
    session.mount("http://", adapter)

    return session


# 模块级 Session（在首次调用时延迟初始化）
_SESSION: requests.Session | None = None


def _get_session() -> requests.Session:
    """获取或创建 Session（延迟初始化）"""
    global _SESSION
    if _SESSION is None:
        _SESSION = _create_session()
    return _SESSION


# ══════════════════════════════════════════════════════════════
# 类型定义
# ══════════════════════════════════════════════════════════════
class IndustryItem:
    """单个行业板块数据"""
    __slots__ = ("name", "code", "change_percent")

    def __init__(self, name: str, code: str, change_percent: float):
        self.name: str = name
        self.code: str = code
        self.change_percent: float = change_percent

    def to_dict(self) -> dict[str, str | float]:
        return {"name": self.name, "code": self.code, "change_percent": self.change_percent}

    def __repr__(self) -> str:
        return f"IndustryItem({self.name!r}, {self.change_percent:+.2f}%)"


class IndustryDataResult:
    """行业板块查询结果"""
    __slots__ = ("top", "bottom")

    def __init__(self, top: list[IndustryItem], bottom: list[IndustryItem]):
        self.top: list[IndustryItem] = top
        self.bottom: list[IndustryItem] = bottom

    def to_dict(self) -> dict[str, list[dict[str, str | float]]]:
        return {"top": [i.to_dict() for i in self.top], "bottom": [i.to_dict() for i in self.bottom]}


class StockItem:
    """成分股数据"""
    __slots__ = ("code", "name", "price", "change", "change_percent")

    def __init__(self, code: str, name: str, price: float | str,
                 change: float | int, change_percent: float):
        self.code: str = code
        self.name: str = name
        self.price: float | str = price
        self.change: float | int = change
        self.change_percent: float = change_percent

    def to_dict(self) -> dict[str, str | float | int]:
        return {
            "code": self.code,
            "name": self.name,
            "price": self.price,
            "change": self.change,
            "change_percent": self.change_percent,
        }


# ══════════════════════════════════════════════════════════════
# 工具函数
# ══════════════════════════════════════════════════════════════
def _format_stock_code(raw_code: str, market: int | None) -> str:
    """
    将东方财富原始股票代码转换为标准格式。
    market（f13）: 1=上海(SH), 0=深圳(SZ), 90=行业板块（无后缀）
    """
    if market == 1:
        return f"{raw_code}.sh"
    elif market == 0:
        return f"{raw_code}.sz"
    return raw_code  # 行业板块及其他类型保留原始代码


def _get_api_config() -> ApiConfig:
    """运行时获取 API 配置（从文件或默认值）"""
    return load_api_config()


# ══════════════════════════════════════════════════════════════
# 核心 API 函数
# ══════════════════════════════════════════════════════════════
def fetch_industry_data(top_n: int = 10) -> dict[str, list[dict[str, str | float]]]:
    """
    获取东方财富行业板块涨跌幅排行。

    Args:
        top_n: 返回最高 / 最低各 top_n 条

    Returns:
        {"top": [IndustryItem, ...], "bottom": [IndustryItem, ...]}
        若所有节点均失败，返回 {"top": [], "bottom": []}
    """
    cfg = _get_api_config()
    nodes: list[str] = cfg.get("api_nodes", ["push2delay.eastmoney.com"])
    timeout: int = cfg.get("request_timeout", REQUEST_TIMEOUT)

    url_base = "https://{node}/api/qt/clist/get?"
    full_params = f"{INDUSTRY_API_PARAMS}"

    for node in nodes:
        url = url_base.format(node=node) + full_params
        try:
            logger.debug("正在请求节点: %s", node)
            response = _get_session().get(url, headers=REQUEST_HEADERS, timeout=timeout)
            response.raise_for_status()
            data = response.json()

            if not (data.get("data") and data["data"].get("diff")):
                logger.warning("节点 %s 返回数据格式异常（无 diff 字段）", node)
                continue

            items = data["data"]["diff"]

            # ── 数据解析与过滤 ───────────────────────────────
            valid_items: list[IndustryItem] = []
            for item in items:
                f3 = item.get("f3")
                f14 = item.get("f14")
                if f3 is not None and f14 is not None:
                    valid_items.append(IndustryItem(
                        name=str(f14),
                        code=_format_stock_code(str(item.get("f12", "")), item.get("f13")),
                        change_percent=float(f3),
                    ))

            if not valid_items:
                logger.warning("节点 %s 返回了空数据（diff 全部被过滤）", node)
                continue

            valid_items.sort(key=lambda x: x.change_percent, reverse=True)

            # ── bottom 逻辑：优先取下跌板块（change_percent < 0），不足再用涨幅最低的补齐 ──
            down_items = [it for it in valid_items if it.change_percent < 0]
            up_items_sorted = sorted(
                [it for it in valid_items if it.change_percent >= 0],
                key=lambda x: x.change_percent,
            )

            if down_items:
                # 有下跌板块：跌幅最大者在前（升序）
                down_items_sorted = sorted(down_items, key=lambda x: x.change_percent)
                if len(down_items_sorted) >= top_n:
                    bottom_list = down_items_sorted[:top_n]
                else:
                    # 不足 top_n，用涨幅最低的（升序正值）补齐
                    need = top_n - len(down_items_sorted)
                    bottom_list = down_items_sorted + up_items_sorted[:need]
            else:
                # 全市场上涨：bottom 返回空列表，由 UI 层显示"今日无下跌板块"提示
                bottom_list = []

            result = IndustryDataResult(
                top=valid_items[:top_n],
                bottom=bottom_list,
            )

            logger.info(
                "成功获取行业数据: top=%d, bottom=%d（下跌=%d, 节点: %s）",
                len(result.top), len(result.bottom), len(down_items), node
            )
            return result.to_dict()

        # ── 精确异常处理：区分不同失败原因 ─────────────────
        except requests.ConnectionError as e:
            logger.warning("节点 %s 连接失败: %s，尝试下一个节点", node, e)
            continue

        except requests.Timeout:
            logger.warning("节点 %s 请求超时（%ds），尝试下一个节点", node, timeout)
            continue

        except requests.HTTPError as e:
            logger.warning("节点 %s HTTP 错误 %s: %s", node, e.response.status_code, e)
            continue

        except (ValueError, TypeError) as e:
            # JSON 解析失败或类型转换失败
            logger.error("节点 %s 数据解析失败（类型错误）: %s", node, e)
            continue

        except Exception as e:
            # 真正未预期的异常：记录完整堆栈，保留现场
            logger.exception("fetch_industry_data 在节点 %s 发生未预期异常", node)
            continue

    # 所有节点均失败
    logger.error("所有 API 节点均请求失败，请检查网络或更新 api_config.json")
    return {"top": [], "bottom": []}


def fetch_stocks_by_industry(industry_code: str) -> list[dict[str, str | float | int]]:
    """
    根据行业代码获取成分股列表。

    Args:
        industry_code: 行业板块代码，如 "BK1305"

    Returns:
        list[StockItem] 成分股列表
    """
    cfg = _get_api_config()
    nodes: list[str] = cfg.get("api_nodes", ["push2delay.eastmoney.com"])
    timeout: int = cfg.get("request_timeout", REQUEST_TIMEOUT)

    params = f"pn=1&pz=200&po=1&np=1&ut=bd1d9ddb04089700cf9c27f6f7426281&fltt=2&invt=2&fid=f3&fs=b:{industry_code}+f:!50"

    for node in nodes:
        url = f"https://{node}/api/qt/clist/get?{params}"
        try:
            logger.debug("正在请求成分股: 行业=%s, 节点=%s", industry_code, node)
            response = _get_session().get(url, headers=REQUEST_HEADERS, timeout=timeout)
            response.raise_for_status()
            data = response.json()

            if not (data.get("data") and data["data"].get("diff")):
                logger.warning("成分股请求节点 %s 返回格式异常", node)
                continue

            items = data["data"]["diff"]
            result: list[dict] = []

            for item in items:
                raw_code = str(item.get("f12", ""))
                name = str(item.get("f14", ""))
                if not (raw_code and name):
                    continue

                stock = StockItem(
                    code=_format_stock_code(raw_code, item.get("f13")),
                    name=name,
                    price=item.get("f2") if item.get("f2") is not None else "-",
                    change=item.get("f4", 0) or 0,
                    change_percent=item.get("f3", 0) or 0,
                )
                result.append(stock.to_dict())

            logger.info("获取成分股 %s 成功，共 %d 只（节点: %s）", industry_code, len(result), node)
            return result

        except requests.ConnectionError as e:
            logger.warning("成分股请求节点 %s 连接失败: %s，尝试下一个", node, e)
            continue

        except requests.Timeout:
            logger.warning("成分股请求节点 %s 超时，尝试下一个节点", node)
            continue

        except requests.HTTPError as e:
            logger.warning("成分股请求节点 %s HTTP 错误: %s", node, e)
            continue

        except Exception as e:
            logger.exception("fetch_stocks_by_industry(%s) 在节点 %s 发生未预期异常", industry_code, node)
            continue

    logger.error("成分股行业 %s 所有节点均失败", industry_code)
    return []


# ══════════════════════════════════════════════════════════════
# 调试入口
# ══════════════════════════════════════════════════════════════
if __name__ == "__main__":
    import json
    print(json.dumps(fetch_industry_data(5), indent=2, ensure_ascii=False))
