"""The ``subfigure`` directive, and its layout parsing/validation."""

from __future__ import annotations

import math
import string

from docutils import nodes
from docutils.parsers.rst import directives
from docutils.transforms.misc import ClassAttribute
from sphinx import addnodes
from sphinx.application import Sphinx
from sphinx.util.docutils import SphinxDirective
from sphinx.util.typing import ExtensionMetadata

from . import __version__
from .tr_html import setup_html
from .tr_latex import setup_latex

# resolved by Sphinx's ``DefaultSubstitutions`` transform, unless the document defines them
_SPHINX_DEFAULT_SUBSTITUTIONS = frozenset(
    {"version", "release", "today", "translation progress"}
)


def setup(app: Sphinx) -> ExtensionMetadata:
    """Setup the extension."""
    app.add_directive("subfigure", SubfigureDirective)
    setup_html(app)
    setup_latex(app)
    return {
        "version": __version__,
        "parallel_read_safe": True,
        "parallel_write_safe": True,
    }


class SubfigureDirective(SphinxDirective):
    """A sphinx directive to create sub-figures."""

    has_content = True
    required_arguments = 0
    optional_arguments = 1  # the subfigure layout (defaults to 1)
    final_argument_whitespace = True
    option_spec = {
        "layout-sm": directives.unchanged,
        "layout-lg": directives.unchanged,
        "layout-xl": directives.unchanged,
        "layout-xxl": directives.unchanged,
        "subcaptions": lambda x: directives.choice(x, ("above", "below")),
        # unitless width and gap values are not valid CSS, so default them to px
        "width": lambda x: directives.length_or_percentage_or_unitless(x, "px"),
        "align": lambda x: directives.choice(x, ("left", "center", "right")),
        "gap": lambda x: directives.length_or_percentage_or_unitless(x, "px"),
        "name": directives.unchanged,
        "class": directives.class_option,
        "class-grid": directives.class_option,
        "class-area": directives.class_option,
    }

    def run(self) -> list[nodes.Element]:
        """Run the directive."""
        self.assert_has_content()
        # note the attribute value is a string, not a bool,
        # so that its doctree serialization is stable across docutils versions
        figure_node = nodes.figure(
            is_subfigure="true",
            classes=["sphinx-subfigure"] + self.options.get("class", []),
            grid_classes=self.options.get("class-grid", []),
            area_classes=self.options.get("class-area", []),
        )
        self.set_source_info(figure_node)
        for attribute_name in ("align", "width", "gap", "subcaptions"):
            if attribute_name in self.options:
                figure_node.attributes[attribute_name] = self.options[attribute_name]
        self.add_name(figure_node)
        self.state.nested_parse(self.content, self.content_offset, figure_node)

        number_of_images = 0
        has_caption = False
        highlights: list[addnodes.highlightlang] = []
        for idx, child in enumerate(list(figure_node)):
            if isinstance(child, nodes.image):
                child["subfigure_area"] = self._area_identifier(number_of_images)
                number_of_images += 1
            elif isinstance(child, nodes.comment):
                figure_node.remove(child)
            elif isinstance(child, nodes.pending) and child.transform is ClassAttribute:
                # Keep rst-class next to its target until docutils applies it.
                continue
            elif isinstance(child, addnodes.highlightlang):
                # Sphinx processes highlight after the figure layout transforms.
                figure_node.remove(child)
                highlights.append(child)
            elif (
                isinstance(child, nodes.paragraph)
                and child.children
                and isinstance(child[0], nodes.image)
            ):
                images = []
                for sub in child:
                    if not isinstance(sub, nodes.image):
                        # allow whitespace between images, but do not silently
                        # discard any other inline content
                        if isinstance(sub, nodes.Text) and not sub.astext().strip():
                            continue
                        raise self.error(
                            "Invalid subfigure content "
                            f"(non-image content within an image paragraph: {sub.astext()!r})"
                        )
                    images.append(sub)
                    sub["subfigure_area"] = self._area_identifier(number_of_images)
                    number_of_images += 1
                child.replace_self(images)
            elif self._is_substitution_paragraph(child):
                raise self.error(
                    "Invalid subfigure content (substitution images are not supported; "
                    "use image directives or MyST images directly)"
                )
            elif isinstance(child, nodes.paragraph):
                if has_caption:
                    raise self.error("Invalid subfigure content (multiple captions)")
                # the second positional argument is the caption's text:
                # pass it empty, so a first child that is inline markup
                # is kept as a node rather than turned into its XML string
                caption = nodes.caption(child.rawsource, "", *child.children)
                caption.source = child.source
                caption.line = child.line
                child.replace_self(caption)
                has_caption = True
            else:
                # some nodes (e.g. a rubric) carry no line number of their own
                line = child.line or self.lineno
                raise self.error(
                    "Invalid subfigure content; must contain only images and single caption, "
                    f"item {idx + 1} is neither (line {line})"
                )

        if not number_of_images:
            raise self.error("Invalid subfigure content (no images found)")
        if isinstance(figure_node[-1], nodes.pending):
            raise self.error(
                "Invalid subfigure content (rst-class must precede an image or caption)"
            )
        layout_string = self.arguments[0] if self.arguments else 1
        figure_node["layout"] = {}
        figure_node["layout"]["default"] = self.generate_layout(
            layout_string, number_of_images
        )
        for size in ("sm", "lg", "xl", "xxl"):
            layout_opt = f"layout-{size}"
            if self.options.get(layout_opt):
                figure_node["layout"][size] = self.generate_layout(
                    self.options.get(layout_opt), number_of_images, ltype=layout_opt
                )

        # Keep the figure first so an outer rst-class still targets it.
        return [figure_node, *highlights]

    def _is_substitution_paragraph(self, node: nodes.Node) -> bool:
        """Whether a paragraph is a row of would-be substitution images.

        That is a paragraph holding only substitution references
        (``|img|``, or linked ``|img|_``) and whitespace,
        at least one of which is not known to be text.
        Substitutions are not resolved until after the directive runs,
        so ``|img| |img|`` would otherwise be misread as the caption.
        A caption that merely *uses* a substitution (``version |version|``),
        or is made only of text substitutions (``|version|``), is not matched.
        """
        if not isinstance(node, nodes.paragraph):
            return False
        refnames: list[str] = []
        for sub in node.children:
            if (
                isinstance(sub, nodes.reference)
                and len(sub.children) == 1
                and isinstance(sub[0], nodes.substitution_reference)
            ):
                sub = sub[0]
            if isinstance(sub, nodes.substitution_reference):
                refnames.append(sub["refname"])
            elif not (isinstance(sub, nodes.Text) and not sub.astext().strip()):
                return False
        return any(not self._is_text_substitution(name) for name in refnames)

    def _is_text_substitution(self, refname: str) -> bool:
        """Whether a substitution is known, at this point, to resolve to text only.

        That is one defined above (or in ``rst_prolog``) without an image
        or a nested substitution, or one of Sphinx's default substitutions.
        One defined further down the document is not known yet.
        """
        document = self.state.document
        # the same lookup as docutils' ``Substitutions`` transform
        key = (
            refname
            if refname in document.substitution_defs
            else document.substitution_names.get(refname.lower())
        )
        definition = document.substitution_defs.get(key) if key else None
        if definition is not None:
            return not any(
                definition.findall(
                    lambda n: isinstance(n, (nodes.image, nodes.substitution_reference))
                )
            )
        return refname in _SPHINX_DEFAULT_SUBSTITUTIONS

    def _area_identifier(self, index: int) -> str:
        """Return the area identifier (A-Z) for an image index."""
        if index >= len(string.ascii_uppercase):
            raise self.error(
                "Invalid subfigure content "
                f"(maximum of {len(string.ascii_uppercase)} images exceeded)"
            )
        return string.ascii_uppercase[index]

    def generate_layout(
        self,
        layout_string: str,
        items: int,
        ltype: str = "layout",
        validate: bool = True,
    ) -> list[list[str]]:
        """Generate a layout from a string."""
        layout = self._generate_layout(layout_string, items)
        if validate:
            self._validate_layout(layout, items, ltype)
        return layout

    def _validate_layout(
        self, layout: list[list[str]], items: int, ltype="layout"
    ) -> None:
        """Validate a layout.

        Validated according to https://www.w3.org/TR/css3-grid-layout/#grid-template-areas-property:
        - All areas must be named A-Z.
        - All areas must form a single filled-in rectangle
        """

        prefix = f"Invalid subfigure {ltype}"

        area_indices: dict[str, set[tuple[int, int]]] = {}

        # check all rows have the same number of columns, and retrieve indices of each area
        if not layout:
            raise self.error(f"{prefix} (empty)")
        for rid, row in enumerate(layout):
            if not row:
                raise self.error(f"{prefix} (empty row)")
            if len(row) != len(layout[0]):
                raise self.error(f"{prefix} (row length mismatch)")
            for cid, area in enumerate(row):
                if area != ".":
                    area_indices.setdefault(area, set()).add((rid, cid))

        available_areas = {string.ascii_uppercase[i] for i in range(items)}
        used_areas = set(area_indices)

        # check all areas are used in the layout
        missing_areas = available_areas - used_areas
        if missing_areas:
            raise self.error(f"{prefix} (missing areas {missing_areas})")

        # check all areas correspond to an item
        additional_areas = used_areas - available_areas
        if additional_areas:
            raise self.error(f"{prefix} (invalid areas {additional_areas})")

        # Check that all area_indices form single filled-in rectangles
        for area, indices in area_indices.items():
            if len(indices) == 1:
                continue
            x0, y0 = min(x for x, _ in indices), min(y for _, y in indices)
            x1, y1 = max(x for x, _ in indices), max(y for _, y in indices)
            expected_indices = {
                (x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)
            }
            if expected_indices != indices:
                raise self.error(f"{prefix} (area {area} is not a single rectangular)")

    def _generate_layout(self, layout_string: str, items: int) -> list[list[str]]:
        """Generate a figure layout from a string."""
        layout = []

        # if an integer is given, generate a layout with this many columns
        # this is similar to the CSS: grid-template-columns: repeat(columns, 1fr)
        try:
            layout_columns = int(layout_string)
        except ValueError:
            pass
        else:
            if layout_columns < 1:
                raise self.error(
                    "Invalid subfigure layout (number of columns must be positive)"
                )
            for row in range(math.ceil(items / layout_columns)):
                layout.append([])
                for col in range(layout_columns):
                    if (row * layout_columns) + col > items - 1:
                        area = "."
                    else:
                        area = string.ascii_uppercase[(row * layout_columns) + col]
                    layout[row].append(area)
            return layout

        # if a string is given, parse it as a grid layout, with rows delimited by "|",
        # ignore spaces, named areas A-Z and empty areas are filled with "."
        # spaces are ignored, so they can be used for visual alignment
        return [
            [col for col in row_string if not col.isspace()]
            for row_string in layout_string.split("|")
        ]
