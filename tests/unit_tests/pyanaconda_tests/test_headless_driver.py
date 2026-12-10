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
import unittest
from unittest.mock import Mock, PropertyMock, create_autospec, patch

from pyanaconda.headless_driver import (
    DriverDecision,
    HeadlessDriver,
    apply_kickstart_storage,
    run_headless_driver,
    wait_for_headless_driver,
)
from pyanaconda.modules.common.structures.completeness import IncompletenessReason
from pyanaconda.modules.common.structures.validation import ValidationReport

BUSY = IncompletenessReason.for_busy("storage.scanning", "Scanning.")
UNSET = IncompletenessReason.for_unconfigured("storage.no-root-device", "No root.")


def create_boss(reasons_sequence, ready_sequence):
    """Create a Boss proxy that answers with the given sequences.

    A dasbus proxy is generated from the remote interface, so there is no
    class to spec it against; the spec is limited to the members used.

    :param reasons_sequence: a list of lists of IncompletenessReason, one per read
    :param ready_sequence: a list of booleans, one per read
    :return: a mocked Boss proxy
    """
    boss = Mock(spec=["BlockingReasons", "ReadyToInstall"])
    type(boss).BlockingReasons = PropertyMock(side_effect=[
        IncompletenessReason.to_structure_list(reasons) for reasons in reasons_sequence
    ])
    type(boss).ReadyToInstall = PropertyMock(side_effect=ready_sequence)
    return boss


class HeadlessDriverTestCase(unittest.TestCase):
    """Test the headless driver."""

    def setUp(self):
        self.sleep = Mock(spec=lambda seconds: None)
        self.messages = []

    def _create_driver(self, boss, appliers=()):
        return HeadlessDriver(
            boss,
            appliers=appliers,
            report=self.messages.append,
            sleep=self.sleep,
        )

    def test_ready(self):
        """Test a settled system that is ready."""
        boss = create_boss([[], []], [True])

        decision = self._create_driver(boss).decide()

        assert decision.ready is True
        assert decision.get_messages() == []
        self.sleep.assert_not_called()

    def test_waits_while_busy(self):
        """Test that the driver waits while something is busy."""
        boss = create_boss([[BUSY], [BUSY], [], []], [True])

        decision = self._create_driver(boss).decide()

        assert decision.ready is True
        assert self.sleep.call_count == 2
        assert len(self.messages) == 1
        assert "Scanning." in self.messages[0]

    def test_not_ready(self):
        """Test that a settled, incomplete system reports why."""
        boss = create_boss([[UNSET], [UNSET]], [False])

        decision = self._create_driver(boss).decide()

        assert decision.ready is False
        assert [r.id for r in decision.reasons] == ["storage.no-root-device"]
        assert decision.get_messages() == ["No root."]

    def test_apply_before_readiness(self):
        """Test that the configuration is applied before the readiness is read.

        Storage reports no root device until a partitioning is applied.
        """
        boss = create_boss([[UNSET], []], [True])
        calls = []

        def applier():
            calls.append("apply")
            return []

        decision = self._create_driver(boss, appliers=[applier]).decide()

        assert calls == ["apply"]
        assert decision.ready is True

    def test_apply_errors_block(self):
        """Test that errors of the apply block the installation."""
        boss = create_boss([[], []], [True])

        decision = self._create_driver(boss, appliers=[lambda: ["Not enough space."]]).decide()

        assert decision.ready is False
        assert decision.get_messages() == ["Not enough space."]

    def test_readiness_read_again_if_inconsistent(self):
        """Test that two reads that disagree are read again."""
        # Settled with no reasons, but not ready: something changed in between.
        boss = create_boss([[], [], [UNSET]], [False, False])

        decision = self._create_driver(boss).decide()

        assert decision.ready is False
        assert [r.id for r in decision.reasons] == ["storage.no-root-device"]

    def test_on_wait_called_while_busy(self):
        """Test that a client can process its events while the driver waits."""
        boss = create_boss([[BUSY], [], []], [True])
        on_wait = Mock(spec=lambda: None)

        HeadlessDriver(boss, on_wait=on_wait, sleep=self.sleep, report=self.messages.append).decide()

        on_wait.assert_called_once_with()


