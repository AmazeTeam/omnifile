from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from omnifile.modules.embedding.contracts.embedding_service import EmbeddingService
from omnifile.modules.shared.schemas import EmbeddingResult

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer


class LocalEmbeddingService(EmbeddingService):
    """Loads its model weights on a background thread instead of blocking the
    constructor.

    ``SentenceTransformer(model_name)`` takes a few real seconds -- plus a
    ~10s first `import sentence_transformers` (torch/transformers) -- and
    ``app.state.embedder`` used to be built synchronously during FastAPI's
    lifespan, which held up "Application startup complete" (and therefore
    the desktop app's first successful /health check) until the whole model
    had finished loading into RAM. The constructor returns immediately; the
    *first* call that actually needs the model (``.embed()``, or reading
    ``.model`` directly) blocks until the background load finishes, and every
    call after that runs at full speed. The app opens fast, and the first
    search/ask/index action after a very fast launch is the one that pays
    the wait -- exactly the trade-off wanted, not a change to what
    ``.embed()`` returns.

    ``autostart=False`` additionally lets the caller choose *when* the
    background thread starts (see ``start()``) -- useful when other
    synchronous startup work would otherwise contend with it for the GIL.
    """

    def __init__(self, model_name: str, *, autostart: bool = True):
        self.model_name = model_name
        self._model: SentenceTransformer | None = None
        self._load_error: BaseException | None = None
        self._ready = threading.Event()
        self._started = False
        if autostart:
            self.start()

    def start(self) -> None:
        """Kick off the background load, if it hasn't started already.

        Split out from ``__init__`` so a caller with other synchronous,
        import-heavy startup work (e.g. the ``openai`` SDK's first import,
        opening several DB connections) can construct this object -- other
        collaborators need the reference to wire up -- do that other work
        first, and only then call ``start()``. CPython's GIL means a
        background thread doesn't get real parallelism during import-heavy
        work; starting the load *before* other heavy synchronous imports
        just makes both slower via GIL contention, measured in testing to
        cost several extra seconds versus starting this last.
        """
        if self._started:
            return
        self._started = True
        threading.Thread(
            target=self._load, daemon=True, name=f"embed-load-{self.model_name}"
        ).start()

    def _load(self) -> None:
        try:
            # Imported here, not at module level: `import sentence_transformers`
            # alone (torch/transformers) took ~10s in testing -- a module-level
            # import would pay that on the main thread the moment this module is
            # first imported, before the background thread even starts, defeating
            # the whole point of backgrounding the load.
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name)
        except BaseException as exc:  # noqa: BLE001 - re-raised to every waiter below, not swallowed
            self._load_error = exc
        finally:
            self._ready.set()

    @property
    def model(self) -> SentenceTransformer:
        """Blocks until the background load finishes; re-raises the load
        failure (e.g. an invalid model name) to the caller instead of
        leaving every future ``.embed()`` call hanging forever on a thread
        that already died. Also the safety net for ``autostart=False``: a
        caller that forgets to call ``start()`` still works, just without
        the head start."""
        self.start()
        self._ready.wait()
        if self._load_error is not None:
            raise self._load_error
        return self._model

    def embed(self, chunks: list[dict], job_id: str) -> list[EmbeddingResult]:
        model = self.model  # blocks until ready; raises if loading failed
        texts = [chunk["text"] for chunk in chunks]
        vectors = model.encode(texts)

        return [
            EmbeddingResult(
                vector=vector.tolist(),
                job_id=job_id,
                chunk_id=chunk["chunk_id"],
            )
            for chunk, vector in zip(chunks, vectors)
        ]
