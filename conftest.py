"""本机 pytest 临时目录兜底。

部分沙箱环境里 pytest 默认的系统临时目录已存在时会在 mkdir(exist_ok=True)
上报 EEXIST，导致使用 tmp_path 的用例在收集阶段失败。这里把未显式指定
--basetemp 的运行改为项目内的相对临时目录，与测试逻辑无关。
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    if not getattr(config.option, "basetemp", None):
        config.option.basetemp = str(Path(__file__).parent / ".pytest_local_tmp")
