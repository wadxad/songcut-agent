"""Exercise Windows installer downloads without using the network."""
from contextlib import redirect_stdout
import hashlib
import io
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1]/"packaging/windows"), *sys.path]):
    import setup_runtime as setup


class Response(io.BytesIO):
    def __init__(self, data, url="https://mirror.example/file"):
        super().__init__(data)
        self.url = url

    def geturl(self):
        return self.url

    def getheader(self, name):
        if name == "Content-Length":
            return str(len(self.getvalue()))


class InstallerTests(unittest.TestCase):
    entry = (hashlib.sha256(b"good").hexdigest(), 4, "aa/bb/test.whl")

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cache = Path(temp.name)
        self.log = io.StringIO()
        self.enterContext(redirect_stdout(self.log))

    def test_mirror_choice_is_shared_only_during_one_install(self):
        sources = setup.Sources()
        responses = [TimeoutError(), Response(b"fake"), Response(b"good"), Response(b"good")]
        with patch.object(setup, "urlopen", side_effect=responses) as request:
            target = setup.fetch(self.entry, self.cache, sources=sources)
            self.assertEqual(target.read_bytes(), b"good")
            setup.fetch((*self.entry[:2], "cc/next.whl"), self.cache, sources=sources)
        self.assertEqual([c.args[0].split("/")[2] for c in request.call_args_list],
                         ["files.pythonhosted.org", "pypi.tuna.tsinghua.edu.cn",
                          "mirrors.aliyun.com", "mirrors.aliyun.com"])
        self.assertIn("切换到阿里云镜像",self.log.getvalue())
        self.assertEqual(setup.Sources().next_source(),"PyPI 官方源")

    def test_fallback_rejects_http_and_wrong_length(self):
        responses = [Response(b"good","http://example.com"), Response(b"short"),
                     ConnectionResetError(), Response(b"good")]
        with patch.object(setup, "urlopen", side_effect=responses) as request:
            self.assertEqual(setup.fetch(self.entry, self.cache).read_bytes(), b"good")
        self.assertIn("mirrors.huaweicloud.com",request.call_args.args[0])

    def test_no_invalid_files_left_after_all_sources_fail(self):
        with patch.object(setup,"urlopen",side_effect=lambda *a, **kw: Response(b"fake")) as request:
            with self.assertRaisesRegex(RuntimeError, "离线版"):
                setup.fetch(self.entry, self.cache)
        self.assertEqual(request.call_count,len(setup.HOSTS))
        self.assertIn("FAILED test.whl",self.log.getvalue())
        self.assertFalse(list(self.cache.iterdir()))

    def test_cache_and_offline_never_fetch(self):
        with patch.object(setup,"urlopen",side_effect=AssertionError("unexpected network")):
            with self.assertRaisesRegex(ValueError,"离线组件"):
                setup.fetch(self.entry, self.cache, offline=True)
            target = self.cache/"test.whl"
            target.write_bytes(b"good")
            self.assertEqual(setup.fetch(self.entry, self.cache), target)
            self.assertEqual(setup.fetch(self.entry, self.cache, offline=True), target)

    def test_bundled_models_restore_without_network_and_reject_corruption(self):
        from songcut_agent import scan
        bundled = self.cache/"bundled"
        installed = self.cache/"models"

        def weights(device, root):
            return root/device/"model", None, hashlib.sha256(device.encode()).hexdigest()

        with patch.object(scan, "install", side_effect=AssertionError("unexpected network")), \
                patch.object(scan, "model_dir", return_value=installed), patch.object(scan,"weights",weights):
            for name in ("ina","cpu"):
                (bundled/name).mkdir(parents=True)
                (bundled/name/"model").write_bytes(name.encode())
            setup.models(bundled)
            self.assertEqual((installed/"ina/model").read_bytes(),b"ina")
            target = installed/"cpu/model"
            target.write_bytes(b"original")
            (bundled/"cpu/model").write_bytes(b"corrupted")
            with self.assertRaisesRegex(ValueError,"模型校验失败"):
                setup.models(bundled)
            self.assertEqual(target.read_bytes(), b"original")

    def test_whisper_download_fallback_and_cache(self):
        with patch.object(setup, "WHISPER_ENTRY", (*self.entry[:2],"model.bin")), \
                patch.object(setup, "urlopen", side_effect=[Response(b"fake"),Response(b"good")]) as request:
            target=setup.whisper_model(self.cache)
            self.assertEqual(target.read_bytes(), b"good")
            self.assertEqual(setup.whisper_model(self.cache),target)
            self.assertEqual([call.args[0].split("/")[2] for call in request.call_args_list],
                             ["huggingface.co","hf-mirror.com"])

    def test_whisper_offline_repair_never_downloads(self):
        package=self.cache/"package"
        source=package/"whisper"/"model.bin"
        source.parent.mkdir(parents=True)
        target=self.cache/"whisper"/"model.bin"
        target.parent.mkdir()
        target.write_bytes(b"keep")
        with patch.object(setup, "WHISPER_ENTRY", (*self.entry[:2],"model.bin")), \
                patch.object(setup, "urlopen", side_effect=AssertionError("network")):
            for data in [None,b"fake",b"bad"]:
                if data:
                    source.write_bytes(data)
                with self.assertRaisesRegex(ValueError,"离线组件"):
                    setup.whisper_model(self.cache,package)
                self.assertEqual(target.read_bytes(),b"keep")
            source.write_bytes(b"good")
            self.assertEqual(setup.whisper_model(self.cache,package).read_bytes(),b"good")
            self.assertFalse(source.exists())
            self.assertEqual(setup.whisper_model(self.cache,package),target)
