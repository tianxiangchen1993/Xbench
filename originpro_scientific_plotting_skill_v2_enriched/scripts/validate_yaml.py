from pathlib import Path
import sys

try:
    import yaml
except ImportError:
    print("Missing dependency: pyyaml. Install with: python -m pip install pyyaml")
    sys.exit(1)

root = Path(__file__).resolve().parents[1]
failed = []

for path in sorted(root.rglob("*.yaml")):
    try:
        yaml.safe_load(path.read_text(encoding="utf-8"))
        print(f"OK: {path.relative_to(root)}")
    except Exception as exc:
        failed.append((str(path), str(exc)))
        print(f"FAIL: {path.relative_to(root)} -> {exc}")

if failed:
    sys.exit(1)

print("All YAML files parsed successfully.")
