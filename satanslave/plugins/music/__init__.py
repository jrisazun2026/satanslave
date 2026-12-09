"""Independent Python command bridge for the C++ voice-streaming worker."""
from __future__ import annotations

import asyncio
import atexit
import html
import json
import logging
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yt_dlp
import httpx
from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto, Message

log = logging.getLogger(__name__)
# HTTPX INFO request logs include query strings; API keys are sent in the query for provider compatibility.
logging.getLogger("httpx").setLevel(logging.WARNING)


def _prepare_youtube_cookiefile() -> str | None:
    """Write Railway's Netscape-format cookie secret to a private temp file."""
    cookie_data = os.getenv("YOUTUBE_COOKIES", "").strip()
    if not cookie_data:
        return None
    if not cookie_data.endswith("\n"):
        cookie_data += "\n"
    fd, cookie_path = tempfile.mkstemp(prefix="satanslave-youtube-", suffix=".cookies")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as cookie_file:
            cookie_file.write(cookie_data)
        log.info("YouTube cookie authentication is configured.")
        return cookie_path
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(cookie_path)
        except OSError:
            pass
        log.exception("Could not prepare the YouTube cookie file; continuing without cookie authentication.")
        return None


_YOUTUBE_COOKIEFILE = _prepare_youtube_cookiefile()
if _YOUTUBE_COOKIEFILE:
    atexit.register(lambda: Path(_YOUTUBE_COOKIEFILE).unlink(missing_ok=True))


class MusicEngineBridge:
    """Owns one isolated C++ worker; worker failure never stops the bot."""

    def __init__(self) -> None:
        self.binary = os.getenv("MUSIC_ENGINE_BIN", "music/build/music-engine")
        self.process: asyncio.subprocess.Process | None = None
        self._reader_task: asyncio.Task | None = None
        self._stderr_task: asyncio.Task | None = None
        self._ready = asyncio.Event()
        self._startup_error: str | None = None
        self._write_lock = asyncio.Lock()
        self._counter = 0
        self._pending: dict[int, asyncio.Future] = {}
        self.on_event = None

    async def start(self) -> bool:
        if self.process and self.process.returncode is None:
            return self._ready.is_set() and self._startup_error is None
        binary = shutil.which(self.binary) if "/" not in self.binary else self.binary
        if not binary or not Path(binary).is_file():
            log.warning("Music engine binary not found at %s; music remains unavailable.", self.binary)
            return False
        self._ready.clear()
        self._startup_error = None
        try:
            self.process = await asyncio.create_subprocess_exec(
                binary,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except Exception:
            log.exception("Could not launch the C++ music engine; bot will continue without music.")
            return False
        self._reader_task = asyncio.create_task(self._read_stdout())
        self._stderr_task = asyncio.create_task(self._read_stderr())
        try:
            await asyncio.wait_for(self._ready.wait(), timeout=45)
        except asyncio.TimeoutError:
            log.error("C++ music engine did not become ready in time.")
            await self._terminate()
            return False
        return self._startup_error is None and self.process is not None and self.process.returncode is None

    async def _read_stdout(self) -> None:
        process = self.process
        if not process or not process.stdout:
            return
        try:
            while line := await process.stdout.readline():
                try:
                    item = json.loads(line.decode("utf-8", "replace"))
                except Exception:
                    log.warning("Ignoring malformed music-engine output.")
                    continue
                event = item.get("event")
                if event == "ready":
                    self._ready.set()
                    log.info("C++ music engine connected (assistant count=%s).", item.get("assistant_count"))
                elif event == "fatal":
                    self._startup_error = str(item.get("error") or "unknown startup error")
                    log.error("C++ music engine startup/runtime error: %s", self._startup_error)
                    self._ready.set()
                elif event:
                    if self.on_event:
                        try:
                            await self.on_event(item)
                        except Exception:
                            log.exception("Music event handler failed.")
                else:
                    future = self._pending.pop(int(item.get("id", -1)), None)
                    if future and not future.done():
                        future.set_result(item)
        finally:
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(RuntimeError("C++ music engine stopped"))
            self._pending.clear()
            self._ready.set()

    async def _read_stderr(self) -> None:
        process = self.process
        if not process or not process.stderr:
            return
        while line := await process.stderr.readline():
            log.info("[music-engine] %s", line.decode("utf-8", "replace").rstrip())

    async def request(self, action: str, **values: Any) -> dict:
        if not await self.start():
            return {"ok": False, "error": "MUSIC_ENGINE_OFFLINE"}
        process = self.process
        if not process or not process.stdin:
            return {"ok": False, "error": "MUSIC_ENGINE_OFFLINE"}
        self._counter += 1
        request_id = self._counter
        future = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        payload = {"id": request_id, "action": action, **values}
        try:
            async with self._write_lock:
                process.stdin.write((json.dumps(payload) + "\n").encode())
                await process.stdin.drain()
            return await asyncio.wait_for(future, timeout=90)
        except Exception as exc:
            self._pending.pop(request_id, None)
            if not future.done():
                future.cancel()
            return {"ok": False, "error": str(exc)}

    async def close(self) -> None:
        process = self.process
        if process and process.returncode is None and process.stdin:
            try:
                self._counter += 1
                future = asyncio.get_running_loop().create_future()
                self._pending[self._counter] = future
                async with self._write_lock:
                    process.stdin.write((json.dumps({"id": self._counter, "action": "shutdown"}) + "\n").encode())
                    await process.stdin.drain()
                await asyncio.wait_for(future, timeout=5)
            except Exception:
                pass
        await self._terminate()

    async def _terminate(self) -> None:
        process = self.process
        if process and process.returncode is None:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=5)
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
        self.process = None


