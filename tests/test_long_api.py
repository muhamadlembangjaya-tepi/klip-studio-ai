import json,sys,tempfile,unittest,shutil,time
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent.parent
def setUpModule():
 global temp,appmod,client,payload
 temp=tempfile.TemporaryDirectory();root=Path(temp.name)
 for p in ROOT.glob('*.py'):shutil.copy2(p,root/p.name)
 shutil.copytree(ROOT/'ai_engine',root/'ai_engine',ignore=shutil.ignore_patterns('models','__pycache__'))
 shutil.copytree(ROOT/'static',root/'static')
 sys.path.insert(0,str(root))
 import app as appmod
 from fastapi.testclient import TestClient
 client=TestClient(appmod.app,base_url='http://localhost',headers={'X-Klip':'1'})
 with appmod.db() as c:c.execute('insert into sources values(?,?,?,?)',('a','https://www.youtube.com/watch?v=abcdefghijk','Test',60.0))
 payload=dict(source_id='a',transcript='00:00:00.000 --> 00:00:30.000\nContent',preset='viral',goal='',minimum=5,maximum=60,count=3,model='qwen2.5:7b')
def tearDownModule():client.close();temp.cleanup()
def result():return json.dumps(dict(timeline=[],highlights=[],clips=[],strategy=dict(education='None',storytelling='None',sales='None',recommendation='none',notes='Only transcript')))
class API(unittest.TestCase):
 def test_01_mock_job(self):
  with patch.object(appmod.ca,'ollama',return_value=result()):
   r=client.post('/api/analysis/long-start',json=payload);self.assertEqual(r.status_code,200,r.text);jid=r.json()['job_id']
   q=dict(source_id='a',job_id=jid)
   for _ in range(100):
    st=client.post('/api/analysis/long-status',json=q).json()
    if st['status'] in ('completed','failed','cancelled'):break
    time.sleep(.02)
   self.assertEqual(st['status'],'completed');self.assertEqual(st['validated'],1);self.assertFalse(st['output']['partial']);self.assertEqual(appmod.jobs,{})
   self.assertEqual(client.post('/api/analysis/long-status',json={**q,'source_id':'b'}).status_code,404)
 def test_02_busy(self):
  appmod.model_lock.acquire()
  try:self.assertEqual(client.post('/api/analysis/long-start',json=payload).status_code,409)
  finally:appmod.model_lock.release()
 def test_03_bad_model(self):self.assertEqual(client.post('/api/analysis/long-start',json={**payload,'model':'cloud'}).status_code,400)
 def test_04_bad_token(self):self.assertEqual(client.post('/api/analysis/long-cancel',json=dict(source_id='a',job_id='bad')).status_code,404)
 def test_05_unknown_source(self):self.assertEqual(client.post('/api/analysis/long-start',json={**payload,'source_id':'bad'}).status_code,404)
if __name__=='__main__':unittest.main(verbosity=2)
