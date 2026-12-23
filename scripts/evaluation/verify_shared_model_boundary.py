"""Small offline fixtures for shared model paths and packing rules."""
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"scripts/runtime"),str(ROOT/"packaging/windows")]
from shared_regulations_models import _verify, stamp
from stage_campus_shared import assert_model_free,skip_runtime

class SharedModelBoundary(unittest.TestCase):
    def fixture(self):
        temp=tempfile.TemporaryDirectory(prefix="guet-model-boundary-")
        self.addCleanup(temp.cleanup)
        base=Path(temp.name)
        expected={}
        for name in ("embedding_m3","rerank_m3"):
            (base/name).mkdir()
            (base/name/"config.json").write_bytes(b"fixture")
            expected[name]={"config.json":sha256(b"fixture").hexdigest()}
        return base,expected

    def test_verified_reference_resolves_both_roots(self):
        root,proof=self.fixture()
        self.assertEqual(_verify(root,proof),(root/"embedding_m3",root/"rerank_m3"))
        self.assertEqual(len(stamp()["manifest_sha256"]),64)

    def test_same_size_corruption_does_not_fall_back(self):
        root,proof=self.fixture()
        (root/"rerank_m3/config.json").write_bytes(b"tampered"[:7])
        with self.assertRaisesRegex(RuntimeError,"shared_model_fingerprint_mismatch"):
            _verify(root,proof)

    def test_alternate_weight_and_missing_are_rejected(self):
        root,proof=self.fixture()
        extra=root/"embedding_m3/model.safetensors"
        extra.write_bytes(b"alternate weights")
        with self.assertRaisesRegex(RuntimeError,"shared_model_unexpected_files"):
            _verify(root,proof)
        extra.unlink()
        (root/"rerank_m3/config.json").unlink()
        with self.assertRaises(FileNotFoundError):
            _verify(root,proof)

    def test_package_excludes_both_weights_and_rejects_reintroduction(self):
        root,_=self.fixture()
        assets=root/"runtime/regulations"
        assets.mkdir(parents=True)
        for item in ("regulations.snapshot","regulations.vectors.bin"):
            (assets/item).touch()
        self.assertEqual(skip_runtime(Path("regulations"),
                       ["regulations.snapshot","regulations.vectors.bin","bge-m3","rerank-m3"]),{"bge-m3","rerank-m3"})
        assert_model_free(root)
        (assets/"rerank-m3").mkdir()
        with self.assertRaises(ValueError):
            assert_model_free(root)

if __name__=="__main__":
    unittest.main()
