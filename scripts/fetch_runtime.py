"""Download a Windows (win-64) Python + Tk + Tesseract runtime from conda-forge and trim it.

Runs on Linux (or any OS) - nothing Windows-specific is executed.
Usage: python scripts/fetch_runtime.py build/runtime
"""
import asyncio
import glob
import os
import shutil
import sys

import pefile
from rattler import (BuildString, GenericVirtualPackage, PackageName, Subdir,
                     Version, install, solve)

SPECS = ["python 3.12.*", "tk", "tesseract", "pillow", "pytesseract", "python-mss"]
KEEP_LANGS = {"eng.traineddata", "osd.traineddata"}
ALWAYS_KEEP = {"ucrtbase.dll", "vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll",
               "concrt140.dll", "tcl86t.dll", "tk86t.dll", "zlib.dll", "ffi-8.dll", "libffi-8.dll"}


async def fetch(prefix):
    recs = await solve(
        sources=["conda-forge"],
        specs=SPECS,
        platforms=["win-64", "noarch"],
        virtual_packages=[GenericVirtualPackage(PackageName("__win"), Version("0"), BuildString("0"))],
    )
    for r in recs:
        print(f"  {r.name.normalized} {r.version}")
    await install(recs, target_prefix=prefix, platform=Subdir("win-64"),
                  execute_link_scripts=False, show_progress=False)


def trim(R):
    B = os.path.join(R, "Library", "bin")
    index = {}
    for d in (R, B, os.path.join(R, "DLLs")):
        for f in os.listdir(d):
            if f.lower().endswith(".dll"):
                index.setdefault(f.lower(), os.path.join(d, f))

    roots = [os.path.join(R, x) for x in ("python.exe", "pythonw.exe", "python3.dll")]
    roots += [os.path.join(B, x) for x in ("tesseract.exe", "tcl86t.dll", "tk86t.dll")]
    roots += glob.glob(os.path.join(R, "DLLs", "*.pyd"))
    roots += glob.glob(os.path.join(R, "Lib", "site-packages", "**", "*.pyd"), recursive=True)

    # Walk the DLL import graph so only DLLs that are actually loaded are kept
    need, stack = set(), list(roots)
    while stack:
        p = stack.pop()
        if p in need:
            continue
        need.add(p)
        try:
            pe = pefile.PE(p, fast_load=True)
            pe.parse_data_directories(directories=[
                pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"]])
        except Exception as e:
            print("  warn:", p, e)
            continue
        for attr in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT"):
            for entry in getattr(pe, attr, []):
                name = entry.dll.decode().lower()
                if name in index:
                    stack.append(index[name])

    for d in (R, B):
        for f in os.listdir(d):
            p, fl = os.path.join(d, f), f.lower()
            if fl.endswith((".exe", ".dll", ".pdb")) and p not in need \
                    and not fl.startswith("api-ms-win") and fl not in ALWAYS_KEEP:
                os.remove(p)
            elif d == B and fl.endswith((".pl", ".bat", ".py", ".cmd")):
                os.remove(p)

    tess = os.path.join(R, "share", "tessdata")
    for f in glob.glob(os.path.join(tess, "*.traineddata")):
        if os.path.basename(f) not in KEEP_LANGS:
            os.remove(f)

    junk = ["include", "libs", "Tools", "Scripts", "conda-meta", "etc/conda", "CACHEDIR.TAG",
            "Library/include", "Library/WebP", "Library/ssl", "Library/libexec",
            "Library/lib/cmake", "Library/lib/pkgconfig", "Library/share/man", "Library/share/doc",
            "Lib/test", "Lib/idlelib", "Lib/ensurepip", "Lib/lib2to3", "Lib/tkinter/test",
            "Lib/turtledemo", "share/man", "share/doc", "share/info"]
    for j in junk:
        p = os.path.join(R, j)
        if os.path.isdir(p):
            shutil.rmtree(p)
        elif os.path.exists(p):
            os.remove(p)
    for pat in ("Library/lib/*.lib", "Library/lib/*.sh", "Library/lib/*/*.sh", "**/*.pdb"):
        for f in glob.glob(os.path.join(R, pat), recursive=True):
            os.remove(f)
    for d in glob.glob(os.path.join(R, "**", "__pycache__"), recursive=True):
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    prefix = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "build/runtime")
    if os.path.exists(prefix):
        shutil.rmtree(prefix)
    print("Resolving and downloading Windows runtime from conda-forge...")
    asyncio.run(fetch(prefix))
    print("Trimming...")
    trim(prefix)
    size = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(prefix) for f in fs)
    print(f"Runtime ready at {prefix} ({size // 2**20} MB)")
