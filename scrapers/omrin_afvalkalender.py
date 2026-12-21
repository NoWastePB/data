"""Haalt de Omrin afvalkalender voor dit en volgend jaar op."""

import json
import os
import re
from collections import Counter
from datetime import date, datetime, timezone
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from pypdf import PdfReader


ZIPCODE = os.getenv("OMRIN_ZIPCODE", "9251 LZ")
HOUSE_NUMBER = os.getenv("OMRIN_HOUSENUMBER", "27")
ADDITION = os.getenv("OMRIN_ADDITION", "a")

# Gebruik OMRIN_YEAR als deze expliciet is ingesteld.
# Anders wordt het huidige jaar in Nederlandse tijd gebruikt.
CURRENT_YEAR = int(
    os.getenv(
        "OMRIN_YEAR",
        datetime.now(ZoneInfo("Europe/Amsterdam")).year
    )
)

YEARS_TO_FETCH = [CURRENT_YEAR, CURRENT_YEAR + 1]

API_URL = "https://www.omrin.nl/api/CalendarPdf"
OUTPUT_FILE = Path("data/afvalkalender.json")

# json-key -> label in de pdf
CATEGORIES = {
    "sortibak": "Sortibak",
    "biobak": "Biobak",  # GFT
    "oud_papier": "Oud papier en karton",
    "chemisch_afval": "Chemisch afval",
}

MONTH_NAMES = [
    "januari", "februari", "maart", "april", "mei", "juni",
    "juli", "augustus", "september", "oktober", "november",
    "december",
]


class CalendarUnavailable(Exception):
    """De kalender is voor dit jaar nog niet beschikbaar bij Omrin."""


def download_pdf_text(year):
    """Downloadt de kalender en geeft de geëxtraheerde PDF-tekst terug."""

    response = requests.get(
        API_URL,
        params={
            "zipCode": ZIPCODE,
            "houseNumber": HOUSE_NUMBER,
            "addition": ADDITION,
            "year": year,
        },
        timeout=60,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; OmrinCalendarBot/1.0)"
        },
    )

    # Een 404 betekent dat de kalender voor dit jaar niet beschikbaar is.
    if response.status_code == 404:
        raise CalendarUnavailable(
            f"Omrin heeft nog geen kalender voor {year} beschikbaar."
        )

    response.raise_for_status()

    # Omrin moet een echte PDF teruggeven.
    if not response.content.startswith(b"%PDF"):
        raise CalendarUnavailable(
            f"Omrin heeft voor {year} geen PDF-kalender teruggegeven."
        )

    reader = PdfReader(BytesIO(response.content))

    text = "\n".join(
        page.extract_text() or ""
        for page in reader.pages
    )

    if not text.strip():
        raise RuntimeError(
            f"De PDF voor {year} bevat geen uitleesbare tekst."
        )

    return text, response.url


def day_tokens(text, label):
    """Zoekt dagnummers die direct achter een categorie staan."""

    match = re.search(
        re.escape(label) + r"\s+((?:\d{1,2}\*?\s+)+)",
        text
    )

    if not match:
        raise RuntimeError(
            f"Geen datums gevonden voor '{label}'."
        )

    return re.findall(
        r"(\d{1,2})(\*?)",
        match.group(1)
    )



def to_dates(tokens, label, year):
    """Bepaalt de juiste maand op basis van de volgorde en
    de gebruikelijke weekdag van de inzameldagen.

    Gewijzigde datums (*) mogen afwijken van de normale weekdag.
    """

    weekday_names = [
        "monday", "tuesday", "wednesday",
        "thursday", "friday", "saturday", "sunday"
    ]

    best_result = None
    best_score = None

    # Probeer iedere weekdag als gebruikelijke inzameldag.
    for expected_weekday in weekday_names:

        # maand -> (afwijkingen, som maanden, maandpad, vorige datum)
        states = {}

        for index, (day_text, star) in enumerate(tokens):
            day = int(day_text)
            changed = bool(star)
            new_states = {}

            for month in range(1, 13):
                try:
                    current_date = date(year, month, day)
                except ValueError:
                    continue

                mismatch = (
                    0 if changed
                    or current_date.strftime("%A").lower() == expected_weekday
                    else 1
                )

                if index == 0:
                    new_states[month] = (
                        mismatch,
                        month,
                        [month],
                        current_date,
                    )
                    continue

                for previous_month, state in states.items():
                    if month < previous_month:
                        continue

                    previous_mismatch, previous_sum, month_path, previous_date = state

                    if current_date <= previous_date:
                        continue

                    candidate = (
                        previous_mismatch + mismatch,
                        previous_sum + month,
                        month_path + [month],
                        current_date,
                    )

                    existing = new_states.get(month)

                    if existing is None or candidate[:2] < existing[:2]:
                        new_states[month] = candidate

            states = new_states

            if not states:
                raise RuntimeError(
                    f"{label}: datums kunnen niet chronologisch "
                    f"over de maanden worden verdeeld."
                )

        for state in states.values():
            score = (state[0], state[1])

            if best_score is None or score < best_score:
                best_score = score
                best_result = state[2]

    if best_result is None:
        raise RuntimeError(
            f"{label}: geen geldige maandindeling gevonden."
        )

    result = []

    for (day_text, star), month in zip(tokens, best_result):
        day = int(day_text)
        d = date(year, month, day)

        result.append({
            "date": d.isoformat(),
            "day": day,
            "month": month,
            "month_name": MONTH_NAMES[month - 1],
            "weekday": d.strftime("%A").lower(),
            "changed": bool(star),
        })

    return result


