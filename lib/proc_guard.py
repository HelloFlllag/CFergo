# -*- coding: utf-8 -*-
"""子进程生命周期绑定：父进程退出时自动回收子进程。

解决的问题
----------
GUI 用 ``Popen`` 拉起 MCP HTTP 子进程后，若 GUI 崩溃 / 被任务管理器强杀 /
SIGTERM，``closeEvent`` 和 ``atexit`` 都来不及执行，子进程变成孤儿并继续占用
端口。本模块用**操作系统级**机制兜底：

- Windows：创建一个 Job Object，设置 ``KILL_ON_JOB_CLOSE``，把子进程放入 job。
  父进程持有 job 句柄；父进程一死，句柄被 OS 关闭，job 内所有进程被强制结束。
  这是崩溃/强杀都有效的真正兜底。
- POSIX：把子进程放进独立进程组（``start_new_session=True``），配合 atexit
  向整个进程组发 SIGTERM；POSIX 下崩溃时内核不会自动杀进程组，故仍需配合
  ``prctl(PR_SET_PDEATHSIG)``（Linux）在子进程侧兜底。

设计原则：**尽力而为**。任何平台 API 不可用 / 调用失败都静默降级，绝不影响
子进程正常启动——绑定失败只是退回"没有 OS 级兜底"的旧行为。
"""

from __future__ import annotations

import os
import sys
from typing import Any

_IS_WIN = os.name == "nt"


# --------------------------------------------------------------------------- Windows
class _WindowsJob:
    """包装一个 Windows Job Object（KILL_ON_JOB_CLOSE）。"""

    # Job Object 限制标志
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000

    def __init__(self) -> None:
        self._handle: Any = None
        self._kernel32 = None
        self._create()

    def _create(self) -> None:
        try:
            import ctypes
            from ctypes import wintypes

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            h = k32.CreateJobObjectW(None, None)
            if not h:
                return

            # SetInformationJobObject(JobObjectExtendedLimitInformation)
            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [(n, ctypes.c_ulonglong) for n in (
                    "ReadOperationCount", "WriteOperationCount",
                    "OtherOperationCount", "ReadTransferCount",
                    "WriteTransferCount", "OtherTransferCount")]

            class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_longlong),
                    ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.POINTER(ctypes.c_size_t)),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                    ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = \
                self._JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE

            k32.SetInformationJobObject.argtypes = [
                wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
            k32.SetInformationJobObject.restype = wintypes.BOOL
            JobObjectExtendedLimitInformation = 9
            ok = k32.SetInformationJobObject(
                h, JobObjectExtendedLimitInformation,
                ctypes.byref(info), ctypes.sizeof(info))
            if not ok:
                k32.CloseHandle(h)
                return
            self._handle = h
            self._kernel32 = k32
        except Exception:  # noqa: BLE001  平台 API 不可用则降级
            self._handle = None

    @property
    def available(self) -> bool:
        return self._handle is not None

    def add_process(self, pid: int) -> bool:
        """把 PID 加入 job（子进程必须尚未退出）。"""
        if not self.available:
            return False
        try:
            import ctypes
            from ctypes import wintypes
            PROCESS_ALL_ACCESS = 0x001F0FFF
            self._kernel32.OpenProcess.argtypes = [
                wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            self._kernel32.OpenProcess.restype = wintypes.HANDLE
            proc_h = self._kernel32.OpenProcess(PROCESS_ALL_ACCESS, False, pid)
            if not proc_h:
                return False
            self._kernel32.AssignProcessToJobObject.argtypes = [
                wintypes.HANDLE, wintypes.HANDLE]
            self._kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
            ok = self._kernel32.AssignProcessToJobObject(self._handle, proc_h)
            self._kernel32.CloseHandle(proc_h)
            return bool(ok)
        except Exception:  # noqa: BLE001
            return False

    def close(self) -> None:
        """关闭 job 句柄：若仍绑定进程，KILL_ON_JOB_CLOSE 会杀掉它们。"""
        h, k32 = self._handle, self._kernel32
        self._handle = None
        if h and k32:
            try:
                k32.CloseHandle(h)
            except Exception:  # noqa: BLE001
                pass


class ProcessGuard:
    """持有一个平台相关的子进程守卫，供 ``McpServerProcess`` 使用。"""

    def __init__(self) -> None:
        self._job: _WindowsJob | None = None
        if _IS_WIN:
            self._job = _WindowsJob()

    @property
    def available(self) -> bool:
        return bool(self._job and self._job.available)

    def bind(self, proc: Any) -> None:
        """把 ``Popen`` 对象绑定到守卫（Windows Job Object）。"""
        if self._job is None:
            return
        try:
            self._job.add_process(proc.pid)
        except Exception:  # noqa: BLE001
            pass

    def close(self) -> None:
        if self._job is not None:
            self._job.close()
            self._job = None
