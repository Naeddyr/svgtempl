import math
import re

from collections import defaultdict
from functools import wraps
from svgtempl.actions import Act
from svgtempl.svg import get_rotation, get_scale_y
from svgtempl.xml import get_id, get_styles
from svgtempl.text import parse_markup, Style
from xml.dom.minidom import Element, Text
from typing import (
    cast,
    Any,
    Callable,
    Literal,
    Protocol,
    TypeVar,
    TYPE_CHECKING,
)
from weakref import WeakSet

if TYPE_CHECKING:
    from svgtempl.card import Card


# https://stackoverflow.com/a/69528375
class SelfAwareMethod(Protocol):
    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        ...


_SelfAwareMethod = TypeVar("_SelfAwareMethod", bound=SelfAwareMethod)


class DisableableSelfAwareMethod(Protocol):
    def __call__(
        self,
        *args: Any,
        disable_emptiness_check: bool = False,
        **kwargs: Any,
    ) -> Any:
        ...


_DisableableSelfAwareMethod = TypeVar(
    "_DisableableSelfAwareMethod", bound=DisableableSelfAwareMethod
)

TEMPLATE_BRACKETS_RE = re.compile(r"(?<!\\){([^{]*?)(?<!\\)}")


def inkscape_lock(f: SelfAwareMethod) -> SelfAwareMethod:
    """Prevent users and other code from manipulating Selections when
    Inkscape is doing changes at the same time."""

    @wraps(f)
    def wrapper(self, *args: Any, **kwargs: Any) -> Any:
        if self.card._lock is True:  # type: ignore
            raise Exception(
                f"Inkscape context: do "
                f"not run `{f.__name__}()` "  # type: ignore
                "inside an Inkscape context block because its "
                "result will be overridden when Inkscape finishes."
            )
        return f(self, *args, **kwargs)

    return wrapper


def assert_not_empty(
    f: SelfAwareMethod,
) -> DisableableSelfAwareMethod:
    """ """

    @wraps(f)
    def wrapper(
        self,
        *args: Any,
        disable_emptiness_check: bool = False,
        **kwargs: Any,
    ) -> Any:
        if disable_emptiness_check is False and len(self.nodes) == 0:
            raise Exception(
                f"Selection has no nodes: "
                f"when calling `{f.__name__}`, "  # type: ignore
                f"self.nodes was empty, either because an update after "
                "calling Inkscape could not find nodes with old IDs, "
                "or because another function filtered away everything."
            )
        return f(self, *args, **kwargs)

    return cast(DisableableSelfAwareMethod, wrapper)


