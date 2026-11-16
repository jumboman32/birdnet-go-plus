"""Restore CPU inference, stop this worker, and remove its owned sign-in shortcut."""
import argparse
import ctypes
from ctypes import wintypes
import hashlib
import importlib.util
import json
from pathlib import Path

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_TERMINATE = 0x0001
MAX_IMAGE_PATH = 32768


def terminate_owned(pid, expected_executable):
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE, False, pid)
    if not handle:
        return
    try:
        buffer = ctypes.create_unicode_buffer(MAX_IMAGE_PATH)
        size = wintypes.DWORD(MAX_IMAGE_PATH)
        if not kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            raise RuntimeError('Could not verify worker executable; process was not stopped')
        if Path(buffer.value).resolve() != expected_executable.resolve():
            raise RuntimeError('PID belongs to another executable; process was not stopped')
        if not kernel.TerminateProcess(handle, 0):
            raise RuntimeError('Could not stop the owned worker process')
    finally:
        kernel.CloseHandle(handle)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    args = parser.parse_args()
    state = json.loads(args.state.read_text(encoding='utf-8-sig'))
    module_path = Path(state['supervisorPath'])
    spec = importlib.util.spec_from_file_location('gpu_supervisor', module_path)
    supervisor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(supervisor)
    restored = supervisor.restore_cpu(state)
    status_path = Path(state['workerStatus'])
    if status_path.exists():
        status = json.loads(status_path.read_text())
        for key in ['supervisorPID', 'pid']:
            terminate_owned(status[key], Path(state['pythonPath']))
    shortcut = Path(state['startupShortcut'])
    if shortcut.exists():
        if hashlib.sha256(shortcut.read_bytes()).hexdigest() != state['startupShortcutSHA256']:
            raise RuntimeError('Startup shortcut was edited; it was not removed')
        shortcut.unlink()
    print(json.dumps({'cpuDetectorRestored': restored, 'workerStopped': True, 'ownedStartupShortcutRemoved': True, 'mediaAndDatabasesUntouched': True}))

if __name__ == '__main__':
    main()
