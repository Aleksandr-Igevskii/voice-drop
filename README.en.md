<p align="center"><img src="docs/logo.png" width="96" alt="Voice Drop"></p>

<h1 align="center">Voice Drop</h1>

<p align="center"><a href="README.md">Русский</a> · <b>English</b></p>

Push-to-talk dictation for Windows and Linux. Hold **CapsLock**, speak, release, and the recognized text,
with punctuation, appears wherever the cursor is, in any app. Russian speech is recognized locally by the
[GigaAM-v3](https://huggingface.co/ai-sage/GigaAM-v3) model: no cloud, no accounts, no subscriptions.

**Website: [aleksandr-igevskii.github.io/voice-drop](https://aleksandr-igevskii.github.io/voice-drop/en/)**

## Installation

Download the installer from the [Releases](../../releases/latest) page.

- **Windows 10 and 11:** run `VoiceDrop-Setup-<version>.exe`. No administrator rights needed.
- **Ubuntu / Kubuntu 24.04+:**
  ```bash
  sudo apt install "$(ls -t "$(xdg-user-dir DOWNLOAD)"/voice-drop_*_amd64.deb | head -1)"
  ```
  Then log out and log back in.

Everything the app needs is inside. On the first launch it downloads the model once (about 850 MB). After that no internet is needed.

## Usage

1. Put the cursor where the text should go.
2. Hold CapsLock and speak.
3. Release it, and the text appears at the cursor.

Start recording with Shift+CapsLock, and the whole text is lowercase with no punctuation.

The drop in the tray shows the state: blue means ready, red means recording, orange means recognizing.
Its menu has the settings, update check and log.

## Settings

Drop menu → “Settings…”: microphone, key, model, paste method, interface language (Russian or English).
The “Models” tab shows which models are downloaded and lets you download, resume or delete them.
Everything is stored in `config.yaml`, which you can also edit by hand. Keys and details:
[Linux](linux/README.en.md) · [Windows](windows/README.en.md).

## Privacy

Audio and text never leave your computer. Once a day the app asks GitHub whether a new version is out
(can be turned off in the settings); a downloaded update is verified by SHA256 and installed only after
you confirm. On Linux the app reads the keyboard through the `input` group, which means
other programs of your user can too; see the [Linux README](linux/README.en.md#security).

## For developers

```bash
pip install ruff pytest numpy pyyaml
ruff check . && pytest -q
./build.sh deb site        # package (Python and libraries included) and landing page in dist/
```

`core/` is the shared code, `linux/` and `windows/` hold the platform code and installers, `web/` is the landing
page (English text in `web/en.json`), `requirements/*.lock` are the dependencies with hashes.
To release: a section in [CHANGELOG.md](CHANGELOG.md), the number in `VERSION`, a `vX.Y.Z` tag; GitHub Actions
builds the installers and creates the release.

## License

[MIT](LICENSE). The GigaAM-v3 model is downloaded separately and distributed under
[its own license](https://huggingface.co/ai-sage/GigaAM-v3).
