"""Check a converted file before it is allowed to replace the original."""
from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from .jobobject import kill_with_app
from .models import Decision, MediaInfo, VerifyResult
from .probe import ProbeError, ScanStopped, probe, scan_streams
from .quality import H265_MIN_SAVINGS, HDR_TRANSFERS, MIN_SAVINGS

CHECKS = ("length", "tracks", "smaller", "plays")
STOP_POLL_SECONDS = 0.2
STDERR_KEEP_BYTES = 8 * 1024  # the first errors, which are the ones that explain a failure
# Repeated timestamps carried over from the original; the null output complains but every
# frame still decodes, so this alone never fails a file.
HARMLESS_TIMESTAMPS = b"non monotonically increasing dts to muxer"

REASONS = {
    "length": "New file is a different length",
    "tracks": "New file is missing expected tracks",
    "smaller": "Would not save enough",
    "plays": "New file failed the playback check",
}
PLAYBACK_STEP = "Checking playback"
TRACKS_STEP = "Checking tracks"
LOST_DOLBY_VISION = "New file lost the Dolby Vision picture"
SOURCE_CUT_SHORT ="The original seems to be cut short, so it was left alone"


class _SourceCutShort(Exception):
    """The original's own packets stop well before the length its header states."""


def _language(stream) -> str:
    return (stream.language or "und").strip().lower() or "und"


def _transfer(value):
    return None if value in (None, "", "unknown") else value


def _same_transfer(source, output) -> bool:
    """The output keeps the original's transfer. An untagged original may come out tagged BT.709:
    AMD's encoder writes that into untagged HD video, and it is how players read such files
    anyway. A tagged original, or an HDR transfer appearing, must still match exactly."""
    src, out = _transfer(source), _transfer(output)
    return src == out or (src is None and out == "bt709")


def _tracks_ok(source: MediaInfo, output: MediaInfo, decision: Decision) -> bool:
    removed = set(decision.remove_audio)
    for kind in ("audio", "subtitle"):
        expected = [
            _language(s) for s in source.streams
            if s.kind == kind and not s.is_cover_art
            and not (kind == "audio" and s.index in removed)
        ]
        actual = [
            _language(s) for s in output.streams
            if s.kind == kind and not s.is_cover_art
        ]
        if expected != actual:
            return False
    if decision.action == "convert":
        if output.video_codec != "hevc":
            return False
    elif output.video_codec != source.video_codec:
        return False
    if not _same_transfer(source.color_transfer, output.color_transfer):
        return False
    if source.color_transfer in HDR_TRANSFERS:
        if source.color_primaries != output.color_primaries:
            return False
        if not output.bit_depth or output.bit_depth <= 8:
            return False
    return True


def _main_video(info: MediaInfo):
    return next((s for s in info.streams if s.kind == "video" and not s.is_cover_art), None)


def _kept_pairs(source: MediaInfo, output: MediaInfo, decision: Decision):
    """(source index, output index) for the main video and each kept audio stream."""
    removed = set(decision.remove_audio)
    sv, ov = _main_video(source), _main_video(output)
    if sv is None or ov is None:
        return None
    src_audio = [s.index for s in source.streams if s.kind == "audio"
                 and not s.is_cover_art and s.index not in removed]
    out_audio = [s.index for s in output.streams if s.kind == "audio" and not s.is_cover_art]
    if len(src_audio) != len(out_audio):
        return None
    return [(sv.index, ov.index)] + list(zip(src_audio, out_audio))


def _falls_short(span: float, stated: float) -> bool:
    return span < stated - max(1.0, 0.02 * stated)


def _source_cut_short(source: MediaInfo, spans: dict, pairs) -> bool:
    """True if reading the original stopped early, which would also shorten the new file and
    hide it from the stream comparison. Any doubt about the header counts as not cut short."""
    kept = [spans[s] for s, _ in pairs]
    start = min(k.start for k in kept)
    end = max(k.end for k in kept)
    span = end - start
    if not _falls_short(span, source.duration):
        return False
    # Another stream outlasts the kept ones, such as a lone late subtitle. Reading got past the
    # end of the kept streams, and that stream is what the header's longer length describes.
    if max(s.end for s in spans.values()) > end + 1.0:
        return False
    # Some headers count from zero rather than from the first packet, so a large start offset
    # is part of the stated length. With an offset bigger than that length this can't fail.
    return _falls_short(span, source.duration - start)