class ApplyKickstartStorageTestCase(unittest.TestCase):
    """Test the apply of the kickstart storage."""

    @patch("pyanaconda.ui.lib.storage.apply_partitioning")
    @patch("pyanaconda.ui.lib.storage.find_partitioning")
    @patch("pyanaconda.modules.common.constants.services.STORAGE.get_proxy")
    def test_nothing_configured(self, get_proxy, find_partitioning, apply_partitioning):
        """Test that nothing is applied without a configured partitioning."""
        get_proxy.return_value.CreatedPartitioning = []

        assert apply_kickstart_storage() == []
        find_partitioning.assert_not_called()
        apply_partitioning.assert_not_called()

    @patch("pyanaconda.ui.lib.storage.apply_partitioning")
    @patch("pyanaconda.ui.lib.storage.find_partitioning")
    @patch("pyanaconda.modules.common.constants.services.STORAGE.get_proxy")
    def test_configured(self, get_proxy, find_partitioning, apply_partitioning):
        """Test that the configured partitioning is applied and errors returned."""
        get_proxy.return_value.CreatedPartitioning = ["/org/fedoraproject/Anaconda/Modules/Storage/Partitioning/1"]
        report = ValidationReport()
        report.error_messages = ["Not enough space."]
        report.warning_messages = ["Small /boot."]
        apply_partitioning.return_value = report
        messages = []

        assert apply_kickstart_storage(report=messages.append) == ["Not enough space."]
        apply_partitioning.assert_called_once()
        assert apply_partitioning.call_args.kwargs["partitioning"] is find_partitioning.return_value
        assert messages == ["Small /boot."]


class HeadlessDriverChecksTestCase(unittest.TestCase):
    """Test the checks of the headless driver."""

    def test_checks_run_on_ready_system(self):
        """Test that the checks run on a ready system and their errors block."""
        boss = create_boss([[], []], [True])

        decision = HeadlessDriver(boss, checks=[lambda: ["No space."]]).decide()

        assert decision.ready is False
        assert decision.get_messages() == ["No space."]

    def test_checks_skipped_on_incomplete_system(self):
        """Test that the checks do not run when the modules are not ready."""
        boss = create_boss([[UNSET], [UNSET]], [False])
        calls = []

        HeadlessDriver(boss, checks=[lambda: calls.append(1) or []]).decide()

        assert calls == []


class RunHeadlessDriverTestCase(unittest.TestCase):
    """Test the run of the headless driver."""

    def _run(self, decision, pause_at_summary=False, error=None):
        """Run the driver with a mocked decision and return what happened."""
        driver = create_autospec(HeadlessDriver, instance=True)
        driver.decide.side_effect = error
        driver.decide.return_value = decision

        with patch("pyanaconda.headless_driver.HeadlessDriver", return_value=driver), \
                patch("pyanaconda.headless_driver.start_installation") as start, \
                patch("pyanaconda.modules.common.constants.services.BOSS.get_proxy"), \
                patch("pyanaconda.core.configuration.anaconda.conf") as conf:
            conf.runtime.pause_at_summary = pause_at_summary
            result = run_headless_driver(payload=None, report=self.messages.append)

        return result, start

    def setUp(self):
        self.messages = []

    def test_ready_starts(self):
        """Test that a ready system starts the installation."""
        result, start = self._run(DriverDecision(ready=True))

        start.assert_called_once()
        assert result.started is True
        assert wait_for_headless_driver() is result

    def test_pause_at_summary_does_not_start(self):
        """Test that the driver does not start when asked to pause."""
        result, start = self._run(DriverDecision(ready=True), pause_at_summary=True)

        start.assert_not_called()
        assert result.ready is True
        assert result.started is False

    def test_not_ready_reports(self):
        """Test that a system that is not ready is reported, not started."""
        result, start = self._run(DriverDecision(ready=False, reasons=[UNSET]))

        start.assert_not_called()
        assert result.started is False
        assert "No root." in self.messages[-1]

    def test_driver_failure_leaves_it_to_clients(self):
        """Test that a failure of the driver starts nothing."""
        result, start = self._run(None, error=RuntimeError("Broken."))

        start.assert_not_called()
        assert result is None
        assert wait_for_headless_driver() is None
