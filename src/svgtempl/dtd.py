# Generate a DTD to use with SVG so that methods like `getElementById()` from
# xml.dom actually works; it relies on the DTD to detect 'proper' ids, or
# else we need to assign ids manually with `setIdAttribute()`
from xml.dom.minidom import Document

parts = ["\n<!DOCTYPE html [\n"]
prefix = "<!ATTLIST "
suffix = " id ID #IMPLIED>\n"
end = "]>\n"

elements = [
    "a",
    "animate",
    "animateMotion",
    "animateTransform",
    "circle",
    "clipPath",
    "defs",
    "desc",
    "ellipse",
    "feBlend",
    "feColorMatrix",
    "feComponentTransfer",
    "feComposite",
    "feConvolveMatrix",
    "feDiffuseLighting",
    "feDisplacementMap",
    "feDistantLight",
    "feDropShadow",
    "feFlood",
    "feFuncA",
    "feFuncB",
    "feFuncG",
    "feFuncR",
    "feGaussianBlur",
    "feImage",
    "feMerge",
    "feMergeNode",
    "feMorphology",
    "feOffset",
    "fePointLight",
    "feSpecularLighting",
    "feSpotLight",
    "feTile",
    "feTurbulence",
    "filter",
    "foreignObject",
    "g",
    "image",
    "line",
    "linearGradient",
    "marker",
    "mask",
    "metadata",
    "mpath",
    "path",
    "pattern",
    "polygon",
    "polyline",
    "radialGradient",
    "rect",
    "script",
    "set",
    "stop",
    "style",
    "svg",
    "switch",
    "symbol",
    "text",
    "textPath",
    "title",
    "tspan",
    "use",
]

for el in elements:
    parts.extend((prefix, el, suffix))

parts.append(end)

DTD = "".join(parts)


def inject_dtd(text: str) -> str:
    text = text.strip()
    if not text.startswith("<?xml"):
        return DTD + text
    i = text.find("?>")
    assert (
        i > -1
    ), "Malformed `<?xml` declaration at top of file, no `?>` found"
    return text[: i + 2] + DTD + text[i + 2 :]


def remove_dtd(doc: Document) -> None:
    dtd = doc.doctype
    doc.doctype = None
    if dtd is None:
        return
    doc.removeChild(dtd)
