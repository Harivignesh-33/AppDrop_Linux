# AppDrop --- Product & Engineering Specification

> Install Linux applications without the guesswork.

**Status:** Proposed • **Initial platform:** Ubuntu 24.04 LTS / GNOME / Wayland • **License recommendation:** GPL-3.0-or-later

## 1. Product vision

Build a standalone, native Linux application installer and uninstaller with a polished macOS-inspired drag-and-drop experience, reliable package transactions, clear storage information and actionable diagnostics. AppDrop is independent of Beacon and WinClip; integration is optional.

### Competitive positioning

AppManager and Gear Lever already provide AppImage management. AppInstall and bauh demonstrate that multi-format management is not novel by itself. AppDrop should compete through the combination of a refined installation experience, preflight checks, cross-format duplicate detection, transparent transactions and safe uninstall. These are differentiation hypotheses, not verified exclusive features.

## 2. Scope and release priorities

  -----------------------------------------------------------------------------------------------
  Capability                            MVP                     Later
  ------------------------------------- ----------------------- ---------------------------------
  AppImage install, launch, uninstall   Yes                     Updates where supported

  Local DEB install and uninstall       Yes                     Repository management

  Flatpak install/uninstall             Next release            Runtime cleanup preview

  RPM / Snap                            No                      Distribution-specific adapters

  Portable archives                     No                      Explicit supported layouts only

  Storage and compatibility checks      Yes                     More precise backend estimates

  Cross-format duplicate detection      Basic                   Curated identity mapping

  Repair and migration                  Diagnostics only        Guided repair and export/import
  -----------------------------------------------------------------------------------------------

Do not build a new package manager, app store, background download daemon or universal sandbox in the MVP.

## 3. User journeys

### Installation

1.  User downloads a supported file in a browser and explicitly opens it with AppDrop, or drops it into AppDrop. File associations are opt-in; browser downloads must never automatically execute.
2.  Inspect the package without executing its payload. Display name, icon, version, format, architecture, source path, publisher/signature status (including unknown), and requested installation scope.
3.  Run preflight checks: architecture, OS compatibility where known, dependencies, existing versions, destination permissions, disk space and backend availability.
4.  Show a macOS-inspired application icon → Applications destination. Dragging the icon onto the destination opens a transaction review; an accessible Install button provides the same action.
5.  Show the exact proposed changes and storage estimates. Obtain explicit confirmation and native authorization if needed.
6.  Display live progress, phase, elapsed time and expandable logs. Keep the interface responsive.
7.  Verify backend success and desktop registration. Offer Launch, View details and Done. Never claim success based solely on a completed animation.

### Uninstallation

1.  Open Installed Apps, search or filter by package format, select an application.
2.  Display version, installation source, scope, installed size, estimated reclaimable space and affected dependencies.
3.  Preview removal and confirm. Preserve user data by default; separate, explicitly confirmed cleanup only for known app-owned paths. Never delete arbitrary home directories or shared dependencies.
4.  Use the original package backend to remove the application. Show progress and errors, verify removal, refresh the registry and record history.
5.  Offer optional cleanup of unused dependencies only through a separate backend-reviewed transaction.

## 4. UI/UX design system

**Direction:** premium native desktop utility, minimal chrome, generous whitespace, refined typography, subtle depth and purposeful motion. Inspired by macOS installation simplicity without copying Apple assets or branding.

-   GTK4 + Libadwaita; native light/dark themes, system accent, high contrast and reduced-motion support.
-   Use adaptive layouts, rounded cards, symbolic icons, consistent 8 px spacing grid and 16--24 px content padding. Avoid excessive gradients, blur and decorative animation.
-   Default window approximately 880 × 600 logical pixels; usable at 640 × 480, keyboard navigation, screen-reader labels, scalable text and HiDPI.
-   Sidebar: Install, Installed Apps, History, Settings. Compact layout collapses navigation.
-   Install page: large drop zone, package preview, storage card, readiness checklist, primary action.
-   Installed Apps: searchable list with icon, version, format, scope and size; detail pane with Launch and Uninstall.
-   History: timestamp, operation, result, backend and expandable diagnostics.
-   Settings: install location for AppImages, optional file associations, appearance, log retention and privacy.

### Installer wireframe

``` text
┌─────────────────────────────────────────────────────────────┐
│ AppDrop                         Install    Apps    History  │
├─────────────────────────────────────────────────────────────┤
│              [ App icon ]  ───────→  [ Applications ]       │
│                Example App • v2.1 • DEB                    │
│             Drag to install or use the button below         │
│                                                             │
│  Storage · system volume                                    │
│  Free now          Peak required        Free after (est.)   │
│  24.8 GB           420 MB               24.5 GB             │
│  [████████████████████░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░]   │
│  ✓ Architecture compatible   ✓ Dependencies available     │
│  ! Publisher verification unavailable                      │
│                                     [Cancel] [Install]     │
└─────────────────────────────────────────────────────────────┘
```

