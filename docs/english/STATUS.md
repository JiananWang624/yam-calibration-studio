# YAM Studio · Verification status

[简体中文](../chinese/STATUS.md) · **English**

[1. Calibration](../../USER_GUIDE.md#calibration) · [2. VR teleoperation and recording](../../USER_GUIDE.md#quest-teleoperation) · [Launch commands](../../INSTRUCTIONS.en.md)

## 1. Calibration

**V1 completed 52/52 steps on the real robot and was solved. Holdout errors for all three cameras pass, but the extrinsics are still candidates and must not be deployed.** Timing accuracy and depth validation at an independent board position have not passed acceptance.

### Goal and conventions

Using one fixed ChArUco board, solve each wrist colour camera to its gripper, the right base to the left base, and the overhead colour camera to the left base. The left base is the world frame; `A_T_B` maps points from frame B into frame A; lengths in m, angles in rad. Joint angles on the page are shown in degrees.

### Current capabilities

- On Ubuntu 22.04, the Linux client builds and runs in the foreground. The offline suite and a Chrome Demo session verified the three simulated camera feeds, dual-arm hold, and shutdown. The V1 simulation completed 52/52 steps at 20°/s with a successful pause and resume. Median holdout errors were 1.59 px for the left wrist, 2.62 px for the right wrist and 0.53 px for the overhead camera (local `linux-sequence-v1.log`). Station SSH and all three live feeds were subsequently verified. Linux calibration teaching remains a separate acceptance item. [Linux quick start](../../docs/english/REFERENCE.md#quick-start--ubuntulinux)
- Studio provides three RGB-D previews, intrinsics checks, manual grouped capture and automatic calibration. The automatic flow checks the full route from the current dual-arm hold pose, moves one arm at a time, captures with measured feedback and, after a pause, re-checks the remaining route and continues. After solving, holdout errors can be reviewed and exported as JSON / YAML.
- The [V1 baseline](../../config/templates/yam_dual_v1.json) ran on the real robot at 6°/s; both pauses resumed successfully after folding. The candidate file is `candidate-20261219T232408269587Z.json` and belongs to the **board position before the reset**.

| Holdout | Median | P95 | Corners |
|---|---:|---:|---:|
| Left wrist | 2.03 px | 3.15 px | 483 |
| Right wrist | 1.14 px | 2.94 px | 499 |
| Overhead | 0.31 px | 1.03 px | 226 |

- [V2 Diverse](../../config/templates/yam_diverse.json) runs stably from the real-robot page at 10°/s (3–15°/s selectable). Its depth cross-validation and timing acceptance are also outstanding.
- The [automatic executor](../../studio/auto_calibration.py) adds start retries, a 2 s settle before capture, a per-arm return to the task's start pose after solving, and a **Return to start pose** button on the page (usable when paused, ended or finished). A failed return is only logged and the arms keep holding; existing results are unaffected. Both returns are verified in simulation; real-robot confirmation is pending.

### Control approach

[Robot-side control](../../scripts/remote/yam_teach.py) keeps the vendor kp/kd and the reported target `goal`, and only corrects the position command sent to the motors. In six-joint hold it integrates `goal − q` and commands `goal + trim`; the gripper is excluded.

| Phase | Gain | Bias rate limit | Condition |
|---|---:|---:|---|
| Static trim | 2 s⁻¹ | 1°/s | Per-joint absolute velocity <0.05 rad/s |
| Motion trim | 4 s⁻¹ | 2°/s | Follows segment targets, continues 0.3 s after the last |
| Fast unwind | 8 s⁻¹ | 5°/s | Bias opposes the error |
| Friction preload | — | 5°/s | J1–J3 only, up to 1.5 N·m in the motion direction; larger same-direction bias kept; skipped when leading |

- Integration only while 0.1° < absolute error < 2.5°. Extra torque is capped at 4 N·m for J1–J3 and 0.5 N·m for J4–J6; the angle bias cap is the torque cap divided by kp. Commands respect driver limits, and non-negative J2/J3 targets are not trimmed below zero. Cleared on a new hold or release.
- [Motion guards](../../studio/motion.py) keep the ~2° tracking guard, the 0.04 rad hold-target vs feedback gate, and auto-release above 0.1 rad. Pose drift tolerance is 1°. Arrival requires real progress, every joint residual ≤1° and 0.2 s of settling; an ACK only means the command was received.
- Non-transit steps additionally wait for 2 s of continuous stillness on both arms before capture, up to 8 s, after which frames are still screened individually. Pause only stops new commands; the arms may still carry load. See [issues and fixes](ISSUES.md).

### Outstanding work and known limits

- On 2026-12-19 both templates were re-referenced to the board position from the mean of 50 overhead frames; the board had moved about 26 mm and turned about 2°. Only the reference was updated; arbitrary board positions are not adapted automatically.
- Extended, left J2 sees about −11 to −15 N·m, above the ~9 N·m rated reference of the DM4340; the exact hardware sub-version is unconfirmed. J2 trim has saturated before, and the load of wrist cameras, brackets and cables is not identified. Parameters were tuned mainly on the left arm; the right arm completed V1 but lacks independent tuning validation.
- [Station measurements and config](PROJECT_FACTS.md) record a 515 mm base spacing; V1 solved the right base at (0.0004, −0.5274, −0.0052) m. Spacing, height difference and orientation need re-measuring. Model checks do not prove real clearance or hardstop positions.

## 2. VR teleoperation and recording

- **Teleop** adds a live setup checklist, three switchable video feeds, joint and gripper telemetry, and take controls. The checklist covers Quest USB and ADB, Ethernet and tunnels in remote mode or CAN and ADB forwarding in local mode, coturn, session startup and the headset page. [Operator walkthrough](../../USER_GUIDE.md#quest-teleoperation)
- **Return to home (stay powered)** keeps the session and recording active. **Park & power off** uses the same target pose, powers down both arms, ends the session and discards the unsaved take.
- Frontend build and offline contract tests cover both runtimes. Station session `20261220-232333` saved one take at 30 FPS. Browser checks verified playback of all three 49.33 s streams and 1,480 rows of joint data. The separate robot-hosted page also displayed all three live cameras. These checks do not establish calibration accuracy or verify HOME after XR loss.

## Remaining calibration checks

1. Freeze the candidate and, per the [acceptance method](CALIBRATION.md), cross-validate registered depth against FK at a different board position; 3D error must be ≤1 cm. Independently measure exposure mapping and joint feedback timing error. Do not deploy before both pass.
2. Check the station, actual load and gravity model; re-check tracking and heating on both arms and avoid waiting extended. After confirming fall protection, stop paths and clearance on site, verify the new V2, settle, retries and return home on the real robot.
