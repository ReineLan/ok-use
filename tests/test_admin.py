import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ok_use import admin, install, win32


class AdminMode(unittest.TestCase):
    def setUp(self):
        self.state = {}
        patches = [mock.patch('ok_use.settings.load', lambda: dict(self.state)),
                   mock.patch('ok_use.settings.save', lambda d: self.state.update(d) or None),
                   mock.patch('ok_use.task.exists', return_value=False),
                   mock.patch.object(install, '_ask', return_value=None)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_default_is_off(self):
        self.assertEqual(install.choose_admin_mode(None), 'off')
        self.assertEqual(admin.mode(), 'off')

    def test_an_install_with_the_task_but_no_setting_keeps_full(self):
        with mock.patch('ok_use.task.exists', return_value=True):
            self.assertEqual(admin.mode(), 'full')
            self.assertEqual(install.choose_admin_mode(None), 'full')

    def test_unattended_setup_keeps_the_previous_choice(self):
        self.state['admin_mode'] = 'prompt'
        self.assertEqual(install.choose_admin_mode(None), 'prompt')

    def test_interactive_answers(self):
        for answer, expected in (('', 'off'), ('2', 'prompt'), ('3', 'full'), ('full', 'full'), ('x', 'off')):
            with mock.patch.object(install, '_ask', return_value=answer):
                self.assertEqual(install.choose_admin_mode(None), expected)

    def test_off_refuses_admin_commands_without_a_prompt(self):
        self.state['admin_mode'] = 'off'
        with mock.patch.object(win32, 'run_elevated') as elevate:
            with self.assertRaises(PermissionError):
                admin.run_command('whoami', 'powershell', None, 10)
            with self.assertRaises(PermissionError):
                admin.refuse_if_off('launch(elevated=True)')
        elevate.assert_not_called()

    def test_prompt_puts_the_command_on_the_uac_command_line(self):
        self.state['admin_mode'] = 'prompt'
        seen = {}

        def fake_elevated(file, params, cwd=None, show=0):
            seen['params'] = params
            result = params.split(' ')[2]  # -m ok_use.admin RESULT ...
            Path(result).write_text(json.dumps({'exit_code': 0, 'stdout': 'ok', 'stderr': ''}), encoding='utf-8')
            return 0

        with mock.patch.object(win32, 'run_elevated', fake_elevated):
            out = admin.run_command('Get-Date', 'powershell', None, 10)
        self.assertIn('Get-Date', seen['params'])
        self.assertEqual(out['stdout'], 'ok')
        self.assertEqual(out['admin'], 'uac_prompt')

    def test_declined_prompt_is_reported(self):
        self.state['admin_mode'] = 'prompt'
        with mock.patch.object(win32, 'run_elevated', side_effect=win32.WinError('the UAC prompt was declined')):
            out = admin.run_command('Get-Date', 'powershell', None, 10)
        self.assertTrue(out['declined'])
        self.assertIsNone(out['exit_code'])

    def test_helper_writes_only_into_the_empty_file_the_caller_made(self):
        with tempfile.TemporaryDirectory() as d:
            result = Path(d) / 'result.json'
            with self.assertRaises(FileNotFoundError):  # only into a file the caller made
                admin.main([str(result), 'cmd', '30', '', 'echo hello'])
            result.touch()
            admin.main([str(result), 'cmd', '30', '', 'echo hello'])
            self.assertIn('hello', json.loads(result.read_text(encoding='utf-8'))['stdout'])
            with self.assertRaises(PermissionError):  # not empty any more
                admin.main([str(result), 'cmd', '30', '', 'echo again'])

    def test_auto_approve_warning_depends_on_admin_mode(self):
        for mode, needle in (('off', 'your rights'), ('full', 'as administrator')):
            self.state['admin_mode'] = mode
            with mock.patch.object(install, '_say') as say:
                self.assertTrue(install.choose_auto_approve('yes'))
            self.assertIn(needle, say.call_args[0][0])
            with mock.patch.object(install, '_say') as say:
                self.assertFalse(install.choose_auto_approve('no'))
            say.assert_not_called()


if __name__ == '__main__':
    unittest.main()
