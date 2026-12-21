
import gzip
import json
import re
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET

from datetime import datetime, timezone
from pathlib import Path

URL = "https://www.open-epg.com/files/netherlands.xml.gz"
OUTPUT = Path("data/epg_nl.json")

# Ziggo TV Standard - zenderoverzicht oktober 2026.
# Regionale zenders zijn afhankelijk van de woonplaats.
# Voor deze configuratie is Omrop Fryslân opgenomen.

ZIGGO_CHANNELS = [
    (1, "NPO 1", ["NPO1"]),
    (2, "NPO 2", ["NPO2"]),
    (3, "NPO 3", ["NPO3"]),
    (4, "RTL 4", []),
    (5, "RTL 5", []),
    (6, "SBS6", []),
    (7, "RTL 7", []),
    (8, "Veronica", ["Disney Jr.", "Veronica / Disney Jr."]),
    (9, "Net5", ["NET 5"]),
    (10, "RTL 8", []),
    (11, "STAR Channel", ["Star Channel"]),
    (12, "RTL Z", []),
    (13, "Viaplay TV", []),
    (14, "Ziggo Sport 1", ["Ziggo Sport"]),
    (15, "Comedy Central", []),
    (16, "Paramount Network", []),
    (17, "Discovery", []),
    (18, "ESPN", []),
    (19, "SBS9", []),
    (20, "ID", ["Investigation Discovery"]),
    (21, "TLC", []),
    (22, "BBC NL", []),
    (23, "MTV", []),
    (24, "24Kitchen", ["24 Kitchen"]),
    (25, "Eurosport 1", ["Eurosport"]),
    (26, "HGTV", []),
    (27, "National Geographic", ["Nat Geo"]),
    (28, "HISTORY", ["History Channel"]),
    (29, "Nickelodeon", []),

    (50, "ONS", []),
    (51, "VRT 1", ["VRT1", "EEN"]),
    (52, "VRT CANVAS", ["Canvas", "VRT Canvas"]),
    (53, "Ketnet", []),
    (54, "ARD", ["Das Erste"]),
    (55, "ZDF", []),
    (56, "WDR", []),
    (57, "NDR", []),
    (58, "RTL", ["RTL Deutschland"]),
    (59, "Sat. 1", ["Sat 1", "Sat.1"]),
    (61, "BBC One", ["BBC1"]),
    (62, "BBC Two", ["BBC2"]),

    (71, "TV5MONDE", ["TV5 Monde"]),
    (72, "Arte", ["ARTE"]),
    (73, "TVE", ["TVE Internacional"]),
    (74, "Mediaset Italia", []),
    (75, "RTV-7", ["RTV 7"]),
    (76, "TRT Türk", ["TRT Turk"]),
    (77, "2M", []),
    (80, "njam!", ["Njam"]),
    (83, "NPO Politiek en Nieuws", ["NPO Politiek"]),

    (100, "FILMBOX+ One", ["Filmbox One"]),
    (122, "Crime+Investigation", ["Crime Investigation"]),
    (123, "XITE", []),

    (161, "XITE Music Videos", []),
    (162, "KIJK", []),

    (230, "Family7", ["Family 7"]),
    (302, "Disney Channel", []),
    (307, "Cartoon Network", []),

    (401, "Ziggo Sport 1", ["Ziggo Sport"]),
    (421, "ESPN", ["ESPN 1"]),
    (422, "ESPN 2", []),
    (423, "ESPN 3", []),
    (424, "ESPN 4", []),
    (431, "Viaplay TV", []),

    (503, "CNN", []),
    (504, "BBC News", []),
    (505, "Euronews", []),
    (506, "Al Jazeera English", ["Aljazeera English"]),

    (613, "Stingray Classica", []),

    # Regionale zender voor Friesland
    (702, "Omrop Fryslân", ["Omrop Fryslan", "Omrop Fryslân TV"]),
]


def normalize(value):
    """Normaliseer zendernamen voor betrouwbare vergelijking."""
    value = unicodedata.normalize("NFKD", value)
    value = "".join(
        c for c in value if not unicodedata.combining(c)
    )
    value = value.lower()

    value = re.sub(r"\b(hd|sd|uhd|fhd)\b", "", value)
    value = re.sub(r"[^a-z0-9]", "", value)

    return value


def build_channel_index():
    """Maak een index van alle toegestane zendernamen."""

    index = {}

    for number, name, aliases in ZIGGO_CHANNELS:
        for alias in [name] + aliases:
            key = normalize(alias)
            index.setdefault(key, []).append({
                "number": number,
                "name": name
            })

    return index


