import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase

from roadstar_project import background


class BackgroundTests(SimpleTestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.log = Path(folder.name) / 'new' / 'background.log'
        for name, value in (('FOLDER', self.log.parent), ('LOG', self.log)):
            patcher = patch.object(background, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def output(self, words):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if self.log.exists() and words in self.log.read_text(encoding='utf-8'):
                return True
            time.sleep(0.05)

    def test_runs_a_command_with_the_packages_of_the_site(self):
        """Also in LiteSpeed, where sys.executable is a program that is not Python."""
        with patch('sys.executable', '/opt/lswsgi'):
            background.start('send_notifications', '--help')
        self.assertTrue(self.output('go on until no message is waiting'), self.log.read_text(encoding='utf-8'))

    def test_a_process_that_cannot_start_does_not_break_the_page(self):
        with patch.object(background.subprocess, 'Popen', side_effect=BlockingIOError), \
             self.assertLogs('roadstar_project.background', 'ERROR'):
            background.start('send_notifications')

    def test_the_log_does_not_grow_for_ever(self):
        self.log.parent.mkdir()
        self.log.write_text('old')
        with patch.object(background, 'LOG_SIZE', 2), patch.object(background.subprocess, 'Popen'):
            background.start('send_notifications')
        self.assertEqual(self.log.read_text(), '')
