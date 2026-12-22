# PyInstaller spec for Curvis. Build with:
#     uv run --group build pyinstaller packaging/curvis.spec --noconfirm
# Output: dist/Curvis/ (Windows, Linux) or dist/Curvis.app (macOS).
# A one-folder build is used because it starts much faster than a one-file build.

import re
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent  # noqa: F821 (defined by PyInstaller)
VERSION = re.search(
    r'__version__ = "([^"]+)"', (ROOT / "src" / "curvis" / "__init__.py").read_text()
).group(1)
# macOS wants digits only (0.1.0b1 -> 0.1.0); the full version stays in the file names.
NUMERIC_VERSION = re.match(r"\d+(\.\d+)*", VERSION).group(0)
BUNDLE_ID = "org.curvis.Curvis"
DOCUMENT_TYPE = "org.curvis.project"  # macOS type identifier of .cvp files

# Icons for every platform, rendered from src/curvis/ui/icons/curvis_dark.svg.
sys.path.insert(0, str(ROOT / "packaging"))
from make_icons import make_icons  # noqa: E402

ICONS = make_icons(ROOT / "build" / "icons")

# Qt modules Curvis does not use. PyInstaller only bundles what is imported, but these
# keep a stray import (or a hook) from pulling in hundreds of MB.
EXCLUDES = [
    "tkinter",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.Qt3DCore",
    "PySide6.QtMultimedia",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtDesigner",
    "PySide6.QtPdf",
    "pyarrow.flight",
    "pyarrow._flight",
    "pyarrow._s3fs",
    "pyarrow.tests",
    "yaml",
]

# Files that the hooks collect but Curvis never loads. Matched on the path in the bundle.
DROP = [
    "libarrow_flight",  # pyarrow.flight (RPC)
    "libarrow_s3",  # S3 file system
    "pyarrow/include",  # C++ headers
    "pyarrow/tests",
    "libqtvirtualkeyboardplugin",  # pulls in Qt Quick and QML
    "imageformats/libqpdf",  # pulls in Qt PDF
    "imageformats/qpdf",
    "Qt6VirtualKeyboard",
    "Qt6Quick",
    "Qt6Qml",
    "Qt6Pdf",
]


def keep(entry):
    path = entry[0].replace("\\", "/")
    return not any(part in path for part in DROP)


# Curvis imports some of its own modules by name (the built-in analyses, scheduler
# jobs), which PyInstaller cannot see: bundle all of them, and with them the libraries
# they import inside functions (lmfit). packaging/check_bundle.py checks it.
sys.path.insert(0, str(ROOT / "src"))
from PyInstaller.utils.hooks import collect_submodules  # noqa: E402

HIDDEN_IMPORTS = [
    *collect_submodules("curvis"),
    # savefig(format="pdf" / "svg") loads these backends by name (PDF and SVG export).
    "matplotlib.backends.backend_pdf",
    "matplotlib.backends.backend_svg",
]

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT / "src")],
    datas=[
        (str(ROOT / "src" / "curvis" / "ui" / "icons"), "curvis/ui/icons"),
        # The bundled chart fonts with their licences (curvis.charts.fonts).
        (str(ROOT / "src" / "curvis" / "charts" / "font_files"), "curvis/charts/font_files"),
        # The print profile of a CMYK TIFF.
        (
            str(ROOT / "src" / "curvis" / "charts" / "print_profiles"),
            "curvis/charts/print_profiles",
        ),
    ],
    hiddenimports=HIDDEN_IMPORTS,
    excludes=EXCLUDES,
    noarchive=False,
)
a.binaries = [b for b in a.binaries if keep(b)]
a.datas = [d for d in a.datas if keep(d)]
pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Curvis" if sys.platform != "linux" else "curvis",
    console=False,
    icon=str(ICONS["ico"]) if sys.platform == "win32" else None,
    disable_windowed_traceback=False,
    argv_emulation=False,
    upx=False,
)

coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    upx=False,
    name="Curvis",
)

if sys.platform == "darwin":
    app = BUNDLE(  # noqa: F821
        coll,
        name="Curvis.app",
        bundle_identifier=BUNDLE_ID,
        icon=str(ICONS["icns"]),
        version=NUMERIC_VERSION,
        info_plist={
            "CFBundleName": "Curvis",
            "CFBundleDisplayName": "Curvis",
            "CFBundleShortVersionString": NUMERIC_VERSION,
            "CFBundleVersion": NUMERIC_VERSION,
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": False,  # allow dark mode
            "LSMinimumSystemVersion": "12.0",
            # .cvp project files open in Curvis.
            "CFBundleDocumentTypes": [
                {
                    "CFBundleTypeName": "Curvis project",
                    "CFBundleTypeRole": "Editor",
                    "LSHandlerRank": "Owner",
                    "CFBundleTypeIconFile": ICONS["icns"].name,
                    "LSItemContentTypes": [DOCUMENT_TYPE],
                }
            ],
            "UTExportedTypeDeclarations": [
                {
                    "UTTypeIdentifier": DOCUMENT_TYPE,
                    "UTTypeIconFile": ICONS["icns"].name,
                    "UTTypeDescription": "Curvis project",
                    "UTTypeConformsTo": ["public.data", "public.content"],
                    "UTTypeTagSpecification": {
                        "public.filename-extension": ["cvp"],
                        "public.mime-type": ["application/x-curvis-project"],
                    },
                }
            ],
        },
    )
