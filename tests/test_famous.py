"""Who counts as famous, and whether the photograph is of them. Wikidata is played by a few entries; no network."""

from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
import pytest

from src.cases.famous import LANGUAGES, FamousPerson, LookupFailed, NotFamous, look_up, recognise
from src.vision.face_detector import Face
from src.vision.preprocess import DownloadError

THIS_YEAR = datetime.now(timezone.utc).year


def said(value, rank="normal"):
    return {"rank": rank, "mainsnak": {"datavalue": {"value": value}}}


def entity(i, *, born=1950, died=None, languages=30, pictures=("A b.jpg",), kind="Q5", precision=11, **more):
    claims = {"P31": [said({"id": kind})], "P18": [said(p) for p in pictures]}
    if born:
        claims["P569"] = [said({"time": f"+{born}-06-01T00:00:00Z", "precision": precision})]
    if died:
        claims["P570"] = [said({"time": f"+{died}-06-01T00:00:00Z", "precision": 11})]
    links = {f"l{n}wiki": {"title": "X"} for n in range(languages - 1)} | {"enwiki": {"title": "Some One"}}
    return {
        "id": f"Q{i}",
        "claims": claims,
        "sitelinks": links,
        "labels": {"en": {"value": "Some One"}},
        "descriptions": {"en": {"value": "actor"}},
        **more,
    }


def wikidata(*entities):
    def ask(params):
        if params["action"] == "wbsearchentities":
            return {"search": [{"id": e["id"]} for e in entities]}
        return {"entities": {e["id"]: e for e in entities}}

    return ask


class TestWhoIsFamous:
    def test_a_star(self):
        (person,) = look_up("  some   one ", ask=wikidata(entity(1)))
        assert (person.id, person.name, person.languages) == ("Q1", "Some One", 30)
        assert person.article == "https://en.wikipedia.org/wiki/Some_One"
        assert person.pictures == ("https://commons.wikimedia.org/wiki/Special:FilePath/A_b.jpg?width=960",)

    def test_several_people_can_share_a_name_and_things_are_not_people(self):
        found = look_up("one", ask=wikidata(entity(1, kind="Q515"), entity(2), entity(3)))
        assert [p.id for p in found] == ["Q2", "Q3"]

    def test_the_preferred_picture_is_tried_first_and_a_withdrawn_one_never(self):
        e = entity(1, pictures=("old.jpg",))
        e["claims"]["P18"] += [said("withdrawn.jpg", "deprecated"), said("best.jpg", "preferred")]
        assert [p.split("/")[-1] for p in look_up("one", ask=wikidata(e))[0].pictures] == [
            "best.jpg?width=960",
            "old.jpg?width=960",
        ]

    @pytest.mark.parametrize(
        "who, why",
        [
            (entity(1, languages=LANGUAGES - 1), "fewer than"),
            (entity(1, born=THIS_YEAR - 17), "under 18"),
            (entity(1, born=THIS_YEAR - 18), "under 18"),  # the birthday may still be to come
            (entity(1, born=None), "under 18"),
            (entity(1, born=1950, precision=7), "under 18"),  # "some time in the 20th century"
            (entity(1, pictures=()), "no photo"),
            (entity(1, kind="Q515"), "no person"),
        ],
    )
    def test_not_famous_enough_or_not_old_enough(self, who, why):
        with pytest.raises(NotFamous, match=why):
            look_up("some one", ask=wikidata(who))

    def test_the_dead_need_no_birthday(self):
        assert look_up("some one", ask=wikidata(entity(1, born=None, died=1890)))

    def test_commons_is_not_a_wikipedia(self):
        e = entity(1, languages=2)
        e["sitelinks"] |= {k: {"title": "X"} for k in ("commonswiki", "specieswiki", "enwikiquote", "metawiki")}
        with pytest.raises(NotFamous, match="fewer than"):
            look_up("some one", ask=wikidata(e))

    @pytest.mark.parametrize("name", ["", " ", "x", "y" * 81])
    def test_a_name_is_needed(self, name):
        with pytest.raises(NotFamous, match="Type the name"):
            look_up(name, ask=wikidata())

    def test_nobody(self):
        with pytest.raises(NotFamous, match="knows nobody"):
            look_up("asdf", ask=wikidata())


class Eyes:
    """Reads a similarity to the face on file out of the picture. Graded like the ArcFace engine."""

    name = "onnx-arcface-r50"

    def analyze(self, picture):
        s = float(picture[0, 0, 0]) / 100
        if s > 1:
            return []
        return [Face((5, 5, 30, 40), 0.9, [(10, 10)] * 5, embedding=np.array([s, np.sqrt(1 - s * s), 0], np.float32))]


FACE = np.array([1, 0, 0], np.float32)


def run(scores, **options):
    """Compare the face on file with one famous person whose pictures score *scores*."""
    person = FamousPerson("Q1", "Some One", "", "", 30, tuple(str(s) for s in scores))

    def fetch(url):
        if url == "gone":
            raise DownloadError("HTTP 404")
        return b"", np.full((60, 60, 3), int(url), np.uint8)

    return recognise(Eyes(), FACE, "some one", possible=0.2207, people=lambda _name: [person], fetch=fetch, **options)


class TestWhetherItIsThem:
    def test_the_right_face(self):
        found = run([61])
        assert found.person.id == "Q1" and found.score == pytest.approx(0.61, abs=0.01) and found.tried == 1

    def test_one_good_picture_among_others_is_enough(self):
        assert run(["gone", 200, 3, 55]).tried == 2

    def test_a_famous_name_under_a_strangers_photo(self):
        with pytest.raises(NotFamous, match="does not look like Some One.*2 pictures"):
            run([4, 12])

    def test_trying_many_names_does_not_get_easier(self):
        """0.24 passes as the first picture. After a hundred tries some stranger would have scored that."""
        assert run([24]).score
        with pytest.raises(NotFamous):
            run([24], tried=100)

    def test_every_measured_picture_is_counted(self):
        seen = []
        with pytest.raises(NotFamous):
            run(["gone", 200, 3, 4], count=lambda: seen.append(1))
        assert len(seen) == 2

    @pytest.mark.parametrize("pictures", [["gone"], [200]])
    def test_nothing_measured_is_not_a_no(self, pictures):
        with pytest.raises(LookupFailed, match="opened and measured"):
            run(pictures)
