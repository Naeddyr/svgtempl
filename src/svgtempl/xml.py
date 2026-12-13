from collections import deque
from typing import Generator, NamedTuple
from xml.dom.minidom import Document, DocumentFragment, Element, Text

from svgtempl.text import SOFT_HYPHEN
from svgtempl.units import CONVERSIONS, Unit


def nearest_classed(node: Element, target_class: str) -> Element | None:
    # Get nearest element with class x above this node in the document
    # (xml closest)
    cur: Element | None = None
    root = node.ownerDocument
    if root is None:
        return None
    for n in root.getElementsByTagName("*"):
        if target_class in n.getAttribute("class").split():
            cur = n
        if n == node:
            break
    return cur


CSSDict = dict[str, str]


class FontStyle(NamedTuple):
    bold: CSSDict
    italic: CSSDict
    bold_italic: CSSDict
    size: float | None


def get_styles(node: Element, card_conv: float) -> FontStyle:
    bold = None
    italic = None
    bold_italic = None

    main_style = get_css(node)

    if size_str := main_style.get("font-size", None):
        unit = Unit.PX
        suffix = size_str.strip("0123456789.")
        # Python 3.10 hack to check if a value is found in an enum
        # Python 3.12 has this as just `s in Unit`.
        if suffix in Unit._value2member_map_ or suffix == "":
            unit = Unit(suffix)
        else:
            raise Exception(
                f"Weird `font-size` attribute has strange suffix:"
                f" {size_str=}"
            )
        font_px_size = (
            float(size_str.removesuffix(suffix))
            * CONVERSIONS[unit]  # Convert non-PX into PX (or PX to PX...)
            # PX IS!!! DOCUMENT UNIT!! PX = MM!!
        )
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


def direct_ancestors(node: Element) -> list[Element]:
    ret = []
    n: Element | Document | DocumentFragment | None = node
    assert n is not None
    while isinstance((n := n.parentNode), Element):
        ret.append(n)
    return ret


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
                countdowns.append(current_count)
                current_count = 0
    return countdowns


def remove_soft_hyphens_except_at_linebreak(
    doc: Document, countdowns: deque[int]
) -> Document:
    for element in doc.getElementsByTagName("text"):
        for textnode in get_text(element):
            if SOFT_HYPHEN not in textnode.data:
                continue
            parts: list[str] = []
            for s in textnode.data.split(SOFT_HYPHEN):
                parts.append(s)
                if len(countdowns) == 0:
                    continue
                countdowns[0] += -1
                if countdowns[0] == 0:
                    parts.append(SOFT_HYPHEN)
                    countdowns.popleft()
            textnode.data = "".join(parts)
    return doc
