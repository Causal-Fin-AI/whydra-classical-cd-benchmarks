"""Load the ACM text typeface for the two conference figures."""
import os
from pathlib import Path

from matplotlib import font_manager, pyplot as plt


def use_paper_style():
    plt.style.use(Path(__file__).with_name("demo-paper.mplstyle"))
    font_dir = os.environ.get("WHYDRA_FIGURE_FONT_DIR")
    if font_dir:
        for path in font_manager.findSystemFonts(fontpaths=[font_dir]):
            font_manager.fontManager.addfont(path)
    for family in ("Linux Libertine G", "Linux Libertine O", "Linux Libertine"):
        if family in font_manager.fontManager.get_font_names():
            plt.rcParams["font.serif"] = [family]
            return
    raise RuntimeError("Install Linux Libertine or set WHYDRA_FIGURE_FONT_DIR to its font directory.")
