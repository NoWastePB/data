
import gzip
import json
import urllib.request
import xml.etree.ElementTree as ET

from datetime import datetime, timezone
from pathlib import Path

URL = "https://www.open-epg.com/files/netherlands.xml.gz"
OUTPUT = Path("data/epg_nl.json")


def get_text(element):
    return (element.text or "").strip()


def parse_elements(parent):
    """Bewaar tekst en beschikbare metadata van XML-elementen."""
    result = {}

    for child in parent:
        item = {
            "value": get_text(child)
        }

        item.update(child.attrib)

        result.setdefault(child.tag, []).append(item)

    return result


def main():
    print("EPG downloaden...")

    request = urllib.request.Request(
        URL,
        headers={"User-Agent": "EPG-Data-Converter/1.0"}
    )

    with urllib.request.urlopen(request, timeout=120) as response:
        compressed = response.read()

    xml_data = gzip.decompress(compressed)

    print(f"XML gedownload: {len(xml_data)} bytes")

    root = ET.fromstring(xml_data)

    channels = []
    programmes = []

    for channel in root.findall("channel"):
        channels.append({
            "id": channel.get("id"),
            **parse_elements(channel)
        })

    for programme in root.findall("programme"):
        programmes.append({
            "channel": programme.get("channel"),
            "start": programme.get("start"),
            "stop": programme.get("stop"),
            **parse_elements(programme)
        })

    if not channels or not programmes:
        raise ValueError("EPG bevat geen geldige zenders of programma's.")

    data = {
        "metadata": {
            "source": URL,
            "generated_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "channel_count": len(channels),
            "programme_count": len(programmes)
        },
        "channels": channels,
        "programmes": programmes
    }

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    temp_file = OUTPUT.with_suffix(".tmp")

    with temp_file.open("w", encoding="utf-8") as file:
        json.dump(
            data,
            file,
            ensure_ascii=False,
            separators=(",", ":")
        )

    temp_file.replace(OUTPUT)

    print(f"Klaar! {len(channels)} zenders")
    print(f"Klaar! {len(programmes)} programma's")
    print(f"Opgeslagen: {OUTPUT}")


if __name__ == "__main__":
    main()
