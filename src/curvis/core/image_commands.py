"""Commands for the images of a project: import them, and delete one (also from the layouts
that show it). Placing, cropping and resizing them are changes of a panel
(:mod:`curvis.core.layout_commands`)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from curvis.charts.images import ProjectImage
from curvis.charts.layout import Panel
from curvis.core.commands import Command, CommandError, CommandGroup

if TYPE_CHECKING:
    from curvis.charts.layout import LayoutSpec
    from curvis.core.document import Document


class AddImage(Command):
    """Put ``image`` in the project, after the others."""

    def __init__(self, image: ProjectImage) -> None:
        self.image = image

    def do(self, doc: Document) -> None:
        if any(i.id == self.image.id for i in doc.images):
            raise CommandError("The image is already in the project.")
        doc.images = [*doc.images, self.image]

    def undo(self, doc: Document) -> None:
        doc.images = [i for i in doc.images if i.id != self.image.id]

    @property
    def summary(self) -> str:
        return f"Import image '{self.image.name}'"

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return (self.image.id,)


class RemoveImage(Command):
    """Delete an image from the project and from the layouts that show it."""

    def __init__(self, image: ProjectImage) -> None:
        self.image = image
        self._images: list[ProjectImage] = []
        self._layouts: list[LayoutSpec] = []

    def do(self, doc: Document) -> None:
        if all(i.id != self.image.id for i in doc.images):
            raise CommandError("There is no such image.")
        self._images, self._layouts = doc.images, doc.layouts
        doc.images = [i for i in doc.images if i.id != self.image.id]
        doc.layouts = [x.without_images({self.image.id}) for x in doc.layouts]

    def undo(self, doc: Document) -> None:
        doc.images, doc.layouts = self._images, self._layouts

    @property
    def summary(self) -> str:
        return f"Delete image '{self.image.name}'"

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return (self.image.id,)


def import_images(
    doc: Document, images: Sequence[ProjectImage], layout_id: str = "", panels: Sequence[Panel] = ()
) -> Command:
    """A command that adds ``images`` to the project and, with ``panels``, puts them on a
    layout, as one undo step."""
    from curvis.core.layout_commands import SetLayout

    if not images:
        raise CommandError("There is no image to import.")
    commands: list[Command] = [AddImage(i) for i in images]
    one = len(images) == 1
    summary = commands[0].summary if one else f"Import {len(images)} images"
    if panels:
        try:
            layout = doc.layout(layout_id)
        except KeyError:
            raise CommandError("There is no such layout.") from None
        commands.append(SetLayout(layout.with_panels(panels), summary))
    return CommandGroup(summary, commands)


def remove_image(doc: Document, image_id: str) -> Command:
    """A command that deletes an image, also from the layouts. Undo brings all back."""
    try:
        return RemoveImage(doc.image(image_id))
    except KeyError:
        raise CommandError("There is no such image.") from None
