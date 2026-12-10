#
# Decide whether an automated installation may start, without a client.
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
"""The headless driver.

The driver owns the decision to start an automated installation and
nothing after it. It does not start the installation: a client still calls
Boss.InstallWithTasks and owns progress, errors and reboot.

It asks the modules, through the Boss, and judges nothing itself:

1. Wait until no module is busy.
2. Apply the configuration that has to take effect before it can be
   judged. Storage reports no root device until a partitioning is applied,
   so the readiness can only be read after the apply.
3. Wait until no module is busy again, then read the readiness.
4. If ready, run the checks that are not module completeness yet.

run_headless_driver then starts the installation itself, unless the user
asked to pause at the summary, so an automated installation needs no
client at all. Clients attach to the running installation.
"""
import time

from pyanaconda.anaconda_loggers import get_module_logger
from pyanaconda.modules.common.constants.completeness import IncompletenessKind
from pyanaconda.modules.common.structures.completeness import IncompletenessReason

log = get_module_logger(__name__)

__all__ = [
    "DriverDecision",
    "HeadlessDriver",
    "apply_kickstart_storage",
    "check_space",
    "run_headless_driver",
    "start_headless_driver",
    "wait_for_headless_driver",
]

THREAD_HEADLESS_DRIVER = "AnaHeadlessDriverThread"


class DriverDecision:
    """The decision of the headless driver."""

    def __init__(self, ready, reasons=(), apply_errors=(), check_errors=()):
        """Create a decision.

        :param bool ready: may the installation start?
        :param reasons: a list of IncompletenessReason that block it
        :param apply_errors: a list of error messages from the apply
        :param check_errors: a list of error messages from the checks
        """
        self.ready = ready
        self.reasons = list(reasons)
        self.apply_errors = list(apply_errors)
        self.check_errors = list(check_errors)
        # Set by run_headless_driver.
        self.started = False

    def get_messages(self):
        """Return the messages that explain why the installation cannot start.

        :return: a list of strings
        """
        return [r.message for r in self.reasons] + self.apply_errors + self.check_errors

    def __repr__(self):
        return "DriverDecision(ready={}, started={}, reasons={}, errors={})".format(
            self.ready, self.started, [r.id for r in self.reasons],
            self.apply_errors + self.check_errors
        )


class HeadlessDriver:
    """Decide whether an automated installation may start."""

    def __init__(self, boss_proxy, appliers=(), checks=(), report=None, on_wait=None,
                 sleep=time.sleep, poll_interval=1, report_interval=30):
        """Create a driver.

        :param boss_proxy: a DBus proxy of the Boss
        :param appliers: callables that apply the configuration; each returns
                         a list of error messages
        :param checks: callables run only on a ready system; each returns a
                       list of error messages. For checks that no module
                       owns yet, like the free space for the payload.
        :param report: a callback for messages for the user, defaults to the log
        :param on_wait: a callback called on every poll, for example to let a
                        client process its events
        :param sleep: a function to sleep with
        :param poll_interval: seconds between two polls
        :param report_interval: seconds between two reports of what is busy
        """
        self._boss = boss_proxy
        self._appliers = list(appliers)
        self._checks = list(checks)
        self._report = report or log.info
        self._on_wait = on_wait
        self._sleep = sleep
        self._poll_interval = poll_interval
        self._report_interval = report_interval

    def decide(self):
        """Decide whether the installation may start.

        :return: a DriverDecision
        """
        self.wait_until_settled()

        apply_errors = []
        for applier in self._appliers:
            apply_errors.extend(applier())

        ready, reasons = self.read_readiness()

        check_errors = []
        if ready and not apply_errors:
            for check in self._checks:
                check_errors.extend(check())

        decision = DriverDecision(
            ready=ready and not apply_errors and not check_errors,
            reasons=reasons,
            apply_errors=apply_errors,
            check_errors=check_errors,
        )
        log.info("The headless driver decided: %s", decision)
        return decision

    def wait_until_settled(self):
        """Wait until no blocking reason is busy.

        There is no timeout. A busy reason means that waiting resolves it,
        and a module that hangs already blocks the installation today. The
        busy reasons are reported regularly, so a hung module is visible.

        :return: the blocking reasons, none of them busy
        """
        waited = 0
        next_report = 0

        while True:
            reasons = self._get_blocking_reasons()
            busy = [r for r in reasons if r.kind == IncompletenessKind.BUSY]

            if not busy:
                return reasons

            if waited >= next_report:
                self._report("Waiting for: {}".format(
                    "; ".join("{} ({})".format(r.message, r.module_name) for r in busy)
                ))
                next_report = waited + self._report_interval

            if self._on_wait:
                self._on_wait()

            self._sleep(self._poll_interval)
            waited += self._poll_interval

    def read_readiness(self):
        """Read the readiness of a settled system.

        ReadyToInstall and BlockingReasons are two reads, so a module can
        change between them. Read again until they agree: ready if and only
        if nothing blocks.

        :return: a tuple of (is ready, the blocking reasons)
        """
        while True:
            reasons = self.wait_until_settled()
            ready = self._boss.ReadyToInstall

            if ready == (not reasons):
                return ready, reasons

            log.debug("The readiness changed while it was read, reading it again.")

    def _get_blocking_reasons(self):
        return IncompletenessReason.from_structure_list(self._boss.BlockingReasons)


