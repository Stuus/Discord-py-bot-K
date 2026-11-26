import asyncio
import datetime
import os
import shutil
import subprocess
import sys
import threading
import time
from typing import Optional

import discord
from discord import app_commands
from discord.app_commands import Choice
from discord.ext import commands
from discord.ext import voice_recv
from discord.opus import Decoder, OpusError

from tools.color import Color as C

# Patch Decoder.decode to avoid crashes when receiving corrupted Opus packets
_original_decode = Decoder.decode


def _safe_decode(self, data, *args, **kwargs):
    try:
        return _original_decode(self, data, *args, **kwargs)
    except OpusError:
        # If the stream is corrupted, return 20ms of silence PCM (48000Hz * 2 channels * 2 bytes * 0.02s = 3840 bytes)
        return b'\x00' * 3840


Decoder.decode = _safe_decode

# Apply runtime patch for DAVE E2EE decryption (fixes Issue #53 where received audio is garbled on discord.py 2.7+)
def _apply_dave_patch():
    try:
        from davey import MediaType
        import discord.ext.voice_recv.opus as recv_opus
        import discord.ext.voice_recv.router as recv_router

        if getattr(recv_opus, '_dave_patched', False):
            return

        recv_opus._dave_patched = True
        recv_opus.has_dave = True
        recv_opus.MediaType = MediaType

        orig_init = recv_opus.PacketDecoder.__init__

        def _patched_init(self, router, ssrc):
            orig_init(self, router, ssrc)
            self.vc = getattr(self.sink, 'voice_client', None)
            if self.vc and getattr(self.vc, '_connection', None):
                dave = getattr(self.vc._connection, 'dave_session', None)
                if dave is not None:
                    try:
                        dave.set_passthrough_mode(True, 10)
                    except Exception:
                        pass

        recv_opus.PacketDecoder.__init__ = _patched_init

        def _patched_process_packet(self, packet):
            pcm = None

            member = self._get_cached_member()
            if member is None:
                self._cached_id = self.sink.voice_client._get_id_from_ssrc(self.ssrc)  # type: ignore
                member = self._get_cached_member()

            if getattr(self, 'vc', None) is None:
                self.vc = getattr(self.sink, 'voice_client', None)

            # Decrypt DAVE E2EE payload to raw Opus data
            if (
                not packet.is_silence()
                and packet.decrypted_data is not None
                and getattr(self, 'vc', None) is not None
                and getattr(self.vc, '_connection', None) is not None
                and getattr(self.vc._connection, 'dave_session', None) is not None
                and getattr(self.vc._connection.dave_session, 'ready', False)
                and member is not None
            ):
                try:
                    packet.decrypted_data = self.vc._connection.dave_session.decrypt(
                        member.id, MediaType.audio, bytes(packet.decrypted_data)
                    )
                except Exception:
                    self._last_seq = packet.sequence
                    self._last_ts = packet.timestamp
                    return recv_opus.VoiceData(packet, None, pcm=b'')

            if not self.sink.wants_opus():
                packet, pcm = self._decode_packet(packet)

            data = recv_opus.VoiceData(packet, member, pcm=pcm)
            self._last_seq = packet.sequence
            self._last_ts = packet.timestamp
            return data

        recv_opus.PacketDecoder._process_packet = _patched_process_packet

        # Patch PacketRouter._do_run to ignore dropped/empty source data
        orig_do_run = recv_router.PacketRouter._do_run

        def _patched_do_run(self):
            while not self._end_thread.is_set():
                self.waiter.wait()
                with self._lock:
                    for decoder in self.waiter.items:
                        data = decoder.pop_data()
                        if data is not None and getattr(data, 'source', None) is not None:
                            self.sink.write(data.source, data)

        recv_router.PacketRouter._do_run = _patched_do_run

    except ImportError:
        pass


_apply_dave_patch()

__dependencies__ = [
    "tools/ffmpeg.exe",
    "libopus/libopus-0.x64.dll",
]


class DummyData:
    def __init__(self, pcm: bytes):
        self.pcm = pcm
        self.packet = None


class StatsSink(voice_recv.AudioSink):
    """AudioSink that collects per-user speaking statistics and inserts silence based on RTP timestamps."""

    def __init__(self, filename: str, done_event: Optional[threading.Event] = None):
        super().__init__()
        self.wav_sink = voice_recv.WaveSink(filename)
        self._register_child(self.wav_sink)
        self.stats = {}
        self.start_time = time.time()
        self.last_user = None
        self.last_timestamp = None
        self.done_event = done_event

    def wants_opus(self) -> bool:
        return False

    def write(self, user, data):
        if not user or not getattr(data, 'packet', None):
            return

        user_id = user.id
        if user_id not in self.stats:
            self.stats[user_id] = {'packets': 0, 'bytes': 0, 'name': user.name}

        self.stats[user_id]['packets'] += 1
        self.stats[user_id]['bytes'] += len(data.pcm)

        timestamp = data.packet.timestamp

        # If it's the same user, calculate missing silence frames using the RTP timestamp
        if self.last_user == user_id and self.last_timestamp is not None:
            missing_samples = timestamp - self.last_timestamp - 960
            if missing_samples > 0:
                missing_frames = missing_samples // 960
                # Limit to 10 seconds of silence to prevent giant files if quiet for a long time
                if 0 < missing_frames < 500:
                    self.wav_sink.write(user, DummyData(b'\x00' * 3840 * missing_frames))

        self.last_user = user_id
        self.last_timestamp = timestamp

        # Write to underlying wav sink
        self.wav_sink.write(user, data)

    def cleanup(self) -> None:
        try:
            self.wav_sink.cleanup()
        except Exception:
            pass
        if self.done_event:
            self.done_event.set()


