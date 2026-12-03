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


def _stream_lengths_ok(source: MediaInfo, output: MediaInfo, out_path, decision,
                       ffprobe, should_stop):
    """True/False, or None when stopped. Raises `_SourceCutShort` for a cut-short original.

    Each kept stream must start and end where its source stream does (both measured
    from the earliest packet of the kept streams, so a source that starts at a
    non-zero time is fine) and must not have a bigger hole between packets.
    """
    pairs = _kept_pairs(source, output, decision)
    if pairs is None:
        return False
    try:
        src = scan_streams(source.path, ffprobe, should_stop, strict=False)
        out = scan_streams(out_path, ffprobe, should_stop, strict=True)
    except ScanStopped:
        return None
    except ProbeError:
        return False
    if any(s not in src or o not in out for s, o in pairs):
        return False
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


def _plays(output: Path, video_index: int, ffmpeg, should_stop: Callable[[], bool],
           duration: float = 0.0, on_progress=None, on_rate=None):
    """Decode the whole file. Returns (True, False, or None when stopped) and what FFmpeg said."""
    cmd = [str(ffmpeg), "-v", "error", "-nostats", "-progress", "pipe:1", "-i", str(output),
           "-map", f"0:{video_index}", "-map", "0:a?", "-f", "null", "-"]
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


def verify_output(source: MediaInfo, output, decision: Decision, ffmpeg, ffprobe,
                  should_stop: Callable[[], bool] = lambda: False,
                  on_stage: Optional[Callable[[str], None]] = None,
                  on_progress: Optional[Callable[[float], None]] = None,
                  on_rate=None) -> VerifyResult:
    """Run the checks. `on_stage` hears when the playback check starts, the long part, which
    then reports through `on_progress` (0 to 1) and `on_rate` (fps, speed)."""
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
        try:
            lengths = _stream_lengths_ok(source, out, output, decision, ffprobe, should_stop)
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
    result, said = _plays(Path(output), video.index, ffmpeg, should_stop,
                          out.duration or source.duration, on_progress, on_rate)
    if result is None:
        return VerifyResult(False, checks, "Stopped")
    checks["plays"] = result
    if not result:
        return VerifyResult(False, checks, REASONS["plays"], log=said)
    return VerifyResult(True, checks, "")
