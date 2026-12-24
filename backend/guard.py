"""防连点 / 限流的小护栏（进程内，单实例桌面应用足够）。

两个用途：
1. 防重复提交：同一个用户点同一个 AI 生成按钮，第二次请求在第一个没跑完时直接 409，
   既不重复烧钱，也不会生成两份计划。
2. 登录限流：同一用户名短时间内失败太多次就短暂锁定，抵御在线爆破。

注意：进程内状态，多实例部署要到网关层做；桌面版天然单实例。
"""

from __future__ import annotations

import threading
import time

from fastapi import HTTPException


class _Guard:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._inflight: dict[str, float] = {}
        self._failures: dict[str, list[float]] = {}

    # ---------- 防重复提交 ----------
    def try_acquire(self, key: str, *, ttl: float = 300.0) -> bool:
        """拿到锁返回 True；已有同 key 请求在跑（且未超时）返回 False。"""
        now = time.time()
        with self._lock:
            started = self._inflight.get(key)
            if started is not None and now - started < ttl:
                return False
            self._inflight[key] = now
            return True

    def release(self, key: str) -> None:
        with self._lock:
            self._inflight.pop(key, None)

    # ---------- 登录失败计数 ----------
    def record_failure(self, key: str) -> None:
        now = time.time()
        with self._lock:
            recent = [t for t in self._failures.get(key, []) if now - t < 900]
            recent.append(now)
            self._failures[key] = recent

    def clear_failures(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    def is_locked(self, key: str, *, limit: int = 10, window: float = 900.0) -> bool:
        now = time.time()
        with self._lock:
            recent = [t for t in self._failures.get(key, []) if now - t < window]
            self._failures[key] = recent
            return len(recent) >= limit


guard = _Guard()


class InflightGuard:
    """with 用法：拿不到就 409，正常结束/异常都会释放。"""

    def __init__(self, key: str, detail: str = "上一次请求还在处理中，请稍等再试，不要重复提交") -> None:
        self.key = key
        self.detail = detail
        self.acquired = False

    def __enter__(self) -> "InflightGuard":
        if not guard.try_acquire(self.key):
            raise HTTPException(status_code=409, detail=self.detail)
        self.acquired = True
        return self

    def __exit__(self, *exc_info) -> None:
        if self.acquired:
            guard.release(self.key)
