"""Publisher for Apple Podcasts RSS 2.0 + iTunes feed.xml, index.html, and resumen-hoy.html."""

from __future__ import annotations

import html
import json
import logging
from datetime import datetime
from email.utils import format_datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from xml.sax.saxutils import escape as xml_escape

from .config import (
    CATEGORY_LABELS,
    DOCS_DIR,
    EPISODES_DIR,
    EPISODES_JSON,
    FEED_PATH,
    INDEX_HTML_PATH,
    MAX_EPISODES,
    PODCAST_AUTHOR,
    PODCAST_CATEGORY,
    PODCAST_DESCRIPTION,
    PODCAST_LANGUAGE,
    PODCAST_OWNER_EMAIL,
    PODCAST_OWNER_NAME,
    PODCAST_SUBCATEGORY,
    PODCAST_SUBTITLE,
    PODCAST_TITLE,
    SITE_BASE_URL,
    SUMMARY_HTML_PATH,
)

logger = logging.getLogger(__name__)


def format_duration_mmss(seconds: int) -> str:
    seconds = max(0, int(seconds))
    mins, secs = divmod(seconds, 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


def format_mb(size_bytes: int) -> str:
    return f"{size_bytes / (1024 * 1024):.1f} MB"


def load_episodes(episodes_json: Path = EPISODES_JSON) -> List[Dict[str, Any]]:
    if not episodes_json.exists():
        return []
    try:
        data = json.loads(episodes_json.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
    except Exception as exc:
        logger.warning("No se pudo leer %s (%s); iniciando historial vacío.", episodes_json, exc)
    return []


def upsert_and_prune_episodes(
    new_episode: Optional[Dict[str, Any]],
    episodes_json: Path = EPISODES_JSON,
    episodes_dir: Path = EPISODES_DIR,
    max_episodes: int = MAX_EPISODES,
) -> List[Dict[str, Any]]:
    """Insert or update an episode by date, enforce retention (MAX_EPISODES), and prune old MP3 files."""
    episodes_dir.mkdir(parents=True, exist_ok=True)
    episodes = load_episodes(episodes_json)

    if new_episode is not None:
        ep_date = new_episode["date"]
        episodes = [ep for ep in episodes if ep.get("date") != ep_date]
        episodes.append(new_episode)

    # Sort newest first
    episodes.sort(key=lambda ep: (ep.get("date", ""), ep.get("pub_date_iso", "")), reverse=True)

    kept = episodes[:max_episodes]
    pruned = episodes[max_episodes:]

    kept_files = {ep.get("mp3_filename") for ep in kept if ep.get("mp3_filename")}
    for old_ep in pruned:
        fname = old_ep.get("mp3_filename")
        if fname and fname not in kept_files:
            old_path = episodes_dir / fname
            if old_path.exists():
                logger.info("Eliminando episodio antiguo por retención (%d): %s", max_episodes, fname)
                old_path.unlink()

    # Also clean any orphaned mp3 files not tracked in kept
    for mp3_file in episodes_dir.glob("*.mp3"):
        if mp3_file.name not in kept_files:
            logger.info("Eliminando archivo MP3 huérfano: %s", mp3_file.name)
            mp3_file.unlink()

    episodes_json.write_text(
        json.dumps(kept, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return kept


def _cdata(text: str) -> str:
    safe = text.replace("]]>", "]]]]><![CDATA[>")
    return f"<![CDATA[{safe}]]>"


def _episode_show_notes_html(ep: Dict[str, Any]) -> str:
    parts = [f"<p>{html.escape(ep.get('summary', ''))}</p>"]

    weather = ep.get("weather") or {}
    if weather.get("available"):
        parts.append(
            f"<p><strong>Clima Mar del Plata:</strong> {html.escape(str(weather.get('today_condition', '')))} · "
            f"Mín {weather.get('temp_min')}°C / Máx {weather.get('temp_max')}°C · "
            f"Lluvia {weather.get('rain_prob_max')}%.</p>"
        )

    dollar = ep.get("dollar") or {}
    if dollar.get("available") and dollar.get("quotes"):
        q_str = " · ".join(
            f"{html.escape(q['nombre'])}: {html.escape(q['venta_fmt'])}"
            for q in dollar["quotes"]
        )
        parts.append(f"<p><strong>Dólar hoy (venta):</strong> {q_str}.</p>")

    highlights = ep.get("highlights") or []
    if highlights:
        li_items = "".join(
            f"<li><strong>{html.escape(h.get('category', 'Actualidad'))}:</strong> "
            f"{html.escape(h.get('headline', ''))}</li>"
            for h in highlights
        )
        parts.append(f"<p><strong>Temas de hoy:</strong></p><ul>{li_items}</ul>")

    summary_url = f"{SITE_BASE_URL}/resumen-hoy.html"
    parts.append(
        f'<p>Leé el resumen completo con links a las fuentes en '
        f'<a href="{summary_url}">{html.escape(PODCAST_TITLE)} — Resumen de hoy</a>.</p>'
    )
    return "".join(parts)


def generate_rss_feed(
    episodes: List[Dict[str, Any]],
    now_local: datetime,
    feed_path: Path = FEED_PATH,
) -> str:
    """Generate Apple Podcasts RSS 2.0 + iTunes XML feed."""
    feed_url = f"{SITE_BASE_URL}/feed.xml"
    site_url = f"{SITE_BASE_URL}/"
    cover_url = f"{SITE_BASE_URL}/cover.jpg"
    last_build = format_datetime(now_local)

    items_xml: List[str] = []
    for ep in episodes:
        mp3_filename = ep.get("mp3_filename")
        if not mp3_filename:
            continue
        mp3_url = f"{SITE_BASE_URL}/episodes/{mp3_filename}"
        guid = ep.get("guid") or f"buen-dia-mdq-{ep.get('date', 'episode')}"
        title = ep.get("title") or PODCAST_TITLE
        summary = ep.get("summary") or PODCAST_SUBTITLE
        pub_date = ep.get("pub_date_rfc2822") or last_build
        duration = int(ep.get("duration_seconds") or 0)
        size_bytes = int(ep.get("size_bytes") or 0)
        show_notes_html = _episode_show_notes_html(ep)

        item_block = f"""    <item>
      <title>{xml_escape(title)}</title>
      <link>{xml_escape(SITE_BASE_URL + "/resumen-hoy.html")}</link>
      <guid isPermaLink="false">{xml_escape(guid)}</guid>
      <pubDate>{xml_escape(pub_date)}</pubDate>
      <description>{_cdata(summary)}</description>
      <content:encoded>{_cdata(show_notes_html)}</content:encoded>
      <enclosure url="{xml_escape(mp3_url)}" length="{size_bytes}" type="audio/mpeg"/>
      <itunes:title>{xml_escape(title)}</itunes:title>
      <itunes:author>{xml_escape(PODCAST_AUTHOR)}</itunes:author>
      <itunes:summary>{xml_escape(summary)}</itunes:summary>
      <itunes:duration>{duration}</itunes:duration>
      <itunes:explicit>false</itunes:explicit>
      <itunes:episodeType>full</itunes:episodeType>
      <itunes:image href="{xml_escape(cover_url)}"/>
    </item>"""
        items_xml.append(item_block)

    items_joined = "\n".join(items_xml)
    rss_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"
     xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"
     xmlns:content="http://purl.org/rss/1.0/modules/content/"
     xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>{xml_escape(PODCAST_TITLE)}</title>
    <link>{xml_escape(site_url)}</link>
    <atom:link href="{xml_escape(feed_url)}" rel="self" type="application/rss+xml"/>
    <language>{xml_escape(PODCAST_LANGUAGE)}</language>
    <copyright>© {now_local.year} {xml_escape(PODCAST_TITLE)}</copyright>
    <lastBuildDate>{xml_escape(last_build)}</lastBuildDate>
    <description>{xml_escape(PODCAST_DESCRIPTION)}</description>
    <itunes:subtitle>{xml_escape(PODCAST_SUBTITLE)}</itunes:subtitle>
    <itunes:author>{xml_escape(PODCAST_AUTHOR)}</itunes:author>
    <itunes:summary>{xml_escape(PODCAST_DESCRIPTION)}</itunes:summary>
    <itunes:type>episodic</itunes:type>
    <itunes:explicit>false</itunes:explicit>
    <itunes:owner>
      <itunes:name>{xml_escape(PODCAST_OWNER_NAME)}</itunes:name>
      <itunes:email>{xml_escape(PODCAST_OWNER_EMAIL)}</itunes:email>
    </itunes:owner>
    <itunes:image href="{xml_escape(cover_url)}"/>
    <image>
      <url>{xml_escape(cover_url)}</url>
      <title>{xml_escape(PODCAST_TITLE)}</title>
      <link>{xml_escape(site_url)}</link>
    </image>
    <itunes:category text="{xml_escape(PODCAST_CATEGORY)}">
      <itunes:category text="{xml_escape(PODCAST_SUBCATEGORY)}"/>
    </itunes:category>
{items_joined}
  </channel>
</rss>
"""
    feed_path.parent.mkdir(parents=True, exist_ok=True)
    feed_path.write_text(rss_xml, encoding="utf-8")
    logger.info("Feed RSS generado en %s (%d episodios)", feed_path, len(items_xml))
    return rss_xml


SHARED_CSS = """
    :root {
      --navy: #0b2030;
      --navy-deep: #06141f;
      --teal: #14445a;
      --gold: #f5b727;
      --coral: #e86a42;
      --sand: #faf6ee;
      --sand-card: #ffffff;
      --ink: #17232c;
      --muted: #5a6b78;
      --border: #e5dfd2;
      --radius: 16px;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
      background: var(--sand);
      color: var(--ink);
      line-height: 1.6;
    }
    a { color: var(--teal); text-decoration: none; }
    a:hover { text-decoration: underline; }
    .hero {
      background: linear-gradient(155deg, var(--navy-deep) 0%, var(--navy) 58%, var(--teal) 100%);
      color: #faf6ee;
      padding: 2.6rem 1.25rem 3rem;
      border-bottom: 4px solid var(--gold);
    }
    .container {
      max-width: 980px;
      margin: 0 auto;
    }
    .hero-grid {
      display: grid;
      grid-template-columns: 200px 1fr;
      gap: 1.8rem;
      align-items: center;
    }
    .cover {
      width: 200px;
      height: 200px;
      border-radius: 20px;
      box-shadow: 0 18px 42px rgba(0,0,0,0.45);
      border: 2px solid rgba(245,183,39,0.45);
      object-fit: cover;
      display: block;
    }
    .eyebrow {
      display: inline-block;
      font-size: 0.78rem;
      letter-spacing: 0.12em;
      text-transform: uppercase;
      color: var(--gold);
      font-weight: 700;
      margin-bottom: 0.45rem;
    }
    h1 {
      margin: 0 0 0.5rem;
      font-size: clamp(2rem, 4vw, 2.8rem);
      line-height: 1.1;
      letter-spacing: -0.02em;
    }
    .subtitle {
      margin: 0 0 1.25rem;
      color: rgba(250,246,238,0.88);
      font-size: 1.05rem;
      max-width: 60ch;
    }
    .actions {
      display: flex;
      flex-wrap: wrap;
      gap: 0.7rem;
    }
    .btn {
      display: inline-flex;
      align-items: center;
      gap: 0.45rem;
      padding: 0.68rem 1.15rem;
      border-radius: 999px;
      font-weight: 600;
      font-size: 0.92rem;
      border: none;
      cursor: pointer;
      transition: transform 0.12s ease, opacity 0.12s ease;
    }
    .btn:hover { transform: translateY(-1px); text-decoration: none; }
    .btn-primary { background: var(--gold); color: var(--navy-deep); }
    .btn-secondary { background: rgba(255,255,255,0.14); color: #faf6ee; border: 1px solid rgba(255,255,255,0.28); }
    .btn-outline { background: transparent; color: var(--navy); border: 1px solid var(--border); }
    main {
      padding: 2rem 1.25rem 3.5rem;
    }
    .card {
      background: var(--sand-card);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 1.4rem 1.5rem;
      box-shadow: 0 4px 18px rgba(11, 32, 48, 0.04);
      margin-bottom: 1.4rem;
    }
    .section-title {
      font-size: 1.15rem;
      margin: 0 0 1rem;
      color: var(--navy);
      display: flex;
      align-items: center;
      gap: 0.5rem;
    }
    .badge {
      display: inline-block;
      padding: 0.2rem 0.6rem;
      border-radius: 999px;
      font-size: 0.76rem;
      font-weight: 700;
      background: #fff3d1;
      color: #8a5b00;
    }
    .meta {
      font-size: 0.88rem;
      color: var(--muted);
    }
    audio {
      width: 100%;
      margin-top: 0.9rem;
      border-radius: 12px;
    }
    .grid-2 {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
      gap: 1.2rem;
    }
    .grid-4 {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 0.9rem;
    }
    .stat-box {
      background: #f8f5ee;
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 0.9rem 1rem;
    }
    .stat-label { font-size: 0.78rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.06em; font-weight: 700; }
    .stat-value { font-size: 1.35rem; font-weight: 800; color: var(--navy); margin-top: 0.2rem; }
    .episode-row {
      padding: 1.1rem 0;
      border-bottom: 1px solid var(--border);
    }
    .episode-row:last-child { border-bottom: none; padding-bottom: 0; }
    .rss-box {
      display: flex;
      gap: 0.5rem;
      align-items: center;
      background: #f4efe4;
      border: 1px solid var(--border);
      padding: 0.65rem 0.9rem;
      border-radius: 10px;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 0.85rem;
      overflow-x: auto;
      margin-top: 0.8rem;
    }
    .news-list { list-style: none; padding: 0; margin: 0; }
    .news-list li { padding: 0.65rem 0; border-bottom: 1px solid #f0ebe0; }
    .news-list li:last-child { border-bottom: none; }
    .source-tag {
      font-size: 0.74rem;
      font-weight: 700;
      color: var(--coral);
      text-transform: uppercase;
      letter-spacing: 0.04em;
      margin-right: 0.4rem;
    }
    .turn { margin-bottom: 0.85rem; padding-left: 0.9rem; border-left: 3px solid var(--border); }
    .turn.sofia { border-left-color: var(--coral); }
    .turn.martin { border-left-color: var(--teal); }
    .turn-speaker { font-weight: 700; font-size: 0.85rem; color: var(--navy); margin-right: 0.4rem; }
    footer {
      text-align: center;
      padding: 1.6rem 1rem 2.5rem;
      color: var(--muted);
      font-size: 0.85rem;
    }
    @media (max-width: 680px) {
      .hero-grid { grid-template-columns: 1fr; text-align: center; }
      .cover { margin: 0 auto; width: 170px; height: 170px; }
      .actions { justify-content: center; }
    }
"""


def generate_index_html(
    episodes: List[Dict[str, Any]],
    index_path: Path = INDEX_HTML_PATH,
) -> str:
    """Render docs/index.html landing page and episode archive."""
    feed_url = f"{SITE_BASE_URL}/feed.xml"
    apple_podcast_url = feed_url.replace("https://", "podcast://")
    latest = episodes[0] if episodes else None

    if latest:
        latest_mp3 = f"./episodes/{html.escape(latest['mp3_filename'])}"
        dur_str = format_duration_mmss(latest.get("duration_seconds", 0))
        size_str = format_mb(latest.get("size_bytes", 0))
        highlights_html = ""
        if latest.get("highlights"):
            items = "".join(
                f"<li><strong>{html.escape(h.get('category', ''))}:</strong> "
                f"{html.escape(h.get('headline', ''))}</li>"
                for h in latest["highlights"]
            )
            highlights_html = f'<ul class="news-list" style="margin-top:0.9rem">{items}</ul>'

        latest_card = f"""
        <section class="card">
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.5rem;">
            <span class="badge">Último episodio</span>
            <span class="meta">{html.escape(latest.get('date_label', latest.get('date', '')))} · {dur_str} · {size_str}</span>
          </div>
          <h2 style="margin:0.65rem 0 0.45rem;color:var(--navy);">{html.escape(latest.get('title', PODCAST_TITLE))}</h2>
          <p style="margin:0;color:var(--muted);">{html.escape(latest.get('summary', ''))}</p>
          <audio controls preload="metadata" src="{latest_mp3}"></audio>
          {highlights_html}
          <div style="margin-top:1rem;">
            <a class="btn btn-outline" href="./resumen-hoy.html">Leer resumen escrito de hoy →</a>
          </div>
        </section>
        """
    else:
        latest_card = f"""
        <section class="card">
          <span class="badge">Listo para estrenar</span>
          <h2 style="margin:0.65rem 0 0.45rem;color:var(--navy);">Próximo episodio: mañana a las 06:17 AM (ARG)</h2>
          <p style="margin:0;color:var(--muted);">
            El sistema automático de <strong>{html.escape(PODCAST_TITLE)}</strong> ya está configurado.
            Apenas cargues <code>GEMINI_API_KEY</code> en GitHub Secrets y ejecutes el workflow
            <em>Daily Podcast</em> (o esperes la corrida matutina), aparecerá acá el primer episodio listo para escuchar en iPhone y CarPlay.
          </p>
        </section>
        """

    # Quick weather & dollar strip from latest episode if present
    snapshot_html = ""
    if latest:
        weather = latest.get("weather") or {}
        dollar = latest.get("dollar") or {}
        weather_block = ""
        if weather.get("available"):
            weather_block = f"""
            <div class="card">
              <h3 class="section-title">{html.escape(str(weather.get('today_icon', '🌤️')))} Clima Mar del Plata</h3>
              <div style="font-size:1.55rem;font-weight:800;color:var(--navy);">
                {weather.get('temp_min')}° / {weather.get('temp_max')}°C
              </div>
              <p class="meta" style="margin:0.35rem 0 0;">
                {html.escape(str(weather.get('today_condition', '')))} · Lluvia {weather.get('rain_prob_max')}% · Viento hasta {weather.get('wind_max_kmh')} km/h
              </p>
            </div>
            """
        dollar_block = ""
        if dollar.get("available") and dollar.get("quotes"):
            rows = "".join(
                f"<div style='display:flex;justify-content:space-between;padding:0.2rem 0;'>"
                f"<span>{html.escape(q['nombre'])}</span><strong>{html.escape(q['venta_fmt'])}</strong></div>"
                for q in dollar["quotes"]
            )
            dollar_block = f"""
            <div class="card">
              <h3 class="section-title">💵 Dólar hoy (venta)</h3>
              <div style="font-size:0.95rem;">{rows}</div>
            </div>
            """
        if weather_block or dollar_block:
            snapshot_html = f'<div class="grid-2">{weather_block}{dollar_block}</div>'

    # Archive list
    archive_rows = []
    for ep in episodes:
        mp3_rel = f"./episodes/{html.escape(ep['mp3_filename'])}"
        dur = format_duration_mmss(ep.get("duration_seconds", 0))
        archive_rows.append(
            f"""
            <div class="episode-row">
              <div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:0.4rem;">
                <strong>{html.escape(ep.get('title', PODCAST_TITLE))}</strong>
                <span class="meta">{html.escape(ep.get('date', ''))} · {dur}</span>
              </div>
              <p class="meta" style="margin:0.3rem 0 0.4rem;">{html.escape(ep.get('summary', ''))}</p>
              <audio controls preload="none" src="{mp3_rel}"></audio>
            </div>
            """
        )

    archive_section = ""
    if archive_rows:
        archive_section = f"""
        <section class="card">
          <h3 class="section-title">🎧 Últimos episodios (retención: {MAX_EPISODES} días)</h3>
          {''.join(archive_rows)}
        </section>
        """

    page_html = f"""<!DOCTYPE html>
<html lang="es-AR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(PODCAST_TITLE)} — Podcast diario de Mar del Plata</title>
  <meta name="description" content="{html.escape(PODCAST_SUBTITLE)}" />
  <link rel="alternate" type="application/rss+xml" title="{html.escape(PODCAST_TITLE)}" href="{html.escape(feed_url)}" />
  <style>{SHARED_CSS}</style>
</head>
<body>
  <header class="hero">
    <div class="container hero-grid">
      <img class="cover" src="./cover.jpg" alt="Portada de {html.escape(PODCAST_TITLE)} con el Lobo Marino de Mar del Plata al amanecer" />
      <div>
        <span class="eyebrow">Mar del Plata · Todos los días antes de las 8:00 AM</span>
        <h1>{html.escape(PODCAST_TITLE)}</h1>
        <p class="subtitle">{html.escape(PODCAST_SUBTITLE)} Conducen Sofía y Martín en español rioplatense natural.</p>
        <div class="actions">
          <a class="btn btn-primary" href="{html.escape(apple_podcast_url)}">🎙️ Abrir en Apple Podcasts</a>
          <a class="btn btn-secondary" href="./resumen-hoy.html">📰 Resumen de hoy</a>
          <a class="btn btn-secondary" href="./feed.xml">📡 Feed RSS</a>
        </div>
      </div>
    </div>
  </header>

  <main class="container">
    {latest_card}
    {snapshot_html}
    {archive_section}

    <section class="card">
      <h3 class="section-title">📱 Cómo suscribirte en iPhone, Apple Podcasts y CarPlay</h3>
      <ol style="margin:0.3rem 0 0.8rem;padding-left:1.3rem;">
        <li>Abrí la app <strong>Podcasts</strong> en tu iPhone.</li>
        <li>Tocá <strong>Biblioteca</strong> → botón <strong>⋯</strong> (arriba a la derecha) → <strong>Seguir programa mediante URL</strong>.</li>
        <li>Pegá el enlace del feed RSS de abajo y tocá <strong>Seguir</strong>.</li>
        <li>Activá la descarga automática para que a las 8:00 AM ya esté listo en <strong>CarPlay</strong>.</li>
      </ol>
      <div class="rss-box">
        <code id="rss-url">{html.escape(feed_url)}</code>
        <button class="btn btn-outline" style="padding:0.35rem 0.8rem;font-size:0.8rem;margin-left:auto;" onclick="copyRss()">Copiar</button>
      </div>
    </section>
  </main>

  <footer>
    {html.escape(PODCAST_TITLE)} · Generado automáticamente cada mañana con Open-Meteo, DolarApi, RSS verificados y GitHub Actions.
  </footer>

  <script>
    function copyRss() {{
      const url = document.getElementById('rss-url').textContent;
      navigator.clipboard.writeText(url).then(() => {{
        const btn = event.target;
        btn.textContent = '¡Copiado!';
        setTimeout(() => btn.textContent = 'Copiar', 1800);
      }});
    }}
  </script>
</body>
</html>
"""
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text(page_html, encoding="utf-8")
    logger.info("Página principal generada en %s", index_path)
    return page_html


def generate_summary_html(
    episode: Optional[Dict[str, Any]],
    news_by_category: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    summary_path: Path = SUMMARY_HTML_PATH,
) -> str:
    """Render docs/resumen-hoy.html with weather, dollar, curated news links, and full transcript."""
    if episode is None:
        empty_html = f"""<!DOCTYPE html>
<html lang="es-AR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Resumen de hoy — {html.escape(PODCAST_TITLE)}</title>
  <style>{SHARED_CSS}</style>
</head>
<body>
  <header class="hero" style="padding:1.8rem 1.25rem;">
    <div class="container">
      <span class="eyebrow">Edición diaria escrita</span>
      <h1>Resumen de hoy · {html.escape(PODCAST_TITLE)}</h1>
      <div class="actions" style="margin-top:0.8rem;">
        <a class="btn btn-secondary" href="./index.html">← Volver al podcast</a>
        <a class="btn btn-secondary" href="./feed.xml">📡 Feed RSS</a>
      </div>
    </div>
  </header>
  <main class="container">
    <section class="card">
      <h2 style="margin-top:0;color:var(--navy);">Todavía no se publicó el primer episodio</h2>
      <p class="meta">Ejecutá el workflow <strong>Daily Podcast</strong> en GitHub Actions (o esperá la corrida diaria de las 06:45 AM hora Argentina) para ver acá el clima de Mar del Plata, el dólar, las noticias con fuente y la transcripción completa.</p>
    </section>
  </main>
</body>
</html>
"""
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(empty_html, encoding="utf-8")
        return empty_html

    weather = episode.get("weather") or {}
    dollar = episode.get("dollar") or {}
    blocks = episode.get("blocks") or []
    news_data = news_by_category if news_by_category is not None else (episode.get("news") or {})

    # Weather HTML
    if weather.get("available"):
        hourly_html = ""
        if weather.get("hourly"):
            slots = "".join(
                f"""<div class="stat-box">
                  <div class="stat-label">{html.escape(s['label'])}</div>
                  <div class="stat-value">{html.escape(str(s.get('icon', '')))} {s.get('temp')}°C</div>
                  <div class="meta">{html.escape(str(s.get('condition', '')))} · Lluvia {s.get('rain_prob')}%</div>
                </div>"""
                for s in weather["hourly"]
            )
            hourly_html = f'<div class="grid-4" style="margin-top:1rem;">{slots}</div>'

        upcoming_html = ""
        if weather.get("upcoming_days"):
            up_cards = "".join(
                f"""<div class="stat-box">
                  <div class="stat-label">{html.escape(str(d.get('day_name', '')))}</div>
                  <div class="stat-value">{html.escape(str(d.get('icon', '')))} {d.get('temp_min')}° / {d.get('temp_max')}°C</div>
                  <div class="meta">{html.escape(str(d.get('condition', '')))} · Lluvia {d.get('rain_prob_max')}%</div>
                </div>"""
                for d in weather["upcoming_days"]
            )
            upcoming_html = (
                '<h3 style="margin:1.1rem 0 0.6rem;font-size:0.95rem;color:var(--teal);">Próximos días en Mar del Plata</h3>'
                f'<div class="grid-4">{up_cards}</div>'
            )

        weather_section = f"""
        <section class="card">
          <h2 class="section-title">{html.escape(str(weather.get('today_icon', '🌤️')))} Clima en Mar del Plata</h2>
          <div class="grid-4">
            <div class="stat-box">
              <div class="stat-label">Actual</div>
              <div class="stat-value">{weather.get('current_temp')}°C</div>
              <div class="meta">ST {weather.get('apparent_temp')}°C · Hum {weather.get('humidity')}%</div>
            </div>
            <div class="stat-box">
              <div class="stat-label">Mín / Máx hoy</div>
              <div class="stat-value">{weather.get('temp_min')}° / {weather.get('temp_max')}°C</div>
              <div class="meta">{html.escape(str(weather.get('today_condition', '')))}</div>
            </div>
            <div class="stat-box">
              <div class="stat-label">Lluvia / Viento</div>
              <div class="stat-value">{weather.get('rain_prob_max')}%</div>
              <div class="meta">{weather.get('wind_max_kmh')} km/h ({html.escape(str(weather.get('wind_dir', '')))}), ráfagas {weather.get('wind_gusts_kmh')} km/h</div>
            </div>
            <div class="stat-box">
              <div class="stat-label">Sol en La Feliz</div>
              <div class="stat-value">{html.escape(str(weather.get('sunrise', '--')))} / {html.escape(str(weather.get('sunset', '--')))}</div>
              <div class="meta">UV máx: {weather.get('uv_max')}</div>
            </div>
          </div>
          {hourly_html}
          {upcoming_html}
          <p style="margin:1rem 0 0;color:var(--navy);"><strong>Tip para salir a las 8:</strong> {html.escape(str(weather.get('commute_tip', '')))}.</p>
        </section>
        """
    else:
        weather_section = '<section class="card"><h2 class="section-title">🌤️ Clima en Mar del Plata</h2><p class="meta">Datos temporalmente no disponibles.</p></section>'

    # Dollar HTML
    if dollar.get("available") and dollar.get("quotes"):
        cards = "".join(
            f"""<div class="stat-box">
              <div class="stat-label">{html.escape(q['nombre'])}</div>
              <div class="stat-value">{html.escape(q['venta_fmt'])}</div>
              <div class="meta">Compra: {html.escape(q['compra_fmt'])}</div>
            </div>"""
            for q in dollar["quotes"]
        )
        brecha_note = ""
        if dollar.get("brecha_blue_pct") is not None:
            brecha_note = (
                f'<p class="meta" style="margin:0.85rem 0 0;">'
                f"Brecha Blue vs Oficial: <strong>{dollar['brecha_blue_pct']}%</strong>"
                + (
                    f" · Brecha MEP vs Oficial: <strong>{dollar['brecha_mep_pct']}%</strong>"
                    if dollar.get("brecha_mep_pct") is not None
                    else ""
                )
                + "</p>"
            )
        dollar_section = f"""
        <section class="card">
          <h2 class="section-title">💵 Cotización del Dólar (Argentina)</h2>
          <div class="grid-4">{cards}</div>
          {brecha_note}
        </section>
        """
    else:
        dollar_section = '<section class="card"><h2 class="section-title">💵 Dólar Argentina</h2><p class="meta">Cotizaciones temporalmente no disponibles.</p></section>'

    # News HTML by category
    news_blocks: List[str] = []
    for cat_key, cat_label in CATEGORY_LABELS.items():
        items = news_data.get(cat_key, [])
        if not items:
            continue
        li_html = "".join(
            f"""<li>
              <span class="source-tag">{html.escape(item.get('source', ''))}</span>
              <a href="{html.escape(item.get('link', '#'))}" target="_blank" rel="noopener noreferrer"><strong>{html.escape(item.get('title', ''))}</strong></a>
              <span class="meta"> · hace {item.get('age_hours', '?')}h</span>
              {f'<div class="meta">{html.escape(item["summary"])}</div>' if item.get("summary") else ""}
            </li>"""
            for item in items
        )
        news_blocks.append(
            f'<section class="card"><h3 class="section-title">🗞️ {html.escape(cat_label)}</h3><ul class="news-list">{li_html}</ul></section>'
        )

    # Transcript HTML
    transcript_blocks: List[str] = []
    for blk in blocks:
        turns_html = "".join(
            f"""<div class="turn {'sofia' if t.get('speaker') == 'Sofia' else 'martin'}">
              <span class="turn-speaker">{'Sofía' if t.get('speaker') == 'Sofia' else 'Martín'}:</span>
              <span>{html.escape(t.get('text', ''))}</span>
            </div>"""
            for t in blk.get("turns", [])
        )
        transcript_blocks.append(
            f"<h4 style='color:var(--teal);margin:1.2rem 0 0.6rem;'>Bloque {blk.get('id')}: {html.escape(blk.get('title', ''))}</h4>{turns_html}"
        )

    mp3_player = ""
    if episode.get("mp3_filename"):
        mp3_player = f'<audio controls preload="metadata" src="./episodes/{html.escape(episode["mp3_filename"])}"></audio>'

    page_html = f"""<!DOCTYPE html>
<html lang="es-AR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(episode.get('title', PODCAST_TITLE))} — Resumen de hoy</title>
  <style>{SHARED_CSS}</style>
</head>
<body>
  <header class="hero" style="padding:1.8rem 1.25rem 2.2rem;">
    <div class="container">
      <span class="eyebrow">Edición escrita · {html.escape(episode.get('date_label', episode.get('date', '')))}</span>
      <h1 style="font-size:clamp(1.6rem,3.4vw,2.3rem);">{html.escape(episode.get('title', PODCAST_TITLE))}</h1>
      <p class="subtitle" style="margin-bottom:1rem;">{html.escape(episode.get('summary', ''))}</p>
      <div class="actions">
        <a class="btn btn-primary" href="./index.html">← Todos los episodios</a>
        <a class="btn btn-secondary" href="./feed.xml">📡 Feed RSS</a>
      </div>
      {mp3_player}
    </div>
  </header>

  <main class="container">
    {weather_section}
    {dollar_section}
    {''.join(news_blocks)}

    <section class="card">
      <details>
        <summary style="cursor:pointer;font-weight:700;color:var(--navy);font-size:1.05rem;">
          📝 Ver guion completo de Sofía y Martín ({episode.get('word_count', 0)} palabras)
        </summary>
        <div style="margin-top:1rem;">
          {''.join(transcript_blocks)}
        </div>
      </details>
    </section>
  </main>

  <footer>
    {html.escape(PODCAST_TITLE)} · Guion: {html.escape(str(episode.get('script_model', 'Gemini')))} · Audio: {html.escape(str(episode.get('tts_engine', 'Gemini TTS')))}
  </footer>
</body>
</html>
"""
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(page_html, encoding="utf-8")
    logger.info("Resumen diario generado en %s", summary_path)
    return page_html
