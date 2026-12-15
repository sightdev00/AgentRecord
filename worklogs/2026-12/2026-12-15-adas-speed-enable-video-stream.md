# ADAS `speed_enable` 开启后视频流断流问题修复

- **日期**：2026-12-15
- **执行 Agent**：AGY
- **Session ID**：`d0336012-14f9-4b0f-b410-84e77af65084`
- **Session 记录路径**：`/home/dell/.gemini/antigravity-cli/brain/d0336012-14f9-4b0f-b410-84e77af65084/.system_generated/logs/transcript.jsonl`
- **项目**：`yjy/ai/vision_platform/algo-runtime/Hi3519DV500`
- **分支 / Commit**：`fix/adas-app-speed-enable-video-stream`（`0bf93d3`，已合并）
- **涉及文件**：
  - `algo/adas_core/src/adas_proc/adas_app/adas_app.cpp`
  - `algo/adas_core/src/perception/fusion/sensor_sync.cpp`

## 1. 现象与问题背景

将配置文件中 `vehicle.speed_enable` 从 `false` 改为 `true` 后，视频流出现断流，下游持续报：
`[SyncVideoInfo:233] SyncVideoInfo timeout`

而 `speed_enable = false` 时视频流完全正常。

## 2. 上下游调用链与同步原理

1. **车速接收**：`RecvYBusMsg`（`adas_app.cpp:275-283`）接收 `"UpdateSpeed"` 消息，传入的 `uint16_t` 车速单位为 **`0.1 km/h`**（例如 `700` 表示 `70.0 km/h`）。
2. **视频帧入口**：`OnVideoFrame`（`adas_app.cpp:1140-1184`）每帧被视频源回调，决定是否调用 `adas_proc_->UpdateImage(...)` 向下游推帧。
3. **下游感知与融合同步**：
   - `AdasProcImpl::UpdateImage` → `SceneFlowImpl::UpdateImage` 将图像分发给目标检测（`obj_detector_`）和车道线检测（`curve_detector_`），结果分别写入 `buf_video_object_` 和 `buf_video_curve_`。
   - `SensorSynchronizer::Impl::SyncVideoInfo`（`sensor_sync.cpp:184-238`）通过 `SyncRead(std::chrono::milliseconds(500))` 阻塞等待 `buf_video_curve_` 和 `buf_video_object_` 同时非空，并做时间戳对齐（`|video_objs_tick - video_curves_tick| <= 150`）。若 500ms 内等不到数据，则打印 `SyncVideoInfo timeout`。

## 3. 代码层面与原理层面的根因（含修改前后对比）

### 根因一：状态机不可逆锁死（最致命）
- **修改前**：
  ```cpp
  if(speed_enable_ && (veispeed < 30 || veispeed > 120))
      is_connect_ = false;

  if (is_connect_){
      adas_proc_->UpdateImage(img.data, ac::GetImageSize(img.header), tickcount);
  }
  ```
  `is_connect_` 是全局视频连接状态标志。原代码将“连接状态”与“车速门限”强耦合，且**只有置 `false` 的分支，没有任何恢复 `is_connect_ = true` 的逻辑**。只要任意一帧触发越界，`is_connect_` 就会被永久锁死为 `false`，后续即使车速恢复正常也无法推帧。
- **修改后**：
  ```cpp
  const bool connected = is_connect_.load();
  const bool speed_allows_frames = !speed_enable_ ||
      (speed >= min_speed_tenths_kmh && speed <= max_speed_tenths_kmh);
  if (connected && speed_allows_frames)
  {
      adas_proc_->UpdateImage(img.data, ac::GetImageSize(img.header), tickcount);
      ++video_frames_forwarded_;
  }
  ```
- **为什么合理**：将控制面状态（`connected`）与数据面瞬时过滤条件（`speed_allows_frames`）完全解耦，不修改 `is_connect_`。车速越界时仅跳过当前帧，车速回到正常区间后下一帧立即自动恢复推流，消除了状态锁死。

### 根因二：物理量纲/单位错配
- **修改前**：
  ```cpp
  if(speed_enable_ && (veispeed < 30 || veispeed > 120))
  ```
  `UpdateSpeed` 传入的车速单位是 **`0.1 km/h`**（如 `700` = `70.0 km/h`），但原代码按 `km/h` 写死为 `30 ~ 120`，实际允许区间变成了 `3 ~ 12 km/h`，正常行驶车速在第一帧就直接越界。
