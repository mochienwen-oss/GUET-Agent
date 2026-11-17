"""受控脚本工作器：只运行已登记目录内的脚本，并保证进程树可被完整终止。

为什么需要它：`subprocess.run(timeout=...)` 只杀直接子进程，脚本再派生的进程
（LibreOffice、PowerPoint COM 转 PDF、图片处理）在超时后会留在后台继续跑，
既占资源也可能写坏任务目录。这里用操作系统原语保证"一次调用 = 一棵可控的树"：

- Windows：Job Object（KILL_ON_JOB_CLOSE + 活动进程上限），超时/取消时
  `TerminateJobObject` 杀整棵树；再用 `taskkill /T` 兜住赋值前的极短竞态窗口；
- POSIX：独立进程组（`start_new_session`），超时/取消时 `killpg`。

其它约束（都不依赖调用方自觉）：
- 脚本必须落在 `script_root/` 内，且不能是符号链接逃逸；
- 工作目录必须落在 `project_root/` 内（可选），否则拒绝执行；
- 环境变量白名单，不继承任何密钥、代理或凭据；
- 无 shell，参数按列表传递；
- 轮询期间响应取消信号，取消即杀树，不把半成品留在后台。
"""
from __future__ import annotations

import ctypes
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from agent.core.request_control import check_cancelled, remaining_seconds

logger = logging.getLogger('uvicorn.error')

#: 只允许这些环境变量进入子进程；PATH 用于解析系统工具，其余都是运行必需。
_ENV_ALLOWLIST = {'PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'LANG',
                  'LC_ALL', 'LD_LIBRARY_PATH'}
#: 同时存活的进程上限；脚本正常只会串行派生一个子进程。
_MAX_PROCESSES = 16
_POLL_SECONDS = 0.05


class WorkerError(ValueError):
    """脚本、目录或参数越界；调用方应把它当成可读的失败而不是崩溃。"""


def _resolve_inside(root, path, label):
    root = Path(root).resolve()
    target = Path(path).resolve() if os.path.isabs(str(path)) else (root / path).resolve()
    if not target.is_relative_to(root):
        raise WorkerError('%s 不属于允许目录' % label)
    return target


def _environment(project):
    env = {key: value for key, value in os.environ.items()
           if key.upper() in _ENV_ALLOWLIST}
    env.update(PYTHONIOENCODING='utf-8', PYTHONDONTWRITEBYTECODE='1',
               PPT_MASTER_PROJECT_PATH=str(project), USERPROFILE=str(project))
    return env


if os.name == 'nt':  # pragma: no cover - 分支由 Windows 测试覆盖
    from ctypes import wintypes

    _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
    _JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    _PROCESS_SET_QUOTA = 0x0100
    _PROCESS_TERMINATE = 0x0001
    _STILL_ACTIVE = 259

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [('ReadOperationCount', ctypes.c_ulonglong),
                    ('WriteOperationCount', ctypes.c_ulonglong),
                    ('OtherOperationCount', ctypes.c_ulonglong),
                    ('ReadTransferCount', ctypes.c_ulonglong),
                    ('WriteTransferCount', ctypes.c_ulonglong),
                    ('OtherTransferCount', ctypes.c_ulonglong)]

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [('PerProcessUserTimeLimit', ctypes.c_int64),
                    ('PerJobUserTimeLimit', ctypes.c_int64),
                    ('LimitFlags', wintypes.DWORD),
                    ('MinimumWorkingSetSize', ctypes.c_size_t),
                    ('MaximumWorkingSetSize', ctypes.c_size_t),
                    ('ActiveProcessLimit', wintypes.DWORD),
                    ('Affinity', ctypes.c_size_t),
                    ('PriorityClass', wintypes.DWORD),
                    ('SchedulingClass', wintypes.DWORD)]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [('BasicLimitInformation', _JOBOBJECT_BASIC_LIMIT_INFORMATION),
                    ('IoInfo', _IO_COUNTERS),
                    ('ProcessMemoryLimit', ctypes.c_size_t),
                    ('JobMemoryLimit', ctypes.c_size_t),
                    ('PeakProcessMemoryUsed', ctypes.c_size_t),
                    ('PeakJobMemoryUsed', ctypes.c_size_t)]

    _kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    _kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                                  wintypes.LPVOID, wintypes.DWORD]
    _kernel32.SetInformationJobObject.restype = wintypes.BOOL
    _kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    _kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _kernel32.TerminateJobObject.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL

    def _open_job():
        job = _kernel32.CreateJobObjectW(None, None)
        if not job:
            raise OSError(ctypes.get_last_error(), '创建 Job Object 失败')
        limits = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        limits.BasicLimitInformation.LimitFlags = (
            _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | _JOB_OBJECT_LIMIT_ACTIVE_PROCESS)
        limits.BasicLimitInformation.ActiveProcessLimit = _MAX_PROCESSES
        if not _kernel32.SetInformationJobObject(
                job, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                ctypes.byref(limits), ctypes.sizeof(limits)):
            error = ctypes.get_last_error()
            _kernel32.CloseHandle(job)
            raise OSError(error, '设置 Job Object 限制失败')
        return job

    def _assign(job, process):
        handle = int(process._handle)
        if not _kernel32.AssignProcessToJobObject(job, handle):
            # 已处于别的 Job（例如宿主 IDE）时会失败；此时仍可用 taskkill /T 兜底。
            logger.warning('worker_job_assign_failed pid=%s error=%s',
                           process.pid, ctypes.get_last_error())
            return False
        return True

    def _kill_tree(process, job):
        if job:
            _kernel32.TerminateJobObject(job, 1)
        if process.poll() is None:
            try:
                # taskkill 只用于兜住 Job 赋值前的竞态窗口；它自身失败/超时不能
                # 掩盖原始错误，也不能让取消路径继续卡住。
                subprocess.run(['taskkill', '/T', '/F', '/PID', str(process.pid)],
                               capture_output=True, timeout=10)
            except (OSError, subprocess.SubprocessError):
                logger.warning('worker_taskkill_failed pid=%s', process.pid)
        try:
            process.kill()
        except OSError:
            pass

    def _close_job(job):
        if job:
            _kernel32.CloseHandle(job)
