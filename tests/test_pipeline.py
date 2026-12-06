"""Unit and offline integration tests for Buen Día MDQ pipeline."""

from __future__ import annotations

import base64
import io
import json
import sys
import tempfile
import unittest
import wave
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

# Ensure repo root is importable
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.audio_engine import (
    build_gemini_tts_payload,
    chunk_turns_for_gemini,
    decode_interactions_audio,
    generate_intro_cortina,
    generate_outro_cortina,
    generate_stinger_cortina,
)
from src.config import FeedSource, TIMEZONE_NAME
from src.dollar import parse_dollar_response
from src.news import deduplicate_news, parse_feed_items
from src.publisher import (
    generate_index_html,
    generate_rss_feed,
    generate_summary_html,
    upsert_and_prune_episodes,
)
from src.script_generator import (
    build_fallback_script,
    sanitize_spoken_text,
    validate_and_normalize_script,
)
from src.weather import parse_weather_response


class TestWeatherAndDollar(unittest.TestCase):
    def test_parse_weather_response(self) -> None:
        sample = {
            "current": {
                "temperature_2m": 16.4,
                "apparent_temperature": 15.1,
                "relative_humidity_2m": 72,
                "wind_speed_10m": 22.5,
                "wind_direction_10m": 135,
                "weather_code": 2,
            },
            "daily": {
                "time": ["2026-12-04", "2026-12-05"],
                "weather_code": [2, 61],
                "temperature_2m_min": [12.0, 11.0],
                "temperature_2m_max": [23.5, 19.0],
                "precipitation_probability_max": [25, 70],
                "precipitation_sum": [0.0, 6.2],
                "wind_speed_10m_max": [28.0, 35.0],
                "wind_gusts_10m_max": [46.0, 52.0],
                "sunrise": ["2026-12-04T05:27", "2026-12-05T05:27"],
                "sunset": ["2026-12-04T20:06", "2026-12-05T20:07"],
                "uv_index_max": [8.1, 5.0],
            },
            "hourly": {
                "time": [
                    "2026-12-04T08:00",
                    "2026-12-04T13:00",
                    "2026-12-04T18:00",
                    "2026-12-04T21:00",
                ],
                "temperature_2m": [16.5, 22.8, 20.1, 16.0],
                "precipitation_probability": [10, 15, 25, 20],
                "weather_code": [1, 2, 2, 3],
                "wind_speed_10m": [18, 24, 28, 16],
            },
        }
        parsed = parse_weather_response(sample)
        self.assertTrue(parsed["available"])
        self.assertEqual(parsed["wind_dir"], "Sudeste")
        self.assertEqual(parsed["sunrise"], "05:27")
        self.assertEqual(len(parsed["hourly"]), 4)
        self.assertEqual(len(parsed["upcoming_days"]), 1)
        self.assertEqual(parsed["upcoming_days"][0]["day_name"], "Sábado")
        self.assertIn("rompevientos", parsed["commute_tip"])

    def test_parse_dollar_response(self) -> None:
        sample = [
            {"casa": "oficial", "nombre": "Oficial", "compra": 1000, "venta": 1050},
            {"casa": "blue", "nombre": "Blue", "compra": 1180, "venta": 1207.5},
            {"casa": "bolsa", "nombre": "Bolsa", "compra": 1150, "venta": 1155},
            {"casa": "contadoconliqui", "nombre": "CCL", "compra": 1170, "venta": 1185},
            {"casa": "tarjeta", "nombre": "Tarjeta", "compra": 1300, "venta": 1365},
        ]
        parsed = parse_dollar_response(sample)
        self.assertTrue(parsed["available"])
        self.assertEqual([q["casa"] for q in parsed["quotes"]], ["oficial", "blue", "bolsa", "contadoconliqui"])
        self.assertEqual(parsed["brecha_blue_pct"], 15.0)
        self.assertEqual(parsed["brecha_mep_pct"], 10.0)


class TestNewsFilteringAndDedup(unittest.TestCase):
    def test_30h_filter_and_dedup(self) -> None:
        now = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
        recent_pub = format_datetime(now - timedelta(hours=5))
        old_pub = format_datetime(now - timedelta(hours=40))

        xml_a = f"""<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel><title>0223</title>
          <item>
            <title>Obras en la Rambla de Mar del Plata avanzan esta semana - 0223</title>
            <link>https://0223.com.ar/nota/1</link>
            <pubDate>{recent_pub}</pubDate>
            <description>Comenzaron los trabajos de puesta en valor frente al Casino.</description>
          </item>
          <item>
            <title>Noticia vieja de hace dos días en Mar del Plata - 0223</title>
            <link>https://0223.com.ar/nota/old</link>
            <pubDate>{old_pub}</pubDate>
          </item>
        </channel></rss>"""

        xml_b = f"""<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel><title>La Capital</title>
          <item>
            <title>Avanzan esta semana las obras en la Rambla de Mar del Plata - La Capital</title>
            <link>https://lacapitalmdp.com/nota/1</link>
            <pubDate>{recent_pub}</pubDate>
            <description>Detalle de las obras costeras.</description>
          </item>
          <item>
            <title>El puerto marplatense registró récord de descargas en noviembre - La Capital</title>
            <link>https://lacapitalmdp.com/nota/2</link>
            <pubDate>{recent_pub}</pubDate>
          </item>
        </channel></rss>"""

        src_a = FeedSource("0223", "https://example.com/a", is_google_news=True)
        src_b = FeedSource("La Capital MdP", "https://example.com/b", is_google_news=True)

        items_a = parse_feed_items(xml_a, "locales_mdp", src_a, now)
        items_b = parse_feed_items(xml_b, "locales_mdp", src_b, now)

        self.assertEqual(len(items_a), 1)  # 40h old item dropped
        self.assertFalse(items_a[0].title.endswith(" - 0223"))

        deduped = deduplicate_news({"locales_mdp": items_a + items_b})
        # Duplicate Rambla story collapsed; Puerto story kept
        self.assertEqual(len(deduped["locales_mdp"]), 2)