# Soundtracks with over a thousand packets a second. Listing their packets is what makes a
# scan slow, so each gets its own ffprobe; every ffprobe reads the whole file, so the rest are
# listed together.
def _packet_heavy(stream) -> bool:
    codec = (stream.codec or "").lower()
    return codec in ("truehd", "mlp") or codec.startswith("pcm_")


def _scan_groups(info: MediaInfo, wanted) -> Optional[list]:
    """What each ffprobe should list (`-select_streams` specifiers), or None for one ffprobe
    listing the whole file, which is quickest when nothing in it is packet-heavy."""
    if not any(_packet_heavy(st) for st in info.streams):
        return None
    chosen = [st for st in info.streams if st.index in set(wanted)]
    groups: list = [st.index for st in chosen if _packet_heavy(st)]
    light = [st for st in chosen if not _packet_heavy(st)]
    for kind, spec in (("video", "v"), ("subtitle", "s")):
        if any(st.kind == kind for st in light):
            groups.append(spec)
    groups += [st.index for st in light if st.kind not in ("video", "subtitle")]
    return groups


def _stream_lengths_ok(source: MediaInfo, output: MediaInfo, out_path, decision,
                       ffprobe, should_stop, on_progress=None):
    """True/False, or None when stopped. Raises `_SourceCutShort` for a cut-short original.

    Each kept stream must start and end where its source stream does (both measured
    from the earliest packet of the kept streams, so a source that starts at a
    non-zero time is fine) and must not have a bigger hole between packets.
    """
    pairs = _kept_pairs(source, output, decision)
    if pairs is None:
        return False
    # Both files are read at the same time. Only the kept streams of the original are needed;
    # every stream of the new file is read, so an error anywhere in it is seen.
    kept_src = _scan_groups(source, [s for s, _ in pairs])
    every_out = _scan_groups(output, [st.index for st in output.streams])
    fractions = [0.0, 0.0]

    def half(side: int):
        if on_progress is None:
            return None

        def report(fraction: float) -> None:
            fractions[side] = fraction
            on_progress(sum(fractions) / 2)
        return report

    found: dict = {}

    def read(side: str, *args, **kwargs) -> None:
        try:
            found[side] = scan_streams(*args, **kwargs)
        except (ScanStopped, ProbeError) as exc:
            found[side] = exc

    readers = [
        threading.Thread(target=read, daemon=True, args=("src", source.path, ffprobe, should_stop),
                         kwargs=dict(strict=False, duration=source.duration,
                                     on_progress=half(0), streams=kept_src)),
        threading.Thread(target=read, daemon=True, args=("out", out_path, ffprobe, should_stop),
                         kwargs=dict(strict=True, duration=output.duration or source.duration,
                                     on_progress=half(1), streams=every_out)),
    ]
    for reader in readers:
        reader.start()
    for reader in readers:
        reader.join()
    src, out = found.get("src"), found.get("out")
    if isinstance(src, ScanStopped) or isinstance(out, ScanStopped) or should_stop():
        return None
    if isinstance(src, ProbeError) or isinstance(out, ProbeError) or src is None or out is None:
        return False
    if any(s not in src or o not in out for s, o in pairs):
        return False
    if _source_cut_short(source, src, pairs):
        # A stream that wasn't read may outlast the kept ones; read the rest before deciding.
        rest = [st.index for st in source.streams if st.index not in src]
        if rest:
            try:
                src = {**src, **scan_streams(source.path, ffprobe, should_stop, strict=False,
                                             streams=rest)}
            except ScanStopped:
                return None
            except ProbeError:
                pass
        if _source_cut_short(source, src, pairs):
            raise _SourceCutShort()
    allowed = max(1.0, 0.002 * source.duration)
    src_origin = min(src[s].start for s, _ in pairs)
    out_origin = min(out[o].start for _, o in pairs)
    for s_idx, o_idx in pairs:
        s, o = src[s_idx], out[o_idx]
        if abs((s.start - src_origin) - (o.start - out_origin)) > allowed:
            return False
        if abs((s.end - src_origin) - (o.end - out_origin)) > allowed:
            return False
        if o.max_gap > s.max_gap + allowed:
            return False
    return True


def _smaller_ok(source: MediaInfo, output: MediaInfo, decision: Decision) -> bool:
    # Removing soundtracks only copies everything else, so any saving is worth having; a
    # minimum share is only asked of a conversion, whose new picture costs some quality.
    if decision.action == "strip_only":
        return output.size < source.size
    least = H265_MIN_SAVINGS if decision.sample_first else MIN_SAVINGS
    return output.size <= source.size * (1 - least)


