from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from . import http


@dataclass
class SourceConfig:
    id: str
    name: str
    type: str  # ics | rss | tribe | jsonld | html_ai | facebook
    url: str
    category: str = "inne"  # default category when the source gives none
    group: str = "inne"  # catalogue group, e.g. "kultura", "venue", "bilety"
    town: str | None = None  # default town when the event has none
    location: dict[str, Any] | None = None  # default venue {name, address, lat, lon}
    priority: int = 50  # organiser 80, venue 70, municipal 60, aggregator 40, media 30
    enabled: bool = True
    options: dict[str, Any] = field(default_factory=dict)


@dataclass
class Settings:
    root: Path
    out_dir: Path
    cache_dir: Path
    sources_file: Path
    gemini_api_key: str | None
    gemini_models: list[str]
    ai_max_calls: int
    ai_daily_limit: int
    radius_km: float
    days_back: int
    days_ahead: int
    public_base_url: str
    adsense_client: str | None = None  # ca-pub-…; with adsense_slot turns on the banner (ads.py)
    adsense_slot: str | None = None
    ai_desc_daily_limit: int = 15  # Gemini requests/day for merged events' descriptions (describe.py)
    gemini_desc_models: list[str] = field(default_factory=list)  # for descriptions; empty: gemini_models
    gemini_desc_fallback: list[str] = field(default_factory=list)  # descriptions once every writer is used up
    # Informacje only, once every model above is used up for the day: slower open models with a large daily allowance
    gemini_info_fallback: list[str] = field(default_factory=list)
    ai_aud_daily_limit: int = 40  # Gemini requests/day for the events' audiences (audience.py), ~25 events each
    ai_info_daily_limit: int = 40  # Gemini requests/day for Informacje (informacje/): road works read and filled
    # Share of ai_desc_daily_limit kept for events with no description yet: rewrites of texts an earlier prompt (or
    # earlier texts) wrote use only the rest (describe.py).
    ai_desc_reserve: float = 0.3
    ai_poster_per_build: int = 40  # thin-text events whose poster is read in one build (pictures_read.py)
    # The owner's two Google Forms: their response Sheets' published CSV addresses and
    # the only email whose rows count. Secrets: never logged, never in an exception message.
    private_events_csv: str | None = None
    promo_csv: str | None = None
    owner_email: str | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        root = Path(os.environ.get("TE_ROOT", Path.cwd()))
        return cls(
            root=root,
            out_dir=Path(os.environ.get("TE_OUT_DIR", root / "public")),
            cache_dir=Path(os.environ.get("TE_CACHE_DIR", root / "cache")),
            sources_file=Path(os.environ.get("TE_SOURCES", root / "sources.yaml")),
            gemini_api_key=os.environ.get("GEMINI_API_KEY") or None,
            # Free-tier ladder: the lite models carry ~500 requests/day, the rest ~20.
            gemini_models=os.environ.get(
                "GEMINI_MODELS", "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-2.5-flash-lite"
            ).split(","),
            ai_max_calls=int(os.environ.get("TE_AI_MAX_CALLS", "100")),
            # Hard cap per calendar day across all runs. Free tier for flash-lite is ~500/day;
            # this keeps the project at a fraction of the key's quota.
            ai_daily_limit=int(os.environ.get("TE_AI_DAILY_LIMIT", "100")),
            # Separate cap for merged events' descriptions (describe.py), about 8 events per request. The four
            # writers' free tiers are 20/day each; the rest is left for retries and anyone else using the key.
            ai_desc_daily_limit=int(os.environ.get("TE_AI_DESC_DAILY_LIMIT", "75")),
            # Who an event is for (audience.py): ~25 events a request on the lite models, only new or changed texts.
            ai_aud_daily_limit=int(os.environ.get("TE_AI_AUD_DAILY_LIMIT", "40")),
            ai_info_daily_limit=int(os.environ.get("TE_AI_INFO_DAILY_LIMIT", "40")),
            # A prompt change sent ~500 answers back to the queue and took a whole day's allowance, the day's new
            # events waiting till the next (21.12.2026): "0.3" or "30" (%).
            ai_desc_reserve=share(os.environ.get("TE_AI_DESC_RESERVE", "0.3")),
            ai_poster_per_build=int(os.environ.get("TE_AI_POSTER_PER_BUILD", "40")),
            # Descriptions: models that keep the text's voice, writing side by side (one request each at a time);
            # gemini-3.5-flash answers as gemini-3.6-flash and shares its quota. Tried 12.2026 on DESC_PROMPT.
            gemini_desc_models=os.environ.get(
                "GEMINI_DESC_MODELS", "gemini-3.6-flash,gemini-3.8-flash,gemini-4-hydrogen"
            ).split(","),
            # Only when every writer's quota is gone, one request at a time: gemini-3-flash-preview first (it adds
            # hype of its own, "obowiązkowy punkt dla wszystkich" for a talk), then the lite ones (they shrink
            # each text to 2 or 3 dry sentences).
            gemini_desc_fallback=os.environ.get(
                "GEMINI_DESC_FALLBACK", "gemini-3-flash-preview,gemini-3.5-flash-lite,gemini-3.1-flash-lite"
            ).split(","),
            gemini_info_fallback=[m for m in os.environ.get("GEMINI_INFO_FALLBACK", "gemma-4-31b-it").split(",") if m.strip()],
            radius_km=float(os.environ.get("TE_RADIUS_KM", "50")),
            days_back=int(os.environ.get("TE_DAYS_BACK", "7")),
            days_ahead=int(os.environ.get("TE_DAYS_AHEAD", "365")),
            public_base_url=os.environ.get("TE_PUBLIC_BASE_URL", "http://localhost:8080").rstrip("/"),
            adsense_client=os.environ.get("TE_ADSENSE_CLIENT") or None,
            adsense_slot=os.environ.get("TE_ADSENSE_SLOT") or None,
            private_events_csv=os.environ.get("TE_PRIVATE_EVENTS_CSV") or None,
            promo_csv=os.environ.get("TE_PROMO_CSV") or None,
            owner_email=os.environ.get("TE_OWNER_EMAIL") or None,
        )


