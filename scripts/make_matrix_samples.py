#!/usr/bin/env python3
"""生成 `tests/samples/` 的失败形态样例矩阵（不改动 task 1 的 4 份原样例）。

每个文件对应 MATRIX.md 里的一行：样例 → 失败路径 → 期望错误码。
脚本幂等，同一输入同一产物。
"""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "tests" / "samples"


def write_multi_header_xlsx() -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "发药明细"
    ws.merge_cells("A1:J1")
    ws["A1"] = "门诊药房发药明细导出（2026-11-21 班次）"
    ws.merge_cells("A2:B2")
    ws["A2"] = "单据信息"
    ws.merge_cells("C2:F2")
    ws["C2"] = "药品信息"
    ws.merge_cells("G2:J2")
    ws["G2"] = "发药信息"
    headers = [
        "发药单号", "处方号", "药品编码", "药品名称", "规格", "数量",
        "医保类别", "乙类先行自付比例", "窗口号", "发药时间",
    ]
    ws.append(headers)
    valid = [
        ["FY-MAT-001", "RX001", "XC0801XSTACJ080SH000789", "缬沙坦胶囊", "80mg*7粒", "1盒", "乙类", "10%", "W03", "2026-11-21 09:12:05"],
        ["FY-MAT-002", "RX002", "XJ0101AMXICJ025SH000123", "阿莫西林胶囊", "0.25g*24粒", "1盒", "甲类", "", "W03", "2026-11-21 09:13:40"],
        ["FY-MAT-003", "RX003", "XR0502VBBPC100SH000777", "维生素B₂片", "5mg*100片", "1瓶", "乙类", "10%", "W03", "2026-11-21 09:14:20"],
        ["FY-MAT-004", "RX004", "XC0902EJGLPC050SH000654", "二甲双胍片", "0.5g*20片", "1盒", "乙类", "10%", "W05", "2026-11-21 10:02:11"],
    ]
    for row in valid:
        ws.append(row)
    # 两行脏数据：发药单号为空、发药时间为待补录
    ws.append(["", "RX005", "XC0801XBDPPC030SH000321", "苯磺酸氨氯地平片", "5mg*7片", "1盒", "乙类", "15%", "W03", "2026-11-21 09:15:00"])
    ws.append(["FY-MAT-006", "RX006", "XC0801XBDPPC030SH000321", "苯磺酸氨氯地平片", "5mg*7片", "1盒", "乙类", "15%", "W03", "待补录"])
    wb.save(SAMPLES / "matrix_multi_header.xlsx")


def write_dirty_rows_xlsx() -> None:
    wb = Workbook()
    ws = wb.active
    ws.append(["发药单号", "药品名称", "窗口号", "发药时间", "数量"])
    rows = [
        ["FY-DIRTY-001", "缬沙坦胶囊", "W01", "2026-11-21 08:00:00", "1盒"],
        ["", "阿莫西林胶囊", "W01", "2026-11-21 08:05:00", "1盒"],
        [None, "头孢呋辛酯片", "W01", "2026-11-21 08:10:00", "1盒"],
        ["FY-DIRTY-004", "维生素B₂片", "W01", "待补录", "1瓶"],
        ["FY-DIRTY-005", "二甲双胍片", "W01", "2026/13/45", "1盒"],
        ["FY-DIRTY-006", "苯磺酸氨氯地平片", "W01", "not-a-date", "1盒"],
        ["FY-DIRTY-007", "蒙脱石散", "W01", "2026-11-21 08:30:00", "1盒"],
    ]
    for row in rows:
        ws.append(row)
    wb.save(SAMPLES / "matrix_dirty_rows.xlsx")


def write_window_overlap_xlsx() -> None:
    wb = Workbook()
    ws = wb.active
    ws.append(["发药单号", "药品名称", "窗口号", "发药时间"])
    # 同一窗口、同一时刻三笔 ⇒ 时间窗重叠 >2 笔，拒绝自动匹配
    for i in range(1, 4):
        ws.append([f"FY-OVL-{i:03d}", f"重叠药品{i}", "W03", "2026-11-21 09:12:00"])
    wb.save(SAMPLES / "matrix_window_overlap.xlsx")


def write_gb18030_csv() -> None:
    lines = [
        "drug_code,generic_name,brand_names,alias,spec,catalog_version",
        "XR0502VBBPC100SH000777,维生素B₂片,核黄素片,维生素B2|维生素B₂,5mg*100片,2026-11-01",
        "XJ0102KFXCPC025SH000456,注射用头孢呋辛钠Ⅱ,Ⅱ代头孢,头孢呋辛钠Ⅱ|复达欣Ⅱ,0.75g,2026-11-01",
        "XC0801XSTACJ080SH000789,氨氯地平Ⅲ片,Ⅲ号降压,氨氯地平Ⅲ|络活喜Ⅲ,5mg*7片,2026-11-01",
        "XA0101XXXPC010SH000888,䶮龙胶囊,䶮龙,龙胶囊|䶮龙,0.3g*12粒,2026-11-01",
    ]
    (SAMPLES / "matrix_gb18030_rare_chars.csv").write_bytes(
        ("\n".join(lines) + "\n").encode("gb18030")
    )


def write_missing_columns_csv() -> None:
    # 缺 pre_pay_ratio 必需列
    (SAMPLES / "matrix_missing_columns.csv").write_text(
        "drug_code,param_version,effective_date\n"
        "XC0801XSTACJ080SH000789,2026-Q4,2026-01-01\n",
        encoding="utf-8",
    )


def write_catalog_ambiguous_csv() -> None:
    # 同一通用名两种规格 ⇒ 目录歧义，拒绝自动绑定规格
    (SAMPLES / "matrix_catalog_ambiguous.csv").write_text(
        "drug_code,generic_name,brand_names,alias,spec,catalog_version\n"
        "XC0801XSTACJ080SH000789A,缬沙坦胶囊,代文80,代文,80mg*7粒,2026-11-01\n"
        "XC0801XSTACJ080SH000789B,缬沙坦胶囊,代文160,代文,160mg*7粒,2026-11-01\n",
        encoding="utf-8",
    )


def write_bad_audio() -> None:
    # 扩展名与内容不符：明文文本伪装成 wav
    (SAMPLES / "matrix_fake.wav").write_bytes(
        b"this is plain text, definitely not a RIFF/WAVE container\n"
    )
    # 损坏音频：只有 ID3 头，帧体被截断
    (SAMPLES / "matrix_corrupt.mp3").write_bytes(b"ID3\x03\x00\x00\x00\x00\x00\x00")


def main() -> None:
    SAMPLES.mkdir(parents=True, exist_ok=True)
    write_multi_header_xlsx()
    write_dirty_rows_xlsx()
    write_window_overlap_xlsx()
    write_gb18030_csv()
    write_missing_columns_csv()
    write_catalog_ambiguous_csv()
    write_bad_audio()
    print(f"已生成 8 份失败形态样例到 {SAMPLES}")


if __name__ == "__main__":
    main()
