"""Plans run as background jobs, so no request stays open while one runs.

A plan can take minutes (a slow OpenStreetMap lookup, or the agents on a model),
longer than proxies such as Cloudflare's allow a request to last (100 s). So
POST /api/plan only starts a job and returns its id; the page polls
GET /api/plan/{id} until the plan is done.

Three queues: "fast" plans (rules, replay, demo data) and "hosted" plans (agent
mode, mostly waiting on the model API) run a few at a time; "local" plans (Qwen on
this machine) one at a time. Finished jobs are kept for 15 minutes; ids are
random, so one visitor can't read another's plan.

Each job carries a progress Tracker (trailscout/progress.py): the stage the plan is at,
for the page to show, and a stop flag. stop() ends a waiting job at once and a running
one at its next stage, as "stopped".

Usage:
    queue = JobQueue()
    job = queue.submit("fast", lambda: {"answer": 42})
    queue.get(job.id).status   # queued | running | done | error | stopped
    queue.stop(job.id)
"""

from __future__ import annotations

import logging
import secrets
import threading
import time
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from ..progress import Stopped, Tracker, tracking

log = logging.getLogger("trailscout.web")

WORKERS = {"fast": 4, "hosted": 2, "local": 1}
MAX_WAITING = {"fast": 20, "hosted": 8, "local": 3}
KEEP_S = 15 * 60
MAX_JOBS = 500


class Busy(Exception):
    """Too many plans are already waiting in that queue."""


@dataclass
class Job:
    id: str
    kind: str
    created: float
    status: str = "queued"
    result: dict | None = None
    error: str | None = None
    finished: float | None = None
    tracker: Tracker = field(default_factory=Tracker)


class JobQueue:
    def __init__(self, workers: dict[str, int] | None = None, max_waiting: dict[str, int] | None = None):
        workers = workers or WORKERS
        self.max_waiting = max_waiting or MAX_WAITING
        self._pools = {kind: ThreadPoolExecutor(n, thread_name_prefix=f"plan-{kind}") for kind, n in workers.items()}
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def submit(self, kind: str, work: Callable[[], dict]) -> Job:
        with self._lock:
            self._prune()
            waiting = sum(1 for j in self._jobs.values() if j.kind == kind and j.status == "queued")
            if waiting >= self.max_waiting[kind]:
                raise Busy(kind)
            job = Job(id=secrets.token_urlsafe(12), kind=kind, created=time.time())
            self._jobs[job.id] = job
        self._pools[kind].submit(self._run, job, work)
        return job

    def _run(self, job: Job, work: Callable[[], dict]) -> None:
        with self._lock:
            if job.status == "stopped":        # stopped while it waited
                return
            job.status = "running"
        try:
            with tracking(job.tracker):
                job.result = work()
            job.status = "done"
        except Stopped:
            log.info("plan %s stopped", job.id)
            job.status = "stopped"
        except Exception as e:
            # The error's type and where it happened, not its message: a message can quote
            # what the visitor typed, and the log keeps none of that.
            where = "".join(traceback.format_list(traceback.extract_tb(e.__traceback__)[-8:]))
            log.error("plan %s failed: %s\n%s", job.id, type(e).__name__, where.rstrip())
            job.error = "Something went wrong while planning. Please try again."
            job.status = "error"
        finally:
            job.finished = time.time()

    def stop(self, job_id: str) -> Job | None:
        """Stop a job: a waiting one at once, a running one at its next stage."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status not in ("queued", "running"):
                return job
            job.tracker.stop.set()
            if job.status == "queued":
                job.status, job.finished = "stopped", time.time()
            return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def position(self, job: Job) -> int:
        """How many plans in the same queue are waiting ahead of this one."""
        with self._lock:
            return sum(1 for j in self._jobs.values()
                       if j.kind == job.kind and j.status == "queued" and j.created < job.created)

    def _prune(self) -> None:
        now = time.time()
        for jid in [jid for jid, j in self._jobs.items() if j.finished and now - j.finished > KEEP_S]:
            del self._jobs[jid]
        done = sorted((j for j in self._jobs.values() if j.finished), key=lambda j: j.finished)
        while len(self._jobs) > MAX_JOBS and done:
            del self._jobs[done.pop(0).id]
