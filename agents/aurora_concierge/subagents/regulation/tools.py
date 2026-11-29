"""Regulation tools: titles first, then one chapter at a time (Guarantee 4)."""

from regulation.loader import get_chapter, load_chapters


def list_regulation_chapters() -> dict:
    """List the chapters of the Residencial Aurora internal regulation (titles only).

    Returns:
        Dict with "chapters": a list of {"number": <int>, "title": <chapter subject>}.
        Use the number with `read_regulation_chapter`.
    """
    return {"chapters": [{"number": c.number, "title": f"Capítulo {c.roman}: {c.title}"} for c in load_chapters()]}


def read_regulation_chapter(number: int) -> dict:
    """Read the full text of ONE chapter of the internal regulation.

    Args:
        number: Chapter number as returned by `list_regulation_chapters` (1 = Capítulo I).

    Returns:
        Dict with "title" and "text" of the chapter.
    """
    chapter = get_chapter(number)
    if chapter is None:
        raise ValueError(f"There is no chapter {number}. Call list_regulation_chapters to see the valid numbers.")
    return {"title": f"Capítulo {chapter.roman}: {chapter.title}", "text": chapter.text}
