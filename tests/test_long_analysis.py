import sys,json,unittest,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import long_analysis as la
import asr_engine as a
def raw(n=150):
 return 'WEBVTT\n\n'+'\n\n'.join(f'{a.timestamp(i*5000)} --> {a.timestamp((i+1)*5000)}\nCue {i}' for i in range(n))
def plan(n=150,count=3):return la.prepare_chunks(raw(n),n*5000,'viral','',5,60,count)
def output(ch,score=10,offset=0):
 s=ch['data']['transcript_segments'][offset]
 r=dict(timeline=[],highlights=[],clips=[dict(start_ms=s['start_ms'],end_ms=s['end_ms'],title='Cue',moment_type='other',hook_suggestion='Hook',ending_ideal='End',reason='Test',evidence_ids=[s['id']],score_components=dict(hook=score,context=0,interest=0,payoff=0,goal_fit=0))],strategy=dict(education='No',storytelling='No',sales='No',recommendation='single_highlight',notes='Transcript'))
 return json.dumps(r)
class QC(unittest.TestCase):
 def test_01_many_chunks(self):self.assertGreater(len(plan()['chunks']),1)
 def test_02_one_chunk(self):self.assertEqual(len(plan(3)['chunks']),1)
 def test_03_every_cue(self):
  p=plan();self.assertEqual({s['id'] for c in p['chunks'] for s in c['data']['transcript_segments']},{s['id'] for s in p['segments']})
 def test_04_overlap(self):
  p=plan();self.assertTrue(set(s['id'] for s in p['chunks'][0]['data']['transcript_segments'])&set(s['id'] for s in p['chunks'][1]['data']['transcript_segments']))
 def test_05_bound(self):
  for c in plan()['chunks']:self.assertLessEqual(c['segment_count'],la.MAX_CUES)
 def test_06_span(self):
  for c in plan()['chunks']:
   ss=c['data']['transcript_segments'];self.assertLessEqual(ss[-1]['end_ms']-ss[0]['start_ms'],la.MAX_SPAN)
 def test_07_abs(self):self.assertGreater(plan()['chunks'][1]['data']['transcript_segments'][0]['start_ms'],0)
 def test_08_preset(self):
  with self.assertRaises(ValueError):la.prepare_chunks(raw(),750000,'x','',5,60,3)
 def test_09_count(self):
  with self.assertRaises(ValueError):la.prepare_chunks(raw(),750000,'viral','',5,60,11)
 def test_10_global_cap(self):
  p=plan(150,1);r=la.merge(p,[(i,output(c)) for i,c in enumerate(p['chunks'])]);self.assertEqual(len(r['result']['clips']),1)
 def test_11_rank(self):
  p=plan();r=la.merge(p,[(0,output(p['chunks'][0],10)),(1,output(p['chunks'][1],20))]);self.assertEqual(r['result']['clips'][0]['score'],20)
 def test_12_dedup(self):
  p=plan();c1,c2=p['chunks'][:2];idx=next(i for i,s in enumerate(c1['data']['transcript_segments']) if s['id']==c2['data']['transcript_segments'][0]['id'])
  r=la.merge(p,[(0,output(c1,5,idx)),(1,output(c2,20))]);self.assertEqual(len(r['result']['clips']),1);self.assertEqual(r['result']['clips'][0]['score'],20)
 def test_13_partial(self):
  p=plan();self.assertTrue(la.merge(p,[(0,output(p['chunks'][0]))])['partial'])
 def test_14_complete(self):
  p=plan();r=la.merge(p,[(i,output(c)) for i,c in enumerate(p['chunks'])]);self.assertFalse(r['partial']);self.assertEqual(r['coverage_ms'],r['supplied_ms'])
 def test_15_cancel(self):self.assertTrue(la.merge(plan(),[],True)['cancelled'])
 def test_16_empty(self):self.assertEqual(la.merge(plan(),[])['result']['clips'],[])
 def test_17_dup_batch(self):
  p=plan();r=output(p['chunks'][0])
  with self.assertRaises(ValueError):la.merge(p,[(0,r),(0,r)])
 def test_18_mismatched_chunk(self):
  p=plan()
  with self.assertRaises(ValueError):la.merge(p,[(1,output(p['chunks'][0]))])
 def test_19_bad_index(self):
  with self.assertRaises(ValueError):la.merge(plan(),[(999,'{}')])
 def test_20_limit(self):
  with self.assertRaises(ValueError):plan(3000)
if __name__=='__main__':unittest.main(verbosity=2)
