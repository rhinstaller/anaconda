#
# Copyright (C) 2024  Red Hat, Inc.
#
# This copyrighted material is made available to anyone wishing to use,
# modify, copy, or redistribute it subject to the terms and conditions
# of the GNU General Public License v.2.  A copy of this license should
# have been included with this program.  If not, you may obtain a copy
# of the License from
#
#     http://www.gnu.org/licenses/old-licenses/gpl-2.0.txt
#
# This copyrighted material is made available to anyone wishing to use,
# modify, copy, or redistribute it subject to the terms and conditions
# of the GNU General Public License v.2.  This program is distributed in
# the hope that it will be useful, but WITHOUT ANY WARRANTY expressed
# or implied.  See the GNU General Public License for more details.
# You should have received a copy of the GNU General Public License
# along with this program; if not, write to the Free Software
# Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston,
# MA 02110-1301, USA.  Any Red Hat trademarks that are incorporated
# in the source code or documentation are not subject to the GNU
# General Public License and may only be used or replicated with the
# express permission of Red Hat, Inc.
#
import os
from unittest import TestCase
from unittest.mock import patch

from pyanaconda.display import start_user_systemd


class DisplayUtilsTestCase(TestCase):
    """Test the display utils."""

    @patch("pyanaconda.display.conf")
    @patch("pyanaconda.display.util")
    def test_start_user_systemd_disabled(self, util_mock, conf_mock):
        """Don't start the user instance of systemd outside of a boot.iso."""
        conf_mock.system.can_start_user_systemd = False
        start_user_systemd()

        util_mock.execWithRedirect.assert_not_called()

    @patch("pyanaconda.display.conf")
    @patch("pyanaconda.display.util")
    def test_start_user_systemd_enabled(self, util_mock, conf_mock):
        """Start a user instance of systemd on a boot.iso."""
        conf_mock.system.can_start_user_systemd = True
        util_mock.execWithRedirect.return_value = 0

        start_user_systemd()

        util_mock.execWithRedirect.assert_called_once_with(
            "systemctl",
            ["start", "user@{}.service".format(os.geteuid())]
        )
