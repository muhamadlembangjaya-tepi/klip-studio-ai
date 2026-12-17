import sys,unittest,json,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import clip_analysis as a
SUB="WEBVTT\n\n00:00:00.000 --> 00:00:10.000\nPembukaan\n\n00:00:10.000 --> 00:00:20.000\nIsi\n\n00:00:20.000 --> 00:00:30.000\nPenutup\n\n00:00:40.000 --> 00:00:55.000\nMomen lain\n"
def prepared():return a.prepare(SUB,60000,'viral','pilih hook',5,60,10)
def result():
 return dict(timeline=[],highlights=[],clips=[dict(start_ms=0,end_ms=30000,title='Klip',moment_type='education',hook_suggestion='Tahu?',ending_ideal='Penutup',reason='Cerita utuh',evidence_ids=['s00001','s00002','s00003'],score_components=dict(hook=20,context=20,interest=20,payoff=10,goal_fit=10))],strategy=dict(education='Saran',storytelling='Tidak relevan',sales='Tidak relevan',recommendation='single_highlight',notes='Transcript only'))
class QC(unittest.TestCase):
 def validate(self,d):return a.validate(json.dumps(d),prepared())
 def test_01_vtt(self):self.assertEqual(len(a.parse_subtitles(SUB,60000)),4)
 def test_02_srt(self):self.assertEqual(a.parse_subtitles('1\n00:00:00,000 --> 00:00:07,000\nHello',60000)[0]['end_ms'],7000)
 def test_03_tags(self):self.assertEqual(a.parse_subtitles('00:00:00.000 --> 00:00:07.000\n<c>&amp; Hello</c>',60000)[0]['text'],'& Hello')
 def test_04_no_evidence(self):
  with self.assertRaises(ValueError):a.parse_subtitles('no timestamps',60000)
 def test_05_outside(self):self.assertEqual(len(a.parse_subtitles(SUB,35000)),3)
 def test_06_coverage(self):self.assertEqual(prepared()['coverage'],[[0,30000],[40000,55000]])
 def test_07_preset(self):
  with self.assertRaises(ValueError):a.prepare(SUB,60000,'fake','',5,60,10)
 def test_08_duration(self):
  with self.assertRaises(ValueError):a.prepare(SUB,60000,'viral','',60,10,10)
 def test_09_count(self):
  with self.assertRaises(ValueError):a.prepare(SUB,60000,'viral','',5,60,11)
 def test_10_valid(self):self.assertEqual(self.validate(result())['clips'][0]['score'],80)
 def bad(self,key,value):
  d=result();d['clips'][0][key]=value
  with self.assertRaises(ValueError):self.validate(d)
 def test_11_unknown_id(self):self.bad('evidence_ids',['unknown'])
 def test_12_missing_cue(self):self.bad('evidence_ids',['s00001','s00003'])
 def test_13_duplicate_id(self):self.bad('evidence_ids',['s00001','s00002','s00003','s00003'])
 def test_14_negative(self):self.bad('start_ms',-1)
 def test_15_reversed(self):self.bad('start_ms',30001)
 def test_16_float(self):self.bad('end_ms',30000.0)
 def test_17_bool(self):self.bad('start_ms',False)
 def test_18_outside(self):self.bad('end_ms',60001)
 def test_19_short(self):self.bad('end_ms',4000)
 def test_20_gap(self):
  d=result();d['clips'][0].update(end_ms=55000,evidence_ids=['s00001','s00002','s00003','s00004'])
  with self.assertRaises(ValueError):self.validate(d)
 def test_21_score(self):self.bad('score_components',dict(hook=26,context=20,interest=20,payoff=10,goal_fit=10))
 def test_22_unknown_field(self):self.bad('command','ffmpeg')
 def test_23_wrong_moment(self):self.bad('moment_type','fake')
 def test_24_overlap(self):
  d=result();d['clips'].append(copy.deepcopy(d['clips'][0]));d['strategy']['recommendation']='multiple_clips'
  with self.assertRaises(ValueError):self.validate(d)
 def test_25_bad_json(self):
  with self.assertRaises(ValueError):a.validate('not json',prepared())
 def test_26_duplicate_key(self):
  with self.assertRaises(ValueError):a.strict_json('{"x":1,"x":2}')
 def test_27_empty(self):
  d=result();d['clips']=[];d['strategy']['recommendation']='none'
  self.assertEqual(self.validate(d)['clips'],[])
 def test_28_wrong_strategy(self):
  d=result();d['strategy']['recommendation']='none'
  with self.assertRaises(ValueError):self.validate(d)
 def test_29_prompt_data(self):self.assertIn('Pembukaan',prepared()['request']);self.assertIn('DATA',a.SYSTEM)
 def test_30_forbidden_model(self):
  with self.assertRaises(ValueError):a.ollama(prepared(),'anything:cloud')
 def test_31_truncation(self):
  raw='\n\n'.join(f'00:00:00.000 --> 00:00:10.000\n{i} '+('x'*400) for i in range(100))
  self.assertTrue(a.prepare(raw,60000,'viral','',5,60,10)['truncated'])
 def test_32_source_bound_prompt(self):
  self.assertEqual(prepared()['data']['source_duration_ms'],60000)
if __name__=='__main__':unittest.main(verbosity=2)
