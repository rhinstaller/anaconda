#
# Copyright (C) 2019  Red Hat, Inc.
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
# Red Hat Author(s): Vendula Poncova <vponcova@redhat.com>
#
import tempfile
import unittest
from unittest.mock import Mock, PropertyMock, patch

import pytest
from blivet.devices import (
    DASDDevice,
    DiskDevice,
    FcoeDiskDevice,
    LUKSDevice,
    LVMVolumeGroupDevice,
    NVMeFabricsNamespaceDevice,
    OpticalDevice,
    PartitionDevice,
    StorageDevice,
    StratisPoolDevice,
    ZFCPDiskDevice,
    iScsiDiskDevice,
)
from blivet.devices.disk import NVMeController
from blivet.errors import FSError, StorageError
from blivet.formats import DeviceFormat, device_formats, get_format
from blivet.formats.fs import FS, Iso9660FS
from blivet.formats.luks import LUKS
from blivet.size import Size
from dasbus.typing import *  # pylint: disable=wildcard-import

from pyanaconda.core.kernel import KernelArguments
from pyanaconda.modules.common.errors.storage import (
    MountFilesystemError,
    UnknownDeviceError,
)
from pyanaconda.modules.common.structures.storage import (
    DeviceFormatData,
    MountPointConstraintsData,
)
from pyanaconda.modules.storage.devicetree import (
    DeviceTreeModule,
    create_storage,
    utils,
)
from pyanaconda.modules.storage.devicetree.devicetree_interface import (
    DeviceTreeInterface,
)
from pyanaconda.modules.storage.devicetree.populate import FindDevicesTask
from pyanaconda.modules.storage.devicetree.rescue import (
    FindExistingSystemsTask,
    MountExistingSystemTask,
)
from pyanaconda.modules.storage.devicetree.root import Root
from tests.unit_tests.pyanaconda_tests import (
    check_task_creation,
    patch_dbus_publish_object,
)


