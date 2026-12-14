import tempfile

from svgtempl.card import Card
from svgtempl.file_util import get_tempdir, load_template, import_from_path
from svgtempl.inkscapeprocess import InkscapeProcess
from svgtempl.printer import print_cards
from svgtempl.spreadsheet import Spreadsheet
from svgtempl.xml import get_id
from inspect import isgeneratorfunction
from pathlib import Path
from xml.dom.minidom import Document, parseString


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
        doc_id = get_id(root)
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

