"""Lyrics safety scan: find words a brand cannot have in its ad (alcohol, drugs, explicit).

Works on the `lyrics` of an audio analysis (lines with start, end, text), in Romanian
and English. Matching ignores case and diacritics, so "Țuică", "tuica" and "ŢUICĂ" all
match. Lyrics only have line times, so `at_sec` is estimated from where the word sits
in its line.

    python -m offbeat_audio.lyricscan analysis.json
    python -m offbeat_audio.lyricscan analysis.json --exclude alcohol --exclude "sea salt"

The scan reports; it does not decide. Whether a hit blocks a track is up to the caller.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections.abc import Iterable, Sequence
from pathlib import Path

# Whole-word patterns, written without diacritics and in lower case. Romanian words that
# are also everyday words are left out on purpose: "vin" (I come), "beat" (English),
# "iarba" (grass), "shot", and stems that hit English words ("future", "curve").
CATEGORY_WORDS: dict[str, tuple[str, ...]] = {
    "alcohol": (
        # English
        r"alcohol\w*",
        r"beers?",
        r"wines?",
        r"vodka",
        r"whiske?y",
        r"tequila",
        r"rum",
        r"gin",
        r"champagne",
        r"liquor",
        r"booze\w*",
        r"drunk(en)?",
        r"tipsy",
        r"hangover",
        r"cocktails?",
        # Romanian
        r"alcool\w*",
        r"bere",
        r"berea",
        r"berii",
        r"beri",
        r"(?:cu|de|un|sticla)\s+vin",  # "vin" alone is usually "I come"
        r"vinul",
        r"vinului",
        r"vinuri(le|lor)?",
        r"tuica",
        r"tuicii",
        r"palinca",
        r"rachiu",
        r"votca",
        r"sampani(e|a|ei)",
        r"coniac\w*",
        r"lichior\w*",
        r"betie",
        r"betiv\w*",
        r"mahmur\w*",
        r"pahar(ul|e|ele|ului)?",
        r"bea",
        r"beau",
        r"bem",
        r"beti",
        r"bau",
        r"baut\w*",
        r"bautur\w*",
    ),
    "drugs": (
        # English
        r"drugs?",
        r"cocaine",
        r"coke",
        r"weed",
        r"marijuana",
        r"cannabis",
        r"heroin",
        r"meth",
        r"mdma",
        r"ecstasy",
        r"pills",
        r"stoned",
        r"xanax",
        r"overdos\w*",
        r"spliff",
        # Romanian
        r"drog(uri|urile|urilor)?",
        r"drogat\w*",
        r"cocain\w*",
        r"canabis",
        r"heroin\w*",
        r"pastile",
    ),
    "explicit": (
        # English
        r"\w*fuck\w*",
        r"shit\w*",
        r"bitch\w*",
        r"cunt\w*",
        r"dick",
        r"pussy",
        r"whores?",
        r"sluts?",
        r"asshole\w*",
        r"nigga\w*",
        # Romanian
        r"pula",
        r"pizd\w*",
        r"muie",
        r"fut",
        r"futu",
        r"fute\w*",
        r"futut\w*",
        r"futai\w*",
        r"curva",
        r"curvei",
        r"curvele",
        r"curvelor",
        r"curvar\w*",
        r"cacat\w*",
        r"coaie",
        r"bulangi\w*",
    ),
}
CATEGORIES = tuple(CATEGORY_WORDS)

# How a brief may name a category, in English or Romanian (see `split_exclusions`).
CATEGORY_ALIASES: dict[str, str] = {
    "alcohol": "alcohol",
    "alcool": "alcohol",
    "drinking": "alcohol",
    "drink": "alcohol",
    "drinks": "alcohol",
    "bautura": "alcohol",
    "bauturi": "alcohol",
    "drugs": "drugs",
    "drug": "drugs",
    "droguri": "drugs",
    "drog": "drugs",
    "explicit": "explicit",
    "explicit language": "explicit",
    "profanity": "explicit",
    "swearing": "explicit",
    "swear words": "explicit",
    "injuraturi": "explicit",
    "limbaj explicit": "explicit",
    "vulgar": "explicit",
}


def normalize(text: str) -> str:
    """Lower case, no diacritics, same length as the NFC text (so offsets carry over)."""
    nfc = unicodedata.normalize("NFC", text)
    out = []
    for ch in nfc:
        base = "".join(c for c in unicodedata.normalize("NFD", ch) if not unicodedata.combining(c))
        low = base.lower()
        out.append(low if len(low) == 1 else (low[:1] or ch))
    return "".join(out)


def _word_regex(patterns: Iterable[str]) -> re.Pattern[str] | None:
    alts = [p for p in patterns if p]
    if not alts:
        return None
    return re.compile(r"(?<!\w)(?:" + "|".join(alts) + r")(?!\w)")


def split_exclusions(terms: Iterable[str]) -> tuple[list[str], list[str]]:
    """Split a brief's lyric exclusions into built-in categories and literal words.

    A term that names a category anywhere ("alcohol or drugs", "drug references") maps
    to those categories; any other term is a literal word or phrase.
    ["alcohol", "droguri", "sea salt"] -> (["alcohol", "drugs"], ["sea salt"])
    """
    cats: list[str] = []
    words: list[str] = []
    for term in terms:
        key = " ".join(normalize(term).split())
        if not key:
            continue
        found = [cat for alias, cat in CATEGORY_ALIASES.items() if _has_phrase(key, alias)]
        for cat in found:
            if cat not in cats:
                cats.append(cat)
        if not found and key not in words:
            words.append(key)
    return cats, words


def _has_phrase(text: str, phrase: str) -> bool:
    return re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text) is not None


def scan_lyrics(
    lyrics: Sequence[dict],
    words: Iterable[str] = (),
    categories: Iterable[str] | None = None,
) -> list[dict]:
    """Find unsafe words in timestamped lyrics.

    lyrics: [{start, end, text}] as in audio_analysis.
    words: extra words or phrases to flag (category "custom"); a trailing "*" matches
        any ending, so "sea*" also finds "seaside".
    categories: built-in categories to check; default all of CATEGORIES.

    Returns [{category, word, line, at_sec}] in time order. `word` is the text as sung,
    `line` the whole lyric line, `at_sec` the estimated time of the word.
    """
    cats = CATEGORIES if categories is None else tuple(categories)
    unknown = [c for c in cats if c not in CATEGORY_WORDS]
    if unknown:
        raise ValueError(f"unknown categories {unknown}, expected some of {list(CATEGORIES)}")

    checks: list[tuple[str, re.Pattern[str]]] = []
    for cat in cats:
        rx = _word_regex(CATEGORY_WORDS[cat])
        if rx:
            checks.append((cat, rx))
    custom = []
    for w in words:
        key = " ".join(normalize(w).split())
        if not key:
            continue
        star = key.endswith("*")
        key = key.rstrip("*").strip()
        if key:
            custom.append(r"\s+".join(map(re.escape, key.split())) + (r"\w*" if star else ""))
    rx_custom = _word_regex(custom)
    if rx_custom:
        checks.append(("custom", rx_custom))

    hits: list[dict] = []
    for line in lyrics:
        text = unicodedata.normalize("NFC", str(line.get("text", "")))
        if not text.strip():
            continue
        norm = normalize(text)
        start = float(line.get("start", 0.0))
        end = max(start, float(line.get("end", start)))
        taken: list[tuple[int, int]] = []
        for cat, rx in checks:
            for m in rx.finditer(norm):
                if any(m.start() < e and s < m.end() for s, e in taken):
                    continue  # one hit per word, the first category wins
                taken.append(m.span())
                word = text[m.start() : m.end()] if len(norm) == len(text) else m.group(0)
                mid = (m.start() + m.end()) / 2 / max(len(norm), 1)
                hits.append(
                    {
                        "category": cat,
                        "word": word,
                        "line": text,
                        "at_sec": round(start + (end - start) * mid, 2),
                    }
                )
    hits.sort(key=lambda h: h["at_sec"])
    return hits


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="offbeat_audio.lyricscan",
        description="Flag alcohol, drugs, explicit language and custom words in the lyrics "
        "of an audio analysis JSON. Prints the hits as JSON.",
    )
    parser.add_argument("analysis", type=Path, help="audio_analysis JSON")
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="TERM",
        help="what the lyrics must not contain, as in a brief: a category name "
        "(alcohol, drugs, explicit, alcool, droguri, ...) or any word or phrase. "
        "Repeat for more. Without it, all categories are checked.",
    )
    args = parser.parse_args(argv)
    if not args.analysis.is_file():
        parser.error(f"analysis file not found: {args.analysis}")
    analysis = json.loads(args.analysis.read_text(encoding="utf-8"))

    if args.exclude:
        cats, words = split_exclusions(args.exclude)
        hits = scan_lyrics(analysis.get("lyrics", []), words=words, categories=cats)
    else:
        hits = scan_lyrics(analysis.get("lyrics", []))

    sys.stdout.write(json.dumps(hits, indent=2, ensure_ascii=False) + "\n")
    print(
        f"{args.analysis.name}: {len(hits)} hit(s) in {len(analysis.get('lyrics', []))} lines",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
