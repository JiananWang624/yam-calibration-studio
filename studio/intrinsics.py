"""Read SDK profiles from the current RGB-D stream; never start a second pipeline."""
import hashlib
import json
import math
import time
from uuid import uuid4

import numpy as np
from calibration import yam_preview as view
from calibration.yam_charuco import CAMERAS

FILE = view.ROOT / "config/camera_intrinsics.json"


def validate(cam, expected):
    if (cam["model"] != expected["model"] or not isinstance(cam["firmware"],str)
            or not cam["firmware"] or not 0 < cam["depth_scale_m"] < 1):
        raise ValueError("Unexpected camera or scale")
    for key in ("color","depth"):
        stream = cam[key]
        if any(stream[k] != expected[key][k] for k in ("width","height","fps","format","model")):
            raise ValueError("Incompatible stream")
        if not (0 < stream["fx"] < 10000 and 0 < stream["fy"] < 10000
                and 0 <= stream["ppx"] < stream["width"] and 0 <= stream["ppy"] < stream["height"]
                and len(stream["coeffs"]) == 5 and all(map(math.isfinite,stream["coeffs"]))):
            raise ValueError("Invalid intrinsics")
    ext = cam["depth_to_color"]
    r = np.asarray(ext["rotation_column_major"],float).reshape(3,3)
    t = np.asarray(ext["translation_m"],float)
    if (not np.allclose(r.T @ r,np.eye(3),atol=1e-5) or np.linalg.det(r)<0
            or t.shape != (3,) or not np.linalg.norm(t)<1):
        raise ValueError("Invalid RGB-D transform")


def require_match():
    # Compare only the camera fields, never provenance or the current frame number.
    frames = view.latest.copy()
    if any(key not in frames or frames[key][0].get("intrinsics") != cam
           for key, cam in CAMERAS.items()):
        raise ValueError("Camera parameters differ. Check Settings > Camera intrinsics.")


def inspect(studio):
    raw = FILE.read_bytes()
    local = json.loads(raw)
    state = dict(local=local,live=None,changed=False,hash="",reason="")
    def unavailable(reason):
        return dict(state,reason=reason)
    if studio.stale or local["cameras"] != CAMERAS:
        return unavailable("restart")
    if studio.devices.demo:
        return unavailable("demo")
    if studio.devices.camera != "running":
        return unavailable("preview")
    frames = view.latest.copy()
    cameras = {}
    for serial, expected in CAMERAS.items():
        item = frames.get(serial)
        if not item or time.monotonic()-item[1] > 2:
            return unavailable("stale")
        try:
            cam = item[0]["intrinsics"]
            if item[0]["serial"] != serial:
                return unavailable("invalid")
            validate(cam,expected)
            cameras[serial] = cam
        except (KeyError,TypeError,ValueError,OverflowError):
            return unavailable("invalid")
    live = dict(source="RealSense SDK / active streams",cameras=cameras)
    payload = json.dumps(live,sort_keys=True,allow_nan=False).encode()
    return dict(state,live=live,changed=cameras != local["cameras"],
                hash=hashlib.sha256(raw + payload).hexdigest())


def sync(studio, data):
    if (studio.devices.teach != "off" or studio.devices.arm_proc or studio.library.active
            or studio.library.auto or data.get("confirmed") is not True):
        raise ValueError("Stop teaching and close the current task before syncing intrinsics")
    raw = FILE.read_bytes()
    state = inspect(studio)
    if not state["live"] or state["hash"] != data.get("hash"):
        raise ValueError("Camera profiles changed or unavailable; read again")
    if not state["changed"]:
        return "Camera intrinsics match"
    archive = FILE.parent / "intrinsics_history"
    archive.mkdir(exist_ok=True)
    backup = archive / (hashlib.sha256(raw).hexdigest()+".json")
    if not backup.exists():
        backup.write_bytes(raw)
    if backup.read_bytes() != raw:
        raise ValueError("Could not verify previous camera profile backup")
    tmp = FILE.with_suffix("."+uuid4().hex+".tmp")
    try:
        tmp.write_text(json.dumps(state["live"],allow_nan=False,indent=2),encoding="utf8")
        if FILE.read_bytes() != raw:
            raise ValueError("Camera profiles changed or unavailable; read again")
        tmp.replace(FILE)
        studio.stale = True
    finally:
        tmp.unlink(missing_ok=True)
    return "Intrinsics saved. Exit Studio from the tray and reopen."
