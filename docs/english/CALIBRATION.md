# Three-Camera Calibration Method and Acceptance

[简体中文](../chinese/CALIBRATION.md) · **English**

[1. Calibration](../../USER_GUIDE.md#calibration) · [2. VR teleoperation and recording](../../USER_GUIDE.md#quest-teleoperation) · [Launch commands](../../INSTRUCTIONS.en.md)

This document covers camera and robot coordinate frames. Quest wrist calibration adjusts the controller pivot independently.

Conventions and the current candidate are in [status](STATUS.md). Each wrist pairs its own images with driver feedback, and all cameras share the fixed board, so the three cameras need not expose simultaneously.

## Fixed board and grouping

- The [ChArUco board](../../config/charuco_board.json) is mounted upright with an active pattern of 180 × 280 mm, using the OpenCV 14 × 9 layout by ID, 20 mm squares and 16 mm markers, compatible with DICT_5X5_100. The origin is the outer top-left corner of the pattern, X to the right, Y down, Z into the board. `rvec_rad` and `tvec_m` give the board-to-colour-optical-frame transform.
- First check the field of view, glare and occlusion for all three cameras; check frames are not grouped. Fix the board, bases and brackets, and make sure each wrist camera is rigidly attached to its gripper. [Manual capture](REFERENCE.md#manual-capture) covers different distances and multi-axis rotations, exposing only once still. Each wrist needs ≥15 training poses, the overhead camera ≥3 training frames, and each camera ≥3 separate holdout observations. Adjacent frames of the same pose must not cross groups; near-duplicate poses of one wrist (max six-joint change <0.035 rad) count once.
- [Template generation](../../studio/planner.py) rebuilds reference poses from exposure-interpolated angles and filters by limits, clearance, visibility and diversity. Each wrist has 20 training and 5 holdout poses plus two transits; the overhead camera has 3 training and 3 holdout frames. [V2 optimisation](../../studio/pose_diversity.py) only widens the training view variation, keeping the board position, transits and holdout targets. The offline reference [0, 90, 90, 0, 0, 0]° is for planning only. Before starting, the full route is checked from the real hold pose; board position requirements are in [issues](ISSUES.md).

## Time pairing and samples

The [capture side](../../scripts/remote/yam_stream.py) converts SDK global_time via the host's real-time vs monotonic clock offset and, when metadata is available, compensates the sensor-to-frame time difference. The feedback thread keeps about 100 ms of fresh seven-axis observations, converted with driver offsets and directions. An observation interval is not the motor sampling instant, so `sync_verified=False` is kept.

| Check | Requirement |
|---|---|
| Image | `serial` matches the [intrinsics](../../config/camera_intrinsics.json), `clock=host_monotonic_ns`, exposure `image_ns` an int64 scalar, `bgr` uint8[480,848,3] |
| Wrist feedback | `source=driver_joint_rad`; `joint_ns` is the end of the interval before exposure and the start of the interval after (two int64); `q_rad` holds the two matching rows of measured J1–J6 angles. Planned angles, xout and Windows receive times are not allowed |
| [Pairing bounds](../../tests/sync_remote.py) | The two inner ends bracket the exposure, gap in (0, 20] ms, each joint changes ≤0.002 rad. Each outer end within 20 ms of the exposure; only the camera thread may wait up to 20 ms for later feedback |
| Basic quality | ≥6 non-collinear corners per frame, PnP RMS ≤2 px. Automatic capture on the Manual page needs the wrist still for ≥0.3 s |
| [Auto sequence](../../studio/auto_calibration.py) | After settling, use new frames taken >0.3 s into the capture phase: valid pairing, ≥12 corners, RMS ≤1.5 px, full-image grey Laplacian variance ≥10. Mean wrist pairing within 1° of the target and 0.1° of live feedback. Pick the lowest RMS of 3 frames; pause if nothing is captured within 8 s |

[Sample storage and solving](../../calibration/yam_calibrate.py) use `{left,right,top}/{train,holdout}/<image_ns>.npz`. Back up the whole real `datasets/` or demo `demo-datasets/` folder, keeping indexes, manifests, raw colour and unregistered Z16, scale, frame numbers, joints and timing evidence.

## Solving and acceptance

Studio uses only valid training samples, solves each wrist hand-eye with the Park–Martin method, then registers both bases and the overhead camera through the shared board. FK is computed at exposure-interpolated times and satisfies

`base_T_gripper × gripper_T_color × color_T_board = base_T_board`

Candidates are stored by version as `solutions/candidate-*.json`. Solve again after changing exclusions; the standalone command-line solver does not read Studio's exclusions. The offline results page shows the combined pose from the nearest pair of valid samples and mean joint angles; it cannot be used to judge timing.

1. **Holdout reprojection.** Error over holdout corners per camera; the median must be ≤5 px, with P95 reported. Same-frame PnP RMS does not replace holdout error.
2. **Independent geometric validation.** Freeze the candidate, move the board to another position, register depth to colour and back-project, then cross-check against FK geometry; 3D error must be ≤1 cm. Re-check the measured base spacing, height difference and orientation. Repeated frames from the fixed overhead camera cannot test absolute accuracy.
3. **Timing validation.** Measure exposure clock mapping error, feedback observation delay, control rate, dropped frames and CAN errors. Pairing gaps on the page do not prove timing accuracy. Deploy only after all checks pass; re-validate the affected extrinsics after any mounting change.