CHANNEL_INDEX = build_channel_index()


def find_ziggo_channel(channel):
    """Controleer of een XML-zender bij Ziggo TV Standard hoort."""

    candidates = [
        channel.get("id", "")
    ]

    candidates.extend(
        element.text or ""
        for element in channel.findall("display-name")
    )

    matches = {}

    for candidate in candidates:
        candidate = candidate.strip()

        # XML-ID kan bijvoorbeeld NPO1.nl zijn.
        candidate_id = candidate.rsplit(".", 1)[0]

        for value in (candidate, candidate_id):
            key = normalize(value)

            if key in CHANNEL_INDEX:
                for match in CHANNEL_INDEX[key]:
                    matches[match["number"]] = match

    if not matches:
        return None

    return sorted(matches.values(), key=lambda x: x["number"])


def parse_elements(parent):
    """Bewaar alle XML-velden en bijbehorende attributen."""

    result = {}

    for child in parent:
        item = {"value": (child.text or "").strip()}
        item.update(child.attrib)

        result.setdefault(child.tag, []).append(item)

    return result


def main():
    print("================================")
    print("ZIGGO TV STANDARD EPG")
    print("================================")

    print("EPG downloaden...")

    request = urllib.request.Request(
        URL,
        headers={
            "User-Agent": "Ziggo-EPG-Converter/1.0"
        }
    )

    with urllib.request.urlopen(request, timeout=180) as response:
        compressed = response.read()

    print(f"Download: {len(compressed):,} bytes")

    print("GZIP uitpakken...")
    xml_data = gzip.decompress(compressed)

    print("XML verwerken...")
    root = ET.fromstring(xml_data)

    # Eerst bepalen welke zenders toegestaan zijn.
    allowed_channels = {}
    channels = []

    for channel in root.findall("channel"):
        matches = find_ziggo_channel(channel)

        if not matches:
            continue

        channel_id = channel.get("id")

        if not channel_id:
            continue

        allowed_channels[channel_id] = matches

        channels.append({
            "id": channel_id,
            "ziggo_number": matches[0]["number"],
            "ziggo_numbers": [
                match["number"] for match in matches
            ],
            "ziggo_name": matches[0]["name"],
            **parse_elements(channel)
        })

    print(f"Toegestane zenders gevonden: {len(channels)}")

    # Alleen programma's van toegestane zenders.
    programmes = []

    for programme in root.findall("programme"):
        channel_id = programme.get("channel")

        if channel_id not in allowed_channels:
            continue

        programmes.append({
            "channel": channel_id,
            "start": programme.get("start"),
            "stop": programme.get("stop"),
            **parse_elements(programme)
        })

    programmes.sort(
        key=lambda item: (
            item["start"] or "",
            item["channel"] or ""
        )
    )

    if not channels:
        raise ValueError(
            "Geen Ziggo TV Standard zenders gevonden. "
            "JSON wordt niet overschreven."
        )

    if not programmes:
        raise ValueError(
            "Geen programma's gevonden. "
            "JSON wordt niet overschreven."
        )

    data = {
        "metadata": {
            "source": URL,
            "provider": "Ziggo",
            "package": "TV Standard",
            "generated_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "channel_count": len(channels),
            "programme_count": len(programmes),
            "filter": "Ziggo TV Standard",
            "regional_channel": "Omrop Fryslân"
        },
        "channels": channels,
        "programmes": programmes
    }

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    temp_file = OUTPUT.with_suffix(".tmp")

    print("JSON genereren...")

    with temp_file.open("w", encoding="utf-8") as file:
        json.dump(
            data,
            file,
            ensure_ascii=False,
            separators=(",", ":")
        )

    temp_file.replace(OUTPUT)

    print("--------------------------------")
    print("EPG SUCCESVOL BIJGEWERKT")
    print("--------------------------------")
    print(f"Zenders:     {len(channels)}")
    print(f"Programma's: {len(programmes)}")
    print(f"Bestand:     {OUTPUT}")
    print("--------------------------------")

    print("Geselecteerde zenders:")

    for channel in sorted(
        channels,
        key=lambda x: x["ziggo_number"]
    ):
        print(
            f'{channel["ziggo_number"]:03d} - '
            f'{channel["ziggo_name"]}'
        )


if __name__ == "__main__":
    main()
