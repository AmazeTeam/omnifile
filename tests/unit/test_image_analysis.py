"""Unit tests for the VLM image-analysis stage (no database, no network).

Covers: the VLM JSON parsing, image encoding, the ImageWorker's two code paths
(standalone + embedded) with in-memory fakes and the barrier release, and PDF
image extraction. The real VLM is always a fake here -- these tests never touch
a model or the network.
"""
from __future__ import annotations

import base64
import io
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from omnifile.config.image_analysis import ImageAnalysisConfig
from omnifile.config.worker import WorkerConfig
from omnifile.modules.chunker.infrastructure.chunker import RecursiveChunker
from omnifile.modules.extractor.infrastructure.extractor import PDFExtractor
from omnifile.modules.image_analysis.application.image_worker import ImageWorker
from omnifile.modules.image_analysis.infrastructure.image_encoding import (
    encode_image_data_url,
)
from omnifile.modules.image_analysis.infrastructure.openai_vlm import (
    OpenAICompatibleVisionClient,
    VLMRefusedError,
    _classify,
    _extract_json,
    _parse_analysis,
    _rate_limit_delay,
)
from omnifile.modules.shared.schemas import ImageAnalysis, JobStatus


# ── VLM output parsing ────────────────────────────────────────────────────
def test_parse_clean_json():
    a = _parse_analysis('{"caption": "a cat", "text": "MEOW", "indexable": true}')
    assert a.caption == "a cat"
    assert a.text == "MEOW"
    assert a.indexable is True


def test_parse_json_wrapped_in_code_fence_and_prose():
    content = 'Here is the result:\n```json\n{"caption":"x","text":"","indexable":true}\n```'
    a = _parse_analysis(content)
    assert a.caption == "x"
    assert a.indexable is True


def test_parse_unparseable_is_non_indexable():
    a = _parse_analysis("the model rambled without json")
    assert a.indexable is False
    assert a.caption == "" and a.text == ""


def test_empty_caption_and_text_forces_non_indexable():
    a = _parse_analysis('{"caption":"","text":"","indexable":true}')
    assert a.indexable is False


def test_extract_json_none_when_absent():
    assert _extract_json("no braces here") is None


# ── retry classification + backoff ────────────────────────────────────────
def _rate_limit_error(retry_after=None):
    import httpx
    import openai

    headers = {"retry-after": str(retry_after)} if retry_after is not None else {}
    response = httpx.Response(429, headers=headers, request=httpx.Request("POST", "http://x"))
    return openai.RateLimitError("rate limited", response=response, body=None)


def test_classify_recognises_rate_limit_error_type():
    assert _classify(_rate_limit_error()) == "rate_limit"


def test_classify_recognises_rate_limit_by_message():
    assert _classify(RuntimeError("Error code: 429 - rate_limit_exceeded")) == "rate_limit"


def test_classify_recognises_truncated_structured_output():
    assert _classify(RuntimeError("json_validate_failed: bad json")) == "truncated"
    assert _classify(
        RuntimeError("max completion tokens reached before generating a valid document")
    ) == "truncated"


def test_classify_falls_back_to_other():
    assert _classify(RuntimeError("connection reset by peer")) == "other"


def _bad_request_error(body: dict):
    import httpx
    import openai

    response = httpx.Response(400, request=httpx.Request("POST", "http://x"))
    return openai.BadRequestError("Failed to validate JSON.", response=response, body=body)


def test_classify_recognises_a_refusal_by_empty_failed_generation():
    exc = _bad_request_error({
        "message": "Failed to validate JSON. Please adjust your prompt.",
        "type": "invalid_request_error",
        "code": "json_validate_failed",
        "failed_generation": "",
    })
    assert _classify(exc) == "refused"


def test_classify_treats_nonempty_failed_generation_as_truncated_not_refused():
    exc = _bad_request_error({
        "message": "Failed to validate JSON.",
        "type": "invalid_request_error",
        "code": "json_validate_failed",
        "failed_generation": '{"caption": "a photo of a doc',
    })
    assert _classify(exc) == "truncated"