else:  # pragma: no cover - POSIX 分支
    def _open_job():
        return None

    def _assign(job, process):
        return True

    def _kill_tree(process, job):
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except (OSError, ProcessLookupError):
            try:
                process.kill()
            except OSError:
                pass

    def _close_job(job):
        return None


def _popen(script, arguments, project, environment, stdin=None):
    options = {'cwd': str(project), 'env': environment,
               'stdin': subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
               'stdout': subprocess.PIPE, 'stderr': subprocess.PIPE,
               'text': True, 'encoding': 'utf-8', 'errors': 'replace'}
    if os.name == 'nt':
        options['creationflags'] = getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
    else:
        options['start_new_session'] = True
    return subprocess.Popen([sys.executable, str(script), *arguments], **options)


def run(script, arguments=(), *, project, script_root, timeout,
        stdin=None, project_root=None):
    """运行一个已登记脚本，返回与 `master_workspace.command` 兼容的结果字典。"""
    check_cancelled()
    script_path = _resolve_inside(script_root, script, '脚本')
    if not script_path.is_file():
        raise WorkerError('脚本不存在：%s' % script)
    if project_root is not None:
        project_path = _resolve_inside(project_root, project, '任务目录')
    else:
        project_path = Path(project).resolve()
    if not project_path.is_dir():
        raise WorkerError('任务目录不存在')
    if Path(script_root).resolve() in project_path.parents:
        raise WorkerError('任务目录不能位于脚本目录内')

    environment = _environment(project_path)
    job = _open_job()
    process = None
    timed_out = False
    started = time.monotonic()
    try:
        process = _popen(script_path, arguments, project_path, environment, stdin)
        _assign(job, process)
        # 等待进程时必须同时排空两路输出，否则子进程写满管道后无法退出。
        result, errors = [], []

        def communicate():
            try:
                result.append(process.communicate(input=stdin))
            except BaseException as error:
                errors.append(error)

        io_thread = threading.Thread(target=communicate, daemon=True)
        io_thread.start()
        while True:
            try:
                check_cancelled()
            except BaseException:
                _kill_tree(process, job)
                io_thread.join(timeout=5)
                raise
            if process.poll() is not None:
                break
            if time.monotonic() - started > timeout:
                timed_out = True
                _kill_tree(process, job)
                break
            time.sleep(_POLL_SECONDS)
        io_thread.join(timeout=5)
        if io_thread.is_alive():
            raise subprocess.TimeoutExpired(process.args, 5)
        if errors:
            raise errors[0]
        stdout, stderr = result[0]
    finally:
        if process is not None and process.poll() is None:
            _kill_tree(process, job)
        _close_job(job)

    if timed_out:
        stderr = (stderr or '') + '\n[worker] 脚本超过 %.1f 秒，已终止整个进程树' % timeout
    return {'exit_code': process.returncode if process.returncode is not None else -1,
            'stdout': stdout or '', 'stderr': stderr or '',
            'output': (stdout or '') + (stderr or ''), 'timed_out': timed_out}
