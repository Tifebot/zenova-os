# Zenova OS

Zenova is an experimental Debian 13 (Trixie) desktop operating system for
x86-64 laptops. It combines GNOME Shell and Mutter with Zenova applications,
shell extensions, branding and system tools. The goal is a cohesive,
macOS-inspired experience built on Linux services and open components.

## Project status

Zenova is under active development. The project owner reports successful
testing on their laptop of the latest desktop, dock, lock screen and Notes
changes, along with earlier visual layouts, Files USB and phone support,
window controls and Settings hardware controls. Hardware and installation
results can vary by machine.

The desktop update was published from commit
[`db92ef0`](https://github.com/Tifebot/zenova-os/commit/db92ef0).
The [update publisher](https://github.com/Tifebot/zenova-os/actions/runs/53132273690)
completed successfully. The [ISO pipeline](https://github.com/Tifebot/zenova-os/actions/runs/53132273752)
uses that same commit. Its production build was still running when this
README was written. Check the run for the final result and source SHA.

## Desktop experience

- **Desktop** — Calendar and system widgets, device icons and files from the
  Desktop folder. Right-click the desktop to create a folder or text document,
  add an application shortcut, paste files, arrange icons or open display and
  appearance settings. Select and drag icons to arrange them. File menus include
  rename, copy, cut, properties and Move to Trash. Ctrl+C, Ctrl+X and Ctrl+V
  transfer local files. Positions are saved locally and transfers refuse existing
  destination names. Files also offers Copy to Desktop.
- **Dock** — Floating app launcher with running indicators, hover enlargement,
  Trash and draggable favorite ordering.
- **Menu bar and Control Centre** — Zenova GNOME Shell extensions provide
  desktop menus and quick controls.
- **Lock screen** — Zenova styling on GNOME's authentication screen. GNOME
  remains responsible for unlocking the session.
- **Appearance** — Zenova wallpapers, app icons, light/dark styling and
  traffic-light window controls. Some applications draw their own title bars.

Log out and back in after installing shell-extension changes. Save your work
first because logging out closes your session.

## Applications

| Application | Purpose |
|---|---|
| Zenova Files | Browse folders, preview files, manage devices and copy or move files. |
| Zenova Settings | Configure system preferences, connectivity, appearance, date and time, and hardware controls. Some system panels may still be delegated. |
| Zenova Notes | Organize and edit local notes and checklists. Click a checklist marker to toggle it. |
| Zenova Music | Play local music and browse the library. |
| Zenova Photos | Browse and view local photos. |
| Zenova Store | Browse compact app cards, open software details, review package versions and patch notes, and install available Debian packages. |
| Zenova Calendar | Manage local events, reminders and calendars. Import or export iCalendar files and subscribe to read-only HTTPS calendars. |
| Zenova Backup | Create encrypted Restic repositories, schedule file backups, browse and verify snapshots, and restore files. |
| Zenova Code | Edit code, browse projects and use the terminal. |
| Zenova Connect | View supported connected devices and notifications. |
| Zenova Browser | Browse the web using WebKitGTK. |
| Zenova Update Manager | Check for and install signed Zenova system updates. |
| Zenova Setup | Install Zenova with a guided disk-selection and confirmation flow. |

Desktop applications use Rust or Python with GTK4. Store, Calendar, Backup,
Settings, the updater and installer use Python for their interfaces or services. GNOME Shell extensions use JavaScript and CSS.
Linux services such as GIO, NetworkManager and systemd supply system
integration.

## Desktop defaults and Store

Zenova Files handles folders, Browser handles web links, Photos handles supported
images, Music handles supported audio files, Code handles text and source files,
and Calendar handles iCalendar files. A login helper applies these defaults once
per user. Subsequent changes made in your own application settings are preserved.
Selected Debian equivalents are hidden from the application menu while their
underlying packages remain available for system components.

Select any Store card to see its description, installed and available versions,
and available changelog or Zenova release notes. Package dates come from
changelogs, installation logs or the published Zenova release asset when
available. Opening Zenova release details contacts the public release feed.
Installing or updating Debian packages requires system authorization. Use
Update Manager for signed Zenova OS updates.

## Calendar and Backup

Calendar stores events and tasks in the user's local data directory. It supports
day, week and month views, recurring events, time zones, reminders and calendar
filtering. Import open checklists from Notes as independent reminders. HTTPS
subscriptions are read-only and store private URLs in the desktop secret service.
Desktop and lock-screen event titles are hidden by default. The optional Focus
setting temporarily silences notification banners during events in a calendar
named Focus. Reminder and subscription timers run while the user is signed in.

Backup uses Restic with a separate private repository password for each
destination. Add a local directory or SSH destination, choose source folders,
and configure a schedule if desired. Export the recovery key to a secure
location separate from the repository. Scheduled backups require the user
session and available destination. Verification reads the repository and can
take time. Restore to a new folder or, for paths within your home directory,
to the original location with an explicit overwrite choice. Pruning requires
a preview and confirmation. This tool restores files and does not create
bootable disk images.

## Install an update

1. Open **Zenova Update Manager** and check for updates.
2. Review the available update and install it using the system authorization
   prompt when requested.
3. Wait for installation to finish. Log out and back in for shell changes.

Updates are distributed as Debian packages with a signed checksum manifest.
The updater verifies the signature using its pinned public key. Keep your
system backed up and do not bypass a signature failure.

## Obtain and test an ISO

1. Open [Zenova Actions](https://github.com/Tifebot/zenova-os/actions) and
   select a successful **Zenova staged acceptance pipeline** run.
2. Check its commit SHA and download the production ISO artifact or the
   published `zenova-production.iso` from the
   [development release](https://github.com/Tifebot/zenova-os/releases/tag/zenova-os-update).
3. Verify its SHA-256 against the checksum for that build.
4. Boot it in a disposable UEFI virtual machine first. Test the live desktop
   and installation on a virtual disk before using physical hardware.

A successful build produces an ISO. It does not establish that every laptop,
installer path or device has passed runtime acceptance.

## Installation and disk safety

Zenova Setup shows drives and partitions and asks for confirmation before
writing. Selecting an existing partition can erase its contents. Selecting
unallocated space creates a new partition. The installer is designed to
preserve the existing EFI System Partition and revalidate the target before
writing.

Back up important data and recovery keys before installing. For dual boot,
prepare unallocated space using your existing OS and verify the selected
target carefully. Test the exact ISO in a VM and confirm both operating
systems boot before attempting a physical installation.

## Development

Development targets Debian 13 Trixie on amd64. The repository uses `main` for
development. Make small, reviewable changes and preserve existing user data
and system security boundaries.

### Source validation

```bash
bash scripts/validate-ci.sh
```

The full validation script also runs shell, Python, YAML, workflow and desktop
validators when their tools are installed.

```bash
bash scripts/run-full-validation.sh
```

### Native applications

The Docker build script compiles the Rust applications in Debian Trixie and
installs their executables into the Live-build image tree.

```bash
sh scripts/build-files.sh
```

A running Docker daemon and network access are required. Individual Rust
applications can also be checked with Cargo and the GTK4 development packages
required by their manifests.

### Build an ISO locally

Use a disposable Debian 13 amd64 build VM with sufficient free space and root
access. The build performs privileged chroot and mount operations.

```bash
sudo apt update
sudo apt install live-build debootstrap squashfs-tools xorriso docker.io
sh scripts/build-files.sh
sudo sh config/auto/config
sudo lb config --dump
sudo lb build
```

The GitHub workflow runs the source gate, builds the native apps, builds the
ISO and audits its icons. QEMU acceptance is a separate workflow. Use the
[build guide](docs/BUILDING.md) and
[acceptance instructions](docs/TEST-2-INSTALLER-UPDATE-TESTING.md) for details.

## Repository layout

| Path | Contents |
|---|---|
| `apps/` | Rust applications and shared GTK UI assets |
| `config/` | Live-build configuration, system files, extensions and branding |
| `design/` | Original design references |
| `scripts/` | Build, validation, packaging and acceptance helpers |
| `tests/` | Automated tests and acceptance fixtures |
| `docs/` | Architecture, security, hardware and testing documentation |
| `.github/workflows/` | GitHub Actions builds, validation and publishing |

## Further documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Desktop](docs/DESKTOP.md)
- [Settings](docs/CONTROL-CENTER.md)
- [Security baseline](docs/SECURITY.md)
- [Hardware](docs/HARDWARE.md)
- [Zenova Setup](docs/ZENOVA-SETUP-INSTALLER.md)
- [Compatibility](docs/COMPATIBILITY.md)
- [Roadmap](docs/ROADMAP.md)
- [Third-party components](docs/THIRD-PARTY.md)

Some older documents describe earlier development stages. Check the current
source and the workflow result for the commit you intend to install.
