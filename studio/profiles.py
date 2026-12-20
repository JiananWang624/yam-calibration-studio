"""Editable joint targets. The station reference and train/holdout protocol stay fixed."""
import hashlib
import json
import re
from uuid import uuid4

import numpy as np
from calibration import yam_calibrate as cal
from studio.motion import check_limits
from studio.pose_diversity import Views, NEUTRAL
from studio.planner import TEMPLATE, ARMS, validate

BUILTINS = {"yam_dual_v1": "Dual V1", "yam_diverse": "Dual V2 · Diverse"}
DEFAULT = TEMPLATE.stem
CUSTOM = re.compile(r"user_[0-9a-f]{32}")


def evaluate(layout, rows, *, check_path=True):
    """Rebuild derived fields from angles; never trust transforms submitted by a browser."""
    baseline = json.loads(TEMPLATE.read_bytes())
    for key in ("reference", "board_world", "top_center_m", "version"):
        if layout.get(key) != baseline[key]:
            raise ValueError("Station reference mismatch")
    if not isinstance(rows, list) or len(rows) != len(baseline["steps"]):
        raise ValueError("Keep all template steps")
    cameras = {k: Views(baseline, k) for k in ARMS}
    seen = {k: [] for k in ARMS}
    result = []
    for i, (row, old, fixed) in enumerate(zip(rows, layout["steps"], baseline["steps"]), 1):
        side, split = fixed["side"], fixed["split"]
        if not isinstance(row, dict) or row.get("side") != side or row.get("split") != split:
            raise ValueError(f"Step {i}: keep arm and split")
        target = row.get("degrees")
        try:
            check_limits(target)
        except ValueError as exc:
            raise ValueError(f"Step {i}: {exc}") from exc
        step = dict(old, degrees=target)
        if target != old["degrees"]:
            step["edited"] = True
        result.append(step)
        camera = cameras[side]
        grip = camera.fk(np.radians(target))
        step["base_T_gripper"] = grip.tolist()
        if split == "transit":
            continue
        if any(np.max(np.abs(np.subtract(target, prev))) < 2.3 for prev in seen[side]):
            raise ValueError(f"Step {i}: duplicate wrist pose (<2.3°)")
        seen[side].append(target)
        try:
            count, center = camera.projection(camera.base @ grip @ camera.mount)
        except ValueError as exc:
            raise ValueError(f"Step {i}: board behind or too close to camera") from exc
        if count < 35:
            raise ValueError(f"Step {i}: only {count}/35 required corners in view")
        step.update(predicted_corners=count, expected_center_m=center)
    if check_path:
        validate(result, {k: NEUTRAL for k in ARMS})
    return result


class Profiles:
    def __init__(self, folder):
        self.folder = folder

    def path(self, key):
        if not isinstance(key, str):
            raise ValueError("Missing profile ID")
        if key in BUILTINS:
            return TEMPLATE.parent / (key + ".json")
        if not CUSTOM.fullmatch(key):
            raise ValueError("Invalid profile ID")
        path = self.folder / (key + ".json")
        if path.is_symlink() or self.folder.is_symlink() or self.folder.is_junction():
            raise ValueError("Linked profiles are not supported")
        return path

    def catalog(self):
        items = [dict(id=k,name=v,builtin=True) for k,v in BUILTINS.items() if self.path(k).is_file()]
        for path in sorted(self.folder.glob("user_*.json")):
            try:
                data = json.loads(self.path(path.stem).read_bytes())
                items.append(dict(id=path.stem,name=data["name"],builtin=False))
            except (OSError, ValueError, KeyError, TypeError):
                items.append(dict(id=path.stem,name="Invalid: "+path.stem,builtin=False))
        return items

    def load(self, key):
        raw = self.path(key).read_bytes()
        data = json.loads(raw)
        if key != DEFAULT:
            # Saving checks the reference route. Execution always checks the actual start.
            evaluate(data, data["steps"], check_path=False)
        return data, hashlib.sha256(raw).hexdigest()

    def save(self, payload, current, layout, digest):
        if payload.get("profile") != current or payload.get("template") != digest:
            raise ValueError("Template changed; reload before editing")
        name = payload.get("name")
        if not isinstance(name,str) or not 1 <= len(name.strip()) <= 48 or not name.isprintable():
            raise ValueError("Enter a printable profile name (1–48 characters)")
        name = name.strip()
        key = current if payload.get("overwrite") is True else "user_" + uuid4().hex
        if key in BUILTINS:
            raise ValueError("Built-in profiles are read only")
        if any(p["id"] != key and name.casefold() == p["name"].casefold() for p in self.catalog()):
            raise ValueError("Profile name already exists")
        steps = evaluate(layout, payload.get("steps"))
        data = dict(layout, name=name, steps=steps, parent_profile=current, parent_sha256=digest)
        raw = json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False).encode()
        path = self.path(key)
        path.parent.mkdir(exist_ok=True,parents=True)
        tmp = path.with_suffix("."+uuid4().hex+".tmp")
        try:
            tmp.write_bytes(raw)
            if cal.digest(self.path(current)) != digest:
                raise ValueError("Template changed; reload before editing")
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
        return key, data, hashlib.sha256(raw).hexdigest()
