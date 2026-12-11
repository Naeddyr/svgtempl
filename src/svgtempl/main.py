import argparse
import importlib.util
import sys
import tempfile

from svgtempl.card import Card
from svgtempl.file_util import get_tempdir
from svgtempl.inkscapeprocess import InkscapeProcess
from svgtempl.printer import print_cards
from svgtempl.spreadsheet import Spreadsheet
from inspect import isgeneratorfunction
from pathlib import Path
from shutil import which
from xml.dom.minidom import Document, parseString


def main() -> int:
    if which("inkscape") is None:
        print(
            "It seems this script has no access to an `inkscape` command; "
            "please install Inkscape."
        )
        return 1
    argparser = argparse.ArgumentParser()
    subparsers = argparser.add_subparsers()

    # svgtempl run
    run_parser = subparsers.add_parser("run")
    run_parser.add_argument(
        "--templates",
        "--template",
        "-t",
        type=Path,
        nargs="+",
        help="""The SVG template file(s) to be filled in and modified.""",
    )
    run_parser.add_argument(
        "--imports",
        "-i",
        type=Path,
        nargs="+",
        help="""SVG files with elements that can be imported, like icons.""",
    )
    run_parser.add_argument(
        "--outdir",
        "-o",
        type=Path,
        help="""
                Output directory for PDFs or images.""",
    )

    run_parser.add_argument(
        "--data",
        "-d",
        type=Path,
        help="""Spreadsheet file containing the data needed to fill
                in the template.""",
    )
    run_parser.add_argument(
        "--page-template",
        "-p",
        type=Path,
        help="""Print page template for collated cards / images.""",
    )
    run_parser.add_argument(
        "--script",
        "-s",
        type=Path,
        help="""Python script that contains the code to build the image.""",
    )
    run_parser.add_argument(
        "--export-cards",
        "-c",
        action="store_true",
        help="""If `export-cards` is set, instead of printing a page with
        several cards on it as a PDF, output individual images of each
        card.""",
    )
    run_parser.add_argument(
        "--dpi",
        type=int,
        default=300,
        help="""DPI for card output; these are laid out on a printable
        page in a PDF later.""",
    )
    run_parser.set_defaults(func=run)

    # svgtempl init
    init_parser = subparsers.add_parser("init")
    init_parser.set_defaults(func=init)
    # Generate:
    #   Card svg template file
    #   Page svg template file
    #     A4 or Letter toggle
    #   Card generator script user file
    #   Separate Selection subclassing file?
    #   Spreadsheet template
    #     Toggle ODS or CSV
    args = argparser.parse_args()
    return args.func(args)


def run(args) -> int:
    templates = args.templates
    if templates is None or len(templates) == 0:
        templates = [Path("template.svg")]

    card_templates: dict[str, str] = {
        template.name: load_template(template) for template in templates
    }

    imports = args.imports
    if imports is None:
        imports = []
    import_templates: dict[str, Document] = {}

    for template in imports:
        if not (template.is_file() and template.suffix == ".svg"):
            print("Please provide an SVG file as your import template")
            return 1
        xmlstring = None
        with open(template) as f:
            xmlstring = f.read()
        assert xmlstring is not None and xmlstring.strip() != ""

        # Preprocess templates here

        doc = parseString(xmlstring)
        root = doc.documentElement
        assert root is not None
        doc_id = root.getAttribute("id")
        if doc_id == "svg1":
            root.setAttribute("id", template.name)

        for node in doc.getElementsByTagName("*"):
            node.setIdAttribute("id")

        import_templates[template.name] = doc

    # WIP: enable the use of several different templates that can be switched
    # between as needed.
    data = args.data
    if data is None:
        for p in ("data.ods",):  # "data.csv", excel?
            try_path = Path(p)
            if try_path.is_file():
                data = try_path
                break
    if not (data.is_file() and data.suffix in (".ods",)):
        print("Data should be an .ods spreadsheet file")
        return 1

    outdir = args.outdir
    if outdir is None:
        outdir = Path("out/")
    if not outdir.exists():
        outdir.mkdir()
    if not outdir.is_dir():
        print("Output directory -o should be directory")
        return 1

    page_template_path = args.page_template
    if page_template_path is None:
        page_template_path = Path("page_template.svg")
        for p in ("page-template.svg", "page_template.svg"):
            try_path = Path(p)
            if try_path.is_file():
                page_template_path = try_path
                break
    if not (
        page_template_path.is_file() and page_template_path.suffix == ".svg"
    ):
        print("Page template for printing should be .svg file")
        return 1
    with page_template_path.open() as f:
        page_template = f.read()

    script = args.script
    if script is None:
        script = Path("script.py")
    if not (script.is_file() and script.suffix == ".py"):
        print(
            "Please provide a script (generate boilerplate with "
            "the command `svgtempl init` in a project folder)"
        )
        return 1

    user_script = import_from_path("user_script", str(script)).user_script

    assert isgeneratorfunction(user_script), (
        "`user_script()` is not a generator function; it should `yield` "
        "instances of Card"
    )

    inkproc = InkscapeProcess(template)
    spreadsheet_data = Spreadsheet(data)
    cards: list[Card] = []
    print("Generating cards: ", end="")
    for i, row in enumerate(spreadsheet_data.rows):
        with tempfile.NamedTemporaryFile(
            mode="w+", suffix=".svg", dir=get_tempdir()
        ) as ink_communication_file:
            if not row:
                continue
            card: Card
            for card in user_script(
                row,
                card_templates,
                import_templates,
                inkproc,
                ink_communication_file,
                args,
            ):
                print(".", end="", flush=True)
                card.finalize()
                cards.append(card)
    print()

    padding = len(str(len(cards)))
    print_amounts: dict[Path, int] = {}
    # Write cards and export page
    with tempfile.TemporaryDirectory(dir=get_tempdir()) as d_string:
        card_cache = Path(d_string)
        print("Exporting cards: ", end="")
        for i, card in enumerate(cards):
            fnum = str(i + 1).rjust(padding, "0")

            card_path = card_cache / f"{fnum}.svg"
            if args.export_cards is True:
                png_path = outdir / f"{fnum}.png"
            else:
                png_path = card_cache / f"{fnum}.png"

            print_amounts[png_path] = card.copies

            with card_path.open("w") as f:
                card.doc.writexml(f)

            inkproc.load(card_path)
            inkproc.export_page(png_path)
            print(".", end="", flush=True)
        print()

        if args.export_cards is not True:
            print_cards(
                page_template, card_cache, outdir, inkproc, print_amounts
            )

    return 0


def init(args) -> int:
    print(args)

    # Generate new files; script with boilerplate, template svg file,
    # page template svg, data spreadsheet file
    print("INIT TEST")
    return 0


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
    doc_id = root.getAttribute("id")
    if doc_id == "svg1":
        root.setAttribute("id", template.name)

    return doc.toxml()


if __name__ == "__main__":
    exit(main())
