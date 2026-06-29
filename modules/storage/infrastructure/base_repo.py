# base_repo.py — intentionally empty.
#
# BaseRepository was deleted because it owned session creation and
# auto-committed inside session_scope(), which defeats the Unit of Work
# pattern. Session lifecycle is now managed exclusively by UnitOfWork,
# which injects a session into SQLiteMetadataStore at construction time.
#
# See: infrastructure/sqlite_store.py and application/unit_of_work.py