class TestScriptAndGeminiTTS(unittest.TestCase):
    def test_sanitize_spoken_text(self) -> None:
        raw = "Sofía: **¡Buen día!** [risas] Hacen 21°C y 40% de lluvia con viento a 30 km/h https://ejemplo.com"
        clean = sanitize_spoken_text(raw)
        self.assertNotIn("Sofía:", clean)
        self.assertNotIn("[risas]", clean)
        self.assertNotIn("**", clean)
        self.assertNotIn("https://", clean)
        self.assertIn("21 grados", clean)
        self.assertIn("40 por ciento", clean)
        self.assertIn("kilómetros por hora", clean)

    def test_no_source_attribution_in_spoken_script(self) -> None:
        from src.news import format_news_for_prompt

        news = {
            "locales_mdp": [
                {
                    "category": "locales_mdp",
                    "source": "0223",
                    "title": "Avanzan las obras costeras en Mar del Plata",
                    "summary": "Los trabajos siguen durante la semana.",
                    "link": "https://0223.com.ar/nota/1",
                    "published_utc": "2026-12-04T08:00:00+00:00",
                    "age_hours": 2.0,
                }
            ]
        }
        briefing = format_news_for_prompt(news)
        self.assertNotIn("0223", briefing)

        dt = datetime(2026, 12, 4, 6, 45, tzinfo=ZoneInfo(TIMEZONE_NAME))
        fallback = build_fallback_script(dt, {"available": False}, {"available": False}, news)
        spoken_all = " ".join(
            t["text"] for b in fallback["blocks"] for t in b["turns"]
        )
        self.assertNotIn("0223", spoken_all)
        self.assertNotIn("Según publicó", spoken_all)

    def test_gemini_tts_payload_contract(self) -> None:
        turns = [
            {"speaker": "Sofia", "style": "Argentine Rioplatense warm morning host", "text": "¡Buen día Mar del Plata!"},
            {"speaker": "Martin", "style": "Argentine Rioplatense relaxed co-host", "text": "¡Buen día Sofi!"},
        ]
        payload = build_gemini_tts_payload(turns)
        self.assertEqual(payload["model"], "gemini-3.8-flash-tts")
        speech_cfg = payload["generation_config"]["speech_config"]
        # Critical requirement: NO `mode` key in speech_config
        self.assertNotIn("mode", speech_cfg)
        self.assertEqual(
            speech_cfg["speakers"],
            [
                {"speaker": "Sofia", "voice": "Kore"},
                {"speaker": "Martin", "voice": "Charon"},
            ],
        )
        content = payload["input"][0]["content"]
        self.assertEqual(len(content), 2)
        for idx, block in enumerate(content):
            ann = block["annotations"][0]
            self.assertEqual(ann["type"], "speech_metadata")
            self.assertEqual(ann["speaker"], turns[idx]["speaker"])
            self.assertEqual(ann["style"], turns[idx]["style"])

    def test_decode_interactions_audio_wav_and_pcm(self) -> None:
        # 1) Already valid WAV -> should decode cleanly without double header
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(24000)
            wf.writeframes(b"\x01\x00" * 2400)
        wav_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        resp_wav = {
            "status": "completed",
            "steps": [
                {
                    "type": "model_output",
                    "content": [{"type": "audio", "mime_type": "audio/wav", "data": wav_b64}],
                }
            ],
        }
        decoded = decode_interactions_audio(resp_wav)
        self.assertEqual(decoded[:4], b"RIFF")
        self.assertEqual(decoded[8:12], b"WAVE")

        # 2) Raw PCM -> should wrap into valid WAV
        pcm_b64 = base64.b64encode(b"\x00\x00" * 2400).decode("ascii")
        resp_pcm = {
            "status": "completed",
            "outputs": [{"type": "audio", "mime_type": "audio/L16;rate=24000", "data": pcm_b64}],
        }
        decoded_pcm = decode_interactions_audio(resp_pcm)
        with wave.open(io.BytesIO(decoded_pcm), "rb") as wf:
            self.assertEqual(wf.getframerate(), 24000)
            self.assertEqual(wf.getnframes(), 2400)

    def test_cortinas_generation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            intro = p / "intro.wav"
            stinger = p / "stinger.wav"
            outro = p / "outro.wav"
            generate_intro_cortina(intro)
            generate_stinger_cortina(stinger)
            generate_outro_cortina(outro)
            for wav_file in (intro, stinger, outro):
                with wave.open(str(wav_file), "rb") as wf:
                    self.assertEqual(wf.getnchannels(), 2)
                    self.assertEqual(wf.getframerate(), 44100)
                    self.assertGreater(wf.getnframes(), 44100)

    def test_speech_speed_boost_20_percent(self) -> None:
        from src.audio_engine import convert_to_standard_wav
        from src.config import EDGE_TTS_RATE, SPEECH_SPEED_FACTOR

        self.assertAlmostEqual(SPEECH_SPEED_FACTOR, 1.20, places=2)
        self.assertEqual(EDGE_TTS_RATE, "+25%")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            src_wav = p / "src.wav"
            fast_wav = p / "fast.wav"
            generate_intro_cortina(src_wav)  # 4.20s
            convert_to_standard_wav(src_wav, fast_wav, polish_speech=True, speed_factor=SPEECH_SPEED_FACTOR)
            with wave.open(str(src_wav), "rb") as wf1, wave.open(str(fast_wav), "rb") as wf2:
                dur_src = wf1.getnframes() / wf1.getframerate()
                dur_fast = wf2.getnframes() / wf2.getframerate()
                self.assertAlmostEqual(dur_src / dur_fast, 1.20, delta=0.05)


