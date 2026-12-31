# Changelog

What’s new in each version of Voice Drop. The Russian [CHANGELOG.md](CHANGELOG.md) is the main one; this file
holds the same sections in English. The app shows the English section in the “What’s new” window when the
interface language is English, and the GitHub release page shows both.

## [1.8.0] — 2026-12-31

### New

- **Installs without downloading Python or libraries.** Everything is inside the installer. The internet is needed once:
  on the first launch the app downloads the recognition model (about 850 MB).
- **“Models” tab in the settings.** See which models are downloaded, which are not, and which are only partly downloaded.
  Download a model, resume it from where it stopped, or delete it.
- **GigaAM v4.** Two new models to choose from: Russian and English, slightly faster than v3. RNNT punctuates
  noticeably worse than v3, CTC does better than RNNT. v3 stays the default.
- **Compressed int8 models.** Every model now has an int8 variant: a 215–240 MB download instead of 850–900, about
  a third of the memory, and faster recognition. The text may differ slightly, so the regular model stays the default.

### Changed

- A lost connection no longer restarts the model download: it continues from the same place. The tray drop shows the progress.
- A model you already have is still used, with no new download.
- Linux: the package is now only for 64-bit Intel and AMD computers (`amd64`). The old Python environment
  in your home folder (about 200 MB) is removed automatically.
- Windows: uninstalling the app also deletes the models it downloaded.
- Windows: if the microphone fails to open, the reason is written to the log.

## [1.7.0] — 2026-12-30

### New

- **Shift+CapsLock: lowercase, no punctuation.** Hold Shift when you start recording, and the whole text is inserted
  in lowercase without punctuation. Hyphens inside words and marks inside numbers stay. Works with any other record key too.

### Changed

- Windows: the regular CapsLock is now Ctrl+CapsLock (it used to be Shift+CapsLock).
- Linux: Right Ctrl, Right Alt and Insert are no longer offered as record keys: together with Shift they can switch
  the keyboard layout or paste the clipboard. If one of them is already selected, it keeps working.

## [1.6.0] — 2026-12-01

### New

- **Autostart can be turned off.** The settings window has a new “Start when I sign in” box
  (on by default). Turned-off autostart stays off after the app updates.

## [1.5.2] — 2026-11-30

### New

- The settings window shows the app version.

### Fixed

- Linux: after a package update the old extensionless `args` file no longer appears in `~/.config/voice-drop`.
  There is one settings file, `config.yaml`, which the app creates on the first launch.
- The “Settings file…” button in the settings window no longer cuts off its ellipsis.

## [1.5.1] — 2026-11-30

### Fixed

- Moving settings from the old `args` / `args.txt` file no longer fails because of a single obsolete
  parameter: unknown parameters are skipped and the rest of the settings are moved.
- Windows: the “Settings file…” button opens `config.yaml` in Notepad if no program is associated with `.yaml`.
- With the English interface, the “What’s new” window shows the release notes in English.
- In `config.yaml` the words `no`, `off`, `on`, `yes` are no longer turned into `false` / `true`:
  only `true` and `false` are booleans.
- The settings window closes by itself if the app quit while it was open.
- If the “What’s new” window is killed, the update is no longer installed: this counts as “Later”.

## [1.5.0] — 2026-11-29

### New

- **Settings in YAML.** Settings are stored in a readable `config.yaml` file (“key: value”):
  `~/.config/voice-drop/config.yaml` on Linux, `%APPDATA%\voice-drop\config.yaml` on Windows.
  The top of the file lists all keys and their defaults. The old `args` / `args.txt` file is moved over
  automatically on the first launch.
- The top of the drop menu shows the app version, for example “Voice Drop 1.5.0”.
- The status line in the menu is shorter: “Hold CapsLock and speak”, without the app name.
- “Check for updates”: if a new version is out, the “What’s new” window with “Install” and “Later” opens right away.

## [1.4.0] — 2026-11-29

### New

- **English interface.** The settings window has a new “Interface language” option: Russian (default)
  or English. The drop menu, notifications, settings window and update window use the chosen language.

## [1.3.0] — 2026-11-29

### New

- **Settings window.** Drop menu in the tray → “Settings…”: microphone, record key, recognition model,
  paste method and other options, no more editing a file by hand.
- **Website link** in the drop menu and the settings window.
- **Microphone choice.** On Linux the list comes from PipeWire/PulseAudio, with readable device names.
- **Updates.** Once a day the app checks for a new version, shows what’s new and installs it from the drop menu
  (“Install update”). The downloaded file is verified by SHA256. The check can be turned off in the settings.
- **Windows: protection against hung audio.** If the driver or microphone stops responding, the app no longer
  hangs; it shows a crossed-out drop and a hint in the log.
- **Windows: clipboard privacy.** Dictated text doesn’t go into the clipboard history (Win+V) or cloud sync.

### Fixed

- A copied image no longer disappears from the clipboard after dictation.
- A microphone with a space in its name can be set: `--device "USB Mic"`.
- Linux: new dependencies are installed automatically after a package update.
- Long dictation on a slow computer is no longer recognized in chunks of 40 seconds or more:
  segments are at most 20 seconds, so recognition is more accurate.
- Windows: the icon could get stuck in the “recognizing” state after a series of short presses.

### Security

- Python libraries are installed strictly at pinned versions with hash checks. If a file doesn’t match,
  installation stops.
- Windows: the downloaded Python installer is verified by SHA256.

## [1.2.0] — 2026-11-28

The first version in this changelog.

- Push-to-talk dictation with CapsLock: Russian speech is recognized locally by the GigaAM-v3 model,
  with punctuation, and inserted wherever the cursor is, in any app.
- On-the-fly recognition: speech is split into phrases at pauses and recognized while you talk.
- A drop icon in the tray shows the state: loading, ready, recording, recognizing.
- Windows 10/11: the `VoiceDrop-Setup-1.2.0.exe` installer, no administrator rights needed.
- Linux (Ubuntu/Kubuntu 24.04+, KDE Plasma, X11 and Wayland): the `voice-drop_1.2.0_all.deb` package.
