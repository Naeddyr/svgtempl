import importlib.util
import sys

from svgtempl.xml import get_id
from pathlib import Path
from typing import Sequence
from xml.dom.minidom import Document, parseString


def get_tempdir() -> str | None:
    if (devshm := Path("/dev/shm")).is_dir():
        return str(devshm)
    return None


def import_from_path(module_name: str, file_path: str):
    # taken straight from https://docs.python.org/3/library/importlib.html
    spec = importlib.util.spec_from_file_location(module_name, file_path)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    loader = spec.loader
    assert loader is not None
    loader.exec_module(module)
    return module


def load_template(template: Path) -> str:
    if not (template.is_file() and template.suffix == ".svg"):
        raise Exception("Please provide an SVG file as your card template")
    xmlstring = None
    with open(template) as f:
        xmlstring = f.read()
    assert xmlstring is not None and xmlstring.strip() != ""

    # Preprocess templates here

    doc = parseString(xmlstring)
    root = doc.documentElement
    assert root is not None
    doc_id = get_id(root)
    if doc_id == "svg1":
        root.setAttribute("id", template.name)

    return doc.toxml()
