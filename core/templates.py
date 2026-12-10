"""
Jinja2 Templates configuration.
Centralized template setup to avoid circular imports.
"""
from fastapi.templating import Jinja2Templates

templates = Jinja2Templates(directory="templates")