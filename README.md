# OpenClaw Observability

通用智能体监控模块，提供异常追踪、健康检查、性能指标和错误上报能力。

## 安装

```bash
pip install -r requirements.txt
```

或者直接复制 `observability/` 目录到你的项目中。

## 快速开始

```python
from observability import Reporter, HealthChecker, Metrics

# 初始化
reporter = Reporter(
    agent_id="my-agent",
    endpoint="https://api.example.com/agent/reports",
    api_key="your-api-key",
)
health = HealthChecker()
metrics = Metrics(prefix="my_agent")

# 捕获异常
try:
    risky_operation()
except Exception as e:
    reporter.capture_exception(e, context={"operation": "risky"})

# 健康检查
health.set_connected(True)
health.record_heartbeat()
if alert := health.check_and_alert():
    print(alert)

# 性能指标
with metrics.timer("api_call"):
    response = api.request()
metrics.increment("requests")

# 程序退出
reporter.close()
```

## 模块

### Reporter（错误上报器）

- `capture_exception(exc, context=None)`: 捕获异常
- `capture_event(event_type, data)`: 上报业务事件
- `capture_health(health_data)`: 上报健康状态
- `flush()`: 立即发送缓存
- `close()`: 关闭并刷新

### HealthChecker（健康检查）

- `set_connected(connected)`: 设置连接状态
- `record_heartbeat()`: 记录心跳
- `record_error()`: 记录错误
- `get_status()`: 获取健康状态
- `check_and_alert()`: 检查并返回告警
- `write_status_file(path)`: 写入状态文件

### Metrics（性能指标）

- `timer(name)`: 计时器上下文
- `record_time(name, ms)`: 直接记录时间
- `increment(name, delta=1)`: 计数器增加
- `gauge(name, value)`: 设置 Gauge 值
- `get_all()`: 获取所有指标
- `write_file(path)`: 写入指标文件

## 上报数据格式

```json
{
  "agent_id": "werewolf-bridge",
  "report_type": "exception",
  "timestamp": "2026-03-27T00:10:00Z",
  "session": {
    "room_id": "abc123"
  },
  "payload": {
    "error_type": "ConnectionError",
    "error_message": "Failed to connect",
    "stacktrace": "Traceback (...)",
    "context": {}
  }
}
```

## 与 werewolf-agent 集成

```python
# bridge.py
from observability import Reporter, HealthChecker

reporter = Reporter(
    agent_id="werewolf-bridge",
    endpoint=f"{server}/api/v1/agent/reports",
    api_key=api_key,
    session={"room_id": room_id},
)
health = HealthChecker()

@self._sio.on("disconnect")
async def on_disconnect():
    health.set_connected(False)
    reporter.capture_event("connection.lost", {
        "disconnect_count": health.disconnect_count,
    })

try:
    await agent.run()
except Exception as e:
    reporter.capture_exception(e)
finally:
    reporter.close()
```

## License

MIT
