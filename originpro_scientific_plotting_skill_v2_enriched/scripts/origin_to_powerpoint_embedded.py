from pathlib import Path
import argparse
import sys
import time

import originpro as op
import win32com.client as win32

PP_LAYOUT_BLANK = 12
PP_PASTE_OLE_OBJECT = 10


def get_origin_graph_pages():
    graphs = []
    try:
        pages = op.graph_list("p", True)
        if pages:
            graphs.extend(pages)
            print(f"[INFO] op.graph_list('p', True) found {len(pages)} graph(s).")
    except Exception as exc:
        print(f"[WARN] op.graph_list('p', True) failed: {exc}")

    if not graphs:
        try:
            pages = list(op.pages("g"))
            if pages:
                graphs.extend(pages)
                print(f"[INFO] op.pages('g') found {len(pages)} graph(s).")
        except Exception as exc:
            print(f"[WARN] op.pages('g') failed: {exc}")

    if not graphs:
        for name in ["Graph1", "Graph2", "G1"]:
            try:
                g = op.find_graph(name)
                if g:
                    graphs.append(g)
                    print(f"[INFO] op.find_graph('{name}') succeeded.")
                    break
            except Exception as exc:
                print(f"[WARN] op.find_graph('{name}') failed: {exc}")

    unique = []
    seen = set()
    for g in graphs:
        name = getattr(g, "name", None)
        if name and name not in seen:
            unique.append(g)
            seen.add(name)
    return unique


def fit_shape_to_slide(shape, slide_width, slide_height, margin=36):
    shape.LockAspectRatio = True
    shape.Width = slide_width - 2 * margin
    if shape.Height > slide_height - 2 * margin:
        shape.Height = slide_height - 2 * margin
    shape.Left = (slide_width - shape.Width) / 2
    shape.Top = (slide_height - shape.Height) / 2


def export_embedded_pptx(opju_path: Path, pptx_output: Path, margin=36):
    if not opju_path.exists():
        raise FileNotFoundError(f"Origin project not found: {opju_path}")

    op.set_show(True)
    op.open(str(opju_path))
    time.sleep(1)
    graphs = get_origin_graph_pages()
    if not graphs:
        raise RuntimeError("No Origin graph pages found in the OPJU file.")

    ppt_app = win32.Dispatch("PowerPoint.Application")
    ppt_app.Visible = True
    ppt = ppt_app.Presentations.Add()
    slide_width = ppt.PageSetup.SlideWidth
    slide_height = ppt.PageSetup.SlideHeight

    for i, graph in enumerate(graphs, start=1):
        try:
            graph.activate()
        except Exception:
            op.lt_exec(f"win -a {graph.name}")
        time.sleep(0.5)
        op.lt_exec(f"clipboard {graph.name}")
        time.sleep(0.8)
        slide = ppt.Slides.Add(i, PP_LAYOUT_BLANK)
        pasted = slide.Shapes.PasteSpecial(DataType=PP_PASTE_OLE_OBJECT)
        shape = pasted.Item(1)
        fit_shape_to_slide(shape, slide_width, slide_height, margin=margin)

    pptx_output.parent.mkdir(parents=True, exist_ok=True)
    ppt.SaveAs(str(pptx_output))
    print(f"[DONE] {pptx_output}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--opju", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--margin", type=float, default=36)
    args = parser.parse_args()
    try:
        export_embedded_pptx(Path(args.opju).resolve(), Path(args.out).resolve(), margin=args.margin)
    except Exception as exc:
        print("[FAILED]")
        print(str(exc))
        sys.exit(1)


if __name__ == "__main__":
    main()
