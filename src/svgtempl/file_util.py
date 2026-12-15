import importlib.util
import sys

from svgtempl import xml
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


def load_template(template: Path) -> tuple[Path, str]:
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

    return template, doc.toxml()


def get_import_template_docs(imports: list[Path]) -> dict[str, Document]:
    if imports is None:
        imports = []
    import_templates: dict[str, Document] = {}

    for template in imports:
        if not (template.is_file() and template.suffix == ".svg"):
            raise ValueError(
                "Please provide an SVG file as your import template: "
                f"{template.name} is not SVG"
            )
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

        for node in doc.getElementsByTagName("*"):
            node.setIdAttribute("id")

        xml.doc_relative_paths_to_absolute(doc, template.parent)

        import_templates[template.name] = doc

    return import_templates


def load_page_face_template(
    page_template_path: Path,
    defaults: Sequence[str] = ("page-template.svg", "page_template.svg"),
) -> str:
    if page_template_path is None:
        for p in defaults:
            try_path = Path(p)
            if try_path.is_file():
                page_template_path = try_path
                break

    if not (
        page_template_path.is_file() and page_template_path.suffix == ".svg"
    ):
        raise ValueError(
            f"Page template {page_template_path.name} for "
            f"printing should be .svg file"
        )
    with page_template_path.open() as f:
        return f.read()