class TestPublisherAndRetention(unittest.TestCase):
    def test_retention_10_episodes_and_rss_html(self) -> None:
        tz = ZoneInfo(TIMEZONE_NAME)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ep_dir = root / "episodes"
            ep_json = ep_dir / "episodes.json"
            feed_path = root / "feed.xml"
            index_path = root / "index.html"
            summary_path = root / "resumen-hoy.html"

            ep_dir.mkdir(parents=True, exist_ok=True)
            episodes = []
            for day in range(1, 13):  # Insert 12 episodes -> must keep newest 10
                date_str = f"2026-11-{day:02d}"
                fname = f"buen-dia-mdq-{date_str}.mp3"
                (ep_dir / fname).write_bytes(b"ID3" + b"\x00" * 1024)
                dt = datetime(2026, 11, day, 6, 45, tzinfo=tz)
                ep = {
                    "date": date_str,
                    "date_label": f"día {day} de noviembre",
                    "guid": f"buen-dia-mdq-{date_str}",
                    "pub_date_iso": dt.isoformat(),
                    "pub_date_rfc2822": format_datetime(dt),
                    "title": f"Buen Día MDQ — {date_str}",
                    "summary": "Resumen de prueba",
                    "mp3_filename": fname,
                    "duration_seconds": 720,
                    "size_bytes": 1027,
                    "highlights": [{"category": "Mar del Plata", "headline": "Titular local"}],
                    "blocks": [{"id": 1, "title": "Apertura", "turns": [{"speaker": "Sofia", "text": "Hola MDQ"}]}],
                    "word_count": 2,
                    "weather": {"available": False},
                    "dollar": {"available": False},
                }
                episodes = upsert_and_prune_episodes(ep, ep_json, ep_dir, max_episodes=10)

            self.assertEqual(len(episodes), 10)
            self.assertEqual(episodes[0]["date"], "2026-11-12")
            self.assertEqual(episodes[-1]["date"], "2026-11-03")
            self.assertFalse((ep_dir / "buen-dia-mdq-2026-11-01.mp3").exists())
            self.assertFalse((ep_dir / "buen-dia-mdq-2026-11-02.mp3").exists())
            self.assertTrue((ep_dir / "buen-dia-mdq-2026-11-12.mp3").exists())

            now_local = datetime(2026, 11, 12, 6, 45, tzinfo=tz)
            generate_rss_feed(episodes, now_local, feed_path)
            generate_index_html(episodes, index_path)
            generate_summary_html(episodes[0], {}, summary_path)

            tree = ET.parse(feed_path)
            channel = tree.getroot().find("channel")
            assert channel is not None
            self.assertEqual(channel.findtext("title"), "Buenos Días Sebastián")
            items = channel.findall("item")
            self.assertEqual(len(items), 10)
            self.assertIn("https://SebastianPrario.github.io/buen-dia-mdq/episodes/", items[0].find("enclosure").attrib["url"])
            self.assertIn("Buenos Días Sebastián", index_path.read_text(encoding="utf-8"))
            self.assertIn("Hola MDQ", summary_path.read_text(encoding="utf-8"))

            fallback = build_fallback_script(now_local, {"available": False}, {"available": False}, {})
            self.assertEqual(len(fallback["blocks"]), 8)
            closing_text = " ".join(t["text"] for t in fallback["blocks"][-1]["turns"])
            self.assertIn("frase del día", closing_text)


if __name__ == "__main__":
    unittest.main()
