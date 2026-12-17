"""Temporary app copy; mock provider transport, real FastAPI ASGI requests, no actual user data."""
import json,sys,tempfile,unittest,shutil
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent.parent
# Import a temporary source-only copy so app initialization never uses existing storage.
def setUpModule():
 global temp,appmod,client,prepare_payload
 temp=tempfile.TemporaryDirectory();root=Path(temp.name)
 for p in ROOT.glob('*.py'):shutil.copy2(p,root/p.name)
 shutil.copytree(ROOT/'ai_engine',root/'ai_engine',ignore=shutil.ignore_patterns('models','__pycache__'))
 shutil.copytree(ROOT/'static',root/'static')
 sys.path.insert(0,str(root))
 import app as appmod
 from fastapi.testclient import TestClient
 client=TestClient(appmod.app,base_url='http://localhost',headers={'X-Klip':'1'})
 with appmod.db() as c:
  for id in ('a','b'):c.execute('insert into sources values(?,?,?,?)',(id,'https://www.youtube.com/watch?v=abcdefghijk','Test',60.0))
 prepare_payload=dict(source_id='a',transcript='00:00:00.000 --> 00:00:30.000\nContent',preset='viral',goal='',minimum=5,maximum=60,count=3)
def tearDownModule():
 client.close();temp.cleanup()
def valid():
 return json.dumps(dict(timeline=[],highlights=[],clips=[],strategy=dict(education='None',storytelling='None',sales='None',recommendation='none',notes='Only transcript')))
class API(unittest.TestCase):
 def prepare(self):
  r=client.post('/api/analysis/prepare',json=prepare_payload);self.assertEqual(r.status_code,200,r.text);return r.json()['token']
 def test_01_prepare(self):self.assertTrue(self.prepare())
 def test_02_review(self):
  r=client.post('/api/analysis/review',json=dict(source_id='a',token=self.prepare(),result=valid()));self.assertEqual(r.status_code,200);self.assertFalse(r.json()['render_started'])
 def test_03_wrong_source(self):
  r=client.post('/api/analysis/review',json=dict(source_id='b',token=self.prepare(),result=valid()));self.assertEqual(r.status_code,400)
 def test_04_fake_token(self):
  r=client.post('/api/analysis/review',json=dict(source_id='a',token='bogus',result=valid()));self.assertEqual(r.status_code,400)
 def test_05_unknown_source(self):
  r=client.post('/api/analysis/prepare',json={**prepare_payload,'source_id':'unknown'});self.assertEqual(r.status_code,404)
 def test_06_no_header(self):
  from fastapi.testclient import TestClient
  with TestClient(appmod.app,base_url='http://localhost') as c:self.assertEqual(c.post('/api/analysis/prepare',json=prepare_payload).status_code,403)
 def test_07_mock_local(self):
  with patch.object(appmod.ca,'ollama',return_value=valid()) as f:
   r=client.post('/api/analysis/local',json=dict(source_id='a',token=self.prepare(),model='qwen2.5:3b'));self.assertEqual(r.status_code,200);f.assert_called_once();self.assertEqual(appmod.jobs,{})
 def test_08_mock_captions(self):
  def fake(cmd,**kw):
   from types import SimpleNamespace
   self.assertIn('--skip-download',cmd);self.assertIn('--ignore-config',cmd);self.assertEqual(cmd[-1],'https://www.youtube.com/watch?v=abcdefghijk')
   p=Path(cmd[cmd.index('-o')+1]);p.with_name('caption.id.vtt').write_text(prepare_payload['transcript']);return SimpleNamespace(returncode=0)
  with patch.object(appmod.subprocess,'run',side_effect=fake):
   r=client.post('/api/analysis/captions',json=dict(source_id='a',language='id'));self.assertEqual(r.status_code,200,r.text)
 def test_09_no_render(self):self.assertEqual(appmod.jobs,{})
 def test_10_invalid_result(self):
  r=client.post('/api/analysis/review',json=dict(source_id='a',token=self.prepare(),result='{}'));self.assertEqual(r.status_code,400)
if __name__=='__main__':unittest.main(verbosity=2)
