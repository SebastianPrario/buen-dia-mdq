"""Audio synthesis engine: Gemini 3.8 Flash TTS Interactions API + edge-tts fallback + cortinas + ffmpeg loudnorm."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import math
import os
import re
import struct
import subprocess
import tempfile
import time
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

from .config import (
    AUDIO_SAMPLE_RATE,
    COVER_PATH,
    EDGE_TTS_RATE,
    EDGE_TTS_VOICES,
    GEMINI_INTERACTIONS_ENDPOINT,
    GEMINI_SPEAKER_VOICES,
    GEMINI_TTS_MODEL,
    MP3_BITRATE,
    PODCAST_AUTHOR,
    PODCAST_TITLE,
    SPEECH_SPEED_FACTOR,
    TARGET_LRA,
    TARGET_LUFS,
    TARGET_TP,
)

logger = logging.getLogger(__name__)

MAX_CHARS_PER_GEMINI_CHUNK = 3400
MAX_TURNS_PER_GEMINI_CHUNK = 18


def build_gemini_tts_payload(turns: List[Dict[str, str]]) -> Dict[str, Any]:
    """Build Interactions API multi-speaker TTS payload (no `mode` field in speech_config)."""
    content_blocks = [
        {
            "type": "text",
            "text": turn["text"],
            "annotations": [
                {
                    "type": "speech_metadata",
                    "speaker": turn["speaker"],
                    "style": turn["style"],
                }
            ],
        }
        for turn in turns
    ]

    return {
        "model": GEMINI_TTS_MODEL,
        "input": [
            {
                "type": "user_input",
                "content": content_blocks,
            }
        ],
        "response_format": {
            "type": "audio",
            "mime_type": "audio/wav",
        },
        "generation_config": {
            "speech_config": {
                "speakers": [
                    {"speaker": speaker, "voice": voice}
                    for speaker, voice in GEMINI_SPEAKER_VOICES.items()
                ]
            }
        },
    }


def _find_audio_block(obj: Any) -> Optional[Dict[str, Any]]:
    """Recursively locate inline audio block in Interactions API JSON response."""
    if isinstance(obj, dict):
        if obj.get("type") == "audio" and isinstance(obj.get("data"), str) and len(obj["data"]) > 100:
            return obj
        # Prioritize steps -> model_output and outputs
        for key in ("steps", "outputs", "content"):
            if key in obj:
                found = _find_audio_block(obj[key])
                if found:
                    return found
        for key, val in obj.items():
            if key in ("steps", "outputs", "content"):
                continue
            found = _find_audio_block(val)
            if found:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _find_audio_block(item)
            if found:
                return found
    return None


def decode_interactions_audio(response_json: Dict[str, Any]) -> bytes:
    """Validate Interactions API response and return valid WAV bytes."""
    if response_json.get("error"):
        raise RuntimeError(f"Error de Gemini Interactions API: {response_json['error']}")

    status = response_json.get("status")
    if status and status not in ("completed", "COMPLETED", "succeeded"):
        raise RuntimeError(f"Interacción TTS no completada (status={status})")

    audio_block = _find_audio_block(response_json)
    if not audio_block:
        raise RuntimeError("No se encontró bloque de audio en la respuesta de Gemini TTS")

    raw_bytes = base64.b64decode(audio_block["data"])
    if len(raw_bytes) < 64:
        raise RuntimeError("Audio decodificado demasiado corto")

    # If already RIFF/WAVE, validate and return directly (never wrap a second WAV header!)
    if raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WAVE":
        with wave.open(io.BytesIO(raw_bytes), "rb") as wf:
            if wf.getnframes() == 0 or wf.getframerate() == 0:
                raise RuntimeError("Archivo WAV devuelto sin frames válidos")
        return raw_bytes

    # Otherwise wrap raw PCM L16 (24kHz mono 16-bit) into WAV container
    mime = str(audio_block.get("mime_type", "")).lower()
    rate_match = re.search(r"rate=(\d+)", mime)
    sample_rate = int(rate_match.group(1)) if rate_match else 24000
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(raw_bytes)
    return buf.getvalue()


def chunk_turns_for_gemini(turns: List[Dict[str, str]]) -> List[List[Dict[str, str]]]:
    """Split turns into safe chunks so each Interactions request stays well below token limits."""
    chunks: List[List[Dict[str, str]]] = []
    current: List[Dict[str, str]] = []
    current_chars = 0

    for turn in turns:
        tlen = len(turn.get("text", ""))
        if current and (
            current_chars + tlen > MAX_CHARS_PER_GEMINI_CHUNK
            or len(current) >= MAX_TURNS_PER_GEMINI_CHUNK
        ):
            chunks.append(current)
            current = []
            current_chars = 0
        current.append(turn)
        current_chars += tlen

    if current:
        chunks.append(current)
    return chunks


def synthesize_chunk_gemini_tts(
    turns: List[Dict[str, str]],
    api_key: str,
    out_wav: Path,
    max_retries: int = 1,
) -> None:
    """Call Gemini 3.8 Flash TTS via Interactions API with bounded timeout & fast fallback on quota."""
    payload = build_gemini_tts_payload(turns)
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
    }

    last_err: Optional[Exception] = None
    for attempt in range(max_retries + 1):
        try:
            resp = requests.post(
                GEMINI_INTERACTIONS_ENDPOINT,
                headers=headers,
                json=payload,
                timeout=90,
            )
            if resp.status_code == 429:
                # Daily/RPM quota hit: fail fast so build_episode_audio switches to edge-tts immediately
                raise RuntimeError(f"HTTP 429 (quota): {resp.text[:300]}")
            if resp.status_code in (500, 502, 503, 504):
                retry_after = resp.headers.get("Retry-After")
                raw_wait = int(retry_after) if (retry_after and retry_after.isdigit()) else (6 * (attempt + 1))
                wait_sec = min(15, max(2, raw_wait))
                last_err = RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")
                if attempt < max_retries:
                    logger.warning(
                        "Gemini TTS devolvió HTTP %d; reintentando en %ds...",
                        resp.status_code,
                        wait_sec,
                    )
                    time.sleep(wait_sec)
                    continue
                raise last_err
            resp.raise_for_status()
            wav_bytes = decode_interactions_audio(resp.json())
            out_wav.write_bytes(wav_bytes)
            return
        except Exception as exc:
            last_err = exc
            err_s = str(exc)
            if attempt < max_retries and not any(code in err_s for code in ("400", "401", "403", "429")):
                time.sleep(5)
                continue
            break

    raise RuntimeError(f"Gemini TTS falló: {last_err}")


async def _edge_tts_turn(text: str, voice: str, out_mp3: Path, timeout_sec: float = 45.0) -> None:
    import edge_tts

    last_err: Optional[Exception] = None
    for attempt in range(2):
        try:
            communicate = edge_tts.Communicate(text=text, voice=voice, rate=EDGE_TTS_RATE)
            await asyncio.wait_for(communicate.save(str(out_mp3)), timeout=timeout_sec)
            return
        except Exception as exc:
            last_err = exc
            if attempt == 0:
                logger.warning("edge-tts demoró o falló (%s); reintentando turno...", exc)
                await asyncio.sleep(2)
    raise RuntimeError(f"edge-tts falló tras reintento: {last_err}")


def synthesize_block_edge_tts(turns: List[Dict[str, str]], work_dir: Path, block_id: int) -> Path:
    """Synthesize a dialogue block using edge-tts Argentine voices (Elena & Tomas)."""
    turn_wavs: List[Path] = []
    pause_wav = work_dir / f"pause_{block_id}.wav"
    generate_silence_wav(pause_wav, duration_sec=0.21)

    for idx, turn in enumerate(turns):
        speaker = turn["speaker"]
        voice = EDGE_TTS_VOICES.get(speaker, EDGE_TTS_VOICES["Sofia"])
        raw_mp3 = work_dir / f"edge_b{block_id}_t{idx:02d}.mp3"
        turn_wav = work_dir / f"edge_b{block_id}_t{idx:02d}.wav"

        asyncio.run(_edge_tts_turn(turn["text"], voice, raw_mp3))
        convert_to_standard_wav(raw_mp3, turn_wav)
        turn_wavs.append(turn_wav)
        if idx < len(turns) - 1:
            turn_wavs.append(pause_wav)

    out_wav = work_dir / f"block_{block_id:02d}_edge.wav"
    concat_wavs(turn_wavs, out_wav)
    return out_wav


# ---------------------------------------------------------------------------
# Synthesized Broadcast Cortinas (Warm Electric-Piano / Coastal Morning Chimes)
# ---------------------------------------------------------------------------


def _write_stereo_wav(path: Path, left: List[float], right: List[float], sample_rate: int = AUDIO_SAMPLE_RATE) -> None:
    """Write float samples in [-1.0, 1.0] to 16-bit stereo WAV."""
    n = min(len(left), len(right))
    frames = bytearray(n * 4)
    for i in range(n):
        l_val = max(-1.0, min(1.0, left[i]))
        r_val = max(-1.0, min(1.0, right[i]))
        struct.pack_into("<hh", frames, i * 4, int(l_val * 32767), int(r_val * 32767))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))


def generate_silence_wav(path: Path, duration_sec: float, sample_rate: int = AUDIO_SAMPLE_RATE) -> None:
    n = max(1, int(duration_sec * sample_rate))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00" * (n * 4))


def _mix_epiano_note(
    left: List[float],
    right: List[float],
    freq: float,
    start_sec: float,
    dur_sec: float,
    amp: float,
    pan: float = 0.0,
    sample_rate: int = AUDIO_SAMPLE_RATE,
) -> None:
    """Add a warm Rhodes-like electric piano note with gentle stereo panning."""
    start_idx = int(start_sec * sample_rate)
    num_samples = int(dur_sec * sample_rate)
    total = len(left)
    pan_l = math.cos((pan + 1.0) * math.pi / 4.0)
    pan_r = math.sin((pan + 1.0) * math.pi / 4.0)
    two_pi = 2.0 * math.pi

    for k in range(num_samples):
        idx = start_idx + k
        if idx < 0 or idx >= total:
            continue
        t = k / sample_rate
        # Fast warm attack + smooth exponential decay
        attack = min(1.0, t / 0.018)
        decay = math.exp(-t * (2.6 / max(0.35, dur_sec)))
        release = min(1.0, (dur_sec - t) / 0.08) if t > dur_sec - 0.08 else 1.0
        env = attack * decay * max(0.0, release)

        # Warm electric piano harmonic blend + soft bell tine
        tine = math.exp(-t * 14.0) * 0.22 * math.sin(two_pi * (freq * 3.0) * t)
        sig = (
            0.70 * math.sin(two_pi * freq * t)
            + 0.20 * math.sin(two_pi * (freq * 2.0) * t)
            + 0.06 * math.sin(two_pi * (freq * 4.0) * t)
            + tine
        )
        sample = amp * env * sig
        left[idx] += sample * pan_l
        right[idx] += sample * pan_r


def generate_intro_cortina(path: Path, sample_rate: int = AUDIO_SAMPLE_RATE) -> None:
    """Synthesize a bright, warm 4.2s coastal morning podcast intro jingle."""
    duration = 4.2
    n = int(duration * sample_rate)
    left = [0.0] * n
    right = [0.0] * n

    # Warm sunrise pad (C3 + G3 + D4)
    for freq, pan in [(130.81, -0.2), (196.00, 0.2), (293.66, 0.0)]:
        _mix_epiano_note(left, right, freq, 0.05, 3.9, amp=0.055, pan=pan, sample_rate=sample_rate)

    # Ascending Cadd9 -> Fmaj7 -> G6 morning motif
    motif = [
        (261.63, 0.10, 1.3, 0.11, -0.35),  # C4
        (329.63, 0.35, 1.3, 0.11, -0.15),  # E4
        (392.00, 0.60, 1.3, 0.12, 0.15),   # G4
        (587.33, 0.85, 1.5, 0.11, 0.35),   # D5
        (523.25, 1.35, 1.5, 0.12, -0.20),  # C5
        (440.00, 1.65, 1.4, 0.10, 0.20),   # A4
        (392.00, 2.05, 1.9, 0.13, -0.10),  # G4
        (523.25, 2.35, 1.7, 0.11, 0.25),   # C5
        (659.25, 2.65, 1.45, 0.09, 0.0),   # E5
    ]
    for freq, st, dur, amp, pan in motif:
        _mix_epiano_note(left, right, freq, st, dur, amp, pan, sample_rate=sample_rate)

    # Smooth fade-out tail
    fade_len = int(0.85 * sample_rate)
    for i in range(fade_len):
        factor = (fade_len - i) / fade_len
        idx = n - fade_len + i
        left[idx] *= factor
        right[idx] *= factor

    _write_stereo_wav(path, left, right, sample_rate=sample_rate)


def generate_stinger_cortina(path: Path, sample_rate: int = AUDIO_SAMPLE_RATE) -> None:
    """Synthesize a crisp 1.55s musical separator between podcast blocks."""
    duration = 1.55
    n = int(duration * sample_rate)
    left = [0.0] * n
    right = [0.0] * n

    notes = [
        (392.00, 0.08, 0.85, 0.11, -0.30),  # G4
        (493.88, 0.28, 0.90, 0.11, 0.00),   # B4
        (587.33, 0.48, 0.98, 0.12, 0.30),   # D5
        (293.66, 0.48, 0.98, 0.06, 0.00),   # D4 subtle warmth
    ]
    for freq, st, dur, amp, pan in notes:
        _mix_epiano_note(left, right, freq, st, dur, amp, pan, sample_rate=sample_rate)

    fade_len = int(0.35 * sample_rate)
    for i in range(fade_len):
        factor = (fade_len - i) / fade_len
        idx = n - fade_len + i
        left[idx] *= factor
        right[idx] *= factor

    _write_stereo_wav(path, left, right, sample_rate=sample_rate)


def generate_outro_cortina(path: Path, sample_rate: int = AUDIO_SAMPLE_RATE) -> None:
    """Synthesize a warm 4.6s closing jingle."""
    duration = 4.6
    n = int(duration * sample_rate)
    left = [0.0] * n
    right = [0.0] * n

    notes = [
        (261.63, 0.10, 4.2, 0.06, -0.20),  # C4 bass warmth
        (196.00, 0.10, 4.2, 0.05, 0.20),   # G3
        (659.25, 0.15, 1.4, 0.10, 0.30),   # E5
        (587.33, 0.50, 1.4, 0.10, 0.10),   # D5
        (523.25, 0.85, 1.7, 0.12, -0.15),  # C5
        (392.00, 1.35, 1.8, 0.11, -0.25),  # G4
        (329.63, 1.80, 2.3, 0.10, 0.15),   # E4
        (523.25, 2.20, 2.2, 0.11, 0.00),   # C5 resolve
    ]
    for freq, st, dur, amp, pan in notes:
        _mix_epiano_note(left, right, freq, st, dur, amp, pan, sample_rate=sample_rate)

    fade_len = int(1.2 * sample_rate)
    for i in range(fade_len):
        factor = (fade_len - i) / fade_len
        idx = n - fade_len + i
        left[idx] *= factor
        right[idx] *= factor

    _write_stereo_wav(path, left, right, sample_rate=sample_rate)


# ---------------------------------------------------------------------------
# FFmpeg helpers & two-pass -16 LUFS mastering
# ---------------------------------------------------------------------------


def _run_cmd(cmd: List[str]) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"Comando falló ({result.returncode}): {' '.join(cmd)}\n{result.stderr[-1200:]}")
    return result


def _build_atempo_filters(speed_factor: float) -> List[str]:
    """Build chained ffmpeg atempo filters (each step strictly within [0.5, 2.0])."""
    if abs(speed_factor - 1.0) <= 1e-3:
        return []
    filters: List[str] = []
    remaining = float(speed_factor)
    while remaining > 2.0:
        filters.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        filters.append("atempo=0.5")
        remaining /= 0.5
    filters.append(f"atempo={remaining:.4f}")
    return filters


def convert_to_standard_wav(
    src: Path,
    dst: Path,
    polish_speech: bool = False,
    speed_factor: float = 1.0,
) -> None:
    """Convert any audio file to 44.1kHz stereo 16-bit PCM WAV, with optional polish & tempo change."""
    cmd = ["ffmpeg", "-y", "-i", str(src)]
    af_parts: List[str] = []
    if polish_speech:
        af_parts.extend(["highpass=f=75", "lowpass=f=15000"])
    af_parts.extend(_build_atempo_filters(speed_factor))
    if af_parts:
        cmd.extend(["-af", ",".join(af_parts)])
    cmd.extend(["-ar", str(AUDIO_SAMPLE_RATE), "-ac", "2", "-c:a", "pcm_s16le", str(dst)])
    _run_cmd(cmd)


def concat_wavs(wav_paths: List[Path], out_wav: Path) -> None:
    """Concatenate uniform stereo 44.1kHz WAV files seamlessly using ffmpeg concat demuxer."""
    list_file = out_wav.with_suffix(".concat.txt")
    lines = [f"file '{p.resolve().as_posix()}'" for p in wav_paths]
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            "-ar",
            str(AUDIO_SAMPLE_RATE),
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            str(out_wav),
        ]
    )


def master_to_mp3_loudnorm(
    raw_wav: Path,
    out_mp3: Path,
    episode_title: str,
    episode_date: str,
    cover_path: Optional[Path] = COVER_PATH,
) -> None:
    """Master WAV to -16 LUFS broadcast loudness and encode MP3 128k with ID3 + cover art."""
    # Pass 1: measure loudness stats
    measure_filter = f"loudnorm=I={TARGET_LUFS}:TP={TARGET_TP}:LRA={TARGET_LRA}:print_format=json"
    pass1 = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(raw_wav),
            "-af",
            measure_filter,
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )

    loudnorm_filter = f"loudnorm=I={TARGET_LUFS}:TP={TARGET_TP}:LRA={TARGET_LRA}"
    if pass1.returncode == 0:
        json_match = re.search(r"\{\s*\"input_i\"[\s\S]*?\}", pass1.stderr)
        if json_match:
            try:
                stats = json.loads(json_match.group(0))
                if stats.get("input_i") not in (None, "-inf", "inf"):
                    loudnorm_filter = (
                        f"loudnorm=I={TARGET_LUFS}:TP={TARGET_TP}:LRA={TARGET_LRA}:"
                        f"measured_I={stats['input_i']}:measured_TP={stats['input_tp']}:"
                        f"measured_LRA={stats['input_lra']}:measured_thresh={stats['input_thresh']}:"
                        f"offset={stats['target_offset']}:linear=true"
                    )
                    logger.info(
                        "Loudnorm pass 1: input_i=%s LUFS, input_tp=%s dBTP",
                        stats.get("input_i"),
                        stats.get("input_tp"),
                    )
            except Exception as exc:
                logger.warning("No se pudo parsear JSON de loudnorm pass 1 (%s); usando 1-pass.", exc)

    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-i", str(raw_wav)]
    has_cover = cover_path is not None and cover_path.exists()
    if has_cover:
        cmd.extend(["-i", str(cover_path)])

    cmd.extend(["-af", loudnorm_filter])
    if has_cover:
        cmd.extend(
            [
                "-map",
                "0:a",
                "-map",
                "1:v",
                "-c:v",
                "mjpeg",
                "-disposition:v:0",
                "attached_pic",
                "-metadata:s:v",
                "title=Album cover",
                "-metadata:s:v",
                "comment=Cover (front)",
            ]
        )

    cmd.extend(
        [
            "-c:a",
            "libmp3lame",
            "-b:a",
            MP3_BITRATE,
            "-ar",
            str(AUDIO_SAMPLE_RATE),
            "-ac",
            "2",
            "-id3v2_version",
            "3",
            "-metadata",
            f"title={episode_title}",
            "-metadata",
            f"artist={PODCAST_AUTHOR}",
            "-metadata",
            f"album={PODCAST_TITLE}",
            "-metadata",
            f"date={episode_date[:4]}",
            "-metadata",
            "genre=Podcast",
            str(out_mp3),
        ]
    )
    _run_cmd(cmd)


def probe_duration_seconds(audio_path: Path) -> int:
    """Return exact audio duration in rounded integer seconds using ffprobe."""
    res = _run_cmd(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ]
    )
    return max(1, int(round(float(res.stdout.strip()))))


def build_episode_audio(
    script: Dict[str, Any],
    out_mp3: Path,
    episode_date: str,
    api_key: Optional[str] = None,
    force_edge_tts: bool = False,
) -> Dict[str, Any]:
    """Synthesize all 6 blocks (Gemini 3.8 Flash TTS with edge-tts fallback), add cortinas, master to -16 LUFS MP3."""
    api_key = (api_key or os.environ.get("GEMINI_API_KEY") or "").strip()
    use_gemini = bool(api_key) and not force_edge_tts

    engines_used: List[str] = []

    with tempfile.TemporaryDirectory(prefix="buen_dia_mdq_") as tmp:
        work_dir = Path(tmp)
        intro_wav = work_dir / "cortina_intro.wav"
        stinger_wav = work_dir / "cortina_stinger.wav"
        outro_wav = work_dir / "cortina_outro.wav"
        short_gap_wav = work_dir / "gap_short.wav"

        logger.info("Sintetizando cortinas musicales...")
        generate_intro_cortina(intro_wav)
        generate_stinger_cortina(stinger_wav)
        generate_outro_cortina(outro_wav)
        generate_silence_wav(short_gap_wav, duration_sec=0.35)

        timeline: List[Path] = [intro_wav, short_gap_wav]
        blocks = script.get("blocks", [])

        gemini_quota_exhausted = False
        for idx, block in enumerate(blocks):
            block_id = block.get("id", idx + 1)
            turns = block.get("turns", [])
            if not turns:
                continue

            block_wav: Optional[Path] = None

            if use_gemini and not gemini_quota_exhausted:
                try:
                    chunks = chunk_turns_for_gemini(turns)
                    chunk_wavs: List[Path] = []
                    for c_idx, chunk in enumerate(chunks):
                        raw_chunk = work_dir / f"gemini_b{block_id:02d}_c{c_idx:02d}_raw.wav"
                        std_chunk = work_dir / f"gemini_b{block_id:02d}_c{c_idx:02d}.wav"
                        logger.info(
                            "Sintetizando bloque %d/%d (parte %d/%d, %d turnos) con %s...",
                            idx + 1,
                            len(blocks),
                            c_idx + 1,
                            len(chunks),
                            len(chunk),
                            GEMINI_TTS_MODEL,
                        )
                        synthesize_chunk_gemini_tts(chunk, api_key, raw_chunk)
                        convert_to_standard_wav(
                            raw_chunk,
                            std_chunk,
                            polish_speech=True,
                            speed_factor=SPEECH_SPEED_FACTOR,
                        )
                        chunk_wavs.append(std_chunk)
                    if len(chunk_wavs) == 1:
                        block_wav = chunk_wavs[0]
                    else:
                        block_wav = work_dir / f"gemini_b{block_id:02d}.wav"
                        concat_wavs(chunk_wavs, block_wav)
                    engines_used.append(GEMINI_TTS_MODEL)
                except Exception as exc:
                    logger.warning(
                        "Gemini TTS falló en bloque %d (%s); pasando a respaldo edge-tts.",
                        block_id,
                        exc,
                    )
                    if "429" in str(exc) or "quota" in str(exc).lower():
                        gemini_quota_exhausted = True

            if block_wav is None:
                logger.info(
                    "Sintetizando bloque %d/%d (%d turnos) con edge-tts (Elena/Tomas)...",
                    idx + 1,
                    len(blocks),
                    len(turns),
                )
                edge_raw = synthesize_block_edge_tts(turns, work_dir, block_id)
                block_wav = work_dir / f"edge_b{block_id:02d}_polished.wav"
                convert_to_standard_wav(edge_raw, block_wav, polish_speech=True)
                engines_used.append("edge-tts")

            timeline.append(block_wav)
            if idx < len(blocks) - 1:
                timeline.extend([short_gap_wav, stinger_wav, short_gap_wav])

        timeline.extend([short_gap_wav, outro_wav])

        full_raw_wav = work_dir / "episode_raw.wav"
        concat_wavs(timeline, full_raw_wav)

        logger.info("Masterizando audio con ffmpeg loudnorm a -16 LUFS (MP3 128k)...")
        master_to_mp3_loudnorm(
            raw_wav=full_raw_wav,
            out_mp3=out_mp3,
            episode_title=script.get("episode_title", PODCAST_TITLE),
            episode_date=episode_date,
            cover_path=COVER_PATH,
        )

    duration_sec = probe_duration_seconds(out_mp3)
    size_bytes = out_mp3.stat().st_size

    unique_engines = list(dict.fromkeys(engines_used))
    tts_engine_label = " + ".join(unique_engines) if unique_engines else "unknown"

    logger.info(
        "Audio listo: %s (%d:%02d, %.2f MB, motor: %s)",
        out_mp3.name,
        duration_sec // 60,
        duration_sec % 60,
        size_bytes / (1024 * 1024),
        tts_engine_label,
    )
    return {
        "mp3_path": str(out_mp3),
        "duration_seconds": duration_sec,
        "size_bytes": size_bytes,
        "tts_engine": tts_engine_label,
    }
