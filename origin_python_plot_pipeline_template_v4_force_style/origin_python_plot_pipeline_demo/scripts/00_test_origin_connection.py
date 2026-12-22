"""
00_test_origin_connection.py

Run this first on Windows:

    python scripts/00_test_origin_connection.py

It only checks whether external Python can create and save a minimal Origin project.
"""

from pathlib import Path
import sys
import traceback

BASE = Path(__file__).resolve().parents[1]
OUT = BASE / "origin_projects"
OUT.mkdir(exist_ok=True)

try:
    import originpro as op
except ImportError:
    print("originpro is not installed. Run: pip install originpro")
    raise


def origin_shutdown_exception_hook(exctype, value, tb):
    try:
        if op and op.oext:
            op.exit()
    finally:
        sys.__excepthook__(exctype, value, tb)


if op and op.oext:
    sys.excepthook = origin_shutdown_exception_hook
    op.set_show(True)

try:
    op.new()
    wks = op.new_sheet("w")
    wks.from_list(0, [1, 2, 3, 4, 5], lname="X", axis="X")
    wks.from_list(1, [1, 4, 9, 16, 25], lname="Y", axis="Y")

    gr = op.new_graph(template="line")
    gl = gr[0]
    gl.add_plot(wks, coly="B", colx="A", type=200)
    gl.rescale()

    opju = OUT / "origin_connection_test.opju"
    png = OUT / "origin_connection_test.png"

    op.save(str(opju))
    gr.save_fig(str(png), width=800)

    print(f"Saved test project: {opju}")
    print(f"Saved test figure: {png}")

finally:
    if op and op.oext:
        op.exit()
