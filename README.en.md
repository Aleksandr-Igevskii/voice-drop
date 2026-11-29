<p align="center">
  <img src="docs/logo.png" width="120" alt="Voice Drop">
</p>

<h1 align="center">Voice Drop</h1>

<p align="center">
  <a href="README.md">Русский</a> · <b>English</b>
</p>

<p align="center">
  <b>Speak. The text appears by itself.</b><br>
  Hold CapsLock, speak, release. Voice Drop recognizes Russian speech right on your computer<br>
  and inserts the text wherever the cursor is, in any app.
</p>

<p align="center">
  <a href="../../releases/latest"><b>Download for Windows</b></a> ·
  <a href="../../releases/latest"><b>Download for Linux</b></a>
</p>

<p align="center">
  ✓ Free &nbsp; ✓ No cloud, no subscriptions &nbsp; ✓ Open source (MIT)
</p>

---

## Features

No windows, no “Start recording” buttons. One key, and the text is right where you need it.

| | |
|---|---|
| ⌨️ **One key** | Hold CapsLock to record, release it to insert the text. You can switch to any other key. |
| ⚡ **Recognizes on the fly** | Speech is split into phrases at pauses and recognized while you talk, so there is almost no wait after you release the key. |
| 🔒 **Fully local** | The model runs on your computer’s CPU. Audio never leaves your machine, and no internet is needed after installation. |
| ✍️ **Punctuation included** | Commas, periods and capital letters are added automatically, so the text is ready to send. |
| 🖥️ **In any app** | Browser, messenger, editor, email, terminal. The clipboard is restored after pasting. |
| 💧 **A quiet tray icon** | The drop in the tray changes color: blue means ready, red means recording, orange means recognizing. Its menu opens the settings window: microphone, key, model, interface language. |

## How it works

1. **Install.** Run the installer. It sets up everything it needs and downloads the recognition model once (about 1 GB).
2. **Hold CapsLock.** Put the cursor anywhere, hold the key and speak the way you normally do.
3. **Release.** A moment later the recognized text, with punctuation, appears at the cursor.

| Tray drop color | State |
|---|---|
| gray | the model is loading |
| blue | ready |
| red | recording |
| orange | recognizing and inserting |
| gray, crossed out | error, see the log for details |

## Your voice stays with you

Recognition happens right on your computer. No servers,
accounts or subscriptions: the app works offline too.

| **0 bytes** | **Once** | **CPU** | **MIT** |
|:---:|:---:|:---:|:---:|
| of audio sent online | the model is downloaded | no GPU needed | open source |

## Security and privacy

- **Audio and text never leave your computer.** Recognition is local; the network is needed only during
  installation, for Python, packages from PyPI and the model from Hugging Face.
- **Update checks.** Once a day the app asks GitHub (api.github.com) whether a new version is out.
  The request contains nothing but the installed version number. Turn it off with the
  “Check for updates automatically” checkbox in the settings window. A downloaded update is verified against
  the SHA256 that GitHub publishes for release files, and it is installed only after you confirm.
- **Packages are installed at pinned versions with hash checks** (`requirements/*.lock`), and the Python installer
  for Windows is verified by SHA256. If a file does not match its hash, installation stops. If there are simply
  no pinned builds for your Python version, the installer warns you and installs the latest versions.
- **Clipboard.** Text is inserted through the clipboard, then the previous contents are restored
  (images too). On Windows the dictated text does not go into the clipboard history (Win+V) or cloud sync.
  If you don’t want the app to touch the clipboard at all, Windows has `--method type`.
- **Linux: the `input` group.** To catch the key in both X11 and Wayland, Voice Drop reads the keyboard
  directly from `/dev/input` and types text through the `/dev/uinput` virtual keyboard. For that the
  installer adds you to the `input` group. Keep in mind that afterwards **any program running as your
  user can read keystrokes too**. This is a general Linux limitation for programs like this.
  To remove access: `sudo gpasswd -d $USER input` (Voice Drop will stop working).

## Download

Ready-made files are on the [Releases](../../releases/latest) page. What’s new in each version is in the
[changelog](CHANGELOG.md) (in Russian).

### Windows 10 and 11 (64-bit)

Download and run `VoiceDrop-Setup-<version>.exe`. No administrator rights needed.
The installer shows an ordinary progress bar, no console windows. It installs Python 3.12 (if you don’t have it yet),
creates an environment and downloads the model. The app is added to startup and the Start menu.

### Linux: Ubuntu / Kubuntu 24.04+, KDE Plasma, X11 and Wayland

