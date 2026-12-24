"""Wait for a batch in one MCP call without generating per-helper progress steps."""
import time

from remote_mcp.ssh_pool import current_cancel_token, RequestCancelledError
from .archive import Detached


def wait_batch(jobs, project, ids, wait_seconds=45):
    deadline = time.monotonic() + wait_seconds
    token = current_cancel_token()
    pending = set(ids)
    results = {}
    while pending:
        if token and token.is_cancelled():
            raise RequestCancelledError("Wait cancelled")
        with jobs.finished:
            generation = jobs.generation
        for tid in list(pending):
            try:
                row = project.status(tid)
            except Detached:
                row = dict(state="detached")
            if row["state"] in ("starting", "running"):
                continue
            # Do not repeat an automatic peer reply as the explicitly assigned work.
            if row.get("wakeSeq") and row.get("lastTask"):
                row = dict(row["lastTask"], state="completed")
            answer = row.get("answer", "")
            item = dict(id=tid, state=row["state"])
            if answer:
                item["answer"] = answer[:2000]
                if len(answer) > 2000:
                    item["nextOffset"] = 2000
            if row.get("wakeSeq"):
                item["wakeSeq"] = row["wakeSeq"]
            results[tid] = item
            pending.remove(tid)
        left = deadline - time.monotonic()
        if not pending or left <= 0:
            break
        # Local jobs notify immediately. Periodic checks handle cancellation,
        # archival and jobs owned by another supervisor window.
        with jobs.finished:
            jobs.finished.wait_for(lambda: jobs.generation != generation or jobs.closing,
                                   timeout=min(left, 1))
            if jobs.closing:
                break
    return dict(results=[results[k] for k in ids if k in results],
                pending=[k for k in ids if k in pending])
