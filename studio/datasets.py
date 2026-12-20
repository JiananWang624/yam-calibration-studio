"""Persistent candidate datasets. Original observations remain immutable."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid

import cv2
import numpy as np
from scipy.spatial.transform import Rotation

from calibration import yam_calibrate as cal, yam_preview as preview


SPLITS = ("train", "holdout")
TARGET = {"train": 20, "holdout": 5}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _config():
    return {p.name: cal.digest(p) for p in (
        cal.MODEL, cal.ROOT / "config/charuco_board.json", cal.ROOT / "config/camera_intrinsics.json")}


def _intrinsics():
    config = json.loads((cal.ROOT/"config/camera_intrinsics.json").read_text(encoding="utf-8"))
    for camera in config["cameras"].values():
        for stream in ("color","depth"):
            p = camera[stream]
            p["K"] = [[p["fx"],0,p["ppx"]],[0,p["fy"],p["ppy"]],[0,0,1]]
    return config


def _provenance():
    files = ("scripts/remote/yam_teach.py", "scripts/remote/yam_stream.py",
             "calibration/yam_preview.py", "calibration/yam_calibrate.py",
             "calibration/yam_fk.py", "calibration/yam_charuco.py", "studio/datasets.py",
             "studio/auto_calibration.py", "studio/planner.py","studio/workspace.py",
             "studio/motion.py", "config/station.json", "config/templates/yam_dual_v1.json")
    return dict(created=_now(), serials=cal.SERIAL, board=preview.CFG,
                config_sha256=_config(), code_sha256={name:cal.digest(cal.ROOT/name) for name in files},
                opencv=cv2.__version__, numpy=np.__version__, sync_verified=False)


def _counts(samples):
    counts = {s: dict(train=0, holdout=0) for s in cal.SERIAL}
    for row in samples:
        if not row["excluded"]:
            counts[row["side"]][row["split"]] += 1
    return counts


def _relative(row):
    return Path(row["side"], row["split"], row["stamp"] + ".npz")


def _advice(rows, fk):
    messages = []
    for side in ("left", "right"):
        poses = [fk(r["q"]) for r in rows if not r["excluded"] and
                 r["side"] == side and r["split"] == "train"]
        if len(poses) < 3:
            continue
        rot = Rotation.from_matrix(np.stack(poses)[:, :3, :3])
        span = np.linalg.svd((rot[0].inv()*rot).as_rotvec(), compute_uv=False)
        if span[1] < .15:
            messages.append(preview.labels[side] + "需要增加绕另一轴的旋转")
    return "，".join(messages) or "保持板固定，改变腕部位置和俯仰、倾斜方向，静止后采样。"


def _enrich(report, folder, samples, fk):
    """Reconstruct the board reference from training only, matching cal.fit."""
    rotations, errors, boards = {}, {}, {}
    for key, values in report["transforms_m"].items():
        matrix = np.array(values)
        r = Rotation.from_matrix(matrix[:3, :3])
        rotations[key] = dict(translation_m=matrix[:3, 3].tolist(),
                              quaternion_xyzw=r.as_quat().tolist(),
                              euler_xyz_rad=r.as_euler("xyz").tolist())
    for side, serial in cal.SERIAL.items():
        camera = cal.Camera(serial)
        key = "left_base_T_top_color" if side == "top" else side + "_gripper_T_color"
        x = np.asarray(report["transforms_m"][key])
        observations = []
        for row in samples:
            if row["side"] == side:
                obs = cal.load(folder / _relative(row), fk, side, camera)
                observations.append((row, obs, obs.get("G", np.eye(4)) @ x))
        if side == "top":
            board = boards["left"]
        else:
            board = boards[side] = cal.mean([p @ o["C"] for row, o, p in observations
                                             if row["split"] == "train"])
        for row, obs, pose in observations:
            transform = np.linalg.inv(pose) @ board
            pts = cal.BOARD.getChessboardCorners()[obs["ids"]] @ transform[:3, :3].T + transform[:3, 3]
            if np.min(pts[:, 2]) <= 0:
                raise ValueError("角点投影落在相机后方，请检查样本 " + row["id"])
            residuals = np.linalg.norm(camera.project(pts) - obs["pixels"], axis=1)
            errors[row["id"]] = float(np.median(residuals))
    report.update(board_world=boards["left"].tolist(), rotations=rotations, sample_median_px=errors,
                  frames="A_T_B maps B to A; left base world; metres, radians",
                  status="candidate_only_sync_and_depth_validation_pending")


class Library:
    """Single writer, atomic snapshots for websocket readers; no device ownership."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._mutex = threading.RLock()
        self.fk = cal.FK()
        self.active = self.dataset = self.result = None
        self._simulation = None
        self.split = "train"
        self.auto = False
        self._ready = {}
        self._rows = []
        self._index = {}
        self._advice = "新建任务或确认安装未变后继续既有任务。"
        self._message = ""
        with self._db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS trash (id TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS tasks (
              id TEXT PRIMARY KEY, name TEXT, created TEXT, config TEXT);
            CREATE TABLE IF NOT EXISTS samples (
              task TEXT, id TEXT PRIMARY KEY, batch TEXT, side TEXT, split TEXT,
              stamp TEXT, rms REAL, q TEXT, sha TEXT, excluded INTEGER DEFAULT 0,
              UNIQUE(task,side,stamp));
            CREATE INDEX IF NOT EXISTS task_idx ON samples(task);
            """)
            trashed = {r[0] for r in db.execute("SELECT id FROM trash")}
            for row in db.execute("SELECT * FROM tasks ORDER BY rowid"):
                samples = self._read(db, row["id"])
                report, _ = self._latest(row["id"])
                solved = False
                if report:
                    solved = set(report["sample_median_px"]) == {s["id"] for s in samples if not s["excluded"]}
                self._index[row["id"]] = dict(id=row["id"], name=row["name"], created=row["created"],
                                              counts=_counts(samples), trashed=row["id"] in trashed, solved=solved)
        self._publish()

    @contextmanager
    def _db(self):
        with closing(sqlite3.connect(self.root / "studio.sqlite3")) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    def _folder(self, task):
        path = (self.root / task).resolve()
        if path.parent != self.root or path.name != task:
            raise ValueError("无效的数据集路径")
        return path

    @staticmethod
    def _read(db, task):
        records = db.execute("SELECT * FROM samples WHERE task=? ORDER BY rowid", (task,))
        return [dict(dict(row), q=json.loads(row["q"]), excluded=bool(row["excluded"])) for row in records]

    def _latest(self, task):
        folder = self._folder(task)
        latest = max((folder / "solutions").glob("candidate-*.json"), default=None)
        if latest is None:
            return None, ""
        try:
            report = json.loads(latest.read_text("utf-8"))
            if (report["task"] != task or report["manifest_sha256"] != cal.digest(folder/"manifest.json")
                    or not isinstance(report["sample_median_px"], dict)
                    or set(report["samples"]) != set(report["sample_median_px"])
                    or set(report["holdout"]) != set(cal.SERIAL)
                    or not isinstance(report["transforms_m"], dict)):
                raise ValueError("candidate mismatch")
            json.dumps(report, allow_nan=False)
            return report, ""
        except (OSError, ValueError, KeyError, TypeError):
            return None, "，最近结果损坏或与任务不符，请检查清单并重新求解"

    def _publish(self):
        counts = _counts(self._rows)
        samples = []
        result = None
        if self.result:
            active = sorted(r["id"] for r in self._rows if not r["excluded"])
            result = dict(self.result, stale=active != sorted(self.result["sample_median_px"]))
        for row in reversed(self._rows):
            error = result["sample_median_px"].get(row["id"]) if result and not result["stale"] else None
            sample = dict(row, error=error)
            if error is not None and row["side"] != "top":
                sample["baseGrip"] = self.fk(row["q"]).tolist()
            samples.append(sample)
        if self.active:
            self._index[self.active] = dict(self._index[self.active], counts=counts,
                                            solved=bool(result and not result["stale"]))
        self._snapshot = dict(datasets=list(reversed(self._index.values())), active=self.active,
                              counts=counts, auto=self.auto, split=self.split, message=self._message,
                              advice=self._advice, samples=samples, result=result)

    def state(self):
        return self._snapshot

    def _rebuild(self):
        ds = preview.Dataset(self._folder(self.active))
        ds.count = _counts(self._rows)
        for row in self._rows:
            ds.stamps.add((cal.SERIAL[row["side"]], int(row["stamp"])))
            if not row["excluded"] and row["q"]:
                ds.poses[row["side"]].append(np.array(row["q"]))
        self.dataset = ds
        self._advice = _advice(self._rows, self.fk)
        self._ready.clear()

    def _open(self, task, name=None):
        if name is not None:
            if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
                raise ValueError("任务名称需要 1 到 80 个字符")
            task = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:8]
            self._folder(task).mkdir()
            (self._folder(task)/"manifest.json").write_text(
                json.dumps(_provenance(), indent=2, ensure_ascii=False), encoding="utf-8")
            created = _now()
            with self._db() as db:
                db.execute("INSERT INTO tasks VALUES (?,?,?,?)",
                           (task, name.strip(), created, json.dumps(_config())))
            self._index[task] = dict(id=task, name=name.strip(), created=created)
        if not isinstance(task, str) or task not in self._index or self._index[task].get("trashed"):
            raise ValueError("找不到该数据集")
        folder = self._folder(task)
        if not folder.is_dir():
            raise ValueError("数据集目录缺失")
        with self._db() as db:
            config = db.execute("SELECT config FROM tasks WHERE id=?", (task,)).fetchone()[0]
            if json.loads(config) != _config():
                raise ValueError("标定板、内参或模型已变化，请新建任务")
            rows = self._read(db, task)
        for row in rows:
            path = folder / _relative(row)
            if not path.is_file() or cal.digest(path) != row["sha"]:
                raise ValueError("原始文件缺失或变化，请核对 " + str(_relative(row)))
        result, warning = self._latest(task)
        if result and "intrinsics" not in result and result.get("inputs_sha256",{}).get("camera_intrinsics.json")==_config()["camera_intrinsics.json"]:
            result["intrinsics"]=_intrinsics()
        if result and "board_world" not in result:
            top = []
            for row in rows:
                if row["id"] in result["samples"] and row["side"]=="top" and row["split"]=="train":
                    with np.load(folder/_relative(row),allow_pickle=False) as a:
                        b = json.loads(str(a["metadata"]))["board"]
                        if "rvec_rad" in b and "tvec_m" in b:
                            top.append(cal.rigid(Rotation.from_rotvec(b["rvec_rad"]).as_matrix(),b["tvec_m"]))
            if top:
                result["board_world"] = (np.array(result["transforms_m"]["left_base_T_top_color"])@cal.mean(top)).tolist()
        simulation = None
        if rows:
            with np.load(folder / _relative(rows[0]), allow_pickle=False) as a:
                simulation = bool(json.loads(str(a["metadata"]))["sync"].get("simulation"))
        self._simulation = simulation
        self.active, self._rows, self.result = task, rows, result
        self.auto, self.split = False, "train"
        self._rebuild()
        return "已打开 " + self._index[task]["name"] + warning

    def _mutate(self, name, data):
        active = [r for r in self._rows if not r["excluded"]]
        if name == "undo":
            if not active:
                raise ValueError("没有可撤销的采样组")
            ids = [r["id"] for r in active if r["batch"] == active[-1]["batch"]]
            excluded = True
        else:
            row = next((r for r in self._rows if r["id"] == data.get("id")), None)
            excluded = data.get("excluded")
            if row is None or not isinstance(excluded, bool):
                raise ValueError("样本或排除标记无效")
            if (row["excluded"] and not excluded and row["side"] == "top"
                    and self.dataset.count["top"][row["split"]] >= 3):
                raise ValueError("顶部本组已满，请先排除要替换的观测")
            if row["excluded"] and not excluded and row["q"]:
                if any(np.max(np.abs(np.asarray(row["q"])-q)) < .035 for q in self.dataset.poses[row["side"]]):
                    raise ValueError("与现有姿态重复，不能恢复到训练组或验证组")
            ids = [row["id"]]
        with self._db() as db:
            db.executemany("UPDATE samples SET excluded=? WHERE id=? AND task=?",
                           [(int(excluded), sid, self.active) for sid in ids])
            rows = self._read(db, self.active)
        self._rows = rows
        self._rebuild()
        return ("已排除 " if excluded else "已恢复 ") + str(len(ids)) + " 个样本，原始文件保留"

    def _capture(self, automatic):
        try:
            return self._capture_batch(automatic)
        except Exception:
            # Dataset.add writes NPZ and advances in-memory counters before
            # SQLite commits. Keep original files, but count only committed rows.
            self.auto = False
            self._rebuild()
            self._message = "采集未全部完成，已按入库样本更新计数，请检查存储并用新帧补采"
            self._publish()
            raise

    def _capture_batch(self, automatic, selected=None):
        batch = uuid.uuid4().hex
        summary = []
        items = preview.latest.copy() if selected is None else selected
        split = self.split
        for side, serial in cal.SERIAL.items():
            if selected is not None and serial not in selected:
                continue
            cap = 3 if side == "top" else TARGET[split]
            if automatic and self.dataset.count[side][split] >= cap:
                continue
            item = items.get(serial)
            message = "等待新帧"
            if item is not None and time.monotonic() - item[1] < 1:
                x = item[0]
                sync = x["sync"]
                simulation = bool(sync.get("simulation"))
                if self._simulation is not None and self._simulation != simulation:
                    raise ValueError("不能混合演示与真机样本，请新建任务")
                previous_count = self.dataset.count[side][split]
                try:
                    if automatic and side != "top" and "issue" not in sync:
                        # Require separate frames at the same pose, in addition to the driver's static window.
                        q = np.mean([r[3][:6] for r in sync["bracket"]], axis=0)
                        previous = self._ready.get(side)
                        if (previous is None or sync["image_ns"] < previous[0] or
                                np.max(np.abs(q-previous[1])) > .002):
                            self._ready[side] = (sync["image_ns"], q)
                        if sync["image_ns"]-self._ready[side][0] < 300_000_000:
                            summary.append(preview.labels[side] + " 等待稳定")
                            continue
                    elif automatic:
                        self._ready.pop(side, None)
                    message = self.dataset.add(side, split, item)
                except (ValueError, KeyError, TypeError, cv2.error) as exc:
                    message = str(exc)
                if self.dataset.count[side][split] > previous_count:
                    stamp = str(sync["image_ns"])
                    path = self.dataset.folder / side / split / (stamp + ".npz")
                    q = [] if side == "top" else self.dataset.poses[side][-1].tolist()
                    row = dict(task=self.active, id=uuid.uuid4().hex, batch=batch, side=side, split=split,
                               stamp=stamp, rms=float(x["board"]["rms_px"]), q=q,
                               sha=cal.digest(path), excluded=False)
                    with self._db() as db:
                        db.execute("INSERT INTO samples VALUES (:task,:id,:batch,:side,:split,:stamp,:rms,:q,:sha,:excluded)",
                                   dict(row, q=json.dumps(q)))
                    self._rows.append(row)
                    self._simulation = simulation
                    self._ready.pop(side, None)
            else:
                self._ready.pop(side, None)
            summary.append(preview.labels[side] + " " + message)
        if self._rows and self._rows[-1]["batch"] == batch:
            self._advice = _advice(self._rows, self.fk)
        if automatic and all(self.dataset.count[s][split] >= (3 if s == "top" else TARGET[split]) for s in cal.SERIAL):
            self.auto = False
            summary.append("本组目标已完成，自动采集已暂停")
        return " · ".join(summary)

    def _solve(self):
        if _config()!=json.loads((self.dataset.folder/"manifest.json").read_text(encoding="utf8"))["config_sha256"]:
            raise ValueError("Historical camera configuration mismatch")
        rows = [r for r in self._rows if not r["excluded"]]
        for side, counts in self.dataset.count.items():
            n = 3 if side == "top" else 15
            if counts["train"] < n or counts["holdout"] < 3:
                raise ValueError(f"{preview.labels[side]}至少需要 {n} 个训练和 3 个验证观测")
        folder = self.dataset.folder
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            view = Path(tmp)
            for row in rows:
                path = _relative(row)
                source = folder / path
                if cal.digest(source) != row["sha"]:
                    raise ValueError("原始样本摘要变化，请检查 " + str(path))
                (view/path).parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.link(source, view/path)
                except OSError:
                    shutil.copyfile(source, view/path)
            # Solver cameras own their detectors. Don't stall the preview reader.
            report = cal.solve(view)
            _enrich(report, view, rows, self.fk)
        version = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        report.update(intrinsics=_intrinsics(), version=version, task=self.active, created=_now(),
                      simulation=self._simulation, studio_sha256=cal.digest(Path(__file__)),
                      manifest_sha256=cal.digest(folder/"manifest.json"),
                      samples={r["id"]: _relative(r).as_posix() for r in rows})
        solution = folder / "solutions"
        solution.mkdir(exist_ok=True)
        path = solution / ("candidate-" + version + ".json")
        data = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
        temp = path.with_suffix(".tmp")
        with temp.open("x", encoding="utf-8") as f:
            f.write(data)
        temp.replace(path)
        self.result = report
        return "已保存候选外参，时间同步与深度精度仍需实机核验"

    def _trash(self, name, data):
        task = data.get("id")
        if not isinstance(task,str) or task not in self._index or data.get("confirmed") is not True:
            raise ValueError("Confirm the selected task")
        item = self._index[task]
        if bool(item.get("trashed")) != (name != "trash"):
            raise ValueError("Task status changed")
        folder = self._folder(task)
        if name == "purge":
            if data.get("name") != item["name"] or not (folder/"manifest.json").is_file():
                raise ValueError("Check task name and manifest")
            # Detach before committing. Never recursively delete the supplied path.
            detached = self.root / (".purge-"+uuid.uuid4().hex)
            folder.rename(detached)
            try:
                with self._db() as db:
                    db.execute("DELETE FROM samples WHERE task=?", (task,))
                    db.execute("DELETE FROM tasks WHERE id=?", (task,))
                    db.execute("DELETE FROM trash WHERE id=?", (task,))
            except Exception:
                detached.rename(folder)
                raise
            del self._index[task]
            try:
                shutil.rmtree(detached)
            except OSError:
                return "Cleanup incomplete: "+str(detached)
            return "Task permanently deleted"
        with self._db() as db:
            db.execute("INSERT INTO trash VALUES (?)" if name=="trash" else
                       "DELETE FROM trash WHERE id=?", (task,))
        item["trashed"] = name=="trash"
        if self.active == task:
            self._close_task()
        return "Moved to trash" if name=="trash" else "Task restored"

    def _close_task(self):
        self.active = self.dataset = self.result = self._simulation = None
        self._rows = []
        self._ready.clear()
        self._advice = ""

    def action(self, name, data):
        with self._mutex:
            if self.auto and name not in ("auto","drop"):
                raise ValueError("请先暂停自动采集")
            if name in ("trash","restore","purge"):
                message = self._trash(name,data)
            elif name == "closeTask":
                if data.get("confirmed") is not True:
                    raise ValueError("Confirm closing the current task")
                self._close_task()
                message = "Task closed"
            elif name == "new":
                message = self._open(None, data.get("name", ""))
            elif name == "resume":
                if data.get("confirmed") is not True:
                    raise ValueError("续采前请确认标定板、设备和安装位置均未改变")
                message = self._open(data.get("id"))
            elif not self.active:
                raise ValueError("请先新建或打开任务")
            elif name == "auto" or name == "capture":
                split = data.get("split", self.split)
                if split not in SPLITS:
                    raise ValueError("请选择训练组或验证组")
                self.split = split
                if name == "auto":
                    if not isinstance(data.get("enabled"), bool):
                        raise ValueError("自动采集状态无效")
                    self.auto = data["enabled"]
                    self._ready.clear()
                    message = "自动采集已启动" if self.auto else "自动采集已暂停"
                else:
                    message = self._capture(False)
            elif name == "drop":
                message = self._mutate("exclude",dict(id=data.get("id"),excluded=True))
            elif name in ("exclude", "undo"):
                message = self._mutate(name, data)
            elif name == "solve":
                message = self._solve()
            else:
                raise ValueError("未知数据操作")
            self._message = message
            self._publish()
            return message

    def save_selected(self,side,split,item):
        with self._mutex:
            self.split = split
            previous = len(self._rows)
            try:
                self._message = self._capture_batch(False,{cal.SERIAL[side]:item})
            except Exception:
                self._rebuild()
                raise
            finally:
                self._publish()
            return len(self._rows)>previous

    def tick(self):
        if not self.auto:
            return
        with self._mutex:
            if self.auto:
                try:
                    self._message = self._capture(True)
                except Exception as exc:
                    self.auto = False
                    self._message = "自动采集因异常暂停 " + str(exc)
                self._publish()

    def thumbnail(self, id):
        with self._mutex:
            row = next((r for r in self._rows if r["id"] == id), None)
            if row is None:
                raise ValueError("找不到该样本")
            path = self.dataset.folder / _relative(row)
        with np.load(path, allow_pickle=False) as a:
            img = cv2.resize(a["bgr"], (320, 181), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", img)
        if not ok:
            raise ValueError("无法生成预览")
        return buf.tobytes()

    def export(self, fmt):
        report = self.state()["result"]
        if not report or report["stale"]:
            raise ValueError("请先对当前有效样本求解")
        if "intrinsics" not in report:
            filename = "camera_intrinsics.json"
            if report["inputs_sha256"].get(filename) != _config()[filename]:
                raise ValueError("Historical camera configuration mismatch")
            report = dict(report, intrinsics=_intrinsics())
        if fmt == "json":
            return json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False).encode()
        if fmt == "yaml":
            import yaml
            return yaml.safe_dump(report, allow_unicode=True, sort_keys=False).encode()
        raise ValueError("导出格式仅支持 json 和 yaml")