def validate(collections):
    """Controleert of de gevonden inzameldagen logisch zijn."""

    for key, items in collections.items():
        if not items:
            raise RuntimeError(
                f"Geen datums gevonden voor {key}."
            )

        normal = [
            item["weekday"]
            for item in items
            if not item["changed"]
        ]

        if not normal:
            raise RuntimeError(
                f"{key}: geen normale inzameldagen gevonden."
            )

        usual = Counter(normal).most_common(1)[0][0]

        for item in items:
            if (
                not item["changed"]
                and item["weekday"] != usual
            ):
                raise RuntimeError(
                    f"{key}: {item['date']} valt op "
                    f"{item['weekday']}, verwacht {usual}. "
                    f"Controleer de PDF-parsing."
                )


def parse(text, year):
    """Parse alle afvalcategorieën uit de PDF."""

    collections = {}

    for key, label in CATEGORIES.items():
        tokens = day_tokens(text, label)
        collections[key] = to_dates(tokens, key, year)

    validate(collections)

    return collections


def fetch_year(year):
    """Haalt één kalenderjaar op en valideert de gegevens."""

    print(f"\nKalender ophalen voor {year}...")

    text, source = download_pdf_text(year)
    collections = parse(text, year)

    year_data = {
        "source": source,
        "year": year,
        "collections": collections,
    }

    for key, items in collections.items():
        print(f"{key:<15} {len(items):>3} datums")

    print(f"Kalender {year} succesvol verwerkt.")

    return year_data


def save_json(years_data):
    """Slaat de kalenders op in JSON.

    De bestaande top-level structuur blijft behouden voor de
    Android-app. De kalender van het huidige jaar staat nog
    steeds onder 'collections'.

    Alle beschikbare jaren staan daarnaast onder 'years'.
    """

    current_year_data = years_data[str(CURRENT_YEAR)]

    output = {
        "source": current_year_data["source"],
        "year": CURRENT_YEAR,
        "address": {
            "zipcode": ZIPCODE,
            "house_number": HOUSE_NUMBER,
            "addition": ADDITION,
        },
        "updated_at": datetime.now(timezone.utc).isoformat(),

        # Bestaande structuur voor compatibiliteit met de app.
        "collections": current_year_data["collections"],

        # Nieuwe structuur voor meerdere kalenderjaren.
        "years": years_data,
    }

    OUTPUT_FILE.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    OUTPUT_FILE.write_text(
        json.dumps(
            output,
            ensure_ascii=False,
            indent=2
        ) + "\n",
        encoding="utf-8"
    )

    print(f"\nOpgeslagen: {OUTPUT_FILE}")


def main():
    years_data = {}

    for year in YEARS_TO_FETCH:
        try:
            year_data = fetch_year(year)

            years_data[str(year)] = year_data

        except CalendarUnavailable as exc:
            if year == CURRENT_YEAR:
                # Zonder de huidige kalender is de update niet geldig.
                raise RuntimeError(
                    f"De kalender voor het huidige jaar "
                    f"{CURRENT_YEAR} is niet beschikbaar."
                ) from exc

            # De volgende kalender mag nog ontbreken.
            print(
                f"WAARSCHUWING: {exc}\n"
                f"De workflow gaat verder zonder deze kalender."
            )

    # Het huidige jaar moet altijd aanwezig zijn.
    if str(CURRENT_YEAR) not in years_data:
        raise RuntimeError(
            f"Geen geldige kalender voor {CURRENT_YEAR} gevonden."
        )

    save_json(years_data)

    print("\nBeschikbare kalenderjaren:")

    for year in years_data:
        print(f"- {year}")

    print("\nAfvalkalender succesvol bijgewerkt.")


if __name__ == "__main__":
    main()
