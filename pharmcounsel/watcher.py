"""投递目录监听：录音到达即处理、文件级去重、断点续跑。

常驻小工具不是「跑一次出一张表」：药师把录音丢进 ``inbox/<batch>/`` 就走
转写 → 判定 → 待核对。本模块只负责**投递层**的四件事：

1. 扫描投递目录里的音频（wav / mp3 / m4a）；
2. 文件级去重：按内容 sha256 记台账，同一段录音换个名字也不重复处理；
3. 用 :func:`~pharmcounsel.state.idempotency_key` 与状态库幂等键对齐，
   状态库里已有同一笔就跳过（与时间戳、重试次数无关）；
4. 断点续跑：台账落 JSON，进程重启后未处理的文件继续排队。

录音本体不入库、不进台账，只留路径与内容 sha256。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

from .state import StateStore, idempotency_key

#: 认得的音频扩展名
AUDIO_SUFFIXES = (".wav", ".mp3", ".m4a")
#: 台账默认文件名（放在投递目录根）
LEDGER_NAME = "delivery-ledger.json"
#: 从文件名猜发药单号的前缀（文件名不可靠，猜不到时留空，靠窗口弱匹配）
DISPENSE_PREFIX = "FY"


@dataclass
class Delivery:
    """一个投递文件。"""

    path: Path
    audio_sha256: str
    dispense_no: str = ""
    window_id: str = ""

    @property
    def relative(self) -> str:
        return str(self.path)


@dataclass
class DeliveryLedger:
    """文件级去重台账（落 JSON，可跨进程续跑）。"""

    path: Path
    processed: Dict[str, dict] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "DeliveryLedger":
        if not path.is_file():
            return cls(path=path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return cls(path=path)
        return cls(path=path, processed=dict(data.get("processed", {})))

    def has(self, audio_sha256: str) -> bool:
        return audio_sha256 in self.processed

    def mark(self, delivery: Delivery, case_id: str = "") -> None:
        self.processed[delivery.audio_sha256] = {
            "path": delivery.relative,
            "dispense_no": delivery.dispense_no,
            "case_id": case_id,
            "processed_at": datetime.now().isoformat(timespec="seconds"),
        }
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"processed": self.processed}
        self.path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )


def sha256_file(path: Path) -> str:
    """文件内容 sha256（去重与幂等键的锚点）。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def guess_dispense_no(path: Path) -> str:
    """从文件名猜发药单号；猜不到返回空串，交给窗口弱匹配。"""
    for part in path.stem.split("_"):
        if part.startswith(DISPENSE_PREFIX) and len(part) > len(DISPENSE_PREFIX):
            return part
    return ""


def guess_window_id(path: Path) -> str:
    """从目录名猜窗口号（``inbox/W03/xxx.wav`` → ``W03``）。"""
    for parent in path.parents:
        name = parent.name
        if name.upper().startswith("W") and name[1:].isdigit():
            return name
    return ""


class InboxWatcher:
    """投递目录监听器（不依赖 Qt，便于测试与无人值守跑批）。"""

    def __init__(
        self,
        inbox_dir: str | Path,
        store: Optional[StateStore] = None,
        ledger_path: Optional[str | Path] = None,
    ):
        self.inbox_dir = Path(inbox_dir)
        self.store = store
        ledger = Path(ledger_path) if ledger_path else self.inbox_dir / LEDGER_NAME
        self.ledger = DeliveryLedger.load(ledger)
        self.processed_count = 0
        self.skipped_count = 0

    # -- 扫描 -------------------------------------------------------------
    def scan(self) -> List[Delivery]:
        """列投递目录里所有音频文件（含子目录），按路径排序。"""
        if not self.inbox_dir.is_dir():
            return []
        found = [
            path
            for path in self.inbox_dir.rglob("*")
            if path.is_file() and path.suffix.lower() in AUDIO_SUFFIXES
        ]
        return [
            Delivery(
                path=path,
                audio_sha256=sha256_file(path),
                dispense_no=guess_dispense_no(path),
                window_id=guess_window_id(path),
            )
            for path in sorted(found)
        ]

    def pending(self) -> List[Delivery]:
        """还没处理过的投递（重启后从这里续跑）。"""
        return [
            item
            for item in self.scan()
            if not self.ledger.has(item.audio_sha256)
            and not self._already_in_state(item)
        ]

    def _already_in_state(self, delivery: Delivery) -> bool:
        """状态库里已有同幂等键就视为处理过（幂等双保险）。"""
        if self.store is None or not delivery.dispense_no:
            return False
        return self.store.find_by_idempotency(
            delivery.dispense_no, delivery.audio_sha256
        ) is not None

    # -- 处理 -------------------------------------------------------------
    def process_once(
        self, handler: Optional[Callable[[Delivery], str]] = None
    ) -> List[Delivery]:
        """处理一批新投递；返回这次真正处理的文件。

        ``handler`` 是「转写 + 判定 + 落库」的回调，返回 case_id；
        缺席时只落台账与建 case（测试与无人值守编排都能用）。
        """
        handled: List[Delivery] = []
        for delivery in self.pending():
            case_id = self._create_case(delivery)
            if handler is not None:
                case_id = handler(delivery) or case_id
            self.ledger.mark(delivery, case_id)
            self.processed_count += 1
            handled.append(delivery)
        return handled

    def _create_case(self, delivery: Delivery) -> str:
        if self.store is None:
            return ""
        case = self.store.create_case(
            dispense_no=delivery.dispense_no,
            audio_sha256=delivery.audio_sha256,
            audio_path=str(delivery.path),
            window_id=delivery.window_id,
        )
        return case.case_id

    def run_polling(self, handler, interval_s: float = 1.0, max_rounds: int = 1) -> int:
        """简单轮询模式；常驻时由上层 QTimer 驱动（这里给跑批与测试用）。"""
        import time

        total = 0
        for round_no in range(max_rounds):
            total += len(self.process_once(handler))
            if round_no + 1 < max_rounds:
                time.sleep(interval_s)
        return total

    def stats(self) -> dict:
        return {
            "processed": self.processed_count,
            "skipped_duplicate": self.skipped_count,
            "ledger_entries": len(self.ledger.processed),
        }


def find_resumable(inbox_dir: str | Path, ledger_path: Optional[str | Path] = None) -> List[Delivery]:
    """重启后查还有哪些投递没处理（断点续跑的入口）。"""
    return InboxWatcher(inbox_dir, ledger_path=ledger_path).pending()
