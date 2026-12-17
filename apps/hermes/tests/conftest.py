"""This folder, imported as Hermes imports it: the package `bitty`."""

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("bitty", HERE / "__init__.py", submodule_search_locations=[str(HERE)])
module = importlib.util.module_from_spec(spec)
sys.modules["bitty"] = module
spec.loader.exec_module(module)
