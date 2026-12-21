# YAM 工位与设备

**简体中文** · [English](../english/PROJECT_FACTS.md)

[1. 标定](../../USER_GUIDE.zh-CN.md#calibration) · [2. VR 遥操作与录制](../../USER_GUIDE.zh-CN.md#quest-遥操作) · [启动指令](../../INSTRUCTIONS.md)

以下为本工位配置。换机时重新核对网卡、主机指纹、设备标识、限位和内参。操作见[中文指南](../../README.zh-CN.md)。

## 主机与网络

- `taco-Amd-Am5`，Ubuntu 6.8.0-149-generic，系统 Python 3.10.12。SSH 目标 `taco@192.168.50.1`，密钥 `~\.ssh\yam_taco`，ED25519 指纹 `SHA256:ht34xx2VFelNhizLJxZ1Zi1Ixeqqlm/FLD9FsKyrzlo`。
- [专线助手](../../scripts/windows/direct-link.ps1)使用 Windows 以太网 18（B0-25-AA-85-3B-1C，192.168.50.2/24），向主机 30-56-0F-25-1B-10 分配 300 s 租约，无网关和 DNS。同一用户复用会话，关闭终端仍保留连接。
- [维护脚本](../../scripts/windows/robot-connect.ps1)的 `-Status` 查会话，`-Check` 查 SSH。仅在自己启动且全部操作结束后用 `-Stop` 恢复 DHCP 并移除临时防火墙规则。
- [sudo 缓存](../../scripts/windows/yam-sudo.ps1)首次验证成功后用当前用户 DPAPI 加密，路径为 `%LOCALAPPDATA%\YAM\taco-sudo.dpapi`。同账户程序可能解密，改密或取消复用时删除该文件。Windows 提权独立审批。

## 软件基线

| 环境 | 版本与来源 |
|---|---|
| Windows | Python 3.13，OpenCV 5.0.0（aruco），NumPy，pyrealsense2 2.58.2 |
| 主机 | `~/newt-starter-yam-bimanual`，提交 `ecd9fc7c99294c96d1b4266d1a8ff6eacaa841e7`，`.venv-control` 内 Python 3.11.16、NumPy 2.2.6、MuJoCo 3.13.0、pyrealsense2 2.58.4.10922 |
| 驱动 | i2rt 1.1.2，安装提交 `120c3c81400171174604e503943f8d1ebc891058`，Viser 1.1.1 |

主机 `yam/realsense_rig.py` 有本地修改，`scripts/manual_wrist_check.py` 未跟踪。仅凭提交号无法完整还原。修改 Windows 文件不会更新主机仓库。

## 手臂与 CAN

以顶部画面定左右。CANable 2.5，candleLight / gs_usb，1 Mbit/s。原厂默认左 can1、右 can0，与现场相反。

| 手臂 | 通道 | 贴纸 | CAN USB 序列号 | 路径 |
|---|---|---|---|---|
| 左 A | can0 | YAM-26070294 | 2080378445465006 | usb-0:2 |
| 右 B | can1 | YAM-26070293 | 208D37804546500A | usb-0:3.2 |

- 换线后确认两路 DOWN，用 `-IdentifyCan` 依次核对闪灯、贴纸和序列号。仅在现场安全、双臂静止、已供电且无其他 CAN 通信时用 `-ReadJoints`。它临时启用接口并发送查询帧，不使能电机。核对每路 7 个回复、错误及结束后两路 DOWN，异常勿自动重试。
- 地址 81 的 xout 是顺序查询的输出轴寄存器。驱动角为（累计反馈位置 − 偏置）× 方向，启动反馈超出 ±π 时校正一次 ±2π。二者转换未验收，正式 FK 只用驱动角。
- **现场有总电源开关，无独立急停。** 示教会使能电机，重力补偿仍主动施力。两臂须独立承托、防坠。退出前停放并确认承重。驱动顺序关闭两臂，第一臂阻塞可能影响第二臂，无逐轴卸力确认。关闭日志、网页或 SSH 断开都不能证明已卸力。见[示教基线](../../config/teach_baseline.json)。

## 运动学与负载

- I2RT YAM v1 双臂，`yam.xml` 与 `linear_4310.xml` 运行时组合，安装参数取自 `linear_4310.yml`。[导出模型](../../config/robot/20261219T134812Z--model.json)按 J1–J6 驱动角求各自基座下的 gripper 位姿。19 组参考矩阵元素最大绝对差 ≤3.53×10⁻¹⁵，仅验证模型一致性。
- [工位](../../config/station.json)按现场报告将右基座置于左基座 −Y 方向 515 mm，桌面 Z = −10 mm，中点立柱 Ø30 mm，净空余量 20 mm。原厂 URDF 间距 610 mm、顶部 D405 不适用。[URDF 对照](../../tests/test_urdf.py)只验证单臂 FK。间距不约束外参求解。
- J1–J3 为 DM4340，J4–J6 为 DM4310，方向均为 +1。7 号 DM4310 驱动 LINEAR_4310 平行夹爪，`gripper_limits: null`、`needs_calibration: true`，开口映射待测。默认驱动 `hold_position=True`，初始化可能开合夹爪，禁止用于探测连接或执行默认回位。
- 六轴均计算重力项，夹爪开合项为零。Studio 整臂保持 P 不控制夹爪，维护终端 H 只保持 J6，F 恢复拖动。附加位置修正见[控制方案](STATUS.md)。

| 安装版 yam_v1 参数 | J1 至 J6 |
|---|---|
| kp / kd | 80, 80, 80, 10, 10, 10 / 5, 5, 5, 1.5, 1.5, 1.5 |
| gravity_comp_factor | 1, 1.1, 1.1, 1.2, 1, 1 |
| grav_comp_kd | 0.1, 0.1, 0.1, 0.3, 0.05, 0.05 |
| coulomb_friction | 0.3, 0.3, 0.3, 0.06, 0.06, 0.06 |

## RealSense 相机

| 位置 | 型号 | SDK 序列号 | 固件 | 深度单位 |
|---|---|---|---|---|
| 顶部 | D435 | 262522072199 | 5.15.1.55 | 1 mm |
| 左腕 A | D405 | 262622270090 | 5.15.1.55 | 0.1 mm |
| 右腕 B | D405 | 128422272457 | 5.12.14.100 | 0.1 mm |

USB 路径 2-3.1、2-3.3、2-3.4 对应系统序列号 401323024190、262723078542、133323070514。三机共用 USB 3 集线器，按 SDK 序列号选择。主机有 `99-yam-realsense.rules`，重插后用 `-Inspect` 复核权限。848×480、15 fps、BGR8 + 未配准 Z16，无硬件同步。

[内参快照](../../config/camera_intrinsics.json)含彩色与深度内参、畸变、尺度和深度到彩色变换。[同步校验](../../studio/intrinsics.py)按序列号匹配，更新前按 SHA-256 备份至 `config/intrinsics_history`。旧任务按清单 `config_sha256` 核对，换机或换分辨率须重新核验。

## 两种流程的设备归属

相机和 CAN 均接机器人电脑。标定示教使用工位驱动环境，VR 控制使用 `~/karma-v4` 下的 KARMA。Quest 插在笔记本时，笔记本运行 Studio 和 ADB。机器人本机页面直接读取相机及 KARMA 目录下的 `work/datasets/`。
