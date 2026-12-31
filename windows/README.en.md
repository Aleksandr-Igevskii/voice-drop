# Voice Drop for Windows — hold CapsLock to dictate

[Русский](README.md) · **English**

Hold **CapsLock** and speak. Speech is recognized on the fly by Sber’s **GigaAM-v3** model,
locally, on the CPU, with no cloud. When you release the key, the text is inserted wherever
the cursor is.

Voice Drop recognizes Russian speech. It works on Windows 10 and 11 (64-bit).

## Installation

Run `VoiceDrop-Setup-<version>.exe` (from the [Releases](https://github.com/Aleksandr-Igevskii/voice-drop/releases/latest) page)
and follow the wizard.

Python and all libraries are inside the installer. It puts the app in `%LOCALAPPDATA%\Programs\Voice Drop`
and adds it to startup and the Start menu. No administrator rights needed.
On the first launch the app downloads the model once (about 850 MB) into `%LOCALAPPDATA%\voice-drop\models`;
the tooltip of the tray drop shows the progress.

## Usage

A drop appears in the tray. Its color shows the state:

| Color | State |
|---|---|
| gray | the model is loading (a few seconds after you sign in to Windows) |
| blue | ready |
| red | recording (CapsLock is held) |
| orange | recognizing the end of the phrase, the text is about to be inserted |
| gray, crossed out | error (for example, sound is not responding), see the log |

- While CapsLock is held, phrases are recognized at pauses, so the text appears almost immediately after you release it.
- Punctuation and capital letters are added automatically.
- Caps mode is **not** turned on. Need a regular CapsLock? Press **Ctrl+CapsLock**.
- Start recording with **Shift+CapsLock** and the whole text is lowercase with no punctuation.
- The drop menu has “Settings…”, “Check for updates”, “Website”, “Open log” and “Quit”
  (plus “Install update” when a new version is out).

## Settings

Right-click the drop in the tray → **“Settings…”**. The window lets you choose the microphone, the interface
language, the record key, the model, the paste method and the other parameters below. The microphone and
checkboxes apply immediately; the language, key, model and “Keep the microphone open” apply after the app
restarts automatically.

Everything chosen in the window is stored in the YAML file `%APPDATA%\voice-drop\config.yaml` (the “Settings file…” button).
You can also edit it by hand; afterwards choose “Quit” in the tray and start the app again from the Start menu.
Example:

```yaml
key: rctrl
beep: true
method: type
```

The keys and their defaults are listed at the top of the file itself and in the table below. Command-line
parameters take precedence over the file. The old `args.txt` file from versions before 1.5 is converted to `config.yaml`
automatically (it stays next to it as `args.txt.old`).

| In `config.yaml` | On the command line | Purpose |
|---|---|---|
| `method: type` | `--method type` | type the text character by character instead of using the clipboard: slower, but the clipboard is untouched |
| `paste: shift+insert` | `--paste shift+insert` | a different paste shortcut (Ctrl+V by default) |
| `key: f13` | `--key f13` | a different key: `scrolllock`, `pause`, `rctrl`, `ralt`, `apps`, `f1`–`f15` |
| `model: gigaam-v3-e2e-ctc` | `--model gigaam-v3-e2e-ctc` | slightly faster, slightly less accurate |
| `model: gigaam-v4-e2e-rnnt` | `--model gigaam-v4-e2e-rnnt` | GigaAM v4: Russian and English, slightly faster than v3, but weaker punctuation; `gigaam-v4-e2e-ctc` punctuates better |
| `model: gigaam-multilingual-ctc` | `--model gigaam-multilingual-ctc` | Russian + English, Kazakh, Kyrgyz, Uzbek (no punctuation) |
| `model: gigaam-v3-e2e-rnnt-int8` | `--model gigaam-v3-e2e-rnnt-int8` | compressed model: a 4 times smaller download, a third of the memory, faster; `-int8` can be added to the name of any model in this table |
| `keep_mic_open: true` | `--keep-mic-open` | the microphone is always open: no delay at the start of recording |
| `device: "USB Mic"` | `--device N` | choose a microphone by number or name; quote names with spaces: `--device "USB Mic"` |
| `beep: true` | `--beep` | beep at the start and end of recording (off by default) |
| `trailing_space: false` | `--no-trailing-space` | don’t add a space after the inserted text |
| `restore_clipboard: false` | `--no-restore-clipboard` | don’t restore the previous clipboard contents |
| `lang: en` | `--lang en` | English interface (default `ru`; same as “Interface language” in the settings window) |
| `update_check: false` | `--no-update-check` | don’t check for updates (same as unchecking the box in the settings window) |
| `autostart: false` | `--no-autostart` | don’t start the app when you sign in to Windows (the “Start when I sign in” box; removes the shortcut from Startup) |
| `audio_timeout: 30` | `--audio-timeout 30` | how many seconds to wait for the sound system before showing an error (15 by default) |

To list microphones:
`"%LOCALAPPDATA%\Programs\Voice Drop\python\python.exe" "%LOCALAPPDATA%\Programs\Voice Drop\voice_drop_win.py" --list-devices`

## Limitations

- **Windows running as administrator** (for example, Task Manager or PowerShell “Run as administrator”).
  Windows doesn’t let a regular program catch keys in them or insert text. If you need to dictate there too,
  run `pythonw.exe` from the shortcut as administrator as well.
- **Clipboard.** If the clipboard holds an image or files, the text is typed character by character so they aren’t lost;
  otherwise the previous text in the clipboard is restored after pasting. To leave the clipboard alone entirely: `--method type`.
- **Antivirus software** sometimes flags the global keyboard hook (every hotkey program works this way).
  Recognition is local, and audio is never sent anywhere.

## Uninstall

“Settings → Apps → Voice Drop”.
