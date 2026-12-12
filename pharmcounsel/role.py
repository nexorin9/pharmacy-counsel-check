"""说话人语义角色归属：匿名 spk → 药师侧 / 患者侧。

只判「哪一侧是药师」，不判说话人执业资质或身份。

这一层是确定性兜底路径：模型辅助的角色判定与人工复核入口在后续任务里
补上；在此之前，凡是判不准的场合一律降级为「无法判定」，
该笔全部要素落到未判定 —— 绝不退化成「整段当药师说话」。
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from .models import ROLE_PATIENT, ROLE_PHARMACIST, ROLE_UNKNOWN, Turn

#: 药师侧措辞线索（发药窗口的口头交代用语）
PHARMACIST_CUES: Tuple[str, ...] = (
    "这是",
    "给您",
    "拿好",
    "一共",
    "每次",
    "饭后",
    "服用",
    "一天",
    "每天",
    "早上",
    "晚上",
    "医保",
    "甲类",
    "乙类",
    "自付",
    "注意",
    "同类",
    "疗程",
    "温服",
    "复诊",
    "说明书",
    "保管",
    "不能",
    "注意",
)

#: 患者侧措辞线索（窗口现场追问）
PATIENT_CUES: Tuple[str, ...] = (
    "多少钱",
    "报销",
    "能报",
    "怎么吃",
    "怎么用",
    "能吃",
    "副作用",
    "几天",
    "几次",
    "会不会",
    "为什么",
    "是不是",
    "能不能",
    "我想问",
    "麻烦",
    "掏钱",
    "自己出",
    "还要",
)


def _score(text: str, cues: Tuple[str, ...]) -> int:
    return sum(1 for cue in cues if cue in text)


def score_speakers(turns: List[Turn]) -> Dict[str, Tuple[int, int]]:
    """按说话人统计药师侧 / 患者侧线索命中数。"""
    scores: Dict[str, Tuple[int, int]] = {}
    for turn in turns:
        if not turn.spk:
            continue
        pharm, patient = scores.get(turn.spk, (0, 0))
        pharm += _score(turn.text, PHARMACIST_CUES)
        patient += _score(turn.text, PATIENT_CUES)
        scores[turn.spk] = (pharm, patient)
    return scores


def attribute_roles(
    turns: List[Turn],
    min_pharmacy_score: int = 3,
) -> Tuple[Dict[str, str], float, str]:
    """把匿名 spk 映射到语义角色。

    返回 ``(角色映射, 置信度, 说明)``。置信度不足或线索打架时返回
    全部 ``unknown``，由判定内核把该笔落到未判定。
    """
    if not turns:
        return {}, 0.0, "NO_TURNS"

    speakers = sorted({t.spk for t in turns if t.spk})
    if not speakers:
        return {}, 0.0, "ASR_NO_SPEAKER"
    if len(speakers) == 1:
        # 只有一个人说话 ⇒ 无法判断哪一侧是药师，绝不默认整段都是药师
        return {speakers[0]: ROLE_UNKNOWN}, 0.0, "SINGLE_SPEAKER"

    scores = score_speakers(turns)
    ranked = sorted(
        speakers,
        key=lambda spk: (scores.get(spk, (0, 0))[0] - scores.get(spk, (0, 0))[1], scores.get(spk, (0, 0))[0]),
        reverse=True,
    )
    top = ranked[0]
    runner_up = ranked[1]
    top_pharm, top_patient = scores.get(top, (0, 0))
    run_pharm, run_patient = scores.get(runner_up, (0, 0))

    if top_pharm < min_pharmacy_score:
        return {spk: ROLE_UNKNOWN for spk in speakers}, 0.0, "LOW_SCORE"

    margin = (top_pharm - top_patient) - (run_pharm - run_patient)
    if margin <= 0:
        return {spk: ROLE_UNKNOWN for spk in speakers}, 0.0, "AMBIGUOUS"

    roles = {spk: ROLE_PHARMACIST if spk == top else ROLE_PATIENT for spk in speakers}
    # 置信度看的是「药师侧线索相对另一侧的领先幅度」，
    # 不是线索总数 —— 说得多的药师和说得对的药师不是一回事。
    confidence = min(1.0, top_pharm / float(top_pharm + run_pharm + 1))
    return roles, round(confidence, 3), "OK"


def apply_roles(turns: List[Turn], roles: Dict[str, str]) -> None:
    """把角色写回话轮对象。"""
    for turn in turns:
        turn.role = roles.get(turn.spk, ROLE_UNKNOWN)


def split_by_role(turns: List[Turn]) -> Tuple[List[Turn], List[Turn]]:
    """按角色切分：返回 ``(药师侧话轮, 患者侧话轮)``。"""
    pharmacist = [t for t in turns if t.role == ROLE_PHARMACIST]
    patient = [t for t in turns if t.role == ROLE_PATIENT]
    return pharmacist, patient