@dataclass
class Track:
    video_id: str
    title: str
    duration: int
    video: bool
    media_path: str | None = None
    prepare_task: asyncio.Task | None = None
    artist: str = "Unknown artist"
    album: str = "Unknown album"
    thumbnail: str | None = None
    volume: int = 10
    bass: int = 0
    paused: bool = False

    @property
    def duration_text(self) -> str:
        if not self.duration:
            return "Live / unknown"
        return f"{self.duration // 60}:{self.duration % 60:02d}"



async def setup_music_database(db_pool) -> None:
    await db_pool.execute("""
        CREATE TABLE IF NOT EXISTS music_plugin_settings (
            chat_id BIGINT PRIMARY KEY,
            enabled BOOLEAN NOT NULL DEFAULT TRUE,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)


class MusicController:
    def __init__(self, bot, bridge: MusicEngineBridge, db_pool) -> None:
        self.bot = bot
        self.bridge = bridge
        self.db_pool = db_pool
        self.api_url = os.getenv("SHRUTI_API_URL", "https://api.shrutibots.in").rstrip("/")
        self.api_key = os.getenv("SHRUTI_API_KEY", "")
        # Optional fixed neon player artwork; set to a publicly reachable image URL.
        self.player_image_url = os.getenv("MUSIC_PLAYER_IMAGE_URL", "").strip()
        self.download_providers: list[dict[str, str]] = []
        if self.api_key:
            self.download_providers.append({"name": "Shruti", "url": self.api_url, "api_key": self.api_key})
        try:
            fallback_config = json.loads(os.getenv("MUSIC_FALLBACK_APIS", "[]"))
            if not isinstance(fallback_config, list):
                raise ValueError("MUSIC_FALLBACK_APIS must be a JSON array")
            for item in fallback_config:
                if not isinstance(item, dict):
                    continue
                url = str(item.get("url") or "").strip().rstrip("/")
                key = str(item.get("api_key") or "").strip()
                name = str(item.get("name") or "Fallback API").strip()[:60]
                if url and key and url != self.api_url:
                    self.download_providers.append({"name": name, "url": url, "api_key": key})
        except (json.JSONDecodeError, ValueError):
            log.error("MUSIC_FALLBACK_APIS is invalid; only the primary provider will be used.")
        self.queues: dict[int, list[Track]] = {}
        self.current: dict[int, Track] = {}
        self.start_errors: dict[int, dict[str, str]] = {}
        self.locks: dict[int, asyncio.Lock] = {}
        self.advancing: set[int] = set()
        self.player_messages: dict[int, Message] = {}
        self.progress_tasks: dict[int, asyncio.Task] = {}
        self.queue_view: set[int] = set()
        self.bridge.on_event = self.handle_engine_event

    def _lock(self, chat_id: int) -> asyncio.Lock:
        return self.locks.setdefault(chat_id, asyncio.Lock())

    async def is_enabled(self, chat_id: int) -> bool:
        value = await self.db_pool.fetchval("SELECT enabled FROM music_plugin_settings WHERE chat_id=$1", chat_id)
        return True if value is None else bool(value)

    def _settings_keyboard(self, chat_id: int, enabled: bool) -> InlineKeyboardMarkup:
        label = "🔴 Turn OFF Music" if enabled else "🟢 Turn ON Music"
        return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=label, callback_data=f"sm:plugin_toggle:{chat_id}")]])

    async def show_settings(self, message: Message) -> None:
        if message.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not message.from_user:
            await message.answer("ഈ command ഗ്രൂപ്പിൽ ഉപയോഗിക്കുക.")
            return
        member = await self.bot.get_chat_member(message.chat.id, message.from_user.id)
        if member.status not in ("administrator", "creator"):
            await message.answer("Music ON/OFF ചെയ്യാൻ Group Admin ആയിരിക്കണം.")
            return
        enabled = await self.is_enabled(message.chat.id)
        status = "🟢 ON" if enabled else "🔴 OFF"
        await message.answer("🎵 <b>Music Plugin Settings</b>\nStatus: " + status + "\nOFF ആക്കിയാൽ നിലവിലെ stream നിർത്തുകയും Queue clear ചെയ്യുകയും ചെയ്യും.", reply_markup=self._settings_keyboard(message.chat.id, enabled))

    async def set_enabled(self, chat_id: int, enabled: bool) -> None:
        await self.db_pool.execute("""
            INSERT INTO music_plugin_settings(chat_id, enabled, updated_at) VALUES($1, $2, NOW())
            ON CONFLICT(chat_id) DO UPDATE SET enabled=EXCLUDED.enabled, updated_at=NOW()
        """, chat_id, enabled)
        if not enabled:
            task = self.progress_tasks.pop(chat_id, None)
            if task and not task.done(): task.cancel()
            async with self._lock(chat_id):
                stopped = self.current.pop(chat_id, None)
                queued = self.queues.pop(chat_id, [])
            if stopped or queued:
                await self.bridge.request("leave", chat_id=chat_id)
            await self._cleanup_track(stopped)
            for item in queued: await self._cleanup_track(item)
            self.queue_view.discard(chat_id)
            player = self.player_messages.get(chat_id)
            if player:
                try:
                    if player.photo:
                        await self.bot.edit_message_caption(chat_id, player.message_id, caption="🔴 <b>Music Plugin OFF</b>\n⏹ Playback stopped · Queue cleared.", parse_mode="HTML", reply_markup=None)
                    else:
                        await self.bot.edit_message_text(chat_id, player.message_id, text="🔴 <b>Music Plugin OFF</b>\n⏹ Playback stopped · Queue cleared.", parse_mode="HTML", reply_markup=None)
                except Exception: pass

    async def _resolve(self, query: str, video: bool) -> Track:
        def extract():
            # Only resolve the YouTube ID/title here; Shruti supplies the media file.
            # Avoid asking yt-dlp to select a downloadable format during lookup.
            options = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True}
            if _YOUTUBE_COOKIEFILE:
                options["cookiefile"] = _YOUTUBE_COOKIEFILE
            with yt_dlp.YoutubeDL(options) as ydl:
                return ydl.extract_info(query if query.startswith(("http://", "https://")) else f"ytsearch1:{query}", download=False, process=False)
        info = await asyncio.to_thread(extract)
        if info and info.get("entries"):
            info = next((entry for entry in info["entries"] if entry), None)
        if not info or not info.get("id"):
            raise ValueError("No matching YouTube video was found.")
        return Track(
            video_id=str(info["id"]),
            title=str(info.get("title") or info["id"]),
            duration=int(info.get("duration") or 0),
            video=video,
            artist=str(info.get("artist") or info.get("creator") or info.get("uploader") or info.get("channel") or "Unknown artist"),
            album=str(info.get("album") or info.get("playlist") or "Unknown album"),
            thumbnail=str(info.get("thumbnail") or "") or None,
        )

    async def _download_from_api(self, track: Track, provider: dict[str, str], path: str) -> int:
        """Fetch one Shruti-compatible provider response into a temporary file."""
        timeout = httpx.Timeout(connect=20.0, read=300.0, write=30.0, pool=20.0)
        params = {"url": track.video_id, "type": "video" if track.video else "audio", "api_key": provider["api_key"]}
        async with httpx.AsyncClient(follow_redirects=True, timeout=timeout) as client:
            async with client.stream("GET", f'{provider["url"]}/download', params=params) as response:
                if response.status_code != 200:
                    detail = (await response.aread())[:300].decode("utf-8", "replace")
                    raise RuntimeError(f'{provider["name"]} API HTTP {response.status_code}: {detail}')
                content_type = response.headers.get("content-type", "").lower()
                if "json" in content_type or "text/html" in content_type:
                    detail = (await response.aread())[:300].decode("utf-8", "replace")
                    raise RuntimeError(f'{provider["name"]} returned an error response: {detail}')
                expected_size = int(response.headers.get("content-length") or 0)
                max_bytes = int(os.getenv("MUSIC_MAX_DOWNLOAD_MB", "512")) * 1024 * 1024
                if expected_size > max_bytes:
                    raise RuntimeError("Media exceeds the configured download size limit")
                written = 0
                with open(path, "wb") as media_file:
                    async for chunk in response.aiter_raw(128 * 1024):
                        if chunk:
                            written += len(chunk)
                            if written > max_bytes:
                                raise RuntimeError("Media exceeded the configured download size limit")
                            media_file.write(chunk)
                if written < 1024 or (expected_size and written != expected_size):
                    raise RuntimeError(f"Incomplete media file ({written}/{expected_size or 'unknown'} bytes)")
                return written

    async def _download_with_ytdlp(self, track: Track, download_dir: Path) -> str:
        """Last-resort YouTube download with progressively broader format retries."""
        def download() -> str:
            prefix = f"fallback-{track.video_id}-"
            max_bytes = int(os.getenv("MUSIC_MAX_DOWNLOAD_MB", "512")) * 1024 * 1024
            # Some uploads expose only muxed/progressive streams, while others
            # expose separate adaptive streams. Retry broader selectors instead
            # of failing the whole song on the first unavailable format.
            formats = (
                [
                    "best[height<=480][ext=mp4]/best[height<=480]/best[ext=mp4]/best",
                    "best[height<=720]/best",
                    "best",
                ]
                if track.video else
                [
                    "bestaudio/best",
                    "best[acodec!=none]/best",
                    "best",
                    "worstaudio/worst",
                ]
            )
            failures: list[str] = []
            video_url = f"https://www.youtube.com/watch?v={track.video_id}"

            for format_selector in formats:
                # Do not let a partial/old file from a failed attempt masquerade
                # as the successful output of the next selector.
                for stale in download_dir.glob(f"{prefix}*"):
                    if stale.is_file():
                        stale.unlink(missing_ok=True)
                options: dict[str, Any] = {
                    "quiet": True, "no_warnings": True, "noplaylist": True,
                    "outtmpl": str(download_dir / f"{prefix}%(id)s.%(ext)s"),
                    "overwrites": True, "continuedl": False, "retries": 2,
                    "fragment_retries": 2, "socket_timeout": 30,
                    "max_filesize": max_bytes,
                    "format": format_selector,
                }
                if _YOUTUBE_COOKIEFILE:
                    options["cookiefile"] = _YOUTUBE_COOKIEFILE
                if track.video:
                    options["merge_output_format"] = "mp4"

                try:
                    with yt_dlp.YoutubeDL(options) as ydl:
                        ydl.download([video_url])
                    candidates = sorted(
                        (p for p in download_dir.glob(f"{prefix}*")
                         if p.is_file() and not p.name.endswith((".part", ".ytdl"))),
                        key=lambda p: p.stat().st_mtime, reverse=True,
                    )
                    for candidate in candidates:
                        size = candidate.stat().st_size
                        if size >= 1024:
                            if size > max_bytes:
                                candidate.unlink(missing_ok=True)
                                raise RuntimeError("yt-dlp media exceeded the configured download size limit")
                            return str(candidate)
                    raise RuntimeError("yt-dlp completed without producing a media file")
                except Exception as exc:
                    failures.append(f"{format_selector}: {str(exc)[:180]}")
                    log.warning(
                        "yt-dlp format attempt failed for video_id=%s selector=%s: %s",
                        track.video_id, format_selector, str(exc)[:160],
                    )

            raise RuntimeError("All yt-dlp format attempts failed: " + " | ".join(failures[-4:]))
        return await asyncio.to_thread(download)

    async def _download_track(self, track: Track) -> str:
        """Try configured API providers in order, then use yt-dlp as a final fallback."""
        if track.media_path and Path(track.media_path).is_file() and Path(track.media_path).stat().st_size > 1024:
            return track.media_path
        download_dir = Path(os.getenv("MUSIC_DOWNLOAD_DIR", "/tmp/satanslave-music"))
        download_dir.mkdir(parents=True, exist_ok=True)
        suffix = ".mp4" if track.video else ".mp3"
        failures: list[str] = []
        for provider in self.download_providers:
            fd, path = tempfile.mkstemp(prefix="track-", suffix=suffix, dir=download_dir)
            os.close(fd)
            try:
                written = await self._download_from_api(track, provider, path)
                track.media_path = path
                log.info("Music media prepared: provider=%s video_id=%s type=%s size=%s bytes",
                         provider["name"], track.video_id, "video" if track.video else "audio", written)
                return path
            except Exception as exc:
                failures.append(f'{provider["name"]}: {str(exc)[:220]}')
                try:
                    os.unlink(path)
                except OSError:
                    pass
                if "429" in str(exc) and "quota" in str(exc).lower():
                    log.warning("Music provider %s quota exhausted; trying the next configured provider.", provider["name"])
                else:
                    log.warning("Music provider %s failed; trying the next configured provider: %s",
                                provider["name"], str(exc)[:180])
        try:
            path = await self._download_with_ytdlp(track, download_dir)
            track.media_path = path
            size = Path(path).stat().st_size
            log.info("Music media prepared: provider=yt-dlp video_id=%s type=%s size=%s bytes",
                     track.video_id, "video" if track.video else "audio", size)
            return path
        except Exception as exc:
            failures.append(f"yt-dlp: {str(exc)[:220]}")
            log.error("All music download providers failed for video_id=%s: %s",
                      track.video_id, " | ".join(failures))
            raise RuntimeError("All media providers failed: " + " | ".join(failures[-4:])) from exc

    async def _cleanup_track(self, track: Track | None) -> None:
        if not track:
            return
        task = track.prepare_task
        if task and task is not asyncio.current_task():
            if not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
            elif not task.cancelled():
                # Retrieve a completed prefetch exception if the track was
                # cleared from the queue before it reached the player.
                try:
                    task.exception()
                except Exception:
                    pass
        if track.media_path:
            try:
                Path(track.media_path).unlink(missing_ok=True)
            except OSError:
                log.warning("Could not remove temporary music file: %s", track.media_path)
            track.media_path = None

    def _prefetch_next(self, chat_id: int) -> None:
        queue = self.queues.get(chat_id, [])
        if queue:
            track = queue[0]
            if track.prepare_task is None:
                track.prepare_task = asyncio.create_task(self._download_track(track))

    @staticmethod
    def _clock(seconds: int) -> str:
        seconds = max(0, int(seconds))
        return f"{seconds // 60}:{seconds % 60:02d}"

    @staticmethod
    def _level_meter(value: int, maximum: int = 10, width: int = 10) -> str:
        value = max(0, min(maximum, int(value)))
        filled = round(width * value / maximum) if maximum else 0
        return "▰" * filled + "▱" * (width - filled)

    def _caption(self, chat_id: int, track: Track, elapsed: int = 0) -> str:
        if track.duration:
            elapsed = min(max(0, elapsed), track.duration)
            filled = min(18, int(18 * elapsed / track.duration))
            timing = f"{self._clock(elapsed)}  " + "━" * filled + "●" + "─" * (18 - filled) + f"  {track.duration_text}"
        else:
            timing = f"{self._clock(elapsed)}  LIVE"
        state = "⏸ PAUSED" if track.paused else "🔴 NOW PLAYING"
        queued = len(self.queues.get(chat_id, []))
        artist = html.escape(track.artist[:100])
        album = html.escape(track.album[:100])
        title = html.escape(track.title[:180])
        return (
            f"🎧 <b>SATANSLAVE PLAYER</b>  ·  {state}\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"🎵 <b>{title}</b>\n"
            f"👤 {artist}\n"
            f"💿 {album}\n\n"
            f"⏱ <code>{timing}</code>\n"
            f"🔊 Volume  <code>{self._level_meter(track.volume)}</code>  <b>{track.volume}/10</b>\n"
            f"🎚 Bass     <code>{self._level_meter(track.bass)}</code>  <b>{track.bass}/10</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"📂 Up next: <b>{queued}</b> track(s)"
        )

    def _player_keyboard(self, chat_id: int, track: Track) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="▶ Resume" if track.paused else "⏸ Pause", callback_data=f"sm:toggle:{chat_id}"),
                InlineKeyboardButton(text="⏭ Skip", callback_data=f"sm:skip:{chat_id}"),
                InlineKeyboardButton(text="📜 Queue", callback_data=f"sm:queue:{chat_id}"),
            ],
            [
                InlineKeyboardButton(text="🔉 VOL −", callback_data=f"sm:vol-:{chat_id}"),
                InlineKeyboardButton(text=f"🔊 {track.volume}/10", callback_data=f"sm:noop:{chat_id}"),
                InlineKeyboardButton(text="VOL + 🔊", callback_data=f"sm:vol+:{chat_id}"),
            ],
            [
                InlineKeyboardButton(text="🎚 Bass −", callback_data=f"sm:bass-:{chat_id}"),
                InlineKeyboardButton(text=f"🎚 {track.bass}/10", callback_data=f"sm:noop:{chat_id}"),
                InlineKeyboardButton(text="Bass + 🎚", callback_data=f"sm:bass+:{chat_id}"),
            ],
        ])

    def _queue_keyboard(self, chat_id: int) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀ Back to Player", callback_data=f"sm:back:{chat_id}")],
            [InlineKeyboardButton(text="⏭ Skip Current", callback_data=f"sm:skip:{chat_id}")],
        ])

    async def _publish_player(self, chat_id: int, track: Track) -> None:
        caption, keyboard = self._caption(chat_id, track), self._player_keyboard(chat_id, track)
        # A configured fixed image keeps the same player artwork across tracks.
        # Track-specific metadata remains live in the caption and inline controls.
        player_photo = self.player_image_url or track.thumbnail
        existing = self.player_messages.get(chat_id)
        if existing:
            try:
                if player_photo:
                    await self.bot.edit_message_media(chat_id=chat_id, message_id=existing.message_id,
                        media=InputMediaPhoto(media=player_photo, caption=caption, parse_mode="HTML"), reply_markup=keyboard)
                elif existing.photo:
                    await self.bot.edit_message_caption(chat_id, existing.message_id, caption=caption, parse_mode="HTML", reply_markup=keyboard)
                else:
                    await self.bot.edit_message_text(chat_id, existing.message_id, text=caption, parse_mode="HTML", reply_markup=keyboard)
                self.queue_view.discard(chat_id)
                return
            except Exception:
                log.debug("Could not edit existing player message; replacing it.", exc_info=True)
        try:
            sent = (await self.bot.send_photo(chat_id, photo=player_photo, caption=caption, parse_mode="HTML", reply_markup=keyboard)
                    if player_photo else await self.bot.send_message(chat_id, caption, parse_mode="HTML", reply_markup=keyboard))
            self.player_messages[chat_id] = sent
        except Exception:
            log.exception("Could not publish music player UI in chat %s", chat_id)
            return
        if existing:
            try: await self.bot.delete_message(chat_id, existing.message_id)
            except Exception: pass
        self.queue_view.discard(chat_id)

    async def _update_player(self, chat_id: int, elapsed: int | None = None) -> None:
        track, message = self.current.get(chat_id), self.player_messages.get(chat_id)
        if not track or not message or chat_id in self.queue_view: return
        if elapsed is None:
            pos = await self.bridge.request("position", chat_id=chat_id)
            elapsed = int(pos.get("result", {}).get("position", pos.get("position", 0))) if pos.get("ok") else 0
        caption = self._caption(chat_id, track, elapsed)
        try:
            if message.photo:
                await self.bot.edit_message_caption(chat_id, message.message_id, caption=caption, parse_mode="HTML", reply_markup=self._player_keyboard(chat_id, track))
            else:
                await self.bot.edit_message_text(chat_id, message.message_id, text=caption, parse_mode="HTML", reply_markup=self._player_keyboard(chat_id, track))
        except Exception as exc:
            if "message is not modified" not in str(exc).lower(): log.debug("Player refresh failed: %s", exc)

    def _start_progress(self, chat_id: int) -> None:
        old = self.progress_tasks.pop(chat_id, None)
        if old and not old.done(): old.cancel()
        async def refresh():
            try:
                while chat_id in self.current:
                    await asyncio.sleep(3)
                    await self._update_player(chat_id)
            except asyncio.CancelledError: pass
        self.progress_tasks[chat_id] = asyncio.create_task(refresh())

    async def _show_queue(self, chat_id: int) -> None:
        message = self.player_messages.get(chat_id)
        if not message or chat_id not in self.current: return
        queue = self.queues.get(chat_id, [])
        lines = ["📜 <b>UP NEXT</b>"] + ([f"{i}. {html.escape(t.title[:100])} · {t.duration_text}" for i,t in enumerate(queue,1)] if queue else ["Queue is empty."])
        text = "\n".join(lines)
        if len(text)>1000: text=text[:990]+"…"
        try:
            if message.photo:
                await self.bot.edit_message_caption(chat_id,message.message_id,caption=text,parse_mode="HTML",reply_markup=self._queue_keyboard(chat_id))
            else:
                await self.bot.edit_message_text(chat_id,message.message_id,text=text,parse_mode="HTML",reply_markup=self._queue_keyboard(chat_id))
            self.queue_view.add(chat_id)
        except Exception as exc: log.debug("Queue view update failed: %s",exc)

    async def _apply_mix(self, chat_id: int, track: Track) -> bool:
        pos=await self.bridge.request("position",chat_id=chat_id)
        result=await self.bridge.request("play",chat_id=chat_id,url=track.media_path,video=track.video,
            seek=int(pos.get("result", {}).get("position", pos.get("position", 0))) if pos.get("ok") else 0,bass=track.bass*10,volume=track.volume)
        return bool(result.get("ok"))

    async def handle_player_callback(self, callback: CallbackQuery) -> None:
        try: _,action,raw_chat=(callback.data or "").split(":",2); chat_id=int(raw_chat)
        except (ValueError,TypeError):
            await callback.answer("Invalid player control.",show_alert=True); return
        if not callback.message or callback.message.chat.id!=chat_id:
            await callback.answer("This player belongs to another chat.",show_alert=True); return
        try:
            member=await self.bot.get_chat_member(chat_id,callback.from_user.id)
            if member.status not in ("administrator","creator"):
                await callback.answer("Only group admins can control music.",show_alert=True); return
        except Exception:
            await callback.answer("Could not verify admin permissions.",show_alert=True); return
        if action == "plugin_toggle":
            enabled = not await self.is_enabled(chat_id)
            await self.set_enabled(chat_id, enabled)
            status = "🟢 ON" if enabled else "🔴 OFF"
            detail = "Music playback enabled." if enabled else "Playback stopped and queue cleared."
            await callback.message.edit_text("🎵 <b>Music Plugin Settings</b>\nStatus: " + status + "\n" + detail, reply_markup=self._settings_keyboard(chat_id, enabled), parse_mode="HTML")
            await callback.answer("Music enabled." if enabled else "Music disabled; stream stopped and queue cleared.")
            return
        track=self.current.get(chat_id)
        if action=="queue": await self._show_queue(chat_id); await callback.answer(); return
        if action=="back": self.queue_view.discard(chat_id); await self._update_player(chat_id); await callback.answer(); return
        if action=="noop": await callback.answer("Use − and + to adjust."); return
        if action=="skip":
            if not track: await callback.answer("Nothing is playing.",show_alert=True); return
            await callback.answer("Skipping…"); await self.bridge.request("leave",chat_id=chat_id); await self._advance(chat_id); return
        if not track: await callback.answer("Nothing is playing.",show_alert=True); return
        if action=="toggle":
            command="resume" if track.paused else "pause"
            result=await self.bridge.request(command,chat_id=chat_id)
            if result.get("ok"):
                track.paused=not track.paused; await self._update_player(chat_id)
                await callback.answer("Paused" if track.paused else "Resumed")
            else: await callback.answer("No active stream.",show_alert=True)
            return
        if action in ("vol-","vol+"): track.volume=max(1,min(10,track.volume+(1 if action=="vol+" else -1)))
        elif action in ("bass-","bass+"): track.bass=max(0,min(10,track.bass+(1 if action=="bass+" else -1)))
        else: await callback.answer("Unknown control.",show_alert=True); return
        if not await self._apply_mix(chat_id,track): await callback.answer("Could not apply audio setting.",show_alert=True); return
        await self._update_player(chat_id)
        await callback.answer(f"Volume {track.volume}/10 · Bass {track.bass}/10")


    async def enqueue(self, message: Message, query: str, video: bool) -> None:
        if message.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            await message.answer("🎵 Music playback commands work inside a group.")
            return
        if not await self.is_enabled(message.chat.id):
            await message.answer("🔴 ഈ ഗ്രൂപ്പിൽ Music Plugin OFF ആണ്. Admin-ന് /musicsettings ഉപയോഗിച്ച് ON ആക്കാം.")
            return
        if not self.download_providers:
            await message.answer("⚠️ Music is not configured yet. Add <code>SHRUTI_API_KEY</code> or a compatible provider in <code>MUSIC_FALLBACK_APIS</code>.")
            return
        status = await message.answer("🔎 Searching YouTube…")
        try:
            track = await self._resolve(query, video)
        except Exception as exc:
            await status.edit_text(f"❌ Search failed: {html.escape(str(exc)[:250])}")
            return

        chat_id = message.chat.id
        start_now = False
        async with self._lock(chat_id):
            if chat_id in self.current:
                self.queues.setdefault(chat_id, []).append(track)
                position = len(self.queues[chat_id])
            else:
                self.current[chat_id] = track
                start_now = True
                position = 0

        if start_now:
            ok = await self._start_track(chat_id, track)
            if ok:
                self._prefetch_next(chat_id)
                await self._publish_player(chat_id, track)
                self._start_progress(chat_id)
                try: await status.delete()
                except Exception: pass
            else:
                async with self._lock(chat_id):
                    if self.current.get(chat_id) is track:
                        self.current.pop(chat_id, None)
                await self._cleanup_track(track)
                failure = self.start_errors.pop(chat_id, {})
                if failure.get("error") == "ASSISTANT_SESSION_REVOKED":
                    await status.edit_text(
                        "🔐 Telegram rejected the music assistant session (SESSION_REVOKED). "
                        "Create a fresh Pyrogram STRING_SESSION for a normal user account, "
                        "replace Railway's STRING_SESSION variable, and redeploy SatanSlave. "
                        "Do not paste the session string into this chat."
                    )
                else:
                    detail = " · ".join(x for x in (failure.get("error", ""), failure.get("detail", "")) if x)
                    suffix = f"\nEngine: {html.escape(detail[:240])}" if detail else ""
                    await status.edit_text(
                        "❌ Could not start the voice stream. Check the assistant account, "
                        "group membership, active voice chat, and media engine." + suffix
                    )
        else:
            if position == 1:
                self._prefetch_next(chat_id)
            await self._update_player(chat_id)
            try: await status.delete()
            except Exception: pass

    async def _start_track(self, chat_id: int, track: Track) -> bool:
        try:
            if track.prepare_task:
                track.media_path = await track.prepare_task
                track.prepare_task = None
            else:
                track.media_path = await self._download_track(track)
            result = await self.bridge.request("play", chat_id=chat_id, url=track.media_path, video=track.video, bass=track.bass*10, volume=track.volume)
            if not result.get("ok"):
                payload = result.get("result") if isinstance(result.get("result"), dict) else result
                self.start_errors[chat_id] = {
                    "error": str(payload.get("error") or result.get("error") or "PLAY_FAILED"),
                    "detail": str(payload.get("detail") or result.get("detail") or ""),
                }
                log.error("Music engine rejected prepared media for chat %s: %s", chat_id, payload)
                return False
            self.start_errors.pop(chat_id, None)
            return True
        except Exception:
            log.exception("Could not prepare/start media for chat %s", chat_id)
            return False

    async def _advance(self, chat_id: int) -> None:
        # A stop and a natural stream-end callback can race; advance only once.
        if chat_id in self.advancing:
            return
        self.advancing.add(chat_id)
        try:
            while True:
                async with self._lock(chat_id):
                    finished = self.current.pop(chat_id, None)
                    queue = self.queues.get(chat_id, [])
                    next_track = queue.pop(0) if queue else None
                    if next_track:
                        self.current[chat_id] = next_track
                    else:
                        self.queues.pop(chat_id, None)
                await self._cleanup_track(finished)
                if not next_track:
                    task=self.progress_tasks.pop(chat_id,None)
                    if task and not task.done(): task.cancel()
                    player=self.player_messages.get(chat_id)
                    if player:
                        try:
                            if player.photo: await self.bot.edit_message_caption(chat_id,player.message_id,caption="🏁 <b>Queue finished.</b>",parse_mode="HTML",reply_markup=None)
                            else: await self.bot.edit_message_text(chat_id,player.message_id,text="🏁 <b>Queue finished.</b>",parse_mode="HTML",reply_markup=None)
                        except Exception: pass
                    return
                if not await self._start_track(chat_id, next_track):
                    failure = self.start_errors.pop(chat_id, {})
                    await self._cleanup_track(next_track)
                    if failure.get("error") == "ASSISTANT_SESSION_REVOKED":
                        async with self._lock(chat_id):
                            remaining = self.queues.pop(chat_id, [])
                            self.current.pop(chat_id, None)
                        for queued_track in remaining:
                            await self._cleanup_track(queued_track)
                        await self.bot.send_message(
                            chat_id,
                            "🔐 Music stopped: Telegram revoked the assistant session. "
                            "The owner must replace Railway's STRING_SESSION with a fresh "
                            "Pyrogram user-account session and redeploy."
                        )
                        return
                    log.warning("Skipping a track that failed preparation/playback in chat %s: %s", chat_id, failure)
                    continue
                self._prefetch_next(chat_id)
                await self._publish_player(chat_id, next_track)
                self._start_progress(chat_id)
                return
        finally:
            self.advancing.discard(chat_id)

    async def handle_engine_event(self, event: dict) -> None:
        if event.get("event") == "stream_end":
            asyncio.create_task(self._advance(int(event["chat_id"])))
        elif event.get("event") == "connection_lost":
            chat_id = int(event["chat_id"])
            async with self._lock(chat_id):
                stopped = self.current.pop(chat_id, None)
                queued = self.queues.pop(chat_id, [])
            await self._cleanup_track(stopped)
            for track in queued: await self._cleanup_track(track)
            task=self.progress_tasks.pop(chat_id,None)
            if task and not task.done(): task.cancel()
            await self.bot.send_message(chat_id, "⚠️ Music voice connection was lost; the queue was stopped.")

    async def control(self, message: Message, action: str) -> None:
        if message.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            await message.answer("Use this command in a group.")
            return
        if message.from_user:
            member = await self.bot.get_chat_member(message.chat.id, message.from_user.id)
            if member.status not in ("administrator", "creator"):
                await message.answer("Only group admins can control the music player.")
                return
        chat_id = message.chat.id
        if action == "skip":
            async with self._lock(chat_id):
                has_track = chat_id in self.current
            if not has_track:
                await message.answer("Nothing is playing.")
                return
            await self.bridge.request("leave", chat_id=chat_id)
            await self._advance(chat_id)
            await message.answer("⏭ Skipped.")
            return
        if action == "end":
            task=self.progress_tasks.pop(chat_id,None)
            if task and not task.done(): task.cancel()
            async with self._lock(chat_id):
                stopped = self.current.pop(chat_id, None)
                queued = self.queues.pop(chat_id, [])
            result = await self.bridge.request("leave", chat_id=chat_id)
            await self._cleanup_track(stopped)
            for track in queued: await self._cleanup_track(track)
            player=self.player_messages.get(chat_id)
            if player:
                try:
                    if player.photo: await self.bot.edit_message_caption(chat_id,player.message_id,caption="⏹ <b>Playback stopped · queue cleared.</b>",parse_mode="HTML",reply_markup=None)
                    else: await self.bot.edit_message_text(chat_id,player.message_id,text="⏹ <b>Playback stopped · queue cleared.</b>",parse_mode="HTML",reply_markup=None)
                except Exception: pass
            await message.answer("⏹ Music stopped and queue cleared." if result.get("ok") else "Music engine is not connected.")
            return
        result = await self.bridge.request(action, chat_id=chat_id)
        if result.get("ok"):
            track=self.current.get(chat_id)
            if track: track.paused=(action=="pause"); await self._update_player(chat_id)
            await message.answer("⏸ Paused." if action == "pause" else "▶️ Resumed.")
        else:
            await message.answer("No active music stream was found.")

    async def shutdown(self) -> None:
        for task in self.progress_tasks.values():
            if not task.done(): task.cancel()
        self.progress_tasks.clear()
        for chat_id in list(self.current):
            try:
                await self.bridge.request("leave", chat_id=chat_id)
            except Exception:
                pass
            current = self.current.pop(chat_id, None)
            queued = self.queues.pop(chat_id, [])
            await self._cleanup_track(current)
            for track in queued:
                await self._cleanup_track(track)


def register_music(bot, bridge: MusicEngineBridge, db_pool) -> Router:
    router = Router()
    controller = MusicController(bot, bridge, db_pool)

    @router.callback_query(F.data.startswith("sm:"))
    async def player_callback(callback: CallbackQuery) -> None:
        await controller.handle_player_callback(callback)

    @router.message(Command("musicsettings"))
    async def music_settings_handler(message: Message) -> None:
        await controller.show_settings(message)

    @router.message(Command("play"))
    async def play_handler(message: Message) -> None:
        if message.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP) and not await controller.is_enabled(message.chat.id):
            await message.answer("🔴 Music Plugin OFF ആണ്. വീണ്ടും ഉപയോഗിക്കാൻ Group Admin /musicsettings വഴി ON ആക്കണം.")
            return
        query = message.text.split(maxsplit=1)[1].strip() if message.text and len(message.text.split(maxsplit=1)) > 1 else ""
        if not query:
            await message.answer("Usage: <code>/play song name or YouTube link</code>")
            return
        await controller.enqueue(message, query, False)

    @router.message(Command("vplay"))
    async def vplay_handler(message: Message) -> None:
        if message.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP) and not await controller.is_enabled(message.chat.id):
            await message.answer("🔴 Music Plugin OFF ആണ്. വീണ്ടും ഉപയോഗിക്കാൻ Group Admin /musicsettings വഴി ON ആക്കണം.")
            return
        query = message.text.split(maxsplit=1)[1].strip() if message.text and len(message.text.split(maxsplit=1)) > 1 else ""
        if not query:
            await message.answer("Usage: <code>/vplay video name or YouTube link</code>")
            return
        await controller.enqueue(message, query, True)

    async def skip_handler(message: Message) -> None:
        await controller.control(message, "skip")

    async def end_handler(message: Message) -> None:
        await controller.control(message, "end")

    async def pause_handler(message: Message) -> None:
        await controller.control(message, "pause")

    async def resume_handler(message: Message) -> None:
        await controller.control(message, "resume")

    router.message.register(skip_handler, Command("skip"))
    router.message.register(end_handler, Command("end"))
    router.message.register(pause_handler, Command("pause"))
    router.message.register(resume_handler, Command("resume"))

    return router


