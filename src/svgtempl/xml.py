import re
from collections import deque
from pathlib import Path
from typing import Generator, NamedTuple
from xml.dom.minidom import Document, DocumentFragment, Element, Text

from svgtempl.text import SOFT_HYPHEN
from svgtempl.units import get_length


CSSDict = dict[str, str]


class FontStyle(NamedTuple):
    bold: CSSDict
    italic: CSSDict
    bold_italic: CSSDict
    size: float | None


URL_FUNC_RE = re.compile(r"\burl\(([^)]+)\)")

UNIMPORTABLE_URL_STARTS = ("data:", "http://", "https://", "/")

ABSOLUTE_URL_STARTS = ("data:", "http://", "https://", "/", "file://", "#")


def get_styles(node: Element, card_conv: float) -> FontStyle:
    bold = None
    italic = None
    bold_italic = None

    main_style = get_css(node)

    if size_str := main_style.get("font-size", None):
        font_px_size = get_length(size_str)
    else:
        font_px_size = None

    # pick up specific styles already present
    for tspan in node.getElementsByTagName("tspan"):
        if bold and italic and bold_italic:
            break
        if not isinstance(tspan, Element):
            continue
        if tspan.tagName != "tspan":
            continue
        style = get_css(tspan)
        match (
            style.get("font-weight", "normal"),
            style.get("font-style", "normal"),
        ):
            case ("bold", "normal") if not bold:
                bold = style
            case ("normal", "italic") if not italic:
                italic = style
            case ("bold", "italic") if not bold_italic:
                bold_italic = style
    # defaults
    if not bold:
        bold = {"font-style": "normal", "font-weight": "bold"}
    if not italic:
        italic = {"font-style": "italic", "font-weight": "normal"}
    if not bold_italic:
        bold_italic = {"font-style": "italic", "font-weight": "bold"}

    return FontStyle(bold, italic, bold_italic, font_px_size)


def get_css(node: Element) -> CSSDict:
    css = node.getAttribute("style")
    if not css:
        return {}
    return css_to_dict(css)


def css_to_dict(css: str) -> CSSDict:
    ret = {}
    for pair in css.split(";"):
        k, v = pair.split(":")[0:2]
        ret[k.strip()] = v.strip()
    return ret


def get_id(node: Element) -> str:
    return node.getAttribute("id")


def set_css(node: Element, css_in: dict[str, str]) -> None:
    # Replace 'style' with new CSS
    pairs = []
    for k, v in css_in.items():
        pairs.append(f"{k}:{v}")
    node.setAttribute("style", ";".join(pairs))


def update_css(node: Element, css_update: dict[str, str]) -> None:
    # Update 'style' with changes
    css = get_css(node)
    for k, v in css_update.items():
        css[k] = v
    set_css(node, css)


def direct_ancestors(node: Element) -> Generator[Element, None, None]:
    n: Element | Document | DocumentFragment | None = node
    assert n is not None
    while isinstance((n := n.parentNode), Element):
        yield n


def set_id(node: Element, id: str) -> None:
    node.setAttribute("id", id)
    node.setIdAttribute("id")


def remove_child_nodes(node: Element) -> None:
    # This has bit me in the butt too much now...
    for child in list(node.childNodes):
        node.removeChild(child)


def get_text(
    node: Element | Document | Text,
) -> Generator[Text, None, None]:
    if isinstance(node, (Element, Document)):
        for child in node.childNodes:
            if not isinstance(child, (Element, Text)):
                continue
            yield from get_text(child)
    elif isinstance(node, Text):
        yield node
    else:
        return


def get_last_text_node(node: Element | Text) -> Text | None:
    if isinstance(node, Text):
        return node
    if not isinstance(node, Element):
        return None

    for child in reversed(node.childNodes):
        if not isinstance(child, (Element, Text)):
            continue
        if (ret := get_last_text_node(child)) is not None:
            return ret

    return None


def step_count_soft_hyphens_that_linebreak(doc: Document) -> deque[int]:
    countdowns: deque[int] = deque()
    current_count = 0

    for element in doc.getElementsByTagName("text"):
        for tspan in element.childNodes:
            # Direct child elements of `text` will now be, after
            # Inkscape has modified them, "rows", lines in the text;
            # this seems to hold true for single-line text els too.
            if not isinstance(tspan, Element):
                continue
            if not tspan.tagName == "tspan":
                continue

            for tnode in get_text(tspan):
                current_count += tnode.data.count(SOFT_HYPHEN)

            textnode = get_last_text_node(tspan)
            if textnode is None:
                continue
            if textnode.data.endswith(SOFT_HYPHEN):
                countdowns.append(current_count - 1)
                current_count = 0
    return countdowns


def remove_soft_hyphens_except_at_linebreak(
    doc: Document, countdowns: deque[int]
) -> Document:
    for element in doc.getElementsByTagName("text"):
        for textnode in get_text(element):
            if len(countdowns) == 0:
                textnode.data = textnode.data.replace(SOFT_HYPHEN, "")
                continue
            parts: list[str] = []
            splits = textnode.data.split(SOFT_HYPHEN)
            if len(splits) <= 1:
                continue
            for s in splits[:-1]:
                parts.append(s)
                if len(countdowns) == 0:
                    continue
                if countdowns[0] == 0:
                    parts.append(SOFT_HYPHEN)
                countdowns[0] -= 1
                if countdowns[0] < 0:
                    countdowns.popleft()
            parts.append(splits[-1])
            textnode.data = "".join(parts)
    return doc


def find_reference_attributes(
    node: Element, filter: tuple[str, ...] = tuple()
) -> Generator[tuple[str, str], None, None]:
    for k, v in node.attributes.items():
        if k in ("href", "xlink:href"):
            v = v.strip()
            if v.startswith(filter):
                continue
            yield k, v
        else:
            for ref in URL_FUNC_RE.findall(v):
                ref = ref.strip()
                if v.startswith(filter):
                    continue
                yield k, ref


def doc_relative_paths_to_absolute(doc: Document, base_path: Path) -> None:
    for node in doc.getElementsByTagName("*"):
        seen: set[str] = set()
        for k, v in find_reference_attributes(
            node, filter=ABSOLUTE_URL_STARTS
        ):
            if k in ("href", "xlink:href"):
                node.setAttribute(k, rel_to_abs(base_path, v))
            elif k not in seen:
                seen.add(k)
                parts = []
                v = node.getAttribute(k).strip()
                for i, p in enumerate(re.split(URL_FUNC_RE, v)):
                    if i % 2 == 0:
                        # Not a separator
                        parts.append(p)
                        continue
                    elif p.startswith(ABSOLUTE_URL_STARTS):
                        parts.append(f"url({p})")
                        continue
                    parts.append(f"url({rel_to_abs(base_path, p)})")
                node.setAttribute(k, "".join(parts))


def rel_to_abs(base: Path, path_end: str | Path) -> str:
    return str((base / path_end).resolve())
