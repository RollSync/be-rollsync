# Renders templates (Jinja2) from one folder: messages and printed labels. HTML
# templates are escaped automatically; a missing value is an error, never a blank.

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

ESCAPED_EXTENSIONS = ("html",)


class TemplateRenderer:
    def __init__(self, folder: Path, filters: Mapping[str, Callable[..., Any]]) -> None:
        self.environment = Environment(
            loader=FileSystemLoader(folder),
            autoescape=select_autoescape(ESCAPED_EXTENSIONS, default_for_string=False),
            undefined=StrictUndefined,
            trim_blocks=True,
            lstrip_blocks=True,
        )
        self.environment.filters.update(filters)

    # Raises jinja2's TemplateNotFound or UndefinedError.
    def render(self, name: str, context: Mapping[str, Any]) -> str:
        return self.environment.get_template(name).render(context)
