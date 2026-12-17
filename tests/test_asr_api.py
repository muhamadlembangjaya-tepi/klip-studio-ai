import sys,tempfile,unittest,shutil
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent.parent
def setUpModule():
 global temp,appmod,client
 temp=tempfile.TemporaryDirectory();root=Path(temp.name)
 for p in ROOT.glob('*.py'):shutil.copy2(p,root/p.name)
 shutil.copytree(ROOT/'ai_engine',root/'ai_engine',ignore=shutil.ignore_patterns('models','__pycache__'))
 shutil.copytree(ROOT/'static',root/'static')
 sys.path.insert(0,str(root))
 import app as appmod
 from fastapi.testclient import TestClient
 client=TestClient(appmod.app,base_url='http://localhost',headers={'X-Klip':'1'})
 with appmod.db() as c:c.execute('insert into sources values(?,?,?,?)',('a','https://www.youtube.com/watch?v=abcdefghijk','Test',60.0))
def tearDownModule():
 client.close();temp.cleanup()
class API(unittest.TestCase):
 def post(self,**kw):return client.post('/api/analysis/transcribe',json=dict(source_id='a',start=0,end=10,language='id',**kw))
 def test_01_status(self):
  r=client.get('/api/analysis/asr-status');self.assertEqual(r.status_code,200);self.assertFalse(r.json()['installed'])
 def test_02_mock_success(self):
  result=dict(transcript='WEBVTT\n\n00:00:00.000 --> 00:00:07.000\nHalo',segment_count=1,language='id',start_ms=0,end_ms=10000,remote_audio_only=True,mode='transcript_only')
  with patch.object(appmod.asr,'transcribe',return_value=result) as f:
   r=self.post();self.assertEqual(r.status_code,200,r.text);self.assertFalse(r.json()['render_started']);self.assertEqual(f.call_args.args[1],'https://www.youtube.com/watch?v=abcdefghijk');self.assertEqual(appmod.jobs,{})
 def test_03_optional_missing(self):self.assertEqual(self.post().status_code,400)
 def test_04_model_busy(self):
  appmod.model_lock.acquire()
  try:self.assertEqual(self.post().status_code,409)
  finally:appmod.model_lock.release()
 def test_05_unknown_source(self):
  r=client.post('/api/analysis/transcribe',json=dict(source_id='missing',start=0,end=10));self.assertEqual(r.status_code,404)
 def test_06_no_auth_header(self):
  from fastapi.testclient import TestClient
  with TestClient(appmod.app,base_url='http://localhost') as c:self.assertEqual(c.post('/api/analysis/transcribe',json=dict(source_id='a',start=0,end=10)).status_code,403)
if __name__=='__main__':unittest.main(verbosity=2)
