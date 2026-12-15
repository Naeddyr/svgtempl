import tempfile

from svgtempl.card import Card
from svgtempl.file_util import (
    get_import_template_paths,
    get_tempdir,
    import_from_path,
    load_page_face_template,
    load_template,
)
from svgtempl.inkscapeprocess import InkscapeProcess
from svgtempl.printer import print_cards
from svgtempl.spreadsheet import Spreadsheet
from inspect import isgeneratorfunction
from pathlib import Path


def run(args) -> int:
    templates = args.templates
    if templates is None or len(templates) == 0:
        templates = [Path("template.svg")]

    card_templates: dict[str, tuple[Path, str]] = {
        template.name: load_template(template) for template in templates
    }

    import_templates = get_import_template_paths(args.imports)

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
        raise ValueError(
            f"Data file {data.name} should be " f" an .ods spreadsheet file"
        )

    outdir = args.outdir
    if outdir is None:
        outdir = Path("out/")
    if not outdir.exists():
        outdir.mkdir()
    if not outdir.is_dir():
        raise ValueError(f"Output directory -o {outdir} should be directory")

    page_template = load_page_face_template(args.page_template)
    # XXX implement back page
    # back_template = load_page_template(
    #     args.back_template, defaults=("back-template.svg")
    # )

    script = args.script
    if script is None:
        script = Path("script.py")
    if not (script.is_file() and script.suffix == ".py"):
        raise ValueError(
            "Please provide a script (generate boilerplate with "
            "the command `svgtempl init` in a project folder)"
        )

    user_script = import_from_path("user_script", str(script)).user_script

    assert isgeneratorfunction(user_script), (
        "`user_script()` is not a generator function; it should `yield` "
        "instances of Card"
    )

    inkproc = InkscapeProcess()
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