def apply_kickstart_storage(report=None):
    """Apply the partitioning that the kickstart configured, if any.

    FIXME: This uses the helpers of the user interfaces until the Storage
    module can apply its own selected partitioning (ApplyWithTask).

    :param report: a callback for messages for the user
    :return: a list of error messages
    """
    from pyanaconda.modules.common.constants.services import STORAGE
    from pyanaconda.ui.lib.storage import (
        apply_partitioning,
        find_partitioning,
        reset_storage,
    )

    if not STORAGE.get_proxy().CreatedPartitioning:
        log.debug("No partitioning was configured, nothing to apply.")
        return []

    validation_report = apply_partitioning(
        partitioning=find_partitioning(),
        show_message_cb=report or log.info,
        reset_storage_cb=lambda: reset_storage(scan_all=True),
    )

    for message in validation_report.warning_messages:
        (report or log.warning)(message)

    return list(validation_report.error_messages)


def check_space(payload):
    """Check that the configured storage has space for the payload.

    FIXME: No module owns this yet. It was a check of the text hub.

    :param payload: the payload of the main process
    :return: a list of error messages
    """
    from pyanaconda.core.configuration.anaconda import conf
    from pyanaconda.ui.lib.space import DirInstallSpaceChecker, FileSystemSpaceChecker

    if conf.target.is_directory:
        checker = DirInstallSpaceChecker(payload)
    else:
        checker = FileSystemSpaceChecker(payload)

    if checker.check():
        return []

    return [checker.error_message]


def start_installation(boss_proxy):
    """Start the installation, as a client would.

    :param boss_proxy: a DBus proxy of the Boss
    """
    from pyanaconda.modules.common.constants.services import BOSS

    task_path = boss_proxy.InstallWithTasks()[0]
    BOSS.get_proxy(task_path).Start()
    log.info("The headless driver has started the installation.")


# The decision of the driver run, for the clients that start with it.
_decision = None


def run_headless_driver(payload, report=print):
    """Decide whether the automated installation may start, and start it.

    It does not start the installation if the user asked to pause at the
    summary; a client starts it then. A failure of the driver itself never
    starts anything, and leaves the decision to the clients.

    :param payload: the payload of the main process
    :param report: a callback for messages for the user
    :return: a DriverDecision or None if the driver failed
    """
    global _decision  # pylint: disable=global-statement

    from pyanaconda.core.configuration.anaconda import conf
    from pyanaconda.modules.common.constants.services import BOSS

    try:
        boss_proxy = BOSS.get_proxy()
        driver = HeadlessDriver(
            boss_proxy,
            appliers=[lambda: apply_kickstart_storage(report=report)],
            checks=[lambda: check_space(payload)],
            report=report,
        )
        decision = driver.decide()

        if not decision.ready:
            report("The installation cannot start:\n{}".format(
                "\n".join(decision.get_messages())
            ))
        elif conf.runtime.pause_at_summary:
            log.info("Not starting the installation: asked to pause at the summary.")
        else:
            start_installation(boss_proxy)
            decision.started = True

    except Exception:  # pylint: disable=broad-except
        log.exception("The headless driver has failed, leaving the decision to the clients.")
        decision = None

    _decision = decision
    return decision


def start_headless_driver(payload):
    """Run the headless driver in a thread.

    :param payload: the payload of the main process
    """
    from pyanaconda.core.threads import thread_manager

    thread_manager.add_thread(
        name=THREAD_HEADLESS_DRIVER,
        target=run_headless_driver,
        args=(payload,),
    )


def wait_for_headless_driver():
    """Wait for the headless driver and return its decision.

    :return: a DriverDecision or None if the driver failed or did not run
    """
    from pyanaconda.core.threads import thread_manager

    thread_manager.wait(THREAD_HEADLESS_DRIVER)
    return _decision
