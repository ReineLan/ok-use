"""The user's choice of how ok-use gets administrator rights, and admin commands behind a UAC prompt.

  off     (default) no admin rights: no elevated task, run_command(admin=True) and launch(elevated=True)
          are refused. Windows of elevated apps cannot be controlled.
  prompt  no elevated task; each run_command(admin=True) or launch(elevated=True) shows a UAC prompt that
          the user approves or declines. Windows of elevated apps still cannot be controlled.
  full    the elevated scheduled task: every tool runs as administrator with no prompt, elevated apps
          can be controlled. Any program running as the user can reach admin rights through it.

A prompt-mode command runs in a separate elevated helper (`python -m ok_use.admin ...`) whose command line
carries the command, so "Show more details" in the UAC prompt shows exactly what will run. The caller
creates the result file (random name, private temporary folder) and the helper writes into it: a file the
elevated helper created would be owned by Administrators, and the caller could not read it.
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

MODES = ('off', 'prompt', 'full')

SETUP_HINT = 'The user can change this with `ok-use setup --admin prompt` (a UAC prompt each time) or `--admin full`.'


def mode() -> str:
    """The configured mode. An install from before the setting kept the task: that is full."""
    from . import settings
    value = settings.load().get('admin_mode')
    if value in MODES:
        return value
    from . import task
    return 'full' if task.exists() else 'off'


def set_mode(value: str):
    from . import settings
    if value not in MODES:
        raise ValueError(f'admin mode must be one of {MODES}')
    state = settings.load()
    state['admin_mode'] = value
    settings.save(state)


def refuse_if_off(what: str):
    """Raise for an admin request when the user turned admin rights off."""
    if mode() == 'off':
        raise PermissionError(f'{what} needs administrator rights, which the user turned off for ok-use. '
                              + SETUP_HINT)


def run_command(command: str, shell: str, cwd: str | None, timeout: float) -> dict:
    """Run one command as administrator behind its own UAC prompt (mode prompt, or full without the task)."""
    from . import win32
    refuse_if_off('run_command(admin=True)')
    if shell not in ('powershell', 'pwsh', 'cmd', 'none'):
        raise ValueError('shell must be powershell, pwsh, cmd or none')
    folder = tempfile.mkdtemp(prefix='ok-use-admin-')
    result = Path(folder) / f'{secrets.token_hex(8)}.json'
    try:
        result.touch(exist_ok=False)
        params = subprocess.list2cmdline(['-m', 'ok_use.admin', str(result), shell, str(float(timeout)),
                                          cwd or '', command])
        try:
            code = win32.run_elevated(sys.executable, params, cwd or str(Path.home()), show=0)
        except win32.WinError as e:
            return {'exit_code': None, 'declined': 'declined' in str(e), 'error': str(e), 'stdout': '', 'stderr': ''}
        try:
            data = json.loads(result.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {'exit_code': None, 'error': f'the elevated helper exited with code {code} and no result',
                    'stdout': '', 'stderr': ''}
        data['admin'] = 'uac_prompt'
        return data
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def main(argv: list[str]) -> int:
    """The elevated helper: RESULT SHELL TIMEOUT CWD COMMAND."""
    import asyncio

    from .server import _run_command
    result, shell, timeout, cwd, command = argv
    try:
        data = asyncio.run(_run_command(command, shell, cwd or None, float(timeout)))
    except Exception as e:  # noqa: BLE001
        data = {'exit_code': None, 'error': f'{type(e).__name__}: {e}', 'stdout': '', 'stderr': ''}
    # 'x': never write through a file someone placed at that path first
    _write_result(result, json.dumps(data, ensure_ascii=False))
    return 0


def _write_result(path: str, text: str):
    """Write into the empty regular file the caller made, never through a link someone put in its place."""
    st = os.lstat(path)
    if (not stat.S_ISREG(st.st_mode) or st.st_size
            or getattr(st, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or os.lstat(os.path.dirname(path)).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise PermissionError(f'refusing to write the result to {path}: not the empty file the caller made')
    with open(path, 'r+', encoding='utf-8') as f:
        f.write(text)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
