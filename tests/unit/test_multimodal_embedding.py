from unittest.mock import MagicMock, patch

from omnifile.modules.embedding.infrastructure import clip_embedding
from omnifile.modules.embedding.infrastructure.clip_embedding import CLIPEmbeddingService


# REVIEW FIX (#11): lightweight fakes so CLIP tests run offline without downloads or assets
class _Vec:
    def __init__(self, data):
        self._data = data

    def tolist(self):
        return self._data


class _Features:
    def __init__(self, rows):
        self._rows = rows

    def detach(self):
        return self

    def cpu(self):
        return self

    def numpy(self):
        return self._rows


class _Tensor:
    def to(self, device):
        return self


def _fake_model(rows):
    model = MagicMock()
    model.to.return_value = model
    model.get_text_features.return_value = _Features(rows)
    model.get_image_features.return_value = _Features(rows)
    return model


def test_clip_text_embedding():
    with patch.object(clip_embedding, "CLIPProcessor") as MockProc, \
            patch.object(clip_embedding, "CLIPModel") as MockModel, \
            patch.object(clip_embedding, "torch"):
        MockProc.from_pretrained.return_value = lambda **kwargs: {"input_ids": _Tensor()}
        MockModel.from_pretrained.return_value = _fake_model([_Vec([0.1, 0.2])])

        service = CLIPEmbeddingService("dummy-model")
        result = service.embed_text([{"chunk_id": "c1", "text": "a photo of a dog"}], "job_001")

    assert len(result) == 1
    assert result[0].job_id == "job_001"
    assert result[0].chunk_id == "c1"
    assert result[0].vector == [0.1, 0.2]


def test_clip_image_embedding():
    with patch.object(clip_embedding, "CLIPProcessor") as MockProc, \
            patch.object(clip_embedding, "CLIPModel") as MockModel, \
            patch.object(clip_embedding, "torch"), \
            patch.object(clip_embedding, "Image") as MockImage:
        MockProc.from_pretrained.return_value = lambda **kwargs: {"pixel_values": _Tensor()}
        MockModel.from_pretrained.return_value = _fake_model([_Vec([1.0, 2.0, 3.0])])
        MockImage.open.return_value.convert.return_value = object()

        service = CLIPEmbeddingService("dummy-model")
        result = service.embed_image([{"chunk_id": "img_001", "path": "x.png"}], "job_001")

    assert len(result) == 1
    assert result[0].chunk_id == "img_001"
    assert result[0].vector == [1.0, 2.0, 3.0]
