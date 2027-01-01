# Set up Nord Cloud

Start with one small video you have permission to copy. Keep your original until you have verified playback and recovery.

The phone reads 512 KiB blocks from TorBox and posts documents of up to 1 GiB to a private Telegram broadcast channel. A 10 GB movie uses roughly 10 GB down and 10 GB up before playback. No full video is staged on the phone by this app. Jellyfin may cache or transcode. The phone, network, Telegram channel and bot must stay available to watch.

This uses the Telegram channel underneath TeleDrive. It does not create TeleDrive's native split-file metadata. TeleDrive may show individual documents or ignore external posts. Jellyfin reads one local .strm link after all uploads finish. TeleDrive folder backup is unnecessary. Keep these links out of sync and leave automatic deletion off. This app does not configure a VPN.

## 1. Prepare Telegram

- Prefer a dedicated, private, unencrypted movie drive in TeleDrive. Identify its matching private channel in Telegram. If unsure, use a new private Telegram channel just for testing. A standalone channel will not automatically appear in TeleDrive.
- In Telegram open the verified @BotFather and send /newbot. Create a dedicated bot, save the token privately and add that bot as administrator to the chosen channel with only Post Messages enabled. A bot can access channel content. Never use a channel containing unrelated personal backups. Disable auto-delete for the movie channel. Telegram cloud documents have no end-to-end encryption.
- Get your own API ID and API hash from https://my.telegram.org/apps. Use your existing API app if you have one. No phone login code or user session is needed by Nord Cloud.

## 2. Deploy

In HomeDroid choose Deployments → New deployment → Upload an archive. Set name nordcloud, Python 3.10 or newer, port 8790. Leave **Build command empty**. HomeDroid installs requirements.txt into its virtual environment automatically on the tested setup. A second pip command may fail with `/usr/bin/python3: No module named pip`.

Use this start command

    .venv/bin/python3 app.py

Replace every placeholder locally in Environment variables, one per line without quotes. Do not send secrets or screenshots of them to anyone.

    APP_PASSWORD=unique-random-password-at-least-12-characters
    TORBOX_API_KEY=your-existing-torbox-key
    JELLYFIN_API_KEY=your-jellyfin-key
    TG_API_ID=your-numeric-api-id
    TG_API_HASH=your-telegram-api-hash
    TG_BOT_TOKEN=your-new-bot-token

Keep the same port across restarts. Jellyfin defaults to 127.0.0.1 port 8096. Optional variables JELLYFIN_PORT and JELLYFIN_BASE override the port and URL path. DATA_DIR defaults to ~/.nordcloud in the runtime. Confirm that HomeDroid keeps that private directory across restarts and upgrades. If needed set DATA_DIR before pairing to a persistent, writable private absolute path outside the deployed code. Never put it in shared Movies storage.

Upload a ZIP with app.py and requirements.txt at its root. If using a GitHub source download, unzip it and rezip the contents inside the top folder. Check the build log for Telethon in .venv. Keep credentials out of logs.

## 3. Pair and play

1. On the server phone open http://127.0.0.1:8790 and sign in with APP_PASSWORD. For iPhone access configure private forwarding to the local app on port 8790 through your tailnet. Keep the server on loopback. Do not publish this port.
2. Post the displayed NordPair- text alone as a new message in the private channel while the server runs. Wait for Connected and check the channel title. If wrong, stop before uploading. The code changes on restart until paired.
3. Select the Jellyfin Movies folder, for example /storage/emulated/0/Movies. Choose a small video from My TorBox. Use a unique Title (Year) and tap Copy to Telegram. Wait for Stored in Transfers and the Jellyfin scan. If needed tap Scan Jellyfin.
4. Confirm the channel post and a single tiny .strm file in Movies. Play and seek in Jellyfin on your iPhone. Jellyfin on the server phone must fetch the loopback URL. If a client tries to open 127.0.0.1 on the iPhone, turn off direct playback of external URLs in that client if available or use a client that proxies via Jellyfin. Keep any Jellyfin URL safety rules intact.
5. Restart Nord Cloud and verify that pairing, history and playback persist. Next try a video over 1 GiB and seek past the first part. Large 4K files may buffer due to network, Telegram limits or transcoding.

## Recovery and maintenance

- Retry resumes from completed documents when TorBox supports byte ranges. An interruption within a document restarts that document. Cancel leaves any posted documents in Telegram. Never delete, edit or move documents needed by a movie. A crash during posting could leave a duplicate.
- Keep the .strm files private. Anyone with a link and access to the relay can fetch that movie. Back up DATA_DIR securely while the app is stopped, including movies.json, channel.json and bot.session. The session grants bot access. Restore the same directory and port to preserve links. Never run two copies against the same state.
- Under Transfers choose Export recovery index after adding movies. Keep a separate private copy. It contains filenames, Telegram message IDs, sizes and checksums. It cannot restore the app session. Stored means document IDs and lengths were checked, not a full download and checksum comparison.
- For optional offline reconstruction on a computer, download the original document files into a folder named parts with the exact names in the index. Put the exported file beside recover.py and run the following with Python 3. The tool skips incomplete sets and existing output files, checks SHA-256 for each part and needs space for the output.

    python3 recover.py NordCloud-index.json parts output

Local simulation tests run with python3 -m unittest discover -s tests -v. Live TorBox, Telegram, Android and Jellyfin integration still needs verification on your device.
