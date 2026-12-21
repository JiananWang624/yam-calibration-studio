# YAM Station and Devices

[简体中文](../chinese/PROJECT_FACTS.md) · **English**

[1. Calibration](../../USER_GUIDE.md#calibration) · [2. VR teleoperation and recording](../../USER_GUIDE.md#quest-teleoperation) · [Launch commands](../../INSTRUCTIONS.en.md)

This is the configuration of this station. When moving to other hardware, re-check the network adapter, host fingerprint, device identifiers, limits and intrinsics. Operation is described in the [README](../../README.md).

## Host and network

- `taco-Amd-Am5`, Ubuntu 6.8.0-149-generic, system Python 3.10.12. SSH target `taco@192.168.50.1`, key `~\.ssh\yam_taco`, ED25519 fingerprint `SHA256:ht34xx2VFelNhizLJxZ1Zi1Ixeqqlm/FLD9FsKyrzlo`.
- The [direct-link helper](../../scripts/windows/direct-link.ps1) uses Windows "Ethernet 18" (B0-25-AA-85-3B-1C, 192.168.50.2/24) and gives the host 30-56-0F-25-1B-10 a 300 s lease, with no gateway or DNS. The same user reuses the session; closing the terminal keeps the link.
- The [maintenance script](../../scripts/windows/robot-connect.ps1): `-Status` shows the session and `-Check` checks SSH. Use `-Stop` to restore DHCP and remove the temporary firewall rule only if you started the session and all work is finished.
- The [sudo cache](../../scripts/windows/yam-sudo.ps1) is encrypted with the current user's DPAPI after the first successful check, at `%LOCALAPPDATA%\YAM\taco-sudo.dpapi`. Programs under the same account may decrypt it; delete the file after a password change or when you stop reusing it. Windows elevation is approved separately.

## Software baseline

| Environment | Version and source |
|---|---|
| Windows | Python 3.13, OpenCV 5.0.0 (aruco), NumPy, pyrealsense2 2.58.2 |
| Host | `~/newt-starter-yam-bimanual`, commit `ecd9fc7c99294c96d1b4266d1a8ff6eacaa841e7`; in `.venv-control`: Python 3.11.16, NumPy 2.2.6, MuJoCo 3.13.0, pyrealsense2 2.58.4.10922 |
| Driver | i2rt 1.1.2, installed commit `120c3c81400171174604e503943f8d1ebc891058`, Viser 1.1.1 |

The host's `yam/realsense_rig.py` has local changes and `scripts/manual_wrist_check.py` is untracked, so the commit alone cannot fully reproduce it. Editing Windows files does not update the host repository.

## Arms and CAN

Left and right are defined by the overhead view. CANable 2.5, candleLight / gs_usb, 1 Mbit/s. The vendor default is left can1, right can0, the reverse of this station.

| Arm | Channel | Label | CAN USB serial | Path |
|---|---|---|---|---|
| Left A | can0 | YAM-26070294 | 2080378445465006 | usb-0:2 |
| Right B | can1 | YAM-26070293 | 208D37804546500A | usb-0:3.2 |

- After re-cabling, confirm both buses are DOWN and use `-IdentifyCan` to match LEDs, labels and serial numbers one by one. Use `-ReadJoints` only when the site is safe, both arms are still and powered, and there is no other CAN traffic. It brings the interface up briefly and sends query frames without enabling the motors. Check for 7 replies per bus, errors, and both buses DOWN afterwards; do not retry automatically on anomalies.
- xout at address 81 is the output-shaft register, queried sequentially. The driver angle is (accumulated feedback position − offset) × direction, corrected once by ±2π if the start-up feedback is outside ±π. The conversion between the two is not validated; formal FK uses driver angles only.
- **The station has a main power switch but no separate emergency stop.** Teach enables the motors, and gravity compensation still applies force. Both arms must be independently supported with fall protection. Park them and confirm they are carried before exiting. The driver shuts the arms down in sequence, so a blocked first arm can affect the second, with no per-joint confirmation of torque release. Closing the log, page or SSH does not prove torque is off. See the [teach baseline](../../config/teach_baseline.json).

## Kinematics and load

- I2RT YAM v1 dual arm; `yam.xml` and `linear_4310.xml` are combined at runtime, mounting parameters from `linear_4310.yml`. The [exported model](../../config/robot/20261219T134812Z--model.json) computes the gripper pose in each base from J1–J6 driver angles. The maximum absolute difference over 19 reference matrices is ≤3.53×10⁻¹⁵, which only shows model consistency.
- The [station](../../config/station.json), per the on-site report, puts the right base 515 mm along −Y of the left base, the table at Z = −10 mm, and a Ø30 mm post at the midpoint with 20 mm clearance. The vendor URDF's 610 mm spacing and overhead D405 do not apply. The [URDF comparison](../../tests/test_urdf.py) only checks single-arm FK. Spacing does not constrain the extrinsic solve.
- J1–J3 are DM4340 and J4–J6 DM4310, all with direction +1. DM4310 no. 7 drives the LINEAR_4310 parallel gripper, `gripper_limits: null`, `needs_calibration: true`; the opening mapping is unmeasured. The default driver has `hold_position=True` and initialisation may open and close the gripper; never use it to probe the connection or run the default home.
- Gravity terms are computed for all six joints; the gripper term is zero. Studio whole-arm hold P does not control the gripper; maintenance terminal H holds J6 only and F returns to free drag. The extra position trim is described under [control approach](STATUS.md#control-approach).

| Installed yam_v1 parameters | J1 to J6 |
|---|---|
| kp / kd | 80, 80, 80, 10, 10, 10 / 5, 5, 5, 1.5, 1.5, 1.5 |
| gravity_comp_factor | 1, 1.1, 1.1, 1.2, 1, 1 |
| grav_comp_kd | 0.1, 0.1, 0.1, 0.3, 0.05, 0.05 |
| coulomb_friction | 0.3, 0.3, 0.3, 0.06, 0.06, 0.06 |

## RealSense cameras

| Position | Model | SDK serial | Firmware | Depth unit |
|---|---|---|---|---|
| Overhead | D435 | 262522072199 | 5.15.1.55 | 1 mm |
| Left wrist A | D405 | 262622270090 | 5.15.1.55 | 0.1 mm |
| Right wrist B | D405 | 128422272457 | 5.12.14.100 | 0.1 mm |

USB paths 2-3.1, 2-3.3 and 2-3.4 correspond to system serials 401323024190, 262723078542 and 133323070514. All three share a USB 3 hub and are selected by SDK serial. The host has `99-yam-realsense.rules`; after re-plugging, re-check permissions with `-Inspect`. 848×480, 15 fps, BGR8 + unregistered Z16, no hardware sync.

The [intrinsics snapshot](../../config/camera_intrinsics.json) contains colour and depth intrinsics, distortion, scale and the depth-to-colour transform. [Sync checks](../../studio/intrinsics.py) match by serial and back up by SHA-256 to `config/intrinsics_history` before updating. Old tasks are checked against the manifest's `config_sha256`; re-verify after changing hardware or resolution.

## Which computer owns the devices?

The robot PC hosts the cameras and CAN interfaces. Calibration teaching uses the station driver environment. VR control uses KARMA v4 in `~/karma-v4`. For a Quest attached to the laptop, the laptop owns ADB and runs Studio. The optional robot-hosted page uses local cameras and reads `work/datasets/` under the KARMA directory.
