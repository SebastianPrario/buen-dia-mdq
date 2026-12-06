"""CLI entrypoint for generating and publishing the daily Buen Día MDQ podcast episode."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone
from email.utils import format_datetime
from zoneinfo import ZoneInfo

from .audio_engine import build_episode_audio
from .config import EPISODES_DIR, TIMEZONE_NAME
from .dollar import fetch_dollar
from .news import fetch_all_news
from .publisher import (
    generate_index_html,
    generate_rss_feed,
    generate_summary_html,
    load_episodes,
    upsert_and_prune_episodes,
)
from .script_generator import format_spanish_date, generate_script
from .weather import fetch_weather

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("buen-dia-mdq")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Genera y publica el episodio diario de Buen Día MDQ.")
    parser.add_argument(
        "--date",
        help="Fecha del episodio en formato YYYY-MM-DD (por defecto: hoy en Mar del Plata).",
    )
    parser.add_argument(
        "--force-edge-tts",
        action="store_true",
        help="Forzar uso de edge-tts en lugar de Gemini 3.8 Flash TTS.",
    )
    parser.add_argument(
        "--skip-audio",
        action="store_true",
        help="Generar solo datos, guion y resumen-hoy.html sin sintetizar MP3 ni actualizar feed.",
    )
    parser.add_argument(
        "--bootstrap-pages",
        action="store_true",
        help="Generar docs/feed.xml, docs/index.html y docs/resumen-hoy.html iniciales con el estado actual.",
    )
    parser.add_argument(
        "--skip-if-exists",
        action="store_true",
        help="Salir sin regenerar si el episodio de la fecha ya existe en docs/episodes/.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    tz_arg = ZoneInfo(TIMEZONE_NAME)
    now_local = datetime.now(tz_arg)

    if args.date:
        parsed_day = datetime.strptime(args.date, "%Y-%m-%d")
        now_local = parsed_day.replace(
            hour=now_local.hour,
            minute=now_local.minute,
            second=0,
            tzinfo=tz_arg,
        )

    if args.bootstrap_pages:
        episodes = load_episodes()
        generate_rss_feed(episodes, now_local)
        generate_index_html(episodes)
        generate_summary_html(episodes[0] if episodes else None)
        logger.info("Archivos iniciales de GitHub Pages generados en docs/.")
        return 0

    date_iso = now_local.strftime("%Y-%m-%d")
    date_label = format_spanish_date(now_local)

    if args.skip_if_exists:
        existing = load_episodes()
        mp3_path = EPISODES_DIR / f"buen-dia-mdq-{date_iso}.mp3"
        if any(ep.get("date") == date_iso for ep in existing) and mp3_path.exists():
            logger.info(
                "El episodio del %s ya fue publicado (%s); omitiendo corrida de respaldo.",
                date_iso,
                mp3_path.name,
            )
            return 0

    logger.info("=== Buen Día MDQ — Generando edición %s (%s) ===", date_iso, date_label)

    # 1. Fetch weather, dollar, and verified RSS news
    weather = fetch_weather()
    dollar = fetch_dollar()
    news = fetch_all_news(now_utc=datetime.now(timezone.utc))

    # 2. Generate Rioplatense 6-block dialogue script
    script = generate_script(now_local, weather, dollar, news)
    logger.info(
        "Guion listo (%s): %d bloques, %d palabras",
        script.get("model_used"),
        len(script.get("blocks", [])),
        script.get("word_count", 0),
    )

    episode_record = {
        "date": date_iso,
        "date_label": date_label,
        "guid": f"buen-dia-mdq-{date_iso}",
        "pub_date_iso": now_local.isoformat(),
        "pub_date_rfc2822": format_datetime(now_local),
        "title": script["episode_title"],
        "summary": script["episode_summary"],
        "highlights": script.get("highlights", []),
        "blocks": script.get("blocks", []),
        "word_count": script.get("word_count", 0),
        "script_model": script.get("model_used", "unknown"),
        "weather": weather,
        "dollar": dollar,
    }

    if args.skip_audio:
        logger.info("--skip-audio activo: generando solo docs/resumen-hoy.html.")
        episode_record["tts_engine"] = "skipped"
        generate_summary_html(episode_record, news_by_category=news)
        return 0

    # 3. Synthesize & master audio MP3 (-16 LUFS, 128k)
    mp3_filename = f"buen-dia-mdq-{date_iso}.mp3"
    mp3_path = EPISODES_DIR / mp3_filename
    audio_info = build_episode_audio(
        script=script,
        out_mp3=mp3_path,
        episode_date=date_iso,
        force_edge_tts=args.force_edge_tts,
    )

    episode_record.update(
        {
            "mp3_filename": mp3_filename,
            "duration_seconds": audio_info["duration_seconds"],
            "size_bytes": audio_info["size_bytes"],
            "tts_engine": audio_info["tts_engine"],
        }
    )

    # 4. Persist metadata (retention = 10 episodes) and publish RSS + HTML pages
    episodes = upsert_and_prune_episodes(episode_record)
    generate_rss_feed(episodes, now_local)
    generate_index_html(episodes)
    generate_summary_html(episode_record, news_by_category=news)

    logger.info("=== Publicación completada con éxito (%d episodios activos) ===", len(episodes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
