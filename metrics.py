"""
OpenClaw Observability - Metrics Module

智能体性能指标模块，支持计时器、计数器、Gauge。
"""

from __future__ import annotations

import json
import statistics
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Generator, Optional
import logging

log = logging.getLogger("observability.metrics")


@dataclass
class TimerValue:
    """计时器指标值"""
    count: int = 0
    total_ms: float = 0.0
    min_ms: float = float("inf")
    max_ms: float = 0.0
    values: list[float] = field(default_factory=list)
    
    def record(self, ms: float) -> None:
        self.count += 1
        self.total_ms += ms
        self.min_ms = min(self.min_ms, ms)
        self.max_ms = max(self.max_ms, ms)
        self.values.append(ms)
    
    @property
    def avg_ms(self) -> float:
        if self.count == 0:
            return 0.0
        return self.total_ms / self.count
    
    @property
    def p50_ms(self) -> float:
        if not self.values:
            return 0.0
        return statistics.median(self.values)
    
    @property
    def p95_ms(self) -> float:
        if not self.values:
            return 0.0
        sorted_vals = sorted(self.values)
        idx = int(len(sorted_vals) * 0.95)
        return sorted_vals[min(idx, len(sorted_vals) - 1)]
    
    def to_dict(self) -> dict:
        return {
            "count": self.count,
            "total_ms": round(self.total_ms, 2),
            "avg_ms": round(self.avg_ms, 2),
            "min_ms": round(self.min_ms, 2) if self.min_ms != float("inf") else 0,
            "max_ms": round(self.max_ms, 2),
            "p50_ms": round(self.p50_ms, 2),
            "p95_ms": round(self.p95_ms, 2),
        }


@dataclass
class CounterValue:
    """计数器指标值"""
    value: int = 0
    
    def increment(self, delta: int = 1) -> None:
        self.value += delta
    
    def to_dict(self) -> dict:
        return {"value": self.value}


@dataclass
class GaugeValue:
    """Gauge 指标值"""
    value: float = 0.0
    last_updated: Optional[str] = None
    
    def set(self, value: float) -> None:
        self.value = value
        self.last_updated = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    
    def to_dict(self) -> dict:
        return {
            "value": self.value,
            "last_updated": self.last_updated,
        }


