"""The platforms FaceProof knows by name: how to recognise one, how to ask for it, and where to complain."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

__all__ = ["OTHER", "PLATFORMS", "SEARCHED_BY_NAME", "SOCIAL_DOMAINS", "Platform", "find_platform", "platform_name"]

OTHER = "Other websites"
_PINTEREST_ABROAD = re.compile(r"(?:[a-z-]+\.)?pinterest\.(?:[a-z]{2}|com?\.[a-z]{2})")


@dataclass(frozen=True)
class Platform:
    name: str
    domains: tuple[str, ...]
    help: str = ""  # the front door of its help centre: forms move, front doors do not
    social: bool = True
    asked: bool = False  # gets its own question when a famous person is looked for by name


PLATFORMS: tuple[Platform, ...] = (
    Platform("Instagram", ("instagram.com",), "https://help.instagram.com/", asked=True),
    Platform("Facebook", ("facebook.com", "fb.com"), "https://www.facebook.com/help/", asked=True),
    Platform("X", ("x.com", "twitter.com"), "https://help.x.com/", asked=True),
    Platform("YouTube", ("youtube.com", "youtu.be"), "https://support.google.com/youtube/", asked=True),
    Platform("TikTok", ("tiktok.com",), "https://support.tiktok.com/", asked=True),
    Platform("Reddit", ("reddit.com", "redd.it"), "https://support.reddithelp.com/", asked=True),
    Platform("LinkedIn", ("linkedin.com",), "https://www.linkedin.com/help/linkedin", asked=True),
    Platform("Pinterest", ("pinterest.com", "pinterest.co.uk", "pin.it"), "https://help.pinterest.com/", asked=True),
    Platform("Threads", ("threads.net", "threads.com"), "https://help.instagram.com/"),
    Platform("Snapchat", ("snapchat.com",), "https://help.snapchat.com/"),
    Platform("Tumblr", ("tumblr.com",)),
    Platform("Bluesky", ("bsky.app",)),
    Platform("Mastodon", ("mastodon.social",)),
    Platform("VK", ("vk.com",)),
    Platform("Weibo", ("weibo.com",)),
    Platform("Flickr", ("flickr.com",)),
    Platform("Wikipedia", ("wikipedia.org", "wikimedia.org"), social=False),
    Platform("IMDb", ("imdb.com",), social=False),
    Platform(
        "Picture agencies",
        ("gettyimages.com", "alamy.com", "shutterstock.com", "istockphoto.com", "depositphotos.com", "dreamstime.com"),
        social=False,
    ),
)

SEARCHED_BY_NAME = tuple(p for p in PLATFORMS if p.asked)

# Results on these are compared first, because a repost there is what people usually look for.
SOCIAL_DOMAINS: tuple[str, ...] = tuple(d for p in PLATFORMS if p.social for d in p.domains)


def _host(address: str) -> str:
    try:
        return (urlsplit(address).hostname or "").lower() if "//" in address else address.lower()
    except ValueError:
        return ""


def find_platform(address: str) -> Platform | None:
    """The platform a page address or a bare domain belongs to. Country domains such as pinterest.de count."""
    host = _host(address)
    for platform in PLATFORMS:
        if any(host == d or host.endswith("." + d) for d in platform.domains):
            return platform
    if _PINTEREST_ABROAD.fullmatch(host):
        return next(p for p in PLATFORMS if p.name == "Pinterest")
    return None


def platform_name(address: str) -> str:
    found = find_platform(address)
    return found.name if found else OTHER
