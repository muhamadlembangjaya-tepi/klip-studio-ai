import math
import unittest
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from ai_engine.smart_tracking import SmartFaceTracker,SmartSpeaker
from ai_engine import adaptive_crop

def box(x,y=100,s=100):return (x,y,x+s,y+s)
class TrackingTests(unittest.TestCase):
    def test_01_no_faces(self):
        self.assertEqual(SmartFaceTracker().update([],0,1000,600),{})
    def test_02_single_stable(self):
        t=SmartFaceTracker()
        self.assertEqual(list(t.update([box(100)],0,1000,600)),[1])
        self.assertEqual(list(t.update([box(108)],.1,1000,600)),[1])
    def test_03_detection_order_invariant(self):
        t=SmartFaceTracker();a,b=box(100),box(500)
        first=t.update([a,b],0,1000,600)
        self.assertEqual(t.update([b,a],.1,1000,600),first)
    def test_04_expired_not_reused(self):
        t=SmartFaceTracker();t.update([box(100)],0,1000,600)
        self.assertEqual(list(t.update([box(100)],1.1,1000,600)),[2])
    def test_05_short_occlusion(self):
        t=SmartFaceTracker();t.update([box(100)],0,1000,600)
        self.assertEqual(t.update([],.2,1000,600),{})
        self.assertEqual(list(t.update([box(105)],.5,1000,600)),[1])
    def test_06_distant_new_face(self):
        t=SmartFaceTracker();t.update([box(100)],0,1000,600)
        self.assertEqual(list(t.update([box(700)],.1,1000,600)),[2])
    def test_07_scale_gate(self):
        t=SmartFaceTracker();t.update([box(100)],0,1000,600)
        self.assertEqual(list(t.update([box(10,10,300)],.1,1000,600)),[2])
    def test_08_invalid_boxes(self):
        t=SmartFaceTracker()
        self.assertEqual(t.update([(-1,0,2,2),(0,0,0,4),(0,0,float('nan'),4),(0,0,1001,20)],0,1000,600),{})
    def test_09_duplicate_boxes(self):
        self.assertEqual(len(SmartFaceTracker().update([box(100)]*3,0,1000,600)),1)
    def test_10_max_faces(self):
        self.assertEqual(len(SmartFaceTracker().update([box(x,100,20) for x in range(0,1000,50)],0,1000,600)),8)
    def test_11_time_order(self):
        t=SmartFaceTracker();t.update([],0,1000,600)
        with self.assertRaises(ValueError):t.update([],0,1000,600)
    def test_12_dimension_change_new_id(self):
        t=SmartFaceTracker();t.update([box(100)],0,1000,600)
        self.assertEqual(list(t.update([box(100)],.1,1200,600)),[2])
    def test_13_crossing_motion(self):
        t=SmartFaceTracker()
        for i,(x,y) in enumerate([(100,500),(140,460),(180,420),(220,380),(260,340),(300,300),(340,260),(380,220)]):
            # Vertical offset keeps two detections distinct during overlap.
            d=t.update([box(y,125),box(x,100)],i*.1,1000,600)
        self.assertEqual(d[1],box(380,100));self.assertEqual(d[2],box(220,125))
    def test_14_tracks_bounded(self):
        t=SmartFaceTracker(ttl=2,max_faces=2,max_tracks=3)
        for i,x in enumerate([0,700,100,800,200,900]):t.update([box(x,0,10)],i*.1,1000,600)
        self.assertLessEqual(len(t.tracks),3)
    def test_15_reset_clip_ids(self):
        self.assertEqual(list(SmartFaceTracker().update([box(100)],0,1000,600)),[1])
class SpeakerTests(unittest.TestCase):
    def setUp(self):
        self.s=SmartSpeaker();self.faces={1:box(100),2:box(500)}
    def go(self,t,scores=None,voiced=True,faces=None,known=None):
        f=self.faces if faces is None else faces
        return self.s.update(f, f if known is None else known, scores or {},voiced,t)
    def test_16_missing_face_wide(self):
        self.assertTrue(self.go(0,faces={})['want_wide'])
    def test_17_single_face_quiet(self):
        f={1:box(100)};self.go(0,voiced=False,faces=f)
        r=self.go(.4,voiced=False,faces=f);self.assertEqual(r['target'],1);self.assertEqual(r['desired_wide'],0.)
    def test_18_ambiguous_wide(self):
        self.assertTrue(self.go(0,{1:.03,2:.029})['want_wide'])
    def test_19_confirmed_switch(self):
        self.go(0,{1:.05,2:.002})
        self.go(1.3,{1:.05,2:.002})
        self.go(1.6,{1:.003,2:.05})
        self.assertEqual(self.go(2.3,{1:.003,2:.05})['target'],2)
    def test_20_brief_candidate_not_switch(self):
        self.go(0,{1:.05});self.go(1.6,{2:.05})
        self.assertEqual(self.go(1.9,{1:.05})['target'],1)
    def test_21_silence_resets_candidate(self):
        self.go(0,{1:.05});self.go(1.6,{2:.05})
        self.go(2.,{2:.05},False)
        self.assertEqual(self.go(2.4,{2:.05})['target'],1)
    def test_22_occlusion_no_jump(self):
        self.go(0,{1:.05})
        r=self.go(.2,{2:.05},faces={2:box(500)},known={1,2})
        self.assertIsNone(r['target']);self.assertTrue(r['want_wide'])
        self.assertEqual(self.go(.4,{1:.05})['target'],1)
    def test_23_lost_expired_select_visible(self):
        self.go(0,{1:.05});r=self.go(1.2,{2:.05},faces={2:box(500)})
        self.assertEqual(r['target'],2)
    def test_24_three_faces_wide(self):
        self.assertTrue(self.go(0,{1:.05},faces={**self.faces,3:box(800)})['want_wide'])
    def test_25_rapid_turns_wide(self):
        self.go(0,{1:.05});self.go(.4,{2:.05})
        self.assertTrue(self.go(.8,{1:.05})['want_wide'])
    def test_26_invalid_score(self):
        self.assertFalse(self.go(0,{1:float('nan')})['confident'])
    def test_27_hold_silence(self):
        self.go(0,{1:.05});self.go(1.3,{1:.05})
        self.assertEqual(self.go(1.4,voiced=False)['desired_wide'],0.)
    def test_28_legacy_tracker(self):
        tracks,visible,n=adaptive_crop.update_tracks({},[box(20)],0,1,1000,600,30)
        self.assertEqual((list(visible),n),([1],2))
    def test_29_existing_aspect(self):
        w,h=adaptive_crop.cinematic_size(1920,1080,1,None)
        self.assertAlmostEqual(w/h,9/16,delta=.002)
if __name__=='__main__':
    unittest.main(verbosity=2)
