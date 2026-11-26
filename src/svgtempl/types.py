from typing import NamedTuple


class Dimensions(NamedTuple):
    x: float
    y: float
    width: float
    height: float


class Transform(NamedTuple):
    transx: float
    transy: float
    scalex: float
    scaley: float
    skewx: float
    skewy: float
    rot: float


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
