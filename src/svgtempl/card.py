import re

from argparse import Namespace
from contextlib import contextmanager
from svgtempl.inkscapeprocess import InkscapeProcess
from svgtempl.selection import Selection
from svgtempl.svg import center_point, get_defs, get_layer, extract_element
from svgtempl.text import SOFT_HYPHEN, is_combining, Style
from svgtempl.types import Dimensions
from svgtempl.units import get_length, CONVERSIONS, Unit
from svgtempl.xml import (
    get_css,
    get_id,
    get_text,
    remove_child_nodes,
    remove_soft_hyphens_except_at_linebreak,
    set_css,
    set_id,
    step_count_soft_hyphens_that_linebreak,
    FontStyle,
)
from xml.dom.minidom import (
    Comment,
    Document,
    Element,
    Text,
    parseString,
    parse,
)
from typing import Callable, Generator

TemplateFunction = Callable[..., "Selection"]


ID_RE = re.compile(r"(.*svgtempl_)\d+")

WORKING_LAYER_ID = "working_layer"

URL_FUNC_RE = re.compile(r"\burl\(([^)]+)\)")


def default_bracket_handler(m: re.Match) -> str:
    # XXX currently we're just transforming {...} -> ¤...¤, which is
    # the internal syntax for an icon image in text...
    contents = f"¤{m.group(1)}¤"
    # WIP
    return contents


