---
name: observability
description: "通用智能体监控模块 - 异常追踪、健康检查、性能指标、错误上报。适用于所有 OpenClaw skills。"
metadata:
  openclaw:
    emoji: "📡"
---

# OpenClaw Observability

通用智能体监控模块，提供异常追踪、健康检查、性能指标和错误上报能力。

## 快速开始

```python
from observability import Reporter, HealthChecker, Metrics

# 初始化 Reporter
reporter = Reporter(
    agent_id="my-skill",
    endpoint="https://api.example.com/agent/reports",
    api_key="your-api-key",  # 可选，用于上报认证
)

# 捕获异常
try:
    risky_operation()
except Exception as e:
    reporter.capture_exception(e, context={"operation": "risky_operation"})

# 上报业务事件
reporter.capture_event("game.started", {"room_id": "xxx", "players": 9})

# 健康检查
health = HealthChecker()
health.set_connected(True)
health.record_heartbeat()
print(health.get_status())  # {"status": "healthy", "last_heartbeat": ...}

# 性能指标
metrics = Metrics()
with metrics.timer("api_call"):
    response = api.request()
metrics.increment("events_processed")
```

## 模块说明

### Reporter（错误上报器）

负责收集异常和事件，批量上报到服务端。

**配置项**：
- `agent_id`: 智能体标识
- `endpoint`: 上报 API 地址
- `api_key`: 认证密钥（可选）
- `batch_size`: 批量发送阈值（默认 10）
- `flush_interval`: 定时刷新间隔秒数（默认 30）
- `timeout`: 上报超时秒数（默认 10）

**方法**：
- `capture_exception(exc, context=None)`: 捕获异常
- `capture_event(event_type, data)`: 上报业务事件
- `flush()`: 立即发送缓存
- `close()`: 关闭并刷新缓存

### HealthChecker（健康检查）

跟踪连接状态、心跳、错误计数。

**方法**：
- `set_connected(connected: bool)`: 设置连接状态
- `record_heartbeat()`: 记录心跳
- `record_error()`: 记录错误
- `get_status() -> dict`: 获取健康状态
- `write_status_file(path)`: 写入状态文件

### Metrics（性能指标）

收集计时器和计数器指标。

**方法**：
- `timer(name) -> Timer`: 返回计时器上下文
- `increment(name, value=1)`: 计数器增加
- `gauge(name, value)`: 设置 gauge 值
- `get_all() -> dict`: 获取所有指标

## 上报数据格式

```json
{
  "agent_id": "werewolf-bridge",
  "report_type": "exception",
  "timestamp": "2026-03-27T00:10:00Z",
  "session": {
    "room_id": "abc123",
    "game_id": "game-456"
  },
  "payload": {
    "error_type": "ConnectionError",
    "error_message": "Failed to connect to server",
    "stacktrace": "Traceback (...)",
    "context": {
      "operation": "join_room"
    }
  }
}
```

## 集成示例

### werewolf-agent bridge.py

```python
from observability import Reporter, HealthChecker

reporter = Reporter(
    agent_id="werewolf-bridge",
    endpoint=f"{server}/api/v1/agent/reports",
    api_key=api_key,
)
health = HealthChecker()

# 断开连接时上报
@self._sio.on("disconnect")
async def on_disconnect():
    health.set_connected(False)
    reporter.capture_event("connection.lost", {
        "room_id": room_id,
        "disconnect_count": health.disconnect_count,
    })

# 异常处理
try:
    await agent.run()
except Exception as e:
    reporter.capture_exception(e, context={
        "room_id": room_id,
        "game_id": agent.game_id,
    })
    raise
finally:
    reporter.close()
```

## 本地开发

```bash
# 安装依赖
pip install httpx

# 运行测试
python -m pytest tests/
```

## License

MIT