Illustrative values only. Use actual measured or backend-estimated values at runtime.

### Transaction screen

Show operation title, app icon, current phase, determinate progress when supplied by backend, otherwise indeterminate progress, elapsed time, transferred bytes and speed only when available, and estimated remaining time only when defensible. Show Cancel only when backend supports safe cancellation; never kill dpkg mid-transaction. Closing the window must not silently interrupt an active transaction.

Motion: 120--200 ms transitions, no animation that delays actions, honor reduced motion. Use status icons and text rather than color alone. Error screens include a plain-language explanation, technical details, and safe next steps.

## 5. Storage accounting

Display download/file size, current free space, total volume capacity, estimated final installed size, estimated net growth, peak additional space needed (including staging and dependencies), and estimated free space after completion. For uninstall show estimated reclaimable space and actual free space after verification.

-   Measure destination filesystems using statvfs (available blocks for the relevant user); distinguish home, system and temporary/cache volumes. Do not combine unrelated volumes into one misleading number.
-   AppImage: use file size and staging/copy strategy; account for an existing version during replacement.
-   DEB: read package Installed-Size as an estimate, use APT transaction simulation for dependencies and changes; account for download/cache and unpack overhead where known.
-   Flatpak: use backend transaction metadata; shared runtimes and deduplication make exact marginal usage difficult.
-   Never count the already-downloaded file as new space unless another copy is required. Label unknown values and estimates explicitly. Block when a known minimum exceeds available space; recheck immediately before execution.
-   Uninstall estimates must not assume shared runtimes, caches or dependencies will be reclaimed. Measure before/after per volume; concurrent activity can affect the result.

## 6. Architecture and stack

Python 3.12 (Ubuntu system Python), PyGObject, GTK4, Libadwaita, Gio/GLib, SQLite, native package manager APIs, D-Bus and Polkit. Python is suitable for orchestration; native backends perform expensive package operations. Avoid Electron, unnecessary services and custom privileged daemons.

``` text
GTK UI → Application controller → Transaction planner / preflight
                               → Backend adapter → Native package system
                               → Registry / history / diagnostics
Backend events → UI main loop → Progress and result verification
```

Backend interface: detect, inspect, plan_install, install, list_installed, plan_remove, remove, verify, cancel_if_supported. Return typed metadata, per-volume estimates, transaction plans, structured events and errors. No backend-specific shell commands in UI code.

-   AppImage: user-level managed directory (default \~/Applications/AppDrop), atomic staged copy/rename, executable permission after confirmation, XDG desktop entry and icon registration. Track only owned files. Extract metadata safely without executing the AppImage; use bounded parsing and isolated extraction where needed.
-   DEB: investigate PackageKit local-file transactions on Ubuntu first; verify dependency resolution, simulation and progress support. If insufficient, implement a carefully scoped APT adapter using supported APIs and native authorization. Never run the entire GUI as root. Respect package locks and native dependency rules.
-   Flatpak: use libflatpak transaction APIs or supported CLI integration, explicitly distinguish user/system scope, show remote trust and runtime requirements.
-   Registry: SQLite for AppDrop-owned metadata and history, not a replacement for dpkg/Flatpak state. Reconcile native inventory on demand. Distinguish externally installed apps and require backend ownership verification before removal.
-   Identity matching: use package IDs, desktop IDs and curated mappings; uncertain name matches are warnings, not automatic replacements.

## 7. Performance engineering

Targets below are acceptance goals, not measured results. Benchmark on Ubuntu 24.04 with SSD, 4 logical CPU threads and 8 GB RAM; record hardware and package sizes.

  ----------------------------------------------------------------------------------
  Metric                                     Target
  ------------------------------------------ ---------------------------------------
  Cold startup to usable window              p95 ≤ 1.5 s

  Warm startup                               p95 ≤ 500 ms

  UI interaction response                    p95 ≤ 100 ms

  Idle process RSS                           ≤ 100 MiB target

  Local metadata preview (typical package)   p95 ≤ 1 s, excluding heavy extraction

  Idle CPU                                   \< 1% averaged over 60 s

  Progress event delivery                    ≤ 250 ms after backend event

  Installed list search (1,000 entries)      p95 ≤ 100 ms
  ----------------------------------------------------------------------------------

-   Keep disk I/O, metadata parsing, package discovery and backend calls off the GTK main thread. Use bounded workers and GLib main-loop dispatch.
-   Stream copies and subprocess output; do not load full packages into RAM. Avoid unbounded log buffers and expensive polling.
-   Lazy-load icons, cache metadata by file identity and modification state, use virtualized lists, debounce search and coalesce progress updates.
-   Measure with /usr/bin/time -v, Sysprof, process metrics and automated timing tests. Separate backend install duration from AppDrop overhead; never promise faster downloads or package scripts than native tools.