class Metrics:
    """
    性能指标收集器
    
    功能:
    - 计时器：测量操作耗时（支持统计：avg/min/max/p95）
    - 计数器：统计事件次数
    - Gauge：记录瞬时值
    - 导出为 JSON
    - 写入文件
    
    用法:
        metrics = Metrics()
        
        # 计时器
        with metrics.timer("api_call"):
            response = api.request()
        
        # 计数器
        metrics.increment("events_processed")
        metrics.increment("bytes_sent", 1024)
        
        # Gauge
        metrics.gauge("queue_size", 42)
        
        # 获取所有指标
        all_metrics = metrics.get_all()
        
        # 写入文件
        metrics.write_file("/tmp/metrics.json")
    """
    
    def __init__(self, prefix: str = ""):
        """
        初始化指标收集器
        
        Args:
            prefix: 指标名称前缀
        """
        self.prefix = prefix
        self._timers: dict[str, TimerValue] = {}
        self._counters: dict[str, CounterValue] = {}
        self._gauges: dict[str, GaugeValue] = {}
        self._start_time = time.time()
    
    # -----------------------------------------------------------------------
    # Timer
    # -----------------------------------------------------------------------
    
    @contextmanager
    def timer(self, name: str) -> Generator[None, None, None]:
        """
        计时器上下文管理器
        
        Args:
            name: 计时器名称
        
        用法:
            with metrics.timer("api_call"):
                do_something()
        """
        full_name = self._full_name(name)
        start = time.perf_counter()
        
        try:
            yield
        finally:
            elapsed_ms = (time.perf_counter() - start) * 1000
            self._record_timer(full_name, elapsed_ms)
    
    def record_time(self, name: str, ms: float) -> None:
        """
        直接记录时间
        
        Args:
            name: 计时器名称
            ms: 耗时（毫秒）
        """
        full_name = self._full_name(name)
        self._record_timer(full_name, ms)
    
    def _record_timer(self, name: str, ms: float) -> None:
        if name not in self._timers:
            self._timers[name] = TimerValue()
        self._timers[name].record(ms)
        log.debug("Timer %s: %.2fms", name, ms)
    
    # -----------------------------------------------------------------------
    # Counter
    # -----------------------------------------------------------------------
    
    def increment(self, name: str, delta: int = 1) -> None:
        """
        计数器增加
        
        Args:
            name: 计数器名称
            delta: 增量（默认 1）
        """
        full_name = self._full_name(name)
        if full_name not in self._counters:
            self._counters[full_name] = CounterValue()
        self._counters[full_name].increment(delta)
        log.debug("Counter %s: %d", full_name, self._counters[full_name].value)
    
    def decrement(self, name: str, delta: int = 1) -> None:
        """计数器减少"""
        self.increment(name, -delta)
    
    # -----------------------------------------------------------------------
    # Gauge
    # -----------------------------------------------------------------------
    
    def gauge(self, name: str, value: float) -> None:
        """
        设置 Gauge 值
        
        Args:
            name: Gauge 名称
            value: 值
        """
        full_name = self._full_name(name)
        if full_name not in self._gauges:
            self._gauges[full_name] = GaugeValue()
        self._gauges[full_name].set(value)
        log.debug("Gauge %s: %s", full_name, value)
    
    # -----------------------------------------------------------------------
    # Export
    # -----------------------------------------------------------------------
    
    def get_all(self) -> dict[str, Any]:
        """
        获取所有指标
        
        Returns:
            指标字典
        """
        uptime = time.time() - self._start_time
        
        return {
            "uptime_seconds": round(uptime, 2),
            "timers": {k: v.to_dict() for k, v in self._timers.items()},
            "counters": {k: v.to_dict() for k, v in self._counters.items()},
            "gauges": {k: v.to_dict() for k, v in self._gauges.items()},
        }
    
    def get_timer(self, name: str) -> Optional[TimerValue]:
        """获取指定计时器"""
        return self._timers.get(self._full_name(name))
    
    def get_counter(self, name: str) -> Optional[CounterValue]:
        """获取指定计数器"""
        return self._counters.get(self._full_name(name))
    
    def get_gauge(self, name: str) -> Optional[GaugeValue]:
        """获取指定 Gauge"""
        return self._gauges.get(self._full_name(name))
    
    def write_file(self, path: str | Path) -> None:
        """
        写入指标文件
        
        Args:
            path: 文件路径
        """
        path = Path(path)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(self.get_all(), ensure_ascii=False, indent=2))
            log.debug("Metrics written to %s", path)
        except Exception as e:
            log.error("Failed to write metrics: %s", e)
    
    def reset(self) -> None:
        """重置所有指标"""
        self._timers.clear()
        self._counters.clear()
        self._gauges.clear()
        self._start_time = time.time()
        log.info("Metrics reset")
    
    # -----------------------------------------------------------------------
    # Internal
    # -----------------------------------------------------------------------
    
    def _full_name(self, name: str) -> str:
        """获取完整指标名称"""
        if self.prefix:
            return f"{self.prefix}.{name}"
        return name


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    """CLI 测试"""
    import argparse
    import random
    
    p = argparse.ArgumentParser(description="Metrics CLI")
    p.add_argument("--test", action="store_true", help="Run test")
    p.add_argument("--file", default="/tmp/metrics.json", help="Output file")
    
    args = p.parse_args()
    
    logging.basicConfig(level=logging.DEBUG)
    
    metrics = Metrics(prefix="test")
    
    # 模拟一些计时
    for _ in range(10):
        with metrics.timer("operation"):
            time.sleep(random.uniform(0.01, 0.05))
    
    # 模拟计数
    for _ in range(5):
        metrics.increment("events")
    
    metrics.increment("bytes", 1024 * 10)
    
    # 模拟 Gauge
    metrics.gauge("queue_size", 42)
    metrics.gauge("memory_mb", 128.5)
    
    # 输出
    print("All metrics:")
    print(json.dumps(metrics.get_all(), indent=2))
    
    # 写入文件
    metrics.write_file(args.file)
    print(f"\nMetrics written to {args.file}")


if __name__ == "__main__":
    main()
