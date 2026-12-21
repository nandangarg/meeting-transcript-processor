"""Parse Teams transcript exports (.md and .txt) into cleaned utterances. No LLM."""
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

MD_HEADER = re.compile(r"^\*\*(.+?)\*\*\s+_\((\d{1,2}:\d{2}:\d{2})\)_\s*$")
TXT_HEADER = re.compile(r"^\[(\d{1,2}:\d{2}:\d{2})\]\s+(.*\S)\s*$")
CAPTURED = re.compile(r"_Captured (\d{2})/(\d{2})/(\d{4}), (\d{2}:\d{2}:\d{2})_")
FNAME_TS = re.compile(r"(\d{8})-(\d{4})")


@dataclass
class Utterance:
    speaker: str | None  # normalized name, None = unknown
    clock: str
    text: str
    words: list = field(default_factory=list, repr=False)


@dataclass
class Transcript:
    path: Path
    sha256: str
    captured_at: str | None  # ISO-ish "YYYY-MM-DD HH:MM:SS"
    utterances: list
    raw_utterances: int
    raw_words: int

    @property
    def clean_words(self):
        return sum(len(u.words) for u in self.utterances)

    @property
    def content_hash(self):
        h = hashlib.sha256()
        for u in self.utterances:
            h.update(f"{u.speaker}|{' '.join(u.words)}\n".encode())
        return h.hexdigest()


def words_of(text: str) -> list:
    return re.findall(r"[a-z0-9']+", text.lower())


def norm_speaker(raw: str) -> str | None:
    s = re.sub(r"\s+", " ", raw.strip())
    if not s or s.lower().startswith("unknown"):
        return None
    if "," in s:
        last, first = (p.strip() for p in s.split(",", 1))
        s = f"{first} {last}"
    elif re.fullmatch(r"[a-z]+(\.[a-z]+)+", s):  # john.smith
        s = " ".join(p.capitalize() for p in s.split("."))
    return s


def _parse_blocks(lines, header_fn):
    """header_fn(line) -> (raw_speaker, clock) | None. Returns list of (speaker, clock, text)."""
    blocks, cur = [], None
    for line in lines:
        h = header_fn(line)
        if h:
            if cur:
                blocks.append(cur)
            cur = [h[0], h[1], []]
        elif cur is not None and line.strip() and line.strip() != "---":
            cur[2].append(line.strip())
    if cur:
        blocks.append(cur)
    return [(s, c, " ".join(t)) for s, c, t in blocks if t]


def _md_header(line):
    m = MD_HEADER.match(line)
    return (m.group(1), m.group(2)) if m else None


def _txt_header(line):
    m = TXT_HEADER.match(line)
    return (m.group(2), m.group(1)) if m else None


def dedupe(utts: list) -> list:
    """Teams live captions re-emit a growing sentence several times. Collapse those.

    Compares each utterance to the latest one from the same speaker (within the last
    3 utterances): if one is a word-prefix of the other (ignoring the last 2 words,
    which captions often revise), keep the longer one at the earlier timestamp.
    """
    out = []
    for u in utts:
        w = u.words
        merged = False
        for i in range(len(out) - 1, max(len(out) - 4, -1), -1):
            p = out[i]
            if p.speaker != u.speaker:
                continue
            pw = p.words
            if len(pw) >= 3 and len(w) >= len(pw) and w[: max(len(pw) - 2, 1)] == pw[: max(len(pw) - 2, 1)]:
                out[i] = Utterance(u.speaker, p.clock, u.text, w)  # grew: keep longer text
                merged = True
            elif len(w) >= 3 and len(pw) > len(w) and pw[: max(len(w) - 2, 1)] == w[: max(len(w) - 2, 1)]:
                merged = True  # shorter re-emit of something we already have
            break  # only compare with the latest same-speaker utterance
        if not merged:
            out.append(u)
    return out


def parse_file(path: Path) -> Transcript:
    raw = path.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    lines = text.splitlines()

    captured = None
    m = CAPTURED.search(text[:300])
    if m:
        d, mo, y, t = m.groups()
        captured = f"{y}-{mo}-{d} {t}"
    else:
        m = FNAME_TS.search(path.name)
        if m:
            d, hm = m.groups()
            captured = f"{d[:4]}-{d[4:6]}-{d[6:]} {hm[:2]}:{hm[2:]}:00"

    header_fn = _md_header if path.suffix.lower() == ".md" else _txt_header
    blocks = _parse_blocks(lines, header_fn)
    utts = [Utterance(norm_speaker(s), c, t, words_of(t)) for s, c, t in blocks]
    raw_words = sum(len(u.words) for u in utts)
    return Transcript(
        path=path,
        sha256=hashlib.sha256(raw).hexdigest(),
        captured_at=captured,
        utterances=dedupe(utts),
        raw_utterances=len(utts),
        raw_words=raw_words,
    )
