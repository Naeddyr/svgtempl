import math
import re

from svgtempl.types import Point, Matrix, Transform
from svgtempl.xml import direct_ancestors
from xml.dom.minidom import Document, Element

# matrix(xyz fsdf sdfsdf)
TRANSFORM_CALLS_RE = re.compile(r"(\w+)\(([^)]*)\)")


# x(asadasd , asdasdas,asdasdas asadasdsad)
# SVG parameters are whitespace and/or comma separate
PARAMS_SPLIT_RE = re.compile(r"\s*[ ,]\s*")


def get_transforms(node: Element) -> tuple[Transform, ...]:
    # Messing with transforms directly in Python seems to be really
    # gd difficult. Rely on Inkscape actions instead. Unfortunately
    # some things need to be done with this, like finding the angle
    # of objects.
    tr_field = node.getAttribute("transform").strip()

    if not tr_field:
        return (Transform(),)

    transforms = []

    for m in TRANSFORM_CALLS_RE.finditer(tr_field):
        call = m.group(1).strip().lower()
        params = m.group(2).strip()
        vals = list(float(s) for s in PARAMS_SPLIT_RE.split(params))
        if call == "matrix":
            transforms.append(decompose_matrix(Matrix(*vals)))
        elif call == "translate":
            transforms.append(Transform(vals[0], vals[1]))
        elif call == "scale":
            if len(vals) == 1:
                transforms.append(Transform(scalex=vals[0], scaley=vals[0]))
            else:
                transforms.append(Transform(scalex=vals[0], scaley=vals[1]))
        elif call == "skewx":
            transforms.append(Transform(skewx=vals[0]))
        elif call == "skewy":
            transforms.append(Transform(skewy=vals[0]))
        elif call == "rotate":
            if len(vals) == 1:
                transforms.append(Transform(rot=vals[0]))
            else:
                rot, x, y = vals[:3]
                transforms.extend(
                    (
                        Transform(x, y),
                        Transform(rot=vals[0]),
                        Transform(-x, -y),
                    )
                )

    return tuple(transforms)


def get_rotation(node: Element) -> float:
    sum = 0.0
    # Each layer of rotation adds up.
    for n in [node] + direct_ancestors(node):
        for tr in get_transforms(n):
            sum += tr.rot
    return sum


def get_scale_y(node: Element) -> float:
    prod = 1.0
    # Each layer of rotation adds up.
    for n in [node] + direct_ancestors(node):
        for tr in get_transforms(n):
            prod *= tr.scaley
    return prod


def deltatransform_point(m: Matrix, p: Point) -> Point:
    dx = p.x * m.a + p.y * m.c
    dy = p.x * m.b + p.y * m.d
    return Point(dx, dy)


def decompose_matrix(m: Matrix) -> Transform:
    #     // calculate delta transform point
    #     var px = deltaTransformPoint(matrix, { x: 0, y: 1 });
    #     var py = deltaTransformPoint(matrix, { x: 1, y: 0 });
    px = deltatransform_point(m, Point(0, 1))
    py = deltatransform_point(m, Point(1, 0))

    skewx = (180 / math.pi) * math.atan2(px.y, px.x) - 90
    skewy = (180 / math.pi) * math.atan2(py.y, py.x)
    #     // calculate skew
    #     var skewX = ((180 / Math.PI) * Math.atan2(px.y, px.x) - 90);
    #     var skewY = ((180 / Math.PI) * Math.atan2(py.y, py.x));

    scalex = math.sqrt(m.a * m.a + m.b * m.b)
    scaley = math.sqrt(m.c * m.c + m.d * m.d)

    return Transform(m.e, m.f, scalex, scaley, skewx, skewy, skewx)
    #     return {

    #         translateX: matrix.e,
    #         translateY: matrix.f,
    #         scaleX: Math.sqrt(matrix.a * matrix.a + matrix.b * matrix.b),
    #         scaleY: Math.sqrt(matrix.c * matrix.c + matrix.d * matrix.d),
    #         skewX: skewX,
    #         skewY: skewY,
    #         rotation: skewX // rotation is the same as skew x
    #     };
    # }


def extract_element(doc: Document, elid: str | None = None) -> Element:
    if elid is None:
        ret = doc.documentElement
    else:
        ret = doc.getElementById(elid)
    assert isinstance(doc.documentElement, Element)
    assert ret is not None, (
        f"Could not find element with id '{elid}' in "
        f"document '{doc.documentElement.getAttribute('id')}'"
    )
    return ret


def get_layer(doc: Document, layerid: str) -> Element:
    root = doc.documentElement
    assert root is not None
    if layer := doc.getElementById(layerid):
        assert layer.tagName == "g" or layer.tagName == "defs"
        assert layer.parentNode == root
        return layer

    ret = None
    for node in root.childNodes:
        if not isinstance(node, Element):
            continue
        if not node.tagName == "g":
            continue
        if node.getAttribute("inkscape:label").strip() == layerid.strip():
            return node

    assert ret is not None
    return ret


def get_defs(doc: Document) -> str:
    root = doc.documentElement
    assert root is not None

    for node in root.childNodes:
        if not isinstance(node, Element):
            continue
        if not node.tagName == "defs":
            continue
        return node.getAttribute("id")

    defs_id = "defs1"

    defs = doc.createElement("defs")
    defs.setAttribute("id", defs_id)
    defs.setIdAttribute("id")

    root.appendChild(defs)

    return defs_id