def test_classify_without_a_structured_body_still_falls_back_to_truncated():
    # A plain RuntimeError (or any exception with no parsed .body) can't be
    # told apart from a real truncation -- this is the pre-existing behavior,
    # unaffected by the new refusal path.
    assert _classify(RuntimeError("json_validate_failed: bad json")) == "truncated"


def test_rate_limit_delay_honors_retry_after_header():
    assert _rate_limit_delay(_rate_limit_error(retry_after=5), attempt=1, base_backoff_s=2.0) == 5.0


def test_rate_limit_delay_backs_off_exponentially_without_header():
    assert _rate_limit_delay(_rate_limit_error(), attempt=1, base_backoff_s=2.0) == 4.0
    assert _rate_limit_delay(_rate_limit_error(), attempt=3, base_backoff_s=2.0) == 16.0


def test_rate_limit_delay_caps_exponential_backoff():
    # Never hold a worker thread longer than the inline cap, however many
    # attempts have gone by.
    assert _rate_limit_delay(_rate_limit_error(), attempt=10, base_backoff_s=2.0) == 60.0


def test_rate_limit_delay_gives_up_when_retry_after_is_too_long():
    """A tokens-per-DAY exhaustion (Groq: "try again in 33m17s") must not
    sleep a worker thread for half an hour -- returning None tells the caller
    to fail to the job-level retry instead."""
    assert _rate_limit_delay(_rate_limit_error(retry_after=1997), attempt=1, base_backoff_s=2.0) is None


