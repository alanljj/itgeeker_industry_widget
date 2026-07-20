"""
ITGeekerIndustryWidget 异步工作线程

所有网络请求（HTTP API 调用）必须在后台线程执行，
通过 signal/slot 与主线程 UI 通信，避免界面冻结。

用法示例：
    worker = DataFetchWorker(top_n=10)
    worker.data_ready.connect(self._on_data_ready)
    worker.error.connect(self._on_fetch_error)
    worker.start()
"""

from PySide6.QtCore import QThread, Signal, QObject

from data_service import fetch_industry_data, fetch_stocks_by_industry
from logger import get_logger

logger = get_logger("itgeeker.workers")


# ══════════════════════════════════════════════════════════════
# 行业板块数据 Worker
# ══════════════════════════════════════════════════════════════
class DataFetchWorker(QThread):
    """
    后台线程：获取行业板块涨跌幅数据。

    Signals:
        data_ready(dict): 数据获取成功，携带完整结果
        error(str): 所有节点均失败时的错误信息
    """
    data_ready = Signal(dict)   # {"top": [...], "bottom": [...]}
    error = Signal(str)         # 错误描述字符串

    def __init__(self, top_n: int = 10, parent: QObject | None = None):
        super().__init__(parent)
        self.top_n = top_n
        logger.debug("DataFetchWorker 初始化，top_n=%d", top_n)

    def run(self) -> None:
        """在线程内执行数据获取，不阻塞主线程"""
        try:
            logger.info("开始后台获取行业数据，top_n=%d", self.top_n)
            result = fetch_industry_data(self.top_n)

            if result.get("top") and result.get("bottom"):
                logger.info("后台数据获取成功，top=%d, bottom=%d",
                            len(result["top"]), len(result["bottom"]))
                self.data_ready.emit(result)
            else:
                msg = "API 返回空数据"
                logger.warning(msg)
                self.error.emit(msg)
        except Exception as e:
            logger.exception("DataFetchWorker.run() 发生未预期异常")
            self.error.emit(f"数据获取异常: {e}")


# ══════════════════════════════════════════════════════════════
# 成分股数据 Worker
# ══════════════════════════════════════════════════════════════
class StockFetchWorker(QThread):
    """
    后台线程：获取指定行业的成分股列表。

    Signals:
        data_ready(list[dict]): 成分股列表
        error(str): 错误描述
    """
    data_ready = Signal(list)   # list[dict[...]]
    error = Signal(str)

    def __init__(self, industry_code: str, industry_name: str = "", parent: QObject | None = None):
        super().__init__(parent)
        self.industry_code = industry_code
        self.industry_name = industry_name
        logger.debug("StockFetchWorker 初始化，code=%s, name=%s", industry_code, industry_name)

    def run(self) -> None:
        try:
            logger.info("开始后台获取成分股，industry=%s(%s)",
                        self.industry_name, self.industry_code)
            result = fetch_stocks_by_industry(self.industry_code)

            if result:
                logger.info("成分股获取成功，共 %d 只", len(result))
                self.data_ready.emit(result)
            else:
                msg = "成分股数据为空"
                logger.warning(msg)
                self.error.emit(msg)
        except Exception as e:
            logger.exception("StockFetchWorker.run() 发生未预期异常")
            self.error.emit(f"成分股获取异常: {e}")
