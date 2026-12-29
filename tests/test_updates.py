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
    def test_public_release_when_rate_limited(self):
        name = "Songcut-Agent-2.0.0-win-x64-Online.exe"
        checksum = hashlib.sha256(b"test").hexdigest()
        page = Response()
        page.geturl = lambda: updates.RELEASES+"/tag/v2.0.0"
        sums = Response(f"{checksum}  {name}\r\n".encode())
        data = Response(b"test")
        data.getheader = lambda key: "4"
        with patch.object(updates, "__version__", "1.20.0"), patch.object(
                updates, "read_url", side_effect=[OSError("403"), page, sums, data]):
            version, choices = updates.latest()
            self.assertEqual(version, "2.0.0")
            asset, = choices.values()
            with TemporaryDirectory() as tmp:
                path = updates.download(asset, Path(tmp), lambda pct: None)
                self.assertEqual(path.read_bytes(), b"test")

    def test_unrelated_redirect_is_rejected(self):
        with patch.object(updates, "read_url", side_effect=[OSError("403"), Response()]):
            with self.assertRaises(ValueError):
                updates.latest()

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
