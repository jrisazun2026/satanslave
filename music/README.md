# SatanSlave Music Engine

The music player is an isolated C++ voice-streaming worker under `music/`. The existing Python bot remains responsible for Telegram commands and all non-music plugins. The worker uses the MTProto/libntgcalls voice path from the owner's private NoxBeats repository; it does not start another Bot API poller and does not use MongoDB.

## Commands

- `/musicsettings` — group admins can enable or disable the Music plugin. Turning it off immediately stops the current stream and clears the queue; the setting is stored per group in PostgreSQL and survives restarts.\n- `/play <song name or YouTube URL>` — audio-only stream.
- `/vplay <video name or YouTube URL>` — video + audio stream.
- `/pause`, `/resume`, `/skip`, `/end` — group-admin player controls.

The inline player shows the YouTube thumbnail, title, artist/uploader, album where available, duration and a progress bar refreshed about every 3 seconds. Pause/resume, skip, volume (1–10 linear amplitude), bass boost (0–10), and queue/back controls stay on the same Telegram message. Track changes edit the existing player message. Telegram bots do not have a native seekbar, so progress is a refreshed text bar; queue state remains in memory.

The Music item in the existing private `/start` menu opens the command guide. Radio remains on its existing Python implementation and is not routed through this engine.

## Railway variables

Set these in Railway → SatanSlave service → Variables:

| Variable | Required | Description |
|---|---:|---|
| `STRING_SESSION` | Yes | Pyrogram **user-account** string session. It must belong to a normal Telegram user, not a bot account. |
| `MUSIC_SESSION_TYPE` | No | Keep as `pyrogram`. |
| `SHRUTI_API_URL` | No | Defaults to `https://api.shrutibots.in`. |
| `SHRUTI_API_KEY` | Yes for the primary provider | Your Shruti API key. Get/manage it through the Shruti API bot/dashboard. |
| `MUSIC_FALLBACK_APIS` | Optional | JSON array of additional Shruti-compatible download API providers. Each entry must contain `name`, `url`, and `api_key`; the provider must implement `GET {url}/download?url=VIDEO_ID&type=audio\|video&api_key=KEY` and return the media bytes directly. Example: `[{"name":"Provider2","url":"https://api.example.com","api_key":"your_key"}]`. Store real keys only in Railway Variables. |
| `YOUTUBE_COOKIES` | Optional | Complete Netscape-format YouTube cookies.txt content. Store it only in Railway Variables; it is written to a private temporary file at startup and passed to yt-dlp for YouTube search/metadata extraction. |
| `MUSIC_PLAYER_IMAGE_URL` | Optional | Public HTTPS URL of the fixed player artwork image. When set, the same image is used for every track; title, artist, progress and controls remain dynamic. |\n| `MUSIC_ENGINE_BIN` | No | Defaults to `music/build/music-engine`; Docker build creates this binary. |
| `MUSIC_DOWNLOAD_DIR` | No | Temporary media download directory; defaults to `/tmp/satanslave-music`. |
| `MUSIC_MAX_DOWNLOAD_MB` | No | Maximum accepted media download size in MB; defaults to `512`. |

The Pyrogram string session contains the MTProto API ID and authorization key, so a separate API hash variable is not used by this engine. Treat `STRING_SESSION` like a password: never commit it, post it in a group, or share it with anyone.

## Telegram setup

1. Add the assistant user account represented by `STRING_SESSION` to the target group.
2. Start a Telegram voice chat in that group.
3. Ensure the assistant account is allowed to join and speak in the voice chat.
4. Ensure the bot itself can read group commands.
5. Configure `SHRUTI_API_KEY` before testing YouTube playback.

The C++ worker uses the assistant user account to join the voice chat. A Bot API bot token alone cannot join and stream into a Telegram voice chat.

## Build and isolation

Railway builds the Dockerfile. The build downloads the Linux shared libntgcalls release, compiles the C++ worker with CMake, and installs the Python dependencies. The worker communicates with the Python plugin over newline-delimited JSON on stdin/stdout. Its stderr is forwarded to the bot log.

The native engine is optional at bot startup: if its session or startup is invalid, music reports unavailable while the group-management bot continues. The worker is closed during bot shutdown. The existing PostgreSQL database remains the only database used by SatanSlave; no MongoDB service or connection is introduced.

## Playback pipeline

YouTube search/metadata resolution is done by yt-dlp without downloading the media. If YouTube returns a sign-in/anti-bot challenge, configure a valid, current Netscape-format cookie export in `YOUTUBE_COOKIES`; the plugin writes it to a mode-0600 temporary file and supplies that file to yt-dlp. Cookie authentication may still fail if YouTube expires or rejects the exported session. The plugin tries the primary Shruti `GET /download?url=VIDEO_ID&type=audio|video&api_key=...` endpoint first, then each configured `MUSIC_FALLBACK_APIS` provider in order. Fallback API providers must implement the same response contract and return media bytes directly; arbitrary API URLs are not interchangeable without an adapter. HTTP 429 quota errors immediately advance to the next provider without wasting another request. If all API providers fail, yt-dlp attempts a direct YouTube media download (using `YOUTUBE_COOKIES` when configured); video fallback is capped at 480p where available. Each successful response is saved to a temporary local media file before joining/starting the stream. The downloader validates HTTP status, rejects JSON/HTML error responses, checks received size against Content-Length when available, and enforces `MUSIC_MAX_DOWNLOAD_MB`. The C++ worker reads the completed local file, avoiding a live remote HTTP read during playback. The first queued track is prefetched while the current track plays; temporary files are removed after playback, on queue stop, and during normal shutdown. FFmpeg writes stereo 48 kHz signed 16-bit PCM to libntgcalls, and local-file playback is no longer throttled with `-re`. The actual result still depends on Shruti's returned media, API availability, Railway disk/network performance, FFmpeg, and Telegram voice-chat connectivity.

## Notes

- Queue state is in memory and is cleared when the bot restarts. Temporary media files live under `/tmp` by default and are not persistent storage.
- The assistant account must already be a group participant; the engine does not auto-join a group from a Bot API command.
- The current implementation targets YouTube links/search. Download order is Shruti → configured compatible API providers → yt-dlp direct fallback. If no secondary API is configured, the final yt-dlp fallback still provides a second download path, subject to YouTube availability and authentication.
- The vendored NoxBeats files are the voice/MTProto subset only. NoxBeats' standalone bot, MongoDB store, command system, and Bot API poller are not included.
- libntgcalls is fetched from its upstream release during Docker build; review its LGPL-3.0 license and upstream release terms when changing versions.


The repository's `Music engine Docker build` GitHub Actions workflow builds this same Docker image on relevant `main` updates. A green Python compile check alone does not certify native playback; voice-chat playback must still be tested with a configured assistant account and an active group call.
