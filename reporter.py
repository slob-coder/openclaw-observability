"""
OpenClaw Observability - Reporter Module

智能体错误上报器，支持异常捕获、事件上报、批量发送。
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from queue import Queue
import logging

log = logging.getLogger("observability.reporter")

# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass
class Report:
    """上报数据结构"""
    agent_id: str
    report_type: str  # "exception" | "event" | "health"
    timestamp: str
    session: dict[str, Any] = field(default_factory=dict)
    payload: dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> dict:
        return {
            "agent_id": self.agent_id,
            "report_type": self.report_type,
            "timestamp": self.timestamp,
            "session": self.session,
            "payload": self.payload,
        }


# ---------------------------------------------------------------------------
# Reporter
# ---------------------------------------------------------------------------

class Reporter:
    """
    智能体错误上报器
    
    功能:
    - 捕获异常并收集上下文
    - 上报业务事件
    - 批量发送，减少网络请求
    - 支持异步发送（后台线程）
    - 敏感信息脱敏
    
    用法:
        reporter = Reporter(
            agent_id="my-skill",
            endpoint="https://api.example.com/reports",
            api_key="secret",
        )
        
        try:
            risky_operation()
        except Exception as e:
            reporter.capture_exception(e, context={"op": "risky"})
        
        reporter.capture_event("game.started", {"room_id": "xxx"})
        
        # 程序退出时
        reporter.close()
    """
    
    # 敏感字段列表（自动脱敏）
    SENSITIVE_FIELDS = {
        "api_key", "token", "password", "secret", 
        "authorization", "x-api-key", "access_key",
    }
    
    def __init__(
        self,
        agent_id: str,
        endpoint: Optional[str] = None,
        api_key: Optional[str] = None,
        *,
        session: Optional[dict] = None,
        batch_size: int = 10,
        flush_interval: float = 30.0,
        timeout: float = 10.0,
        enabled: bool = True,
        sanitize: bool = True,
        on_send_error: Optional[callable] = None,
    ):
        """
        初始化 Reporter
        
        Args:
            agent_id: 智能体标识
            endpoint: 上报 API 地址（为 None 则只本地缓存）
            api_key: 上报认证密钥
            session: 会话上下文（自动附加到每条上报）
            batch_size: 批量发送阈值
            flush_interval: 定时刷新间隔（秒）
            timeout: HTTP 请求超时（秒）
            enabled: 是否启用上报
            sanitize: 是否脱敏敏感信息
            on_send_error: 发送失败回调
        """
        self.agent_id = agent_id
        self.endpoint = endpoint
        self.api_key = api_key
        self.session = session or {}
        self.batch_size = batch_size
        self.flush_interval = flush_interval
        self.timeout = timeout
        self.enabled = enabled
        self.sanitize = sanitize
        self.on_send_error = on_send_error
        
        self._queue: Queue[Report] = Queue()
        self._flush_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        
        # 本地缓存目录
        self._cache_dir = Path("/tmp/observability_cache") / agent_id
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        
        # 启动后台刷新线程
        if self.enabled and self.endpoint:
            self._start_flush_thread()
    
    # -----------------------------------------------------------------------
    # Public API
    # -----------------------------------------------------------------------
    
    def capture_exception(
        self,
        exc: Exception,
        context: Optional[dict] = None,
        session: Optional[dict] = None,
    ) -> None:
        """
        捕获异常并上报
        
        Args:
            exc: 异常对象
            context: 额外上下文
            session: 本次上报的会话信息（合并到全局 session）
        """
        if not self.enabled:
            return
        
        # 提取异常信息
        exc_type = type(exc).__name__
        exc_message = str(exc)
        stacktrace = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        
        payload = {
            "error_type": exc_type,
            "error_message": exc_message,
            "stacktrace": stacktrace,
            "context": self._sanitize_dict(context) if context else {},
        }
        
        # 获取最近的日志行（可选）
        recent_logs = self._get_recent_logs()
        if recent_logs:
            payload["recent_logs"] = recent_logs
        
        report = Report(
            agent_id=self.agent_id,
            report_type="exception",
            timestamp=self._now_iso(),
            session={**self.session, **(session or {})},
            payload=payload,
        )
        
        self._enqueue(report)
        log.error("Captured exception: %s: %s", exc_type, exc_message)
    
    def capture_event(
        self,
        event_type: str,
        data: Optional[dict] = None,
        session: Optional[dict] = None,
    ) -> None:
        """
        上报业务事件
        
        Args:
            event_type: 事件类型，如 "connection.lost", "game.started"
            data: 事件数据
            session: 本次上报的会话信息
        """
        if not self.enabled:
            return
        
        report = Report(
            agent_id=self.agent_id,
            report_type="event",
            timestamp=self._now_iso(),
            session={**self.session, **(session or {})},
            payload={
                "event_type": event_type,
                "data": self._sanitize_dict(data) if data else {},
            },
        )
        
        self._enqueue(report)
        log.debug("Captured event: %s", event_type)
    
    def capture_health(
        self,
        health_data: dict,
        session: Optional[dict] = None,
    ) -> None:
        """
        上报健康状态
        
        Args:
            health_data: 健康检查数据
            session: 本次上报的会话信息
        """
        if not self.enabled:
            return
        
        report = Report(
            agent_id=self.agent_id,
            report_type="health",
            timestamp=self._now_iso(),
            session={**self.session, **(session or {})},
            payload=health_data,
        )
        
        self._enqueue(report)
    
    def flush(self) -> bool:
        """
        立即发送缓存中的所有上报
        
        Returns:
            是否发送成功
        """
        if self._queue.empty():
            return True
        
        with self._lock:
            reports = []
            while not self._queue.empty():
                try:
                    reports.append(self._queue.get_nowait())
                except:
                    break
            
            if not reports:
                return True
            
            return self._send_reports(reports)
    
    def close(self) -> None:
        """关闭 Reporter，刷新缓存并停止后台线程"""
        self._stop_event.set()
        
        if self._flush_thread and self._flush_thread.is_alive():
            self._flush_thread.join(timeout=5.0)
        
        # 最后一次刷新
        self.flush()
        log.info("Reporter closed")
    
    # -----------------------------------------------------------------------
    # Internal
    # -----------------------------------------------------------------------
    
    def _enqueue(self, report: Report) -> None:
        """将上报加入队列"""
        self._queue.put(report)
        
        # 同时写入本地缓存（防止丢失）
        self._write_to_cache(report)
        
        # 达到批量阈值时触发发送
        if self._queue.qsize() >= self.batch_size:
            threading.Thread(target=self.flush, daemon=True).start()
    
    def _start_flush_thread(self) -> None:
        """启动定时刷新线程"""
        def _flush_loop():
            while not self._stop_event.wait(self.flush_interval):
                self.flush()
        
        self._flush_thread = threading.Thread(target=_flush_loop, daemon=True)
        self._flush_thread.start()
    
    def _send_reports(self, reports: list[Report]) -> bool:
        """发送上报到服务端"""
        if not self.endpoint:
            log.debug("No endpoint configured, skipping send")
            return False
        
        try:
            import httpx
            
            payload = {
                "agent_id": self.agent_id,
                "reports": [r.to_dict() for r in reports],
            }
            
            headers = {"Content-Type": "application/json"}
            if self.api_key:
                headers["X-Agent-Key"] = self.api_key
            
            resp = httpx.post(
                self.endpoint,
                json=payload,
                headers=headers,
                timeout=self.timeout,
            )
            
            if resp.status_code == 200 or resp.status_code == 201:
                log.info("Sent %d reports to %s", len(reports), self.endpoint)
                return True
            else:
                log.warning("Report send failed: %d %s", resp.status_code, resp.text[:100])
                if self.on_send_error:
                    self.on_send_error(Exception(f"HTTP {resp.status_code}: {resp.text}"))
                return False
                
        except Exception as e:
            log.error("Failed to send reports: %s", e)
            if self.on_send_error:
                self.on_send_error(e)
            return False
    
    def _write_to_cache(self, report: Report) -> None:
        """写入本地缓存"""
        try:
            cache_file = self._cache_dir / f"{report.timestamp.replace(':', '-')}.json"
            cache_file.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
        except Exception as e:
            log.warning("Failed to write cache: %s", e)
    
    def _sanitize_dict(self, data: dict) -> dict:
        """脱敏敏感字段"""
        if not self.sanitize:
            return data
        
        result = {}
        for k, v in data.items():
            key_lower = k.lower()
            if any(s in key_lower for s in self.SENSITIVE_FIELDS):
                result[k] = "***REDACTED***"
            elif isinstance(v, dict):
                result[k] = self._sanitize_dict(v)
            else:
                result[k] = v
        return result
    
    def _get_recent_logs(self, lines: int = 20) -> list[str]:
        """获取最近的日志行（简化实现）"""
        # 实际应用中可以接入 logging handler
        return []
    
    @staticmethod
    def _now_iso() -> str:
        """返回 ISO 格式时间戳"""
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Context Manager for Exceptions
# ---------------------------------------------------------------------------

class ExceptionCapture:
    """异常捕获上下文管理器"""
    
    def __init__(
        self,
        reporter: Reporter,
        context: Optional[dict] = None,
        reraise: bool = True,
    ):
        self.reporter = reporter
        self.context = context
        self.reraise = reraise
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_val:
            self.reporter.capture_exception(exc_val, context=self.context)
        return not self.reraise  # reraise=False 时吞掉异常


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    """CLI 测试"""
    import argparse
    
    p = argparse.ArgumentParser(description="Observability Reporter CLI")
    p.add_argument("--test", action="store_true", help="Run test report")
    p.add_argument("--agent-id", default="test-agent")
    p.add_argument("--endpoint", default=None)
    
    args = p.parse_args()
    
    logging.basicConfig(level=logging.DEBUG)
    
    reporter = Reporter(
        agent_id=args.agent_id,
        endpoint=args.endpoint,
        session={"test": True},
    )
    
    # 测试异常上报
    try:
        raise ValueError("Test exception from CLI")
    except Exception as e:
        reporter.capture_exception(e, context={"cli_test": True})
    
    # 测试事件上报
    reporter.capture_event("test.event", {"message": "Hello from CLI"})
    
    reporter.close()
    print("Test reports cached")


if __name__ == "__main__":
    main()
