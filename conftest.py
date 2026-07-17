"""
Pytest session setup (repo root).

Loads a local, gitignored ``.env`` at collection time so tests that need secrets --
notably ``METADATA_DATABASE_URL`` for the PostgreSQL-backed tests -- pick them up
automatically instead of requiring the variable to be exported by hand every
session.

An already-exported variable wins: ``load_dotenv`` does not override values
already present in ``os.environ``. When neither the environment nor ``.env`` sets
the URL, those tests skip themselves, so a plain ``pytest`` still passes without a
database.
"""
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")
