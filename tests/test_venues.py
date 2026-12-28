from datetime import datetime

import pytest

from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.venues import BY_KEY, addresses, assign_venues, match_venue, norm

T = datetime(2026, 12, 5, 19, 0, tzinfo=TZ)


def ev(loc, town="Tarnów", lat=None, lon=None, address=None):
    return Event(title="X", start=T, source=SourceRef("s", "S", "https://s.pl/1"), location_name=loc,
                 address=address, town=town, lat=lat, lon=lon)


# Real location strings from the calendar (data.js, December 2026).
@pytest.mark.parametrize("loc,key", [
    ("Teatr im. Ludwika Solskiego, ul. Mickiewicza 4, Tarnów", "teatr"),
    ("ul. Mickiewicza 4, Tarnów", "teatr"),                      # only the address: still the theatre
    ("Kino Millenium (CSM), ul. Traugutta 1, Tarnów", "csm"),
    ("ul. Traugutta 1, 33-101 Tarnów, Poland, ulica Romualda Traugutta 1, 33-100 Tarnow, Polska", "csm"),
    ("Filia nr 8, Tarnów", "csm"),                               # the library branch inside CSM
    ("Arena Jaskółka Tarnów, Traugutta 3B", "arena"),
    ("Arena \"Jaskółka\" Tarnów, Romualda Traugutta 3B,Tarnow", "arena"),
    ("hala Akademii Tarnowskiej, ul. Mickiewicza 8, Tarnów", "akademia"),
    ("Kino Marzenie, ulica Stanisława Staszica 4, 33-100 Tarnów, Polska", "kino-marzenie"),
    ("Multikino Tarnów", "tarnovia"),
    ("Gemini Park Tarnów, ul. Nowodąbrowska 127", "gemini-park"),
    ("Zespół Szkół Muzycznych w Tarnowie, Lippoczy`ego, 4,Tarnow", "zsm"),
    ("Zespół Szkół Muzycznych im. I.J. Paderewskiego, ul. Lippóczy’ego 4, Tarnów", "zsm"),
    ("Osiedlowy Dom Kultury ul. Westerplatte 8 a, Tarnów", "odk-westerplatte"),
    ("ul. Westerplatte 8A, 33-100 Tarnów, Poland", "odk-westerplatte"),
    ("BWA w Pałacyku Strzeleckim, ul. Słowackiego 1, 33-100 Tarnów", "bwa"),
    ("Muzeum Etnograficzne, ul. Krakowska 10, Tarnów", "muzeum-etnograficzne"),
    ("Galeria „Panorama” – Oddział Muzeum Ziemi Tarnowskiej, Plac Dworcowy 4, Tarnów", "dworzec"),
    ("Pałac Młodzieży w Tarnowie, Tarnów", "palac-mlodziezy"),
    ("MCA, Wałowa 25, Tarnów", "mca"),
    ("Regionalne Centrum Edukacji o Pamięci im. gen. bryg. Zdzisława Baszaka, ul. Mościckiego 27A, Tarnów", "rcep"),
    ("ul. Ignacego Mościckiego 27 a, 33-100 Tarnów", "rcep"),
    ("RCEP – Oddział Muzeum Okręgowego w Tarnowie, Tarnów", "rcep"),
    ("Sala Lustrzana, Wałowa 10, Tarnów", "sala-lustrzana"),
    ("Sala Lustrzana, Tarnów", "sala-lustrzana"),
    ("Tarnowskie Centrum Przedsiębiorczości, ul. Wałowa 10, Tarnów", "sala-lustrzana"),  # the same building
    ("Tarnowskie Centrum Dialogu, ul. Gumniska 30 Tarnów", "centrum-dialogu"),
    ("Centrum Dialogu w Tarnowie-Gumniskach, Tarnów", "centrum-dialogu"),
    ("Pałac Ślubów, Tarnów", "centrum-dialogu"),
    ("Hala widowiskowo - sportowa Pałacu Młodzieży, ul. Gumniska 28, Tarnów", "hala-palacu-mlodziezy"),  # the hall, not the palace
    ("Hala Gumniska, Gumniska 28, Tarnów", "hala-palacu-mlodziezy"),
    ("Hala Sportowo-Widowiskowa Pałacu Młodzieży w Tarnowie, Gumińska 28, Tarnów", "hala-palacu-mlodziezy"),
    ("Park Strzelecki, Tarnów", "park-strzelecki"),
    ("Mauzoleum gen. Józefa Bema w Parku Strzeleckim, Tarnów", "park-strzelecki"),
    ("Muzeum Historii Tarnowa i Regionu, Rynek 20-21, Tarnów", "muzeum-historii"),
    ("Rynek 21, Tarnów", "muzeum-historii"),
    ("Siedziba Muzeum Ziemi Tarnowskiej, Rynek 3, Tarnów", "muzeum-ziemi"),
    ("Muzeum Ziemi Tarnowskiej, Rynek 3, Tarnów", "muzeum-ziemi"),
    ("Muzeum Ziemi Tarnowskiej – siedziba, Tarnów", "muzeum-ziemi"),
    ("Siedziba Muzeum Okręgowego, Tarnów", "muzeum-ziemi"),
    ("Galeria TCK, Rynek 5, Tarnów", "galeria-tck"),
    ("Piwnice TCK, Tarnów", "galeria-tck"),
    ("Tarnowskie Centrum Kultury, Rynek 5, Tarnów", "galeria-tck"),
    ("Tarnowskie Centrum Kultury, Tarnów", "galeria-tck"),
    ("Galeria Tarnowskiego Centrum Kultury, Tarnów", "galeria-tck"),
    ("Tarnowskie Centrum Kultury – Kino Marzenie, ul. Staszica 4, Tarnów", "kino-marzenie"),
    ("Dom Kultury Westerplatte (Tarnowskie Centrum Kultury), ul. Westerplatte 8a, Tarnów", "odk-westerplatte"),
    ('Piwnica "Przepraszam”, ul. Krakowska 2, Tarnów', "piwnica-przepraszam"),
    ('Klub - Piwnica "Przepraszam", Tarnów', "piwnica-przepraszam"),
    ("Piwnica „Przepraszam”, Tarnów", "piwnica-przepraszam"),
    ("Krakowska 2, Tarnów", "piwnica-przepraszam"),
    ("Park Sanguszków, Tarnów", "park-sanguszkow"),
    ("Pałac Sanguszków, ul. Sanguszków 28, Tarnów", "park-sanguszkow"),
    ("BWA w Pałacyku Strzeleckim, ul. Słowackiego 1, Tarnów", "bwa"),    # at the edge of the park: the gallery
    ("Tarnowska Bania, os. Jasna, Tarnów", "bania"),
    ("pod Banią, Tarnów", "bania"),
    ("Przystań Kantoria, ul. Piłsudskiego, Tarnów", "kantoria"),
    ("nad Kantorią, Tarnów", "kantoria"),
    ("Ogród Jednego Drzewa na rogu ul. Żydowskiej i Bramy Pilznieńskiej, Kręta 10, Tarnów", "ogrod-jednego-drzewa"),
    ("Ogród Jednego Drzewa przy ul. Krętej 10, Tarnów", "ogrod-jednego-drzewa"),
    ("ul. Kręta 10, Tarnów", "ogrod-jednego-drzewa"),
    ("Bima Starej Synagogi, ul. Żydowska, Tarnów", "bima"),
    ("przy Bimie, Plac Żydowski, Tarnów", "bima"),
    ("Dom Książków, ul. Chopina 16, Tarnów", "dom-ksiazkow"),
    ("Modernistyczna willa Książków, Tarnów", "dom-ksiazkow"),
    ("ul. Fryderyka Chopina 16, Tarnów", "dom-ksiazkow"),
    ("Katedra w Tarnowie, Tarnów", "katedra"),
    ("Rynek, Tarnów", "rynek"),
    ("Tarnów Rynek", "rynek"),
])
def test_venue_by_name_or_exact_address(loc, key):
    v = match_venue(ev(loc))
    assert v is not None and v.key == key, loc


