"""Probe Origin's embedded Python. Run this INSIDE Origin."""
import os
import platform
import sys
from pathlib import Path

OUT = Path(__file__).with_name("_origin_probe.txt")

L = []
L.append("ORIGIN EMBEDDED PYTHON PROBE")
L.append(f"executable : {sys.executable}")
L.append(f"version    : {sys.version.splitlines()[0]}")
L.append(f"platform   : {platform.platform()}")
L.append(f"prefix     : {sys.prefix}")
L.append("")
L.append("packages:")
for mod in ("originpro", "numpy", "pandas", "matplotlib", "scipy", "openpyxl"):
    try:
        m = __import__(mod)
        L.append(f"  OK    {mod:<12s} {getattr(m, '__version__', '?')}")
    except Exception as exc:
        L.append(f"  FAIL  {mod:<12s} {type(exc).__name__}: {exc}")

L.append("")
try:
    import originpro as op
    L.append(f"originpro external mode (op.oext) = {op.oext}")
except Exception as exc:
    L.append(f"op.oext unavailable: {exc}")

uf = Path(os.path.expanduser(r"~\Documents\OriginLab\User Files"))
L.append("")
L.append(f"user files : {uf}   exists={uf.exists()}")
if uf.exists():
    for p in sorted(uf.glob("*.otpu")):
        L.append(f"  template : {p.name}")

txt = "\n".join(L)
try:
    OUT.write_text(txt, encoding="utf-8")
    txt += f"\n\n[written to {OUT}]"
except Exception as exc:
    txt += f"\n\n[could not write report file: {exc}]"
print(txt)
