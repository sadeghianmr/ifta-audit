import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from ifta_audit.config import load_settings
from ifta_audit.storage import get_store


def main() -> None:
    parser = argparse.ArgumentParser(description="IFTA evidence pipeline")
    parser.add_argument("--mode", choices=["local", "aws"], default=None)
    args = parser.parse_args()

    settings = load_settings(args.mode)
    store = get_store(settings)
    raw = store.list_keys("raw/")
    print(f"mode={settings.mode}  raw documents: {len(raw)}")
    for key in raw:
        print(" ", key)


if __name__ == "__main__":
    main()
