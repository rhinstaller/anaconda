# Text progress hub classes
#
# Copyright (C) 2012  Red Hat, Inc.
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
from pykickstart.constants import KS_REBOOT, KS_SHUTDOWN
from simpleline import App
from simpleline.event_loop import AbstractSignal, ExitMainLoop
from simpleline.render.prompt import Prompt

from pyanaconda.anaconda_loggers import get_module_logger
from pyanaconda.core.configuration.anaconda import conf
from pyanaconda.core.i18n import N_, _
from pyanaconda.flags import flags
from pyanaconda.modules.common.constants.installation import InstallationStatus
from pyanaconda.modules.common.constants.services import BOSS, RUNTIME
from pyanaconda.modules.common.structures.reboot import RebootData
from pyanaconda.ui.lib.installation_progress_error import InstallationProgressErrorMixin
from pyanaconda.ui.tui.hubs.summary import SummaryHub
from pyanaconda.ui.tui.spokes import StandaloneTUISpoke

log = get_module_logger(__name__)

__all__ = ["ProgressSpoke"]


class ScreenReadySignal(AbstractSignal):
    """The current screen is ready."""


class ProgressSpoke(StandaloneTUISpoke, InstallationProgressErrorMixin):
    """
       .. inheritance-diagram:: ProgressSpoke
          :parts: 3
    """
    postForHub = SummaryHub

    @staticmethod
    def get_screen_id():
        """Return a unique id of this UI screen."""
        return "installation-progress"

    def __init__(self, ksdata, storage, payload):
        self.initialize_start()
        super().__init__(ksdata, storage, payload)
        self.title = N_("Progress")
        self._task_proxy = None
        self._stepped = False
        self._installation_failed = False
        self._installation_done = False
        self.initialize_done()

    @property
    def completed(self):
        # this spoke is never completed, initially
        return False

    def _on_progress_changed(self, step, message):
        """Handle a new progress report."""
        if message:
            # Print a new line in case we've done a step.
            if self._stepped:
                print('')

            # Print the progress message.
            # It should already be translated.
            print(message, flush=True)

            # Don't print a new line before the next message.
            self._stepped = False
        else:
            # Instead of updating a progress bar, we just
            # print a pip but print it without a new line.
            print('.', flush=True, end='')

            # Use _stepped as an indication to if we need
            # a newline before the next message.
            self._stepped = True

    def show_all(self):
        super().show_all()
        from pyanaconda.core.threads import thread_manager

        # Wait for background threads to finish
        if thread_manager.running > 1:
            print(_("Waiting for %s threads to finish...") % (thread_manager.running - 1))
            thread_manager.wait_all()

        self._start_or_attach_installation()

        # This will run until the task is finished.
        loop = App.get_event_loop()
        loop.process_signals(return_after=ScreenReadySignal)

        # The installation failed; quit instead of showing the success screen.
        if self._installation_failed:
            raise ExitMainLoop()

        runtime_proxy = RUNTIME.get_proxy()
        reboot_data = RebootData.from_structure(runtime_proxy.Reboot)
        # kickstart install, continue automatically if reboot or shutdown selected
        if flags.automatedInstall and reboot_data.action in [KS_REBOOT, KS_SHUTDOWN]:
            # Just pretend like we got input, and our input doesn't care
            # what it gets, it just quits.
            raise ExitMainLoop()

    def _start_or_attach_installation(self):
        """Start the installation, or attach to the one that already runs.

        The headless driver may have started the installation already.
        """
        from pyanaconda.core.dbus import DBus

        boss_proxy = BOSS.get_proxy()
        status = boss_proxy.InstallationStatus
        task_paths = boss_proxy.InstallWithTasks()

        if not task_paths:
            # The installation has already finished.
            log.debug("The installation has already finished: %s", status)
            self._installation_failed = status != InstallationStatus.SUCCEEDED
            self._installation_done = True
            self._task_proxy = None
            loop = App.get_event_loop()
            loop.enqueue_signal(ScreenReadySignal(self))
        else:
            self._task_proxy = DBus.get_proxy(BOSS.service_name, task_paths[0])

            self._task_proxy.ProgressChanged.connect(self._on_progress_changed)
            self._task_proxy.ErrorRaised.connect(self._on_error_raised)
            self._task_proxy.Failed.connect(self._on_installation_failed)
            self._task_proxy.Stopped.connect(self._on_installation_done)

            if status == InstallationStatus.NOT_STARTED:
                self._task_proxy.Start()
                log.debug("The installation has started.")
            elif not self._task_proxy.IsRunning:
                # It stopped before the signals were connected.
                self._installation_failed = (
                    boss_proxy.InstallationStatus != InstallationStatus.SUCCEEDED
                )
                self._on_installation_done()
            else:
                log.debug("Attached to the running installation.")


    def _on_installation_failed(self):
        self._installation_failed = True

    def _on_installation_done(self):
        # Attaching to a running installation can report its end twice.
        if self._installation_done:
            return

        self._installation_done = True
        log.debug("The installation has finished.")

        # Print a new line after the last step.
        if self._stepped:
            print('')

        # Re-raise unexpected failures for the exception handler.
        self._task_proxy.Finish()

        if self._installation_failed:
            loop = App.get_event_loop()
            loop.enqueue_signal(ScreenReadySignal(self))
            return

        if conf.license.eula:
            # Notify user about the EULA (if any).
            print(_("Installation complete"))
            print('')
            print(_("Use of this product is subject to the license agreement found at:"))
            print(conf.license.eula)
            print('')

        loop = App.get_event_loop()
        loop.enqueue_signal(ScreenReadySignal(self))

    def prompt(self, args=None):
        return Prompt(_("Installation complete. Press %s to quit") % Prompt.ENTER)

    def input(self, args, key):
        # There is nothing to do here, just raise to exit the spoke
        raise ExitMainLoop()

    # Override Spoke.apply
    def apply(self):
        pass