@pytest.mark.parametrize("loc,address", [
    ("Rynek, Tarnów", "Tarnów"),           # the town repeated in the address
    ("Rynek", "Rynek"),                    # the address only repeats the name (Kiermasz Świąteczny, kultura.tarnow.pl)
    ("tarnowski Rynek, Tarnów", None),
    ("na tarnowskim Rynku", "Tarnów"),
    ("Rynek", "Wałowa 16"),                # merged with the Arteka fair: its address (Kiermasz Świąteczny 2026-11-12)
    ("Rynek w Tarnowie", "Rynek"),         # Świąteczne Miasteczko
    ("Tarnów Rynek", "Rynek"),             # Tarnowska Wigilia
    ("tarnowski Rynek", "ul. Staszica 3, 33-100 Tarnów"),  # Sylwester, a club's address on Facebook
])
def test_rynek_named_with_the_town(loc, address):
    v = match_venue(ev(loc, address=address))
    assert v is not None and v.key == "rynek", loc


@pytest.mark.parametrize("loc,town", [
    ("Hala Widowiskowo-Sportowa Mielec, Solskiego 1", "Mielec"),     # another town, a street named after Solski
    ("hala Miejskiego Domu Sportu, ul. Traugutta 5A, Tarnów", "Tarnów"),  # same street as CSM and the Arena
    ("Dział dla Dzieci i Młodzieży, ul. Staszica 6, Tarnów", "Tarnów"),   # next door to Kino Marzenie
    ("Maranto Vibe, ul.Wałowa 26, Tarnów", "Tarnów"),                    # across the street from MCA
    ("Sala Lustrzana, Zamek w Nowym Wiśniczu", "Nowy Wiśnicz"),          # a mirror hall in another town
    ("Kawiarnia, ul. Wałowa 1, Tarnów", "Tarnów"),                       # another house on Wałowa
    ("Park Strzelecki, Amfiteatr - MOSiR Nowy Sącz, ulica Ogrodowa 27", "Nowy Sącz"),  # a park of the same name
    ("Galeria Bema20, ul. Bema 20, Tarnów", "Tarnów"),                   # a gallery on Bem street, not the mausoleum
    ("Muzeum Ziemi Tarnowskiej, Tarnów", "Tarnów"),                      # the museum, but which of its buildings?
    ("Pasaż Odkryć, Rynek 4, Tarnów", "Tarnów"),                         # another house on the square
    ("Tarnowskie Centrum Kultury, ul. Szeroka 3, Tarnów", "Tarnów"),     # a TCK event at another address
    ("Stary Sącz - miasteczko z klimatem, Rynek 5, Stary Sącz", "Stary Sącz"),
    ("Pub Przepraszam, Rynek 17, Tarnów", "Tarnów"),                    # another pub of the same name
    ("Krakowska 20, Tarnów", "Tarnów"),
    ("Najmniejsza Scena Świata, Rynek 9/5, Tarnów", "Tarnów"),
    ("Rynek 9, Tarnów", "Tarnów"),                                       # a house on the square
    ("Muzeum Diecezjalne, Pl. Katedralny 6, Tarnów", "Tarnów"),          # beside the cathedral, not in it
    ("Galeria Sztuki Miejskiego Ośrodka w Dębicy, Akademicka 8, Dębica", "Dębica"),
    ("Rynek w Gorlicach, Gorlice", "Gorlice"),
    ("Muzeum Armii Krajowej, ul. Wita Stwosza 12, Kraków", "Kraków"),       # a memory museum in another town
    ("ul. Mościckiego 27, Tarnów", "Tarnów"),                             # the number without the letter
    ("Gabinet Weterynaryjny, ul. Mościckiego 27A, Tarnów", "Tarnów"),     # the vet next door shares 27A
    ("Hotel Kantoria, ul. Piłsudskiego 28A, Tarnów", "Tarnów"),          # the hotel by the pond, another building
    ("Synagoga Stowarzyszenia „Chaduschim”, ul. Krakowska 4, Tarnów", "Tarnów"),  # another synagogue, not the Bimah
    ("Galeria Aniołowo, ul. Żydowska 2, Tarnów", "Tarnów"),              # a gallery on the same street
    ("Klub Książki, ul. Krzyska 116, Tarnów", "Tarnów"),                 # „Książki”, not the Książek family's villa
    ("Park Wodny, ul. Piłsudskiego 30, Tarnów", "Tarnów"),               # the aquapark next to Kantoria
    ("Banie Mazurskie, ul. Rynek 1", "Banie Mazurskie"),                 # a village named Banie
])
def test_other_buildings_are_not_the_venue(loc, town):
    assert match_venue(ev(loc, town=town)) is None, loc