def _read_progress(stream, duration: float, on_progress, on_rate) -> None:
    """Follow FFmpeg's -progress lines and report how far the decode has got."""
    fps = None
    for raw in iter(stream.readline, b""):
        key, _, value = raw.decode("ascii", "replace").strip().partition("=")
        try:
            if key == "fps":
                fps = float(value) or None
            elif key == "speed" and on_rate is not None:
                speed = float(value.rstrip("x")) if value not in ("", "N/A") else None
                on_rate(fps, speed)
            elif key == "out_time_us" and on_progress is not None and duration > 0:
                on_progress(max(0.0, min(1.0, int(value) / 1_000_000 / duration)))
        except ValueError:
            continue


def _ffmpeg_pass(args: list, ffmpeg, should_stop: Callable[[], bool], duration: float = 0.0,
                 on_progress=None, on_rate=None):
    """Run FFmpeg once over a file. Returns (True, False, or None when stopped) and what it said."""
    cmd = [str(ffmpeg), "-v", "error", "-nostats", "-progress", "pipe:1", *[str(a) for a in args]]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, creationflags=flags)
    except OSError as exc:
        return False, f"FFmpeg could not start: {exc}"
    kill_with_app(proc)
    seen = bytearray()

    def drain():
        # Always keep reading so a chatty decode can never fill the pipe and block.
        for line in iter(proc.stderr.readline, b""):
            if HARMLESS_TIMESTAMPS in line:
                continue
            if len(seen) < STDERR_KEEP_BYTES:
                seen.extend(line)

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    progress = threading.Thread(target=_read_progress, daemon=True,
                                args=(proc.stdout, duration or 0.0, on_progress, on_rate))
    progress.start()
    stopped = False
    try:
        while True:
            if should_stop():
                stopped = True
                break
            if proc.poll() is not None:
                break
            time.sleep(STOP_POLL_SECONDS)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        proc.wait()
        reader.join(timeout=5)
        progress.join(timeout=5)
        proc.stderr.close()
        proc.stdout.close()
    if stopped:
        return None, ""
    said = seen.decode("utf-8", "replace").replace("\r\n", "\n").strip()
    if proc.returncode != 0:
        said = "\n".join(filter(None, [said, f"FFmpeg stopped with exit code {proc.returncode}"]))
    return proc.returncode == 0 and not said, said


def _plays(output: Path, video_index: int, ffmpeg, should_stop: Callable[[], bool],
           duration: float = 0.0, on_progress=None, on_rate=None, decode_args=()):
    """Decode the whole file. Returns (True, False, or None when stopped) and what FFmpeg said."""
    return _ffmpeg_pass([*decode_args, "-i", output, "-map", f"0:{video_index}", "-map", "0:a?",
                         "-f", "null", "-"], ffmpeg, should_stop, duration, on_progress, on_rate)


def _video_hash(path: Path, video_index: int, hash_file: Path, ffmpeg, should_stop,
                duration: float, on_progress, on_rate, decode_audio: bool = False):
    """A fingerprint of the main video's packets, read without decoding them. With
    `decode_audio` the soundtracks are decoded on the way, which is the playback check for
    them. Returns (True, False, or None when stopped, what FFmpeg said, the fingerprint)."""
    args = ["-i", path, "-map", f"0:{video_index}", "-c:v", "copy"]
    if decode_audio:
        args += ["-map", "0:a?", "-c:a", "pcm_s32le"]
    # murmur3: a 128-bit fingerprint several times faster than MD5, and plenty to notice any
    # change; nothing here needs a cryptographic hash.
    args += ["-f", "streamhash", "-hash", "murmur3", "-y", hash_file]
    result, said = _ffmpeg_pass(args, ffmpeg, should_stop, duration, on_progress, on_rate)
    fingerprint = None
    if result:
        try:
            for line in Path(hash_file).read_text(encoding="ascii", errors="replace").splitlines():
                if line.startswith("0,v,"):
                    fingerprint = line.split("=", 1)[-1].strip()
        except OSError:
            pass
        finally:
            Path(hash_file).unlink(missing_ok=True)
    return result, said, fingerprint


def _half(on_progress, second: bool):
    if on_progress is None:
        return None
    return lambda fraction: on_progress(0.5 * fraction + (0.5 if second else 0.0))


