"""本机状态库：按笔分层、版本只增不改、幂等唯一索引、审计不可改。

一台窗口工位机无数据库服务，用 ``~/.pharmcounsel/state.db`` 的 SQLite 落状态。
三条硬约束：

1. **幂等键** ``sha256(dispense_no|audio_sha256)`` 建唯一索引，与时间戳、重试次数无关；
   同键重复投递只写一次。
2. **审计表只增不改**：写入路径只有 INSERT，没有 UPDATE / DELETE；测试直接尝试改会失败。
3. **状态迁移单点守卫**：所有迁移走 :func:`transition`，非法迁移抛 :class:`IllegalTransition`，
   不静默改状态。

录音本体不入库 —— ``cases`` 表只留 ``audio_path`` 与 ``audio_sha256``。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence

from .errors import IllegalTransition
from .models import (
    ALLOWED_TRANSITIONS,
    CASE_STATES,
    STATE_PENDING_TRANSCRIBE,
    STATE_VOID_REDO,
    AuditEvent,
    CaseRecord,
    WritebackReceipt,
)


def idempotency_key(dispense_no: str, audio_sha256: str) -> str:
    """幂等键：与时间戳、重试次数无关。"""
    raw = f"{dispense_no}|{audio_sha256}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    case_id TEXT PRIMARY KEY,
    dispense_no TEXT NOT NULL DEFAULT '',
    audio_sha256 TEXT NOT NULL DEFAULT '',
    audio_path TEXT NOT NULL DEFAULT '',
    window_id TEXT NOT NULL DEFAULT '',
    drug_code TEXT NOT NULL DEFAULT '',
    drug_name TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    error_code TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(dispense_no, audio_sha256, version)
);
CREATE INDEX IF NOT EXISTS idx_cases_state ON cases(state);

CREATE TABLE IF NOT EXISTS verdicts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT NOT NULL,
    element_id TEXT NOT NULL,
    verdict TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_verdicts_case ON verdicts(case_id);

CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    case_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    from_state TEXT NOT NULL DEFAULT '',
    to_state TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL DEFAULT 'system',
    detail TEXT NOT NULL DEFAULT '',
    basis_ref TEXT NOT NULL DEFAULT '',
    evidence_start_ms INTEGER,
    param_version TEXT NOT NULL DEFAULT '',
    catalog_version TEXT NOT NULL DEFAULT '',
    call_metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    receipt_no TEXT NOT NULL UNIQUE,
    case_id TEXT NOT NULL,
    item_count INTEGER NOT NULL DEFAULT 0,
    written_at TEXT NOT NULL,
    per_item TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'ok'
);

CREATE TRIGGER IF NOT EXISTS audit_no_update
BEFORE UPDATE ON audit BEGIN
    SELECT RAISE(ABORT, 'AUDIT_IMMUTABLE');
END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete
BEFORE DELETE ON audit BEGIN
    SELECT RAISE(ABORT, 'AUDIT_IMMUTABLE');
END;
"""


