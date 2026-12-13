"""Print the interpreter and package versions used for verification."""
import platform

import alembic
import fastapi
import httpx
import pydantic
import pytest
import sqlalchemy

print("python", platform.python_version())
print("fastapi", fastapi.__version__)
print("sqlalchemy", sqlalchemy.__version__)
print("pydantic", pydantic.__version__)
print("alembic", alembic.__version__)
print("pytest", pytest.__version__)
print("httpx", httpx.__version__)