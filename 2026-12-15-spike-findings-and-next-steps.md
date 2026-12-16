# Module-owned completeness spike: findings and next steps

Date: 2026-12-15
Audience: Anaconda developers
Status: draft for discussion
PR: rhinstaller/anaconda#7425 (backend); anaconda-webui branch `spike-move-ksload`

## Result

An automated kickstart installation can now start and run with no client
connected. The decision to start no longer depends on a UI. This was checked by
hand on a VM in web UI mode.

Kickstarts tried:

- Minimal, fully specified (`autopart`, `rootpw`, empty `%packages`):
  ```
  lang en

  bootloader --timeout=1
  zerombr
  clearpart --all
  autopart

  rootpw testcase

  timezone --utc Europe/Prague

  %packages
  %end
  ```
  Outcome: installed as expected, with no client and no issues found.
- [`TestKickstartAutomated-testNonCriticalError.ks`](https://github.com/rhinstaller/anaconda-webui/blob/6ad37eb1/test/kickstarts/TestKickstartAutomated-testNonCriticalError.ks)
  from the web UI tests. The same as above, but it installs
  `@^workstation-product-environment` and a package that does not exist.
  Outcome: the install started on its own, then stopped when the error
  appeared. It continued only after someone answered the error in the web UI.
- A kickstart without any storage configuration. Outcome: the install did not
  start and stayed waiting; the status reported `storage.no-root-device`.
  (Not saved as a file; the reason is from an earlier run with a kickstart that
  lacked partitioning.)

Unit tests cover the pieces. There is no automated end-to-end test yet.

This is a spike. The branch was not written to merge as it is.

## What was built

- Modules report whether they are ready. Each module exposes `Complete`,
  `Mandatory` and `Incompleteness`, a list of reasons of kind `busy`,
  `unconfigured` or `invalid`. `busy` means waiting will resolve it. The other
  two mean it will not.
- Boss aggregates with one domain-free rule: `CollectCompleteness`,
  `ReadyToInstall`, `BlockingReasons`. It polls the modules; nothing is pushed
  yet.
- Real rules exist for Users, Storage, Network and Payloads. Every other
  module, and every addon, uses the "always complete" default.
- A driver (`pyanaconda/headless_driver.py`) runs in the main process for
  automated installs [S1]. It waits until nothing is busy, applies the kickstart
  storage configuration, reads the result, and starts the installation. With
  `inst.pauseatsummary` it decides but does not start.
- Clients attach to the running installation. The web UI already reconnects on `main` [W3][W4];
  the TUI progress spoke was changed to do the same. The web UI backend exits at
  the end only if the kickstart says `reboot` or `shutdown`.
- Web UI (separate worktree, uncommitted): Review is gated on the backend
  answer, and the Users step reads its completeness from the module.

## What we learned

- **Apply has to come before the readiness check.** Storage reports no root
  device until a partitioning is applied, so "check ready, then apply" can
  never succeed.
- **The driver has to start the install itself.** In web UI mode nothing else
  calls `InstallWithTasks` unless a browser connects and someone clicks [W2].
- **Some state is outside the modules.** Payload setup runs in the main
  process, so the Payloads module could not tell it was still busy. It now
  tracks its own set-up tasks and reports `busy` from the moment it is
  published until its sources have been set up (or `invalid` if that failed).
- **Spoke rules and module rules had drifted.** A kickstart with only
  `rootpw --lock` was valid for the TUI but rejected by the module rule (the spike now accepts it [S7]). Moving a
  rule into a module is a behaviour audit, not a copy.
- **The driver relies on a barrier that the design wants to retire.** In web UI
  mode `setup()` calls `thread_manager.wait_all()` [M3] and the driver starts after
  it [S2], so every main-process startup thread has finished whether or not a module
  reports it as busy. Only Storage and Payloads (and partly Network) report their work [S5]. Subscription registration is covered only because the payload waits for it [M5], and the system clock init thread is not covered at all. The
  TUI has no such barrier in `setup()`, and when the driver starts the install
  it bypasses the progress spoke's own `wait_all()`, so in TUI mode the driver
  may start while a thread is still running [M3][M4]. This is read from the code, not
  yet observed.

## What the spike did not show

- Localization, Timezone, Subscription, Services and Security. They still report
  "always complete".
- That all startup work is visible to the modules. Nothing declares a module's
  pending steps up front, and Boss cannot detect work a module does not report.
- Errors that need an answer during the install. The non-critical error above
  waits for a person in the web UI, so a no-client install can stall there.
  We have not decided whether the kickstart or the driver should answer.
- Module restarts, crashes and hangs.
- Interactive installs, where the answer can go stale while the user is
  still editing.
- GTK. It is excluded, not supported.
- Addons. We cannot read the code of addons such as kdump from this tree. Every
  statement about them here is an inference.

## Decisions we need

1. **How big should the module API be?**
   In the spike it is `Complete`, `Mandatory` and `Incompleteness`.
   Direction agreed so far: drop `Complete`. It is derived from the reasons, so
   it is redundant, and an empty `Incompleteness` list means the module is
   done. This also removes a read race between `Complete` and `Incompleteness`
   that Martin raised in review.
   Still open: `Mandatory`.
   What we found: only Network overrides `Mandatory` [S4]. Its consumers are Boss
   (three places) and four spoke properties (the GUI and TUI network and
   root-password spokes). The web UI does not read it.
   In the spike, Boss ignores `busy` reasons from non-mandatory modules [S3], so the driver
   does not wait for them.
   One consequence to settle with it: an empty list only means "done" if the
   module has finished starting. Proposal: every module starts with a `booting`
   busy reason that must be cleared, and Boss itself reports one (say
   `boss.starting`) until it has its module list, because the spike's Boss answers
   "ready" when it has no modules. This is not new: `main` already assumes the
   module list is set before an install starts (the install manager only logs an error if it is empty [M1]), and nothing guards it. This generalises the initialization-pending
   handling that Storage and Payloads each do by hand. A module could also
   declare other pending steps the same way: a step is a `busy` reason that
   exists from startup until the step ends.
   Open: what clears `booting`.
   - Lifecycle part (published, kickstart processed): the base class can clear
     it by default, which unchanged addons need, or they would block forever.
     But Boss only sends `ReadKickstart` to modules that have kickstart data [M2],
     so "kickstart processed" cannot be each module's own trigger. Either clear
     on publish, which is weaker, or have Boss signal when distribution ends.
   - Work started from outside the module (storage scan, payload set-up): only
     the module knows when it ends, so those modules override the end
     condition.
   The failure mode of a `booting` reason that is never cleared is an install
   that never starts and is visible in the status; the failure mode in the spike is an
   install that starts too early without saying so.
   Options for `Mandatory`:
   - A. Keep it next to `Incompleteness`.
   - B. Drop it too, leaving `Incompleteness` as the only property. "Optional"
     then means the module reports no reasons, and Network's rule moves into its
     reasons. The driver waits for any `busy` reason anywhere. A module that is
     busy forever then blocks the install, and there is no timeout.

2. **Addon policy.** [proposal]
   Addons must keep working unchanged, and we cannot audit them. Today the spike
   treats any error from an addon as `invalid` and mandatory, so an addon that
   lacks the new members, or fails when asked, would block every install.
   Proposal: only a positive statement blocks. An addon that answers with
   reasons is honoured. A missing member or an error counts as "no opinion",
   logged as a warning and shown as "unavailable" in the status. Core modules keep
   failing closed. The trade-off is that a broken addon no longer blocks an
   install, which weakens "a hung module must not be a silent green light".
   Boss would key this on `is_addon`, which says where a module comes from, not
   what it is. The install manager on `main` already branches on it [M1][M6].

3. **Where the driver starts.** From `anaconda.py` (current), or from
   `UserInterface.run()`. The second needs no change to `/usr/sbin/anaconda`.

4. **GTK.** Support the driver there, or drop GTK. This decides whether the
   spoke refactors in the PR stay.

5. **What is the first piece worth merging by itself?** Candidates: the
   structure and base-class API, then Boss aggregation, then per-module rules,
   then the driver.

6. **Workstation Live.** The user screen is hidden there because GNOME Initial
   Setup creates the user. The backend rule needs a profile option that allows no
   admin user while root is locked.

## Proposed next steps

1. **Make it safe to merge.** Audit the main-process startup threads
   (storage scan, payload set-up, waiting for NetworkManager, subscription
   registration, system clock init) [M5] and make sure each one is covered by a
   module's `busy` reason, before the `wait_all()` barrier is retired. Until
   then, decide what the TUI does; one interim option is for the driver to call
   `thread_manager.wait_all()` before it starts the install. Settle decisions 1
   to 4. Implement the addon rule
   and the driver placement. Make the TUI refuse to start while a mandatory addon
   spoke is incomplete (in the spike the driver can start first and skip it [S6]). Add an
   automated no-client install test: one kickstart that installs, and ones missing
   `rootpw` and storage that are refused. Add a black-box test with the real kdump
   addon on the image, with and without a `%addon` section.
2. **Coverage.** Rules for the remaining modules, Subscription's network
   requirement, module-owned partitioning selection and `ApplyWithTask`, then
   Boss re-emitting module changes so clients stop polling.
3. **Web UI.** Gate Network and Storage from reasons, remove the client rules
   that duplicate them, keep screen-visit state on the client, and then remove the `automatedInstall` special case [W1]. This waits on step 2 for `ApplyWithTask`.

Open items from the PR review (restarts, stale answers, translated messages)
should become tracked issues.

## References

Every link is a permalink to the commit shown, so the line numbers stay valid.

`main` of anaconda, commit `480ab8f1b8` ([rhinstaller/anaconda](https://github.com/rhinstaller/anaconda/commit/480ab8f1b8)):

- [M1] [`pyanaconda/modules/boss/install_manager/install_manager.py:106`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/pyanaconda/modules/boss/install_manager/install_manager.py#L106) ("Starting installation without available modules") and [`:117`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/pyanaconda/modules/boss/install_manager/install_manager.py#L117) (`if not observer.is_addon`; the FIXME about addons only is at [`:76`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/pyanaconda/modules/boss/install_manager/install_manager.py#L76))
- [M2] [`pyanaconda/modules/boss/kickstart_manager/kickstart_manager.py:113`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/pyanaconda/modules/boss/kickstart_manager/kickstart_manager.py#L113) (no kickstart data) and [`:117`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/pyanaconda/modules/boss/kickstart_manager/kickstart_manager.py#L117) (`ReadKickstart`)
- [M3] [`pyanaconda/ui/webui/__init__.py:102`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/pyanaconda/ui/webui/__init__.py#L102) (`thread_manager.wait_all()`, FIXME at [`:100`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/pyanaconda/ui/webui/__init__.py#L100)); also [`pyanaconda/ui/tui/spokes/installation_progress.py:99`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/pyanaconda/ui/tui/spokes/installation_progress.py#L99) and [`pyanaconda/ui/gui/spokes/installation_progress.py:155`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/pyanaconda/ui/gui/spokes/installation_progress.py#L155)
- [M4] [`pyanaconda/core/threads.py:134`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/pyanaconda/core/threads.py#L134) (`wait_all` skips the calling thread); [`pyanaconda/ui/tui/spokes/installation_progress.py:103`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/pyanaconda/ui/tui/spokes/installation_progress.py#L103) (TUI starts the install in the progress spoke)
- [M5] Startup threads: [`anaconda.py:498`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/anaconda.py#L498), [`:547`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/anaconda.py#L547), [`:585`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/anaconda.py#L585); [`pyanaconda/startup_utils.py:539`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/pyanaconda/startup_utils.py#L539); [`pyanaconda/payload/manager.py:89`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/pyanaconda/payload/manager.py#L89), [`:102`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/pyanaconda/payload/manager.py#L102), [`:161`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/pyanaconda/payload/manager.py#L161) (waits for subscription)
- [M6] [`pyanaconda/modules/boss/module_manager/module_observer.py:42`](https://github.com/rhinstaller/anaconda/blob/480ab8f1b8/pyanaconda/modules/boss/module_manager/module_observer.py#L42) (`is_addon`)

`main` of anaconda-webui, commit `6ad37eb1` ([rhinstaller/anaconda-webui](https://github.com/rhinstaller/anaconda-webui/commit/6ad37eb1)):

- [W1] [`src/components/steps.js:55`](https://github.com/rhinstaller/anaconda-webui/blob/6ad37eb1/src/components/steps.js#L55) (`automatedInstall` first screen)
- [W2] [`src/components/review/ReviewConfiguration.jsx:145`](https://github.com/rhinstaller/anaconda-webui/blob/6ad37eb1/src/components/review/ReviewConfiguration.jsx#L145) (Review goes to the progress page from the browser)
- [W3] [`src/apis/boss.js:55`](https://github.com/rhinstaller/anaconda-webui/blob/6ad37eb1/src/apis/boss.js#L55) (attach when `InstallationStatus` is not `NOT_STARTED`)
- [W4] [`src/components/AnacondaWizard.jsx:73`](https://github.com/rhinstaller/anaconda-webui/blob/6ad37eb1/src/components/AnacondaWizard.jsx#L73)

Spike branch `move-ksload-spike`, commit `7e53f299cc` ([bruno-fs/anaconda](https://github.com/bruno-fs/anaconda/commit/7e53f299cc); not pushed yet, so these links work once it is, and the sha changes if the branch is rebased):

- [S1] [`pyanaconda/headless_driver.py:92`](https://github.com/bruno-fs/anaconda/blob/7e53f299cc/pyanaconda/headless_driver.py#L92) (`HeadlessDriver`), [`:201`](https://github.com/bruno-fs/anaconda/blob/7e53f299cc/pyanaconda/headless_driver.py#L201) (`apply_kickstart_storage`), [`:233`](https://github.com/bruno-fs/anaconda/blob/7e53f299cc/pyanaconda/headless_driver.py#L233) (`check_space`), [`:271`](https://github.com/bruno-fs/anaconda/blob/7e53f299cc/pyanaconda/headless_driver.py#L271) (`run_headless_driver`)
- [S2] [`anaconda.py:636`](https://github.com/bruno-fs/anaconda/blob/7e53f299cc/anaconda.py#L636) (`start_headless_driver`); [`pyanaconda/ui/webui/__init__.py:50`](https://github.com/bruno-fs/anaconda/blob/7e53f299cc/pyanaconda/ui/webui/__init__.py#L50) (`supports_headless_driver`)
- [S3] [`pyanaconda/modules/boss/completeness_manager.py:147`](https://github.com/bruno-fs/anaconda/blob/7e53f299cc/pyanaconda/modules/boss/completeness_manager.py#L147) (non-mandatory reasons ignored), [`:117`](https://github.com/bruno-fs/anaconda/blob/7e53f299cc/pyanaconda/modules/boss/completeness_manager.py#L117) (`is_ready_to_install`)
- [S4] [`pyanaconda/modules/network/network.py:128`](https://github.com/bruno-fs/anaconda/blob/7e53f299cc/pyanaconda/modules/network/network.py#L128) (`mandatory`)
- [S5] [`pyanaconda/modules/payloads/payloads.py:82`](https://github.com/bruno-fs/anaconda/blob/7e53f299cc/pyanaconda/modules/payloads/payloads.py#L82) (`payloads.setting-up-sources`), [`pyanaconda/modules/payloads/payload/payload_base.py:266`](https://github.com/bruno-fs/anaconda/blob/7e53f299cc/pyanaconda/modules/payloads/payload/payload_base.py#L266) (`_track_sources_set_up`)
- [S6] [`pyanaconda/ui/tui/hubs/summary.py:132`](https://github.com/bruno-fs/anaconda/blob/7e53f299cc/pyanaconda/ui/tui/hubs/summary.py#L132) (`if decision.started`)
- [S7] [`pyanaconda/modules/users/users.py:97`](https://github.com/bruno-fs/anaconda/blob/7e53f299cc/pyanaconda/modules/users/users.py#L97) (`_rootpw_seen` accepted)
