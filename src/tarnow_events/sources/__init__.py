from .base import Source
from .bilety24 import Bilety24Source
from .bip import BipSessionsSource
from .bur import BurSource
from .cinemas import FilmwebSource, HeliosSource, KinoMarzenieSource, KinoTarnowSource
from .sport import MaratonyPolskieSource, NinetyMinutSource, ZprpSource
from .ebilet import EbiletSource
from .multikino import MultikinoSource
from .pdf_ai import PdfAiSource
from .private_sheet import PrivateSheetSource
from .embedded_json import EmbeddedJsonSource
from .mec import MecSource
from .facebook import FacebookPagesSource, FacebookSearchSource, FacebookSource
from .facebook_posts import FacebookPostsSource
from .halo_events import HaloEventsSource
from .html_ai import HtmlAiSource
from .ics import IcsSource
from .jsonld import JsonLdSource
from .rss import RssSource
from .stage24 import Stage24Source
from .tribe import TribeSource
from .semesters import CosinusSource, ZakSemestersSource
from .zak import ZakSource

REGISTRY: dict[str, type[Source]] = {
    cls.type: cls
    for cls in (
        IcsSource, RssSource, TribeSource, JsonLdSource, HtmlAiSource, FacebookSource, FacebookPagesSource, FacebookSearchSource, FacebookPostsSource, MecSource, EmbeddedJsonSource,
        EbiletSource, Stage24Source, Bilety24Source, MultikinoSource, PdfAiSource, HaloEventsSource, PrivateSheetSource, BurSource, BipSessionsSource, ZakSource,
        ZakSemestersSource, CosinusSource,
        FilmwebSource, HeliosSource, KinoMarzenieSource, KinoTarnowSource, MaratonyPolskieSource, NinetyMinutSource, ZprpSource,
    )
}
