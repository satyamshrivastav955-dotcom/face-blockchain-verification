"""
Is the person in this photograph famous? Asked of Wikidata, answered by comparing faces.

Every photo of a face on the web may be looked up for two kinds of people: the person at the camera
(:mod:`.presence`), and people whose face is public anyway. "Famous" is a rule here, not a feeling:

* Wikidata has an entry for a person with that name, with a photograph,
* Wikipedia has an article about them in at least :data:`LANGUAGES` languages,
* they are an adult, or no longer alive,
* and the face in the photograph is the face in Wikidata's pictures, at the strong line of :mod:`..verification.odds`.

The last one is what stops a famous name from being typed under a stranger's photograph. The line rises with every
picture tried, so typing many names until one fits does not get easier.

Only the name is sent. The pictures of the famous person come here, and the comparison happens here.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import numpy as np

from ..vision.face_detector import cosine_similarity, select_primary
from ..vision.preprocess import USER_AGENT, DownloadError, fetch_image
from ..verification.odds import lines_for

__all__ = ["LANGUAGES", "Famous", "FamousPerson", "LookupFailed", "NotFamous", "look_up", "recognise"]

API = "https://www.wikidata.org/w/api.php"
PICTURE = "https://commons.wikimedia.org/wiki/Special:FilePath/"
LANGUAGES = 5
ADULT = 18
PEOPLE = 3  # several people can share a name
PICTURES = 3  # of one person


class NotFamous(LookupError):
    """The search for every photo of this face may not run; the message is meant for the person at the desk."""


class LookupFailed(RuntimeError):
    """Wikidata could not be asked. That is not an answer about the person."""


@dataclass(frozen=True)
class FamousPerson:
    id: str
    name: str
    description: str
    article: str
    languages: int
    pictures: tuple[str, ...]


@dataclass(frozen=True)
class Famous:
    """A photograph whose face was recognised as this person's."""

    person: FamousPerson
    score: float
    tried: int  # pictures compared so far, this one included


def _ask(params: dict[str, str]) -> dict[str, Any]:
    import requests

    try:
        params = {**params, "format": "json", "formatversion": "2"}
        answer = requests.get(API, params=params, headers={"User-Agent": USER_AGENT}, timeout=20)
        if answer.status_code == 429:
            raise LookupFailed("Wikidata is getting too many questions from this address, so wait a minute")
        if answer.status_code != 200:
            raise LookupFailed(f"Wikidata answered HTTP {answer.status_code}")
        return answer.json()
    except (requests.RequestException, ValueError) as exc:
        raise LookupFailed(f"Wikidata could not be reached ({type(exc).__name__})") from exc


def _values(entity: dict[str, Any], claim: str) -> list[Any]:
    """The values of one statement, the preferred ones first."""
    said = [c for c in (entity.get("claims") or {}).get(claim, []) if c.get("rank") != "deprecated"]
    said.sort(key=lambda c: c.get("rank") != "preferred")
    return [v for c in said if (v := ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")) is not None]


def _grown_up(entity: dict[str, Any], this_year: int) -> bool:
    """Dead, or born so many years ago that they are an adult whatever the month. Unknown counts as no."""
    if _values(entity, "P570"):
        return True
    born = [v for v in _values(entity, "P569") if int(v.get("precision", 0)) >= 9]
    return bool(born) and all(this_year - int(v["time"][:5]) > ADULT for v in born)


def look_up(name: str, *, ask: Callable[[dict[str, str]], dict[str, Any]] = _ask) -> list[FamousPerson]:
    """The famous people with this name, the likeliest first. Raises :class:`NotFamous` when there is none."""
    name = " ".join(name.split())
    if not 2 <= len(name) <= 80:
        raise NotFamous("Type the name of the person in the photo.")
    hits = ask({"action": "wbsearchentities", "search": name, "language": "en", "type": "item", "limit": "10"})
    ids = [h["id"] for h in hits.get("search", [])]
    if not ids:
        raise NotFamous(f"Wikidata knows nobody called {name}. Check the spelling.")
    entities = ask(
        {
            "action": "wbgetentities",
            "ids": "|".join(ids),
            "props": "labels|descriptions|claims|sitelinks",
            "languages": "en",
            "languagefallback": "1",
        }
    ).get("entities", {})
    people = [e for i in ids if (e := entities.get(i)) and any(v.get("id") == "Q5" for v in _values(e, "P31"))]
    if not people:
        raise NotFamous(f"Wikidata knows no person called {name}. Check the spelling.")
    year = datetime.now(timezone.utc).year
    out, young, bare = [], False, False
    for entity in people:
        # Wikipedias end in "wiki" too, but so do Commons and Wikispecies, and a page there makes nobody famous.
        links = {
            k: v
            for k, v in (entity.get("sitelinks") or {}).items()
            if k.endswith("wiki") and k not in ("commonswiki", "specieswiki", "metawiki", "simplewiki")
        }
        if len(links) < LANGUAGES:
            continue
        if not _grown_up(entity, year):
            young = True
            continue
        pictures = [f"{PICTURE}{quote(v.replace(' ', '_'))}?width=960" for v in _values(entity, "P18")]
        if not pictures:
            bare = True
            continue
        label = ((entity.get("labels") or {}).get("en") or {}).get("value") or name
        title = links.get("enwiki", {}).get("title", "")
        out.append(
            FamousPerson(
                id=entity["id"],
                name=label,
                description=((entity.get("descriptions") or {}).get("en") or {}).get("value", ""),
                article=f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"
                if title
                else f"https://www.wikidata.org/wiki/{entity['id']}",
                languages=len(links),
                pictures=tuple(pictures[:PICTURES]),
            )
        )
    if out:
        return out[:PEOPLE]
    if young:
        raise NotFamous("This search does not run for anyone who is, or may be, under 18.")
    if bare:
        raise NotFamous(f"Wikidata has no photo of {name}, so there is nothing to compare your photo with.")
    raise NotFamous(
        f"{name} has a Wikipedia article in fewer than {LANGUAGES} languages. The search by face is for people whose "
        "face is public anyway. You can still look for copies of this photo."
    )


def recognise(
    engine: Any,
    embedding: np.ndarray,
    name: str,
    *,
    possible: float,
    tried: int = 0,
    people: Callable[[str], list[FamousPerson]] = look_up,
    fetch: Callable[[str], tuple[bytes, np.ndarray]] = fetch_image,
    count: Callable[[], None] = lambda: None,
) -> Famous:
    """The famous person of this name whose face is the one given, or :class:`NotFamous`.

    ``tried`` is how many pictures were compared with this photograph before; ``count`` is called for each new one.
    """
    found, measured, best = people(name), 0, -1.0
    for person in found:
        for url in person.pictures:
            try:
                picture = fetch(url)[1]
            except DownloadError:
                continue
            face, _ = select_primary([f for f in engine.analyze(picture) if f.embedding is not None], picture.shape)
            if face is None or face.embedding is None:
                continue
            measured += 1
            count()
            score = cosine_similarity(embedding, face.embedding)
            best = max(best, score)
            if score >= lines_for(engine, tried + measured, possible=possible).strong:
                return Famous(person, score, tried + measured)
    if not measured:
        raise LookupFailed(f"no picture of {found[0].name} could be opened and measured")
    raise NotFamous(
        f"This does not look like {found[0].name}: the face scores {max(best, 0):.2f} against "
        f"{'the picture' if measured == 1 else f'{measured} pictures'} Wikidata has. "
        "You can still look for copies of this photo."
    )