def test_long_rate_limit_fails_fast_without_sleeping(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr("time.sleep", lambda s: sleeps.append(s))
    client, fake = _vision_client_with_fake_backend(
        [_rate_limit_error(retry_after=1997), '{"caption":"never reached","text":"","indexable":true}'],
    )
    with pytest.raises(Exception):  # noqa: B017 - the RateLimitError is re-raised
        client._call_with_retries([{"role": "user", "content": "x"}], Path("x.png"))
    # Gave up after the first attempt: no sleep, no second call.
    assert sleeps == []
    assert len(fake.chat.completions.calls) == 1


class _FakeMessage:
    def __init__(self, content):
        self.content = content


class _FakeChoice:
    def __init__(self, content):
        self.message = _FakeMessage(content)


class _FakeCompletionResponse:
    def __init__(self, content):
        self.choices = [_FakeChoice(content)]


class _FakeChatCompletions:
    def __init__(self, results):
        self._results = list(results)
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        result = self._results.pop(0)
        if isinstance(result, Exception):
            raise result
        return _FakeCompletionResponse(result)


class _FakeChat:
    def __init__(self, results):
        self.completions = _FakeChatCompletions(results)


class _FakeOpenAIClient:
    def __init__(self, results):
        self.chat = _FakeChat(results)


def _vision_client_with_fake_backend(results, max_tokens=1024) -> OpenAICompatibleVisionClient:
    """Real OpenAICompatibleVisionClient, but with its rotator swapped for a
    fake OpenAI-shaped client -- no network, no real API key needed."""
    from omnifile.modules.shared.key_rotation import KeyRotator

    config = ImageAnalysisConfig(api_keys=["fake"], max_retries=3, retry_backoff_s=0.001)
    config.max_tokens = max_tokens
    client = OpenAICompatibleVisionClient(config)
    fake = _FakeOpenAIClient(results)
    client._clients = KeyRotator([(fake, "fake-key")])
    return client, fake


def test_truncation_escalates_max_tokens_on_retry(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda *_: None)
    client, fake = _vision_client_with_fake_backend(
        [RuntimeError("json_validate_failed"), '{"caption":"ok","text":"","indexable":true}'],
        max_tokens=1024,
    )
    content = client._call_with_retries([{"role": "user", "content": "x"}], Path("x.png"))
    assert content == '{"caption":"ok","text":"","indexable":true}'
    assert fake.chat.completions.calls[0]["max_tokens"] == 1024
    assert fake.chat.completions.calls[1]["max_tokens"] == 2048


def test_rate_limit_retry_sleeps_and_rotates_key(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr("time.sleep", lambda s: sleeps.append(s))
    client, fake = _vision_client_with_fake_backend(
        [_rate_limit_error(retry_after=7), '{"caption":"ok","text":"","indexable":true}'],
    )
    content = client._call_with_retries([{"role": "user", "content": "x"}], Path("x.png"))
    assert content == '{"caption":"ok","text":"","indexable":true}'
    assert sleeps == [7.0]


def test_exhausting_all_retries_reraises_last_exception():
    client, fake = _vision_client_with_fake_backend(
        [RuntimeError("boom 1"), RuntimeError("boom 2"), RuntimeError("boom 3")],
    )
    with pytest.raises(RuntimeError, match="boom 3"):
        client._call_with_retries([{"role": "user", "content": "x"}], Path("x.png"))


def test_a_refusal_fails_fast_with_a_readable_message_instead_of_retrying(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr("time.sleep", lambda s: sleeps.append(s))
    refusal = _bad_request_error({
        "message": "Failed to validate JSON. Please adjust your prompt.",
        "type": "invalid_request_error",
        "code": "json_validate_failed",
        "failed_generation": "",
    })
    # Two more "successes" queued up -- proves they're never reached, i.e.
    # the client gave up after the FIRST attempt rather than burning the
    # full retry budget on a failure retrying can't fix.
    client, fake = _vision_client_with_fake_backend([
        refusal,
        '{"caption":"never reached","text":"","indexable":true}',
        '{"caption":"never reached either","text":"","indexable":true}',
    ])

    with pytest.raises(VLMRefusedError) as exc_info:
        client._call_with_retries([{"role": "user", "content": "x"}], Path("national_ID_front.jpeg"))

    assert sleeps == []
    assert len(fake.chat.completions.calls) == 1
    message = str(exc_info.value)
    # Readable: names the file, explains what happened, says what to do --
    # and does NOT just repeat the raw provider error blob.
    assert "national_ID_front.jpeg" in message
    assert "json_validate_failed" not in message
    assert "{'error':" not in message
    assert exc_info.value.__cause__ is refusal  # original still chained for debugging


# ── image encoding ────────────────────────────────────────────────────────
def test_encode_image_data_url_downscales(tmp_path):
    path = tmp_path / "big.png"
    Image.new("RGB", (4000, 2000), (10, 20, 30)).save(path)

    url = encode_image_data_url(path, max_edge=256)
    assert url.startswith("data:image/jpeg;base64,")

    raw = base64.b64decode(url.split(",", 1)[1])
    decoded = Image.open(io.BytesIO(raw))
    assert max(decoded.size) <= 256


def test_encode_flattens_transparency(tmp_path):
    path = tmp_path / "rgba.png"
    Image.new("RGBA", (32, 32), (0, 0, 0, 0)).save(path)
    url = encode_image_data_url(path, max_edge=0)
    assert url.startswith("data:image/jpeg;base64,")


# ── in-memory fakes for the ImageWorker ───────────────────────────────────
class FakeJobs:
    def __init__(self, images):
        self.jobs: dict[str, dict] = {}
        self._images = images

    def add(self, job_id, status, file_path="x.png"):
        self.jobs[job_id] = {"job_id": job_id, "file_path": file_path, "status": status}

    def claim_next(self, from_status, to_status):
        for job in self.jobs.values():
            if job["status"] == from_status:
                job["status"] = to_status
                return dict(job)
        return None

    def update_status(self, job_id, status, **kw):
        self.jobs[job_id]["status"] = status

    def get_by_job_id(self, job_id):
        job = self.jobs.get(job_id)
        return [dict(job)] if job else []

    def release_parent_if_ready(
        self, job_id,
        from_status=JobStatus.ANALYZING_IMAGES.value,
        to_status=JobStatus.QUEUED_EMBED.value,
    ):
        job = self.jobs.get(job_id)
        if job and job["status"] == from_status and not self._images.has_unfinished(job_id):
            job["status"] = to_status
            return True
        return False


class FakeImages:
    def __init__(self):
        self.rows: dict[str, dict] = {}

    def add(self, image_id, job_id, image_index, page_number, image_path):
        self.rows[image_id] = {
            "image_id": image_id, "job_id": job_id, "image_index": image_index,
            "page_number": page_number, "image_path": image_path,
            "status": JobStatus.QUEUED_ANALYZE_IMAGE.value,
        }

    def claim_next(self, from_status, to_status):
        for row in self.rows.values():
            if row["status"] == from_status:
                row["status"] = to_status
                return dict(row)
        return None

    def update_status(self, image_id, status, **kw):
        self.rows[image_id]["status"] = status

    def has_unfinished(self, job_id):
        return any(
            r["job_id"] == job_id
            and r["status"] not in (JobStatus.DONE.value, JobStatus.FAILED.value)
            for r in self.rows.values()
        )


class FakeChunks:
    def __init__(self):
        self.saved: list[dict] = []

    def save_many(self, rows):
        self.saved.extend(rows)

    def delete_by_job_id(self, job_id):
        # ImageWorker clears stale chunks before a standalone image is
        # re-analyzed (see _clear_stale_standalone_chunks) -- a real
        # interface method every IArtifactBuffer provides.
        self.saved = [r for r in self.saved if r.get("job_id") != job_id]


class FakeMetaBuffer:
    def __init__(self):
        self.fields: dict[str, dict] = {}

    def update_fields(self, job_id, **fields):
        self.fields.setdefault(job_id, {}).update(fields)


class FakeVision:
    def __init__(self, result=None, exc=None):
        self.result = result
        self.exc = exc

    def analyze(self, image_path):
        if self.exc is not None:
            raise self.exc
        return self.result


def _worker(jobs, images, chunks, meta, vision):
    return ImageWorker(
        jobs, images, chunks, meta, vision, RecursiveChunker(), WorkerConfig()
    )


# ── standalone images ─────────────────────────────────────────────────────
def test_standalone_indexable_writes_image_chunks_and_advances():
    images = FakeImages()
    jobs = FakeJobs(images)
    jobs.add("j1", JobStatus.QUEUED_ANALYZE_IMAGE.value, file_path="/tmp/cat.png")
    chunks, meta = FakeChunks(), FakeMetaBuffer()
    vision = FakeVision(ImageAnalysis(caption="a cat on a mat", text="", indexable=True))

    assert _worker(jobs, images, chunks, meta, vision).run_once() is True

    assert jobs.jobs["j1"]["status"] == JobStatus.QUEUED_EMBED.value
    assert len(chunks.saved) == 1
    row = chunks.saved[0]
    assert row["source_kind"] == "image"
    assert row["image_index"] == 0
    assert "cat" in row["text"]
    assert meta.fields["j1"]["summary"].startswith("a cat")


def test_standalone_non_indexable_writes_no_chunks_but_advances():
    images = FakeImages()
    jobs = FakeJobs(images)
    jobs.add("j2", JobStatus.QUEUED_ANALYZE_IMAGE.value)
    chunks, meta = FakeChunks(), FakeMetaBuffer()
    vision = FakeVision(ImageAnalysis(caption="", text="", indexable=False))

    assert _worker(jobs, images, chunks, meta, vision).run_once() is True

    assert jobs.jobs["j2"]["status"] == JobStatus.QUEUED_EMBED.value
    assert chunks.saved == []


def test_standalone_vlm_failure_marks_job_failed():
    images = FakeImages()
    jobs = FakeJobs(images)
    jobs.add("j3", JobStatus.QUEUED_ANALYZE_IMAGE.value)
    chunks, meta = FakeChunks(), FakeMetaBuffer()
    vision = FakeVision(exc=RuntimeError("VLM down"))

    assert _worker(jobs, images, chunks, meta, vision).run_once() is True
    assert jobs.jobs["j3"]["status"] == JobStatus.FAILED.value


# ── embedded images + barrier ─────────────────────────────────────────────
def test_embedded_image_writes_under_parent_and_releases_barrier():
    images = FakeImages()
    jobs = FakeJobs(images)
    jobs.add("doc1", JobStatus.ANALYZING_IMAGES.value, file_path="/tmp/doc.pdf")
    images.add("doc1:0", "doc1", image_index=0, page_number=3, image_path="/tmp/i0.png")
    chunks, meta = FakeChunks(), FakeMetaBuffer()
    vision = FakeVision(ImageAnalysis(caption="a chart", text="Q1 revenue", indexable=True))

    assert _worker(jobs, images, chunks, meta, vision).run_once() is True

    # chunk written under the PARENT job, tagged with the image's index/page
    assert chunks.saved[0]["job_id"] == "doc1"
    assert chunks.saved[0]["image_index"] == 0
    assert chunks.saved[0]["page_number"] == 3
    # last image done -> barrier released
    assert images.rows["doc1:0"]["status"] == JobStatus.DONE.value
    assert jobs.jobs["doc1"]["status"] == JobStatus.QUEUED_EMBED.value


def test_barrier_holds_while_another_image_is_unfinished():
    images = FakeImages()
    jobs = FakeJobs(images)
    jobs.add("doc2", JobStatus.ANALYZING_IMAGES.value, file_path="/tmp/doc.pdf")
    images.add("doc2:0", "doc2", 0, None, "/tmp/a.png")
    images.add("doc2:1", "doc2", 1, None, "/tmp/b.png")  # stays queued
    chunks, meta = FakeChunks(), FakeMetaBuffer()
    vision = FakeVision(ImageAnalysis(caption="x", text="", indexable=True))

    # process only the first image
    _worker(jobs, images, chunks, meta, vision).run_once()

    assert images.rows["doc2:0"]["status"] == JobStatus.DONE.value
    assert jobs.jobs["doc2"]["status"] == JobStatus.ANALYZING_IMAGES.value  # still held


def test_embedded_image_failure_still_releases_barrier():
    images = FakeImages()
    jobs = FakeJobs(images)
    jobs.add("doc3", JobStatus.ANALYZING_IMAGES.value, file_path="/tmp/doc.pdf")
    images.add("doc3:0", "doc3", 0, None, "/tmp/a.png")
    chunks, meta = FakeChunks(), FakeMetaBuffer()
    vision = FakeVision(exc=RuntimeError("VLM down"))

    assert _worker(jobs, images, chunks, meta, vision).run_once() is True
    assert images.rows["doc3:0"]["status"] == JobStatus.FAILED.value
    # failed image is terminal -> parent proceeds without it
    assert jobs.jobs["doc3"]["status"] == JobStatus.QUEUED_EMBED.value


# ── PDF image extraction ──────────────────────────────────────────────────
def test_pdf_extractor_pulls_embedded_image(tmp_path):
    # Build a one-page PDF with a real embedded raster image.
    png_bytes = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 50, 50)).save(png_bytes, format="PNG")

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(pymupdf.Rect(50, 50, 150, 125), stream=png_bytes.getvalue())
    pdf_path = tmp_path / "with_image.pdf"
    doc.save(str(pdf_path))
    doc.close()

    images = PDFExtractor().extract_images(pdf_path)
    assert len(images) == 1
    assert images[0].image_index == 0
    assert images[0].page_number == 1
    assert images[0].data  # non-empty bytes
