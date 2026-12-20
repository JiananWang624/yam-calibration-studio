import json
from pathlib import Path
import tempfile
import unittest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from studio.recordings import recording_routes


class RecordingTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.name='20261220-232333'
        self.preview=self.root/'preview'/self.name
        self.preview.mkdir(parents=True)
        self.info=dict(codebase_version='v3.0',total_episodes=1,fps=30,total_frames=60)
        (self.preview/'preview.json').write_text(json.dumps(dict(self.info,task='test')))
        (self.preview/'top.mp4').write_bytes(b'01234567')
        app=FastAPI()
        app.include_router(recording_routes([(self.preview.parent,True),(self.root/'data',False)]),prefix='/api/teleop')
        self.client=TestClient(app)

    def rows(self):
        return self.client.get('/api/teleop/recordings/index.json').json()

    def test_range_and_validation(self):
        row,=self.rows()
        url=row['clips']['preview']['top']
        result=self.client.get(url,headers={'Range':'bytes=1-3'})
        self.assertEqual((result.status_code,result.content),(206,b'123'))
        self.assertEqual(self.client.get(url.replace('top','other')).status_code,404)
        (self.preview/'left_wrist.mp4').symlink_to(self.preview/'top.mp4')
        self.assertNotIn('left_wrist',self.rows()[0]['clips']['preview'])

    def test_dataset_replaces_export(self):
        folder=self.root/'data'/self.name
        (folder/'meta').mkdir(parents=True)
        info=folder/'meta/info.json'
        info.write_text('{')
        self.assertTrue(self.rows()[0]['preview'])
        info.write_text(json.dumps(self.info))
        for i in (0,1):
            clip=folder/f'videos/observation.images.top/chunk-000/file-{i:03}.mp4'
            clip.parent.mkdir(parents=True,exist_ok=True)
            clip.write_bytes(b'video')
        row,=self.rows()
        self.assertFalse(row['preview'])
        self.assertEqual(row['task'],'test')
        self.assertEqual(len(row['clips']),2)

    def test_joint_export(self):
        import csv
        import duckdb
        from studio.recordings import JOINTS
        url=f'/api/teleop/recordings/{self.name}/joints.csv'
        self.assertEqual(self.client.get(url).status_code,404)
        folder=self.root/'data'/self.name
        (folder/'meta').mkdir(parents=True)
        clip=folder/'videos/observation.images.top/chunk-000/file-000.mp4'
        clip.parent.mkdir(parents=True)
        clip.write_bytes(b'video')
        features={key:dict(names=JOINTS) for key in ['observation.state','action']}
        (folder/'meta/info.json').write_text(json.dumps(dict(self.info,features=features,total_frames=2)))
        for i in [1,0]:
            path=folder/f'data/chunk-00{i}/file-000.parquet'
            path.parent.mkdir(parents=True)
            duckdb.sql(f'''select 0 episode_index, {i} frame_index, {i}/30 as "timestamp",
                {i} as "index", range(14) as "observation.state", range(10,24) as action''').write_parquet(str(path))
            if i:
                self.assertEqual(self.client.get(url).status_code,409)
        resp=self.client.get(url)
        self.assertEqual(resp.status_code,200,resp.text)
        rows=list(csv.DictReader(resp.text.splitlines()))
        self.assertEqual([r['frame_index'] for r in rows],['0','1'])
        self.assertEqual(len(rows[0]),32)
        self.assertEqual(rows[0]['state_left_gripper'],'6')
        self.assertEqual(rows[1]['action_right_gripper'],'23')

    def test_station_alias_and_recorded_task(self):
        import duckdb
        from studio.recordings import catalog
        alias=self.root/'karma-v4'
        alias.symlink_to(self.root/'deployment',target_is_directory=True)
        root=alias/'work/datasets'
        folder=root/self.name
        (self.root/'deployment').mkdir()
        (folder/'meta').mkdir(parents=True)
        (folder/'meta/info.json').write_text(json.dumps(self.info))
        duckdb.sql("select 0 task_index, 'grasp cup' as task").write_parquet(str(folder/'meta/tasks.parquet'))
        clip=folder/'videos/observation.images.top/chunk-000/file-000.mp4'
        clip.parent.mkdir(parents=True)
        clip.write_bytes(b'video')
        rows,files=catalog([(root,False)])
        self.assertEqual(rows[0]['task'],'grasp cup')
        self.assertEqual(list(files.values()),[clip.resolve()])
        clip.unlink()
        clip.symlink_to(self.preview/'top.mp4')
        self.assertEqual(catalog([(root,False)])[0],[])
