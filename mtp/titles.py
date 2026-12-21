"""Rule-based meeting titles and filenames. No LLM; ambiguous cases are flagged low-confidence."""
import re
from collections import Counter

MIN_SHARE = 0.08  # a non-me speaker needs >= 8% of the words to count as a participant


def title_from_filename(name: str) -> str | None:
    """'Jane Doe 20260918-0315.md' -> 'Jane Doe'. Generic teams-transcript names -> None."""
    stem = re.sub(r"\.(md|txt)$", "", name)
    if stem.lower().startswith("teams-transcript"):
        return None
    stem = re.sub(r"[\s_-]*\d{8}-\d{4}\s*$", "", stem)
    return re.sub(r"\s+", " ", stem).strip(" -_") or None


def display_names(all_people: list) -> dict:
    """name -> short display name: first name, or 'First Last' where first names collide."""
    firsts = Counter(p["first"] for p in all_people if not p["is_me"])
    return {p["name"]: (p["name"] if firsts[p["first"]] > 1 else p["first"]) for p in all_people}


def make_title(filename: str, speakers: list, total_words: int, display: dict) -> tuple:
    """speakers: [(name, words, is_me)] sorted by words desc. Returns (title, source, confidence)."""
    fn = title_from_filename(filename)
    if fn:
        return fn, "filename", "high"

    me_spoke = any(is_me for _, _, is_me in speakers)
    others = [(n, w) for n, w, is_me in speakers if not is_me and total_words and w / total_words >= MIN_SHARE]

    if not others:
        return "Unattributed", "rule", "low"
    if len(others) == 1:
        return f"{others[0][0]} 1on1", "rule", "high" if me_spoke else "medium"
    if len(others) <= 3:
        names = [display[n] for n, _ in others]
        return f"{', '.join(names[:-1])} & {names[-1]}", "rule", "medium"
    top = [display[n] for n, _ in others[:3]]
    return f"Group ({', '.join(top)} +{len(others) - 3})", "rule", "low"


def slugify(title: str) -> str:
    s = title.replace("&", "and").replace("+", "plus")
    s = re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")
    return s[:60].rstrip("-") or "Meeting"


def make_filename(meeting_date: str, captured_at: str, title: str, ext: str) -> str:
    hm = captured_at[11:16].replace(":", "") if captured_at else "0000"
    return f"{meeting_date}_{hm}_{slugify(title)}{ext}"
