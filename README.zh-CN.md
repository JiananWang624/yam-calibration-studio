# YAM Studio

[English](README.md) · [启动指令](INSTRUCTIONS.md) · [操作手册](USER_GUIDE.zh-CN.md) · [安装与功能参考](docs/chinese/REFERENCE.md)

YAM Studio 在一个浏览器窗口中连接双臂 YAM 机器人、两台腕部相机和一台顶部相机。按需要选择一个流程即可。

| 工作流程 | 主要操作 | 输出 |
| --- | --- | --- |
| [1. 标定](#calibration) | 自动或手动采集，求解相机与双臂基座之间的变换 | 外参、验证误差、JSON 和 YAML |
| [2. VR 遥操作与录制](#teleop) | 用 Quest 手柄操作双臂，按任务保存示范 | LeRobot v3 数据集、三路视频、关节 CSV |

<a id="calibration"></a>
## 1. 标定

固定 ChArUco 标定板，检查三路视野，预演轨迹或手动采样。用未参与求解的姿态验证误差，再导出参数。当前工位的外参仍是候选，部署限制见[验收状态](docs/chinese/STATUS.md)。

| 工作台与相机 | 双臂轨迹预演 |
| --- | --- |
| ![三路相机](docs/chinese/images/01-workbench.png) | ![数字孪生](docs/chinese/images/07-preview.png) |
| **标定结果** | **任务与样本** |
| ![留出误差](docs/chinese/images/11-results.png) | ![校准样本](docs/chinese/images/12-data.png) |

[标定操作](USER_GUIDE.zh-CN.md#calibration) · [手动采集](docs/chinese/REFERENCE.md#双臂同时采样) · [标定方法与验收](docs/chinese/CALIBRATION.md)

<a id="teleop"></a>
## 2. VR 遥操作与录制

用 Meta Quest 手柄控制双臂，电脑端同步监看三路画面。**启动会话**后可以遥操作，点击**开始录制**才会记录示范。每条示范保存后，可继续录下一条。

![遥操作、三路画面与录制控制](docs/english/images/tour/teleop.png)

在「数据管理 → 遥操作录制」回放或下载视频。完整数据集还可导出整场会话的 CSV，包含每帧的编号、时间、双臂关节及夹爪的实测值和目标值。

[Quest 连接与控制](USER_GUIDE.zh-CN.md#quest-遥操作) · [保存与导出](USER_GUIDE.zh-CN.md#recordings) · [常见故障](docs/chinese/ISSUES.md#teleop)

截图来自模拟页面和示例任务。查看[全部英文界面截图](README.md)。

## 从哪里开始

- **首次安装或模拟练习** · [Windows](docs/chinese/REFERENCE.md#快速开始--windows) · [Ubuntu/Linux](docs/chinese/REFERENCE.md#快速开始--ubuntulinux)
- **真机启动** · [笔记本、网线和 SSH 指令](INSTRUCTIONS.md) · [工位与设备](docs/chinese/PROJECT_FACTS.md)
- **故障排查** · [问题与解决方案](docs/chinese/ISSUES.md) · [当前状态](docs/chinese/STATUS.md)
