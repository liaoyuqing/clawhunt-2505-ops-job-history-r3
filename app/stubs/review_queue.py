"""S5-GW 复核队列接口桩：只提供批量草稿状态查询，并记录调用次数。"""
from __future__ import annotations

from collections.abc import Iterable

DRAFT_STATUS_UNKNOWN = "unknown"


class ReviewQueueStub:
    """批量查询草稿状态。真实对接点：POST 复核队列的草稿状态批量接口。

    batch_calls / batch_sizes / single_calls 用于测试断言：一页任务只允许一次
    批量调用；单条查询只作为反面对照存在，业务代码不得使用。
    """

    name = "review_queue"

    def __init__(
        self,
        statuses: dict[str, str] | None = None,
        *,
        batch_limit: int = 100,
    ) -> None:
        self._statuses = dict(statuses or {})
        self.batch_limit = batch_limit
        self.batch_calls = 0
        self.batch_sizes: list[int] = []
        self.single_calls = 0

    def set_status(self, draft_id: str, status: str) -> None:
        self._statuses[str(draft_id)] = status

    def batch_get_draft_status(
        self, draft_ids: Iterable[object]
    ) -> dict[str, str]:
        """一次调用返回本页全部草稿状态；draft_ids 先去重。"""
        unique = list(dict.fromkeys(str(item) for item in draft_ids))
        if len(unique) > self.batch_limit:
            raise ValueError(
                "单次批量查询不能超过 " + str(self.batch_limit) + " 个草稿"
            )
        self.batch_calls += 1
        self.batch_sizes.append(len(unique))
        return {item: self._statuses.get(item, DRAFT_STATUS_UNKNOWN) for item in unique}

    def get_draft_status(self, draft_id: object) -> str:
        """单条查询，仅供反面对照使用。"""
        self.single_calls += 1
        return self._statuses.get(str(draft_id), DRAFT_STATUS_UNKNOWN)

    def reset_counters(self) -> None:
        self.batch_calls = 0
        self.batch_sizes = []
        self.single_calls = 0

