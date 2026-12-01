# Third-party software in Folio

Folio itself is licensed under the GNU Affero General Public License v3.0 (see `LICENSE`).
Source code: https://github.com/SlamHammerfist/Folio

The Windows installer bundles the following components, unmodified, as separate files.

| Component | Version | License | Source |
|---|---|---|---|
| PyMuPDF (includes MuPDF) | 1.28.2 | GNU AGPL v3.0 (`LICENSE`) | https://github.com/pymupdf/PyMuPDF · https://mupdf.com |
| Qt for Python (PySide6, Shiboken6) and Qt 6 libraries (Core, Gui, Widgets, PrintSupport, Network) | 6.12.1 | GNU LGPL v3.0 (`licenses/LGPL-3.0.txt`, which builds on `licenses/GPL-3.0.txt`) | https://www.qt.io/qt-for-python · https://code.qt.io |
| Python runtime and standard library | 3.15.2 | Python Software Foundation License (`licenses/Python-PSF-LICENSE.txt`) | https://www.python.org |
| Tesseract OCR engine (built into MuPDF) | 5.x | Apache License 2.0 (`licenses/Apache-2.0.txt`) | https://github.com/tesseract-ocr/tesseract |
| Tesseract English language data (`tessdata/eng.traineddata`, tessdata_best) | — | Apache License 2.0 (`licenses/Apache-2.0.txt`) | https://github.com/tesseract-ocr/tessdata_best |
| Microsoft Visual C++ runtime (vcruntime140*.dll, msvcp140*.dll, concrt140.dll) | — | Microsoft Visual C++ Redistributable license | https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist |

## Qt / LGPL note

The Qt libraries are dynamically linked and shipped as separate DLL files in
`runtime\Lib\site-packages\PySide6`. You may replace them with your own compatible builds of the
same Qt version. The corresponding Qt source code is available from https://code.qt.io or on request.

## Fonts

Text added with Folio's editing tools may embed fonts. Fonts taken from a PDF stay under that PDF's
terms; fonts taken from your Windows installation are subject to their own embedding permissions.
MuPDF's built-in fonts (Nimbus, Charis SIL, Noto) are distributed under their respective open licenses.