class DeviceTreeInterfaceTestCase(unittest.TestCase):
    """Test DBus interface of the device tree handler."""

    def setUp(self):
        self.maxDiff = None
        self.module = DeviceTreeModule()
        self.interface = DeviceTreeInterface(self.module)

        # Set the storage.
        self.module.on_storage_changed(create_storage())

    def test_publication(self):
        """Check the DBus representation."""
        assert isinstance(self.module.for_publication(), DeviceTreeInterface)

    @property
    def storage(self):
        """Get the storage object."""
        return self.module.storage

    def _add_device(self, device):
        """Add a device to the device tree."""
        self.storage.devicetree._add_device(device)

    def _remove_device(self, device):
        """Remove a device from the device tree."""
        self.storage.devicetree._remove_device(device)

    def test_get_attribute(self):
        """Test the _get_attribute method."""
        value = None
        assert self.module._get_attribute(value, "x") is None

        value = Mock(x=None)
        assert self.module._get_attribute(value, "x") is None

        value = Mock(x="")
        assert self.module._get_attribute(value, "x") is None

        value = Mock(x=0)
        assert self.module._get_attribute(value, "x") == "0"

        value = Mock(x=1)
        assert self.module._get_attribute(value, "x") == "1"

        value = Mock(x="test")
        assert self.module._get_attribute(value, "x") == "test"

    def test_get_attribute_list(self):
        """Test the _get_attribute_list method."""
        values = []
        assert self.module._get_attribute_list(values, "x") is None

        values = [None, Mock(x=None), Mock(x="")]
        assert self.module._get_attribute_list(values, "x") is None

        values = [Mock(x=0)]
        assert self.module._get_attribute_list(values, "x") == "0"

        values = [Mock(x=1), Mock(x=0)]
        assert self.module._get_attribute_list(values, "x") == "0, 1"

        values = [Mock(x=1), Mock(x=0), Mock(x=2)]
        assert self.module._get_attribute_list(values, "x") == "0, 1, 2"

        values = [Mock(x=1), Mock(x=0), Mock(x=2), Mock(x=0), Mock(x=1)]
        assert self.module._get_attribute_list(values, "x") == "0, 1, 2"

    def test_get_root_device(self):
        """Test GetRootDevice."""
        assert self.interface.GetRootDevice() == ""

        self._add_device(StorageDevice("dev1", fmt=get_format("ext4", mountpoint="/")))
        self._add_device(StorageDevice("dev2", fmt=get_format("ext4", mountpoint="/home")))

        assert self.interface.GetRootDevice() == "dev1"

    def test_get_devices(self):
        """Test GetDevices."""
        assert self.interface.GetDevices() == []

        self._add_device(DiskDevice(
            "dev1",
            fmt=get_format("ext4"),
            size=Size("10 GiB")
        ))

        self._add_device(StorageDevice(
            "dev2",
            fmt=get_format("ext4"),
            size=Size("10 GiB")
        ))

        self._add_device(LVMVolumeGroupDevice(
            "dev3",
            size=Size("10 GiB")
        ))

        # for disks and "generic" devices device ID is just name, for LVM
        # VGs its "LVM-"" + name
        assert self.interface.GetDevices() == ["dev1", "dev2", "LVM-dev3"]

    def test_get_disks(self):
        """Test GetDisks."""
        assert self.interface.GetDisks() == []

        self._add_device(DiskDevice(
            "dev1",
            fmt=get_format("ext4"),
            exists=True,
            size=Size("10 GiB"))
        )

        assert self.interface.GetDisks() == ["dev1"]

    def test_get_mount_points(self):
        """Test GetMountPoints."""
        assert self.interface.GetMountPoints() == {}

        self._add_device(StorageDevice("dev1", fmt=get_format("ext4", mountpoint="/")))
        self._add_device(StorageDevice("dev2", fmt=get_format("ext4", mountpoint="/home")))

        assert self.interface.GetMountPoints() == {
            "/": "dev1",
            "/home": "dev2"
        }

    def test_get_device_data(self):
        """Test GetDeviceData."""
        self._add_device(DiskDevice(
            "dev1",
            fmt=get_format("ext4"),
            size=Size("10 MiB"),
            serial="SERIAL_ID",
            vendor="VENDOR_ID",
            model="MODEL_ID",
            bus="BUS_ID",
            wwn="0x0000000000000000",
            uuid="1234-56-7890"
        ))

        assert self.interface.GetDeviceData("dev1") == {
            'type': get_variant(Str, 'disk'),
            'name': get_variant(Str, 'dev1'),
            'device-id': get_variant(Str, 'dev1'),
            'path': get_variant(Str, '/dev/dev1'),
            'size': get_variant(UInt64, Size("10 MiB").get_bytes()),
            'is-disk': get_variant(Bool, True),
            'protected': get_variant(Bool, False),
            'removable': get_variant(Bool, False),
            'parents': get_variant(List[Str], []),
            'children': get_variant(List[Str], []),
            'links': get_variant(List[Str], []),
            'attrs': get_variant(Dict[Str, Str], {
                "serial": "SERIAL_ID",
                "vendor": "VENDOR_ID",
                "model": "MODEL_ID",
                "bus": "BUS_ID",
                "wwn": "0x0000000000000000",
                "uuid": "1234-56-7890"
            }),
            'description': get_variant(
                Str, "VENDOR_ID MODEL_ID 0x0000000000000000"
            )
        }

    def test_get_unknown_device_data(self):
        """Test GetDeviceData for unknown."""
        with pytest.raises(UnknownDeviceError):
            self.interface.GetDeviceData("dev1")

    def test_get_dasd_device_data(self):
        """Test GetDeviceData for DASD."""
        self._add_device(DASDDevice(
            "dev1",
            fmt=get_format("ext4"),
            size=Size("10 GiB"),
            busid="0.0.0201"
        ))

        data = self.interface.GetDeviceData("dev1")
        assert data['type'] == get_variant(Str, 'dasd')
        assert data['attrs'] == get_variant(Dict[Str, Str], {
            "bus-id": "0.0.0201"
        })

    def test_get_fcoe_device_data(self):
        """Test GetDeviceData for FCoE."""
        self._add_device(FcoeDiskDevice(
            "dev1",
            fmt=get_format("disklabel"),
            size=Size("10 GiB"),
            nic=None,
            identifier=None,
            id_path="pci-0000:00:00.0-bla-1"
        ))

        data = self.interface.GetDeviceData("dev1")
        assert data['type'] == get_variant(Str, 'fcoe')
        assert data['attrs'] == get_variant(Dict[Str, Str], {
            "path-id": "pci-0000:00:00.0-bla-1"
        })

    def test_get_iscsi_device_data(self):
        """Test GetDeviceData for iSCSI."""
        self._add_device(iScsiDiskDevice(
            "dev1",
            fmt=get_format("disklabel"),
            size=Size("10 GiB"),
            port="3260",
            initiator="iqn.1994-05.com.redhat:blabla",
            lun="0",
            target="iqn.2014-08.com.example:t1",
            id_path="pci-0000:00:00.0-bla-1",
            node=None,
            ibft=None,
            nic=None,
            offload=None,
            name=None,
            address=None,
            iface=None
        ))

        data = self.interface.GetDeviceData("dev1")
        assert data['type'] == get_variant(Str, 'iscsi')
        assert data['attrs'] == get_variant(Dict[Str, Str], {
            "port": "3260",
            "initiator": "iqn.1994-05.com.redhat:blabla",
            "lun": "0",
            "target": "iqn.2014-08.com.example:t1",
            "path-id": "pci-0000:00:00.0-bla-1"
        })

    def test_get_nvme_fabrics_device_data(self):
        """Test GetDeviceData for NVMe Fabrics."""
        dev = NVMeFabricsNamespaceDevice(
            "nvme4n1",
            fmt=get_format("ext4"),
            size=Size("10 GiB"),
            nsid=5,
            eui64="eui.f04xxxxxxxxx0000000100000001",
            nguid="0xf04xxxxxxxxx0000000100000001"
        )
        ctrl1 = NVMeController(
            id=124,
            name='nvme1',
            nvme_ver='1.0',
            serial='80BgLFM7xMoBLABLABLA',
            transport='fc',
            transport_address='0x10000000',
            subsysnqn='nqn.1992-08.com.example:blabla:subsystem.nvme_4',
        )
        ctrl2 = NVMeController(
            id=123,
            name='nvme2',
            nvme_ver='1.0',
            serial='80BgLFM7xMoBLABLABLA',
            transport='fc',
            transport_address='0x20000000',
            subsysnqn='nqn.1992-08.com.example:blabla:subsystem.nvme_4',
        )
        ctrl3 = NVMeController(
            id=126,
            name='nvme3',
            nvme_ver='1.0',
            serial='80BgLFM7xMoBLABLABLA',
            transport='fc',
            transport_address='0x30000000',
            subsysnqn='nqn.1992-08.com.example:blabla:subsystem.nvme_4',
        )
        dev._controllers = [ctrl1, ctrl2, ctrl3]
        self._add_device(dev)

        data = self.interface.GetDeviceData("nvme4n1")
        assert data['type'] == get_variant(Str, 'nvme-fabrics')
        assert data['attrs'] == get_variant(Dict[Str, Str], {
            "nsid": "5",
            "eui64": "eui.f04xxxxxxxxx0000000100000001",
            "nguid": "0xf04xxxxxxxxx0000000100000001",
            "controllers-id": "123, 124, 126",
            "transports-type": "fc",
            "transports-address": "0x10000000, 0x20000000, 0x30000000",
            "subsystems-nqn": "nqn.1992-08.com.example:blabla:subsystem.nvme_4",
        })

    def test_get_zfcp_device_data(self):
        """Test GetDeviceData for zFCP."""
        self._add_device(ZFCPDiskDevice(
            "dev1",
            fmt=get_format("ext4"),
            size=Size("10 GiB"),
            fcp_lun="0x5719000000000000",
            wwpn="0x5005076300c18154",
            hba_id="0.0.010a",
            id_path="ccw-0.0.010a-fc-0x5005076300c18154-lun-0x5719000000000000"
        ))

        data = self.interface.GetDeviceData("dev1")
        assert data['type'] == get_variant(Str, 'zfcp')
        assert data['attrs'] == get_variant(Dict[Str, Str], {
            "fcp-lun": "0x5719000000000000",
            "wwpn": "0x5005076300c18154",
            "hba-id": "0.0.010a",
            "path-id": "ccw-0.0.010a-fc-0x5005076300c18154-lun-0x5719000000000000"
        })

    def test_get_parted_device_data(self):
        sda1 = PartitionDevice(
            "dev1",
            size=Size("500 MiB"),
            fmt=get_format("ext4", exists=True)
        )
        self._add_device(sda1)

        with patch.object(PartitionDevice,
                          'part_type_name',
                          new_callable=PropertyMock) as mock_part_type_name:
            mock_part_type_name.return_value = "Microsoft reserved partition"

            data = self.interface.GetDeviceData("dev1")
            assert data['attrs']['partition-type-name'] == "Microsoft reserved partition"
            assert data['attrs']['isleaf'] == "True"

    def test_get_stratis_pool_device_data(self):
        dev1 = StorageDevice("dev1", size=Size("50 GiB"))
        self._add_device(dev1)

        pool = StratisPoolDevice(
            "pool1",
            size=Size("50 GiB"),
            parents=[dev1],
            exists=True,
            encrypted=True,
        )
        self._add_device(pool)

        data = self.interface.GetDeviceData("STRATIS-pool1")
        assert data['attrs']['encrypted'] == "True"
        assert data['attrs']['has_key'] == "False"

    def test_get_format_data(self):
        """Test GetFormatData."""
        fmt1 = get_format(
            "ext4",
            uuid="1234-56-7890",
            label="LABEL",
            mountpoint="/home"
        )
        dev1 = StorageDevice(
            "dev1",
            fmt=fmt1,
            size=Size("10 GiB")
        )
        self._add_device(dev1)

        assert self.interface.GetFormatData(dev1.device_id) == {
            'type': get_variant(Str, 'ext4'),
            'mountable': get_variant(Bool, True),
            'formattable': get_variant(Bool, True),
            'attrs': get_variant(Dict[Str, Str], {
                "uuid": "1234-56-7890",
                "label": "LABEL",
                "mount-point": "/home"
            }),
            'description': get_variant(Str, 'ext4'),
        }

        fmt2 = get_format(
            "luks"
        )
        dev2 = StorageDevice(
            "dev2",
            fmt=fmt2,
            size=Size("10 GiB")
        )
        self._add_device(dev2)

        assert self.interface.GetFormatData(dev2.device_id) == {
            'type': get_variant(Str, 'luks'),
            'mountable': get_variant(Bool, False),
            'formattable': get_variant(Bool, True),
            'attrs': get_variant(Dict[Str, Str], {'has_key': 'False'}),
            'description': get_variant(Str, 'LUKS'),
        }

        fmt3 = get_format(
            ""
        )
        dev3 = StorageDevice(
            "dev3",
            parents=[dev1],
            fmt=fmt3,
            size=Size("10 GiB")
        )
        self._add_device(dev3)

        assert self.interface.GetFormatData(dev3.device_id) == {
            'type': get_variant(Str, ''),
            'mountable': get_variant(Bool, False),
            'formattable': get_variant(Bool, False),
            'description': get_variant(Str, 'Unknown'),
            'attrs': get_variant(Dict[Str, Str], {}),
        }

    def test_get_format_type_data(self):
        """Test GetFormatTypeData."""
        assert self.interface.GetFormatTypeData("swap") == {
            'type': get_variant(Str, 'swap'),
            'mountable': get_variant(Bool, False),
            'formattable': get_variant(Bool, False),
            'attrs': get_variant(Dict[Str, Str], {}),
            'description': get_variant(Str, 'swap'),
        }

    def test_get_all_format_type_data(self):
        """Test GetFormatTypeData for all format types."""
        for format_type in device_formats:
            data = DeviceFormatData.from_structure(
                self.interface.GetFormatTypeData(format_type)
            )
            assert (format_type or "") == data.type

    def test_get_actions(self):
        """Test GetActions."""
        assert self.interface.GetActions() == []

        dev1 = DiskDevice(
            "dev1",
            fmt=get_format("disklabel"),
            size=Size("1 GiB"),
            vendor="VENDOR",
            model="MODEL"
        )

        self._add_device(dev1)
        self.storage.initialize_disk(dev1)
        dev1.format._label_type = "msdos"

        action_1 = {
            'action-type': 'create',
            'action-description': 'create format',
            'object-type': 'format',
            'object-description': 'partition table (MSDOS)',
            'device-id': dev1.device_id,
            'device-name': 'dev1',
            'device-description': 'VENDOR MODEL (dev1)',
            'attrs': {},
        }

        assert get_native(self.interface.GetActions()) == [
            action_1
        ]

        dev2 = StorageDevice(
            "dev2",
            fmt=get_format("ext4", mountpoint="/boot"),
            size=Size("500 MiB"),
            serial="SERIAL",
            exists=True
        )

        self._add_device(dev2)
        self.storage.destroy_device(dev2)

        action_2 = {
            'action-type': 'destroy',
            'action-description': 'destroy device',
            'object-type': 'device',
            'object-description': 'blivet',
            'device-id': dev2.device_id,
            'device-name': 'dev2',
            'device-description': 'dev2',
            'attrs': {
                'serial': 'SERIAL',
                'mount-point': '/boot'
            },
        }

        assert get_native(self.interface.GetActions()) == [
            action_2,
            action_1
          ]

        dev3 = PartitionDevice(
            "dev3",
            fmt=get_format("ext4", mountpoint="/home"),
            size=Size("500 MiB"),
            parents=[dev1]
        )

        self.storage.create_device(dev3)
        dev3.disk = dev1

        action_3 = {
            'action-type': 'create',
            'action-description': 'create device',
            'object-type': 'device',
            'object-description': 'partition',
            'device-id': dev3.device_id,
            'device-name': 'dev3',
            'device-description': 'dev3 on VENDOR MODEL',
            'attrs': {'mount-point': '/home'},
        }

        action_4 = {
            'action-type': 'create',
            'action-description': 'create format',
            'object-type': 'format',
            'object-description': 'ext4',
            'device-id': dev3.device_id,
            'device-name': 'dev3',
            'device-description': 'dev3 on VENDOR MODEL',
            'attrs': {'mount-point': '/home'},
        }

        assert get_native(self.interface.GetActions()) == [
            action_2,
            action_1,
            action_3,
            action_4,
          ]

    def test_get_supported_file_systems(self):
        """Test GetSupportedFileSystems."""
        result = self.interface.GetSupportedFileSystems()
        assert isinstance(result, list)
        assert len(result) != 0

        for fs in result:
            assert isinstance(fs, str)
            assert fs == get_format(fs).type

    def test_get_required_device_size(self):
        """Test GetRequiredDeviceSize."""
        assert self.interface.GetRequiredDeviceSize(0) == 0

        required_size = self.interface.GetRequiredDeviceSize(Size("10 B").get_bytes())
        assert Size("1 MiB").get_bytes() == required_size, Size(required_size)

        required_size = self.interface.GetRequiredDeviceSize(Size("10 KiB").get_bytes())
        assert Size("1 MiB").get_bytes() == required_size, Size(required_size)

        required_size = self.interface.GetRequiredDeviceSize(Size("1 GiB").get_bytes())
        assert Size("1280 MiB").get_bytes() == required_size, Size(required_size)

    def test_get_file_system_free_space(self):
        """Test GetFileSystemFreeSpace."""
        self._add_device(StorageDevice(
            "dev1",
            fmt=get_format("ext4", mountpoint="/"),
            size=Size("5 GiB"))
        )

        self._add_device(StorageDevice(
            "dev2",
            fmt=get_format("ext4", mountpoint="/usr"),
            size=Size("5 GiB"))
        )

        total_size = self.interface.GetFileSystemFreeSpace([])
        assert total_size == 0

        total_size = self.interface.GetFileSystemFreeSpace(["/", "/usr"])
        assert total_size < Size("10 GiB").get_bytes()
        assert total_size > Size("8 GiB").get_bytes()

    def test_get_free_space_for_system(self):
        """Test GetFreeSpaceForSystem."""
        self._add_device(StorageDevice(
            "dev1",
            fmt=get_format("ext4", mountpoint="/"),
            size=Size("5 GiB"))
        )

        self._add_device(StorageDevice(
            "dev2",
            fmt=get_format("ext4", mountpoint="/usr"),
            size=Size("5 GiB"))
        )

        # /home should not be counted in
        self._add_device(StorageDevice(
            "dev3",
            fmt=get_format("ext4", mountpoint="/home"),
            size=Size("5 GiB"))
        )

        total_size = self.interface.GetFreeSpaceForSystem([])
        assert total_size == 0

        total_size = self.interface.GetFreeSpaceForSystem(["/", "/usr"])
        assert total_size < Size("10 GiB").get_bytes()
        assert total_size > Size("8 GiB").get_bytes()

        # /var does not exist
        total_size = self.interface.GetFreeSpaceForSystem(["/", "/var"])
        assert total_size < Size("6 GiB").get_bytes()
        assert total_size > Size("4 GiB").get_bytes()

    @patch("blivet.formats.disklabel.DiskLabel.free", new_callable=PropertyMock)
    @patch("blivet.formats.disklabel.DiskLabel.get_platform_label_types")
    def test_get_disk_free_space(self, label_types, free):
        """Test GetDiskFreeSpace."""
        label_types.return_value = ["msdos", "gpt"]
        free.return_value = Size("4 GiB")

        self._add_device(DiskDevice(
            "dev1",
            fmt=get_format("disklabel", label_type="msdos"),
            size=Size("5 GiB"))
        )

        self._add_device(DiskDevice(
            "dev2",
            fmt=get_format("disklabel", label_type="gpt"),
            size=Size("5 GiB"))
        )

        self._add_device(DiskDevice(
            "dev3",
            fmt=get_format("disklabel", label_type="dasd"),
            size=Size("5 GiB")
        ))

        total_size = self.interface.GetDiskFreeSpace([])
        assert total_size == 0

        total_size = self.interface.GetDiskFreeSpace(["dev1", "dev2", "dev3"])
        assert total_size == Size("8 GiB").get_bytes()

        with pytest.raises(UnknownDeviceError):
            self.interface.GetDiskFreeSpace(["dev1", "dev2", "devX"])

    @patch("blivet.formats.disklabel.DiskLabel.get_platform_label_types")
    def test_get_disk_reclaimable_space(self, label_types):
        """Test GetDiskReclaimableSpace."""
        label_types.return_value = ["msdos", "gpt"]

        self._add_device(DiskDevice(
            "dev1",
            fmt=get_format("disklabel", label_type="msdos"),
            size=Size("5 GiB"))
        )

        self._add_device(DiskDevice(
            "dev2",
            fmt=get_format("disklabel", label_type="gpt"),
            size=Size("5 GiB"))
        )

        self._add_device(DiskDevice(
            "dev3",
            fmt=get_format("disklabel", label_type="dasd"),
            size=Size("5 GiB")
        ))

        total_size = self.interface.GetDiskReclaimableSpace([])
        assert total_size == 0

        # FIXME: Test on devices with a reclaimable space.
        total_size = self.interface.GetDiskReclaimableSpace(["dev1", "dev2", "dev3"])
        assert total_size == 0

        with pytest.raises(UnknownDeviceError):
            self.interface.GetDiskReclaimableSpace(["dev1", "dev2", "devX"])

    def test_get_disk_total_space(self):
        """Test GetDiskTotalSpace."""
        self._add_device(DiskDevice(
            "dev1",
            size=Size("5 GiB"))
        )

        self._add_device(DiskDevice(
            "dev2",
            size=Size("5 GiB"))
        )

        self._add_device(DiskDevice(
            "dev3",
            size=Size("5 GiB")
        ))

        total_size = self.interface.GetDiskTotalSpace(["dev1", "dev2"])
        assert total_size == Size("10 GiB").get_bytes()

    def test_resolve_device(self):
        """Test ResolveDevice."""
        self._add_device(DiskDevice("dev1"))

        assert self.interface.ResolveDevice("dev0") == ""
        assert self.interface.ResolveDevice("dev1") == "dev1"
        assert self.interface.ResolveDevice("/dev/dev1") == "dev1"

    def test_get_ancestors(self):
        """Test GetAncestors."""
        dev1 = StorageDevice("dev1")
        self._add_device(dev1)

        dev2 = StorageDevice("dev2", parents=[dev1])
        self._add_device(dev2)

        dev3 = StorageDevice("dev3", parents=[dev2])
        self._add_device(dev3)

        dev4 = StorageDevice("dev4")
        self._add_device(dev4)

        dev5 = StorageDevice("dev5", parents=[dev4])
        self._add_device(dev5)

        assert self.interface.GetAncestors(["dev1"]) == []
        assert self.interface.GetAncestors(["dev2"]) == ["dev1"]
        assert self.interface.GetAncestors(["dev3"]) == ["dev1", "dev2"]
        assert self.interface.GetAncestors(["dev2", "dev3"]) == ["dev1", "dev2"]
        assert self.interface.GetAncestors(["dev2", "dev5"]) == ["dev1", "dev4"]

    @patch.object(FS, "mount")
    def test_mount_device(self, mount):
        """Test MountDevice."""
        self._add_device(StorageDevice("dev1", fmt=get_format("ext4")))

        with tempfile.TemporaryDirectory() as d:
            self.interface.MountDevice("dev1", d, "")
            mount.assert_called_once_with(mountpoint=d, options=None)

        mount.side_effect = FSError("Fake error.")
        with pytest.raises(MountFilesystemError) as cm:
            self.interface.MountDevice("dev1", "/path", "")

        assert str(cm.value) == "Failed to mount dev1 at /path: Fake error."

    @patch.object(FS, "mount")
    def test_mount_device_with_options(self, mount):
        """Test MountDevice with options specified."""
        self._add_device(StorageDevice("dev1", fmt=get_format("ext4")))

        with tempfile.TemporaryDirectory() as d:
            self.interface.MountDevice("dev1", d, "ro,auto")
            mount.assert_called_once_with(mountpoint=d, options="ro,auto")

        mount.side_effect = FSError("Fake error.")
        with pytest.raises(MountFilesystemError) as cm:
            self.interface.MountDevice("dev1", "/path", "ro,auto")

        assert str(cm.value) == "Failed to mount dev1 at /path: Fake error."

    @patch.object(FS, "unmount")
    def test_unmount_device(self, unmount):
        """Test UnmountDevice."""
        self._add_device(StorageDevice("dev1", fmt=get_format("ext4")))

        with tempfile.TemporaryDirectory() as d:
            self.interface.UnmountDevice("dev1", d)
            unmount.assert_called_once_with(mountpoint=d)

        unmount.side_effect = FSError("Fake error.")
        with pytest.raises(MountFilesystemError) as cm:
            self.interface.UnmountDevice("dev1", "/path")

        assert str(cm.value) == "Failed to unmount dev1 from /path: Fake error."

    @patch.object(Iso9660FS, "check_module")
    def test_find_install_media(self, check_module):
        """Test FindInstallMedia."""
        dev1 = OpticalDevice("dev1")
        dev1.size = Size("2 GiB")
        dev1.format = get_format("iso9660")
        dev1.controllable = True
        self._add_device(dev1)

        dev2 = StorageDevice("dev2")
        dev2.size = Size("2 GiB")
        dev2.format = get_format("iso9660")
        dev2.controllable = True
        self._add_device(dev2)

        dev3 = StorageDevice("dev3")
        dev3.size = Size("2 GiB")
        dev3.format = get_format("ext4")
        dev3.controllable = True
        self._add_device(dev3)

        assert self.interface.FindOpticalMedia() == [dev1.device_id, dev2.device_id]

    @patch.object(FS, "update_size_info")
    def test_find_mountable_partitions(self, update_size_info):
        """Test FindMountablePartitions."""
        dev1 = StorageDevice("dev1", fmt=get_format("ext4"))
        self._add_device(dev1)
        dev2 = PartitionDevice("dev2", fmt=get_format("ext4", exists=True))
        self._add_device(dev2)

        assert self.interface.FindMountablePartitions() == [dev2.device_id]

    @patch.object(LUKS, "setup")
    @patch.object(StorageDevice, "teardown")
    @patch.object(StorageDevice, "setup")
    def test_unlock_device_luks(self, device_setup, device_teardown, format_setup):
        """Test UnlockDevice with a LUKS device."""
        self.storage.devicetree.populate = Mock()
        self.storage.devicetree.teardown_all = Mock()

        dev1 = StorageDevice("dev1", fmt=get_format("luks"), size=Size("10 GiB"), exists=True)
        self._add_device(dev1)

        assert self.interface.UnlockDevice(dev1.device_id, "passphrase") is True

        device_setup.assert_called_once()
        format_setup.assert_called_once()
        device_teardown.assert_not_called()
        self.storage.devicetree.populate.assert_called_once()
        self.storage.devicetree.teardown_all.assert_called_once()
        assert dev1.format.has_key
        assert self.interface.GetFormatData(dev1.device_id) == {
            'type': get_variant(Str, 'luks'),
            'mountable': get_variant(Bool, False),
            'formattable': get_variant(Bool, True),
            'attrs': get_variant(Dict[Str, Str], { "has_key": "True" }),
            'description': get_variant(Str, 'LUKS'),
        }

        device_setup.side_effect = StorageError("Fake error")
        assert self.interface.UnlockDevice(dev1.device_id, "passphrase") is False

        device_teardown.assert_called_once()
        assert not dev1.format.has_key

    @patch.object(StratisPoolDevice, "teardown")
    @patch.object(StratisPoolDevice, "setup")
    def test_unlock_device_stratis(self, device_setup, device_teardown):
        """Test UnlockDevice with a Stratis pool."""
        self.storage.devicetree.populate = Mock()
        self.storage.devicetree.teardown_all = Mock()

        dev1 = StorageDevice("dev1", fmt=get_format("stratis"), size=Size("10 GiB"), exists=True)
        self._add_device(dev1)

        pool = StratisPoolDevice("pool", parents=[dev1], size=Size("10 GiB"),
                                 encrypted=True, exists=True)
        self._add_device(pool)

        assert self.interface.UnlockDevice(pool.device_id, "passphrase") is True

        device_setup.assert_called_once()
        device_teardown.assert_not_called()
        self.storage.devicetree.populate.assert_called_once()
        self.storage.devicetree.teardown_all.assert_called_once()
        assert pool.has_key
        assert self.interface.GetDeviceData(pool.device_id) == {
            'attrs': get_variant(Dict[Str, Str], { "encrypted": "True", "has_key": "True" }),
            'children': get_variant(List[Str], []),
            'description': get_variant(Str, ''),
            'device-id': get_variant(Str, 'STRATIS-pool'),
            'is-disk':get_variant(Bool, False),
            'links': get_variant(List[Str], []),
            'name': get_variant(Str, 'pool'),
            'parents': get_variant(List[Str], ['dev1']),
            'path': get_variant(Str, '/dev/stratis/pool'),
            'protected':get_variant(Bool, False),
            'removable':get_variant(Bool, False),
            'size': get_variant(UInt64, Size("10 GiB").get_bytes()),
            'type': get_variant(Str, 'stratis pool'),
        }

        device_setup.side_effect = StorageError("Fake error")
        assert self.interface.UnlockDevice(pool.device_id, "passphrase") is False

        device_teardown.assert_called_once()
        assert not pool.has_key

    def test_find_unconfigured_luks(self):
        """Test FindUnconfiguredLUKS."""
        assert self.interface.FindUnconfiguredLUKS() == []

        dev1 = StorageDevice("dev1", fmt=get_format("luks"), size=Size("10 GiB"))
        self._add_device(dev1)

        assert self.interface.FindUnconfiguredLUKS() == [dev1.device_id]

        dev2 = LUKSDevice("dev2", parents=[dev1], fmt=get_format("ext4"), size=Size("10 GiB"))
        self._add_device(dev2)
        dev1.format.passphrase = "123456"

        assert self.interface.FindUnconfiguredLUKS() == []

    def test_set_device_passphrase(self):
        """Test SetDevicePassphrase."""
        dev1 = StorageDevice("dev1", fmt=get_format("luks"), size=Size("10 GiB"))
        self._add_device(dev1)

        dev2 = LUKSDevice("dev2", parents=[dev1], fmt=get_format("ext4"), size=Size("10 GiB"))
        self._add_device(dev2)

        assert self.interface.FindUnconfiguredLUKS() == [dev1.device_id]
        self.interface.SetDevicePassphrase(dev1.device_id, "123456")
        assert self.interface.FindUnconfiguredLUKS() == []

    def test_get_fstab_spec(self):
        """Test GetFstabSpec."""
        dev1 = StorageDevice("dev1", fmt=get_format("ext4", uuid="123"))
        self._add_device(dev1)
        assert self.interface.GetFstabSpec(dev1.device_id) == "UUID=123"

    def test_get_existing_systems(self):
        """Test GetExistingSystems."""
        assert self.interface.GetExistingSystems() == []

        root_device = StorageDevice("dev1", fmt=get_format("ext4"))
        swap_device = StorageDevice("dev2", fmt=get_format("swap"))

        rolling_device = StorageDevice("dev3", fmt=get_format("ext4"))
        variant_device = StorageDevice("dev4", fmt=get_format("ext4"))

        self.storage.roots = [Root(
            name="My Linux",
            devices=[root_device, swap_device],
            mounts={"/": root_device},
        ), Root(
            product="Arch Linux",
            devices=[rolling_device],
            mounts={"/": rolling_device},
        ), Root(
            product="Fedora Linux",
            version="45 (Silverblue)",
            devices=[variant_device],
            mounts={"/": variant_device},
        )]

        assert self.interface.GetExistingSystems() == [{
            'os-name': get_variant(Str, 'My Linux'),
            'devices': get_variant(List[Str], ['dev1', 'dev2']),
            'mount-points': get_variant(Dict[Str, Str], {'/': 'dev1'}),
        }, {
            'os-name': get_variant(Str, 'Arch Linux'),
            'devices': get_variant(List[Str], ['dev3']),
            'mount-points': get_variant(Dict[Str, Str], {'/': 'dev3'}),
        }, {
            'os-name': get_variant(Str, 'Fedora Linux 45 (Silverblue)'),
            'devices': get_variant(List[Str], ['dev4']),
            'mount-points': get_variant(Dict[Str, Str], {'/': 'dev4'}),
        }]

    def test_get_existing_systems_windows(self):
        sda1 = PartitionDevice(
            "dev1",
            size=Size("500 MiB"),
            fmt=get_format("ext4", exists=True),
            part_type_uuid="ebd0a0a2-b9e5-4433-87c0-68b6b72699c7",
        )
        efi = PartitionDevice(
            "dev2",
            size=Size("100 MiB"),
            fmt=get_format("fat32", exists=True),
            part_type_uuid="c12a7328-f81f-11d2-ba4b-00a0c93ec93b",
        )

        # EFI should not be defining Windows per-se
        self._add_device(efi)
        assert self.interface.GetExistingSystems() == []

        self._add_device(sda1)
        # ebd0a0a2-b9e5-4433-87c0-68b6b72699c7 corresponds to Windows only if FS matches the expected types
        assert self.interface.GetExistingSystems() == []

        self._remove_device(sda1)
        sda1.format = get_format("ntfs", exists=True)
        self._add_device(sda1)

        assert self.interface.GetExistingSystems() == [{
            'os-name': get_variant(Str, 'Windows'),
            'devices': get_variant(List[Str], ['dev1', 'dev2']),
            'mount-points': get_variant(Dict[Str, Str], {}),
        }]

    def test_get_existing_systems_mac_os(self):
        sda1 = PartitionDevice(
            "dev1",
            size=Size("500 MiB"),
            fmt=get_format("hfs+", exists=True),
            part_type_uuid="48465300-0000-11aa-aa11-00306543ecac",
        )

        self._add_device(sda1)

        assert self.interface.GetExistingSystems() == [{
            'os-name': get_variant(Str, 'Mac OS'),
            'devices': get_variant(List[Str], ['dev1']),
            'mount-points': get_variant(Dict[Str, Str], {}),
        }]

    @patch_dbus_publish_object
    def test_find_existing_systems_with_task(self, publisher):
        """Test FindExistingSystemsWithTask."""
        task_path = self.interface.FindExistingSystemsWithTask()

        obj = check_task_creation(task_path, publisher, FindExistingSystemsTask)

        assert obj.implementation._devicetree == self.module.storage.devicetree

        roots = [Root(name="My Linux")]
        obj.implementation._set_result(roots)
        obj.implementation.succeeded_signal.emit()
        assert self.storage.roots == roots

    @patch_dbus_publish_object
    def test_mount_existing_system_with_task(self, publisher):
        """Test MountExistingSystemWithTask."""
        self._add_device(StorageDevice("dev1", fmt=get_format("ext4")))

        task_path = self.interface.MountExistingSystemWithTask("dev1", True)

        obj = check_task_creation(task_path, publisher, MountExistingSystemTask)

        assert obj.implementation._storage == self.module.storage
        assert obj.implementation._device.name == "dev1"
        assert obj.implementation._read_only is True

    @patch_dbus_publish_object
    def test_find_devices_with_task(self, publisher):
        """Test FindDevicesWithTask."""
        task_path = self.interface.FindDevicesWithTask()

        obj = check_task_creation(task_path, publisher, FindDevicesTask)

        assert obj.implementation._devicetree == self.module.storage.devicetree

    def test_get_device_mount_options(self):
        """Test GetDeviceMountOptions."""
        dev1 = StorageDevice(
            "dev1",
            size=Size("10 GiB")
        )
        self._add_device(dev1)
        assert self.interface.GetDeviceMountOptions("dev1") == ""

        dev1.format = get_format("ext4")
        dev1.format.options = "defaults,ro"
        assert self.interface.GetDeviceMountOptions("dev1") == "defaults,ro"

    def test_set_device_mount_options(self):
        """Test SetDeviceMountOptions."""
        dev1 = StorageDevice(
            "dev1",
            size=Size("10 GiB")
        )
        self._add_device(dev1)

        self.interface.SetDeviceMountOptions("dev1", "auto")
        assert dev1.format.options == "auto"

        self.interface.SetDeviceMountOptions("dev1", "")
        assert dev1.format.options is None

        dev1.format = get_format("ext4")
        dev1.format.options = "defaults,ro"
        self.interface.SetDeviceMountOptions("dev1", "")
        assert dev1.format.options == "defaults"

    def test_get_mount_point_constraints(self):
        """Test GetMountPointConstraints."""
        result = self.interface.GetMountPointConstraints([])
        assert isinstance(result, list)
        assert len(result) == 3

        result = MountPointConstraintsData.from_structure_list(
            self.interface.GetMountPointConstraints([])
        )
        for mp in result:
            assert mp.mount_point is not None
            assert mp.required_filesystem_type is not None

        # we are always adding / so it's a good candidate for testing
        root = next(r for r in result if r.mount_point == "/")
        assert root is not None
        assert root.encryption_allowed is True
        assert root.logical_volume_allowed is True
        assert root.mount_point == "/"
        assert root.required_filesystem_type == ""
        assert root.required is True
        assert root.recommended is False

    def _check_biosboot_required(self, disk_list):
        result = MountPointConstraintsData.from_structure_list(
            self.interface.GetMountPointConstraints(disk_list)
        )
        biosboot = next(r for r in result if r.required_filesystem_type == "biosboot")
        return biosboot.required

    def test_get_mount_point_constraints_disks(self):
        """Test GetMountPointConstraints for specific disks."""

        # Test MBR partitioned disks constraints

        self._add_device(DiskDevice(
            "dev1",
            fmt=get_format("disklabel", label_type="msdos"),
            size=Size("5 GiB"))
        )
        self._add_device(DiskDevice(
            "dev2",
            fmt=get_format("disklabel", label_type="gpt"),
            size=Size("5 GiB"))
        )
        self._add_device(DiskDevice(
            "dev3",
            fmt=get_format("disklabel", label_type="dasd"),
            size=Size("5 GiB")
        ))

        # Some MBR disk found
        assert self._check_biosboot_required(["dev1", "dev2"]) is False

        # Only MBR disks found
        assert self._check_biosboot_required(["dev1"]) is False

        # No MBR disk found, GPT disk present
        assert self._check_biosboot_required(["dev2"]) is True

        # No MBR disk found, GPT disk not present
        assert self._check_biosboot_required(["dev3"]) is True

