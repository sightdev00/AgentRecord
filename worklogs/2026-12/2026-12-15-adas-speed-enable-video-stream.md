# ADAS `speed_enable` 开启后视频流断流问题修复

- **日期**：2026-12-15
- **Session ID**：`d0336012-14f9-4b0f-b410-84e77af65084`
- **Session 记录路径**：`/home/dell/.gemini/antigravity-cli/brain/d0336012-14f9-4b0f-b410-84e77af65084/.system_generated/logs/transcript.jsonl`
- **项目**：`yjy/ai/vision_platform/algo-runtime/Hi3519DV500`
- **分支 / Commit**：`fix/adas-app-speed-enable-video-stream`（`0bf93d3`，已合并）
- **涉及文件**：
  - `algo/adas_core/src/adas_proc/adas_app/adas_app.cpp`
  - `algo/adas_core/src/perception/fusion/sensor_sync.cpp`

## 1. Agent 帮我改了什么问题

解决了配置中将 `speed_enable` 从 `false` 改为 `true` 后，视频流中断并持续报 `SyncVideoInfo timeout` 的问题。

## 2. 问题的本质在哪里

1. **状态锁死（最致命）**：原 `OnVideoFrame` 逻辑在车速超出门限时直接将全局连接状态 `is_connect_` 置为 `false`，且没有任何自动恢复 `is_connect_ = true` 的逻辑。一旦车速瞬时越界，后续即使车速恢复正常，视频流也会被永久切断，导致下游无图像输入而触发 `SyncVideoInfo timeout`。
2. **车速单位不一致**：`UpdateSpeed` 传入的车速单位为 `0.1 km/h`（例如 `700` 代表 `70 km/h`），但原代码按 `30 ~ 120` 判断，导致正常行驶车速直接被判定为越界并锁死连接。

## 3. 修复方案

- **解耦连接状态与车速门限**：不再修改 `is_connect_`，改用局部条件 `speed_allows_frames` 按帧判断是否推流，车速回到正常区间后视频流自动恢复。
- **修正单位门限**：将车速有效区间修正为 `300 ~ 1200`（`0.1 km/h`，即 `30 ~ 120 km/h`）。
- **并发与边界保护**：将 `is_connect_` 和 `vehicle_speed_tenths_kmh_` 改为 `std::atomic`，在 `UpdateSpeed` 增加空指针与长度校验，并补充每 3 秒一次的 `video frames` 统计日志。
