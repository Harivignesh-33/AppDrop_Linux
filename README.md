# AppDrop

AppDrop is a native GTK desktop installer for local AppImages and Debian packages. Ubuntu 24.04 is the first validation target. The AppImage backend also works independently of APT.

## Download for Ubuntu 24.04

**v0.1.0 is a pre-release for testing on Ubuntu 24.04 Desktop.** The build, package installation, and GUI startup passed in CI. AppImage and DEB transactions still need hands-on testing.

[Download the Ubuntu package](https://github.com/Harivignesh-33/AppDrop_Linux/releases/download/v0.1.0/appdrop_0.1.0_all.deb) · [Release notes and checksum](https://github.com/Harivignesh-33/AppDrop_Linux/releases/tag/v0.1.0)

From the download folder, install and launch AppDrop:

```sh
sudo apt install ./appdrop_0.1.0_all.deb
appdrop
```

## Run from source

On Ubuntu 24.04, open a terminal in the project directory:

```sh
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 pkexec
/usr/bin/python3 -m appdrop.main
```

Drop a local package into AppDrop or choose one with the file picker. You can also pass its path as an argument:

```sh
/usr/bin/python3 -m appdrop.main /path/to/package.AppImage
```

Review the package, then drag its icon to the folder or select **Review install**. When installing a local DEB, AppDrop simulates the transaction with APT and requests desktop Polkit authorization for the actual install. System package changes should be tested in a disposable VM.

**Installed Apps** lists packages installed through this version of AppDrop. Use it to launch or review removal. **History** shows local transaction results and diagnostics. **Settings** configures the destination for future AppImage installs. AppDrop uses the system appearance and keeps its SQLite registry and latest 100 transactions in `$XDG_STATE_HOME/appdrop` (default `~/.local/state/appdrop`).

## Build an Ubuntu package

```sh
./packaging/build-deb.sh
sudo apt install ./dist/appdrop_0.1.0_all.deb
```

The package registers AppDrop as an available handler for the DEB and AppImage MIME types. Choose it in your file manager to open a package or set a default handler.

## Ubuntu verification checklist

1. Open AppDrop from the applications menu, from a terminal with a file argument, and via **Open With**. Check file drop and keyboard navigation in light and dark mode.
2. Use a trusted AppImage matching the VM architecture. Review storage, cancel once, then install. Compare it to the original with `cmp`. Verify its system-menu launcher and the Installed Apps **Launch** action.
3. Verify that an existing filename is protected. Try a text file, a mismatched architecture, and a read-only AppImage destination.
4. Uninstall the test AppImage. Check that the managed copy and its menu launcher are gone, and that the source and user data remain.
5. Build or select a harmless test DEB with a distinct package ID and, for testing launch, one desktop entry. Verify dependency review, Polkit dismissal, authorized install, native version with `dpkg-query`, and removal. Test a package with an unavailable dependency and test the behavior while another package manager holds the native lock.
6. Check History after successes and failures. Kill an AppImage copy in the VM and confirm its interrupted history status after restart. Inspect the destination for leftover staging files.
7. Build and install AppDrop itself in a fresh VM. Measure startup, idle RSS, metadata preview time, and search responsiveness against the product targets.

## Known limits

- AppImage previews use the filename and ELF header. Embedded names, icons, versions, and publisher verification are unavailable. Copies installed with the earlier prototype have no registry entry and are excluded from managed removal.
- APT estimates show the local package's declared installed size and current system space. Total dependency storage and peak unpacking space are unknown. The APT simulation is rerun before authorization, and the actual transaction still resolves against current system state under native locks.
- AppDrop restricts DEB review to fresh installations and rejects plans that remove or upgrade existing packages. The DEB removal path uses dpkg's dependency checks and preserves package configuration.
- Startup marks unfinished history records as interrupted. Power loss can leave staging files or an untracked install. Automatic artifact cleanup and reconciliation are pending.
- Ubuntu desktop integration, Polkit, performance and accessibility targets, and release packaging still need live validation. Flatpak is scheduled after the MVP.

See the [product and engineering specification](AppDrop_Product_and_Development_Plan.md) for the full scope.

## License

Official AppDrop releases are free to install and run for personal or commercial use, with no registration or attribution required. Reusing the source code or redistributing AppDrop requires prior written permission, subject to the exceptions in the [AppDrop Software License](LICENSE). Authorized reuse generally requires credit to Harivignesh K and this repository.
