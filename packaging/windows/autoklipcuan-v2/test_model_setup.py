import importlib.util
from pathlib import Path
import tempfile
import unittest
spec=importlib.util.spec_from_file_location("asr_setup",Path(__file__).parent/"payload"/"asr_setup.py")
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
def fixture(path):
    path.mkdir(parents=True,exist_ok=True)
    for n in m.REQUIRED:
        (path/n).write_bytes(b"test-only")
class Tests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory()
        self.root=Path(self.t.name)
        self.addCleanup(self.t.cleanup)
    def test_existing(self):
        dst=self.root/"dst"
        fixture(dst)
        self.assertEqual(m.prepare_model(dst,download=lambda **k:self.fail("network called")),"EXISTING")
    def test_reuse(self):
        src=self.root/"old";dst=self.root/"dst"
        fixture(src)
        (src/"unrelated.mp4").write_bytes(b"not copied")
        self.assertEqual(m.prepare_model(dst,src,download=lambda **k:self.fail("network called")),"REUSED")
        self.assertTrue(m.complete(dst))
        self.assertFalse((dst/"unrelated.mp4").exists())
        self.assertTrue(m.complete(src))
    def test_resume_partial(self):
        dst=self.root/"dst"
        dst.mkdir()
        def download(**k):fixture(Path(k["local_dir"]))
        self.assertEqual(m.prepare_model(dst,download=download),"DOWNLOADED")
    def test_incomplete_rejected(self):
        with self.assertRaises(RuntimeError):
            m.prepare_model(self.root/"dst",download=lambda **k:None)
    def test_zero_bytes(self):
        dst=self.root/"dst";fixture(dst)
        (dst/"model.bin").write_bytes(b"")
        self.assertFalse(m.complete(dst))
if __name__=="__main__":
    unittest.main(verbosity=2)
