import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from ai_engine.face_crop import FaceCropSelector,face_wide_fraction,contain_axis
from ai_engine.smart_tracking import SmartFaceTracker
A=[100,100,200,220]; B=[800,100,1000,350]; C=[450,200,550,300]
V={1:A,2:B,3:C}
class FaceCropTests(unittest.TestCase):
    def acquire(self,policy='largest',v=V):
        s=FaceCropSelector(policy)
        self.assertIsNone(s.update(v,v,0,1000,500))
        return s,s.update(v,v,.3,1000,500)
    def test_01_largest(self):self.assertEqual(self.acquire()[1],2)
    def test_02_center(self):self.assertEqual(self.acquire('center')[1],3)
    def test_03_left(self):self.assertEqual(self.acquire('left')[1],1)
    def test_04_right(self):self.assertEqual(self.acquire('right')[1],2)
    def test_05_lock(self):
        s,k=self.acquire(); self.assertEqual(s.update({1:B,2:A},V,.6,1000,500),k)
    def test_06_occlusion(self):
        s,k=self.acquire();self.assertIsNone(s.update({1:A},V,.6,1000,500))
    def test_07_reappearance(self):
        s,k=self.acquire();s.update({1:A},V,.4,1000,500);self.assertEqual(s.update(V,V,.5,1000,500),k)
    def test_08_retired(self):
        s,k=self.acquire();self.assertIsNone(s.update({1:A},{1:A},.6,1000,500));self.assertEqual(s.update({1:A},{1:A},.9,1000,500),1)
    def test_09_no_faces(self):self.assertIsNone(self.acquire(v={})[1])
    def test_10_unstable(self):
        s=FaceCropSelector();s.update({1:A},{1:A},0,1000,500);self.assertIsNone(s.update({2:B},{2:B},.3,1000,500))
    def test_11_invalid_policy(self):
        with self.assertRaises(ValueError):FaceCropSelector('voice')
    def test_12_time_reverse(self):
        s,k=self.acquire()
        with self.assertRaises(ValueError):s.update(V,V,.2,1000,500)
    def test_13_bad_dimensions(self):
        with self.assertRaises(ValueError):FaceCropSelector().update(V,V,0,0,500)
    def test_14_no_face_fit(self):self.assertEqual(face_wide_fraction(None,1920,1080,1080),1)
    def test_15_small_face(self):self.assertEqual(face_wide_fraction(A,1920,1080,1080),0)
    def test_16_large_face(self):self.assertGreater(face_wide_fraction([0,0,1200,900],1920,1080,1080),0)
    def test_17_vertical(self):self.assertEqual(face_wide_fraction(A,1080,1920,1920),0)
    def test_18_contain_move(self):self.assertEqual(contain_axis(200,300,700,800,1000),650)
    def test_19_contain_padding(self):self.assertEqual(contain_axis(800,1200,700,800,1000),500)
    def test_20_tracker_integration(self):
        t=SmartFaceTracker();s=FaceCropSelector()
        targets=[]
        for i in range(10):
            v=t.update([[100+i*10,100,200+i*10,240]],i/10,1000,500)
            k=s.update(v,t.tracks,i/10,1000,500)
            if k is not None:targets.append(k)
        self.assertGreaterEqual(len(targets),6);self.assertEqual(len(set(targets)),1)
if __name__=='__main__':unittest.main(verbosity=2)
