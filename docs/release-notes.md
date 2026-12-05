AppDrop is a native desktop installer for local AppImages and Debian packages. This preview targets **Ubuntu 24.04 Desktop**.

### What's new

- **Redesigned interface.** Sidebar navigation that collapses on narrow windows, a drop zone (or drop anywhere on the window), toasts, keyboard shortcuts (**Ctrl+?** lists them) and an About dialog.
- **Real app identity.** AppDrop reads each AppImage's embedded name, version and icon, and each DEB's desktop name and icon, without running anything. Installed AppImages get their real icon in the applications menu.
- **Readiness checklist and storage card.** Free space now, space required and free space after, plus pass, warning and blocked checks for architecture, install folder, free space, dependencies and AppImages that need FUSE 2.
- **Transaction and result screens.** Live phase, progress, elapsed time and expandable logs, then **Open** the app or read a plain-language explanation of what failed.
- **Installed Apps details.** Grouped list with icons and a details sheet with **Open**, **Uninstall** and **Show in Files**.
- **History and Settings.** Relative times, copyable diagnostics, **Clear history**, an install-folder picker, default-app buttons for DEB and AppImage files, and a light/dark style choice.
- **Recovery and lower memory use.** Leftover staging files from an interrupted AppImage copy are cleaned up, and two memory leaks in Installed Apps were fixed.

### Download and install

Download `appdrop_0.3.0_all.deb` from **Assets**. To verify it, download `SHA256SUMS` to the same directory and run `sha256sum -c SHA256SUMS`.

```sh
sudo apt install ./appdrop_0.3.0_all.deb
appdrop
```

CI verifies the Ubuntu build, the test suite (including UI tests on a virtual display), package installation and GUI startup. The interactive sudo prompt and file-manager behavior still need desktop testing.
