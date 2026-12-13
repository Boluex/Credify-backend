from io import BytesIO

import pytest
from PIL import Image

from app.modules.liveness.model_manifest import DEST, valid
from app.modules.liveness.provider import OnnxLivenessProvider, decode_capture


def _jpeg(size=(640, 480)) -> bytes:
    output = BytesIO()
    Image.new("RGB", size, "white").save(output, format="JPEG")
    return output.getvalue()


def test_server_rejects_malformed_and_unbounded_image_shapes():
    assert decode_capture(b"not a JPEG").reason == "invalid_capture"
    assert decode_capture(_jpeg((100, 100))).reason == "invalid_dimensions"
    assert decode_capture(_jpeg((2049, 480))).reason == "invalid_dimensions"


@pytest.mark.skipif(not valid(DEST), reason="Run scripts/init_liveness_model.py first")
def test_reviewed_model_loads_and_blank_image_is_inconclusive():
    # Real ONNX inference, but a blank synthetic image cannot establish field accuracy.
    provider = OnnxLivenessProvider()
    assert provider.assess(_jpeg()).status == "INCONCLUSIVE"
