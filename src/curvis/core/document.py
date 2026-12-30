"""The document: tables, calculations, analyses, graphs, layouts, constants and settings of a
project, its change log and undo stack."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from curvis.analysis.anchored import Names
from curvis.analysis.base import Analysis
from curvis.charts.images import ProjectImage
from curvis.charts.layout import LayoutSpec
from curvis.charts.spec import ChartSpec
from curvis.charts.style import SavedStyle
from curvis.core.calculations import Calculation
from curvis.core.change_log import ChangeLog
from curvis.core.commands import Command
from curvis.core.constants import JsonValue, ProjectConstant
from curvis.core.undo_stack import UndoStack
from curvis.data import Table, new_id
from curvis.data.names import name_key

if TYPE_CHECKING:
    from curvis.analysis.fit.user import UserEquation
    from curvis.core.linked_projects import LinkedProject
    from curvis.data.plate import PlateLayout


@dataclass
class Document:
    """A project document. Change it only through :meth:`execute` with a command."""

    name: str = "Untitled"
    tables: list[Table] = field(default_factory=list)
    constants: list[ProjectConstant] = field(default_factory=list)
    calculations: list[Calculation] = field(default_factory=list)
    analyses: list[Analysis] = field(default_factory=list)
    graphs: list[ChartSpec] = field(default_factory=list)
    layouts: list[LayoutSpec] = field(default_factory=list)
    """The pages with several graphs, in the order of their tabs."""
    images: list[ProjectImage] = field(default_factory=list)
    """The images imported for the layouts, in the order they came."""
    linked: list[LinkedProject] = field(default_factory=list)
    """The other projects that graphs were copied from, with the copied tables."""
    settings: dict[str, JsonValue] = field(default_factory=dict)
    styles: list[SavedStyle] = field(default_factory=list)
    """The styles saved in this project (Match style), in the order they were saved."""
    plate_layouts: list[PlateLayout] = field(default_factory=list)
    """The plate layouts saved in this project, in the order saved."""
    equations: list[UserEquation] = field(default_factory=list)
    """The equations saved in this project (user-defined fits), in the order saved."""
    change_log: ChangeLog = field(default_factory=ChangeLog)
    id: str = field(default_factory=new_id)
    undo_stack: UndoStack = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self.undo_stack = UndoStack(self)

    def execute(self, command: Command) -> None:
        """Run ``command``, put it on the undo stack and log it."""
        self.undo_stack.push(command)

    def undo(self) -> None:
        self.undo_stack.undo()

    def redo(self) -> None:
        self.undo_stack.redo()

    def table(self, table_id: str) -> Table:
        """The table with ``table_id``, also one copied from another project; raises
        ``KeyError`` if there is none."""
        for table in self.all_tables:
            if table.id == table_id:
                return table
        raise KeyError(table_id)

    @property
    def all_tables(self) -> list[Table]:
        """The tables of the project, then those copied from other projects."""
        return [*self.tables, *(t for p in self.linked for t in p.tables)]

    def linked_of(self, table_id: str) -> LinkedProject | None:
        """The other project that the table ``table_id`` was copied from, if any."""
        return next((p for p in self.linked if table_id in p.table_ids), None)

    def table_label(self, table_id: str) -> str:
        """The name of a table, after that of the other project if it is from one."""
        name, project = self.table(table_id).name, self.linked_of(table_id)
        return f"{project.name}: {name}" if project is not None else name

    def table_index(self, table_id: str) -> int:
        """Position of ``table_id`` in the project's own tables; raises ``KeyError`` if it is not
        one of them."""
        for i, table in enumerate(self.tables):
            if table.id == table_id:
                return i
        raise KeyError(table_id)

    def table_by_name(self, name: str) -> Table | None:
        """The table called ``name`` (ignoring case), or ``None``."""
        key = name_key(name)
        return next((t for t in self.tables if name_key(t.name) == key), None)

    def calculation(self, calculation_id: str) -> Calculation:
        """The calculation with ``calculation_id``; raises ``KeyError`` if there is none."""
        for calculation in self.calculations:
            if calculation.id == calculation_id:
                return calculation
        raise KeyError(calculation_id)

    def calculation_of(self, column_id: str) -> Calculation | None:
        """The calculation that fills the column ``column_id``, or ``None``."""
        for calculation in self.calculations:
            if calculation.output_for(column_id) is not None:
                return calculation
        return None

    def is_calculated(self, column_id: str) -> bool:
        """True if the column ``column_id`` is a calculated column."""
        return self.calculation_of(column_id) is not None

    def names_in(self, analysis_id: str) -> Names | None:
        """The names of columns and groups in the results of an analysis (None: it or its
        table was deleted), to look up anchored values."""
        try:
            analysis = self.analysis(analysis_id)
            return Names.of(self.table(analysis.table_id), analysis)
        except KeyError:
            return None

    def constant(self, constant_id: str) -> ProjectConstant:
        """The project constant with ``constant_id``; raises ``KeyError`` if there is none."""
        for constant in self.constants:
            if constant.id == constant_id:
                return constant
        raise KeyError(constant_id)

    def analysis(self, analysis_id: str) -> Analysis:
        """The analysis with ``analysis_id``; raises ``KeyError`` if there is none."""
        for analysis in self.analyses:
            if analysis.id == analysis_id:
                return analysis
        raise KeyError(analysis_id)

    def analyses_of(self, table_id: str) -> list[Analysis]:
        """The analyses whose source is the table ``table_id``, in the order they were made."""
        return [a for a in self.analyses if a.table_id == table_id]

    def graph(self, graph_id: str) -> ChartSpec:
        """The graph with ``graph_id``; raises ``KeyError`` if there is none."""
        for graph in self.graphs:
            if graph.id == graph_id:
                return graph
        raise KeyError(graph_id)

    def layout(self, layout_id: str) -> LayoutSpec:
        """The layout with ``layout_id``; raises ``KeyError`` if there is none."""
        for layout in self.layouts:
            if layout.id == layout_id:
                return layout
        raise KeyError(layout_id)

    def image(self, image_id: str) -> ProjectImage:
        """The image with ``image_id``; raises ``KeyError`` if there is none."""
        for image in self.images:
            if image.id == image_id:
                return image
        raise KeyError(image_id)

    def layouts_with(self, graph_ids: Collection[str]) -> list[LayoutSpec]:
        """The layouts that show any of the graphs ``graph_ids``."""
        return [x for x in self.layouts if any(g in graph_ids for g in x.graph_ids)]

    def style(self, style_id: str) -> SavedStyle:
        """The project's saved style ``style_id``; raises ``KeyError`` if there is none."""
        for style in self.styles:
            if style.id == style_id:
                return style
        raise KeyError(style_id)

    def equation(self, equation_id: str) -> UserEquation:
        """The project's saved equation ``equation_id``; raises ``KeyError`` if none."""
        for equation in self.equations:
            if equation.id == equation_id:
                return equation
        raise KeyError(equation_id)

    def graphs_of(self, table_id: str) -> list[ChartSpec]:
        """The graphs of the table ``table_id``, in the order they were made."""
        return [g for g in self.graphs if g.table_id == table_id]
