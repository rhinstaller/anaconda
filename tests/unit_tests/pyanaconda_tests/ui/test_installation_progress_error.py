# Test shared installation progress error handling.
#
# Copyright (C) 2026 Red Hat, Inc.
#
# This copyrighted material is made available to anyone wishing to use,
# modify, copy, or redistribute it subject to the terms and conditions of
# the GNU General Public License v.2, or (at your option) any later version.
# This program is distributed in the hope that it will be useful, but WITHOUT
# ANY WARRANTY expressed or implied, including the implied warranties of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU General
# Public License for more details.  You should have received a copy of the
# GNU General Public License along with this program; if not, write to the
# Free Software Foundation, Inc., 31 Milk Street #960789 Boston, MA
# 02196 USA.  Any Red Hat trademarks that are incorporated in the
# source code or documentation are not subject to the GNU General Public
# License and may only be used or replicated with the express permission of
# Red Hat, Inc.
#
import importlib
import unittest
from unittest.mock import Mock, patch

import pytest

from pyanaconda.modules.common.constants.installation import InstallationErrorDialogType
from pyanaconda.ui.lib.installation_progress_error import InstallationProgressErrorMixin


class _TestProgressSpoke(InstallationProgressErrorMixin):
    """Minimal spoke using the shared error handling mixin."""

    def __init__(self):
        self._task_proxy = Mock()


class InstallationProgressErrorMixinTestCase(unittest.TestCase):
    """Test InstallationProgressErrorMixin."""

    @patch("pyanaconda.ui.lib.installation_progress_error.errorHandler")
    def test_on_error_raised(self, mocked_error_handler):
        """Fatal and yes/no errors use the right dialog and response."""
        spoke = _TestProgressSpoke()
        mock_ui = Mock()
        mocked_error_handler.ui = mock_ui
        mock_ui.showYesNoQuestion.return_value = True

        spoke._on_error_raised("Installation failed", InstallationErrorDialogType.FATAL_ERROR)
        mock_ui.showError.assert_called_once_with("Installation failed")
        spoke._task_proxy.RespondToError.assert_called_with(False)

        mock_ui.reset_mock()
        spoke._task_proxy.reset_mock()

        spoke._on_error_raised("Ignore this error?", InstallationErrorDialogType.YES_NO)
        mock_ui.showYesNoQuestion.assert_called_once_with("Ignore this error?")
        spoke._task_proxy.RespondToError.assert_called_once_with(True)

        mock_ui.reset_mock()
        spoke._task_proxy.reset_mock()

        spoke._on_error_raised("Unexpected", "invalid")
        mock_ui.showError.assert_not_called()
        mock_ui.showYesNoQuestion.assert_not_called()
        spoke._task_proxy.RespondToError.assert_called_once_with(False)


@pytest.mark.parametrize("ui", ["gui", "tui"])
def test_failed_progress_finishes_without_success_screen(ui, capsys):
    module = importlib.import_module(f"pyanaconda.ui.{ui}.spokes.installation_progress")
    spoke = Mock(_installation_failed=False, _installation_done=False, _stepped=False)
    module.ProgressSpoke._on_installation_failed(spoke)

    with patch.object(module, "gtk_call_once" if ui == "gui" else "App") as dispatcher:
        module.ProgressSpoke._on_installation_done(spoke)

    spoke._task_proxy.Finish.assert_called_once_with()
    if ui == "gui":
        dispatcher.assert_any_call(module.Gtk.main_quit)
        spoke._progressNotebook.set_current_page.assert_not_called()
    else:
        enqueue = dispatcher.get_event_loop.return_value.enqueue_signal
        enqueue.assert_called_once()
        assert isinstance(enqueue.call_args.args[0], module.ScreenReadySignal)
    assert capsys.readouterr().out == ""


class TUIProgressStartOrAttachTestCase(unittest.TestCase):
    """Test that the text progress spoke starts or attaches to the installation."""

    def setUp(self):
        self.module = importlib.import_module("pyanaconda.ui.tui.spokes.installation_progress")
        spoke_class = self.module.ProgressSpoke
        # The spoke needs a running text interface; only the state used here is set.
        self.spoke = spoke_class.__new__(spoke_class)
        self.spoke._installation_failed = False
        self.spoke._installation_done = False
        self.spoke._stepped = False
        self.spoke._task_proxy = None

    def _run(self, status, task_paths, is_running=True):
        """Run the method with the given Boss state and return the task proxy."""
        task = Mock(spec=[
            "ProgressChanged", "ErrorRaised", "Failed", "Stopped",
            "Start", "IsRunning", "Finish",
        ])
        task.IsRunning = is_running

        with patch.object(self.module, "BOSS") as boss, \
                patch("pyanaconda.core.dbus.DBus.get_proxy", return_value=task), \
                patch.object(self.module, "App") as app:
            boss.get_proxy.return_value.InstallationStatus = status
            boss.get_proxy.return_value.InstallWithTasks.return_value = task_paths
            self.module.ProgressSpoke._start_or_attach_installation(self.spoke)

        return task, app

    def test_not_started_starts(self):
        """Test that the spoke starts an installation that nobody started."""
        task, _app = self._run("not_started", ["/task/1"])

        task.Start.assert_called_once_with()
        task.Stopped.connect.assert_called_once()

    def test_running_attaches(self):
        """Test that the spoke attaches to the installation of the driver."""
        task, _app = self._run("running", ["/task/1"])

        task.Start.assert_not_called()
        task.Stopped.connect.assert_called_once()
        assert self.spoke._installation_done is False

    def test_stopped_before_attach_finishes(self):
        """Test that an installation that stopped before the attach is finished."""
        task, app = self._run("succeeded", ["/task/1"], is_running=False)

        task.Start.assert_not_called()
        task.Finish.assert_called_once_with()
        assert self.spoke._installation_done is True
        app.get_event_loop.return_value.enqueue_signal.assert_called_once()

    def test_finished_without_task(self):
        """Test that a finished installation without a task goes to the end."""
        _task, app = self._run("failed", [])

        assert self.spoke._installation_done is True
        assert self.spoke._installation_failed is True
        app.get_event_loop.return_value.enqueue_signal.assert_called_once()

    def test_done_is_handled_once(self):
        """Test that the end of the installation is handled only once."""
        task, _app = self._run("succeeded", ["/task/1"], is_running=False)

        with patch.object(self.module, "App") as app:
            self.module.ProgressSpoke._on_installation_done(self.spoke)

        task.Finish.assert_called_once_with()
        app.get_event_loop.assert_not_called()
