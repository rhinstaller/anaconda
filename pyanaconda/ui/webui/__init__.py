# The main file for anaconda Cockpit interface
#
# Copyright (C) (2021)  Red Hat, Inc.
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
import os
import tempfile
from contextlib import contextmanager

import meh

from pyanaconda import ui
from pyanaconda.anaconda_loggers import get_module_logger
from pyanaconda.core.configuration.anaconda import conf
from pyanaconda.core.constants import (
    BACKEND_READY_FLAG_FILE,
    QUIT_MESSAGE,
    WEBUI_VIEWER_PID_FILE,
)
from pyanaconda.core.glib import create_main_loop, timeout_add_seconds
from pyanaconda.core.path import touch
from pyanaconda.core.process_watchers import PidWatcher
from pyanaconda.core.threads import thread_manager
from pyanaconda.core.util import startProgram

log = get_module_logger(__name__)


# Seconds between two checks of the end of an automated installation.
INSTALLATION_END_POLL_INTERVAL = 5


class CockpitUserInterface(ui.UserInterface):
    """This is the main class for Cockpit user interface."""

    # The Web UI reconnects to a running installation.
    supports_headless_driver = True

    def __init__(self, storage, payload, remote, noauth=False,
                 productTitle="Anaconda",
                 quitMessage=QUIT_MESSAGE):
        """
        For detailed description of the arguments see
        the parent class.

        :param storage: storage backend reference
        :type storage: instance of pyanaconda.Storage

        :param payload: payload (usually dnf) reference
        :type payload: instance of payload handler

        :param remote: enable remote access to the anaconda-webui.
        :type remote: bool

        :param noauth: disable authentication for remote access.
        :type noauth: bool

        :param productTitle: the name of the product
        :type productTitle: str

        :param quitMessage: The text to be used in quit
                            dialog question. It should not
                            be translated to allow for change
                            of language.
        :type quitMessage: str
        """

        super().__init__(storage, payload)
        self.productTitle = productTitle
        self.remote = remote
        self.noauth = noauth
        self.quitMessage = quitMessage
        self._meh_interface = meh.ui.text.TextIntf()
        self._main_loop = None
        self._viewer_pid_file = WEBUI_VIEWER_PID_FILE
        self._backend_ready_flag_file = BACKEND_READY_FLAG_FILE

    def setup(self, data):
        """Construct all the objects required to implement this interface.

        This method must be provided by all subclasses.
        """
        # Make sure that Web UI can be used only for hardware installations.
        if conf.target.is_directory or conf.target.is_image:
            raise RuntimeError("Dir and image installations are not supported by Web UI.")

        # Make sure that Web UI can be used only on boot.iso or Live media.
        if not conf.system.supports_web_ui:
            raise RuntimeError("This installation environment is not supported by Web UI.")

        # Finish all initialization jobs. Don't remove this unless you fully understand all
        # consequences of such removal. Web UI is not able to check the initialization threads,
        # so this waiting is necessary until there is another way of monitoring the initialization.
        # FIXME: Control the initialization via DBus.
        self._print_message("Waiting for all threads to finish...")
        thread_manager.wait_all()

    def _print_message(self, msg):
        """Print a message to stdout."""
        print(msg)
        log.debug(msg)

    def run(self):
        """Run the interface."""
        log.debug("web-ui: starting cockpit web view")

        with self._mark_initialized_backend_flag():
            if conf.system.provides_liveuser:
                self._watch_webui_on_live()
            else:
                self._run_webui()

    @contextmanager
    def _mark_initialized_backend_flag(self):
        """Create a flag file for Web UI to signalize that backend is ready to be used."""
        # just create the file - no content is required
        touch(self._backend_ready_flag_file)

        try:
            yield
        finally:
            # remove the flag
            os.remove(self._backend_ready_flag_file)

    def _run_webui(self):
        # FIXME: We probably want to move this to early execution similar to what we have on live
        self._main_loop = create_main_loop()

        try:
            # Avoid filling an unread pipe while the main loop runs.
            # startProgram merges stderr into stdout by default.
            with tempfile.TemporaryFile() as output:
                cmd = ["/usr/libexec/anaconda/webui-desktop",
                       "-t", "default", "-r", str(int(self.remote)),
                       "-n", str(int(self.noauth))]
                proc = startProgram(cmd, stdout=output, reset_lang=False)

                log.debug("cockpit web view has been started")
                with open(self._viewer_pid_file, "w") as f:
                    f.write(repr(proc.pid))

                def on_process_closed(pid, status):
                    # GLib reaps the child; don't wait for it again through Popen.
                    proc.returncode = os.waitstatus_to_exitcode(status)
                    self._webui_desktop_closed(pid, status)

                PidWatcher().watch_process(proc.pid, on_process_closed)
                self._watch_installation_end()
                self._main_loop.run()

                output.seek(0)
                for line in output.read().decode("utf-8").splitlines():
                    log.info(line)

        except OSError as e:
            log.error(".... %s", e)
            raise

        log.debug("web-ui: cockpit web view has finished running")

    def _watch_webui_on_live(self):
        """Watch webui-desktop script process on Live.

        The liveinst script starts webui-desktop early. Stop Anaconda when its
        browser window closes.
        """
        log.debug("web-ui: watching webui-desktop pid on live environment")
        pid = -1

        try:
            with open(self._viewer_pid_file, "tr") as f:
                pid = int(f.readline().strip())
        except ValueError as e:
            raise ValueError("Anaconda can't obtain pid of the web UI viewer application") from e

        if pid < 0:
            raise ValueError("Anaconda web UI viewer pid file seems to be broken")

        PidWatcher().watch_process(pid, self._webui_desktop_closed)

        self._main_loop = create_main_loop()
        self._watch_installation_end()
        self._main_loop.run()

        log.debug("web-ui: cockpit web view has finished running")

    def _watch_installation_end(self):
        """Exit when an automated installation ends, if the kickstart asks for it.

        A client exits on its own when it sees the end of an automated
        installation with a reboot or shutdown action. With the headless
        driver nobody has to be connected, so the backend does the same.
        It exits only for an explicit reboot or shutdown in the kickstart,
        and never after a failure, which is left on screen.
        """
        from pyanaconda.flags import flags

        if not flags.automatedInstall:
            return

        timeout_add_seconds(INSTALLATION_END_POLL_INTERVAL, self._check_installation_end)

    def _check_installation_end(self):
        """Check the end of the installation.

        :return: True to check again, False to stop checking
        """
        from pykickstart.constants import KS_REBOOT, KS_SHUTDOWN

        from pyanaconda.modules.common.constants.installation import InstallationStatus
        from pyanaconda.modules.common.constants.services import BOSS, RUNTIME
        from pyanaconda.modules.common.structures.reboot import RebootData

        try:
            status = BOSS.get_proxy().InstallationStatus

            if status in (InstallationStatus.NOT_STARTED, InstallationStatus.RUNNING):
                return True

            if status != InstallationStatus.SUCCEEDED:
                log.debug("web-ui: the installation has not succeeded, staying.")
                return False

            reboot_data = RebootData.from_structure(RUNTIME.get_proxy().Reboot)
        except Exception as e:  # pylint: disable=broad-except
            log.warning("web-ui: cannot check the end of the installation: %s", e)
            return True

        if reboot_data.action in (KS_REBOOT, KS_SHUTDOWN):
            log.info("web-ui: the installation has succeeded, exiting as the kickstart asks.")
            self._main_loop.quit()
        else:
            log.debug("web-ui: the installation has succeeded, no reboot was requested.")

        return False

    def _webui_desktop_closed(self, pid, status):
        if status != 0:
            log.warning("web-ui: the webui-desktop script ended abruptly!")

        log.debug("web-ui: closing main loop")

        self._main_loop.quit()

    @property
    def meh_interface(self):
        return self._meh_interface

    @property
    def tty_num(self):
        return 6

    def showError(self, message):
        """Print the error."""
        self._print_message(message)

    def showDetailedError(self, message, details, buttons=None):
        """Print the detailed error."""
        self._print_message(message + "\n\n" + details)
        return False

    def showYesNoQuestion(self, message):
        """Answer no by default."""
        log.debug("Skipping the following question: %s", message)
        return False
