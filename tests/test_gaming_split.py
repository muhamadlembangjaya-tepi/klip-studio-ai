import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from ai_engine.gaming_split import validate_gaming,panel_heights,split_graph,compose_gaming
from overlay_composer import Logo
from text_composer import append_text

BASE=dict(gameplay=dict(x=0,y=0,w=100,h=50),facecam=dict(x=0,y=50,w=100,h=50),gameplay_percent=70,order='gameplay_top',gameplay_fit='fill',facecam_fit='fill')
def config(**kwargs):
    d=copy.deepcopy(BASE);d.update(kwargs);return d
def run(args,**kwargs):
    return subprocess.run(args,check=True,capture_output=True,timeout=120,**kwargs)
class GamingTests(unittest.TestCase):
    def bad(self,**kw):
        with self.assertRaises(ValueError):validate_gaming(config(**kw))
    def test_01_valid(self):self.assertEqual(validate_gaming(BASE).gameplay.h,50)
    def test_02_missing(self):
        d=config();del d['facecam']
        with self.assertRaises(ValueError):validate_gaming(d)
    def test_03_extra_key(self):self.bad(inject='-vf')
    def test_04_float(self):self.bad(gameplay=dict(x=0.5,y=0,w=100,h=50))
    def test_05_bool(self):self.bad(gameplay_percent=True)
    def test_06_outside_x(self):self.bad(facecam=dict(x=80,y=50,w=30,h=50))
    def test_07_outside_y(self):self.bad(facecam=dict(x=0,y=90,w=30,h=20))
    def test_08_min_area(self):self.bad(facecam=dict(x=0,y=0,w=4,h=50))
    def test_09_invalid_share(self):self.bad(gameplay_percent=90)
    def test_10_invalid_order(self):self.bad(order='unknown')
    def test_11_invalid_fit(self):self.bad(facecam_fit='bad')
    def test_12_even_heights(self):
        for p in range(50,86):
            a,b=panel_heights(validate_gaming(config(gameplay_percent=p)))
            self.assertEqual(a+b,1920);self.assertEqual(a%2+b%2,0)
    def test_13_reversed_order(self):self.assertIn('[cam][game]vstack',split_graph(validate_gaming(config(order='facecam_top'))))
    def test_14_fit_has_pad(self):self.assertIn('pad=1080:',split_graph(validate_gaming(config(gameplay_fit='fit'))))
    def test_15_fill_has_crop(self):self.assertIn('force_original_aspect_ratio=increase',split_graph(validate_gaming(BASE)))
    def test_16_bad_graph_input(self):
        with self.assertRaises(ValueError):compose_gaming(['-vf','null'],validate_gaming(BASE))
    def test_17_mapping(self):
        args=compose_gaming(['ffmpeg','-i','in.mp4','-map','0:v:0','-map','0:a:0?','out.mp4'],validate_gaming(BASE))
        self.assertEqual(args[args.index('-map')+1],'[branded]')
        self.assertIn('0:a:0?',args)
    def test_18_text_graph(self):
        args=compose_gaming(['ffmpeg','-i','in.mp4','-map','0:v:0','-map','0:a:0?','out.mp4'],validate_gaming(BASE))
        args=append_text(args,'drawtext=text=test')
        self.assertTrue(args[args.index('-filter_complex')+1].endswith('[texted]'))
    def test_19_logo_graph(self):
        args=compose_gaming(['ffmpeg','-i','in.mp4','-t','1','-map','0:v:0','-map','0:a:0?','out.mp4'],validate_gaming(BASE),Logo('logo.png'))
        self.assertIn('logo.png',args);self.assertIn('[base][brand]overlay',args[args.index('-filter_complex')+1])
    def test_20_null_config(self):
        with self.assertRaises(ValueError):validate_gaming(None)

class RealRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):raise RuntimeError('FFmpeg/FFprobe required')
        cls.tmp=tempfile.TemporaryDirectory();cls.root=Path(cls.tmp.name)
        cls.src=cls.root/'source.mp4'
        run(['ffmpeg','-hide_banner','-v','error','-y','-f','lavfi','-i','color=red:s=640x180:r=10:d=1.2','-f','lavfi','-i','color=blue:s=640x180:r=10:d=1.2','-f','lavfi','-i','sine=frequency=440:sample_rate=44100:duration=1.2','-filter_complex_threads','1','-filter_complex','[0:v][1:v]vstack[v]','-map','[v]','-map','2:a','-c:v','libx264','-preset','ultrafast','-threads','2','-c:a','aac','-pix_fmt','yuv420p',str(cls.src)])
        cls.logo=cls.root/'logo.png'
        run(['ffmpeg','-hide_banner','-v','error','-y','-f','lavfi','-i','color=yellow:s=64x64','-frames:v','1','-threads','1',str(cls.logo)])
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def render(self,name,cfg,logo=None,text=False):
        out=self.root/(name+'.mp4')
        args=['ffmpeg','-hide_banner','-v','error','-y','-i',str(self.src),'-t','1','-map','0:v:0','-map','0:a:0?','-c:v','libx264','-threads','2','-preset','ultrafast','-pix_fmt','yuv420p','-c:a','aac',str(out)]
        args=compose_gaming(args,validate_gaming(cfg),logo)
        if text:
            candidates=[Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts/arial.ttf',Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')]
            font=next((p for p in candidates if p.is_file()),None)
            if font is None:raise RuntimeError('No local test font available')
            shutil.copyfile(font,self.root/'testfont.ttf')
            args=append_text(args,'drawtext=fontfile=testfont.ttf:text=QC:fontsize=60:x=20:y=20:fontcolor=white')
        run(args,cwd=self.root)
        meta=json.loads(run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(out)]).stdout)
        v=next(x for x in meta['streams'] if x['codec_type']=='video')
        self.assertEqual((v['width'],v['height'],v['codec_name']),(1080,1920,'h264'))
        self.assertTrue(any(x['codec_type']=='audio' for x in meta['streams']))
        self.assertLess(abs(float(meta['format']['duration'])-1),.3)
        run(['ffmpeg','-v','error','-xerror','-i',str(out),'-f','null','-'])
        return out
    def sample(self,path,x,y):
        b=run(['ffmpeg','-v','error','-i',str(path),'-vf',f'crop=2:2:{x}:{y},scale=1:1,format=rgb24','-frames:v','1','-threads','1','-f','rawvideo','-']).stdout
        return tuple(b[:3])
    def test_21_real_gameplay_top(self):
        p=self.render('top',BASE)
        r,g,b=self.sample(p,540,600);self.assertGreater(r,b+70)
        r,g,b=self.sample(p,540,1660);self.assertGreater(b,r+70)
    def test_22_real_facecam_top(self):
        p=self.render('reverse',config(order='facecam_top'))
        r,g,b=self.sample(p,540,240);self.assertGreater(b,r+70)
        r,g,b=self.sample(p,540,1100);self.assertGreater(r,b+70)
    def test_23_real_fit(self):
        self.render('fit',config(gameplay_fit='fit',facecam_fit='fit'))
    def test_24_real_logo_and_text(self):
        self.render('overlay',BASE,Logo(str(self.logo),size=15),True)
if __name__=='__main__':unittest.main(verbosity=2)
