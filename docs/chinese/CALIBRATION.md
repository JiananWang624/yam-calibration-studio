# 三相机标定方法与验收

**简体中文** · [English](../english/CALIBRATION.md)

[1. 标定](../../USER_GUIDE.zh-CN.md#calibration) · [2. VR 遥操作与录制](../../USER_GUIDE.zh-CN.md#quest-遥操作) · [启动指令](../../INSTRUCTIONS.md)

本文只讨论相机与机器人坐标系的标定。Quest 手腕标定单独调整手柄旋转中心，两者的参数互不替代。

坐标约定和当前候选见[当前状态](STATUS.md)。两腕分别配对图像与驱动反馈，共用固定板，无需三机同时曝光。

## 固定板与分组

- [ChArUco 板](../../config/charuco_board.json)竖放有效图案 180 × 280 mm，按 ID 使用 OpenCV 14 × 9 排列，方格 20 mm、标记 16 mm，兼容 DICT_5X5_100。原点在图案左上外角，X 向右、Y 向下、Z 向板内。`rvec_rad`、`tvec_m` 表示板到彩色光学系的变换。
- 先检查三路视野、反光与遮挡，检查帧不入组。固定板、基座和支架，确认腕相机与 gripper 刚性连接。[手动采样](REFERENCE.md#双臂同时采样)覆盖不同距离和多轴转动，静止后曝光。每腕训练 ≥15 姿，顶部训练 ≥3 帧，每路另留 ≥3 个独立观测。同姿相邻帧不得跨组，同腕六轴最大变化 <0.035 rad 的近重复姿态不重复计入。
- [模板生成](../../studio/planner.py)按曝光插值角重建参考姿态，筛选限位、净空、可见性及多样性。每腕训练 20 姿、留出 5 姿，另有两次过渡，顶部训练和留出各 3 帧。[V2 优化](../../studio/pose_diversity.py)只增大训练视角变化，保留板位、过渡与留出目标。离线参考 [0, 90, 90, 0, 0, 0]° 仅用于规划。启动前从实际保持姿态检查全程，板位要求见[现场排查](ISSUES.md)。

## 时间配对与样本

[采集端](../../scripts/remote/yam_stream.py)将 SDK global_time 经主机实时时钟与单调时钟差换算，元数据可用时补偿传感器与帧时间差。反馈线程保留约 100 ms 七轴新状态观测，按驱动偏置与方向转换。观察区间不等于电机采样时刻，保留 `sync_verified=False`。

| 检查项 | 要求 |
|---|---|
| 图像 | `serial` 匹配[内参](../../config/camera_intrinsics.json)，`clock=host_monotonic_ns`，曝光 `image_ns` 为 int64 标量，`bgr` 为 uint8[480,848,3] |
| 腕部反馈 | `source=driver_joint_rad`，`joint_ns` 为曝光前区间终点和曝光后区间起点（两个 int64），`q_rad` 为对应两行 J1–J6 实测角。禁用计划角、xout 和 Windows 收帧时刻 |
| [配对边界](../../tests/sync_remote.py) | 两内端包围曝光，间隔 (0, 20] ms，各轴变化 ≤0.002 rad。两外端各距曝光 ≤20 ms，只有相机线程可等待后续反馈最多 20 ms |
| 基础质量 | 每帧 ≥6 个非共线角点，PnP RMS ≤2 px。手动标定页自动采集要求腕部稳定 ≥0.3 s |
| [自动序列](../../studio/auto_calibration.py) | 静置后取进入采集阶段超过 0.3 s 的新帧，配对有效、角点 ≥12、RMS ≤1.5 px、整图灰度拉普拉斯方差 ≥10。腕部配对均值距目标 ≤1°、距实时反馈 ≤0.1°。3 帧选最低 RMS，8 s 未采成则暂停 |

[样本保存与求解](../../calibration/yam_calibrate.py)使用 `{left,right,top}/{train,holdout}/<image_ns>.npz`。整目录备份实机 `datasets/` 或演示 `demo-datasets/`，保留索引、清单、原始彩色与未配准 Z16、尺度、帧号、关节及时间依据。

## 求解与验收

Studio 只用有效训练样本，以 Park–Martin 法分别求解两腕手眼，再通过公共板配准双基座和顶部相机。按曝光时刻插值计算 FK，满足

`base_T_gripper × gripper_T_color × color_T_board = base_T_board`

候选按版本存入 `solutions/candidate-*.json`。修改排除项后重新求解，独立命令行求解不读取 Studio 排除状态。离线结果页以时间最近的一对有效样本和平均关节角展示组合姿态，不可据此判断同步。

1. **留出重投影**。每路独立统计留出角点误差，中位数须 ≤5 px，同时报告 P95。同帧 PnP RMS 不能替代留出误差。
2. **独立几何验证**。固定候选，另换板位，将深度配准至彩色后反投影，与 FK 几何交叉核对，三维误差须 ≤1 cm。复核实测基座间距、高差与朝向。固定顶部重复帧不能检验绝对精度。
3. **同步验证**。实测曝光时钟映射误差、反馈观测延迟、控制频率、跳帧及 CAN 错误。页面配对间隔不能证明同步精度。全部验收通过后方可部署，安装变化后重验相关外参。
