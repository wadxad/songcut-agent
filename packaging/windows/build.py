"""Build online and offline Windows x64 installers from pinned public files."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import hashlib
import os
import subprocess
import sys
import tomllib
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT/"dist"
VERSION = tomllib.loads((ROOT/"pyproject.toml").read_text("utf8"))["project"]["version"]
PYTHON = ("https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip",
          "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3")
PIP = ("https://files.pythonhosted.org/packages/44/3c/d717024885424591d5376220b5e836c2d5293ce2011523c9de23ff7bf068/pip-25.3-py3-none-any.whl",
       "9655943313a94722b7774661c21049070f6bbb0a1516bf02f7c8d5d9201514cd")


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def archive(name, source):
    path=OUT/name
    url,expected=source
    if not path.exists() or digest(path)!=expected:
        with urlopen(url,timeout=120) as stream:
            path.write_bytes(stream.read())
    if digest(path)!=expected:
        raise ValueError("Unexpected checksum for "+name)
    return ZipFile(path)


def offline_archive(cache, models):
    from songcut_desktop import align_assets
    from setup_runtime import Sources, entries_from_lock, fetch
    from setup_runtime import whisper_model
    model = whisper_model(models)
    sources = Sources()
    cache.mkdir(parents=True, exist_ok=True)
    archive_path = OUT/"offline.zip"
    with ZipFile(archive_path,"w") as out:
        out.write(model, "whisper/"+model.name)
        for name in align_assets.FILES:
            path = align_assets.ensure(models/"align", name, True, lambda _: None)
            out.write(path, "align/"+name)
        with ThreadPoolExecutor(max_workers=6) as pool:
            for wheel in pool.map(lambda entry: fetch(entry, cache, sources=sources), entries_from_lock()):
                out.write(wheel, "wheels/"+wheel.name)
    return archive_path


def model_archive(models):
    from songcut_agent.scan import install
    archive_path = OUT/"models.zip"
    with ZipFile(archive_path,"w",ZIP_DEFLATED,compresslevel=6) as out:
        for device in ("ina","cpu"):
            path = install(device, models)
            out.write(path, path.relative_to(models).as_posix())
    return archive_path


def build():
    if sys.platform!="win32":
        raise SystemExit("Build on Windows x64 with .NET Framework 4.8 and the desktop extra.")
    os.environ["QT_QPA_PLATFORM"]="offscreen"
    from PySide6.QtWidgets import QApplication
    from songcut_desktop.design import logo
    from songcut_desktop import __version__
    if __version__ != VERSION:
        raise ValueError("Desktop and pyproject versions differ")
    parser = argparse.ArgumentParser()
    parser.add_argument("--wheels", type=Path, default=OUT/"wheels")
    parser.add_argument("--models", type=Path, default=OUT/"models")
    args = parser.parse_args()
    app=QApplication([])
    OUT.mkdir(exist_ok=True)
    icon=OUT/"Songcut.ico"
    if not logo().save(str(icon),"ICO"):
        raise RuntimeError("Icon export failed")
    compiler=Path(os.environ["WINDIR"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    stub=OUT/"SongcutAgent.exe"
    subprocess.run([str(compiler),"/nologo","/target:winexe","/platform:x64","/optimize+","/codepage:65001",
                    "/reference:System.Windows.Forms.dll","/win32icon:"+str(icon),
                    "/out:"+str(stub),str(HERE/"Start.cs")],check=True)
    bundle=OUT/"payload.zip"
    with ZipFile(bundle,"w",ZIP_DEFLATED,compresslevel=6) as out:
        with archive("embed.zip",PYTHON) as source:
            for name in source.namelist():
                if name!="python312._pth":
                    out.writestr(name,source.read(name))
        out.writestr("python312._pth","python312.zip\n.\napp\nLib/site-packages\ntools\nimport site\n")
        with archive("pip.whl",PIP) as source:
            for name in source.namelist():
                out.writestr("tools/"+name,source.read(name))
        # Explicit asset allowlist. Never include project art or screenshots.
        files=subprocess.check_output(["git","ls-files","-z","src/songcut_agent","src/songcut_desktop"],
                                      cwd=ROOT).decode().split("\0")
        for path in files:
            if path.endswith(".py") or path in ("src/songcut_desktop/assets/down.svg",
                                                "src/songcut_desktop/assets/lbpcascade_animeface.xml"):
                out.write(ROOT/path,"app/"+path.removeprefix("src/"))
        for name in ("setup_runtime.py","maintenance.py","wheels.lock","THIRD_PARTY.md","INA-LICENSE.txt","WHISPER-LICENSE.txt"):
            out.write(HERE/name,name)
        out.write(ROOT/"LICENSE","Songcut-LICENSE.txt")
        out.write(icon,"Songcut.ico")
    offline = offline_archive(args.wheels, args.models)
    models = model_archive(args.models)
    sums = []
    for edition in ("Online","Offline"):
        target=compile_exe(edition, bundle, icon, offline, models)
        sums.append(f"{digest(target)}  {target.name}\n")
        print(target, target.stat().st_size)
    (OUT/"SHA256SUMS.txt").write_text("".join(sums),"ascii")


def compile_exe(edition, bundle, icon, offline, models):
    tag=VERSION+"-"+digest(bundle)[:10]
    config=OUT/"Version.cs"
    config.write_text(f'[assembly:System.Reflection.AssemblyVersion("{VERSION}.0")]\n'
                      f'static class Build {{ public const string Tag="{tag}", Version="{VERSION}"; }}\n',"ascii")
    compiler=Path(os.environ["WINDIR"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    target=OUT/f"Songcut-Agent-{VERSION}-win-x64-{edition}.exe"
    extra = ["/define:OFFLINE","/resource:"+str(offline)+",offline.zip"] if edition=="Offline" else []
    subprocess.run([str(compiler),"/nologo","/target:winexe","/platform:x64","/optimize+","/codepage:65001",
                    "/reference:System.Windows.Forms.dll","/reference:System.Drawing.dll",
                    "/reference:System.IO.Compression.dll","/reference:System.IO.Compression.FileSystem.dll",
                    "/win32icon:"+str(icon),"/resource:"+str(icon)+",Songcut.ico","/resource:"+str(bundle)+",payload.zip",
                    "/resource:"+str(OUT/"SongcutAgent.exe")+",starter.exe",
                    "/resource:"+str(models)+",models.zip",
                    *extra,"/out:"+str(target),str(config),str(HERE/"Launcher.cs")],check=True)
    return target


if __name__=="__main__":
    build()
