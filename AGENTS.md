# YAM Studio 项目交接

两条独立流程共用相机和机械臂。先读[启动指令](INSTRUCTIONS.md)，按本次任务选择入口。

**1. 标定**。用同一块固定 ChArUco 板，求两腕相机到各自夹爪的变换、两基座相对位姿和顶部相机外参。世界系取左基座，`A_T_B` 将 B 系点变换到 A 系，单位 m、rad。先读[当前状态](docs/chinese/STATUS.md)和[问题与解决方案](docs/chinese/ISSUES.md)，页面操作见[操作手册](USER_GUIDE.zh-CN.md)，功能细节见 [README](README.md)。

**2. VR 遥操作与录制**。入口见[遥操作手册](USER_GUIDE.zh-CN.md#quest-遥操作)。前端在 [Teleop](studio/frontend/src/Teleop.tsx)，会话由 [teleop.py](studio/teleop.py) 管理。录制列表与关节导出见 [Recordings](studio/frontend/src/Recordings.tsx) 和 [recordings.py](studio/recordings.py)。区分启动会话、保存示范、结束会话和拉回数据集。

## 设备与边界

Windows 或 Linux 笔记本经专用网线和 SSH 连接 Ubuntu 主机 `taco-Amd-Am5`。机器人仓库为 `~/newt-starter-yam-bimanual`，控制环境为 `.venv-control`。本目录保存客户端、经 SSH 传入的脚本及实验记录。修改本地脚本不会更新远端控制仓库。

- 按顶部 D435 画面，左腕 D405 A 对应 can0，右腕 D405 B 对应 can1。远端默认相反。换线后按[实机事实](docs/chinese/PROJECT_FACTS.md)核对 USB 序列号和现场闪灯。相机按 SDK 序列号选择。
- 默认回位越界，初始化驱动可能使能电机和启动夹爪标定。不得用驱动初始化检查连接。真机操作遵守授权与现场条件，先核对[安全和同步前提](docs/chinese/STATUS.md#未完成与已知限制)。
- xout 与驱动角转换未验收。采集使用驱动反馈与曝光的软件时间配对，同步精度未验收。模型一致性和合成测试不证明真机精度。

## 按任务找代码

| 任务 | 首先查看 |
|---|---|
| Studio 主入口 | [Windows 安装](studio/setup.ps1)生成快捷方式，[Linux 安装](studio/setup.sh)后从终端启动 → [启动器](studio/launcher.py) → [本地 API 与页面控制权](studio/server.py) → [连接、相机、示教生命周期](studio/devices.py) |
| 自动标定 | [模板生成与离线 IK](studio/planner.py) → [视角优化](studio/pose_diversity.py) → [配置选择与保存](studio/profiles.py) → [姿态编辑](studio/frontend/src/PoseEditor.tsx) → [执行器](studio/auto_calibration.py) → [界面](studio/frontend/src/AutoCalibration.tsx)。[全流程模拟](tests/sequence_demo.py)不接真机。 |
| 界面语言 | [语言目录](studio/frontend/src/i18n)；默认英语。同步维护 [English](README.md) / [中文](README.zh-CN.md)。 |
| 双臂预演 | [Three.js 预演](studio/frontend/src/Twin.tsx) 仅读取[本地 URDF 与网格](config/robot)，不下发目标。[模型对照](tests/test_urdf.py)验证关节坐标。 |
| 桌面与立柱 | [工位尺寸](config/station.json) → [路径与净空检查](studio/workspace.py) → [离线验证](tests/test_workspace.py)。修改尺寸须重建前端并重启后台。 |
| 关节目标 | [角度编辑](studio/frontend/src/JointTargets.tsx) → [分步目标与反馈](studio/motion.py) → [SSH 转发](scripts/teach-console.py) → [机器人端校验](scripts/remote/yam_teach.py)。[轨迹](tests/test_motion.py)和[传输](tests/test_transport.py)测试均离线。 |
| 网页与任务 | [React 源码](studio/frontend/src) 在该前端目录执行 npm.cmd run build。[任务与版本](studio/datasets.py) 管理原始样本与候选。用 `.\studio\.venv\Scripts\python.exe -B -m studio.launcher --demo` 模式联调，不操作真机。 |
| 维护参数、SSH 分发 | [robot-connect.ps1](scripts/windows/robot-connect.ps1) |
| 直连与认证 | Windows [会话复用](scripts/windows/session.ps1)、[临时 DHCP](scripts/windows/direct-link.ps1)、[sudo 凭据](scripts/windows/yam-sudo.ps1)。Linux [专线助手](scripts/linux/robot-connect.sh)与 [SSH 和示教预检](studio/linux.py)。 |
| 三路预览 | [主机推流](scripts/remote/yam_stream.py) → [本机服务](calibration/yam_preview.py) → [Studio 相机面板](studio/frontend/src/Cameras.tsx) |
| 板与内参 | [配置和参考照片](config)、[检测与位姿](calibration/yam_charuco.py)。[SDK 快照同步](studio/intrinsics.py) → [设置页](studio/frontend/src/CameraSync.tsx)。更换分辨率后重核内参。 |
| 运动学与求解 | [静态映射诊断](calibration/yam_mapping.py)、[FK 和默认模型路径](calibration/yam_fk.py)、[样本保存与求解](calibration/yam_calibrate.py) |
| 主机检查 | [远端脚本](scripts/remote) 中 yam_probe 枚举相机，yam_registers 查询寄存器，[运行期只收不发的 CAN 统计](scripts/remote/yam_can_observe.py)，yam_export 导出模型，yam_teach_check 检查示教路径。 |
| 重力补偿 | [Studio 指令与心跳](scripts/teach-console.py) → [驱动监测和反馈发布](scripts/remote/yam_teach.py)。仅 Studio 启动双臂补偿。单臂排查用 -LeftCheck / -RightCheck 查询寄存器。示教会使能电机。`-TestTeach` 运行[模拟测试](tests/teach_remote.py)、[配对测试](tests/sync_remote.py)和 SSH 演练，不启用 CAN。 |

## 操作与验证

在根目录执行 `.\scripts\windows\robot-connect.ps1 -Help` 查看常用选项。先用 `-Status` 查看本机会话，`-Check` 验证 SSH。复用已有会话，仅在自己启动且所有操作结束后用 `-Stop` 恢复网络。交互 SSH 用 `-Shell`，设备枚举用 `-Inspect`。口令和私钥不进入项目。

修改后按范围运行离线检查，不需要连接机器人。

```powershell
powershell.exe -NoProfile -File tests/session.ps1
powershell.exe -NoProfile -File tests/teach-check.ps1
studio\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
studio\.venv\Scripts\python.exe -B -m calibration.yam_charuco
studio\.venv\Scripts\python.exe -B -m calibration.yam_fk
```

Linux 在根目录用 `studio/.venv/bin/python` 执行相同的三个 Python 检查。安装与 Demo 启动见 [Linux 快速开始](docs/chinese/REFERENCE.md#快速开始--ubuntulinux)。

## 项目记忆

当前能力、限制和下一步更新到[状态](docs/chinese/STATUS.md)，替换过时内容，不写流水账。重要、反复出现的问题按“现象 · 根因 · 处理 · 状态”记入[问题与解决方案](docs/chinese/ISSUES.md)。设备与版本更新到[事实](docs/chinese/PROJECT_FACTS.md)，现场对应以实物观察和识别日志为准，软件行为以对应版本源码为准。冲突未解决时明确标注。方法、阈值与验收标准更新到[标定方法](docs/chinese/CALIBRATION.md)。原始证据写入本地 reports/（不进 Git），文档中只按文件名引用。页面流程变化时同步更新[操作手册](USER_GUIDE.zh-CN.md)和截图。操作手册在根目录（USER_GUIDE.md 英文、USER_GUIDE.zh-CN.md 中文，截图在 docs/english/images 与 docs/chinese/images），其余文档分为 docs/chinese/ 与 docs/english/ 两套，文件名一一对应，修改时两种语言同步更新。
