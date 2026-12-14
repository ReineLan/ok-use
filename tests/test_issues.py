"""Regression tests for GitHub issues #2-#6."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ok_use import uia as uia_mod
from ok_use import win32
from ok_use.client import Client
from ok_use.uia import (P_CONTROLTYPE, P_HAS_RANGE, P_HAS_VALUE, P_NAME, P_RANGE_VALUE, P_RECT, P_VALUE, ROLES,
                        Uia)


def element(props: dict):
    rect = SimpleNamespace(left=0, top=0, right=0, bottom=0)
    return SimpleNamespace(GetCachedPropertyValue=lambda p: props.get(p), CachedBoundingRectangle=rect,
                           CurrentBoundingRectangle=rect)


class PositionalArguments(unittest.TestCase):  # issue #2
    def test_positional_argument_raises_instead_of_becoming_path(self):
        client = Client.__new__(Client)
        client.call = Mock()
        with self.assertRaises(TypeError) as e:
            client.list_processes('chrome')
        self.assertIn('keyword arguments only', str(e.exception))
        client.call.assert_not_called()

    def test_keywords_and_path_still_work(self):
        client = Client.__new__(Client)
        client.call = Mock(return_value={})
        client.screenshot(window='x', path='a.png')
        client.call.assert_called_once_with('screenshot', path='a.png', window='x')


class SliderValue(unittest.TestCase):  # issue #4
    def line(self, role, text, number):
        props = {P_CONTROLTYPE: ROLES[role], P_NAME: 'Volume', P_HAS_VALUE: text is not None, P_VALUE: text,
                 P_HAS_RANGE: number is not None, P_RANGE_VALUE: number}
        return Uia(Mock())._line('e1', element(props), 1)

    def test_slider_prefers_the_live_range_value_over_stale_text(self):
        self.assertIn('value=76', self.line('slider', '39', 76.0))
        self.assertNotIn('39', self.line('slider', '39', 76.0))

    def test_text_fields_keep_their_text_value(self):
        self.assertIn('value="hello"', self.line('edit', 'hello', None))
        self.assertIn('value="12"', self.line('edit', '12', 3.0))

    def test_range_value_is_used_when_there_is_no_text(self):
        self.assertIn('value=5', self.line('spinner', None, 5.0))


class Cloaked(unittest.TestCase):  # issue #3
    def test_failed_query_is_unknown_not_uncloaked(self):
        with patch.object(win32.user32, 'IsWindow', return_value=True), \
                patch.object(win32.dwmapi, 'DwmGetWindowAttribute', return_value=-2147024809):
            self.assertIsNone(win32.cloak_state(123))
        with patch.object(win32.user32, 'IsWindow', return_value=False):
            self.assertIsNone(win32.cloak_state(123))

    def test_note_only_for_shell_cloaked(self):
        for bits, has_note in ((None, False), (0, False), (1, False), (2, True), (6, True)):
            with patch.object(win32, 'cloak_state', return_value=bits):
                self.assertEqual(bool(win32.cloaked_note(1)), has_note, bits)

    def test_real_windows_report_a_cloak_state(self):
        hwnds = win32.enum_windows()
        self.assertTrue(hwnds)
        self.assertEqual(win32.cloak_state(hwnds[0]), 0)  # a visible window on this desktop
        self.assertIsNone(win32.cloak_state(0x7FFFFFF0))  # no such window


class NativeControlHint(unittest.TestCase):  # issue #6
    def setUp(self):
        self.uia = Uia(Mock())
        self.uia._call = Mock(return_value=('Win32', 4, [(element({}), ROLES['button'])] * 4))
        self.uia._remember = Mock(return_value='e1')
        self.uia._line = Mock(return_value='e1 button "Close"')
        self.uia.desk.resolve = Mock(return_value=10)
        self.uia.desk.frame_note = Mock(return_value='')
        patches = [patch.object(win32.user32, 'GetAncestor', return_value=10),
                   patch.object(win32, 'owned_popups', return_value=[]),
                   patch.object(win32, 'cloaked_note', return_value=None),
                   patch.object(win32.user32, 'IsWindowVisible', return_value=True)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_titlebar_only_tree_points_to_list_controls(self):
        classes = {1: 'Edit', 2: 'Button', 3: 'WindowsForms10.EDIT.app.0', 4: 'Static', 5: 'Button'}
        with patch.object(win32, 'enum_children', return_value=list(classes)), \
                patch.object(win32, 'class_name', side_effect=classes.get):
            out = self.uia.find(window=10)
        self.assertIn('list_controls', out['hint'])

    def test_no_hint_for_chromium_render_children(self):
        with patch.object(win32, 'enum_children', return_value=[1]), \
                patch.object(win32, 'class_name', return_value='Chrome_RenderWidgetHostHWND'):
            out = self.uia.find(window=10)
        self.assertNotIn('hint', out)

    def test_filtered_search_never_adds_the_hint(self):
        with patch.object(win32, 'enum_children', return_value=[1, 2, 3, 4, 5, 6]) as children, \
                patch.object(win32, 'class_name', return_value='Edit'):
            out = self.uia.find(window=10, name='Close')
        self.assertNotIn('hint', out)
        children.assert_not_called()

    def test_cloaked_note_is_attached(self):
        with patch.object(win32, 'cloaked_note', return_value='other desktop'), \
                patch.object(win32, 'enum_children', return_value=[]):
            self.assertEqual(self.uia.find(window=10)['cloaked_note'], 'other desktop')


class ChromiumScroll(unittest.TestCase):  # issue #5
    def scroll(self, cls):
        from ok_use.control import Desktop
        desk = Desktop.__new__(Desktop)
        desk.lock = __import__('threading').Lock()
        desk.resolve = Mock(return_value=10)
        desk._mode = Mock(return_value='background')
        desk._client_point = Mock(return_value=(5, 5))
        desk._child_at = Mock(return_value=(11, 5, 5))
        with patch.object(win32, 'client_rect', return_value=(0, 0, 100, 100)), \
                patch.object(win32, 'window_dpi_factor', return_value=1.0), \
                patch.object(win32, 'class_name', return_value=cls), \
                patch('ok_use.control._post') as post:
            out = desk.scroll(5, 5, 'down', 2, 10, 'background')
        self.assertEqual(post.call_count, 2)
        return out

    def test_chromium_background_scroll_warns(self):
        self.assertIn('pagedown', self.scroll('Chrome_WidgetWin_1')['note'])

    def test_other_windows_have_no_note(self):
        self.assertNotIn('note', self.scroll('Notepad'))


if __name__ == '__main__':
    unittest.main()
