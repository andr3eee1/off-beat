"""What a song costs for a brief, who gets the money, and a draft licence.

    uv run python -m offbeat_api.quote track_01 "30s TV spot for a beer brand, Romania"

    fee = BASE_EUR[tier] x territory x media x term x length x exclusive

The numbers below are a demo price list made up for this project, not market rates.
Change them here and nowhere else.

Half of the fee goes to the owner of the recording (master) and half to the publishing
side, divided by the writers' and publishers' shares in catalogue.json.
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import ROUND_HALF_UP, Decimal

from . import brief as briefs
from . import catalogue as catalogues
from . import copywriting
from .catalogue import Track

# -- the price list ----------------------------------------------------------------------

BASE_EUR = {"A": 3000, "B": 1500, "C": 800}

# Countries add up; Romania is 1. Worldwide is also the most any list of countries costs.
TERRITORY = {
    "RO": "1",
    "MD": "0.2",
    "US": "5",
    "DE": "2",
    "GB": "2",
    "FR": "1.8",
    "IT": "1.5",
    "ES": "1.5",
    "JP": "1.5",
    "CA": "1.5",
    "BR": "1.5",
    "PL": "1",
    "NL": "1",
    "AU": "1",
}
OTHER_COUNTRY = "0.5"
WORLDWIDE = "25"

# Media add up too: TV and online is 1.6.
MEDIA = {"tv": "1", "online": "0.6", "cinema": "0.5", "social": "0.4", "radio": "0.4"}

# (up to this many months, factor); every started year after that adds EXTRA_YEAR.
TERM = [(1, "0.3"), (3, "0.5"), (6, "0.75"), (12, "1"), (24, "1.6"), (36, "2.1")]
EXTRA_YEAR = "0.5"

LENGTH = {30: "1", 15: "0.8", 6: "0.6"}
EXCLUSIVE = "1.4"
MASTER_PERCENT = 50


# -- the quote ---------------------------------------------------------------------------


def quote(track: Track, brief: dict) -> dict:
    """The contract's `quote` for a song and a `parsed_brief`."""
    factors = {
        "territory": territory_factor(brief["territories"]),
        "media": sum(Decimal(MEDIA[m]) for m in set(brief["media"])),
        "term": term_factor(brief["months"]),
        "length": Decimal(LENGTH[brief["length"]]),
        "exclusive": Decimal(EXCLUSIVE if brief["exclusive"] else 1),
    }
    fee = Decimal(BASE_EUR[track.tier])
    for factor in factors.values():
        fee *= factor
    fee_eur = int(fee.quantize(Decimal(1), ROUND_HALF_UP))
    return {
        "fee_eur": fee_eur,
        "breakdown": {
            "base_eur": BASE_EUR[track.tier],
            **{name: number(factor) for name, factor in factors.items()},
        },
        "splits": splits(track, fee_eur),
    }


def number(value: Decimal) -> int | float:
    return int(value) if value == value.to_integral_value() else float(value)


def territory_factor(territories: list[str]) -> Decimal:
    most = Decimal(WORLDWIDE)
    if "WW" in territories:
        return most
    return min(most, sum(Decimal(TERRITORY.get(t, OTHER_COUNTRY)) for t in set(territories)))


def term_factor(months: int) -> Decimal:
    for limit, factor in TERM:
        if months <= limit:
            return Decimal(factor)
    limit, factor = TERM[-1]
    extra_years = -(-(months - limit) // 12)
    return Decimal(factor) + extra_years * Decimal(EXTRA_YEAR)


def splits(track: Track, fee_eur: int) -> list[dict]:
    """Every party's part. Percents add up to exactly 100 and amounts to exactly the fee."""
    publishing = [("writer", s) for s in track.writers] + [
        ("publisher", s) for s in track.publishers
    ]
    parties = [("master", track.master), *((role, s.name) for role, s in publishing)]
    shares = [Decimal(str(s.share)) for _, s in publishing]
    side = Decimal(100 - MASTER_PERCENT)
    weights = [Decimal(MASTER_PERCENT), *(side * share / sum(shares) for share in shares)]
    percents = share_out(100 * 100, weights)
    cents = share_out(fee_eur * 100, weights)
    return [
        {"party": party, "role": role, "percent": percent / 100, "amount_eur": cent / 100}
        for (role, party), percent, cent in zip(parties, percents, cents, strict=True)
    ]


def share_out(total: int, weights: list[Decimal]) -> list[int]:
    """Divide whole units by weight. What rounding down leaves goes to the largest remainders."""
    exact = [total * w / sum(weights) for w in weights]
    out = [int(e) for e in exact]
    by_remainder = sorted(range(len(out)), key=lambda i: out[i] - exact[i])
    for i in by_remainder[: total - sum(out)]:
        out[i] += 1
    return out


# -- the licence -------------------------------------------------------------------------

MEDIA_NAMES = {"tv": "TV", "online": "online", "social": "social media"}


def licence_text(track: Track, brief: dict, price: dict) -> str:
    """A plain-text draft. The brand's name and the dates are left to fill in."""
    months = brief["months"]
    sells = f" ({brief['category']})" if brief["category"] else ""
    licensors = list(dict.fromkeys(s["party"] for s in price["splits"]))
    lines = [
        "DRAFT - not legal advice, not valid until signed by all parties",
        "",
        "SYNCHRONISATION LICENCE",
        "",
        f'Track: "{track.title}" by {track.artist}',
        f"Licensors: {', '.join(licensors)}",
        f"Licensee: [brand name]{sells}",
        "Use: one advertisement, with the track synchronised to its picture",
        f"Media: {', '.join(MEDIA_NAMES.get(m, m) for m in brief['media'])}",
        f"Territories: {briefs.territory_names(brief['territories'])}",
        f"Term: {months} month{'s' if months != 1 else ''} from [first use date]",
        f"Length: {brief['length']} seconds",
        f"Exclusive: {'yes' if brief['exclusive'] else 'no'}",
        f"Fee: EUR {price['fee_eur']:,}",
        "",
        "Fee splits:",
        *(
            f"- {s['party']} ({s['role']}): {s['percent']:g}% = EUR {s['amount_eur']:,.2f}"
            for s in price["splits"]
        ),
        "",
        "The licensee may use the track only in the advertisement, media, territories and "
        "term above. Any other use needs a new licence.",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="offbeat_api.quote", description="Quote and licence")
    parser.add_argument("track", help="id in catalogue.json")
    parser.add_argument("brief")
    parser.add_argument("--length", type=int, choices=briefs.LENGTHS, default=30)
    parser.add_argument("--catalogue", help="folder or JSON file, default STORAGE_DIR/catalogue")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(errors="replace")  # a Windows console may not have every letter
    copywriting.load_env()
    try:
        tracks = {t.id: t for t in catalogues.load(args.catalogue).tracks}
    except catalogues.CatalogueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.track not in tracks:
        print(f"error: no track {args.track}, there are: {', '.join(tracks)}", file=sys.stderr)
        return 1
    parsed = briefs.parse_brief(args.brief, args.length)
    price = quote(tracks[args.track], parsed)
    print(json.dumps(price, indent=2))
    print(licence_text(tracks[args.track], parsed, price))
    return 0


if __name__ == "__main__":
    sys.exit(main())
