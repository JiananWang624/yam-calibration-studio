# YAM Studio

**Calibrate a dual-arm YAM robot, operate it with Meta Quest controllers, and record demonstrations for robot learning.**

YAM Studio brings two wrist cameras, an overhead camera, and both arms into one browser window. Preview a motion in 3D, check camera alignment, then record a task with video, measured joint positions, and the commands sent to the robot.

[Station setup](INSTRUCTIONS.md) · [User guide](USER_GUIDE.md) · [Technical reference](docs/english/REFERENCE.md) · [简体中文](README.zh-CN.md)

## Interface tour

### Teleop · Operate and record

Check the headset connection, monitor three camera views, and start or save a take. A second browser window can follow the session while the operator keeps control. [Quest walkthrough](USER_GUIDE.md#quest-teleoperation)

![Teleop page with session controls, left wrist, overhead and right wrist video, recording controls and session status](docs/english/images/tour/teleop.png)

The screenshots use simulated cameras and example calibration tasks. Select any image to view it at full size.

| Studio · Live workspace | Arms · Joint targets |
| --- | --- |
| [![Three camera feeds with board detection and capture controls](docs/english/images/tour/studio.png)](docs/english/images/tour/studio.png) | [![Joint sliders beside a 3D preview of both arms and the center column](docs/english/images/tour/arms.png)](docs/english/images/tour/arms.png) |
| Compare RGB and depth views. Check board visibility and detected corners before capturing a pose. [Camera setup](USER_GUIDE.md#2-connection-and-camera-previews) | Adjust a joint target and inspect the proposed pose in the digital twin before moving the arm. [Joint controls](docs/english/REFERENCE.md#joint-targets) |
| **Calibrate · Automatic** | **Calibrate · Manual** |
| [![Automatic calibration profile, motion speed and camera previews](docs/english/images/tour/calibrate.png)](docs/english/images/tour/calibrate.png) | [![Manual calibration steps and sample capture panel](docs/english/images/tour/manual.png)](docs/english/images/tour/manual.png) |
| Choose a pose profile, preview the route, and collect calibration samples. [Automatic calibration](USER_GUIDE.md#6-run-automatic-calibration) | Choose individual poses and reserve samples for validation. [Manual capture](docs/english/REFERENCE.md#manual-capture) |
| **Calibrate · Results** | **Data · Tasks and recordings** |
| [![Per-camera calibration errors and export controls](docs/english/images/11-results.png)](docs/english/images/11-results.png) | [![Saved calibration tasks and captured board images](docs/english/images/12-data.png)](docs/english/images/12-data.png) |
| Compare validation errors across cameras and export camera transforms. [Review results](USER_GUIDE.md#7-review-and-export-results) | Inspect calibration samples or replay recorded views. Complete LeRobot v3 sessions also support joint CSV download. [Recording export](USER_GUIDE.md#quest-teleoperation) |
| **Settings · Devices and diagnostics** | **Calibrate · Route preview** |
| [![Robot connection, camera configuration and intrinsic parameters](docs/english/images/tour/settings.png)](docs/english/images/tour/settings.png) | [![3D preview of a calibration route around the station](docs/english/images/07-preview.png)](docs/english/images/07-preview.png) |
| Check the robot connection, camera assignments, and intrinsics. [Device settings](USER_GUIDE.md#8-data-and-settings) | Inspect the planned arm poses and clearance around the center column. [Preview a route](USER_GUIDE.md#5-preview-the-route) |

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

Already logged into the configured robot PC over SSH? Run `~/yam-studio/start-page` and follow the [port forwarding instructions](INSTRUCTIONS.md). This forwards the web interface only. Use the laptop workflow for a USB headset attached to the laptop.

## Documentation

| I want to… | Open |
| --- | --- |
| Install Studio or run a demo | [Linux](docs/english/REFERENCE.md#quick-start--ubuntulinux) · [Windows](docs/english/REFERENCE.md#quick-start--windows) |
| Connect over Ethernet or SSH | [Station commands](INSTRUCTIONS.md) · [Hardware and configuration](docs/english/PROJECT_FACTS.md) |
| Follow the complete workflow | [Illustrated user guide](USER_GUIDE.md) · [Quest and recording](USER_GUIDE.md#quest-teleoperation) |
| Understand the calibration method | [Coordinate frames and validation](docs/english/CALIBRATION.md) · [Configuration files](config/) |
| Diagnose a problem | [Known issues and fixes](docs/english/ISSUES.md) · [Calibration status and limits](docs/english/STATUS.md) |
