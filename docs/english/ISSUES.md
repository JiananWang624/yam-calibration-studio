# Issues and Fixes

[简体中文](../chinese/ISSUES.md) · **English**

[1. Calibration](../../USER_GUIDE.md#calibration) · [2. VR teleoperation and recording](../../USER_GUIDE.md#quest-teleoperation) · [Launch commands](../../INSTRUCTIONS.en.md)

A paused arm may still be carrying load. Check the hardware, feedback and temperatures before deciding to continue. If the link drops, do not rely on an automatic retreat. Device identifiers are in [station facts](PROJECT_FACTS.md); control parameters and acceptance scope are in [status](STATUS.md).

## Connection and CAN bus ownership

| Symptom | Cause | Fix and on-site handling | Status |
|---|---|---|---|
| "Connection or preflight failed, check the cable, host and terminal ownership", log contains `Expected can0 DOWN` | The vendor Viser page was holding can0; a second controller cannot take over an active bus. | **Fold the left arm and support it independently first, then close the page.** [Viser](../../scripts/remote/yam_viser.py) exits once the last page disconnects: about 30 s later if the arm is enabled (torque is released), about 10 s if not. Confirm the process has exited and the bus is DOWN, then re-run preflight. Do not kill the tunnel or run controllers in parallel. | Fixed |
| Only meant to check the connection, but the arm starts holding and the gripper opens and closes | Vendor driver initialisation can enable the motors and start gripper self-calibration; the default home is also out of limits. | Use `-Status` (local session) and `-Check` (SSH) of the [maintenance entry](../../scripts/windows/robot-connect.ps1). Never construct the driver, run `comms_check.py` or call the default home to probe the link. | Avoided |
| can0 motor 4 fails to initialise | Once a J3 reply arrived while waiting for J4; it is not proven that every failure is caused by out-of-order replies. | Check the [teach start-up](../../scripts/remote/yam_teach.py) log, left-arm power, cabling and CAN ownership. Confirm both arms are supported and their real enable state first; do not retry enabling automatically. | Open |

## Motion and arrival

| Symptom | Cause | Fix and on-site handling | Status |
|---|---|---|---|
| Starting folded, J2/J3 slightly below zero and preflight refuses | The unpowered arm sags; the old check treated the start as a target. | [Motion checks](../../studio/motion.py) allow a start down to −1°, recovering inward only; the target floor stays 0.1°. Feedback is kept as measured; if out of range, check supports and zeroing first. | Fixed |
| Left J3 gets a +1° command and ACK but does not move; arrival times out | Pure PD has steady-state error under unmodelled torque. 1° adds only about 1.4 N·m, while starting upward from the folded pose needs an extra 3.1–3.5 N·m. | The [robot side](../../scripts/remote/yam_teach.py) adds a bounded PI trim and friction preload during motion; the first three V1 poses went from 0/3 to 3/3. Judge by measured motion and residuals; do not stack targets or raise whole-arm gains. | Fixed |
| J4 overshoots the target by about 1° and the sequence pauses | Low wrist friction and low kp; the preload pushed the joint past the target. | [Preload and unwinding](../../scripts/remote/yam_teach.py): no preload on J4–J6, preload skipped when leading, bias cleared quickly after overshoot. If it recurs, check per-joint error and `trim`; do not loosen the guards. | Fixed |
| Switching arms reports "pose has changed, read the current angles again" | The previous arm was still removing its residual after arrival; drift exceeded the old 0.29° tolerance. | [Motion](../../studio/motion.py) now uses `DRIFT = 1°`. The [auto sequence](../../studio/auto_calibration.py) retries the start from the latest pose. If still refused, re-read both arms and check hold and route. | Fixed |
| "Wait for the arm to be still" | Velocity noise or real residual vibration at the end of the route check trips the stillness gate. | [Start retries](../../studio/auto_calibration.py) retry this and the previous message every 0.5 s, up to 6 times. If refusals persist, check velocity feedback and vibration; do not bypass the stillness check. | Avoided |
| `Target tracking error` mid-sequence | After a move, the check found a residual >1° or absolute velocity ≥0.05 rad/s. The physical cause of the one V1 right-arm trigger is unknown. | Confirm the pause, feedback and clearance, safely fold the loaded arm, clear the cause and click **Resume**. The [executor](../../studio/auto_calibration.py) re-checks the remaining route from the current pose; V1 recovered this way. Stop and investigate if it repeats. | Avoided |
| Arm still trembling at capture after arrival | Residual vibration after the arrival decision; the hold trim keeps correcting. | [dwell](../../studio/auto_calibration.py) waits until both arms have absolute velocity <0.05 rad/s and the moving arm is within 1° for 2 s continuously. After 8 s it falls back to per-frame checks; transit steps skip it. If it still shakes, pause and check mounts and load. | Avoided |
| Arms left extended after solving | The old flow kept holding in place at the end. The vendor `HOME_LEFT/RIGHT` puts J2 of both arms and J3 of the left arm at −90°, below the model limit. All-zero pushes against the real hardstops at about 0.3–0.6° and heats up. | [homing](../../studio/auto_calibration.py) returns each arm after solving to `start_rad` from `sequence.json`, with J2/J3 at least 0.1°. Start folded and check hardware and log at the end. On failure the result is kept and the arms hold; park them safely. Real-robot return not yet verified. | Avoided |

## Heating

**Left J2 rose from 34 °C to a peak of 71 °C during a pause · Avoided**

In the V1 extended pose J2 holds about −15 N·m and keeps carrying it while paused; it reached 68 °C after about 4.5 minutes. Do not wait in an extended pose while troubleshooting. Once the pause, valid feedback and a safe route are confirmed, fold each arm to rest.

The [Automatic page](../../studio/frontend/src/AutoCalibration.tsx) shows the hottest joint per arm, with all six joints listed below. At 58 °C or above (amber), pause and fold; continue once all joints are at 45 °C or below. At 65 °C or above (red), retreat safely and stop this run. The colours are only hints; they do not guarantee an automatic retreat.

## Board and station

| Symptom | Cause | Fix and on-site handling | Status |
|---|---|---|---|
| `Board outside template: restore original position and orientation` | The template board position is the board centre and orientation in the overhead optical frame. After the 2026-12-19 reset of both templates the centre is about (−21.8, −59.0, 793.8) mm; orientation follows from the template board pose and overhead extrinsics. | Before starting, move the board using the [placement guide](../../studio/frontend/src/AutoCalibration.tsx) until the orange measured board overlaps the green template board in the [3D preview](../../studio/frontend/src/Twin.tsx): centre ≤15 mm, rotation ≤4°. During a run the limit is 5 mm and 2° relative to the start; beyond it Studio reports `Board moved`. Pause and check the mounting; never mix board positions. | Avoided |
| `Top camera: fixed board not visible` | No valid overhead board pose: fewer than 12 corners, RMS >2 px, and so on. | Following the [board check](../../studio/auto_calibration.py), check the overhead view for occlusion, glare and focus; continue only once detection is stable. | Avoided |
| A valid fold-back path is blocked by the overhead box | The old model used an infinitely tall 300 mm box above Z 550 mm; the start dialog still quoted the old size. | [Station config](../../config/station.json) and [path checks](../../studio/workspace.py) now use a Ø100 mm cylinder on the post axis, Z 660–710 mm, plus 20 mm. The solved overhead camera height of 0.678 m is consistent. Still check the whole camera and bracket on site; stop using the template if it does not fit. | Fixed |

## Cameras and timing

| Symptom | Cause | Fix and on-site handling | Status |
|---|---|---|---|
| Wrist A/B easily swapped with left/right arm | The vendor default CAN order is the reverse of this station. | The [English UI](../../studio/frontend/src/i18n/en.json) now says Left wrist / Right wrist. Check against the overhead view: left can0 = A (D405 262622270090), right can1 = B (D405 128422272457). After re-cabling, check the LEDs and SDK serial numbers. | Fixed |
| Holdout errors pass but the result is still a candidate | [Software pairing](../../scripts/remote/yam_stream.py) only estimates exposure and feedback times; the gaps shown on the page do not prove real timing accuracy. | Keep raw timestamps and depth, measure timing independently and validate depth at another board position per the [acceptance method](CALIBRATION.md). Do not deploy before both pass. | Open |

## Windows and Studio

| Symptom | Cause | Fix and on-site handling | Status |
|---|---|---|---|
| `station.json` fails to parse after editing | Windows PowerShell 5.1 `Set-Content -Encoding utf8` writes a BOM. | Save the [config](../../config/station.json) as UTF-8 without BOM in an editor, then check the JSON. | Avoided |
| Studio shows `stale` or asks for a restart and refuses motion | Runtime files or config changed while the [backend](../../studio/server.py) is still the old process. Once, ending teach let the left arm drop about 2°. | **Before editing files**, fold to rest, confirm both arms are independently supported, end teach and exit from the tray. Restart after updating; rebuild the frontend first if it changed. Refreshing the page does not help. If already locked, support the arms first; do not rely on a restart to release torque. | Avoided |
| Demo step 0 reports `Unstable feedback` | Rendering three views delayed simulated feedback beyond 0.15 s, so continuous stability could not be confirmed. | The [demo devices](../../studio/demo.py) now refresh hold feedback before each view is rendered, shortening the wait. Re-check with the [full-sequence simulation](../../tests/sequence_demo.py). On the real robot, the same message means checking real feedback latency. | Fixed |

<a id="teleop"></a>
## VR teleoperation and recording

| Symptom | Check |
| --- | --- |
| Quest missing on the SSH page | Use laptop mode when the USB cable is on the laptop. Web forwarding alone does not forward ADB. |
| Cannot start a session | Check control ownership and the setup checklist. End calibration teaching before starting KARMA. |
| No take after starting a session | Start and save a take explicitly. Parking discards the unsaved take. |
| CSV unavailable | Close the session, pull the full dataset on the laptop and refresh Data. The robot-hosted page reads local sessions directly. |
