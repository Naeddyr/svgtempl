from argparse import Namespace
from tempfile import _TemporaryFileWrapper
from typing import Generator, NamedTuple, Protocol, TYPE_CHECKING
from xml.dom.minidom import Document

if TYPE_CHECKING:
    from svgtempl.card import Card
    from svgtempl.inkscapeprocess import InkscapeProcess
    from svgtempl.spreadsheet import DataCell


class UserScript(Protocol):
    def __call__(
        self,
        row: dict[str, "DataCell"],
        card_templates: dict[str, str],
        import_templates: dict[str, Document],
        inkproc: "InkscapeProcess",
        ink_communication_file: _TemporaryFileWrapper,
        args: Namespace,
    ) -> Generator["Card", None, None]:
        ...


def userscript(f: UserScript) -> UserScript:
    """This decorator should be used with the script provided by the
    user to provide type checking in that function."""
    return f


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