def test_coordinates_alone_only_for_standalone_buildings():
    csm = BY_KEY["csm"]
    # "Tarnów" with the CSM's coordinates: the source geocoded the building, no address given.
    assert match_venue(ev("Tarnów", lat=csm.lat + 0.0002, lon=csm.lon)).key == "csm"
    # The old town is too dense: next to the Ratusz is not the Ratusz.
    r = BY_KEY["rynek"]
    assert match_venue(ev("Tarnów", lat=r.lat, lon=r.lon)) is None
    # An address of another building wins over being near.
    assert match_venue(ev("ul. Traugutta 5A, Tarnów", lat=csm.lat, lon=csm.lon)) is None
    # A street without a number, geocoded near the station, is that street.
    d = BY_KEY["dworzec"]
    assert match_venue(ev("Tarnów, ul. Wałowa", lat=d.lat + 0.0002, lon=d.lon)) is None


def test_matched_event_takes_the_venue_coordinates():
    e = ev("Osiedlowy Dom Kultury ul. Westerplatte 8 a, Tarnów", lat=50.0121, lon=20.98584)  # geocoded to the centre
    assert assign_venues([e]) == 1
    assert e.venue == "odk-westerplatte" and (e.lat, e.lon) == (BY_KEY["odk-westerplatte"].lat, BY_KEY["odk-westerplatte"].lon)


