# AppDrop

AppDrop is a native Linux installer under development for Ubuntu 24.04. The initial prototype previews local AppImage headers and estimates the disk space needed for a managed copy. It shows the filename, source path, AppImage type, architecture reported by the ELF header, and available space on the filesystem containing the proposed installation directory. After confirmation, AppDrop installs a managed executable copy in `~/Applications/AppDrop`. Embedded metadata, desktop launcher registration, and removal are pending.

## Run the prototype

On Ubuntu 24.04, install the system GTK bindings and run from the repository root:

```sh
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
/usr/bin/python3 -m appdrop.main
```

Drop a local AppImage onto the window or choose a file with the keyboard. You can also launch the preview directly:

```sh
/usr/bin/python3 -m appdrop.main /path/to/example.AppImage
```

## Development plan

| Milestone | Target | Exit criteria |
| --- | --- | --- |
| Preview and backend feasibility | Week 1 | Smoke-test file picking, drag-and-drop, and keyboard use in Ubuntu. Test PackageKit local DEB planning, dependency resolution, authorization, progress, and removal in a disposable VM. Evaluate APT if required capabilities are missing. |
| AppImage installation | Week 2 | Review disk and compatibility checks, confirm installation, stage the file atomically, and verify desktop registration and launch. |
| Managed AppImage lifecycle | Week 3 | List managed apps, preview and verify removal, preserve user data, record transactions, and reconcile interrupted work. |
| Local DEB lifecycle | Weeks 4–5 | Plan, authorize, install, verify, and remove packages using the selected native backend. |
| Beta hardening and release | Weeks 6–8 | Cover compatibility, duplicate detection, diagnostics, accessibility, performance, and crash recovery. Verify the Ubuntu package and both lifecycles in a fresh VM. |

The beta estimate is **100–160 focused engineering hours**, or approximately **5–8 weeks at 20 hours per week**. This assumes access to an Ubuntu 24.04 desktop VM and depends on the DEB feasibility results. Flatpak is outside the beta scope.

See the [product and engineering specification](AppDrop_Product_and_Development_Plan.md) for the full scope.
