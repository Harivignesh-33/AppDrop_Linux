# AppDrop

**A native Linux desktop installer for local AppImages and Debian packages.**

Drop in a package, review what AppDrop will install and how much space it may need, then confirm. Launch or remove apps you've installed from the same window.

[Download for Ubuntu 24.04](https://github.com/Harivignesh-33/AppDrop_Linux/releases/download/v0.2.1/appdrop_0.2.1_all.deb) · [Release notes and checksum](https://github.com/Harivignesh-33/AppDrop_Linux/releases/tag/v0.2.1) · [Report an issue](https://github.com/Harivignesh-33/AppDrop_Linux/issues)

![AppDrop interface mockup showing the package preview and the Installed Apps view](docs/images/appdrop-ui-preview.jpg)

*Illustrative mockup of the GTK interface. Package names and storage figures are examples.*

## Install on Ubuntu 24.04 Desktop

Download the `v0.2.1` preview package, open a terminal in the download folder, and run:

```sh
sudo apt install ./appdrop_0.2.1_all.deb
appdrop
```

To verify the download, save `SHA256SUMS` alongside the package and run `sha256sum -c SHA256SUMS` before installing. You can also open AppDrop from your applications menu or select it through your file manager's **Open With** menu.

**Release status.** The Ubuntu package build, installation, and GUI startup passed in CI. Full AppImage and DEB desktop workflows still need manual testing. An Ubuntu desktop session is needed to test drag-and-drop and graphical authorization. [View the release workflow](https://github.com/Harivignesh-33/AppDrop_Linux/actions/workflows/release.yml)

## What you can do

| | AppImage | Local DEB |
| --- | --- | --- |
| **Review** | See the architecture, package size, and estimated space after copying. | See the version, declared installed size, and proposed APT changes. |
| **Install** | Keep a managed copy in `~/Applications/AppDrop` by default. AppDrop creates a menu launcher. | Simulate the installation with APT, then confirm and authorize it through sudo. |
| **Launch** | Use the applications menu or **Installed Apps**. | Launch a managed package with a supported desktop entry from **Installed Apps**. |
| **Remove** | Remove the managed executable and launcher. The source download and app data are kept. | Remove the managed package with dpkg's dependency checks. Package configuration is preserved. |

Start with **Choose file** or drop a package into AppDrop. Select **Review install** or drag the package icon to the destination to open the confirmation. AppDrop stores the registry and latest 100 transactions locally in `$XDG_STATE_HOME/appdrop` (default `~/.local/state/appdrop`).

## Coming in v0.3.0 (in this branch, not yet released)

- **Redesigned interface.** Sidebar navigation that collapses on narrow windows, a dashed drop zone (or drop anywhere on the window), toasts instead of a status line, keyboard shortcuts (**Ctrl+?** lists them) and an About dialog.
- **Real app identity.** AppDrop reads each AppImage's embedded name, version and icon, and each DEB's desktop name and icon, without running anything. Installed AppImages get their real icon in the applications menu.
- **Readiness checklist and storage card.** See free space now, space required and free space after, plus clear pass, warning and blocked checks for processor architecture, install folder, free space, dependencies and older AppImages that need FUSE 2.
- **Transaction and result screens.** Live phase, progress, elapsed time and expandable logs; then **Open** the app or read a plain-language explanation of what failed (for example, another package manager holding the lock, or a cancelled password prompt).
- **Installed Apps details.** Grouped list with app icons, a details sheet with **Open**, **Uninstall** and **Show in Files**, and a check that warns when an AppImage closes immediately after starting.
- **History and Settings.** Relative times, copyable diagnostics and **Clear history**; folder picker for the install location, default-app buttons for DEB and AppImage files, a light/dark style choice and a summary of what this computer supports.
- **Recovery.** Staging files left by an interrupted AppImage copy are removed on the next start.
- **Lower memory use.** Pages are built on first visit, the app list updates in place instead of rebuilding, History logs load when expanded, dpkg data is cached until dpkg changes, and freed memory is returned to the system when AppDrop is idle. Two leaks were fixed: the details sheet stayed in memory after closing, and each Installed Apps refresh grew memory by about 10 MB.

## What's new in v0.2.1

The redesigned installer opens with the key actions visible, with package metadata and storage under **Details**. **Installed Apps** discovers desktop entries and links system launchers to their installed DEB packages. An existing app such as WinClip can be removed through AppDrop when its package ownership can be verified and the removal preview affects only that package. Other discovered launchers can be opened from the list.

- **Open downloaded DEBs.** After installing AppDrop, choose **Menu → Settings → Set as default DEB installer**. Double-click a downloaded DEB in your file manager to open its review. Restore a different handler through your file manager's **Open With** settings.
- **System authorization.** Start AppDrop as your desktop user. DEB installs and removals run through sudo and use the system graphical password helper when sudo requires a password. Your account must already have sudo permission.

## Run from source

AppDrop uses Python 3.12, GTK 4, Libadwaita, and SQLite. On Ubuntu 24.04, run these commands from the project directory:

```sh
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 sudo ssh-askpass-gnome squashfs-tools
/usr/bin/python3 -m appdrop.main
```

To open a package directly, run `/usr/bin/python3 -m appdrop.main /path/to/package.AppImage`.

Run backend tests with `python3 -B -m unittest discover -s tests -v`. To also run the end-to-end interface tests on a private virtual display (nothing opens on your desktop), install `xvfb` and run:

```sh
env -u WAYLAND_DISPLAY GDK_BACKEND=x11 APPDROP_UI_TESTS=1 \
  dbus-run-session -- xvfb-run -a /usr/bin/python3 -B -m unittest discover -s tests -v
``` On Ubuntu, run `./packaging/build-deb.sh` to build the installer under `dist/`.

<details>
<summary>Ubuntu desktop test checklist</summary>

1. Open AppDrop from the menu, terminal, and **Open With**. Try file drop, keyboard navigation, and light and dark mode.
2. With a trusted AppImage for your architecture, cancel once, then install. Compare the copy to the source with `cmp`, launch it from the menu, and try installing it again. Check that invalid files, mismatched architectures, and unwritable destinations produce errors.
3. Uninstall the AppImage. Verify that the managed copy and launcher are gone and the original download and user data are still present.
4. In a disposable Ubuntu VM, test a local DEB with a distinct package ID. Verify the APT review, dismiss the authorization prompt once, then authorize installation and verify the version with `dpkg-query`. If the package has one desktop entry, test launch. Verify removal, missing-dependency handling, and behavior when the package manager is locked.
5. Check History after success and failure. Interrupt an AppImage copy, restart AppDrop, and check the recorded result and destination directory.
6. Build and install the AppDrop package in a fresh VM. Measure startup, idle memory, preview time, and search responsiveness against the [product and engineering plan](AppDrop_Product_and_Development_Plan.md).

</details>

## Preview limitations

- AppImage previews read the filename and ELF header. Embedded names, versions, icons, and publisher verification are pending. The inventory discovers desktop launchers and apps installed through AppDrop.
- DEB support covers fresh installations. AppDrop rejects plans that propose removing or upgrading existing packages. Dependency storage and peak unpacking space are currently unknown.
- Interrupted transactions appear in History after restart. Automatic cleanup and reconciliation are pending. Flatpak support is planned for a future release.

## License

Official AppDrop releases are free to install and run for personal or commercial use, with no registration or attribution required. Source-code reuse and redistribution require prior written permission, subject to the exceptions in the [AppDrop Software License](LICENSE). Authorized reuse requires credit to Harivignesh K and the official repository unless otherwise agreed in writing.
