# systemd/Makefile.am for anaconda
#
# Copyright (C) 2011, 2016  Red Hat, Inc.
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU Lesser General Public License as published
# by the Free Software Foundation; either version 2.1 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Lesser General Public License for more details.
#
# You should have received a copy of the GNU Lesser General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.

systemddir = $(prefix)/lib/systemd/system
generatordir = $(prefix)/lib/systemd/system-generators
logindconfdir = $(prefix)/lib/systemd/logind.conf.d
pipewireserviceconfdir = $(prefix)/lib/systemd/user/pipewire.service.d
pipewiresocketconfdir = $(prefix)/lib/systemd/user/pipewire.socket.d
rsyslogserviceconfdir = $(systemddir)/rsyslog.service.d

dist_systemd_DATA = anaconda.service \
                    anaconda-noshell.service \
                    anaconda-direct.service \
                    anaconda.target \
                    anaconda-tmux@.service \
                    anaconda-shell@.service \
                    instperf.service \
                    anaconda-sshd.service \
                    anaconda-nm-config.service \
                    anaconda-nm-disable-autocons.service \
                    anaconda-nm-disable-autocons-rhel.service \
                    anaconda-import-initramfs-certs.service \
                    anaconda-pre.service \
                    anaconda-s390-device-config-import.service \
                    anaconda-fips.service

sshdconfigdir = $(sysconfdir)/ssh
dist_sshdconfig_DATA = sshd_config.anaconda

dist_logindconf_DATA = anaconda-logind.conf
dist_pipewireserviceconf_DATA = user/pipewire.service.d/allowroot.conf
dist_pipewiresocketconf_DATA = user/pipewire.socket.d/allowroot.conf
dist_rsyslogserviceconf_DATA = rsyslog.service.d/50-anaconda.conf

dist_generator_SCRIPTS = anaconda-generator

MAINTAINERCLEANFILES = Makefile.in