def test_addresses():
    assert addresses(norm("ul. Westerplatte 8 a, 33-100 Tarnów")) >= {("westerplatte", "8a")}
    assert ("rynek", "9") not in addresses(norm("Rynek 9/5"))


def test_event_page_shows_the_place_box_and_venue_page_lists_it(tmp_path):
    from datetime import timedelta
    from tarnow_events.seo import write_seo
    a = ev("Teatr im. Ludwika Solskiego, ul. Mickiewicza 4, Tarnów")
    a.title, a.uid, a.categories, a.venue = "Kopciuszek", "u1abcdef@x", ["teatr"], "teatr"
    b = ev("Klub Pod Gwiazdami, ul. Dąbrowskiego 7, Tarnów", lat=50.012, lon=20.99)
    b.title, b.uid, b.categories = "Jazz", "u2abcdef@x", ["koncerty"]
    pages = write_seo(tmp_path, "https://example.pl", [a, b], T - timedelta(days=1))
    page_a = (tmp_path / pages[a.uid] / "index.html").read_text()
    assert 'class="pbox"' in page_a and 'src="/miejsca/teatr.svg"' in page_a and 'href="/miejsce/teatr/"' in page_a
    assert "Wszystkie wydarzenia tutaj (1)" in page_a and "/mapy/google.svg" in page_a and 'class="wbox"' in page_a
    assert page_a.index('class="wbox"') < page_a.index('class="pbox"') < page_a.index('class="actions"')  # under the title
    page_b = (tmp_path / pages[b.uid] / "index.html").read_text()
    # No drawing of its own: the drawing of its kind (a club), the map buttons, no venue page.
    assert 'src="/miejsca/rodzaj/gastro.svg"' in page_b and 'class="mpills"' in page_b and 'href="/miejsce/' not in page_b
    assert 'class="vwm"' not in page_b  # list cards carry no grey building; the place box shows it in colour
    venue = (tmp_path / "miejsce" / "teatr" / "index.html").read_text()
    assert "Kopciuszek" in venue and f'href="/{pages[a.uid]}"' in venue and "Jazz" not in venue


def test_scenes_have_a_watermark_without_background():
    from tarnow_events.venues import watermark
    assert watermark("kantoria") == "miejsca/znak/kantoria.svg"   # a scene edge to edge: its version without background
    assert watermark("teatr") == "miejsca/teatr.svg"              # a building: the drawing itself
