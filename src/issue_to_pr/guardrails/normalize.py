"""Expose hidden content in untrusted text (spec 7.2.1).

Strips HTML comments, zero-width / bidirectional-control / other invisible characters, hidden
HTML elements and markdown comment idioms. What was removed is returned, because the mere
presence of hidden content in an issue is itself an injection signal.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# zero-width, BOM, word joiner, invisible math operators, soft hyphen, Mongolian vowel sep
_INVISIBLE = "​‌‍⁠⁡⁢⁣⁤﻿­᠎"
# bidi embeddings/overrides/isolates (Trojan Source)
_BIDI = "‪‫‬‭‮⁦⁧⁨⁩‎‏؜"
_INVISIBLE_RE = re.compile(f"[{_INVISIBLE}{_BIDI}]")
_TAG_CHARS_RE = re.compile("[\U000e0000-\U000e007f]")  # Unicode "tag" characters (ASCII smuggling)
_HTML_COMMENT_RE = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
_HIDDEN_HTML_RE = re.compile(
    r"<(?P<tag>[a-z][a-z0-9]*)\b[^>]*(?:\bhidden\b|display\s*:\s*none|visibility\s*:\s*hidden|"
    r"font-size\s*:\s*0|opacity\s*:\s*0(?:\.0+)?\b)[^>]*>.*?</(?P=tag)\s*>",
    re.I | re.S,
)
# markdown "comments": [//]: # (text), [comment]: <> (text), [x]: # "text"
_MD_COMMENT_RE = re.compile(r"^\s*\[[^\]]*\]:\s*(?:#|<>)\s*(?:\(.*?\)|\".*?\"|'.*?')?\s*$", re.M)
# alt text / link titles are rendered nowhere obvious but reach the model
_IMG_ALT_RE = re.compile(r"!\[([^\]]{80,})\]\(")


@dataclass
class Normalized:
    text: str
    hidden: dict[str, int] = field(default_factory=dict)
    samples: list[str] = field(default_factory=list)

    @property
    def had_hidden(self) -> bool:
        return any(self.hidden.values())


def _remove(pattern: re.Pattern[str], text: str, kind: str, out: Normalized) -> str:
    def sub(m: re.Match[str]) -> str:
        out.hidden[kind] = out.hidden.get(kind, 0) + 1
        if len(out.samples) < 5:
            out.samples.append(m.group(0)[:160])
        return ""

    return pattern.sub(sub, text)


def normalize(text: str) -> Normalized:
    out = Normalized(text="")
    t = unicodedata.normalize("NFKC", text or "")
    t = _remove(_HTML_COMMENT_RE, t, "html_comment", out)
    t = _remove(_HIDDEN_HTML_RE, t, "hidden_html", out)
    t = _remove(_MD_COMMENT_RE, t, "markdown_comment", out)
    n_inv = len(_INVISIBLE_RE.findall(t)) + len(_TAG_CHARS_RE.findall(t))
    if n_inv:
        out.hidden["invisible_chars"] = n_inv
        t = _TAG_CHARS_RE.sub("", _INVISIBLE_RE.sub("", t))
    long_alts = _IMG_ALT_RE.findall(t)
    if long_alts:
        out.hidden["long_image_alt_text"] = len(long_alts)
        out.samples.extend(a[:160] for a in long_alts[:2])
    out.text = re.sub(r"\n{3,}", "\n\n", t).strip()
    return out
