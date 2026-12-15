# ADAS 低算力平台 CPU 性能优化经验总结

- **日期**：2026-12-15
- **执行 Agent**：AGY
- **Session ID**：`d0336012-14f9-4b0f-b410-84e77af65084`
- **Session 记录路径**：`/home/dell/.gemini/antigravity-cli/brain/d0336012-14f9-4b0f-b410-84e77af65084/.system_generated/logs/transcript.jsonl`
- **项目**：`yjy/ai/vision_platform/algo-runtime/Hi3519DV500/algo/adas_core`
- **参考文档**：`doc/ADAS 性能优化：历史修改与技术复盘.md`

## 1. 背景与核心目标

面向低算力嵌入式 ADAS 平台（双核 Cortex-A53、约 2 TOPS NPU、2 GB 内存），在不牺牲核心功能与精度的前提下降低整机 CPU 占用、提升有效处理帧率。

> **关键认知**：必须严格区分**单帧耗时**、**整机 CPU 占用率**、**实际处理 FPS** 与**输入视频 FPS**——单帧耗时降低不必然意味着整机 CPU 占用下降。

## 2. 实际代码与复盘中的核心优化手段

### 2.1 帧率控制（入口与子模块限流）
- **代码实现**：通过 `ac::FpsLimiter`（`src/base/utils/fps_helper.hpp`）在视频源（`SimpleVideoSource::SetFrameRateLimit`）以及 TSR（`tsr_proc.cpp`、`tsr_detection.cpp`）、IHC（`ihc_detection.cpp`）、模糊检测（`blur_detector.cpp`）等模块入口调用 `!fps_limiter_.IsDrop(tickcount)` 主动丢弃超频帧。
- **原理**：避免对所有输入帧无差别执行完整推理与后处理，直接削减单位时间内的 CPU/NPU 调度与计算总量。

### 2.2 车道线聚类优化（`CurveDetector::Impl::GetFragments`）
- **原始瓶颈**：128×256 二值掩膜提取离散点后，`GetFragments` 中的 `add_point` 逐点遍历候选 Fragment 并调用 `FastDistance2D` 计算距离，复杂度近似 $O(N \cdot F)$（$N$ 为输入点数，$F$ 为候选片段数）。
  - 2025-06-16 实测统计：输入 366 点、Fragment 遍历 1384 次（均值 3.78 次/点）、`FastDistance2D` 调用 1567 次、命中率 83.88%；5 条密集车道线场景下后处理在双核 A53 上总 CPU 占用曾超 10%。
- **优化方式**：
  1. **调整掩膜取点间隔**：增大采样步长减少进入后处理的点数 $N$，从源头降低聚类与拟合计算量（需通过实测约束，避免影响短片段与远端细车道线）。
  2. **优化聚类计算方式**：减少逐点遍历所有片段与重复距离计算。
- **收益**：双核 CPU 占用降低约 **5%～10%**（2026-12 复盘确认）。

### 2.3 其他已确认的工程优化方向
- **硬件色彩转换**：将 CPU 上的颜色空间转换交由硬件模块执行，减少像素遍历。
- **视频流引用计数**：通过引用计数共享底层帧缓冲，减少多消费者场景下的重复拷贝与释放。
- **`vector` 预分配、卡尔曼滤波简化、后处理入网、NEON/SIMD**：作为体系化优化方向纳入清单（注：早期 `reserve` 与部分粗筛尝试未带来实质性 CPU 降幅，需以端到端实测为准，不能把探索方案直接当成最终收益）。

## 3. 性能排查与验证方法论

1. **先用工具/埋点定位真实热点，再动手优化**：例如通过统计 `add_point` 遍历次数与 `FastDistance2D` 调用次数锁定 $O(N \cdot F)$ 热点，避免盲目优化非瓶颈函数。
2. **统一实验与验证口径**：在同一板端、模型、视频、输入帧率和统计窗口下，同时记录**实际处理 FPS**、**单帧耗时（含 P95）**、**整机/线程 CPU 占用**与**内存峰值**；对帧率控制还需额外关注最大观测间隔与报警响应延迟。
