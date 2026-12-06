:Type: GUI / Storage / Kickstart
:Summary: Bootloader choice option in GTK installer

:Description:
    For package-based Fedora installations the GTK installer now offers
    a drop-down menu to choose the bootloader. ``GRUB`` is the default, and
    ``systemd-boot`` can be selected as an alternative.

    With systemd-boot selected, automatic partitioning and Kickstart ``reqpart``
    create a 2 GB EFI System Partition (ESP) at ``/boot/efi`` and omit a
    separate ``/boot`` partition. An existing ESP must be at least 1 GB to be
    reused. The same rules apply when selecting systemd-boot with the
    ``inst.sdboot`` boot option or the Kickstart ``bootloader --sdboot`` command.

    When installing Fedora 46 or later and with ``systemd-boot`` selected,
    Anaconda configures shim to start systemd-boot.

:Links:
    - https://anaconda-installer.readthedocs.io/en/latest/user-guide/boot-options.html#inst-sdboot