class Card:
    def __init__(
        self,
        row_data: Namespace,
        card_template: str,
        inkproc: InkscapeProcess,
        comm_file,
        args: Namespace,
        selection_type: type["Selection"] | None = None,
        text_bracket_handler: Callable[[re.Match], str] | None = None,
        copies: int = 1,
    ) -> None:
        self.data = row_data
        # Earlier had trouble with deepcopy in another part of the code;
        # for some reason it seemed like the deepcopied DOM had some sort sort
        # of infinite cycle. We'll address this by just getting new copies
        # by reparsing.
        self.doc: Document = self.parse(card_template)

        root = self.doc.documentElement
        assert root is not None

        self._proc = inkproc
        self._proc.card = self
        self._comm_file = comm_file
        self.args = args

        # Pass the Selection class to Card, or if you want to subclass
        # Selection to add more template_funcs or similar, then pass the
        # subclass ("UserSelection" or something like that) instead.
        if selection_type is None:
            self.selection_type: type[Selection] = type(
                "CardNodeSelection", (Selection,), {"card": self}
            )
        else:
            self.selection_type = type(
                "CardNodeSelection",
                (
                    selection_type,
                    Selection,
                ),
                {"card": self},
            )

        if text_bracket_handler is not None:
            self.bracket_handler = text_bracket_handler
        else:
            self.bracket_handler = default_bracket_handler

        # Index to generate new ids for elements; we're not doing anything
        # fancy, just incrementing. It's boring, and the numbers don't mean
        # anything, but it works to prevent collisions, unless the user
        # imports something with `_svgtempl_` in it... So don't do that.
        self.cur_id = 0

        # How many times to duplicate this card when printing
        # If this information is in the spreadsheet, modify this inside
        self.copies = copies

        # Meta-dicts for different element relationships. Keys and values
        # should be element ids. Because we may load the SVG document into
        # inkscape and then retrieve the data after inkscape modifies it, we
        # need to reload everything and each element is recreated and becomes
        # anonymous, except for the `id` field

        # Element copied or derived from another, because the original already
        # has an id
        # New element -> original
        self.originals: dict[str, str] = {}

        # Element created with reference to an anchor element:
        # New element -> anchor
        self.anchors: dict[str, str] = {}

        # Element ids that are marked to be removed at the end of the process.
        self.tb_removed: set[str] = set()

        self.units: Unit = self.get_measurement_units()
        self.conv = CONVERSIONS[self.units]
        self._proc.units = self.units
        self._proc.conv = self.conv

        self.width = get_length(
            root.getAttribute("width").strip(), doc_unit=self.units
        )
        self.height = get_length(
            root.getAttribute("height").strip(), doc_unit=self.units
        )

        # the lock used to break certain Selection methods from running when
        # inside an Inkscape context
        self._lock = False

        # a check to see if any Inkscape context is running:
        self._in_context = False

        self.working_layer_id = WORKING_LAYER_ID

        self.prepare_template()

    def prepare_template(self) -> None:
        # Add an empty g-element layer in the svg root element that can
        # be used to house different placeholder objects, like cursors.
        # We're doing this because handling layers can be pretty tricky;
        # Inkscape can end up moving a layer by using a `transform`, and
        # that was a pain to work with.
        # This working layer will be marked for deletion, and removed by
        # `finalize()`.
        root = self.root_element
        doc = self.doc

        layer = doc.createElement("g")
        root.appendChild(layer)
        set_id(layer, WORKING_LAYER_ID)
        layer.setAttributeNS("inkscape", "inkscape:groupmode", "layer")
        self.tb_removed.add(WORKING_LAYER_ID)

    def get_working_layer(self) -> Element:
        wl = self.doc.getElementById(WORKING_LAYER_ID)
        assert wl is not None
        return wl

    def finalize(self) -> Document:
        # Remove marked elements as a cleanup step at the very end.
        # It's less likely that something goes wrong when you have stuff
        # that is marked for deletion, compared with deleting it when
        # all sorts of things are flying around. Maybe...
        self.root_selection.find_ids(self.tb_removed)._remove()

        # Check if any tspans are not rendered.
        if self.args.ignore_missing_text is False:
            self.root_selection.find_elements("tspan").check_if_queryable()

        # This "breaks" tspans into Inkscape "row"-tspans!
        self.add_hard_hyphens()

        return self.doc

    @property
    def root_selection(self) -> Selection:
        root = self.doc.documentElement
        assert root is not None
        return self.selection_type(root)

    @property
    def root_element(self) -> Element:
        root = self.doc.documentElement
        assert root is not None
        return root

    def new_id(self, orig: str | None = None) -> str:
        if orig is None:
            id = f"svgtempl_{self.cur_id}"
        elif m := ID_RE.match(orig):
            id = f"{m.group(1)}{self.cur_id}"
        else:
            id = f"{orig}_svgtempl_{self.cur_id}"

        # Map new element -> original
        if orig is not None:
            self.originals[id] = orig

        self.cur_id += 1
        return id

    def get_measurement_units(self) -> Unit:
        root = self.doc.documentElement
        assert root is not None
        ret = Unit.PX
        for x in ("width", "height"):
            s = root.getAttribute(x).strip("012345789.")
            # Python 3.10 hack to check if a value is found in an enum
            # Python 3.12 has this as just `s in Unit`.
            if s in Unit._value2member_map_:
                ret = Unit(s)
                break
        return ret

    def parse_comm_file(self) -> None:
        self.doc = self.parse(self._comm_file)

    def parse(self, f) -> Document:
        if isinstance(f, str):
            doc = parseString(f)
        else:
            f.seek(0)
            doc = parse(f)
            f.seek(0)
        for node in doc.getElementsByTagName("*"):
            node.setIdAttribute("id")
        return doc

    def write_comm_file(self) -> None:
        self.write_file(self._comm_file)

    def write_file(self, f) -> None:
        f.seek(0)
        f.truncate()
        self.doc.writexml(f)
        f.flush()

    def comm_file_export(self) -> None:
        self.file_export(self._comm_file)

    def file_export(self, f) -> None:
        # I don't think this truncation before letting Inkscape export is
        # necessary, but I'm adding `seek`, `truncate` and `flush` everywhere
        # I can atm, so here goes.
        f.seek(0)
        f.truncate()
        self._proc.export_page(f.name)
        f.seek(0)

    @contextmanager
    def inkscape(
        self,
        read_only=False,
        protect_tspans=True,
    ) -> Generator[InkscapeProcess, None, None]:
        # Because we don't want there to be two "document trees" that are
        # modified at the same time, a contextmanager and `with` blocks
        # should make it easier.
        # `read_only` should be set True when you want to only query
        # something from Inkscape, especially when you want to make changes
        # and then check the results.

        if self._in_context:
            raise Exception(
                "Do not create an Inkscape context inside another."
            )

        self._in_context = True

        self.write_comm_file()

        if read_only is not True:
            self._lock = True

        self._proc.load(self._comm_file.name)

        yield self._proc

        # Stuff that should happen when contextmanager releases the yield
        # by `yielding` again... at least I think that's how it works.

        if read_only is False:
            self._proc.export_page(self._comm_file.name)
            old_doc = self.doc
            self.parse_comm_file()

            # Inkscape recreates tspans, losing class and id information;
            # we just replace the tspans with old ones, because with SVG2
            # `shape-inside` word wrap, tspans don't get transformations
            # anymore.
            if protect_tspans is True:
                text_ids: list[str] = []
                for text_el in self.doc.getElementsByTagName("text"):
                    text_ids.append(get_id(text_el))
                for text_id in text_ids:
                    self.replace_broken_tspans_with_old(old_doc, text_id)

            self._lock = False
            self.selection_type._update_instances()

        self._in_context = False

    def add_tspans(
        self,
        txtnode: Element,
        spans: list[tuple[Style, str]],
        font: FontStyle,
        paragraph_gap_scale=0.2,
    ) -> tuple[dict[str, str], Element | None]:
        # No recursion, all flat tspans
        doc = txtnode.ownerDocument
        assert doc is not None
        ret = {}

        # Set text element's `line-height` to 0.0 so that we can have tspans
        # with line-heights smaller than the default 1.0
        css = get_css(txtnode)

        old_line_height = txtnode.getAttribute("data-old-line-height")
        if old_line_height != "":
            lh = old_line_height
        else:
            lh = css.get("line-height", "1.0")
            txtnode.setAttribute("data-old-line-height", lh)
        line_height = float(lh.strip())

        line_height_str = f"line-height: {line_height}"
        line_height_dict = {"line-height": str(line_height)}
        css["line-height"] = "0.0"
        set_css(txtnode, css)

        # Check if there's a textPath child node; that's another layer between
        # the text element and tspans, so we move into the textPath if so
        if any(
            child.tagName == "textPath"
            for child in txtnode.childNodes
            if isinstance(child, Element)
        ):
            assert len(txtnode.childNodes) == 1
            textpath = txtnode.childNodes[0]
            assert isinstance(textpath, Element)
            node = textpath
            is_on_path = True
        else:
            node = txtnode
            is_on_path = False

        # Empty old placeholder text from template
        remove_child_nodes(node)

        for style, text in spans:
            tspan = doc.createElement("tspan")
            t = doc.createTextNode(text)
            tspan.appendChild(t)

            bland_tspan_id = self.new_id("misc_add_tspan")
            set_id(tspan, bland_tspan_id)

            if style == Style.ICON:
                # ICON GLYPH LOCATION
                # These tspans identify the location where an ICON should go.
                # The "〇" in the middle is used for alignment.
                # The bookends are used for rotation and size.

                # We add bookend tspans with a zero-width space glyph.
                # Inkscape will parse this as a zero-sized box right at the
                # baseline, right at the bottom corners of the big glyph
                # they sandwich; we can use them to find rotations and
                # calculate the size of the big glyph from its baseline to
                # its center.
                # Later: The left one is \u2060 so that it attaches to
                # the middle-part when it would otherwise be left on the
                # row above... this also brings down the previous word down
                # to the next row.
                tspan_id = self.new_id("cursor")

                bookends = []

                for char, id_suffix in (("\u2060", "_l"), ("\u200b", "_r")):
                    textnode = doc.createTextNode(char)
                    bookend = doc.createElement("tspan")
                    bookend.appendChild(textnode)
                    bookend.setAttribute(
                        "style",
                        "fill-opacity:0.0;stroke-opacity:0.0;"
                        + line_height_str,
                    )
                    # We can identify a glyph locations bookends by their
                    # suffixes
                    bookend_id = tspan_id + id_suffix
                    set_id(bookend, bookend_id)
                    bookends.append(bookend)
                # Add a short tspan with a big glyph
                t.data = "〇"
                tspan.setAttribute(
                    "style",
                    "fill-opacity:0.0;stroke-opacity:0.0;" + line_height_str,
                )
                set_id(tspan, tspan_id)

                # record id, and text should be icon id
                ret[tspan_id] = text.strip()
                node.appendChild(bookends[0])
                node.appendChild(tspan)
                node.appendChild(bookends[1])
                continue

            styleattr = doc.createAttribute("style")
            tspan.setAttributeNode(styleattr)
            match style:
                case Style.NONE:
                    styleattr.value = line_height_str
                case Style.BOLD:
                    set_css(tspan, font.bold | line_height_dict)
                case Style.ITALIC:
                    set_css(tspan, font.italic | line_height_dict)
                case Style.BOLD | Style.ITALIC:
                    set_css(tspan, font.bold_italic | line_height_dict)
                case Style.EMPTY:
                    # Empty whitespace line,
                    # for now let's just make it a halfline
                    set_css(
                        tspan,
                        {
                            "line-height": str(
                                paragraph_gap_scale * line_height
                            )
                        },
                    )
            node.appendChild(tspan)

        if self.args.ignore_missing_text is False:
            clone = self._clone_and_split_tspans(
                txtnode, is_on_path=is_on_path
            )
            parent = txtnode.parentNode
            assert isinstance(parent, Element)
            parent.insertBefore(clone, txtnode)
        else:
            clone = None

        return ret, clone

    def add_cursor(
        self, dim: Dimensions, base_length: float, height: float, rot: float
    ) -> str:
        wl = self.get_working_layer()

        assert base_length > 0.0
        assert height > 0.0

        cursor_id = self.new_id("cursor")
        cursor = self.doc.createElement("rect")
        set_id(cursor, cursor_id)
        cursor.setAttribute("style", "opacity:0.3;")

        cx = dim.x + dim.width / 2
        cy = dim.y + dim.height / 2

        for k, v in {
            "x": str(cx - base_length / 2),
            "y": str(cy - height / 2),
            "width": str(base_length),
            "height": str(height),
            "transform": f"rotate({rot} {cx} {cy})",
        }.items():
            cursor.setAttribute(k, v)

        wl.appendChild(cursor)

        return cursor_id

    def _clone_and_split_tspans(
        self, original: Element, is_on_path=False
    ) -> Element:
        """Create individual tspans out of each characters, so that we can
        check, using Inkscape.query(), whether those characters get rendered.
        A bit expensive, but useful for diagnostics."""
        doc = original.ownerDocument
        assert doc is not None
        clone = original.cloneNode(deep=True)
        assert clone is not None
        clone_id = get_id(clone) + "_clone"
        set_id(clone, clone_id)

        if is_on_path is True:
            node = clone.childNodes[0]
        else:
            node = clone
        assert isinstance(node, Element)

        new_tspans = []
        for tspan in node.childNodes:
            assert isinstance(tspan, Element)
            text = tspan.childNodes[0]
            assert isinstance(text, Text)
            current = ""
            for char in text.data:
                if is_combining(char):
                    current += char
                    continue
                t = doc.createTextNode(current + char)
                current = ""
                newspan = tspan.cloneNode(False)
                assert isinstance(newspan, Element)
                set_id(newspan, self.new_id("clone_tspan"))
                remove_child_nodes(newspan)
                newspan.appendChild(t)
                new_tspans.append(newspan)

        remove_child_nodes(node)

        for i, tspan in enumerate(new_tspans):
            node.appendChild(tspan)

        return clone

    def copy_import_into_layer(
        self, node: Element | None, layerid: str
    ) -> Element:
        assert node is not None
        layer = self.doc.getElementById(layerid)
        assert layer is not None
        assert self.doc.getElementById(get_id(node)) is not None
        imported_node = self.doc.importNode(node, deep=True)
        layer.appendChild(imported_node)
        return imported_node

    def import_from_doc(
        self, import_doc: Document, elid: str, layerid: str
    ) -> Element:
        el = extract_element(import_doc, elid)

        old_el = self.doc.getElementById(get_id(el))

        if (
            old_el is not None
            and old_el.getAttribute("data-already-imported") == "true"
        ):
            assertion_id = (
                self.doc.documentElement.getAttribute("id")  # type:ignore
            )
            assert old_el is None, (
                f"Importing element failed: document "
                f"'{assertion_id}' "
                f"already has an element '{elid}'"
            )
        elif old_el is not None:
            return old_el

        layer = get_layer(self.doc, layerid)
        imported_node = self.doc.importNode(el, deep=True)
        assert isinstance(imported_node, Element)
        imported_node.setIdAttribute("id")
        imported_node.setAttribute("data-already-imported", "true")
        layer.appendChild(imported_node)

        # Handle href and url(#id)...
        for child in imported_node.getElementsByTagName("*"):
            for k, v in child.attributes.items():
                refs = []

                if k == "href":
                    found = [v]
                else:
                    found = URL_FUNC_RE.findall(v)

                for ref in found:
                    ref = ref.strip()
                    if ref.startswith("data:"):
                        continue
                    if not ref.startswith("#"):
                        raise Exception(
                            f"""Trying to import something from a real
                        file url {ref=}; please don't do that, it's
                        difficult to program correctly.""".replace(
                                "\n", " "
                            ).replace("  ", " ")
                        )
                    refs.append(ref.removeprefix("#"))

                if len(refs) > 0:
                    defs_id = get_defs(self.doc)
                    for ref in refs:
                        self.import_from_doc(import_doc, ref, defs_id)

        return imported_node

    def replace_element(self, import_doc: Document, elid: str) -> Element:
        el = extract_element(import_doc, elid)
        imported_node = self.doc.importNode(el, deep=True)

        replaced = self.doc.getElementById(elid)
        assert replaced is not None

        parent_node = replaced.parentNode
        assert isinstance(parent_node, Element)
        parent_node.insertBefore(imported_node, replaced)
        parent_node.removeChild(replaced)

        imported_node.setIdAttribute("id")
        for el in imported_node.getElementsByTagName("*"):
            if get_id(el):
                el.setIdAttribute("id")

        return imported_node

    def replace_broken_tspans_with_old(
        self, old_doc: Document, elid: str
    ) -> None:
        # It is unlikely this function will be used for anything else, but if
        # it does, rename it to something like "replace_element_children"
        old_el = extract_element(old_doc, elid)
        if old_el.getAttribute("data-modified-text") != "true":
            return
        new_container = self.doc.getElementById(elid)
        assert new_container is not None
        remove_child_nodes(new_container)
        for child in old_el.childNodes:
            if not isinstance(child, Element):
                continue
            imported_child = self.doc.importNode(child, deep=True)
            imported_child.setIdAttribute("id")
            new_container.appendChild(imported_child)

        for el in new_container.getElementsByTagName("*"):
            if get_id(el):
                el.setIdAttribute("id")

    def make_layer(
        self, layerid: str, above_this: Element | None = None
    ) -> Element:
        root: Element | None = self.doc.documentElement
        assert root is not None
        layer = self.doc.createElement("g")
        set_id(layer, layerid)
        layer.setAttributeNS("inkscape", "inkscape:groupmode", "layer")
        if above_this is not None:
            before_this = above_this.nextSibling
            assert isinstance(before_this, (Element, Comment, Text))
        else:
            before_this = None
        root.insertBefore(layer, before_this)

        return layer

    def make_cursor_box(self, node: Element) -> str:
        wl = self.get_working_layer()
        doc = wl.ownerDocument
        assert doc is not None

        text_css = get_css(node)
        shape_inside_id = (
            text_css["shape-inside"]
            .strip()
            .removeprefix("url(#")
            .removesuffix(")")
            .strip()
        )

        text_transform = node.getAttribute("transform") or ""

        cursor_id = self.new_id("text_box")
        text_box = doc.getElementById(shape_inside_id)
        assert text_box is not None
        cursor = text_box.cloneNode(True)
        assert cursor is not None
        set_id(cursor, cursor_id)
        cursor.setAttribute("style", "opacity:0.3;")
        self.tb_removed.add(cursor_id)
        cursor.setAttribute("transform", text_transform)

        wl.appendChild(cursor)

        return cursor_id

    def add_hard_hyphens(self) -> None:
        if not any(SOFT_HYPHEN in s.data for s in get_text(self.doc)):
            return

        old_doc = self.doc

        # Make an inkscape context just to "break" tspans into old-style rows
        with self.inkscape(protect_tspans=False):
            pass

        # Find where soft hyphens matter after Inkscape refactored tspans
        countdowns = step_count_soft_hyphens_that_linebreak(self.doc)

        if len(countdowns) == 0 or countdowns[0] == 0:
            return

        # Remove soft-hyphens in the old SVG doc, except where they break lines
        old_doc = remove_soft_hyphens_except_at_linebreak(old_doc, countdowns)

        self.doc = old_doc

        # Let Inkscape refactor the tspans from the modified old source;
        # we only have left soft hyphens at the end of rows, so their `dx`
        # nonsense doesn't matter.
        # INKSCAPE WILL INSERT UNHANDLEABLE DATA FOR `dx` or CSS char width
        # stuff when soft hyphens are present; if "shape-inside" is removed,
        # these WILL MESS UP THE TEXT by having GAPS where the soft-hyphens are
        # or HAVE been (because it's in `dx`). Actually handling this is too
        # difficult, and so we do these two passes instead of just one; the
        # first pass above collects data about where linebreaks will happen,
        # and then we do this second pass so that soft hyphens inside text,
        # where they should be zero-width, don't get `dx`-widened.
        with self.inkscape(protect_tspans=False):
            pass

        for element in self.doc.getElementsByTagName("text"):
            for textnode in get_text(element):
                if SOFT_HYPHEN not in textnode.data:
                    continue
                textnode.data = textnode.data.replace(SOFT_HYPHEN, "-")

            # remove bounding box; the tspans have been cut down to size by
            # inkscape, and do not technically need `shape-inside`; this is
            # the pre-SVG2 behavior. HOWEVER, the added hyphens we will insert
            # WILL sometimes go outside these old boundaries, so beware.
            css = get_css(element)
            if "shape-inside" in css:
                del css["shape-inside"]
                set_css(element, css)

    def out_of_bounds(self, dims: Dimensions) -> bool:
        # Something is out of bounds if its center point is out of bounds
        c = center_point(dims)
        # print(f"{dims=}, {c=}, {self.width=}, {self.height=}")
        if c.x < 0 or c.x > self.width or c.y < 0 or c.y > self.height:
            return True

        return False