class Selection:
    card: "Card"
    store: dict[str, tuple[str, ...]] = {}
    # List of all instances of this class, used to update them
    # when exiting an inkscape context so that they have up-to-date
    # SVG nodes
    _instances: WeakSet["Selection"] = WeakSet()

    def __init__(
        self,
        nodes: set[Element] | list[Element] | tuple[Element] | Element,
        classes: set[str] | list[str] | tuple[str, ...] | str = set(),
    ):
        self._instances.add(self)

        if isinstance(nodes, set):
            nodes = list(nodes)
        elif not isinstance(nodes, (list, tuple)):
            nodes = [nodes]

        new_nodes = []
        for x in nodes:
            if x not in new_nodes:
                new_nodes.append(x)

        self.nodes: tuple[Element, ...] = tuple(new_nodes)

        if isinstance(classes, str):
            classes = {classes}
        elif isinstance(classes, (tuple, list)):
            classes = set(classes)

        self.active_classes = classes

    @assert_not_empty
    def id_list(self) -> tuple[str, ...]:
        ret = set()
        for node in self.nodes:
            ret.add(get_id(node))
        return tuple(ret)

    @assert_not_empty
    def store_as(self, key: str) -> "Selection":
        # Convenience func to save ids if you don't want to interrupt a
        # function class chain
        self.store[key] = self.id_list()
        return self

    @assert_not_empty
    def retrieve(self, key: str) -> "Selection":
        return self.card.root_selection.find_ids(self.store[key])

    @classmethod
    def _update_instances(cls) -> None:
        for inst in list(cls._instances):
            inst._update()

    @inkscape_lock
    def _update(self) -> None:
        ids = self.id_list()
        root = self.card.doc.documentElement
        assert isinstance(root, Element)
        assert root is not None
        self.nodes = (root,)
        if len(ids) == 1 and ids[0] == get_id(root):
            return
        self.nodes = self.find_ids(ids).nodes

    # Chain template_func method calls together. Each returns a new
    # Selection object, with a set of XML nodes to be affected by
    # the next method call.

    @assert_not_empty
    def find_ids(
        self,
        ids: set[str] | list[str] | tuple[str, ...] | str,
        active_classes: set[str] = set(),
    ) -> "Selection":
        if isinstance(ids, str):
            ids = {ids}
        new_set: set[Element] = set()
        for id in ids:
            node = self.card.doc.getElementById(id)
            if isinstance(node, Element):
                new_set.add(node)
        return type(self)(new_set, active_classes)

    @assert_not_empty
    def find_class(self, *class_tag: str) -> "Selection":
        new_set = []
        for node in self.nodes:
            for sn in node.getElementsByTagName("*"):
                for snclass in sn.getAttribute("class").split():
                    if snclass in class_tag:
                        new_set.append(sn)
                        break
        return type(self)(new_set, self.active_classes | set(class_tag))

    find_classes = find_class

    @assert_not_empty
    def filter_class(self, class_tag: str) -> "Selection":
        new_set = []
        for node in self.nodes:
            if class_tag in node.getAttribute("class").split():
                new_set.append(node)
        return type(self)(new_set, self.active_classes | {class_tag})

    @assert_not_empty
    def find_elements(self, element_tag: str) -> "Selection":
        new_set = []
        for node in self.nodes:
            for sn in node.getElementsByTagName(element_tag):
                new_set.append(sn)
        return type(self)(new_set, self.active_classes)

    @assert_not_empty
    def filter_element(self, element_tag: str) -> "Selection":
        new_set = []
        for node in self.nodes:
            if node.tagName == element_tag:
                new_set.append(node)
        return type(self)(new_set, self.active_classes)

    @inkscape_lock
    @assert_not_empty
    def set_text_ink(self, text: str, paragraph_gap_scale=0.2) -> "Selection":
        # get styles
        text_icons_args: dict[str, tuple[str, float]] = {}

        # Parse text for light markup
        spans: list[tuple[Style, str]] = parse_markup(text)

        new_set = []
        text_box_alignments = []
        for node in self.nodes:
            if node.tagName != "text":
                continue

            node.setAttribute("data-modified-text", "true")

            font = get_styles(node, self.card.conv)
            assert font.size is not None
            scale = get_scale_y(node)
            size = font.size * scale

            # Handle {} templates:
            text = TEMPLATE_BRACKETS_RE.sub(self.card.bracket_handler, text)

            # Add new tspan and content nodes
            icon_placements, clone = self.card.add_tspans(
                node,
                spans,
                font,
                paragraph_gap_scale=paragraph_gap_scale,
            )

            text_id = get_id(node)

            # CHECKING FOR CUTOFF TEXT
            # The clone has all tspans broken up into characters
            # (glyphs + combining chars), then we just check if `query-all`
            # returns their id. if not, it's not being rendered -> text cutoff

            if (
                self.card.args.ignore_missing_text is False
                and clone is not None
            ):
                check_ids = []
                id_char_map = {}
                for tspan in clone.getElementsByTagName("tspan"):
                    tspanid = get_id(tspan)
                    cur = ""
                    for txtel in tspan.childNodes:
                        assert isinstance(txtel, Text)
                        cur += txtel.data

                    id_char_map[tspanid] = cur
                    check_ids.append(tspanid)

            if "vcenter" in (node.getAttribute("class") or "").split():
                text_box_id = self.card.make_cursor_box(node)
                text_box_alignments.append((text_id, text_box_id))

            if (
                self.card.args.ignore_missing_text is False
                and clone is not None
            ):
                cutoffs = []
                with self.card.inkscape(read_only=True) as ink:
                    q = ink.query()
                    # XXX check out of bounds clipping too
                    for id in check_ids:
                        if id not in q:
                            cutoffs.append(id_char_map[id])
                    if len(cutoffs) > 0:
                        print(
                            f"Text is cut off! {text_id=} {text=} "
                            f"is missing characters: "
                            f"[{''.join(cutoffs)}]"
                        )

                clone_parent = clone.parentNode
                assert clone_parent is not None
                clone_parent.removeChild(clone)

            for k, v in icon_placements.items():
                text_icons_args[k] = (v, size)

            # Return node because we did stuff to it
            new_set.append(node)
        self.nodes = tuple(new_set)
        with self.card.inkscape() as ink:
            for text_id, box_id in text_box_alignments:
                ink.align(
                    text_id,
                    box_id,
                    horizontal=None,
                    vertical="vcenter",
                )
        self.text_icons_ink(text_icons_args)
        return self

    @inkscape_lock
    def remove(self) -> "Selection":
        self.card.tb_removed.update(set(self.id_list()))
        self.nodes = tuple()
        return self

    def _remove(self) -> None:
        for node in self.nodes:
            if par := node.parentNode:
                par.removeChild(node)

    @inkscape_lock
    @assert_not_empty
    def set_attrib(
        self, attribs: dict[str, str | Callable[[str], str]]
    ) -> "Selection":
        """Set attributes of an element using a dict that replaces values.
        Instead of a value, you may provide a function that reads the original
        value and returns a string based on it."""
        for node in self.nodes:
            for k, v in attribs.items():
                assert (
                    k != "id"
                ), "Do not change or add ids with `set_attrib()`"
                if not isinstance(v, str):  # how do you check for a function
                    node.setAttribute(k, v(node.getAttribute(k)))
                else:
                    node.setAttribute(k, v)
        return self

    @inkscape_lock
    @assert_not_empty
    def _simple_transform_ink(
        self,
        action: Literal[Act.ROTATE, Act.TRANSLATE, Act.SCALE],
        args: float | tuple[float, float],
    ) -> "Selection":
        ids = self.id_list()

        with self.card.inkscape() as inkscape:
            # make a selection of all the id'd objects
            with inkscape.select(ids):
                # perform the transform actions,
                # so we don't need to do it manually
                if action == Act.ROTATE:
                    assert isinstance(args, float)
                    inkscape.action(action, str(args))
                elif action == Act.SCALE:
                    assert isinstance(args, float)
                    inkscape.action(action, str(args))
                elif action == Act.TRANSLATE:
                    assert isinstance(args, tuple)
                    assert len(args) == 2
                    inkscape.action(action, str(args[0]), str(args[1]))

        self.nodes = self.card.root_selection.find_ids(ids).nodes
        return self

    @inkscape_lock
    @assert_not_empty
    def add_icons_ink(self, icon_id: str) -> "Selection":
        icon = self.card.root_selection.find_ids(icon_id)
        if len(icon.nodes) < 1:
            raise Exception(f"Could not find icon '{icon_id}'")
        icon_el = icon.nodes[0]
        icon_id = get_id(icon_el)

        # anchor_pairs: list[tuple[str, str, float]] = []
        rotations: dict[str, tuple[float, set[str]]] = {}
        for node in self.nodes:
            dest_id = get_id(node)
            classes_ = node.getAttribute("class")
            if classes_ is not None:
                classes = set(s.strip() for s in classes_.split())
            rotation = get_rotation(node)
            rotations[dest_id] = rotation, classes

        with self.card.inkscape() as ink:
            for dest, (rot, classes) in rotations.items():
                clone_id = ink.clone(icon_id)

                # Flipping
                for active in self.active_classes:
                    for clss in classes:
                        if clss.startswith(active + "--"):
                            if clss == active + "--flip_h":
                                ink.flip_horizontal(clone_id)
                            elif clss == active + "--flip_v":
                                ink.flip_vertical(clone_id)

                # Resize
                if rot != 0.0:
                    # Get an unrotated destination so we resize correctly.
                    # For alignment doesn't matter, center stays center.
                    derotator = ink.clone(dest)
                    ink.rotate(derotator, -rot)
                    resizer = derotator
                else:
                    resizer = dest
                ink.resize_to(clone_id, resizer)
                if resizer != dest:
                    ink.remove(resizer)

                halign = "hcenter"
                valign = "vcenter"
                # Align to center
                for active in self.active_classes:
                    for clss in classes:
                        if clss.startswith(active + "--"):
                            if clss == active + "--align_left":
                                halign = "left"
                            elif clss == active + "--align_right":
                                halign = "right"
                            elif clss == active + "--align_top":
                                valign = "top"
                            elif clss == active + "--align_bottom":
                                valign = "bottom"
                ink.align(clone_id, dest, horizontal=halign, vertical=valign)

                # Rotate around center
                ink.rotate(clone_id, rot)

        return self

    @inkscape_lock
    def add_class(self, cls: str) -> "Selection":
        for node in self.nodes:
            classes = set((node.getAttribute("class") or "").split())
            classes.add(cls)
            node.setAttribute("class", " ".join(sorted(classes)))
        return self

    @inkscape_lock
    def remove_class(self, clss: str) -> "Selection":
        for node in self.nodes:
            classes = set((node.getAttribute("class") or "").split())
            classes.remove(clss)
            node.setAttribute("class", " ".join(sorted(classes)))
        self.active_classes - {clss}
        return self

    @inkscape_lock
    def text_icons_ink(
        self,
        dest_to_icon_map: dict[str, tuple[str, float]],
    ) -> None:
        with self.card.inkscape() as ink:
            q = ink.query()

        icon_to_dest: dict[str, list[str]] = defaultdict(list)

        for k, (v, height) in dest_to_icon_map.items():
            # Dimensions of the bounding box of the left zero-area bookend.
            # (This is x, y, 0, 0 because the bookend is a zero-width char.)
            if k + "_r" not in q:
                # Something's wrong and the later bookend is out of text bounds
                continue
            ldim = q[k + "_l"]
            # Dimensions of the bounding box of the placeholder middle glyph
            dim = q[k]
            # Right bookend
            rdim = q[k + "_r"]

            # Calculate the rotation and size using math. We know three things:
            # left and right bookend locations at the baseline corner of the
            # middle glyph + the middle of the character / bounding box
            dx = rdim.x - ldim.x
            dy = rdim.y - ldim.y

            theta = math.atan2(dy, dx)
            rot = theta * 180 / math.pi
            base_length = math.sqrt(dx * dx + dy * dy)

            cursor_id = self.card.add_cursor(dim, base_length, height, rot)
            icon_to_dest[v].append(cursor_id)

        for icon_id, dv in icon_to_dest.items():
            dests = self.card.root_selection.find_ids(dv, self.active_classes)

            dests.add_icons_ink(icon_id)

    def check_if_queryable(self) -> None:
        not_found = []
        with self.card.inkscape() as ink:
            q = ink.query()
            for node in self.nodes:
                id = get_id(node)
                if id not in q:
                    text = []
                    for t in node.childNodes:
                        if not isinstance(t, Text):
                            continue
                        if t.data == "〇":
                            text.append("[ICON_PLACEHOLDER]")
                        elif t.data == "\u200b":
                            text.append("[BOOKEND]")
                        else:
                            text.append(t.data)
                    not_found.append((id, "".join(text)))
        if len(not_found) == 0:
            return

        print(f"Some tspans did not render at all! {dict(not_found)}")
