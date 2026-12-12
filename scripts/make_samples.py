#!/usr/bin/env python3
"""生成 tests/samples/ 下的样例输入。

这些是**形态样例**（合成、脱敏），用来驱动取数与判定链路，
不是金标准标注集，也不参与任何准确率声称 ——
金标准夹具在 tests/gold/，由人工标注（见 Task 5/6）。

重跑方式：``python scripts/make_samples.py``（幂等，同一输入同一产物）。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLES = PROJECT_ROOT / "tests" / "samples"

# ---------------------------------------------------------------------------
# 发药明细：合并表头 + 空值 + 脏行
# ---------------------------------------------------------------------------

DISPENSE_ROWS = [
    # 发药单号, 处方号, 药品编码, 药品名称, 规格, 数量, 医保类别, 乙类先行自付比例, 窗口号, 发药时间
    ("FY20261120001", "CF202611200031", "XJ0101AMXICJ025SH000123", "阿莫西林胶囊", "0.25g*24粒", "2", "甲类", "0.00", "W03", datetime(2026, 11, 20, 9, 12, 5)),
    ("FY20261120002", "CF202611200032", "XJ0102KFXCPC025SH000456", "头孢呋辛酯片", "0.25g*12片", "1", "乙类", "0.10", "W03", datetime(2026, 11, 20, 9, 13, 40)),
    ("FY20261120003", "CF202611200033", "XC0801XSTACJ080SH000789", "缬沙坦胶囊", "80mg*7粒", "1", "乙类", "0.05", "W03", datetime(2026, 11, 20, 9, 14, 20)),
    # 脏行：发药单号为空 —— 应当被跳过并记原因，不能静默丢
    ("", "CF202611200034", "XC0801XBDPPC030SH000321", "硝苯地平控释片", "30mg*7片", "1", "甲类", "0.00", "W03", datetime(2026, 11, 20, 9, 15, 2)),
    ("FY20261120004", "CF202611200035", "XC0902EJGLPC050SH000654", "二甲双胍片", "0.5g*30片", "1", "乙类", "", "W03", datetime(2026, 11, 20, 9, 15, 50)),
    # 脏行：发药时间为「待补录」 —— 应当被跳过并记原因
    ("FY20261120005", "CF202611200036", "XJ0101AMXICJ025SH000123", "阿莫西林胶囊", "0.25g*24粒", "1", "甲类", "0.00", "W03", "待补录"),
    # 另一窗口：这段录音没覆盖到，本笔全部要素应判未判定
    ("FY20261120006", "CF202611200037", "XR0502VBBPC100SH000777", "维生素B₂片", "10mg*100片", "1", "甲类", "0.00", "W05", datetime(2026, 11, 20, 10, 2, 11)),
]

DISPENSE_HEADERS = [
    "发药单号",
    "处方号",
    "药品编码",
    "药品名称",
    "规格",
    "数量",
    "医保类别",
    "乙类先行自付比例",
    "窗口号",
    "发药时间",
]


def build_dispense_xlsx(target: Path) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "发药明细"

    # 第 1 行：合并的大标题
    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(DISPENSE_HEADERS))
    title = sheet.cell(row=1, column=1, value="门诊药房发药明细导出（脱敏样例）")
    title.font = Font(bold=True)
    title.alignment = Alignment(horizontal="center")

    # 第 2 行：分组表头（合并单元格）
    groups = [(1, 2, "单据信息"), (3, 6, "药品信息"), (7, 8, "医保信息"), (9, 10, "发药信息")]
    for start, end, label in groups:
        sheet.merge_cells(start_row=2, start_column=start, end_row=2, end_column=end)
        cell = sheet.cell(row=2, column=start, value=label)
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center")

    # 第 3 行：真正的列名
    for column, header in enumerate(DISPENSE_HEADERS, start=1):
        cell = sheet.cell(row=3, column=column, value=header)
        cell.font = Font(bold=True)

    for offset, row in enumerate(DISPENSE_ROWS):
        for column, value in enumerate(row, start=1):
            sheet.cell(row=4 + offset, column=column, value=value)

    widths = [18, 18, 26, 18, 14, 8, 10, 18, 8, 20]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[chr(64 + index)].width = width

    workbook.save(target)


# ---------------------------------------------------------------------------
# 院内药品目录（GB18030 编码，模拟院内下发文件）
# ---------------------------------------------------------------------------

CATALOG_HEADER = "drug_code,generic_name,brand_names,alias,spec,hospital_code,catalog_version"

CATALOG_ROWS = [
    ("XJ0101AMXICJ025SH000123", "阿莫西林胶囊", "益西林|阿莫仙", "阿莫西林|阿莫西林胶囊", "0.25g*24粒", "YP0001", "2026-09-01"),
    ("XJ0102KFXCPC025SH000456", "头孢呋辛酯片", "伏必新|新福欣", "头孢呋辛|头孢呋辛酯片", "0.25g*12片", "YP0002", "2026-09-01"),
    # 与头孢呋辛酯同属 J0102 类别 ⇒ 同类药品候选
    ("XJ0102TFXSPC075SH000888", "头孢克肟分散片", "先强", "头孢克肟", "0.1g*12片", "YP0003", "2026-09-01"),
    ("XC0801XSTACJ080SH000789", "缬沙坦胶囊", "复代文", "缬沙坦|缬沙坦胶囊", "80mg*7粒", "YP0004", "2026-09-01"),
    # 与缬沙坦同属 C0801 类别 ⇒ 同类药品候选
    ("XC0801XBDPPC030SH000321", "硝苯地平控释片", "拜新同", "硝苯地平|硝苯地平缓释片", "30mg*7片", "YP0005", "2026-09-01"),
    ("XC0902EJGLPC050SH000654", "二甲双胍片", "格华止", "二甲双胍|盐酸二甲双胍片", "0.5g*30片", "YP0006", "2026-09-01"),
    # 「维生素B₂」含下标 ₂：GB2312 下是生僻字，GB18030 才装得下
    ("XR0502VBBPC100SH000777", "维生素B₂片", "核黄素片", "维生素B2|维生素B₂", "10mg*100片", "YP0007", "2026-09-01"),
]


def build_catalog_csv(target: Path) -> None:
    lines = [CATALOG_HEADER]
    for row in CATALOG_ROWS:
        lines.append(",".join(row))
    # 院内下发文件常见 GB18030 编码，逼读取方真的走编码回退
    target.write_bytes(("\n".join(lines) + "\n").encode("gb18030"))


# ---------------------------------------------------------------------------
# 医保支付参数（外生参数，院内医保办下发）
# ---------------------------------------------------------------------------

PARAM_HEADER = "drug_code,pre_pay_ratio,param_version,effective_date"

PARAM_ROWS = [
    ("XJ0102KFXCPC025SH000456", "0.10", "2026-Q3", "2026-07-01"),
    ("XC0801XSTACJ080SH000789", "0.05", "2026-Q3", "2026-07-01"),
    # 二甲双胍刻意不给参数行 ⇒ 该要素判未判定并阻断写回
]


def build_params_csv(target: Path) -> None:
    lines = [PARAM_HEADER, *[",".join(row) for row in PARAM_ROWS]]
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# 转写结果（OpenAI 兼容 verbose_json + 本产品自带的落库信封）
# ---------------------------------------------------------------------------

SEGMENTS = [
    (16.0, 23.5, "SPK0", "您好，这是阿莫西林胶囊，一共两盒，是消炎药。"),
    (24.0, 28.2, "SPK1", "这个一天吃几次啊？"),
    (28.5, 36.8, "SPK0", "一天三次，每次两粒，饭后温水送服。"),
    (37.0, 42.4, "SPK1", "那要吃几天？"),
    (42.6, 48.0, "SPK0", "一般吃三天，三天后复诊。"),
    (49.0, 54.2, "SPK1", "医生说我是细菌感染，对吧？"),
    (112.0, 119.5, "SPK0", "您的是头孢呋辛酯片，一盒，这是乙类的。"),
    (120.0, 125.5, "SPK1", "医保报吗？自己要掏钱不？"),
    (126.0, 134.5, "SPK0", "一天两次，每次一片，饭后吃。"),
    (135.0, 139.5, "SPK1", "要吃几天？"),
    (140.0, 145.0, "SPK0", "吃五天。"),
    (152.0, 159.0, "SPK0", "这是缬沙坦胶囊，一板七粒。"),
    (159.5, 164.0, "SPK1", "一天吃几次？"),
    (164.5, 171.0, "SPK0", "一天一次，早上固定时间吃一次就行。"),
    (171.5, 176.0, "SPK1", "这药要一直吃吗？"),
    (176.5, 183.0, "SPK0", "吃到血压稳定，复诊的时候再调整。"),
    (252.0, 259.0, "SPK0", "这是二甲双胍片，一板三十片。"),
    (259.5, 264.0, "SPK1", "这个怎么吃？"),
    (264.5, 272.0, "SPK0", "一天两次，每次一片，饭后吃。"),
]


def build_turns_json(target: Path) -> None:
    segments = []
    for index, (start, end, speaker, text) in enumerate(SEGMENTS):
        segments.append(
            {
                "id": index,
                "seek": int(start * 100),
                "start": start,
                "end": end,
                "text": text,
                "speaker": speaker,
            }
        )

    payload = {
        "asr_response": {
            "task": "transcribe",
            "language": "zh",
            "duration": 290.0,
            "text": "".join(segment["text"] for segment in segments),
            "segments": segments,
        },
        # 本产品自带的落库信封：录音本体不进要素台账，只留路径与 sha256
        "recording": {
            "window_id": "W03",
            "started_at": "2026-11-20 09:11:50",
            "audio_path": "inbox/2026-11-20/W03/window-01.wav",
            "audio_sha256": hashlib.sha256(b"synthetic-audio-W03-2026-11-20").hexdigest(),
        },
    }
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    SAMPLES.mkdir(parents=True, exist_ok=True)
    build_dispense_xlsx(SAMPLES / "pharmacy_dispense_sample.xlsx")
    build_catalog_csv(SAMPLES / "drug_catalog_sample.csv")
    build_params_csv(SAMPLES / "insurance_params_sample.csv")
    build_turns_json(SAMPLES / "turns_sample.json")
    for path in sorted(SAMPLES.glob("*")):
        print(f"生成：{path.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
