"""Offline profile workflow, including integrity and write boundaries."""
import copy
import hashlib
import json
import tempfile
import unittest
from fastapi.testclient import TestClient
from studio.server import Studio, create_app
from studio.profiles import DEFAULT
from studio.planner import TEMPLATE


class ProfileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.s = Studio(True,folder.name)
        self.s.token = "owner"
        self.seq = self.s.sequence

    def action(self, op, **data):
        return self.s.execute(op, data, "owner")

    def test_select_edit_and_reload(self):
        original = TEMPLATE.read_bytes()
        self.action("profile",profile="yam_diverse")
        plan = self.seq.plan
        for old,new in zip(json.loads(original)["steps"], plan, strict=True):
            if old["split"] != "train":
                self.assertEqual(old["degrees"],new["degrees"])
        rows = [{k:r[k] for k in ("side","split","degrees")} for r in copy.deepcopy(plan)]
        rows[0]["degrees"][5] += .01
        self.action("saveProfile",profile=self.seq.profile,template=self.seq.digest,
                    name="测试 A",steps=rows,overwrite=False)
        key, sha = self.seq.profile, self.seq.digest
        self.assertNotEqual(plan[0]["base_T_gripper"],self.seq.plan[0]["base_T_gripper"])
        self.assertEqual(TEMPLATE.read_bytes(),original)
        self.action("profile",profile=DEFAULT)
        self.action("profile",profile=key)
        self.assertEqual(self.seq.digest,sha)
        self.assertEqual(self.seq.plan[0]["degrees"],rows[0]["degrees"])
        with TestClient(create_app(self.s,8767,False),base_url="http://127.0.0.1:8767") as c:
            c.get("/open",params={"key":self.s.key})
            self.assertIn(key,[p["id"] for p in c.get("/profiles").json()["profiles"]])
            raw=c.get("/template",params={"profile":key}).content
            self.assertEqual(hashlib.sha256(raw).hexdigest(),sha)
            self.assertEqual(c.get("/template",params={"profile":"../foo"}).status_code,404)

    def test_rejections(self):
        args=dict(profile=DEFAULT,template=self.seq.digest,name="copy",steps=copy.deepcopy(self.seq.plan))
        with self.assertRaisesRegex(ValueError,"read only"):
            self.action("saveProfile",overwrite=True,**args)
        args["steps"][0]["degrees"][1]=0
        with self.assertRaisesRegex(ValueError,"J2"):
            self.action("saveProfile",**args)
        args["steps"][0]["degrees"]=args["steps"][1]["degrees"]
        with self.assertRaisesRegex(ValueError,"duplicate"):
            self.action("saveProfile",**args)
        self.seq.phase="paused"
        for op in ("profile","saveProfile"):
            with self.assertRaisesRegex(ValueError,"paused"):
                self.action(op,**args)
        self.assertEqual(self.seq.profile,DEFAULT)
        self.assertFalse(self.s.profiles.folder.exists())
