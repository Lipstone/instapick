import zlib
from pathlib import Path
from typing import Literal

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from instapick.web.app import create_app


@pytest.fixture(autouse=True)
def _no_real_ollama(monkeypatch):
    """Aucun test ne touche le réseau : Ollama est « absent » sauf faux serveur installé par le test."""
    import httpx

    import instapick.local_ai as local_ai

    def refuse(request):
        raise httpx.ConnectError("réseau interdit dans les tests", request=request)

    monkeypatch.setattr(local_ai, "make_http", lambda timeout: httpx.Client(
        base_url=local_ai.OLLAMA_URL, transport=httpx.MockTransport(refuse)))

XMP_SAMPLE = """<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about=""
    xmlns:dc="http://purl.org/dc/elements/1.1/"
    xmlns:xmp="http://ns.adobe.com/xap/1.0/"
    xmp:Rating="4">
   <dc:subject><rdf:Bag><rdf:li>plage</rdf:li><rdf:li>coucher</rdf:li></rdf:Bag></dc:subject>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>"""

XMP_RATING_4 = """<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:Rating="4"/>
 </rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>"""


def _noise(size, seed):
    rng = np.random.default_rng(seed)
    arr = rng.integers(0, 256, size=(size[1], size[0], 3), dtype=np.uint8)
    return Image.fromarray(arr, "RGB")


def _deg(value):
    value = abs(value)
    d = int(value)
    m = int((value - d) * 60)
    s = round((value - d - m / 60) * 3600, 4)
    return (d, m, s)


@pytest.fixture
def make_photo(tmp_path):
    def make(
        name: str,
        size: tuple[int, int] = (1200, 900),
        color: tuple[int, int, int] | Literal["noise"] = (120, 120, 120),
        exif: dict | None = None,
        orientation: int | None = None,
        xmp: str | None = None,
    ) -> Path:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if color == "noise":
            img = _noise(size, zlib.crc32(name.encode()))
        else:
            img = Image.new("RGB", size, color)
        ex = Image.Exif()
        if exif:
            sub = ex.get_ifd(0x8769)
            if "DateTimeOriginal" in exif:
                sub[0x9003] = exif["DateTimeOriginal"]
            if "ISOSpeedRatings" in exif:
                sub[0x8827] = exif["ISOSpeedRatings"]
            if "FocalLength" in exif:
                sub[0x920A] = exif["FocalLength"]
            if "Model" in exif:
                ex[0x0110] = exif["Model"]
            if "GPS" in exif:
                lat, lon = exif["GPS"]
                g = ex.get_ifd(0x8825)
                g[1] = "N" if lat >= 0 else "S"
                g[2] = _deg(lat)
                g[3] = "E" if lon >= 0 else "W"
                g[4] = _deg(lon)
        if orientation:
            ex[0x0112] = orientation
        kwargs = {"quality": 92}
        if len(ex) or exif:
            kwargs["exif"] = ex
        if xmp:
            kwargs["xmp"] = xmp.encode("utf-8")
        img.save(path, "JPEG", **kwargs)
        return path

    return make


@pytest.fixture
def noise_image():
    return _noise((800, 600), 1)


@pytest.fixture
def other_image():
    return _noise((800, 600), 2)


class _Parsed:
    def __init__(self, stop_reason, parsed_output):
        self.stop_reason = stop_reason
        self.parsed_output = parsed_output


class _Messages:
    def __init__(self, owner):
        self._owner = owner

    def parse(self, **kw):
        self._owner.calls.append(kw)
        resp = self._owner._responses.pop(0)
        if isinstance(resp, Exception):
            raise resp
        if resp == "refusal":
            return _Parsed("refusal", None)
        return _Parsed("end_turn", resp)


class _Beta:
    def __init__(self, owner):
        self.messages = _Messages(owner)


class FakeClient:
    """Faux client Anthropic : `.messages.parse` et `.beta.messages.parse` partagent `.calls`.

    Chaque réponse en file : un modèle pydantic (parsed_output), une exception (levée)
    ou la chaîne "refusal".
    """

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls: list[dict] = []
        self.messages = _Messages(self)
        self.beta = _Beta(self)


@pytest.fixture
def make_candidate():
    from datetime import datetime

    from instapick.models import Analysis, Annotation, Candidate, PhotoMeta
    from instapick.quality import QualityReport

    def make(path=None, annotation=None, keywords=None) -> Candidate:
        meta = PhotoMeta(
            path=path or Path("/photos/IMG_0001.jpg"),
            sha256="ab" * 32,
            width=1200,
            height=900,
            taken_at=datetime(2026, 7, 14, 18, 30),
            keywords=list(keywords or []),
        )
        return Candidate(
            meta=meta,
            annotation=annotation if annotation is not None else Annotation(),
            quality=QualityReport(sharpness=1.0, exposure=0.5, clipped=0.0, score=0.5),
            phash="0" * 16,
            analysis=Analysis(),
        )

    return make


@pytest.fixture
def api(tmp_path, make_photo):
    make_photo("lib/a.jpg", size=(4000, 3000), color="noise")
    make_photo("lib/sub/b.jpg", size=(3000, 4000), color="noise")
    return TestClient(create_app(tmp_path / "lib", tmp_path / "out", lambda: None))
