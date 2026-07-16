### Installation
```
# Runtime only
pip install -e .

# Runtime + development tools
pip install -e ".[dev]"
```

### Database configuration

Permanent metadata is stored in PostgreSQL. No credentials are committed to the
repo — the connection string is read from the `METADATA_DATABASE_URL`
environment variable. Create a database and point the app at it:

```bash
# create an empty database (schema is created automatically on first connect)
createdb omnifile_test

# bash / zsh
export METADATA_DATABASE_URL="postgresql://USER:PASSWORD@localhost:5432/omnifile_test"

# Windows PowerShell
$env:METADATA_DATABASE_URL = "postgresql://USER:PASSWORD@localhost:5432/omnifile_test"
```

### Running the tests

```bash
pytest
```

Tests that need PostgreSQL are **skipped automatically** when
`METADATA_DATABASE_URL` is unset, so a plain `pytest` passes without a database.
Set the variable (above) to run the real end-to-end pipeline tests against your
own instance.