```bash
sudo apt install "$(ls -t "$(xdg-user-dir DOWNLOAD)"/voice-drop_*_all.deb | head -1)"
```

The command picks the newest voice-drop package from your Downloads folder. If you saved it elsewhere, give the path
to the file (with `./` in front if you run it from the same folder).

Then **log out and log back in**: this is needed for the `input` group and to disable CapsLock.
The app starts by itself and a drop appears in the tray. On the first launch it creates a
Python environment in `~/.local/share/voice-drop` and downloads the model, which takes a few minutes.

## FAQ

<details><summary><b>What hardware do I need?</b></summary>

Any ordinary modern CPU will do; no GPU is needed. The model takes about 1 GB of disk space
and is loaded into memory when the app starts.
</details>

<details><summary><b>Which languages are supported?</b></summary>

Russian with automatic punctuation by default. There is also a multilingual model: Russian, English,
Kazakh, Kyrgyz and Uzbek, but without punctuation. The interface (tray menu, notifications, settings)
can be switched between Russian and English in the settings window.
</details>

<details><summary><b>Does it work offline?</b></summary>

Yes. Internet is needed only during installation, to download Python, libraries and the model. After that everything works offline;
without a network there are simply no update checks.
</details>

<details><summary><b>How do I update?</b></summary>

The app checks for a new version once a day and sends a notification. To install:
tray drop menu → “Install update”. On Linux the system asks for your password (the package is installed with apt);
on Windows the installer runs. To check manually: drop menu → “Check for updates”.
</details>

<details><summary><b>How do I uninstall it?</b></summary>

Windows: “Settings → Apps → Voice Drop”. Linux: `sudo apt remove voice-drop`.
</details>

## Known issues

- **Windows: administrator windows.** A regular program cannot insert text into windows running as administrator.

## For developers

```
VERSION        app version (one for both OSes)
requirements/  Python dependencies: *.in and pinned *.lock
core/          shared code: phrase splitting, recognition, dictation session, parameters file;
               voice_drop_settings.py — settings window (tkinter)
               voice_drop_i18n.py — interface translations (Russian and English)
linux/         voice_drop.py (evdev, uinput, tray), launcher, voice-drop-setup, deb package files
windows/       voice_drop_win.py (keyboard hook, tray), install.ps1, Inno Setup installer
web/           landing page: index.html — template and Russian version, en.json — English texts
tests/         pytest on synthetic audio, no model needed
```

`./build.sh site` builds the landing page into `dist/site/` (English version in `dist/site/en/`). If you change text
in `web/index.html`, add its translation to `web/en.json`, otherwise the build stops and shows the missing phrase.

```bash
pip install ruff pytest numpy pyyaml
ruff check . && pytest -q
python linux/voice_drop.py --test-file recording.wav --dry-asr   # phrase splitting without the model
./build.sh deb                                                    # package in dist/
```

Python dependencies are pinned in `requirements/linux.lock` and `requirements/windows.lock` (with hashes).
After editing `requirements/*.in`, regenerate them:

```bash
uv pip compile --universal --generate-hashes --python-version 3.10 requirements/linux.in -o requirements/linux.lock
uv pip compile --universal --generate-hashes --python-version 3.10 requirements/windows.in -o requirements/windows.lock
```

To release a version:

1. Describe the changes in [CHANGELOG.md](CHANGELOG.md) under `## [X.Y.Z] — не выпущена` (“not released”).
   Write for users: this text becomes the GitHub release description, and the app shows it in the
   “What’s new” window before installing the update.
2. Replace «не выпущена» with the date and write `X.Y.Z` to the `VERSION` file.
3. Push the `vX.Y.Z` tag. GitHub Actions builds the installers and creates a release with this description.
   Without a CHANGELOG.md section, or with the «не выпущена» mark, no release is created.

Check the description in advance: `python3 tools/release_notes.py X.Y.Z`.

## Acknowledgements

- [GigaAM](https://github.com/salute-developers/GigaAM): speech recognition models from SberDevices.
- [onnx-asr](https://github.com/istupakov/onnx-asr): lightweight ASR model inference with ONNX Runtime.
- [python-sounddevice](https://github.com/spatialaudio/python-sounddevice), [python-evdev](https://github.com/gvalkov/python-evdev), [pystray](https://github.com/moses-palmer/pystray).

## License

[MIT](LICENSE). The GigaAM-v3 model is not part of the repository: it is downloaded on the first launch
and distributed under its own license, see the [model card](https://huggingface.co/ai-sage/GigaAM-v3).
