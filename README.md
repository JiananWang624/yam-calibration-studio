# YAM Studio

YAM Studio is a browser workspace for a dual-arm YAM robot with two wrist cameras and one overhead camera. Choose a workflow based on what you want to produce.

![Real YAM recording showing both wrist views and the overhead view of a cup and Quest controllers](docs/images/station/grasp-cup.png)

*Studio playback of a real robot demonstration, “grasp cup”, recorded on 20 December 2026. From left to right: left wrist, overhead and right wrist.*

| Workflow | What you do | What you get |
| --- | --- | --- |
| [1. Calibration](#1-calibration) | Align the three cameras and the two robot bases | Camera transforms, validation errors and JSON/YAML exports |
| [2. VR teleoperation and recording](#2-vr-teleoperation-and-recording) | Control both arms with a Meta Quest and save demonstrations | LeRobot v3 sessions, three videos and joint data in CSV |

[Start Studio](INSTRUCTIONS.en.md) · [User guide](USER_GUIDE.md) · [Technical reference](docs/english/REFERENCE.md) · [简体中文](README.zh-CN.md)

## 1. Calibration

Use a fixed ChArUco board to estimate the pose of each wrist camera relative to its gripper and the overhead camera relative to the left base. Collect samples automatically or by hand. Check the results on held-out poses before using a transform.

[Calibration walkthrough](USER_GUIDE.md#calibration) · [Method and acceptance criteria](docs/english/CALIBRATION.md) · [Current limits](docs/english/STATUS.md)

| Real overhead camera · Training sample | What to check |
| --- | --- |
| ![Overhead training sample showing the physical ChArUco board between the grippers](docs/images/station/overhead-sample.png) | The board is visible between the grippers. Studio reports **0.41 px RMS** for this frame. Check calibration accuracy separately on held-out poses. |

The following interface examples use demo data.

| Studio · Live workspace | Arms · Joint targets |
| --- | --- |
| [![Three camera feeds with board detection and capture controls](docs/english/images/tour/studio.png)](docs/english/images/tour/studio.png) | [![Joint sliders beside a 3D preview of both arms and the center column](docs/english/images/tour/arms.png)](docs/english/images/tour/arms.png) |
| Compare RGB and depth views. Check board visibility and detected corners before capturing a pose. [Camera setup](USER_GUIDE.md#2-connection-and-camera-previews) | Adjust a joint target and inspect the proposed pose in the digital twin before moving the arm. [Joint controls](docs/english/REFERENCE.md#joint-targets) |
| **Calibrate · Automatic** | **Calibrate · Manual** |
| [![Automatic calibration profile, motion speed and camera previews](docs/english/images/tour/calibrate.png)](docs/english/images/tour/calibrate.png) | [![Manual calibration steps and sample capture panel](docs/english/images/tour/manual.png)](docs/english/images/tour/manual.png) |
| Choose a pose profile, preview the route, and collect calibration samples. [Automatic calibration](USER_GUIDE.md#6-run-automatic-calibration) | Choose individual poses and reserve samples for validation. [Manual capture](docs/english/REFERENCE.md#manual-capture) |
| **Calibrate · Results** | **Data · Calibration samples** |
| [![Per-camera calibration errors and export controls](docs/english/images/11-results.png)](docs/english/images/11-results.png) | [![Saved calibration tasks and captured board images](docs/english/images/12-data.png)](docs/english/images/12-data.png) |
| Compare validation errors across cameras and export camera transforms. [Review results](USER_GUIDE.md#7-review-and-export-results) | Inspect captured frames and compare training and holdout samples. [Data and settings](USER_GUIDE.md#8-data-and-settings) |
| **Settings · Devices and diagnostics** | **Calibrate · Route preview** |
| [![Robot connection, camera configuration and intrinsic parameters](docs/english/images/tour/settings.png)](docs/english/images/tour/settings.png) | [![3D preview of a calibration route around the station](docs/english/images/07-preview.png)](docs/english/images/07-preview.png) |
| Check the robot connection, camera assignments, and intrinsics. [Device settings](USER_GUIDE.md#8-data-and-settings) | Inspect the planned arm poses and clearance around the center column. [Preview a route](USER_GUIDE.md#5-preview-the-route) |

## 2. VR teleoperation and recording

Use the Quest controllers to move both arms. A second browser window can monitor the three camera views. **Start session** enables teleoperation. **Start take** begins recording. Save each take before parking the arms.

**Right wrist · three frames from the same recording**

| Approach the cup | Align with the rim | Bring the fingers together |
| --- | --- | --- |
| ![Cup in front of the gripper](docs/images/station/right-17.png) | ![Gripper aligned with the cup](docs/images/station/right-24.png) | ![Fingers together above the cup](docs/images/station/right-31.png) |

[View the Teleop controls in demo mode](docs/english/images/tour/teleop.png)

In **Data → Teleop recordings**, replay or download each view and export the measured and commanded joint angles and gripper values. The CSV covers the whole session, with a take number and timestamp for each frame.

[Quest setup](USER_GUIDE.md#quest-teleoperation) · [Save and export](USER_GUIDE.md#recordings) · [Troubleshooting](docs/english/ISSUES.md#teleop)

## Get started

**Try the demo without hardware.** From a Linux checkout with Python 3.13, Node.js 24, and npm installed, run:

```bash
bash studio/setup.sh
studio/.venv/bin/python -B -m studio.launcher --demo
```

**Use the configured robot station.** With the Quest connected to the laptop, run the following from the installed Linux checkout:

```bash
studio/.venv/bin/python -B -m studio.launcher --teleop-page
```

Already logged into the configured robot PC over SSH? Run `~/yam-studio/start-page` and follow the [port forwarding instructions](INSTRUCTIONS.en.md). This forwards the web interface only. Use the laptop workflow for a USB headset attached to the laptop.

## Documentation

| I want to… | Open |
| --- | --- |
| Install Studio or run a demo | [Linux](docs/english/REFERENCE.md#quick-start--ubuntulinux) · [Windows](docs/english/REFERENCE.md#quick-start--windows) |
| Connect over Ethernet or SSH | [Station commands](INSTRUCTIONS.en.md) · [Hardware and configuration](docs/english/PROJECT_FACTS.md) |
| Follow the complete workflow | [Illustrated user guide](USER_GUIDE.md) · [Quest and recording](USER_GUIDE.md#quest-teleoperation) |
| Understand the calibration method | [Coordinate frames and validation](docs/english/CALIBRATION.md) · [Configuration files](config/) |
| Diagnose a problem | [Known issues and fixes](docs/english/ISSUES.md) · [Verification status and limits](docs/english/STATUS.md) |