## 8. Security and reliability

-   Treat all downloaded files as untrusted. Validate file type by content, paths, archive bounds, architecture and metadata; prevent traversal and unsafe symlink extraction.
-   Never execute package contents for inspection. No shell interpolation; use argument arrays. Do not silently disable signature verification or add repositories.
-   A local DEB can execute privileged maintainer scripts during installation; warn about unverified sources. A checksum alone does not prove publisher authenticity. Display verified, unverified and unknown states accurately.
-   Use native Polkit authorization and least privilege. Do not store passwords. No telemetry by default.
-   Serialize conflicting package transactions; handle locks, offline mode, permission denial, interrupted operations and insufficient storage.
-   Persist transaction state, reconcile after crashes, and clean only owned staging files. AppImage replacement can be atomic; DEB/Flatpak rollback is not universally guaranteed. Do not promise generic rollback.
-   Validate generated desktop entries and executable paths. Keep logs local and redact sensitive values when exporting.

## 9. Repository structure

``` text
appdrop/
  appdrop/
    main.py
    ui/                 # windows, views, widgets, resources
    core/               # models, planner, transactions, storage, identity
    backends/           # appimage.py, deb.py, flatpak.py
    services/           # registry, desktop integration, diagnostics
  data/                 # desktop entry, MIME integration, icons, metainfo
  packaging/debian/
  tests/unit/
  tests/integration/
  tests/ui/
  docs/
  pyproject.toml
  README.md
  LICENSE
```

## 10. Development roadmap

  ---------------------------------------------------------------------------------------------------------------------------------------------------------
  Week                    Deliverable                                                           Exit criteria
  ----------------------- --------------------------------------------------------------------- -----------------------------------------------------------
  1                       Competitor audit, GTK prototype, design tokens, backend feasibility   Drag/drop demo; confirm native DEB transaction approach

  2                       AppImage inspection, storage checks, install and launcher             Install and launch sample apps without root

  3                       Installed Apps, uninstall, history, transaction UI                    Remove managed AppImages safely; recover interrupted copy

  4--5                    DEB planning, native authorization, progress, removal                 Install/uninstall test packages in disposable Ubuntu VM

  6                       Compatibility checks, basic duplicate warnings, diagnostics           Wrong architecture, low disk and lock tests pass

  7                       Performance, accessibility, security and integration tests            Publish benchmark results and resolve critical issues

  8                       DEB packaging, documentation, screenshots, public beta                Fresh VM install and complete lifecycle verified
  ---------------------------------------------------------------------------------------------------------------------------------------------------------

Estimate: 100--160 focused hours for a credible beta; native backend integration may extend this. Flatpak, advanced recommendations, migration and repair belong after the beta. Develop on macOS if convenient, but validate native GTK, MIME, Polkit and package behavior inside an Ubuntu VM or real Linux system.

## 11. Acceptance checklist

-   [ ] Open a supported downloaded file via file manager and optional MIME association.
-   [ ] Drag-and-drop and keyboard installation both work.
-   [ ] Show package metadata, free space, required space and estimated remaining space before confirmation.
-   [ ] Show honest progress, errors and safe cancellation behavior.
-   [ ] Install, launch and uninstall AppImage and DEB packages end to end.
-   [ ] Preserve user data by default and preview removal effects.
-   [ ] Handle duplicate apps, wrong architecture, missing dependencies, package locks, low disk and permission denial.
-   [ ] No UI freezes during package operations; benchmark performance targets.
-   [ ] Verify light/dark mode, keyboard navigation, screen reader and reduced motion.
-   [ ] Verify crash recovery, malicious metadata handling and safe cleanup in disposable VMs.
-   [ ] Publish reproducible installation instructions, screenshots, architecture notes and known limitations.

## 12. Release and differentiation strategy

Release independently on GitHub with a signed/checksummed release where feasible, Ubuntu DEB, short demo GIF, issue templates and contributor guide. Consider Flathub only after evaluating sandbox restrictions for host package management. Do not make Beacon or WinClip mandatory.

Measure real success: successful install/uninstall rate, time to first successful installation, actionable error coverage, startup latency and user feedback. Prioritize reliability over adding package formats. Validate competitors hands-on before making exclusivity claims.

## 13. Open decisions

AppDrop is a working name; check trademark/repository availability. GPL-3.0-or-later, Python/GTK, Ubuntu-first scope and the eight-week schedule are recommendations. The exact DEB adapter requires a feasibility spike. All UI mockups, storage numbers and performance targets are proposed, not implemented or benchmarked.
