import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from bank.audit import AUDIT_PATH

GUIDES_PATH = Path(__file__).resolve().parents[1] / "guides"
STOPWORDS = frozenset({
    "con", "del", "desde", "esta", "este", "fue", "las", "los", "para", "por",
    "que", "qué", "son", "una", "uno",
})


@dataclass(frozen=True)
class GuideSection:
    guide_id: str
    title: str
    case_ids: frozenset[str]
    keys: frozenset[str]
    text: str

    @property
    def citation(self):
        return f"[{self.guide_id} §{self.title.casefold()}]"


def _terms(text):
    normalized = unicodedata.normalize("NFKD", text.casefold())
    simple = normalized.encode("ascii", errors="ignore").decode("ascii")
    return set(re.findall(r"[a-z0-9_]{3,}", simple)) - STOPWORDS


def _sections(directory):
    for path in sorted(Path(directory).glob("G-*.md")):
        content = path.read_text(encoding="utf-8")
        header, *parts = re.split(r"^## (.+)\n", content, flags=re.MULTILINE)
        case_line = re.search(r"^Caso:[ \t]*(.+)$", header, flags=re.MULTILINE)
        case_ids = frozenset(case_line.group(1).split()) if case_line else frozenset()
        for title, body in zip(parts[::2], parts[1::2]):
            key_line = re.search(r"^Claves:[ \t]*(.+)$", body, flags=re.MULTILINE)
            keys = frozenset(_terms(key_line.group(1))) if key_line else frozenset()
            text = (body[:key_line.start()] + body[key_line.end():]) if key_line else body
            yield GuideSection(path.stem, title.strip(), case_ids, keys, text.strip())


def read_events(path=AUDIT_PATH):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def retrieve_sections(events, question="", *, directory=GUIDES_PATH, limit=3):
    events = tuple(events)
    cases = {event["case_id"] for event in events if event.get("case_id")}
    event_keys = {
        event[field].casefold()
        for event in events
        for field in ("action", "reason_code")
        if isinstance(event.get(field), str)
    }
    query_terms = _terms(question)
    matches = []
    for section in _sections(directory):
        if cases and section.case_ids and cases.isdisjoint(section.case_ids):
            continue
        text_terms = _terms(f"{section.title} {section.text}") | section.keys
        score = 5 * len(event_keys & section.keys) + len(query_terms & text_terms)
        if score:
            matches.append((score, section))

    matches.sort(key=lambda item: (-item[0], item[1].guide_id, item[1].title))
    return [section for _, section in matches[:max(0, min(limit, 3))]]
