import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from songcut_desktop import updates


class Response(io.BytesIO):
    def geturl(self):
        return "https://example.com/test"


class Updates(unittest.TestCase):
    def release(self, version="1.10.0", **extra):
        self.name = f"Songcut-Agent-{version}-win-x64-Offline.exe"
        asset = dict(name=self.name, state="uploaded", size=4,
                     browser_download_url="https://example.com/evil",
                     digest="sha256:"+hashlib.sha256(b"test").hexdigest())
        record = dict(tag_name="v"+version, assets=[asset])
        record.update(extra)
        with patch.object(updates, "__version__", "1.9.9"), patch.object(
                updates, "read_url", return_value=Response(json.dumps(record).encode())):
            return updates.latest()

    def test_stable_only(self):
        for version in ("1.9.8", "1.9.9"):
            self.assertIsNone(self.release(version))
        self.assertIsNone(self.release(draft=True))
        self.assertIsNone(self.release(prerelease=True))
        with self.assertRaises(ValueError):
            self.release("../1.10.0")
        with self.assertRaises(ValueError):
            self.release(assets=[dict(name="Songcut-Agent-1.10.0-win-x64-Online.exe",
                                      state="uploaded", size=4)])

    def test_verified_release(self):
        ver, choices = self.release()
        self.assertEqual(ver, "1.10.0")
        asset, = choices.values()
        self.assertEqual(asset[0], updates.BASE+"/v1.10.0/"+self.name)
        with TemporaryDirectory() as root, patch.object(updates, "read_url", return_value=Response(b"test")):
            values = []
            path = updates.download(asset, Path(root), values.append)
            self.assertEqual(path.read_bytes(), b"test")
            self.assertEqual(values, [100])

    def test_invalid_or_cancelled_download_preserves_old_file(self):
        _, choices = self.release()
        asset, = choices.values()

        def cancel(_):
            raise InterruptedError()

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/self.name
            path.write_bytes(b"old")
            for data in (b"te", b"bad!", b"extra", b"test"):
                with patch.object(updates, "read_url", return_value=Response(data)):
                    with self.assertRaises((ValueError, InterruptedError)):
                        updates.download(asset, root, cancel if data == b"test" else lambda x: None)
                self.assertEqual(list(root.iterdir()), [path])
                self.assertEqual(path.read_bytes(), b"old")
