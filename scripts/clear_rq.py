from redis import Redis
from rq import Queue
from rq.job import Job
import os
r = Redis.from_url(os.environ.get('REDIS_URL'))
q = Queue('default', connection=r)
print('Queue job ids:', q.job_ids)
removed = []
for jid in list(q.job_ids):
    try:
        job = Job.fetch(jid, connection=r)
        print('Job', jid, 'func_name=', job.func_name)
        if job.func_name and 'workers.tasks.ingest_batch' in job.func_name:
            print('Removing job', jid)
            try:
                job.cancel()
            except Exception as e:
                print('cancel failed', e)
            try:
                job.delete()
                removed.append(jid)
                print('deleted', jid)
            except Exception as e:
                print('delete failed', e)
    except Exception as e:
        print('Could not fetch job', jid, e)
print('Removed jobs:', removed)
# also clear failed list
from rq.registry import FailedJobRegistry
reg = FailedJobRegistry('default', connection=r)
print('Failed jobs:', reg.get_job_ids())
for jid in reg.get_job_ids():
    try:
        reg.remove(jid)
        print('removed failed', jid)
    except Exception as e:
        print('failed to remove failed', jid, e)
