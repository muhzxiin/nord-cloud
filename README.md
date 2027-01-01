# Nord Cloud

A self-hosted web app for copying videos from your TorBox account into a private Telegram channel and playing them through Jellyfin. Designed for a phone running HomeDroid. Requires Python 3.10+, Telethon and a Jellyfin server on the same host.

**Experimental.** The tests simulate the external services. Live multipart playback, seeking and performance on Android still need verification. Keep an independent copy of important files.

## Installation guide

[Download the complete HTML guide](docs/index.html) using the Download raw file button on GitHub. Open it in a browser for a setup checklist and an embedded deployment ZIP. The ZIP is a snapshot of the initial Python app. Use the embedded ZIP for HomeDroid so the app files sit at the archive root. Keep real credentials in your deployment settings.

## How it works

1. Choose a ready video in the TorBox browser.
2. The server forwards 512 KiB blocks to Telegram, splitting large videos into documents up to 1 GiB each. The full video passes through your connection in both directions.
3. After checking the uploaded document IDs and sizes, Nord Cloud writes one small `.strm` file in your Jellyfin Movies folder and requests a scan.
4. During playback Jellyfin requests byte ranges from the local server. Nord Cloud reads the corresponding Telegram documents on demand. Jellyfin may cache or transcode media.

[Set up HomeDroid, pair a channel and test playback](START-HERE.md) · [Configuration keys](.env.example) · [MIT license](LICENSE)

## Scope and privacy

Use only media you have permission to store and stream. Follow the terms of each service. This independent project uses Telegram documents directly. TeleDrive is optional and may not index the documents. The app does not implement TeleDrive's native format.

Keep Nord Cloud on loopback behind private access. Use a dedicated private channel. Bots can access channel content, and channel documents have no end-to-end encryption. Protect bot sessions, API keys, playback links and recovery indexes. Never commit real settings or attach them to an issue.

## Development

Run these offline checks from the project root with Python and Node.js installed.

```sh
python3 -m unittest discover -s tests -v
node --check app.js
```

The tests use fake transfers and a temporary local HTTP server. For live development install requirements.txt in a virtual environment, set the variables in .env.example in your process environment, and run `python3 app.py`. Use a separate test channel and library.

For bug reports include the runtime version, steps to reproduce and redacted errors. Report sensitive vulnerabilities privately to the repository owner. Pull requests should include a regression test for behavior changes.
