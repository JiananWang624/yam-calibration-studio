# yam-studio · Dual-arm calibration and VR teleoperation

**English** · [简体中文](README.zh-CN.md)

[**Linux robot startup instructions · Ethernet cable and SSH**](INSTRUCTIONS.md) · Run Studio on the laptop and KARMA on the robot computer.

> **New here? Start with the [User Guide](USER_GUIDE.md)** — the full page workflow step by step, with screenshots: start-up, gravity compensation, board placement, automatic calibration, results and shutdown.
>
> **Platform** · See [Windows](#quick-start--windows) and [Ubuntu/Linux](#quick-start--ubuntulinux). The Linux client has been tested offline on Ubuntu 22.04.

Other docs: [user guide with screenshots](USER_GUIDE.md) · [issues and fixes](docs/english/ISSUES.md) · [status](docs/english/STATUS.md) · [calibration method](docs/english/CALIBRATION.md) · [station facts](docs/english/PROJECT_FACTS.md)

## Start VR teleoperation on the configured Linux station

Connect the laptop to the robot computer by Ethernet and the Quest to the laptop by USB. From the installed Studio checkout, run:

```bash
studio/.venv/bin/python -B -m studio.launcher --teleop-page
```

Use **Teleop** to connect, prepare ADB and coturn, and start the session. If you have already started KARMA over SSH, join the existing session. See [INSTRUCTIONS.md](INSTRUCTIONS.md) for first-time setup, SSH commands, and recording export.

## Quick start · Windows

From PowerShell in the project root, with Python 3.13 x64, Node.js 24 and npm:

~~~powershell
powershell.exe -NoProfile -File .\studio\setup.ps1
.\studio\.venv\Scripts\python.exe -B -m studio.launcher --demo
~~~

Exit Studio from the tray before installing or updating. Demo uses separate data and no robot. The UI defaults to English; select **Language → 简体中文** to switch.

**Real hardware:** double-click **YAM Studio** in the project root. Studio attempts a wired connection and three previews, not motor activation. Networking may prompt for administrator access. Relaunching reuses the running service; refreshing the page does not replace it.

This client targets one station and does not include the robot's driver repository. Before using another station, verify [device and credential requirements](docs/english/PROJECT_FACTS.md), [network adapter](scripts/windows/direct-link.ps1), [connection checks](scripts/windows/robot-connect.ps1), [teaching baseline](config/teach_baseline.json) and [station configuration](config). Do not reuse another unit's serial numbers, camera intrinsics or limits.

## Quick start · Ubuntu/Linux

From the project root, put Python 3.13, Node.js 24 and npm on PATH. Set `YAM_PYTHON` to the Python 3.13 executable if needed.

~~~bash
./studio/setup.sh
studio/.venv/bin/python -B -m studio.launcher --demo
~~~

Studio runs in the foreground and opens the browser at `127.0.0.1:8767`. Use `--headless` to skip opening a browser. End any active teaching session before pressing **Ctrl+C** to stop Studio.

For the existing station, use the configured YAM direct link. On a NetworkManager host, if the link needs starting, run `bash scripts/linux/robot-connect.sh --hold <ethernet-interface>` with the dedicated interface in a separate terminal. Keep that terminal open until Studio has stopped. This helper requires `sudo`, `nmcli`, `dnsmasq` and `systemd-run`.

Run `studio/.venv/bin/python -B -m studio.launcher` for SSH and camera preview on port 8766. OpenSSH uses `~/.ssh/yam_taco` and verifies the station's pinned host fingerprint. Add `--enable-teaching` only when preparing an authorized hardware session. Enter the robot's sudo password at the launcher's terminal prompt. Studio keeps it in memory for that session and still requires the on-page confirmation and station baseline checks. Linux hardware operation is pending on-site verification.

Run the offline test suite with `studio/.venv/bin/python -B -m unittest discover -s tests -v`.

## Set up

1. Fix one [ChArUco board](config/charuco_board.json) where the overhead camera can see it and both wrists can reach suitable views. Do not move the board, camera mounts or bases during a task. The views are wrist A (left), overhead and wrist B (right). Click the expand icon to zoom; Esc returns.
2. With both arms independently supported, use **Studio → Start dual-arm gravity compensation**. Confirm on site and type `BOTH`. Both grippers may move. Wait for feedback from both arms before adjusting. Support both arms at rest and choose **Hold both**. Check **Pose hold** on each side.
3. Hold covers J1–J6, not gripper opening. It is compliant: an error above 0.1 rad on any joint can release that arm to free drag. Support it before changing modes. Do not end compensation to change arms.

## Camera intrinsics

Start real preview and open **Settings → Camera intrinsics → Read intrinsics**. The SDK refreshes active profiles every second. Compare RGB and depth for all three cameras. Only update if different: stop teaching and auto capture, close the task (samples are kept), then confirm **Update local file**. Studio archives the previous file under config/intrinsics_history and atomically replaces the [snapshot](config/camera_intrinsics.json). Restart Studio before creating a task. Old tasks require the original configuration hash to resume. This is not a camera replacement or resolution migration tool.

## Automatic calibration

On either arm, J2/J3 can start as low as −1°. Manual preview includes inward recovery to 0.1° by default; automatic plans use their in-range targets. Feedback is not clipped. Once recovered, commands cannot return below 0.1°. Studio checks measured movement, settling for 0.2 s and a maximum 1° residual per joint. A stationary joint can still fail despite a command acknowledgement. The same 1° band applies to capture; FK uses paired measurements, not planned angles. These are software criteria, not verified robot accuracy.

Choose [Dual V1](config/templates/yam_dual_v1.json) or [Dual V2 · Diverse](config/templates/yam_diverse.json) under **Pose profile**. Preview V2 first for more varied training views with unchanged holdouts and a longer route. **Edit poses** adjusts J1–J6 (degrees) by step with a 3D preview. Built-ins are read-only. Save a named copy under config/templates/local, keep its name to update it or rename to duplicate. Download the selected JSON for reuse. Saving checks joint limits, duplicate poses, predicted corners and the reference path without moving hardware.

Open **Calibrate → Automatic → Preview route**, click **Play route · 4×** to review the route and select **Start auto calibration**. After preflight Studio creates a separate task automatically. The [reference template](config/templates/yam_dual_v1.json) uses the 2026-12-19 18:59:19 task, not a recording to replay verbatim. Use the same board location and mounting geometry. It does not retarget arbitrary board placements. Follow the on-page placement guide (moves and turns in overhead-image directions) and make the orange board (current) overlap the green board (target) in the preview: center within 15 mm of the template, orientation within 4°.

- Verify both arms are holding and all three views are online. Check the overhead camera head fits the model: a cylinder of 100 mm diameter on the post axis, 660–710 mm above the base plane ([station](config/station.json)). If it does not, do not use this template.
- Check the entire route **from the current pose**, including transitions, before starting. A check from the template's reference pose is not a substitute. Keep Studio in focus and monitor the run.
- One arm moves while the other holds. The sequence includes training, separate holdout poses and transit steps. Check progress and inspect any rejection before continuing. A pause stops further commands, not gravity compensation. While paused you may move an arm manually, for example back to rest to cool down; **Resume** then re-checks the remaining route from the current pose. Or use **End sequence** before switching to other controls. Before each capture Studio waits until both arms have been still for 2 s. After solving, both arms return to the hold pose recorded when the task started; when not running (paused, ended or done) you can also click **Return to start pose**. In extended poses the left J2 carries about 15 N·m, so do not leave it paused there for long; the temperature cards turn amber at 58 °C. See [issues and fixes](docs/english/ISSUES.md).
- Review the resulting candidate in **Calibrate → Results**. A model check or Demo run does not establish physical clearance, timing accuracy or tracking on hardware.

## Manual capture

**Calibrate → Manual** lets you position the arms yourself. **Auto capture** here only saves stable observations; it does **not** move the robot.

1. Create or open a task. Select **Training → Auto capture**. Vary distance, pitch and tilt. Hold still for about a second after each change. Check each wrist's count independently. You can also click **Capture now** or press Space outside controls.
2. Target 20 training poses per wrist, then **Holdout** with five new poses per wrist. Include three overhead frames in each split. Captures save RGB-D data, joint feedback and timestamps.
3. Stop auto capture and select **Solve**. Minimum per wrist: 15 training and three holdout poses. Resume a task only if the physical setup and configuration are unchanged.

## Results and data

**Results** shows intrinsics even without a solution. After solving, inspect color extrinsics, held-out errors and the shared 3D frame view. `A_T_B` maps B into A; the world origin is the left base. Wrist cameras move with their grippers. **Full JSON / YAML** exports the calibration bundle. Verify timing and independent depth accuracy before deployment; see [calibration criteria](docs/english/CALIBRATION.md).

**Delete latest sample** or a thumbnail's **Delete** excludes one observation, not a whole batch. Use **Data → Excluded** to restore it. Solve again after changing the sample set. Task deletion moves the task to **Trash**. Permanent deletion requires the task name and cannot be undone.

## Joint targets

In **Arms**, drag the 3D view to orbit and scroll to zoom. With teaching off, the example pose is preview-only and clears on startup. With feedback, the model follows measured joints; a frozen view is not a live pose.

Stop capture and engage pose hold on both arms. Select an arm and enter **absolute J1–J6 angles in degrees**. Unedited joints retain their setpoints. **Simulate** does not move hardware. Review the path and confirm **Execute** to move one arm. Manual and automatic motion default to 3°/s. Hardware commands range from 3 to 15°/s; Demo allows 3–20°/s. The command ceiling is not a measured tracking speed.

The [station model](config/station.json) uses 515 mm base spacing, a table 10 mm below the bases, and a 30 mm diameter post at the midpoint with 20 mm clearance. Base height and orientation assumptions still need verification. Software limits are inside model limits, not measured hard stops. Models cannot cover people, cables, payloads, free dragging, startup or other control software.

## Quest teleoperation

Open **Teleop** for the six-step setup checklist, three switchable camera feeds, measured and commanded arm readings, and take recording. The control window can send commands. Other windows can monitor the session. Shared preview can switch directly from calibration preview.

Remote mode is the default and uses the dedicated Ethernet link and SSH tunnels. On the robot PC, select local mode with `--teleop-local` or `YAM_STUDIO_TELEOP=local`. Local setup checks `can0` and `can1` and uses ADB forwarding. Datasets are already on the robot PC in local mode.

**Return to home (stay powered)** moves the selected arm or both arms to the home pose and keeps the session and recording active. **Park & power off** uses the same pose, powers off both arms, ends the session and discards the unsaved take. Both commands require an on-screen confirmation. The [Teleop walkthrough](USER_GUIDE.md#quest-teleoperation) covers setup and recording.

## Pause, exit and maintenance

- **Pause** stops new setpoints; a sent step can still finish. Losing focus or fresh feedback can interrupt motion. Check the actual pose before resuming. This is not an emergency stop.
- Compensation has no countdown. Closing the browser or preview does not stop it. The first window has control; **Take control here** transfers control when idle and pauses auto capture.
- To stop, pause motion and capture, park both arms while compensated, then verify both supports bear the full load. Press **Q** or **End gravity compensation** and confirm. A lost connection or driver fault can remove support on either arm; the other may still be active. Inspect both arms before retrying preflight.
- Stop preview and disconnect in **Settings**. Windows can restore its connection from Studio. On Linux, release the dedicated link in the terminal where you started the helper, after exiting Studio.
- Maintenance: `.\scripts\windows\robot-connect.ps1 -Help`. Captures, reports, dependencies and built UI files stay out of Git. Field records in the notes are local to the original workstation.
