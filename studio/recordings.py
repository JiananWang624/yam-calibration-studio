"""Read-only index of local YAM video exports and LeRobot session directories."""
import json
from tempfile import TemporaryDirectory
from starlette.background import BackgroundTask
from pathlib import Path
import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

SESSION = re.compile(r'[0-9]{8}-[0-9]{6}')
VIEWS = ('left_wrist', 'top', 'right_wrist')


def metadata(path):
    try:
        if path.is_symlink() or path.stat().st_size > 2_000_000:
            return {}
        data = json.loads(path.read_text(encoding='utf8'))
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def task_label(folder):
    import duckdb

    path = folder/'meta/tasks.parquet'
    if not path.is_file() or path.resolve() != path.absolute():
        return None
    try:
        with duckdb.connect(config={'threads': 1}) as db:
            rows = db.execute('SELECT task FROM read_parquet(?) ORDER BY task_index LIMIT 2',
                              [str(path)]).fetchall()
        return rows[0][0] if len(rows) == 1 and isinstance(rows[0][0], str) else None
    except duckdb.Error:
        return None


def catalog(roots):
    """Prefer real dataset files over a preview with the same session ID."""
    rows, files = {}, {}
    for root, preview in roots:
        if not root.is_dir() or root.is_symlink():
            continue
        # The deployed ~/karma-v4 is an alias. Keep rejecting links inside the dataset.
        for folder in root.resolve().iterdir():
            name = folder.name
            if not SESSION.fullmatch(name) or folder.is_symlink() or not folder.is_dir():
                continue
            info = metadata(folder/'preview.json' if preview else folder/'meta/info.json')
            if info.get('codebase_version') != 'v3.0' or not info.get('total_episodes'):
                continue
            clips = {}
            for view in VIEWS:
                paths = [folder/(view+'.mp4')] if preview else sorted(
                    (folder/'videos'/('observation.images.'+view)).glob('chunk-*/file-*.mp4'))
                for path in paths:
                    if not path.is_file() or path.resolve() != path.absolute():
                        continue
                    key = 'preview' if preview else path.parent.name+'-'+path.stem
                    if not preview and not re.fullmatch(r'chunk-[0-9]+-file-[0-9]+',key):
                        continue
                    files[name, key, view] = path
                    clips.setdefault(key, {})[view] = f'/api/teleop/recordings/{name}/{key}/{view}.mp4'
            if not clips:
                continue
            task = info.get('task') or rows.get(name,{}).get('task')
            if not preview and not task:
                task = task_label(folder)
            rows[name] = dict(id=name, task=task,
                              frames=info.get('total_frames'), fps=info.get('fps'),
                              episodes=info['total_episodes'], preview=preview,
                              path=str(folder), clips=dict(sorted(clips.items())))
    return [rows[n] for n in sorted(rows, reverse=True)], files


JOINTS = [f'{side}_{axis}' for side in ('left', 'right')
          for axis in [*(f'joint_{i}' for i in range(1, 7)), 'gripper']]


def export_joints(folder, frames, output):
    import duckdb

    info = metadata(folder/'meta/info.json')
    features = info.get('features', {})
    columns = ['episode_index', 'frame_index', '"timestamp"', '"index"']
    for field, prefix in [('observation.state', 'state'), ('action', 'action')]:
        names = features.get(field, {}).get('names', [])
        if not isinstance(names, list) or len(names) != len(JOINTS) or not all(n in names for n in JOINTS):
            raise HTTPException(409, 'schema')
        columns.extend(f'"{field}"[{names.index(n)+1}] AS {prefix}_{n}' for n in JOINTS)
    paths = [str(p) for p in sorted((folder/'data').glob('chunk-*/file-*.parquet'))
             if p.is_file() and p.resolve() == p.absolute()
             and re.fullmatch(r'chunk-\d+/file-\d+\.parquet', p.relative_to(folder/'data').as_posix())]
    if not paths or not frames:
        raise HTTPException(409, 'incomplete')
    try:
        with duckdb.connect(config={'threads': 2}) as db:
            db.read_parquet(paths).create_view('samples')
            count, unique, valid = db.execute("""
                SELECT count(*), count(distinct "index"),
                       count(*) FILTER (WHERE len("observation.state")=14 AND len(action)=14)
                FROM samples
            """).fetchall()[0]
            if count != frames or unique != frames or valid != frames:
                raise HTTPException(409, 'incomplete')
            db.sql('SELECT '+', '.join(columns)+' FROM samples ORDER BY "index"').write_csv(
                str(output), header=True)
    except duckdb.Error as exc:
        raise HTTPException(409, 'incomplete') from exc


def recording_routes(roots):
    router = APIRouter(prefix='/recordings')

    @router.get('/index.json')
    def index():
        return catalog(roots)[0]

    @router.get('/{session}/joints.csv')
    def joints(session: str):
        row = next((r for r in catalog(roots)[0] if r['id'] == session), None)
        if not row or row['preview']:
            raise HTTPException(404)
        tmp = TemporaryDirectory()
        path = Path(tmp.name)/'joints.csv'
        try:
            export_joints(Path(row['path']), row['frames'], path)
            return FileResponse(path, media_type='text/csv', filename=session+'-joints.csv',
                                background=BackgroundTask(tmp.cleanup))
        except Exception:
            tmp.cleanup()
            raise

    @router.get('/{session}/{part}/{view}.mp4')
    def video(session: str, part: str, view: str):
        path = catalog(roots)[1].get((session,part,view))
        if not path:
            raise HTTPException(404)
        return FileResponse(path, media_type='video/mp4')

    return router
