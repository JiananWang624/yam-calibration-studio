"""Studio dataset persistence and candidate generation, entirely off hardware."""
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import cv2
import numpy as np
from scipy.spatial.transform import Rotation
import yaml

from calibration import yam_calibrate as cal, yam_preview as preview
from studio.datasets import Library
from test_calibration_pipeline import render


class StudioData(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        latest = patch.object(preview, "latest", {})
        self.frames = latest.start()
        self.addCleanup(latest.stop)
        self.library = Library(self.root)
        self.library.action("new", {"name": "双腕标定"})
        self.task = self.library.state()["active"]
        self.q0 = self.library.fk.limits.mean(axis=1)
        self.C = cal.rigid(Rotation.from_rotvec([.18,-.1,.04]).as_matrix(), [-.14,-.09,.55])
        self.X = cal.rigid(Rotation.from_rotvec([.1,.04,-.03]).as_matrix(), [.01,.015,.03])
        self.B = self.library.fk(self.q0) @ self.X @ self.C

    def frame(self, i, side, q):
        serial = cal.SERIAL[side]
        pose = self.C if side == "top" else np.linalg.inv(self.library.fk(q) @ self.X) @ self.B
        image = render(cal.Camera(serial), pose)
        stamp = 10**16 + i * 400_000_000
        sync = dict(image_ns=stamp, bracket=[
            [9, stamp-1000, stamp-100, q.tolist()+[.5]],
            [9, stamp+100, stamp+1000, q.tolist()+[.5]]])
        header = dict(serial=serial, sync=sync, board=dict(rms_px=.3))
        self.frames[serial] = (header, time.monotonic(), None, image, np.zeros((480,848),np.uint16))

    def test_drop_one_not_batch(self):
        for side in ("left","right"):
            self.frame(1,side,self.q0)
        self.library.action("capture",dict(split="train"))
        a,b=self.library.state()["samples"]
        self.library.action("auto",dict(enabled=True))
        self.library.action("drop",dict(id=a["id"]))
        current=self.library.state()
        self.assertTrue(current["auto"])
        self.assertTrue(current["samples"][0]["excluded"])
        self.assertFalse(current["samples"][1]["excluded"])
        self.assertEqual(current["counts"][b["side"]]["train"],1)
        self.library.action("auto",dict(enabled=False))
        self.library.action("exclude",dict(id=a["id"],excluded=False))
        self.assertEqual(self.library.state()["counts"][a["side"]]["train"],1)

    def test_auto_exclusion_persistence(self):
        lib = self.library
        lib.action("auto", dict(enabled=True, split="train"))
        for side in ("left", "right"):
            self.frame(1, side, self.q0)
        lib.tick()
        self.assertEqual(lib.state()["samples"], [])
        self.frame(2, "left", self.q0)
        self.frame(2, "right", self.q0+.05)
        lib.tick()
        self.assertEqual(lib.state()["counts"]["left"]["train"], 1)
        self.assertEqual(lib.state()["counts"]["right"]["train"], 0)
        self.frame(3, "left", self.q0)
        self.frame(3, "right", self.q0+.05)
        lib.tick()
        self.assertEqual(len(lib.state()["samples"]), 2)
        with self.assertRaises(ValueError):
            lib.action("undo", {})
        lib.action("auto", dict(enabled=False))
        sample = lib.state()["samples"][0]
        self.assertEqual(sample["side"], "right")
        self.assertEqual(cv2.imdecode(np.frombuffer(lib.thumbnail(sample['id']), np.uint8),
                                     cv2.IMREAD_COLOR).shape, (181,320,3))
        lib.action("undo", {})
        self.assertEqual(len(list(self.root.rglob("*.npz"))), 2)
        lib = Library(self.root)
        self.assertIsNone(lib.state()["active"])
        with self.assertRaises(ValueError):
            lib.action("resume", {"id": self.task})
        lib.action("resume", dict(id=self.task, confirmed=True))
        self.assertEqual(lib.state()["counts"]["right"]["train"], 0)
        self.assertFalse(lib.state()["auto"])
        lib.action("exclude", dict(id=sample["id"], excluded=False))
        self.assertEqual(lib.state()["counts"]["right"]["train"], 1)
        self.frame(4, "right", self.q0+.05)
        lib.action("capture", {"split": "holdout"})
        self.assertEqual(lib.state()["counts"]["right"]["holdout"], 0)
        self.frames[cal.SERIAL["left"]][0]["sync"]["simulation"] = True
        with self.assertRaisesRegex(ValueError, "不能混合"):
            lib.action("capture", {"split": "holdout"})
        with self.assertRaises(ValueError):
            lib.action("solve", {})
        with self.assertRaises(ValueError):
            lib.thumbnail("../../README.md")
        next(self.root.rglob("*.npz")).write_bytes(b"broken")
        with self.assertRaises(ValueError):
            lib.action("resume", dict(id=self.task, confirmed=True))

    def test_partial_capture_failure(self):
        lib = self.library
        for side in ("left", "right"):
            self.frame(1, side, self.q0)
        original = cal.digest
        def fail_right(path):
            if "right" in path.parts:
                raise OSError("disk failed")
            return original(path)
        with patch.object(cal, "digest", fail_right), self.assertRaisesRegex(OSError, "disk failed"):
            lib.action("capture", {})
        self.assertEqual(lib.state()["counts"]["left"]["train"], 1)
        self.assertEqual(lib.dataset.count["right"]["train"], 0)
        self.frame(2, "right", self.q0)
        lib.action("capture", {})
        self.assertEqual(lib.state()["counts"]["right"]["train"], 1)

    def test_corrupt_report_does_not_block_startup(self):
        folder = self.root / self.task / "solutions"
        folder.mkdir()
        (folder / "candidate-1.json").write_text("{")
        lib = Library(self.root)
        self.assertFalse(lib.state()["datasets"][0]["solved"])
        self.assertIn("重新求解", lib.action("resume", dict(id=self.task, confirmed=True)))
        self.assertIsNone(lib.state()["result"])

    def test_restore_top_after_replacement(self):
        lib = self.library
        for index in range(3):
            self.frame(index, "top", self.q0)
            lib.action("capture", {})
        old = lib.state()["samples"][0]["id"]
        lib.action("exclude", dict(id=old, excluded=True))
        self.frame(3, "top", self.q0)
        lib.action("capture", {})
        with self.assertRaisesRegex(ValueError, "已满"):
            lib.action("exclude", dict(id=old, excluded=False))
        self.assertEqual(lib.state()["counts"]["top"]["train"], 3)

    def test_solve_and_history(self):
        rng = np.random.default_rng(404)
        lib = self.library
        for i in range(21):
            for side in cal.SERIAL:
                self.frame(i, side, self.q0+rng.uniform(-.15,.15,6))
                self.frames[cal.SERIAL[side]][0]["sync"]["simulation"] = True
            lib.action("capture", {"split":"holdout" if i<3 else "train"})
        lib.action("solve", {})
        first = json.loads(lib.export("json"))
        self.assertTrue(first["simulation"])
        self.assertEqual(set(first["intrinsics"]["cameras"]),set(cal.SERIAL.values()))
        for camera in first["intrinsics"]["cameras"].values():
            for channel in ("color","depth"):
                self.assertEqual(camera[channel]["K"][0][0],camera[channel]["fx"])
        self.assertEqual(yaml.safe_load(lib.export("yaml")), first)
        self.assertTrue(all(m["median_le_5"] for m in first["holdout"].values()))
        self.assertTrue(all(s["error"] is not None for s in lib.state()["samples"]))
        for key, rot in first["rotations"].items():
            np.testing.assert_allclose(Rotation.from_quat(rot["quaternion_xyzw"]).as_matrix(),
                                       np.asarray(first["transforms_m"][key])[:3,:3], atol=1e-8)
        lib.action("undo", {})
        self.assertTrue(lib.state()["result"]["stale"])
        with self.assertRaises(ValueError):
            lib.export("yaml")
        lib.action("solve", {})
        self.assertNotEqual(first["version"], lib.state()["result"]["version"])
        self.assertEqual(len(list(self.root.rglob("candidate-*.json"))), 2)
        self.assertEqual(len(lib.state()["samples"]), len(list(self.root.rglob("*.npz"))))
        resumed = Library(self.root)
        resumed.action("resume", dict(id=self.task, confirmed=True))
        self.assertEqual(resumed.export("json"), lib.export("json"))
        json.dumps(resumed.state(), allow_nan=False)


if __name__ == "__main__":
    unittest.main()
