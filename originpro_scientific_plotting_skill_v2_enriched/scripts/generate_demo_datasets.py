from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "examples/demo_data"
OUT.mkdir(parents=True, exist_ok=True)

x = np.linspace(0.1, 30, 400)
for q in [15, 20, 25, 30]:
    pd.DataFrame({"x": x, "y": np.sin(x) * np.exp(-x/20)}).to_csv(OUT / f"demo-qmax{q}.gr", sep=" ", index=False, header=False)
    pd.DataFrame({"x": x, "y": np.sin(x) * np.exp(-x/10)}).to_csv(OUT / f"demo-qmax{q}.lorch.gr", sep=" ", index=False, header=False)
    Q = np.linspace(0.5, q, 300)
    pd.DataFrame({"x": Q, "y": np.sin(Q)}).to_csv(OUT / f"demo-qmax{q}.fq", sep=" ", index=False, header=False)
    pd.DataFrame({"x": Q, "y": 1 + 0.1*np.sin(Q)}).to_csv(OUT / f"demo-qmax{q}.sq", sep=" ", index=False, header=False)
    pd.DataFrame({"x": Q, "y": 100*np.exp(-Q/20)}).to_csv(OUT / f"demo-qmax{q}.iq", sep=" ", index=False, header=False)

print(OUT)