def _copied_video_matches(source: MediaInfo, output: Path, out_info: MediaInfo, ffmpeg,
                          should_stop, on_progress, on_rate):
    """For a file whose picture was copied: the video packets are the same as the original's,
    and the kept soundtracks decode. Much faster than decoding a large picture. Returns
    (True when proven, False when the soundtracks failed, None when stopped or not proven) and
    what FFmpeg said."""
    sv, ov = _main_video(source), _main_video(out_info)
    duration = out_info.duration or source.duration
    folder = Path(output).parent
    fractions = [0.0, 0.0]

    def half(side: int):
        if on_progress is None:
            return None

        def report(fraction: float) -> None:
            fractions[side] = fraction
            on_progress(sum(fractions) / 2)
        return report

    # Both files are read at the same time.
    found: dict = {}
    passes = [
        threading.Thread(target=lambda: found.__setitem__("original", _video_hash(
            source.path, sv.index, folder / "original.hash", ffmpeg, should_stop, duration,
            half(0), None)), daemon=True),
        threading.Thread(target=lambda: found.__setitem__("new", _video_hash(
            Path(output), ov.index, folder / "new.hash", ffmpeg, should_stop, duration,
            half(1), on_rate, decode_audio=True)), daemon=True),
    ]
    for one in passes:
        one.start()
    for one in passes:
        one.join()
    o_result, _, original = found.get("original", (None, "", None))
    result, said, new = found.get("new", (None, "", None))
    if result is None or o_result is None:
        return None, ""
    if not result:
        return False, said
    if not o_result or original is None:
        return None, ""
    return (True, "") if new is not None and new == original else (None, "")


def verify_output(source: MediaInfo, output, decision: Decision, ffmpeg, ffprobe,
                  should_stop: Callable[[], bool] = lambda: False,
                  on_stage: Optional[Callable[[str], None]] = None,
                  on_progress: Optional[Callable[[float], None]] = None,
                  on_rate=None, decode_args=()) -> VerifyResult:
    """Run the checks. `on_stage` hears when the playback check starts, the long part, which
    then reports through `on_progress` (0 to 1) and `on_rate` (fps, speed).

    `decode_args` decode the picture on the graphics card. Only a pass is taken from it: a file
    it fails is checked again on the CPU, which has the final say."""
    checks = {name: False for name in CHECKS}
    try:
        out = probe(output, ffprobe)
    except ProbeError:
        return VerifyResult(False, checks, "New file could not be read")

    if source.dolby_vision and not out.dolby_vision:
        return VerifyResult(False, checks, LOST_DOLBY_VISION)

    checks["tracks"] = _tracks_ok(source, out, decision)
    checks["smaller"] = _smaller_ok(source, out, decision)

    # Container duration is unreliable (a source that starts at a non-zero time reports
    # a longer duration), so length is judged from per-stream packet timing. It runs
    # even when the file is too big, so a truncated file is never excused as "not worth it".
    if checks["tracks"]:
        if on_stage is not None:
            on_stage(TRACKS_STEP)
        try:
            lengths = _stream_lengths_ok(source, out, output, decision, ffprobe, should_stop,
                                         on_progress)
        except _SourceCutShort:
            return VerifyResult(False, checks, SOURCE_CUT_SHORT)
        if lengths is None:
            return VerifyResult(False, checks, "Stopped")
        checks["length"] = lengths

    for name in ("tracks", "length"):
        if not checks[name]:
            return VerifyResult(False, checks, REASONS[name])
    if not checks["smaller"]:
        return VerifyResult(False, checks, REASONS["smaller"], not_worth_it=True)

    video = _main_video(out)
    if on_stage is not None:
        on_stage(PLAYBACK_STEP)
    duration = out.duration or source.duration
    result = None
    if decision.action == "strip_only":
        # The picture was copied: proving its packets unchanged replaces decoding it. If that
        # can't be proven, the full playback check below still runs.
        result, said = _copied_video_matches(source, Path(output), out, ffmpeg, should_stop,
                                             on_progress, on_rate)
        if result is None and should_stop():
            return VerifyResult(False, checks, "Stopped")
    if result is None and decode_args:
        result, said = _plays(Path(output), video.index, ffmpeg, should_stop, duration,
                              on_progress, on_rate, decode_args)
        if result is False:
            result = None  # the CPU decides
    if result is None:
        result, said = _plays(Path(output), video.index, ffmpeg, should_stop, duration,
                              on_progress, on_rate)
    if result is None:
        return VerifyResult(False, checks, "Stopped")
    checks["plays"] = result
    if not result:
        return VerifyResult(False, checks, REASONS["plays"], log=said)
    return VerifyResult(True, checks, "")
