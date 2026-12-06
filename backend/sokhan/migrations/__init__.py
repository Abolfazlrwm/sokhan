"""Alembic migration scripts, shipped inside the package.

Living under ``sokhan/`` (instead of a loose ``alembic/`` folder next to the
project) means a regular ``pip install`` carries the migrations, so the API
can upgrade the schema itself at startup — see ``sokhan.migrate``.
"""
