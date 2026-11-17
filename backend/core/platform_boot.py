"""Windows 导入保护：绕开会卡死的 WMI 查询。

背景：Python 的 `platform.win32_ver()` 会先走 `_wmi.exec_query` 读取系统版本；
在部分 Windows 机器上 `WmiPrvSE` 卡住时，这个调用会无限期阻塞。SQLAlchemy
在导入阶段调用 `platform.machine()`，于是"导入数据库层"就变成卡死。

这里在导入任何第三方库之前把 `platform._wmi` 置空，让 `_win32_ver` 走
`winreg` 回退路径。WMI 在这条路径上只用于版本字符串，不影响业务判断。

只在 Windows 生效；其它平台是空操作。
"""
from __future__ import annotations

import os


def prepare() -> None:
    if os.name != 'nt':
        return
    import platform
    if getattr(platform, '_wmi', None):
        platform._wmi = None


prepare()
