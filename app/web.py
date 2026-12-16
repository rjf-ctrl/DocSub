from pathlib import Path

from fastapi.templating import Jinja2Templates

# Autoescape is on for .html templates.
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