- **修改后**：
  ```cpp
  constexpr uint16_t min_speed_tenths_kmh = 300;
  constexpr uint16_t max_speed_tenths_kmh = 1200;
  ```
- **为什么合理**：用带单位后缀的常量 `*_tenths_kmh` 显式约束量纲，将门限对齐为 `300 ~ 1200`（即 `30.0 ~ 120.0 km/h`），与 `UpdateSpeed` 上游协议保持一致。

### 根因三：跨线程数据竞争与边界缺失
- **修改前**：
  ```cpp
  // 成员变量
  bool is_connect_ = false;
  uint16_t veispeed = 40;

  // RecvYBusMsg 中
  if(_desc == "UpdateSpeed"){
      memcpy(&veispeed, _data, _data_len);
  ```
  `is_connect_` 与 `veispeed` 在 `RecvYBusMsg`、`OnAdasInfo`、`OnVideoFrame` 等多个线程间读写，未使用原子类型；且 `memcpy` 未校验 `_data` 与 `_data_len`。
- **修改后**：
  ```cpp
  // 成员变量
  std::atomic<bool> is_connect_{false};
  std::atomic<uint16_t> vehicle_speed_tenths_kmh_{0};

  // RecvYBusMsg 中
  if(_desc == "UpdateSpeed" && _data != nullptr && _data_len == sizeof(uint16_t)){
      uint16_t speed;
      std::memcpy(&speed, _data, sizeof(speed));
      vehicle_speed_tenths_kmh_.store(speed);
  ```
- **为什么合理**：`std::atomic` 消除了跨线程读写的未定义行为（Data Race），`vehicle_speed_tenths_kmh_` 命名也统一了单位语义；`nullptr` 与 `sizeof(uint16_t)` 校验防止了异常消息导致的越界拷贝。

## 4. 修复方案

1. **解耦连接状态与车速门限**：
   - 不再修改 `is_connect_`，改用局部条件 `speed_allows_frames = !speed_enable_ || (speed >= 300 && speed <= 1200)` 按帧控制是否推流；车速越界时仅跳过当前帧，车速回到区间后自动恢复推流。
2. **修正单位门限**：
   - 将有效车速区间修正为 `min_speed_tenths_kmh = 300` 到 `max_speed_tenths_kmh = 1200`（对应 `30 ~ 120 km/h`）。
3. **并发与边界保护**：
   - 将 `is_connect_` 改为 `std::atomic<bool>`，车速改为 `std::atomic<uint16_t> vehicle_speed_tenths_kmh_{0}`。
   - 在 `RecvYBusMsg` 中增加 `_data != nullptr && _data_len == sizeof(uint16_t)` 校验。
4. **可观测性增强**：
   - 在 `OnVideoFrame` 中增加每 3 秒打印一次的 `video frames: received=... forwarded=... connect=... speed_enable=... speed_0.1kmh=... speed_allows_frames=...` 日志，配合 `SyncVideoInfo timeout: queued_curves=... queued_objects=...`，可快速区分“上游未推帧”与“下游检测耗时超过 500ms”。

## 5. 验证结果

- 合入 `fix/adas-app-speed-enable-video-stream`（`0bf93d3`）后，测试反馈通过。

## 6. 工程与系统设计层面的总结

表面上看该问题是 `if` 条件与单位写错，但本质上暴露了三个系统设计层面的问题：

1. **控制面状态与数据面过滤耦合**：`is_connect_` 本应表示视频链路连接状态，却被瞬时业务条件（车速门限）单向置为 `false` 且无恢复路径，导致瞬时条件演变为永久断流。
2. **跨模块契约与并发安全缺失**：上下游对车速量纲（`0.1 km/h` vs `km/h`）缺少显式命名或类型约束；跨线程共享变量未使用原子类型且 `memcpy` 缺少长度/空指针校验。
3. **可观测性不足**：断流时上游仅打印模糊提示、下游只报 `SyncVideoInfo timeout`，缺少上下游分段统计日志，导致无法直接区分“上游门限拦截”与“下游推理超时”。
