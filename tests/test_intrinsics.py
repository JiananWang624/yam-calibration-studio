"""No physical cameras or writes to the real camera snapshot."""
import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from studio import intrinsics as sdk
from studio.server import Studio


class IntrinsicsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.s = Studio(True,folder.name)
        self.s.token = "owner"
        self.path = Path(folder.name)/"camera_intrinsics.json"
        self.original = sdk.FILE.read_bytes()
        self.path.write_bytes(self.original)
        self.enterContext(patch.object(sdk,"FILE",self.path))
        self.frames = {k:({"serial":k,"intrinsics":copy.deepcopy(v)},time.monotonic())
                       for k,v in sdk.CAMERAS.items()}
        self.enterContext(patch.object(sdk.view,"latest",self.frames))
        self.cam = next(iter(self.frames.values()))[0]["intrinsics"]
        self.assertEqual(sdk.inspect(self.s)["reason"],"demo")
        self.s.devices.demo = False
        self.s.devices.camera = "running"

    def sync(self, state):
        self.s.execute("syncIntrinsics",dict(confirmed=True,hash=state["hash"]),"owner")

    def test_sync_and_history(self):
        current = sdk.inspect(self.s)
        self.assertTrue(current["live"])
        self.assertFalse(current["changed"])
        self.sync(current)
        self.assertEqual(self.path.read_bytes(),self.original)
        sdk.require_match()
        self.cam["color"]["fx"] += .25
        with self.assertRaisesRegex(ValueError,"Camera parameters differ"):
            sdk.require_match()
        state = sdk.inspect(self.s)
        self.assertTrue(state["changed"])
        with self.assertRaises(ValueError):
            self.sync(current)
        self.s.library.action("new",dict(name="keep"))
        active = self.s.library.active
        with self.assertRaises(ValueError):
            self.sync(state)
        self.s.execute("closeTask",dict(confirmed=True),"owner")
        self.assertTrue(self.s.library._folder(active).exists())
        self.s.devices.teach = "running"
        with self.assertRaises(ValueError):
            self.sync(state)
        self.s.devices.teach = "off"
        self.sync(state)
        self.assertEqual(json.loads(self.path.read_bytes()),state["live"])
        self.assertTrue(self.s.stale)
        self.assertEqual(next((self.path.parent/"intrinsics_history").glob("*.json")).read_bytes(),self.original)
        with self.assertRaises(ValueError):
            self.s.execute("new",dict(name="mixed"),"owner")

    def test_invalid_or_stale(self):
        for field,value in (("fx",float("nan")),("width",640),("coeffs",[]),("model","unknown")):
            with patch.dict(self.cam["depth"],{field:value}):
                self.assertEqual(sdk.inspect(self.s)["reason"],"invalid")
        self.frames.popitem()
        self.assertEqual(sdk.inspect(self.s)["reason"],"stale")
        with self.assertRaises(ValueError):
            self.sync({"hash":""})
        self.assertEqual(self.path.read_bytes(),self.original)
