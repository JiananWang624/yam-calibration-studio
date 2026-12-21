# YAM Studio · Station instructions

[简体中文](INSTRUCTIONS.md) · [Illustrated guide](USER_GUIDE.md) · [Windows setup](docs/english/REFERENCE.md#quick-start--windows)

| Goal | Run Studio on | Open |
| --- | --- | --- |
| [1. Calibration](#calibration) | Laptop | Port 8766 · capture and export transforms |
| [2. VR teleoperation and recording](#teleop) | Laptop with the Quest attached | Port 8768 · control and save demonstrations |
| [Inspect cameras or previous recordings](#ssh-page) | Robot PC | Port 18768 · forward the web interface over SSH |

Connect the laptop to the robot PC by Ethernet. Leave both CAN adapters and all three RealSense cameras on the robot PC. Use one controller at a time. Save your work, end the active control session and release the cameras before switching workflows.

## First installation on Linux

Use Python 3.13, Node.js 24 and npm. For the configured station you also need OpenSSH, an authorized identity, and an existing KARMA deployment for teleoperation. Install rsync, ADB and coturn on the laptop for Quest operation. Run the following once.

```bash
git clone https://github.com/Sveali41/yam-studio.git
cd yam-studio
bash studio/setup.sh
```

Run the remaining laptop commands from the installed checkout. The launcher opens an authenticated page. Reopen it with the same command if a bare URL returns 403.

<a id="calibration"></a>
## 1. Calibration

For camera inspection alone, run:

```bash
studio/.venv/bin/python -B -m studio.launcher
```

For gravity compensation, teaching or automated motion, use this command instead and follow the terminal prompt:

```bash
studio/.venv/bin/python -B -m studio.launcher --enable-teaching
```

Check the three previews, secure the board, and follow the [calibration procedure](USER_GUIDE.md#calibration). Choose automatic or manual capture. Review holdout errors, export JSON or YAML, and end teaching before closing Studio.

<a id="teleop"></a>
## 2. VR teleoperation and recording

### A · Laptop and Quest

Connect the Quest by USB, allow debugging, and turn on headset Wi-Fi. Check the wired route and ADB:

```bash
ip route get 192.168.50.1
adb devices
```

Expect source address `192.168.50.2` and ADB state `device`. If the route is missing, follow the [Linux network setup](docs/english/REFERENCE.md#quick-start--ubuntulinux).

```bash
studio/.venv/bin/python -B -m studio.launcher --teleop-page
```

1. In **Teleop**, connect to the robot, check ADB forwarding and start coturn if needed. Use shared preview for video without enabling the arms.
2. Enter a task, check workspace clearance and emergency stop access, then confirm **Start session**. Join an existing session if one is running.
3. Open the headset page and select **Start Teleop**. Check that XR frames, video and joint feedback are updating.
4. Select **Start take**, perform the demonstration, then **Save take**. Repeat for each take. **Park & power off** ends the session and discards any unsaved take.
5. Once stopped, select **Pull dataset** in the same window. Refresh **Data → Teleop recordings** for video and CSV downloads. [Detailed recording controls](USER_GUIDE.md#recordings)

### B · Optional manual startup over SSH

On a configured laptop with the verified Studio host key, log in with:

```bash
ssh -F /dev/null -b 192.168.50.2 -o ConnectTimeout=5 \
  -o StrictHostKeyChecking=yes \
  -o UserKnownHostsFile="$HOME/.local/state/yam-studio/studio.known_hosts" \
  taco@192.168.50.1
```

On the robot PC check the host, user, CAN interfaces and existing session. Expect `taco-Amd-Am5`, user `taco`, and both CAN interfaces up for KARMA.

```bash
hostname
whoami
cd ~/karma-v4 && pwd -P
ip -brief link show can0
ip -brief link show can1
p=$(cat work/run/collect.pgid 2>/dev/null)
if [[ "$p" =~ ^[1-9][0-9]+$ ]] && kill -0 -- "-$p" 2>/dev/null; then
  echo "Active session PGID=$p"
else
  echo "No active session detected"
fi
```

Only when idle, with previews stopped, the laptop ready and the workspace clear, the following command starts **real dual-arm control**. It replaces **Start session** in A. Do not start twice.

```bash
cd ~/karma-v4 && bash operator/collect-start.sh "grasp cup"
```

```bash
tail -n 40 ~/karma-v4/work/run/collect.log
ls -lt ~/karma-v4/work/datasets/ | head
```

Check the log and Studio connection, then continue at step 3 of A. Exiting SSH leaves the session running.

<a id="ssh-page"></a>
## C · Robot-hosted workspace and data

From the configured laptop, connect and forward the web port in one command:

```bash
ssh -t -F /dev/null -b 192.168.50.2 -o ExitOnForwardFailure=yes \
  -o StrictHostKeyChecking=yes \
  -o UserKnownHostsFile="$HOME/.local/state/yam-studio/studio.known_hosts" \
  -L 127.0.0.1:18768:127.0.0.1:18768 taco@192.168.50.1 \
  '~/yam-studio/start-page && exec bash -l'
```

Already logged into the robot PC? Run:

```bash
~/yam-studio/start-page
```

Keep the SSH tunnel open. Use the full private link printed in the terminal. If your login lacks forwarding, run this in a separate laptop terminal:

```bash
ssh -F /dev/null -b 192.168.50.2 -o ExitOnForwardFailure=yes \
  -o StrictHostKeyChecking=yes \
  -o UserKnownHostsFile="$HOME/.local/state/yam-studio/studio.known_hosts" \
  -N -L 127.0.0.1:18768:127.0.0.1:18768 taco@192.168.50.1
```

**Local online** and **Cameras 3/3** indicate local preview is ready. The robot reads completed recordings from `~/karma-v4/work/datasets/`. This tunnel forwards the workspace and data, not a Quest connected to the laptop. Use A for that headset. For gravity compensation, use the calibration launcher on the laptop. Check `~/.local/state/yam-studio/page.log` on the robot if startup fails.
