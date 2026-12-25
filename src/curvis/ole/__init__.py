"""Figures in Word and PowerPoint documents that open in Curvis with a double-click (a trial;
ROADMAP.md, step 10.6b). Windows only: Microsoft's object embedding, OLE.

- :mod:`~curvis.ole.figure`: what a document holds: a small project and its picture.
- :mod:`~curvis.ole.emf`: the picture as Windows metafiles. Both work on every platform.
- :mod:`~curvis.ole.com`: COM objects in ``ctypes``, and the Windows functions used.
- :mod:`~curvis.ole.objects`: the object Word talks to, and the one on the clipboard.
- :mod:`~curvis.ole.server`: Curvis as started by Word, and copying.

Import the last three on Windows only.
"""

import sys

CLSID = "{C5B0B6B4-3C39-4C0E-9D0B-6A8E1F0D7A52}"
"""The class of the figures; packaging/windows/curvis.iss registers it."""
PROG_ID = "Curvis.Figure.1"
USER_TYPE = "Curvis figure"
AVAILABLE = sys.platform == "win32"


def started_by_a_document(argv: list[str]) -> bool:
    """Whether Windows started Curvis for a figure in a document."""
    return AVAILABLE and any(a.lower() in ("-embedding", "/embedding") for a in argv[1:])
