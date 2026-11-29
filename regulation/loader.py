"""Read `dados/regulamento.md` one chapter at a time (Guarantee 4).

The regulation is never handed to a model as a whole: callers get the chapter titles or the
text of a single chapter.
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

REGULATION_PATH = Path(__file__).resolve().parents[1] / "dados" / "regulamento.md"

# "## Capítulo IV: Piscina" -> roman "IV", title "Piscina"
_CHAPTER_HEADING = re.compile(r"^## Capítulo (?P<roman>[IVXLC]+): (?P<title>.+)$", re.MULTILINE)


@dataclass(frozen=True)
class Chapter:
    number: int  # 1-based position, the value the tools exchange with the model
    roman: str
    title: str
    text: str  # heading + body, up to the next chapter


@lru_cache(maxsize=1)
def load_chapters() -> tuple[Chapter, ...]:
    content = REGULATION_PATH.read_text(encoding="utf-8")
    headings = list(_CHAPTER_HEADING.finditer(content))
    chapters = []
    for index, heading in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(content)
        chapters.append(
            Chapter(
                number=index + 1,
                roman=heading["roman"],
                title=heading["title"].strip(),
                text=content[heading.start() : end].strip(),
            )
        )
    return tuple(chapters)


def get_chapter(number: int) -> Chapter | None:
    chapters = load_chapters()
    return chapters[number - 1] if 1 <= number <= len(chapters) else None
