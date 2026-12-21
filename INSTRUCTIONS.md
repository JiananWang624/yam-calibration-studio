# YAM Studio · 真机启动指令

[English](INSTRUCTIONS.en.md) · [图文操作手册](USER_GUIDE.zh-CN.md) · [首次安装](docs/chinese/REFERENCE.md#快速开始--ubuntulinux)

| 今天要做什么 | 在哪里启动 | 入口 |
| --- | --- | --- |
| [1. 标定](#calibration) | 笔记本 | 8766 · 标定、示教与外参导出 |
| [2. VR 遥操作与录制](#teleop) | 插着 Quest 的笔记本 | 8768 · 控制、录制与回放 |
| [查看相机或已有录制](#ssh-page) | 机器人电脑 | 18768 · SSH 转发工作台 |

笔记本通过专用网线连接机器人电脑。三台 RealSense 和两路 CAN 接机器人电脑。以下 Python 命令都在安装好的 Studio 项目根目录执行。两个流程独立使用，切换前先保存工作并结束当前控制会话，释放相机。不要同时运行两套控制器。

<a id="calibration"></a>
## 1. 标定

只看画面或检查标定板时运行第一条。需要双臂重力补偿、示教或自动运动时，选择第二条，并在终端按提示完成认证。两条命令选一条即可。

```bash
studio/.venv/bin/python -B -m studio.launcher
```

```bash
studio/.venv/bin/python -B -m studio.launcher --enable-teaching
```

确认三路相机在线。按[标定手册](USER_GUIDE.zh-CN.md#calibration)检查支撑与板位，选择自动或手动采集。在「标定结果」核对留出误差，导出 JSON 或 YAML。按手册结束示教后再退出 Studio。Windows 使用[安装与启动指南](docs/chinese/REFERENCE.md#快速开始--windows)。

<a id="teleop"></a>
## 2. VR 遥操作与录制

用 USB 数据线把 Quest 接到笔记本。日常操作选 A。仅当需要在机器人终端手动启动 KARMA 时使用 B，不要再点「启动会话」。只查看画面或历史数据可直接去 C。相机标定和头显手腕标定是不同操作。

### A · 网线连接后从笔记本启动

#### 已配置的工位

双击 **YAM Studio Teleop**，或在笔记本终端运行以下命令。现有快捷方式使用这个集成目录。

```bash
cd ~/phd_file/Research/rlPractice/RAP/outputs/yam/t051/studio-integrated
studio/.venv/bin/python -B -m studio.launcher --teleop-page
```

#### 新克隆的笔记本客户端

需要 Python 3.13、Node.js 24、npm、OpenSSH、rsync、ADB 和 coturn。机器人电脑须已部署 KARMA v4，SSH 公钥须已获该工位授权。仓库不包含私钥、容器镜像或录制文件。先退出其他 Studio 实例，再安装一次。

```bash
git clone https://github.com/Sveali41/yam-studio.git
cd yam-studio
bash studio/setup.sh
studio/.venv/bin/python -B -m studio.launcher --teleop-page
```

以后只需在克隆目录运行最后一行。启动器会打开本机 8768 端口的已认证页面。保留启动终端。若浏览器显示 403，重新运行启动命令打开页面。

#### 检查连线并操作

在笔记本另开终端检查网络和头显。

```bash
ip route get 192.168.50.1
adb devices
```

- 专线应显示有线接口和 `src 192.168.50.2`。当前工位接口为 `enp0s31f6`。若专线未配置，先用 `ip -brief link` 核实接口，再在项目根目录运行 `bash scripts/linux/robot-connect.sh --hold enp0s31f6` 并保持终端开启。已有正确路由时跳过。
- Quest 应显示 `device`。若显示 `unauthorized`，戴上头显允许 USB 调试并打开 Wi-Fi。

1. 在「遥操作 → 连接检查」进入设置并连接机器人。Studio 核对主机指纹，使用工位 SSH 身份。新电脑应配置已授权的 `~/.ssh/yam_taco`。若窗口只读，点「在此窗口接管」。
2. 在遥操作页检查「设置 ADB 转发」和「启动 coturn」。Studio 管理中继和控制隧道，无需再开 SSH 隧道。只看三路视频可点「开启双端预览」。
3. 填写任务，例如 `grasp cup`。确认双臂工作区无障碍、现场急停可用后，点「启动会话」并确认。此操作会启动真机控制。已有会话时直接接入。
4. 待中继就绪，点「打开头显页面」，在 Quest 中点 **Start Teleop**。检查 XR 帧持续更新、三路画面和双臂关节反馈。录制操作见[操作手册](USER_GUIDE.zh-CN.md)。
5. 点「开始录制」后用「保存本条」结束一条示范。「回初始位」保持上电。「停放并断电」结束整场会话并丢弃未保存的录制。关闭浏览器或退出 SSH 不会停止独立运行的会话。
6. 等页面确认会话结束，在同一窗口点「拉回数据集」。进入「数据管理 → 遥操作录制」刷新列表，可下载三路视频和关节 CSV。只有视频副本时 CSV 按钮不可用。

### B · 经 SSH 登录机器人电脑

从已配置的笔记本连接。下面使用 Studio 成功连接后保存的主机密钥。如尚未生成该文件，先在 A 中完成连接检查。若使用专用密钥，可在 ssh 命令中加 `-i ~/.ssh/yam_taco`。

```bash
ssh -F /dev/null -b 192.168.50.2 -o ConnectTimeout=5 \
  -o StrictHostKeyChecking=yes \
  -o UserKnownHostsFile="$HOME/.local/state/yam-studio/studio.known_hosts" \
  taco@192.168.50.1
```

已经登录时从这里开始。以下检查在**机器人终端**运行，不启动电机。预期主机为 `taco-Amd-Am5`，用户为 `taco`，两路 CAN 均为 UP。

```bash
hostname
whoami
cd ~/karma-v4 && pwd -P
ip -brief link show can0
ip -brief link show can1
p=$(cat work/run/collect.pgid 2>/dev/null)
if [[ "$p" =~ ^[1-9][0-9]+$ ]] && kill -0 -- "-$p" 2>/dev/null; then
  echo "会话运行中 PGID=$p"
else
  echo "未检测到运行中的会话"
fi
```

`~/karma-v4` 指向 `~/yam-studio/karma-v4`。若会话正在运行，回笔记本打开 Studio 接管。旧的 PGID 文件可能保留，单看文件存在无法判断会话是否存活。

#### 可选 · 在机器人终端手动启动双臂

仅在未运行会话、已停止相机预览、现场确认可上电且笔记本 Studio 已准备好时执行。此命令与页面「启动会话」二选一。它会启动双臂真机控制和三路相机，采集频率为 30 Hz。将任务名替换为本次任务。

```bash
cd ~/karma-v4 && bash operator/collect-start.sh "grasp cup"
```

检查启动日志和数据目录。启动脚本返回 PGID 只表示进程已创建。

```bash
tail -n 40 ~/karma-v4/work/run/collect.log
ls -lt ~/karma-v4/work/datasets/ | head
```

回到笔记本的遥操作页确认控制服务在线，从 A 的第 4 步继续。手动启动后仍需在 Studio 中点「开始录制」。若控制服务不可用，先查日志和 CAN 状态，勿重复启动。机器人端的[启动脚本](robot/operator/collect-start.sh)和[控制台补丁](robot/0003-operator-console.patch)仅供维护，更新笔记本代码不会替换已部署的机器人运行时。

<a id="ssh-page"></a>
## C · 从机器人电脑启动 Studio 页面

**从笔记本一次登录、转发并启动**。在已配置 SSH 身份和主机密钥的工位上运行以下命令。保留终端，点击输出的完整链接。若笔记本已在转发 18768，跳过此命令，直接在已有 SSH 终端运行下方的启动脚本。

```bash
ssh -t -F /dev/null -b 192.168.50.2 -o ExitOnForwardFailure=yes \
  -o StrictHostKeyChecking=yes \
  -o UserKnownHostsFile="$HOME/.local/state/yam-studio/studio.known_hosts" \
  -L 127.0.0.1:18768:127.0.0.1:18768 taco@192.168.50.1 \
  '~/yam-studio/start-page && exec bash -l'
```

**已经登录机器人电脑**。本工位已将前端和 Python 环境部署到机器人电脑的 `~/yam-studio`。在机器人 SSH 终端运行以下一条命令。重复运行会显示现有页面链接，不会启动机械臂。

```bash
~/yam-studio/start-page
```

在笔记本浏览器打开终端打印的完整链接。它含登录凭证，请勿分享。页面只监听机器人本机回环地址，需要 SSH 转发。如果当前 SSH 连接没有转发，在笔记本另开终端执行下列命令并保持运行。已有 18768 转发时跳过。

```bash
ssh -F /dev/null -b 192.168.50.2 -o ExitOnForwardFailure=yes \
  -o StrictHostKeyChecking=yes \
  -o UserKnownHostsFile="$HOME/.local/state/yam-studio/studio.known_hosts" \
  -N -L 127.0.0.1:18768:127.0.0.1:18768 taco@192.168.50.1
```

首次启动会核对本机身份并尝试直接打开三台 RealSense，成功后首页显示 Local online 和 Cameras 3/3。若预览已手动停止，点 Start preview。若相机已由其他会话占用，先在原窗口确认会话状态。此转发提供工作台、相机预览和数据下载，不转发 Quest 中继。重力补偿示教请用笔记本的 --enable-teaching 模式。该模式下 ADB 在机器人电脑运行，不能直接使用插在笔记本上的 Quest。需要笔记本 USB 头显与实时视频时使用 A。页面日志在机器人电脑的 `~/.local/state/yam-studio/page.log`。