class DeviceTreeTasksTestCase(unittest.TestCase):
    """Test the storage tasks."""

    def test_find_existing_systems(self):
        storage = create_storage()
        task = FindExistingSystemsTask(storage.devicetree)
        assert task.run() == []

    @patch('pyanaconda.modules.storage.devicetree.rescue.mount_existing_system')
    def test_mount_existing_system(self, mount):
        storage = create_storage()
        device = StorageDevice("dev1", fmt=get_format("ext4"))
        storage.devicetree._add_device(device)

        task = MountExistingSystemTask(storage, device, True)
        task.run()

        mount.assert_called_once_with(
            storage=storage,
            root_device=device,
            read_only=True
        )

    def test_find_devices(self):
        storage = Mock()

        task = FindDevicesTask(storage.devicetree)
        task.run()

        storage.devicetree.populate.assert_called_once_with()


class DeviceTreeUtilsTestCase(unittest.TestCase):
    """Test utilities for the device tree."""

    @patch.object(DeviceFormat, "formattable", new_callable=PropertyMock)
    @patch.object(DeviceFormat, "supported", new_callable=PropertyMock)
    def test_is_supported_filesystem(self, supported, formattable):
        """Test the is_supported_filesystem function."""
        supported.return_value = True
        formattable.return_value = False

        assert utils.is_supported_filesystem("xfs") is False

        supported.return_value = False
        formattable.return_value = True

        assert utils.is_supported_filesystem("xfs") is False

        supported.return_value = True
        formattable.return_value = True

        assert utils.is_supported_filesystem("xfs") is True
        assert utils.is_supported_filesystem("swap") is True
        assert utils.is_supported_filesystem("biosboot") is True

        assert utils.is_supported_filesystem("unknown") is False
        assert utils.is_supported_filesystem("disklabel") is False
        assert utils.is_supported_filesystem("ntfs") is False
        assert utils.is_supported_filesystem("tmpfs") is False
        assert utils.is_supported_filesystem("gfs2") is False

    def test_find_stage2_device(self):
        """Test the find_stage2_device function."""
        storage = create_storage()

        self._test_find_stage2_device(storage, "", None)
        self._test_find_stage2_device(storage, "stage2=http://test", None)
        self._test_find_stage2_device(storage, "stage2=hd:/dev/dev1", None)

        device = StorageDevice("dev1", fmt=get_format("ext4"))
        storage.devicetree._add_device(device)

        self._test_find_stage2_device(storage, "stage2=hd:dev1", device)
        self._test_find_stage2_device(storage, "stage2=hd:/dev/dev1", device)
        self._test_find_stage2_device(storage, "stage2=hd:/dev/dev1:/path", device)

    def _test_find_stage2_device(self, storage, cmdline, expected_device):
        """Call the find_stage2_device function and check its return value."""
        args = KernelArguments.from_string(cmdline)

        with patch("pyanaconda.modules.storage.devicetree.utils.kernel_arguments", args):
            return utils.find_stage2_device(storage.devicetree) == expected_device
