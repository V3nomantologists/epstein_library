"""Utility to run Phase 2 processing locally without queue dependency."""
import sys
from pathlib import Path
# Ensure project root is on sys.path so `workers` can be imported when running this script directly
sys.path.append(str(Path(__file__).resolve().parents[1]))
from workers import tasks
import argparse

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--batch-size', type=int, default=1000)
    args = p.parse_args()
    tasks.process_pending_batch(args.batch_size)
