"""LaTeX support: post-transform and subfigure-environment nodes/visitors."""

from __future__ import annotations

import string

from docutils import nodes
from sphinx.application import Sphinx
from sphinx.transforms.post_transforms import SphinxPostTransform
from sphinx.writers.latex import LaTeXTranslator


def setup_latex(app: Sphinx) -> None:
    """Setup the extension for LaTeX building."""
    app.add_latex_package("subcaption")
    app.add_post_transform(SubfigureLaTexTransform)
    app.add_node(
        SubfigureEnvLatex,
        latex=(visit_subfigure_grid_latex, depart_subfigure_grid_latex),
    )


class SubfigureEnvLatex(nodes.General, nodes.Element):
    """Node for subfigure grid, added only for LaTeX."""


def visit_subfigure_grid_latex(self: LaTeXTranslator, node: SubfigureEnvLatex) -> None:
    """Visit subfigure grid node."""
    figure = node.parent
    # Sphinx already sets the line width for wrapfigures and figures in tables.
    length = r"\linewidth"
    if (
        "width" in figure
        and not self.table
        and figure.get("align") not in {"left", "right"}
        and (width := self.latex_image_length(figure["width"]))
    ):
        length = rf"\dimexpr {width}\relax"
    self.body.append(r"\begin{subfigure}{" + str(node["width"]) + length + "}\n")
    self.body.append("\\centering\n")
    if "caption" in node and node["caption-align"] == "above":
        self.body.append("\\caption{" + self.escape(node["caption"]) + "}\n")


def depart_subfigure_grid_latex(self: LaTeXTranslator, node: SubfigureEnvLatex) -> None:
    """Depart subfigure grid node."""
    if "caption" in node and node["caption-align"] == "below":
        self.body.append("\\caption{" + self.escape(node["caption"]) + "}\n")
    self.body.append("\\end{subfigure}\n")
    if node.get("new-row"):
        self.body.append("\n")


class SubfigureLaTexTransform(SphinxPostTransform):
    """Transform subfigure containers into the HTML specific AST structures."""

    default_priority = 199
    formats = ("latex",)

    def run(self) -> None:
        """Run the transform."""

        for fig_node in self.document.findall(nodes.figure):
            if "is_subfigure" not in fig_node.attributes:
                continue
            layout = fig_node["layout"]["default"]
            if not layout:
                continue
            # if the layout is a simple progression of areas,
            # we can use just the subfigure environment to create a grid
            progression = True
            next_index = 0
            flattened: list[list] = []
            for row in layout:
                # only areas started in this row may be merged as column spans,
                # so that multi-row (vertical) spans are not misread as wider columns
                row_start = len(flattened)
                for area in row:
                    if area == ".":
                        continue
                    if len(flattened) > row_start and flattened[-1][0] == area:
                        # the area spans multiple columns of this row
                        flattened[-1][1] += 1
                    elif (
                        next_index < len(string.ascii_uppercase)
                        and area == (string.ascii_uppercase[next_index])
                    ):
                        flattened.append([area, 1, False])
                        next_index += 1
                    else:
                        progression = False
                        break
                if not progression:
                    break
                if flattened:
                    # mark the last area of the row, to start a new row after it
                    flattened[-1][2] = True

            if not progression or not flattened:
                # the layout cannot be represented as a simple grid of subfigures,
                # so leave the figure to render as a plain figure of images
                continue

            # no new row after the final area
            flattened[-1][2] = False

            width = round(0.99 / len(layout[0]), 3)

            children = []
            subfigs = 0
            for child in fig_node:
                if isinstance(child, nodes.caption):
                    children.append(child)
                else:
                    subcaption_node = SubfigureEnvLatex(
                        width=round(width * flattened[subfigs][1], 3)
                    )
                    if flattened[subfigs][2]:
                        subcaption_node["new-row"] = True
                    subfigs += 1
                    if fig_node.get("subcaptions") and child.get("alt"):
                        subcaption_node["caption-align"] = fig_node["subcaptions"]
                        subcaption_node["caption"] = child["alt"]
                    subcaption_node += child
                    children.append(subcaption_node)
            # Slice assignment also sets the parent of each new subfigure.
            fig_node[:] = children
