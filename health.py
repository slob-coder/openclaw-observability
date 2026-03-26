"""
OpenClaw Observability - Health Module

智能体健康检查模块，跟踪连接状态、心跳、错误计数。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
import logging

log = logging.getLogger("observability.health")


@dataclass
class HealthStatus:
    """健康状态数据"""
    status: str  # "healthy" | "degraded" | "unhealthy"
    connected: bool
    last_heartbeat: Optional[float]
    last_error: Optional[float]
    error_count: int
    disconnect_count: int
    uptime_seconds: float
    metadata: dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "connected": self.connected,
            "last_heartbeat": self._format_time(self.last_heartbeat),
            "last_error": self._format_time(self.last_error),
            "error_count": self.error_count,
            "disconnect_count": self.disconnect_count,
            "uptime_seconds": round(self.uptime_seconds, 2),
            "metadata": self.metadata,
        }
    
    @staticmethod
    def _format_time(ts: Optional[float]) -> Optional[str]:
        if ts is None:
            return None
        return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class HealthChecker:
    """
    健康检查器
    
    功能:
    - 跟踪连接状态
    - 记录心跳时间
    - 统计错误/断开次数
    - 生成健康状态报告
    - 写入状态文件供外部监控
    
    用法:
        health = HealthChecker()
        
        # 设置连接状态
        health.set_connected(True)
        
        # 定期记录心跳
        health.record_heartbeat()
        
        # 记录错误
        health.record_error()
        
        # 获取状态
        status = health.get_status()
        print(status)  # {"status": "healthy", ...}
        
        # 写入文件供外部监控
        health.write_status_file("/tmp/health.json")
    """
    
    # 健康判定阈值
    HEARTBEAT_TIMEOUT = 60.0  # 秒，超过此时间无心搏视为不健康
    ERROR_THRESHOLD = 5       # 错误次数超过此值视为 degraded
    
    def __init__(
        self,
        *,
        heartbeat_timeout: float = 60.0,
        error_threshold: int = 5,
        metadata: Optional[dict] = None,
    ):
        """
        初始化健康检查器
        
        Args:
            heartbeat_timeout: 心跳超时时间（秒）
            error_threshold: 错误阈值（超过此值判定为 degraded）
            metadata: 附加元数据
        """
        self.heartbeat_timeout = heartbeat_timeout
        self.error_threshold = error_threshold
        self.metadata = metadata or {}
        
        self._connected: bool = False
        self._last_heartbeat: Optional[float] = None
        self._last_error: Optional[float] = None
        self._error_count: int = 0
        self._disconnect_count: int = 0
        self._start_time: float = time.time()
    
    # -----------------------------------------------------------------------
    # Public API
    # -----------------------------------------------------------------------
    
    def set_connected(self, connected: bool) -> None:
        """
        设置连接状态
        
        Args:
            connected: 是否已连接
        """
        was_disconnected = self._connected is False and connected is True
        self._connected = connected
        
        if not connected:
            self._disconnect_count += 1
            log.warning("Connection lost, disconnect_count=%d", self._disconnect_count)
        else:
            if was_disconnected:
                log.info("Reconnected")
            self.record_heartbeat()  # 连接成功时记录心跳
    
    def record_heartbeat(self) -> None:
        """记录心跳"""
        self._last_heartbeat = time.time()
        log.debug("Heartbeat recorded")
    
    def record_error(self, error: Optional[Exception] = None) -> None:
        """
        记录错误
        
        Args:
            error: 异常对象（可选）
        """
        self._last_error = time.time()
        self._error_count += 1
        log.warning("Error recorded, error_count=%d", self._error_count)
    
    def reset_error_count(self) -> None:
        """重置错误计数"""
        self._error_count = 0
        log.info("Error count reset")
    
    def get_status(self) -> HealthStatus:
        """
        获取健康状态
        
        Returns:
            HealthStatus 对象
        """
        now = time.time()
        uptime = now - self._start_time
        
        # 判定健康状态
        status = self._determine_status()
        
        return HealthStatus(
            status=status,
            connected=self._connected,
            last_heartbeat=self._last_heartbeat,
            last_error=self._last_error,
            error_count=self._error_count,
            disconnect_count=self._disconnect_count,
            uptime_seconds=uptime,
            metadata=self.metadata,
        )
    
    def is_healthy(self) -> bool:
        """是否健康"""
        return self.get_status().status == "healthy"
    
    def write_status_file(self, path: str | Path) -> None:
        """
        写入状态文件
        
        Args:
            path: 文件路径
        """
        path = Path(path)
        status = self.get_status()
        
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(status.to_dict(), ensure_ascii=False, indent=2))
            log.debug("Health status written to %s", path)
        except Exception as e:
            log.error("Failed to write health status: %s", e)
    
    def check_and_alert(self) -> Optional[str]:
        """
        检查健康状态并返回告警消息
        
        Returns:
            告警消息，健康时返回 None
        """
        status = self.get_status()
        
        if status.status == "unhealthy":
            if not status.connected:
                return "⚠️ 未连接到服务器"
            elif status.last_heartbeat:
                elapsed = time.time() - status.last_heartbeat
                return f"⚠️ 心跳超时 ({elapsed:.0f}秒无响应)"
            else:
                return "⚠️ 尚未建立连接"
        
        elif status.status == "degraded":
            return f"⚠️ 服务降级（错误次数: {status.error_count}，断开次数: {status.disconnect_count}）"
        
        return None
    
    # -----------------------------------------------------------------------
    # Internal
    # -----------------------------------------------------------------------
    
    def _determine_status(self) -> str:
        """判定健康状态"""
        now = time.time()
        
        # 未连接
        if not self._connected:
            return "unhealthy"
        
        # 心跳超时
        if self._last_heartbeat:
            if now - self._last_heartbeat > self.heartbeat_timeout:
                return "unhealthy"
        else:
            # 从未有心跳
            return "unhealthy"
        
        # 错误过多
        if self._error_count >= self.error_threshold:
            return "degraded"
        
        return "healthy"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    """CLI 测试"""
    import argparse
    
    p = argparse.ArgumentParser(description="Health Checker CLI")
    p.add_argument("--test", action="store_true", help="Run test")
    p.add_argument("--file", default="/tmp/health.json", help="Status file path")
    
    args = p.parse_args()
    
    logging.basicConfig(level=logging.DEBUG)
    
    health = HealthChecker(metadata={"agent": "test"})
    
    # 模拟连接
    health.set_connected(True)
    health.record_heartbeat()
    
    # 模拟一些错误
    health.record_error()
    health.record_error()
    
    # 获取状态
    status = health.get_status()
    print(f"Status: {status.status}")
    print(f"Details: {json.dumps(status.to_dict(), indent=2)}")
    
    # 写入文件
    health.write_status_file(args.file)
    print(f"Status file written to {args.file}")
    
    # 检查告警
    alert = health.check_and_alert()
    if alert:
        print(f"Alert: {alert}")
    else:
        print("No alert - healthy!")


if __name__ == "__main__":
    main()
