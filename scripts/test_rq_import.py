"""Minimal reproducible test that verifies RQ-importable callables in `workers` package."""
try:
    from workers.tasks import ingest_batch
    print('OK: imported ingest_batch from workers.tasks')
    print('Function repr:', ingest_batch)
except Exception as e:
    print('IMPORT FAILED:', e)

# Also print sys.path to verify Python path inside container
import sys
print('sys.path sample:', sys.path[:4])
