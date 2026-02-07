"""RQ worker process starter (imports tasks so functions are registered)."""

import os
from redis import Redis
from rq import Queue, SimpleWorker


# Allow worker queues to be configured via WORKER_QUEUES env var (comma separated)
listen = os.environ.get("WORKER_QUEUES", "default")

# Prefer a single REDIS_URL, with a safe default for local dev
redis_url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
redis_conn = Redis.from_url(redis_url)


if __name__ == "__main__":
    print(f"[WORKER] Starting RQ SimpleWorker for queues: {listen} (Redis URL: {redis_url})")
    queues = [Queue(name=q, connection=redis_conn) for q in listen.split(",")]
    print(f"[WORKER] Registered queues: {[q.name for q in queues]}")
    # Pass the explicit connection-bound queues into SimpleWorker
    worker = SimpleWorker(queues, connection=redis_conn)
    worker.work()
