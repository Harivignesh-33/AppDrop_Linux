AppDrop is a native desktop installer for local AppImages and Debian packages. This preview targets **Ubuntu 24.04 Desktop**.

### What's new

- A simpler package-to-destination install screen with metadata and storage estimates under **Details**.
- **Installed Apps** discovers existing desktop apps and enables removal for verified DEB owners when no other packages would be removed.
- **Settings → Set as default DEB installer** lets you double-click downloaded `.deb` files to open a review before installation.
- DEB installs and removals use sudo with a graphical password prompt when required. Start AppDrop as your regular desktop user with sudo access.

### Download and install

Download `appdrop_0.2.1_all.deb` from **Assets**. To verify it, download `SHA256SUMS` to the same directory and run `sha256sum -c SHA256SUMS`.

```sh
sudo apt install ./appdrop_0.2.1_all.deb
appdrop
```

CI verifies the Ubuntu build, package installation, and GUI startup. The interactive sudo prompt in XFCE and file-manager behavior still need desktop testing.
