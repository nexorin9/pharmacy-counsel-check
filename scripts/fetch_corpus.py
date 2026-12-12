#!/usr/bin/env python3
"""公开语料下载器 + 院内场景确定性合成器。

用途边界（务必先读 `data/corpus/README.md`）：
* 公开语料（AliMeeting OpenSLR119 / CMeEE）只用于**方法学与鲁棒性压力**，
  不得用于声称本产品的要素判定准确率。
* 准确率只能由 `tests/gold/` 的人工标注夹具支撑；本脚本产出的
  `tests/stress/synth_cases.jsonl` 与金标准物理分离、不参与通过判定。

用法（在 ROOT 下）：
    python3 scripts/fetch_corpus.py                 # 联网抓来源指纹 + 生成压力集
    python3 scripts/fetch_corpus.py --offline       # 不联网，直接本地合成（自测用）
    python3 scripts/fetch_corpus.py --verify        # 核对已记录 sha256 是否一致
    python3 scripts/fetch_corpus.py --seed 7 --count 400

可重跑性：同一 seed 两次运行产物字节完全一致（不含时间戳），sha256 相同。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA_CORPUS = ROOT / "data" / "corpus"
STRESS_DIR = ROOT / "tests" / "stress"
SYNTH_PATH = STRESS_DIR / "synth_cases.jsonl"
CORPUS_MANIFEST = DATA_CORPUS / "MANIFEST.json"
STRESS_MANIFEST = STRESS_DIR / "MANIFEST.json"

DEFAULT_SEED = 20261121
DEFAULT_COUNT = 320

# ---------------------------------------------------------------------------
# 公开语料来源（页面 URL 为官方发布页；大体积分片用 PROBE_URL 取小样本指纹）
# ---------------------------------------------------------------------------
SOURCES: List[Dict[str, str]] = [
    {
        "id": "alimeeting_openslr119",
        "name": "AliMeeting (OpenSLR119)",
        "page_url": "https://www.openslr.org/119",
        "probe_url": "https://www.openslr.org/119",
        "license": "CC BY-SA 4.0",
        "publisher": "Alibaba Group / OpenSLR",
        "use": "说话人分离与重叠语音鲁棒性压力；不得用于准确率声称",
    },
    {
        "id": "cmee_cblue",
        "name": "CMeEE (CBLUE)",
        "page_url": "https://github.com/cbluebenchmark/cblue",
        "probe_url": "https://raw.githubusercontent.com/cbluebenchmark/cblue/main/README.md",
        "license": "CBLUE 数据集使用协议（以仓库声明为准）",
        "publisher": "CBLUE Benchmark",
        "use": "中文医疗实体识别方法学对照；不得用于准确率声称",
    },
]

# ---------------------------------------------------------------------------
# 院内场景合成素材（全部合成，不含真实患者信息）
# ---------------------------------------------------------------------------
DRUG_PROFILES: List[Dict[str, Any]] = [
    dict(code="XC0801XSTACJ080SH000789", name="缬沙坦胶囊", unit="粒", dose=1.0, times=1,
         course="long", storage=["阴凉干燥", "避光"], category="0801X", ratio=0.10, cls="乙类"),
    dict(code="XC0801XBDPPC030SH000321", name="苯磺酸氨氯地平片", unit="片", dose=1.0, times=1,
         course="long", storage=["阴凉干燥", "避光"], category="0801X", ratio=0.15, cls="乙类"),
    dict(code="XJ0101AMXICJ025SH000123", name="阿莫西林胶囊", unit="粒", dose=2.0, times=3,
         course=3, storage=["阴凉干燥", "密封"], category="0101A", ratio=None, cls="甲类"),
    dict(code="XJ0102KFXCPC025SH000456", name="头孢呋辛酯片", unit="片", dose=1.0, times=2,
         course=7, storage=["阴凉干燥", "避光"], category="0102K", ratio=0.10, cls="乙类"),
    dict(code="XC0902EJGLPC050SH000654", name="二甲双胍片", unit="片", dose=1.0, times=2,
         course="long", storage=["阴凉干燥"], category="0902E", ratio=0.10, cls="乙类"),
    dict(code="XR0502VBBPC100SH000777", name="维生素B₂片", unit="片", dose=1.0, times=1,
         course="long", storage=["阴凉干燥"], category="0502V", ratio=0.10, cls="乙类"),
    dict(code="XA0101XXXPC010SH000888", name="对乙酰氨基酚片", unit="片", dose=1.0, times=3,
         course=3, storage=["密封", "干燥处"], category="0101X", ratio=None, cls="自费"),
    dict(code="XB0202YYYPC020SH000999", name="蒙脱石散", unit="袋", dose=1.0, times=3,
         course=3, storage=["阴凉干燥"], category="0202Y", ratio=0.20, cls="乙类"),
]

WINDOWS = [f"W{i:02d}" for i in range(1, 9)]
NOISE_PREFIXES = ["", "", "（背景噪声）", "（听不清）", "（多人说话）"]
SCENARIOS = (
    "full", "missing_element", "vague", "single_party", "noise",
    "brand_only", "multi_spec", "no_param", "wrong_class",
)

CN_DIGITS = {1: "一", 2: "两", 3: "三", 5: "五", 7: "七"}


def _cn(value: float) -> str:
    return CN_DIGITS.get(int(value), str(int(value)))


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


# ---------------------------------------------------------------------------
# 联网部分：只抓小体积发布页作来源指纹，记录 来源 / 许可 / sha256
# ---------------------------------------------------------------------------

def fetch_source(src: Dict[str, str], timeout: int = 15) -> Dict[str, Any]:
    """抓一份公开语料的发布页指纹并落盘；失败抛异常，由调用方降级。"""
    req = urllib.request.Request(
        src["probe_url"],
        headers={"User-Agent": "pharmacy-counsel-check/1.0 (methodology-only)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        raw = response.read()
        final_url = response.geturl()
    DATA_CORPUS.mkdir(parents=True, exist_ok=True)
    target = DATA_CORPUS / f"{src['id']}_probe.html"
    target.write_bytes(raw)
    return {
        "id": src["id"],
        "name": src["name"],
        "page_url": src["page_url"],
        "fetched_url": final_url,
        "license": src["license"],
        "publisher": src["publisher"],
        "use": src["use"],
        "file": str(target.relative_to(ROOT)),
        "bytes": len(raw),
        "sha256": _sha256_bytes(raw),
    }


def collect_sources(offline: bool) -> Tuple[List[Dict[str, Any]], List[str]]:
    """返回 (来源记录, 降级提示列表)。"""
    notes: List[str] = []
    records: List[Dict[str, Any]] = []
    if offline:
        notes.append("--offline 指定：跳过联网，公开语料指纹未刷新")
        return records, notes
    for src in SOURCES:
        try:
            record = fetch_source(src)
            records.append(record)
            print(f"[OK] {src['id']} sha256={record['sha256'][:16]}… ({record['bytes']} bytes)")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            cached = DATA_CORPUS / f"{src['id']}_probe.html"
            if cached.is_file():
                raw = cached.read_bytes()
                records.append({
                    "id": src["id"], "name": src["name"], "page_url": src["page_url"],
                    "fetched_url": src["probe_url"], "license": src["license"],
                    "publisher": src["publisher"], "use": src["use"],
                    "file": str(cached.relative_to(ROOT)),
                    "bytes": len(raw), "sha256": _sha256_bytes(raw),
                    "from_cache": True,
                })
                notes.append(f"{src['id']} 联网失败，复用本地缓存指纹")
                print(f"[缓存降级] {src['id']}：复用 {cached.name}")
            else:
                notes.append(f"{src['id']} 联网失败（{type(exc).__name__}: {exc}），转本地合成")
                print(f"[离线降级] {src['id']}：{type(exc).__name__}: {exc}")
    return records, notes


# ---------------------------------------------------------------------------
# 本地确定性合成器
# ---------------------------------------------------------------------------

def _turn(index: int, text: str, spk: str = "SPK0") -> Dict[str, Any]:
    return {
        "turn_id": f"t{index:03d}",
        "spk": spk,
        "start_ms": index * 4200,
        "end_ms": index * 4200 + 3600,
        "text": text,
        "role": "pharmacist" if spk == "SPK0" else "patient",
    }


def synth_one(index: int, rng: random.Random, scenario: str) -> Dict[str, Any]:
    """按院内发药场景模板合成一笔（含 7 项要素的判定输入）。"""
    profile = DRUG_PROFILES[index % len(DRUG_PROFILES)]
    window = WINDOWS[rng.randrange(len(WINDOWS))]
    day = 1 + (index % 28)
    hour = 8 + (index % 10)
    minute = rng.randrange(0, 60, 5)
    dispense_no = f"SYN{index + 1:05d}"
    ratio_text = (
        f"自己先付{_cn(profile['ratio'] * 100)}成"
        if profile["ratio"] is not None and abs(profile["ratio"] * 100 - 10) < 1e-6
        else (f"自己先付{int(profile['ratio'] * 100)}%" if profile["ratio"] is not None else "")
    )
    if profile["ratio"] is not None and abs(profile["ratio"] * 100 - 15) < 1e-6:
        ratio_text = "自己先付15%"
    if profile["ratio"] is not None and abs(profile["ratio"] * 100 - 20) < 1e-6:
        ratio_text = "自己先付20%"
    course_text = "长期服用" if profile["course"] == "long" else f"连吃{_cn(profile['course'])}天"
    same_entry = {
        "drug_code": f"X{profile['category']}SAME{index % 97:03d}",
        "generic_name": f"{profile['name']}同类对照药",
        "brand_names": [], "alias": [], "spec": "同类别",
        "hospital_code": "", "catalog_version": "2026-11-01",
    }
    entry = {
        "drug_code": profile["code"], "generic_name": profile["name"],
        "brand_names": [f"商品名{index % 23}"], "alias": [profile["name"].replace("片", "锭")],
        "spec": "合成规格", "hospital_code": f"H{index % 1000:03d}",
        "catalog_version": "2026-11-01",
    }
    expectation = {
        "drug_code": profile["code"], "daily_times": profile["times"],
        "dose_value": profile["dose"], "dose_unit": profile["unit"],
        "dose_tolerance": 0.0,
        "course_days": None if profile["course"] == "long" else profile["course"],
        "course_long_term": profile["course"] == "long",
        "storage_points": profile["storage"], "note": "合成",
    }
    coverage_param = (
        {
            "drug_code": profile["code"], "pre_pay_ratio": profile["ratio"],
            "param_version": "2026-Q4", "effective_date": "2026-01-01",
        }
        if profile["ratio"] is not None else None
    )
    record = {
        "dispense_no": dispense_no, "drug_code": profile["code"],
        "drug_name": profile["name"], "spec": "合成规格", "qty": "1盒",
        "insurance_class": profile["cls"], "pre_pay_ratio": None,
        "prescription_no": f"RXSYN{index + 1:05d}", "window_id": window,
        "dispense_time": f"2026-11-{day:02d} {hour:02d}:{minute:02d}:00",
    }

    base_texts = [
        f"每次{_cn(profile['dose'])}{profile['unit']}，一天{_cn(profile['times'])}次，您拿好",
        course_text,
        "、".join(profile["storage"]) + "保存",
        "还有同类的药可以选",
        f"这是{profile['cls']}",
        ratio_text,
    ]
    noise = NOISE_PREFIXES[rng.randrange(len(NOISE_PREFIXES))]
    texts = [(noise + text) if noise else text for text in base_texts]

    if scenario == "missing_element":
        texts[3] = "记得多喝水"
    elif scenario == "vague":
        texts[0] = "按说明书吃就行，您拿好"
    elif scenario == "noise":
        texts = ["（噪声）……嗯……（听不清）……"]
    elif scenario == "brand_only":
        texts = [f"这是{entry['brand_names'][0]}，您拿好"]
    elif scenario == "wrong_class":
        texts[4] = "这是甲类药"
        if profile["cls"] == "甲类":
            texts[4] = "这是乙类药"
    elif scenario == "no_param":
        coverage_param = None

    pharmacist = [] if scenario == "single_party" else [
        _turn(i, text) for i, text in enumerate(texts)
    ]
    patient = [_turn(10, "这个药怎么吃？", spk="SPK1"), _turn(11, "医保能报吗？", spk="SPK1")]
    return {
        "input": {
            "record": record,
            "catalog_entry": None if scenario in ("brand_only", "multi_spec") else entry,
            "same_class": [] if scenario in ("brand_only", "multi_spec") else [same_entry],
            "expectation": None if scenario == "noise" else expectation,
            "coverage_param": coverage_param,
            "pharmacist_turns": pharmacist,
            "patient_turns": patient,
            "role_note": "SINGLE_SPEAKER" if scenario == "single_party" else "OK",
            "role_confidence": 0.0 if scenario == "single_party" else 0.7,
        },
        "scenario": scenario,
        "window_id": window,
        "element_count": 7,
    }


def synthesize(seed: int = DEFAULT_SEED, count: int = DEFAULT_COUNT) -> List[Dict[str, Any]]:
    rng = random.Random(seed)
    return [synth_one(i, rng, SCENARIOS[i % len(SCENARIOS)]) for i in range(count)]


# ---------------------------------------------------------------------------
# 落盘与校验
# ---------------------------------------------------------------------------

def write_jsonl(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def write_manifest(sources: List[Dict[str, Any]], notes: List[str]) -> None:
    DATA_CORPUS.mkdir(parents=True, exist_ok=True)
    payload = {"sources": sources, "degrade_notes": notes}
    CORPUS_MANIFEST.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def write_stress_manifest(seed: int, count: int, sha256: str) -> None:
    STRESS_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "seed": seed,
        "count": count,
        "element_count_per_case": 7,
        "file": "synth_cases.jsonl",
        "sha256": sha256,
    }
    STRESS_MANIFEST.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def verify() -> int:
    problems: List[str] = []
    if STRESS_MANIFEST.exists():
        manifest = json.loads(STRESS_MANIFEST.read_text(encoding="utf-8"))
        actual = _sha256_file(SYNTH_PATH)
        if actual != manifest["sha256"]:
            problems.append(f"压力集 sha256 不一致：记录 {manifest['sha256']}，实际 {actual}")
        else:
            print(f"[VERIFY] 压力集一致：{actual[:16]}…（{manifest['count']} 笔 × 7 要素）")
    else:
        problems.append("压力集清单不存在，先跑一次生成")
    if CORPUS_MANIFEST.exists():
        manifest = json.loads(CORPUS_MANIFEST.read_text(encoding="utf-8"))
        print(f"[VERIFY] 公开语料来源记录 {len(manifest['sources'])} 条；降级提示 {len(manifest['degrade_notes'])} 条")
        for record in manifest["sources"]:
            target = ROOT / record["file"]
            if not target.exists():
                problems.append(f"语料指纹文件不存在：{record['file']}")
                continue
            actual = _sha256_file(target)
            if actual != record["sha256"]:
                problems.append(f"语料指纹 sha256 不一致：{record['id']}")
            else:
                print(f"[VERIFY] {record['id']} 一致：{actual[:16]}…")
    else:
        problems.append("语料清单不存在，先跑一次生成")
    for problem in problems:
        print(f"[FAIL] {problem}")
    return 1 if problems else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="公开语料下载 + 院内场景确定性合成")
    parser.add_argument("--offline", action="store_true", help="不联网，直接本地合成")
    parser.add_argument("--verify", action="store_true", help="核对已记录 sha256")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="随机种子（默认 20261121）")
    parser.add_argument("--count", type=int, default=DEFAULT_COUNT, help="合成笔数（默认 320）")
    args = parser.parse_args()

    if args.verify:
        return verify()

    sources, notes = collect_sources(args.offline)
    if args.offline and CORPUS_MANIFEST.exists():
        # 离线重跑不应抹掉此前联网抓到的来源指纹，只追加降级提示
        old = json.loads(CORPUS_MANIFEST.read_text(encoding="utf-8"))
        merged = {record["id"]: record for record in old.get("sources", [])}
        for record in sources:
            merged[record["id"]] = record
        sources = list(merged.values())
        notes = list(dict.fromkeys(old.get("degrade_notes", []) + notes))
    write_manifest(sources, notes)

    rows = synthesize(args.seed, args.count)
    write_jsonl(SYNTH_PATH, rows)
    sha = _sha256_file(SYNTH_PATH)
    write_stress_manifest(args.seed, args.count, sha)

    print(f"[SYNTH] {SYNTH_PATH.relative_to(ROOT)}：{len(rows)} 笔 × 7 要素 = {len(rows) * 7} 条，seed={args.seed}")
    print(f"[SYNTH] sha256={sha}")
    if notes:
        print(f"[降级提示] {len(notes)} 条：")
        for note in notes:
            print(f"  - {note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
