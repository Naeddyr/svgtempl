from typing import NamedTuple


class Dimensions(NamedTuple):
    x: float
    y: float
    width: float
    height: float


class Transform(NamedTuple):
    transx: float = 0.0
    transy: float = 0.0
    scalex: float = 1.0
    scaley: float = 1.0
    skewx: float = 0.0
    skewy: float = 0.0
    rot: float = 0.0


class Matrix(NamedTuple):
    a: float
    b: float
    c: float
    d: float
    e: float
    f: float


class Point(NamedTuple):
    x: float
    y: float
