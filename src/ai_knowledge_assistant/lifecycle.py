"""Reader actions and worker recovery share one report lifecycle policy."""
from fastapi import HTTPException


def retains_work(status, decision):
    return status in ("failed", "partial", "cancelled") and decision != "cancelled"


def available_actions(report):
    if report["status"] == "awaiting_approval":
        return ["approve", "cancel"]
    if report["status"] in ("queued", "running"):
        return [] if report["cancel_requested"] else ["cancel"]
    if retains_work(report["status"], report["decision"]):
        return ["retry"]
    return []


def transition(cursor, report_id, action, attempt):
    # Hold the row lock from policy evaluation through the update. A browser
    # can present stale actions after another tab or the worker makes progress.
    cursor.execute("""
        SELECT id, status, decision, attempt, cancel_requested,
               checkpoint IS NOT NULL AS has_checkpoint
        FROM research_reports WHERE id = %s FOR UPDATE
    """, (report_id,))
    report = cursor.fetchone()
    if not report:
        raise HTTPException(404, "Report not found.")
    allowed = action in available_actions(report)
    current = report["attempt"]
    if action == "retry":
        if attempt < current:
            return {key: report[key] for key in ("id", "status", "attempt")}
        if not allowed or attempt != current:
            raise HTTPException(409, "This report cannot be retried.")
        cursor.execute("""
            UPDATE research_reports SET status = 'queued', stage = 'Queued',
                attempt = attempt + 1, cancel_requested = false, diagnostic = NULL
            WHERE id = %s RETURNING id, status, attempt
        """, (report_id,))
        return cursor.fetchone()

    approved = action == "approve"
    decision = "approved" if approved else "cancelled"
    waiting = report["status"] == "awaiting_approval"
    same_attempt = attempt == current or (
        attempt is None and current == 0 and report["decision"] is None
    )
    if waiting and allowed and report["has_checkpoint"] and attempt is None:
        cursor.execute("""
            UPDATE research_reports SET decision = %s, status = %s, stage = %s,
                checkpoint = CASE WHEN %s THEN checkpoint END
            WHERE id = %s RETURNING id, status, decision, attempt
        """, (decision, "queued" if approved else "cancelled",
              "Approved" if approved else "Cancelled", approved, report_id))
        return cursor.fetchone()
    if not approved and same_attempt and allowed and not waiting:
        cursor.execute("""
            UPDATE research_reports SET cancel_requested = true,
                diagnostic = CASE WHEN status = 'queued' THEN
                    'Cancelled while queued. Retry unfinished work. Request ID: ' || request_id
                    ELSE diagnostic END,
                status = CASE WHEN status = 'queued' THEN 'cancelled' ELSE status END
            WHERE id = %s RETURNING id, status, decision, attempt
        """, (report_id,))
        return cursor.fetchone()
    if report["decision"] == decision or (
        not approved and same_attempt and report["cancel_requested"]
    ):
        return {key: report[key] for key in ("id", "status", "decision", "attempt")}
    raise HTTPException(409, "This report is no longer waiting for that decision.")
