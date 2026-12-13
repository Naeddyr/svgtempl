import re
import unicodedata

from enum import Flag, auto

FORMATTING_CHARS_RE = re.compile(r"(\\.|\\$|\*|_|¤|\n)")


class Style(Flag):
    NONE = 0
    BOLD = auto()
    ITALIC = auto()
    ICON = auto()
    EMPTY = auto()  # Empty whitespace line


SOFT_HYPHEN = "\u00ad"


def parse_markup(
    text: str,
) -> list[tuple[Style, str]]:
    ret: list[tuple[Style, str]] = []
    state = Style.NONE
    prev_state = state

    current: list[str] = []
    put_icon = False
    icon = None

    for s in FORMATTING_CHARS_RE.split(text):
        # No need to modulo, because the splitters are all static and known
        if not s:
            continue
        elif s == "¤":
            if put_icon is True:
                put_icon = False
            else:
                put_icon = True
        elif put_icon is True:
            icon = s
        elif s.startswith("\\"):
            if len(s) == 1:
                pass
            elif s == "\\n":
                state = Style.NONE
                current.append("\n")
                # Empty line, second newline in "\n\n" or "\n\s*\n"
                if current == ["\n"]:
                    ret.append((Style.EMPTY, "".join(current)))
                    current.clear()
                else:
                    ret.append((state, "".join(current)))
                    current.clear()
            elif s == "\\-":
                current.append("\u00ad")
            else:
                current.append(s[1:])
        elif s == "*":
            state ^= Style.BOLD
        elif s == "_":
            state ^= Style.ITALIC
        elif s == "\n":
            state = Style.NONE
            current.append("\n")
        else:
            current.append(s)

        if prev_state != state or put_icon is True:
            if len(current) > 0:
                ret.append((prev_state, "".join(current)))
            if put_icon is True and icon is not None:
                ret.append((Style.ICON, icon))
                icon = None
            else:
                prev_state = state
            current.clear()

    if len(current) > 0:
        ret.append((state, "".join(current)))

    return ret


def is_combining(c: str) -> bool:
    assert len(c) == 1, "is_combining() takes only strings of length 1; {c=}"
    return unicodedata.category(c).startswith("M")
