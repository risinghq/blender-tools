"""Batches of work spread over fleet hosts, each host taking the next batch
when it finishes one. Plain Python, no bpy.

A host that fails a batch, or cannot start, does no more: the batch goes
back to the front of the queue for the hosts still working.
"""

import math
import threading
import time
from collections import deque

from .runner import RemoteError

BATCHES_PER_HOST = 4


def split(first, last, hosts, size=None):
    """Frames first to last as (first, last) batches of size frames, by
    default sized for BATCHES_PER_HOST batches on each host, so a slow host
    holds the rest up by a small share."""
    count = last - first + 1
    size = size or math.ceil(count / (BATCHES_PER_HOST * hosts))
    return [(a, min(a + size - 1, last)) for a in range(first, last + 1, size)]


class _Queue:
    def __init__(self, batches):
        self.todo = deque(batches)
        self.running = 0
        self.done = 0
        self.total = len(batches)
        self.lock = threading.Condition()

    def take(self):
        """The next batch, or None once none is left or running."""
        with self.lock:
            while not self.todo and self.running:
                self.lock.wait()
            if not self.todo:
                return None
            self.running += 1
            return self.todo.popleft()

    def finish(self, batch, ok):
        with self.lock:
            self.running -= 1
            if ok:
                self.done += 1
            else:
                self.todo.appendleft(batch)
            self.lock.notify_all()
            return self.done


def run(hosts, batches, open_host, work, log=print):
    """Run each batch through work(session, batch) on one of hosts, where
    open_host(host) is a context manager giving the host's session.

    Both raise RemoteError for a failure. Returns, per host, the batches it
    did, its seconds of work and its failure or None. Raises RemoteError
    when batches are left after every host has stopped."""
    queue = _Queue(batches)
    stats = {host: {"batches": [], "seconds": 0.0, "failed": None} for host in hosts}

    def serve(host):
        record = stats[host]
        try:
            with open_host(host) as session:
                while (batch := queue.take()) is not None:
                    started = time.monotonic()
                    try:
                        work(session, batch)
                    except BaseException:
                        queue.finish(batch, False)
                        raise
                    seconds = time.monotonic() - started
                    done = queue.finish(batch, True)
                    record["batches"].append(list(batch))
                    record["seconds"] = round(record["seconds"] + seconds, 1)
                    log(f"{host}: {_name(batch)} in {seconds:.0f} s ({done}/{queue.total})")
        except RemoteError as e:
            record["failed"] = str(e)
            log(f"{host}: stopped: {str(e).splitlines()[0]}")

    threads = [threading.Thread(target=serve, args=(host,)) for host in hosts]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if queue.todo:
        failures = "\n".join(f"{h}: {r['failed']}" for h, r in stats.items() if r["failed"])
        left = ", ".join(_name(b) for b in queue.todo)
        raise RemoteError(f"every host stopped with {left} left:\n{failures}")
    return stats


def _name(batch):
    first, last = batch
    return f"frame {first}" if first == last else f"frames {first}-{last}"
