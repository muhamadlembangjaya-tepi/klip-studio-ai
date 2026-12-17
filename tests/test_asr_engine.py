import json,sys,tempfile,unittest,shutil,subprocess,wave
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import asr_engine as a
def sample():return dict(language='id',segments=[dict(start_ms=0,end_ms=1500,text='Halo'),dict(start_ms=1500,end_ms=2500,text='Dunia')])
class QC(unittest.TestCase):
 def test_01_range(self):self.assertEqual(a.validate_range(20,60,100,'auto',False),(20000,60000))
 def test_02_fraction(self):self.assertEqual(a.validate_range(1.25,4.5,10,'id',False),(1250,4500))
 def bad(self,start,end,duration=100,lang='id',remote=False):
  with self.assertRaises(ValueError):a.validate_range(start,end,duration,lang,remote)
 def test_03_reverse(self):self.bad(20,10)
 def test_04_outside(self):self.bad(0,101)
 def test_05_nan(self):self.bad(float('nan'),20)
 def test_06_negative(self):self.bad(-1,20)
 def test_07_short(self):self.bad(0,.5)
 def test_08_length(self):self.bad(0,601,1000)
 def test_09_lang(self):self.bad(0,20,lang='fr')
 def test_10_remote(self):self.bad(0,20,1801,remote=True)
 def test_11_vtt(self):
  v,n,l=a.make_vtt(sample(),12000,20000,8000);self.assertIn('00:00:12.000 --> 00:00:13.500',v);self.assertEqual((n,l),(2,'id'))
 def test_12_absolute_hour(self):self.assertEqual(a.timestamp(3601001),'01:00:01.001')
 def test_13_escape(self):
  s=sample();s['segments'][0]['text']='<script>\nhi';self.assertIn('&lt;script&gt; hi',a.make_vtt(s,0,9000,9000)[0])
 def test_14_no_speech(self):
  with self.assertRaises(ValueError):a.make_vtt(dict(language='id',segments=[]),0,9000,9000)
 def test_15_bad_cue(self):
  s=sample();s['segments'][0]['start_ms']=-1
  with self.assertRaises(ValueError):a.make_vtt(s,0,9000,9000)
 def test_16_outside_segment(self):
  with self.assertRaises(ValueError):a.make_vtt(sample(),0,2000,2000)
 def test_17_wrong_type(self):
  s=sample();s['segments'][0]['end_ms']=True
  with self.assertRaises(ValueError):a.make_vtt(s,0,9000,9000)
 def test_18_model_missing(self):
  with tempfile.TemporaryDirectory() as d:self.assertFalse(a.installed(Path(d)))
 def test_19_no_asr_no_download(self):
  with tempfile.TemporaryDirectory() as d,patch.object(a,'run') as f:
   with self.assertRaises(ValueError):a.transcribe(Path(d),'input',100,0,5,'id')
   f.assert_not_called()
 def test_20_real_audio_trim_mock_model(self):
  if not shutil.which('ffmpeg'):self.fail('FFmpeg required')
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);src=root/'sample.wav'
   subprocess.run(['ffmpeg','-y','-v','error','-f','lavfi','-i','sine=frequency=440:duration=5',str(src)],check=True,capture_output=True)
   real=a.run
   def fake(cmd,timeout,env=None):
    if cmd[0]=='ffmpeg':return real(cmd,timeout,env)
    self.assertEqual(env['HF_HUB_OFFLINE'],'1')
    with wave.open(cmd[2],'rb') as w:self.assertEqual(w.getnframes(),48000)
    return json.dumps(sample()).encode()
   with patch.object(a,'installed',return_value=True),patch.object(a,'run',side_effect=fake):
    r=a.transcribe(root,str(src),5,1,4,'id');self.assertIn('00:00:01.000',r['transcript']);self.assertEqual(r['segment_count'],2)
if __name__=='__main__':unittest.main(verbosity=2)