def share(value: str) -> float:
    """"0.3", "30" or "30%" as 0.3, kept between 0 and 1."""
    number = float(value.strip().rstrip("%") or 0)
    return min(1.0, max(0.0, number / 100 if number > 1 or value.strip().endswith("%") else number))


def load_sources(path: Path) -> list[SourceConfig]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out: list[SourceConfig] = []
    seen: set[str] = set()
    for item in raw.get("sources", []):
        known = {k: item.pop(k) for k in list(item) if k in SourceConfig.__dataclass_fields__}
        known.setdefault("options", {}).update(item)  # unknown keys become options
        cfg = SourceConfig(**known)
        if cfg.id in seen:
            raise ValueError(f"duplicate source id {cfg.id!r} in {path}")
        seen.add(cfg.id)
        if cfg.options.get("proxy") and cfg.enabled:
            from .sources.base import expand_url  # here: sources import config
            for u in [cfg.url, *cfg.options.get("pages", [])]:
                http.route_via_proxy(expand_url(u), render=cfg.options["proxy"] == "render",
                                     insecure=bool(cfg.options.get("insecure_tls")),
                                     host=not cfg.options.get("proxy_exact"),
                                     login=bool(cfg.options.get("proxy_login")),
                                     scroll=int(cfg.options.get("proxy_scroll") or 0))
        if cfg.type == "facebook_posts" and cfg.enabled:  # a Facebook Page's or group's wall, read by the proxy
            from .sources.facebook_posts import POSTS_DAYS, wall_kind, wall_url
            if wall_kind(cfg.url) == "search":  # the post search: one page in the morning round, scrolled a little
                http.route_via_proxy(wall_url(cfg.url), render=True, host=False, login=True,
                                     scroll=int(cfg.options.get("proxy_scroll") or 4))
            else:  # a Page that announces weeks ahead is scrolled back its own posts_days; a group stays at a week
                days = int(cfg.options.get("posts_days") or POSTS_DAYS) if wall_kind(cfg.url) == "page" else POSTS_DAYS
                http.route_via_proxy(wall_url(cfg.url), render=True, host=False, login=True, wall=days)
        out.append(cfg)
    route_services(raw)
    return out


def route_services(raw: dict | Path) -> None:
    """The services that are no source and are read from the proxy's copy. raw: the settings, or their file: the city's parts
    need these without the sources, whose own pages are not theirs to ask for (pipeline.city)."""
    if isinstance(raw, Path):
        try:
            raw = yaml.safe_load(raw.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            return
    for u in (raw.get("informacje") or {}).get("proxy_hosts", []):
        http.route_host(u)