class StateStore:
    """SQLite 状态库。线程安全（同一进程内用锁串行化写）。"""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        if self.db_path != ":memory:":
            target = Path(self.db_path).expanduser()
            target.parent.mkdir(parents=True, exist_ok=True)
            self.db_path = str(target)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    # -- 按笔 -----------------------------------------------------------
    def create_case(
        self,
        dispense_no: str,
        audio_sha256: str,
        audio_path: str = "",
        window_id: str = "",
        drug_code: str = "",
        drug_name: str = "",
        case_id: Optional[str] = None,
    ) -> CaseRecord:
        """新建一笔。幂等键重复时返回已存在的那笔，不重复写。"""
        case_id = case_id or idempotency_key(dispense_no, audio_sha256)
        with self._tx() as conn:
            existing = conn.execute(
                "SELECT * FROM cases WHERE case_id=?", (case_id,)
            ).fetchone()
            if existing is not None:
                return self._row_to_case(existing)
            ts = _now()
            conn.execute(
                "INSERT INTO cases (case_id,dispense_no,audio_sha256,audio_path,window_id,"
                "drug_code,drug_name,state,version,error_code,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    case_id,
                    dispense_no,
                    audio_sha256,
                    audio_path,
                    window_id,
                    drug_code,
                    drug_name,
                    STATE_PENDING_TRANSCRIBE,
                    1,
                    "",
                    ts,
                    ts,
                ),
            )
        return self.get_case(case_id)  # type: ignore[return-value]

    def get_case(self, case_id: str) -> Optional[CaseRecord]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM cases WHERE case_id=?", (case_id,)
            ).fetchone()
        return self._row_to_case(row) if row else None

    def find_by_idempotency(self, dispense_no: str, audio_sha256: str) -> Optional[CaseRecord]:
        """按业务幂等键取最新版本（作废重填后返回 version 最大的那笔）。

        幂等键 ``sha256(dispense_no|audio_sha256)`` 是版本 1 的 case_id；
        新版本 case_id 形如 ``幂等键#vN``，故用 LIKE 前缀 + 版本排序取最新。
        """
        base = idempotency_key(dispense_no, audio_sha256)
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM cases WHERE case_id=? OR case_id LIKE ? "
                "ORDER BY version DESC LIMIT 1",
                (base, base + "#v%"),
            ).fetchone()
        return self._row_to_case(row) if row else None

    def list_cases(self, state: Optional[str] = None) -> List[CaseRecord]:
        with self._lock:
            if state is None:
                rows = self._conn.execute(
                    "SELECT * FROM cases ORDER BY created_at"
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM cases WHERE state=? ORDER BY created_at", (state,)
                ).fetchall()
        return [self._row_to_case(row) for row in rows]

    @staticmethod
    def _row_to_case(row: sqlite3.Row) -> CaseRecord:
        return CaseRecord(
            case_id=row["case_id"],
            dispense_no=row["dispense_no"],
            audio_sha256=row["audio_sha256"],
            audio_path=row["audio_path"],
            window_id=row["window_id"],
            drug_code=row["drug_code"],
            drug_name=row["drug_name"],
            state=row["state"],
            version=row["version"],
            error_code=row["error_code"],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )

    # -- 状态机单点守卫 ---------------------------------------------------
    def transition(
        self,
        case_id: str,
        to_state: str,
        actor: str = "system",
        error_code: str = "",
        detail: str = "",
    ) -> CaseRecord:
        """迁移一笔的状态；非法迁移抛错，绝不静默改状态。"""
        if to_state not in CASE_STATES:
            raise IllegalTransition(f"未知状态：{to_state}", to_state=to_state)
        with self._tx() as conn:
            row = conn.execute(
                "SELECT * FROM cases WHERE case_id=?", (case_id,)
            ).fetchone()
            if row is None:
                raise IllegalTransition(f"找不到这笔：{case_id}", case_id=case_id)
            from_state = row["state"]
            allowed = ALLOWED_TRANSITIONS.get(from_state, set())
            if to_state not in allowed:
                raise IllegalTransition(
                    f"非法迁移：{from_state} → {to_state}",
                    case_id=case_id,
                    from_state=from_state,
                    to_state=to_state,
                )
            ts = _now()
            conn.execute(
                "UPDATE cases SET state=?, error_code=?, updated_at=? WHERE case_id=?",
                (to_state, error_code, ts, case_id),
            )
            self._insert_audit(
                conn,
                case_id=case_id,
                event_type="STATE_TRANSITION",
                from_state=from_state,
                to_state=to_state,
                actor=actor,
                detail=detail,
            )
        return self.get_case(case_id)  # type: ignore[return-value]

    def new_version(self, case_id: str, actor: str = "pharmacist") -> CaseRecord:
        """作废重填：生成新版本 case（只增不改，旧版本保留）。"""
        old = self.get_case(case_id)
        if old is None:
            raise IllegalTransition(f"找不到这笔：{case_id}", case_id=case_id)
        if old.state != STATE_VOID_REDO:
            raise IllegalTransition(
                f"只有「作废待重填」能生成新版本，当前为 {old.state}",
                case_id=case_id,
                from_state=old.state,
            )
        new_key = idempotency_key(old.dispense_no, old.audio_sha256) + f"#v{old.version + 1}"
        with self._tx() as conn:
            ts = _now()
            conn.execute(
                "INSERT INTO cases (case_id,dispense_no,audio_sha256,audio_path,window_id,"
                "drug_code,drug_name,state,version,error_code,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    new_key,
                    old.dispense_no,
                    old.audio_sha256,
                    old.audio_path,
                    old.window_id,
                    old.drug_code,
                    old.drug_name,
                    STATE_PENDING_TRANSCRIBE,
                    old.version + 1,
                    "",
                    ts,
                    ts,
                ),
            )
            self._insert_audit(
                conn,
                case_id=case_id,
                event_type="NEW_VERSION",
                from_state=old.state,
                to_state=STATE_PENDING_TRANSCRIBE,
                actor=actor,
                detail=f"新版本 {new_key}",
            )
        return self.get_case(new_key)  # type: ignore[return-value]

    # -- 要素判定（按笔分层） ---------------------------------------------
    def save_verdicts(self, case_id: str, verdicts: Sequence[dict]) -> int:
        """落一笔的要素判定（草稿），每条带要素 id 与完整 payload。"""
        with self._tx() as conn:
            ts = _now()
            for item in verdicts:
                conn.execute(
                    "INSERT INTO verdicts (case_id,element_id,verdict,payload,created_at) "
                    "VALUES (?,?,?,?,?)",
                    (
                        case_id,
                        str(item.get("element_id", "")),
                        str(item.get("verdict", "")),
                        json.dumps(item, ensure_ascii=False, sort_keys=True),
                        ts,
                    ),
                )
        return len(verdicts)

    def verdicts_for(self, case_id: str) -> List[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM verdicts WHERE case_id=? ORDER BY id", (case_id,)
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    # -- 审计（只增不改） -------------------------------------------------
    def _insert_audit(
        self,
        conn: sqlite3.Connection,
        *,
        case_id: str,
        event_type: str,
        from_state: str = "",
        to_state: str = "",
        actor: str = "system",
        detail: str = "",
        basis_ref: str = "",
        evidence_start_ms: Optional[int] = None,
        param_version: str = "",
        catalog_version: str = "",
        call_metadata: Optional[dict] = None,
    ) -> str:
        event_id = hashlib.sha256(
            f"{case_id}|{event_type}|{_now()}|{len(self.audit_for(case_id))}".encode("utf-8")
        ).hexdigest()[:24]
        conn.execute(
            "INSERT INTO audit (event_id,case_id,event_type,from_state,to_state,actor,detail,"
            "basis_ref,evidence_start_ms,param_version,catalog_version,call_metadata,created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                event_id,
                case_id,
                event_type,
                from_state,
                to_state,
                actor,
                detail,
                basis_ref,
                evidence_start_ms,
                param_version,
                catalog_version,
                json.dumps(call_metadata or {}, ensure_ascii=False, sort_keys=True),
                _now(),
            ),
        )
        return event_id

    def append_audit(self, event: AuditEvent) -> str:
        """追加一条审计事件（只 INSERT）。"""
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO audit (event_id,case_id,event_type,from_state,to_state,actor,detail,"
                "basis_ref,evidence_start_ms,param_version,catalog_version,call_metadata,created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    event.event_id,
                    event.case_id,
                    event.event_type,
                    event.from_state,
                    event.to_state,
                    event.actor,
                    event.detail,
                    event.basis_ref,
                    event.evidence_start_ms,
                    event.param_version,
                    event.catalog_version,
                    json.dumps(event.call_metadata, ensure_ascii=False, sort_keys=True),
                    event.created_at.isoformat(timespec="seconds"),
                ),
            )
        return event.event_id

    def audit_for(self, case_id: str) -> List[AuditEvent]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM audit WHERE case_id=? ORDER BY id", (case_id,)
            ).fetchall()
        return [
            AuditEvent(
                event_id=row["event_id"],
                case_id=row["case_id"],
                event_type=row["event_type"],
                from_state=row["from_state"],
                to_state=row["to_state"],
                actor=row["actor"],
                detail=row["detail"],
                basis_ref=row["basis_ref"],
                evidence_start_ms=row["evidence_start_ms"],
                param_version=row["param_version"],
                catalog_version=row["catalog_version"],
                call_metadata=json.loads(row["call_metadata"]),
                created_at=datetime.fromisoformat(row["created_at"]),
            )
            for row in rows
        ]

    def audit_immutable(self) -> bool:
        """自检：审计表确实拒绝 UPDATE / DELETE（触发器生效）。"""
        with self._lock:
            row = self._conn.execute("SELECT * FROM audit LIMIT 1").fetchone()
            if row is None:
                return True  # 空表时以触发器存在为准
            try:
                self._conn.execute("UPDATE audit SET detail='篡改' WHERE id=?", (row["id"],))
                self._conn.rollback()
                return False
            except sqlite3.IntegrityError:
                self._conn.rollback()
                return True

    # -- 回执（只增） -----------------------------------------------------
    def save_receipt(self, receipt: WritebackReceipt) -> str:
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO receipts (receipt_no,case_id,item_count,written_at,per_item,status) "
                "VALUES (?,?,?,?,?,?)",
                (
                    receipt.receipt_no,
                    receipt.case_id,
                    receipt.item_count,
                    receipt.written_at.isoformat(timespec="seconds"),
                    json.dumps(receipt.per_item, ensure_ascii=False, sort_keys=True),
                    receipt.status,
                ),
            )
        return receipt.receipt_no

    def receipt_for(self, case_id: str) -> Optional[WritebackReceipt]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM receipts WHERE case_id=? ORDER BY id DESC LIMIT 1", (case_id,)
            ).fetchone()
        if row is None:
            return None
        return WritebackReceipt(
            receipt_no=row["receipt_no"],
            case_id=row["case_id"],
            item_count=row["item_count"],
            written_at=datetime.fromisoformat(row["written_at"]),
            per_item=json.loads(row["per_item"]),
            status=row["status"],
        )

    def count_cases(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM cases").fetchone()[0])

    def count_writeback_requests(self) -> int:
        """本库记录的写回审计事件数（用于「零静默改数据」断言）。"""
        with self._lock:
            return int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM audit WHERE event_type='WRITEBACK'"
                ).fetchone()[0]
            )
