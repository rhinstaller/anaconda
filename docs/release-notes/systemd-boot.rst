:Type: GUI / Storage / Kickstart
:Summary: ESP setup changes and shim changes for systemd-boot

:Description:
    With systemd-boot selected, automatic partitioning and Kickstart ``reqpart``
    create a 2 GB EFI System Partition (ESP) at ``/boot/efi`` and omit a
    separate ``/boot`` partition. An existing ESP must be at least 1 GB to be
    reused. The same rules apply when selecting systemd-boot with the
    ``inst.sdboot`` boot option or the Kickstart ``bootloader --sdboot`` command.

    When installing Fedora 46 or later and with ``systemd-boot`` selected,
    Anaconda configures shim to start systemd-boot.

:Links:
    - https://anaconda-installer.readthedocs.io/en/latest/user-guide/boot-options.html#inst-sdboot
