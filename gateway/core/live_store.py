"""Persist B4 events locally and expose normalized copies to the TV3 outbox."""
from .storage import Storage


def tv3_state(state):
    return {
        "A_INPUT": "AINPUT",
        "B_ACTIVE": "BACTIVE",
        "COMPLETED": "DONE",
        "FAILED": "FAIL",
    }.get(state, state)


class LiveStorage(Storage):
    def __init__(self, local_path, shared_path):
        from gateway.bridge.protocol import sanitize_payload, utc_now_iso
        from gateway.db.sqlite_store import SQLiteStore

        super().__init__(local_path)
        self.shared = SQLiteStore(shared_path)
        self.sanitize_payload = sanitize_payload
        self.utc_now_iso = utc_now_iso

    def save_event(self, message):
        inserted = super().save_event(message)
        eid = message["event_id"]
        if self.shared.has_event_id(eid):
            return inserted

        normalized = self.sanitize_payload(message)
        data = normalized.get("data", {})
        state = tv3_state(data.get("state"))
        if state:
            data["state"] = state
        sid = normalized.get("session_id") or None
        if sid and state:
            previous = self.shared.get_session(sid) if state == "IDLE" else None
            if not previous or previous["status"] not in {"DONE", "FAIL"}:
                self.shared.upsert_session(
                    session_id=sid,
                    difficulty=previous["difficulty"] if previous else data.get("difficulty", 3),
                    status=state,
                    wrong_a=previous["wrong_a"] if previous else data.get("wrong_a", 0),
                    wrong_b=previous["wrong_b"] if previous else data.get("wrong_b", 0),
                    ended_at_utc=self.utc_now_iso() if state in {"DONE", "FAIL", "IDLE"} else None,
                )
        self.shared.insert_event(
            event_id=eid,
            session_id=sid,
            src=normalized["src"],
            event_type=normalized["type"],
            seq=normalized["seq"],
            t_ms=normalized.get("t_ms"),
            payload=normalized,
        )
        return inserted
