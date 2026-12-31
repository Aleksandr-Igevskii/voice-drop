# Voice Drop — hold CapsLock to dictate

[Русский](README.md) · **English**

Hold **CapsLock** and speak. While the key is held, speech is recognized on the fly
by Sber’s **GigaAM-v3** model (locally, on the CPU, with no internet or cloud).
When you release the key, the text is inserted wherever the cursor is.

Voice Drop recognizes Russian speech. It works on Kubuntu 24.04 and newer (Plasma 5/6), in X11 and Wayland sessions.

## Installation

Download `voice-drop_<version>_amd64.deb` from the
[Releases](https://github.com/Aleksandr-Igevskii/voice-drop/releases/latest) page and install it:

```bash
sudo apt install ./voice-drop_<version>_amd64.deb
```

The package puts the app in `/usr/lib/voice-drop`, adds a udev rule for `/dev/uinput`
and autostart for all users, and adds you to the `input` group. After installation
**log out and log back in**. Python and all libraries are in the package. On the first launch
the app downloads only the model (~850 MB) into `~/.local/share/voice-drop/models`; the drop menu shows the progress. To do this in advance
and answer the setup questions (CapsLock, HDMI audio), run `voice-drop-setup` in a terminal.

After you log back in, the app starts automatically and an icon appears in the tray.

What the package and the first launch do:
- install the packages `libportaudio2 wl-clipboard xclip libnotify-bin python3-gi gir1.2-ayatanaappindicator3-0.1`;
- add you to the `input` group (to see CapsLock presses) and open access to `/dev/uinput` (a virtual keyboard for inserting text);
- disable the normal CapsLock action (the `caps:none` layout option), otherwise dictation would turn on capital letters;
- optionally disable HDMI audio of the built-in sound card (see “Sound hangs” below);
- download the model (~850 MB, once, from Hugging Face);
- add the app to KDE autostart.

## Tray icon

| Color | State |
|---|---|
| gray | the model is loading |
| blue | ready, hold CapsLock |
| red | recording |
| orange | recognizing the last phrase and inserting the text |
| gray, crossed out | error (for example, sound is not responding), see the log |

The icon menu has “Settings…”, “Check for updates”, “Website”, “Open log” and “Quit”
(plus “Install update” when a new version is out). If there is no icon, check the
`python3-gi gir1.2-ayatanaappindicator3-0.1` packages. To disable the icon: `--no-tray`.

## Usage

| Action | What happens |
|---|---|
| Hold CapsLock | the CapsLock indicator lights up and the tray icon turns red: recording |
| Speak | phrases are recognized at pauses while you are still recording |
| Release | the rest is recognized and the text is inserted |
| Start recording with Shift+CapsLock | the same, but the whole text is lowercase with no punctuation |

Punctuation and capital letters are added automatically (the `e2e` model).

## Settings

Click the drop in the tray → **“Settings…”**. The window lets you choose the microphone (the list comes
from PipeWire/PulseAudio), the interface language, the record key, the model, the paste method and the other
parameters below. The microphone and checkboxes apply immediately; the language, key, model and
“Keep the microphone open” apply after the app restarts automatically.

Everything chosen in the window is stored in the YAML file `~/.config/voice-drop/config.yaml` (the “Settings file…” button).
You can also edit it by hand; afterwards restart the app: `pkill -f voice_drop.py; voice-drop &`.
Example:

```yaml
key: KEY_F12
beep: true
led: false
```

The keys and their defaults are listed at the top of the file itself and in the table below. Command-line
parameters take precedence over the file. The old `args` file from versions before 1.5 is converted to `config.yaml`
automatically (it stays next to it as `args.old`).

| In `config.yaml` | On the command line | Purpose |
|---|---|---|
| `paste: ctrl+v` | `--paste ctrl+v` | if Shift+Insert (the default) doesn’t work in some app |
| `key: KEY_F12` | `--key KEY_F12` | a different key instead of CapsLock |
| `model: gigaam-v3-e2e-ctc` | `--model gigaam-v3-e2e-ctc` | slightly faster, slightly less accurate |
| `model: gigaam-v4-e2e-rnnt` | `--model gigaam-v4-e2e-rnnt` | GigaAM v4: Russian and English, slightly faster than v3, but weaker punctuation; `gigaam-v4-e2e-ctc` punctuates better |
| `model: gigaam-multilingual-ctc` | `--model gigaam-multilingual-ctc` | Russian + English, Kazakh, Kyrgyz, Uzbek (no punctuation) |
| `model: gigaam-v3-e2e-rnnt-int8` | `--model gigaam-v3-e2e-rnnt-int8` | compressed model: a 4 times smaller download, a third of the memory, faster; `-int8` can be added to the name of any model in this table |
| `keep_mic_open: true` | `--keep-mic-open` | the microphone is always open: no delay at the start, but the tray always shows the microphone-in-use icon |
| `source: NAME` | `--source NAME` | a PipeWire/PulseAudio microphone (`pactl list sources short`); usually chosen in the settings window |
| `device: "USB Mic"` | `--device N` | choose a microphone by number or name (`voice-drop --list-devices`); quote names with spaces: `--device "USB Mic"` |
| `beep: true` | `--beep` | beep at the start and end of recording (off by default) |
| `led: false` | `--no-led` | don’t light the CapsLock indicator while recording |
| `trailing_space: false` | `--no-trailing-space` | don’t add a space after the inserted text |
| `restore_clipboard: false` | `--no-restore-clipboard` | don’t restore the previous clipboard contents |
| `tray: false` | `--no-tray` | no tray icon |
| `lang: en` | `--lang en` | English interface (default `ru`; same as “Interface language” in the settings window) |
| `update_check: false` | `--no-update-check` | don’t check for updates (same as unchecking the box in the settings window) |
| `autostart: false` | `--no-autostart` | don’t start the app when you sign in (the “Start when I sign in” box; a disabling file appears in `~/.config/autostart`) |
| `audio_timeout: 15` | `--audio-timeout 15` | after how many seconds the sound system is considered hung |

To test recognition without a microphone: `voice-drop --test-file recording.wav`
(WAV, 16-bit).

## Troubleshooting

- **No reaction to CapsLock.** Run `voice-drop -v` in a terminal. The message
  “Не найдено ни одной клавиатуры” (“No keyboard found”) means you haven’t logged out and back in since installing
  (check with `groups`: the list must include `input`).
- **CapsLock turns on capital letters.** Open System Settings → Keyboard →
  Advanced → “Caps Lock behavior” and choose “Caps Lock is disabled”.
- **If CapsLock switches your keyboard layout,** the installer leaves it alone. Choose
  a different key: `--key KEY_F12`.
- **Text isn’t inserted in some app.** Try `--paste ctrl+v`.
  Either way the text stays in the clipboard for about half a second,
  and with `--no-restore-clipboard` it stays there for good.
- **Sound hangs** (the log says “Звуковая подсистема не отвечает”, the sound system is not responding, and
  `timeout 5 pactl info` hangs too). Voice Drop doesn’t hang silently: after 15 seconds it writes an error to the log,
  shows a notification and exits. The cause is usually outside the app. On Intel laptops with an HDMI monitor
  the kernel driver (i915 + SOF) sometimes locks up hard when opening the HDMI output, and then only a reboot
  helps. To keep it from happening again, disable the HDMI outputs of the built-in sound card:
  `voice-drop-setup --hdmi-audio off` (to undo: `--hdmi-audio on`). Speakers, headphones, the microphone
  and sound through a dock or USB keep working.
- **Log** of the background run: `~/.local/state/voice-drop.log` (in Russian).

## Security

Membership in the `input` group gives your user’s programs access to all keystrokes.
This is the usual price of global hotkeys in Wayland. Recognition is fully local,
and audio is never sent anywhere.

## Uninstall

```bash
sudo apt remove voice-drop
```
