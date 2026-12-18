"""Template for a feature module (files starting with _ are not loaded). Copy to features/<name>.py."""
import db  # noqa: F401

COMMANDS = {}   # {'hello': (lambda args: {'hi': args}, "hello [name]   say hi")}
ROUTES = []     # [('GET', r'^/api/hello$', lambda params, body: {'hi': True})]
SCHEMA = None
COLUMNS = {}
