"""Where animations end up: a panel, or a preview file."""

from bitty_panel.display.base import Display
from bitty_panel.display.idotmatrix import IDotMatrixDisplay
from bitty_panel.display.preview import PreviewDisplay

__all__ = ["Display", "IDotMatrixDisplay", "PreviewDisplay"]
