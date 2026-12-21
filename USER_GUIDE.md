# YAM Studio User Guide

[简体中文](USER_GUIDE.zh-CN.md) · **English**

| Choose a workflow | Start here | Finish here |
| --- | --- | --- |
| **1. Calibration** | [Connect and preview](#calibration) | [Review and export transforms](#7-review-and-export-results) |
| **2. VR teleoperation and recording** | [Connect Quest and start a session](#quest-teleoperation) | [Save takes and download data](#recordings) |

[Launch commands](INSTRUCTIONS.en.md) · [Troubleshooting](docs/english/ISSUES.md) · [Verification status](docs/english/STATUS.md)

Choose one workflow. You can record demonstrations without running the calibration sequence first. End gravity compensation before starting a KARMA session. Screenshots use demo data.

> The web page is not an emergency stop. **Pause** only stops new targets; the arms stay powered and keep holding. Before each power-up, confirm both arms are independently supported, fall protection is in place and nobody is in the workspace.

<a id="calibration"></a>
## Part 1 · Calibration

For Linux teaching, follow the [calibration launcher instructions](INSTRUCTIONS.en.md#calibration). The table below describes the Windows shortcut.

| Step | Where | What to do |
|---|---|---|
| 1 | Double-click **YAM Studio** | Starts the backend, opens the page, connects to the robot and starts the three camera previews |
| 2 | **Arms → Start dual-arm gravity compensation** | Tick the on-site confirmation and type `BOTH` |
| 3 | **Arms → Hold both** | Locks all six joints of both arms at their current pose (usually the folded rest pose) |
| 4 | **Calibrate → Automatic** | Choose the pose profile (V2 recommended) and speed (10°/s recommended) |
| 5 | **Preview route** on the same page | Place the board at the template position using the guide, then review the 3D route |
| 6 | **Start auto calibration → Confirm & run** | Moves one arm at a time and captures after 2 s of stillness; then solves and returns to the start pose |
| 7 | **Calibrate → Results** | Check holdout errors and export JSON / YAML |
| 8 | **Arms → End gravity compensation** | Only once both arms are at rest and carried by their supports |

### 1. Start-up and layout

See the [Windows](docs/english/REFERENCE.md#quick-start--windows) or [Ubuntu/Linux](docs/english/REFERENCE.md#quick-start--ubuntulinux) instructions to install Studio and start Demo or the station client. The page opens in English. Use **Language** at the top right to switch.

![Studio](docs/english/images/01-workbench.png)

- **Top bar**: SSH link, cameras online (3/3) and teach state. On the right: the **Control / Read-only** badge, language switch and **User guide** (?).
- **Left navigation**: Studio (live views and quick controls), Calibrate (Automatic, Manual, Results), Arms (compensation, hold, joint moves), Data (tasks and samples), Teleop (Quest setup, controls and recordings), Settings (camera intrinsics and diagnostics).
- **Activity log** at the bottom: expand it to see the last 30 entries. Check it first whenever a message appears.
- Only one page can control the robot. If another window opened Studio, click **Take control here**; the other window becomes read-only.

### 2. Connection and camera previews

The page connects and starts the previews automatically. If it doesn't, click **Connect robot** and then **Start preview**. From left to right the views are the left wrist (A), the overhead camera and the right wrist (B). Detected board corners are drawn on top.

![Camera previews](docs/english/images/03-cameras.png)

A connection or preflight failure usually means another control program (for example the vendor Viser page) still holds the CAN bus. See [issues](docs/english/ISSUES.md#connection-and-can-bus-ownership).

### 3. Gravity compensation and holding

Open **Arms** and click **Start dual-arm gravity compensation**. Tick the on-site confirmation, type `BOTH` and click **Confirm start**. Both arms are enabled together, and the grippers may open and close.

![Start compensation](docs/english/images/04-teach-confirm.png)

When both arms report feedback, support them in the folded rest pose and click **Hold both**. Automatic calibration can start only when both arms show **Pose hold**.

![Hold both](docs/english/images/05-arms-hold.png)

**Automatic calibration returns to wherever it started.** Start from the folded rest pose, so that both the end of a run and **Return to start pose** bring the arms back to an unloaded position.

### 4. Choose a profile and place the board

Open **Calibrate → Automatic**:

1. Under **Pose profile**, choose **Dual V2 · Diverse** (50 wrist poses) or **Dual V1**.
2. Drag the **Speed** slider. The real robot allows 3–15°/s, 10°/s recommended; demo mode allows up to 20°/s.
3. On the real robot, two temperature cards show the hottest motor of the left and right arm: green below 58 °C, amber at 58 °C or above (rest the arm soon), red at 65 °C or above. The line under each value lists J1–J6.

![Automatic page](docs/english/images/06-auto.png)

**Placing the board.** The 52 template poses were planned for one fixed board position. If the board seen by the overhead camera is more than 15 mm or 4° away from the template, Studio refuses to start and asks you to restore the board to the template position. The real-robot page offers two guides:

- **Text guide**: moves in overhead-image directions, for example "left 12 mm · up 20 mm · turn clockwise 3°". It turns green and shows **In place ✓** once inside the tolerance.
- **3D guide**: after **Preview route**, the preview shows a **green board (template position)** and an **orange board (current position estimated by the overhead camera)** joined by a line. Move the real board until the two overlap.

The board must not move during a run (tolerance 5 mm, 2°); otherwise Studio reports `Board moved` and pauses.

### 5. Preview the route

Click **Preview route**, then **Play route · 4×** to replay the whole route. Drag to rotate and scroll to zoom. The red post and the cylinder above it are keep-out zones; the blue lines are the planned gripper paths.

![Route preview](docs/english/images/07-preview.png)

The **Enlarge** button at the top right of the preview switches to a full-window view. Press Esc or click it again to return.

![Enlarged preview](docs/english/images/07b-preview-enlarged.png)

You can start only after every start condition listed on the page is met (both arms holding, preview loaded, board in place, and so on).

### 6. Run automatic calibration

Click **Start auto calibration**, check the dialog (profile, number of steps, speed, overhead camera envelope) and click **Confirm & run**. Studio first checks the full route from the current pose and creates a new task automatically.

![Confirm](docs/english/images/08-confirm.png)

During the run:

- Only one arm moves at a time while the other holds. At each pose Studio waits until both arms have been still for 2 s before capturing.
- The status line shows the phase (`checking`, `moving`, `settling`, `capture`) and the step `n/52`. In the preview, green is live feedback and the pale arm is the target.
- **Pause** (on the page, or **Pause sequence** in the top bar) stops new targets; the arms keep holding where they are. After fixing the problem, click **Resume**: Studio re-checks the remaining route from the current pose.
- **End sequence** ends this run; captured samples stay in the task.
- **Return to start pose** is available whenever no run is in progress (paused, ended or finished). Both arms return, one after the other, to the hold pose recorded when the task started. Use it to stop part-way or when an arm runs hot: pause first, then click it. You can also pause during the return.

![Running](docs/english/images/09-running.png)

Do not leave the arms paused in an extended pose: the left J2 carries about 15 N·m there and heats up noticeably within minutes.

When all steps are done, Studio solves, moves both arms back to the start pose and shows `done · 52/52`.

![Done](docs/english/images/10-done.png)

### 7. Review and export results

Open **Calibrate → Results**. Each camera shows the median and P95 holdout reprojection error; the acceptance limit is a median of 5 px or less. Below are the intrinsics and the extrinsic matrices `left_gripper_T_color`, `right_gripper_T_color`, `left_base_T_top_color` (and `left_base_T_right_base`). Convention: `A_T_B` maps points from frame B into frame A, the world frame is the left base, units are m and rad.

![Results](docs/english/images/11-results.png)

**Full JSON / YAML** exports all intrinsics and extrinsics at once. Results are marked **Validation only · Not deployed**: until timing accuracy and depth validation at a different board position (≤1 cm) pass, they are candidates only. See the [calibration method](docs/english/CALIBRATION.md).

### 8. Data and settings

The **Data** page manages tasks: switch tasks, exclude or restore single samples. Deleted tasks go to the trash first. Solve again after changing samples.

![Data](docs/english/images/12-data.png)

The **Settings** page reads and syncs camera intrinsics, runs the connection and teach preflight, and disconnects and restores the network.

![Settings](docs/english/images/13-settings.png)

### 9. Shutting down

1. If a sequence is running, click **Pause** or **End sequence** first. If the arms are not folded, click **Return to start pose**.
2. Confirm both arms are at rest and carried independently by their supports.
3. Open **Arms**, click **End gravity compensation** (or press Q) and confirm.
4. Click **Stop preview** on the Studio page. To restore the network adapter, use **Settings → Disconnect & restore network**.
5. Exit Studio from the Windows tray or press **Ctrl+C** in the Linux launcher terminal after ending compensation. Closing the web page neither ends compensation nor stops the backend.

After changing code or configuration, end teaching as above and restart Studio.

<a id="quest-teleoperation"></a>
## Part 2 · VR teleoperation and recording

[Launch Teleop on the laptop](INSTRUCTIONS.en.md#teleop) with the Quest connected there. The robot-hosted web page alone cannot forward a laptop USB headset.

![Teleop controls and recording](docs/english/images/tour/teleop.png)

### Connect and start

1. Connect the Quest to the computer running Studio via USB-C. Put on the headset and allow USB debugging until ADB shows `device`.
2. In remote mode, check the dedicated Ethernet connection to `192.168.50.1`. Studio marks link speeds below 1000 Mb/s in amber. In local mode, check that `can0` and `can1` are up on the robot PC.
3. Select **Set up ADB forwarding** and check ports 8443 and 3478. Remote mode also shows the 8443 relay and 18450 control tunnels.
4. Start coturn if needed and check the 3478 listener. Turn on Wi-Fi on the Quest.
5. Enter the default task in **Task description**. When someone is at the emergency stop, select **Start session** and tick the confirmation.
6. Select **Open headset page**, then choose **Start Teleop** in the headset. Check the Quest frame age, camera feeds and measured joints in Studio.

### Optional camera preview before starting

In **Teleop**, choose **Start shared preview** to switch from calibration video without enabling the arms. Wear the Quest and select **Open headset page**. Enable **Camera streaming** in headset settings if needed. Desktop camera switches affect only the current window. Confirming a teleoperation session briefly interrupts video while the relay changes. Reopen the headset page once the relay is ready if video does not return.

The dashboard and Teleop share one video connection across page switches. In a read-only window, select **Take control here** in the session controls. Confirming a session automatically releases calibration preview and switches to teleoperation video.

<a id="recordings"></a>
### Record, save and export

Starting a session does not start a take. Save the current take **before** parking.

Set a task and select **Start take**, then **Save take** or **Discard take**. A blank task uses the session default. Discard shows the frame count and requires confirmation. After the session ends, remote mode can **Pull dataset** for the path reported during the session in this Studio window. Local mode shows the dataset path for direct access.

**Pause** freezes both arms while they stay powered and ignores Quest input. Recording continues and includes the frozen segment. Release both grips to **Resume**, then grip again to move. If the control link goes stale for more than 1.5 s, Studio shows a red alert and the console issues no automatic pause. The control window can still request **Park & power off**. **Exit VR** leaves the robot powered and holding.

Use **Return to home (stay powered)** for the left arm, right arm or both. Release both grips before confirming. During HOME, the other arm holds, the session and recording continue, and a paused session stays paused when homing finishes. **Park & power off** returns both arms to the same pose, powers down, ends the session and discards the unsaved take. Check the park status until it shows the session has ended.

In **Data management → Teleop recordings**, select a session to play or download each view. A video copy contains images only. Pull the LeRobot dataset after ending the session and refresh the list. The dataset replaces its preview in the list. Frame counts and durations cover the session. Video files can span multiple takes. Select **Download joint data (CSV)** for episode, frame, timestamp (seconds), global index, and measured and commanded joint angles (radians) and gripper values across the entire session.

On the robot PC, Studio reads completed sessions from `~/karma-v4/work/datasets/` directly. Refresh the recording list after the session closes.

## Practise in demo mode

Use the simulated devices to explore the controls. Demo mode does not produce real recordings.

```powershell
.\studio\.venv\Scripts\python.exe -B -m studio.launcher --demo
```

Demo data is stored separately from real data. Demo mode hides the temperature cards and the board placement guide.