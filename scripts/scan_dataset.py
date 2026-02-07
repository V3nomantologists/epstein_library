"""Utility to run Phase 1 scan locally without queue dependency."""
import sys
from pathlib import Path
# Ensure project root is on sys.path so `workers` can be imported when running this script directly
sys.path.append(str(Path(__file__).resolve().parents[1]))
from workers import tasks
import argparse

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--path', default='data/raw/DataSet 10', help='Root path to scan (note space in "DataSet 10")')
    p.add_argument('--batch-size', type=int, default=1000)
    p.add_argument('--exts', default='pdf', help='Comma-separated list of extensions to scan (e.g. pdf,txt)')
    args = p.parse_args()

    # Convert exts to list of dot-prefixed lowercase extensions
    exts = [f'.{e.strip().lower()}' for e in args.exts.split(',') if e.strip()]

    # Provide helpful feedback if the default path doesn't exist
    root = Path(args.path)
    if not root.exists():
        print(f"Scan path {args.path} does not exist")
        # List available top-level raw directories to help the user
        raw_root = Path('data/raw')
        if raw_root.exists():
            print('Available raw subdirectories:')
            for child in sorted([c.name for c in raw_root.iterdir() if c.is_dir()]):
                print(' -', child)
        else:
            print('No data/raw directory found.')
        raise SystemExit(1)

    tasks.scan_and_populate(args.path, args.batch_size, exts)