class CogVoice(commands.Cog):
    def __init__(self, client: commands.Bot):
        self.client = client

    @staticmethod
    def _get_base_dir() -> str:
        """Return executable directory when packaged, or project root otherwise."""
        if getattr(sys, "frozen", False):
            return os.path.dirname(sys.executable)
        return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    @staticmethod
    def _get_ffmpeg_path() -> str:
        """Find the path to the ffmpeg executable."""
        ffmpeg_in_path = shutil.which("ffmpeg")
        if ffmpeg_in_path:
            return ffmpeg_in_path

        for base_dir in (CogVoice._get_base_dir(), os.path.abspath(".")):
            local_ffmpeg = os.path.join(base_dir, "tools", "ffmpeg.exe")
            if os.path.exists(local_ffmpeg):
                return local_ffmpeg

        return "ffmpeg"

    @staticmethod
    async def _send_followup(
        interaction: discord.Interaction,
        content: str = "",
        file_path: Optional[str] = None,
    ) -> None:
        """Helper to send a followup message with optional file and fallback to channel.send."""
        if file_path and os.path.exists(file_path):
            filename = os.path.basename(file_path)
            try:
                with open(file_path, "rb") as f:
                    discord_file = discord.File(f, filename=filename)
                    await interaction.followup.send(content=content, file=discord_file)
            except Exception:
                channel = interaction.channel
                if isinstance(channel, discord.abc.Messageable):
                    with open(file_path, "rb") as f:
                        discord_file = discord.File(f, filename=filename)
                        await channel.send(content=content, file=discord_file)
        else:
            try:
                await interaction.followup.send(content=content)
            except Exception:
                channel = interaction.channel
                if isinstance(channel, discord.abc.Messageable):
                    await channel.send(content=content)

    @app_commands.command(
        name="record",
        description="Record audio in voice channel",
    )
    @app_commands.choices(file_types=[
        Choice(name='wav', value=1),
        Choice(name='mp3', value=2),
    ])
    @app_commands.describe(
        file_types="Select file type to record",
        time="Recording time in seconds (1-600)",
    )
    async def record(
        self,
        interaction: discord.Interaction,
        file_types: Choice[int] = 1,
        time: discord.app_commands.Range[int, 1, 600] = 10,
    ):
        if interaction.user.voice is None or interaction.user.voice.channel is None:
            await interaction.response.send_message(
                "You are not connected to a voice channel.",
                ephemeral=True,
                delete_after=60,
            )
            return

        target_channel = interaction.user.voice.channel
        vc = interaction.guild.voice_client

        needs_reconnect = True
        if vc is not None:
            if vc.channel.id == target_channel.id and isinstance(vc, voice_recv.VoiceRecvClient):
                needs_reconnect = False
            else:
                await vc.disconnect()
                await asyncio.sleep(1.0)

        if needs_reconnect:
            try:
                vc = await target_channel.connect(cls=voice_recv.VoiceRecvClient)
            except discord.ClientException:
                await asyncio.sleep(1.0)
                vc = await target_channel.connect(cls=voice_recv.VoiceRecvClient)

        if not vc or not vc.is_connected():
            await interaction.response.send_message(
                f"Error: Failed to connect to {target_channel.mention}. Please try again.",
                ephemeral=True,
            )
            return

        if hasattr(vc, '_connection') and getattr(vc._connection, 'dave_session', None) is not None:
            try:
                vc._connection.dave_session.set_passthrough_mode(True, 10)
            except Exception:
                pass

        if vc.is_listening():
            await interaction.response.send_message(
                "The bot is already recording audio in this server.",
                ephemeral=True,
                delete_after=60,
            )
            return

        file_type_val = file_types.value if isinstance(file_types, Choice) else file_types
        fmt = "mp3" if file_type_val == 2 else "wav"
        duration = int(time)

        ffmpeg_path = self._get_ffmpeg_path()
        if fmt == "mp3" and not shutil.which(ffmpeg_path) and not os.path.exists(ffmpeg_path):
            await interaction.response.send_message(
                "FFmpeg executable not found. Please install FFmpeg to record in MP3 format, or select WAV.",
                ephemeral=True,
            )
            return

        tmp_dir = os.path.abspath(os.path.join(self._get_base_dir(), "assets", "tmp"))
        os.makedirs(tmp_dir, exist_ok=True)

        dt = str(datetime.datetime.now())[:-7].replace(" ", "_").replace(":", "-")
        wav_filename = f"{dt}_{interaction.guild_id}.wav"
        mp3_filename = f"{dt}_{interaction.guild_id}.mp3"
        wav_path = os.path.join(tmp_dir, wav_filename)
        mp3_path = os.path.join(tmp_dir, mp3_filename)

        cleanup_event = threading.Event()
        s_sink = StatsSink(wav_path, done_event=cleanup_event)

        await interaction.response.send_message(
            f"Ready to record @ {target_channel.mention} for **{duration}** second(s) (`{fmt}`). Please speak!"
        )

        try:
            vc.listen(sink=s_sink)
            await asyncio.sleep(duration)
        except Exception as e:
            await self._send_followup(interaction, f"An error occurred during recording: {e}")
            return
        finally:
            if vc.is_connected() and vc.is_listening():
                vc.stop_listening()
            # Wait up to 10 seconds for sink cleanup and file flushing
            await asyncio.to_thread(cleanup_event.wait, timeout=10.0)

        try:
            if not os.path.exists(wav_path):
                await self._send_followup(interaction, "❌ Recording failed: Audio file was not created.")
                return

            wav_size = os.path.getsize(wav_path)
            is_empty = wav_size <= 44

            # Generate statistics block
            stats_msg = "## Statistics: \n```text\n"
            for uid, stat in s_sink.stats.items():
                u = f"User: {stat['name']}"
                s = f"Speak: {stat['packets'] * 0.02:.2f}s"
                p = f"packets: {stat['bytes']} bytes"
                stats_msg += f"{u:<30} | {s:<30} | {p:<30}\n"
            if not s_sink.stats or is_empty:
                stats_msg += "No audio detected or missing Opus decoder.\n"
            stats_msg += "```"

            if is_empty:
                await self._send_followup(
                    interaction,
                    f"{stats_msg}\n Recording completed, but no voice activity was detected.",
                )
                return

            max_size = 24 * 1024 * 1024
            send_filepath = wav_path

            # If user selected MP3 or WAV file exceeds Discord's upload limit, transcode to MP3
            should_transcode = (fmt == "mp3") or (wav_size > max_size)

            if should_transcode and (os.path.exists(ffmpeg_path) or shutil.which(ffmpeg_path)):
                try:
                    cmd = [
                        ffmpeg_path,
                        "-y",
                        "-i", wav_path,
                        "-acodec", "libmp3lame",
                        "-ab", "192k",
                        mp3_path,
                    ]
                    res = await asyncio.to_thread(subprocess.run, cmd, capture_output=True)
                    if res.returncode == 0 and os.path.exists(mp3_path):
                        send_filepath = mp3_path
                except Exception:
                    pass

            send_size = os.path.getsize(send_filepath)
            if send_size > max_size:
                await self._send_followup(
                    interaction,
                    f"{stats_msg}\nRecording finished, but audio file size ({send_size / (1024 * 1024):.1f}MB) exceeds Discord's 25MB file upload limit.",
                )
                return

            target_filename = os.path.basename(send_filepath)
            msg = f"{stats_msg}\n## Sound recorded as **`{target_filename}`**"
            if send_filepath == mp3_path and fmt == "wav":
                msg += " *(Converted to MP3 due to Discord upload limit)*"

            await self._send_followup(interaction, content=msg, file_path=send_filepath)

        finally:
            for p in (wav_path, mp3_path):
                if p and os.path.exists(p):
                    try:
                        os.remove(p)
                    except Exception:
                        pass


async def setup(client: commands.Bot) -> None:
    if not discord.opus.is_loaded():
        base_dir = CogVoice._get_base_dir()
        cwd_dir = os.path.abspath(".")
        opus_candidates = [
            os.path.join(base_dir, "libopus-0.x64.dll"),
            os.path.join(base_dir, "libopus", "libopus-0.x64.dll"),
            os.path.join(cwd_dir, "libopus-0.x64.dll"),
            os.path.join(cwd_dir, "libopus", "libopus-0.x64.dll"),
            "libopus-0.x64.dll",
            "libopus-0.x86.dll",
            "opus",
        ]
        for lib in opus_candidates:
            try:
                discord.opus.load_opus(lib)
                if discord.opus.is_loaded():
                    break
            except Exception:
                pass

        if not discord.opus.is_loaded():
            try:
                discord.opus._load_default()
            except Exception:
                pass

    await client.add_cog(CogVoice(client))
    dt = str(datetime.datetime.now())[:-7]
    print(f'{dt} {C.blue}[Cog]{C.reset} -> {C.lightblue}load cog_voice{C.reset}')