"""IA locale via Ollama : tout passe par httpx.MockTransport, aucun accès réseau."""
import base64
import io
import json
from pathlib import Path

import httpx
import pytest
from PIL import Image

import instapick.local_ai as local_ai
from instapick.analyze import analyze_photo
from instapick.caption import write_caption
from instapick.cli import _make_client, main
from instapick.local_ai import OllamaClient
from instapick.metadata import open_image, read_metadata
from instapick.models import Analysis, Annotation, Caption


def _http(handler):
    return httpx.Client(base_url=local_ai.OLLAMA_URL, transport=httpx.MockTransport(handler))


def _chat_reply(payload):
    return httpx.Response(200, json={"message": {"role": "assistant", "content": payload}, "done": True})


def _refused(request):
    raise httpx.ConnectError("connexion refusée", request=request)


def test_local_analysis_sends_image_schema_and_model(tmp_path, make_photo):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        assert request.url.path == "/api/chat"
        return _chat_reply(json.dumps({"subject_box": [0.1, 0.2, 0.6, 0.9], "aesthetic": 8,
                                       "instagram_fit": 7, "description": "phare"}))

    p = make_photo("a.jpg", size=(4000, 3000))
    client = OllamaClient("gemma3:4b", _http(handler))
    a = analyze_photo(client, open_image(p), read_metadata(p), Annotation(caption="phare"), tmp_path / "c")
    body = seen[0]
    assert body["model"] == "gemma3:4b" and body["stream"] is False
    schema = body["format"]
    assert schema["type"] == "object" and "source" not in schema["properties"]
    assert set(schema["required"]) == {"subject_box", "aesthetic", "instagram_fit", "suggested_format",
                                       "description", "issues"}
    assert body["options"] == {"temperature": 0.2}
    msg = body["messages"][-1]
    assert msg["role"] == "user" and "phare" in msg["content"] and len(msg["images"]) == 1
    assert max(Image.open(io.BytesIO(base64.b64decode(msg["images"][0]))).size) <= 1568
    assert a.aesthetic == 8 and a.subject_box == (0.1, 0.2, 0.6, 0.9) and a.source == "locale"


def test_local_analysis_is_cached_separately_from_claude(tmp_path, make_photo):
    calls = []

    def handler(request):
        calls.append(1)
        return _chat_reply(json.dumps({"aesthetic": 6, "instagram_fit": 6}))

    p = make_photo("a.jpg")
    client = OllamaClient("gemma3:4b", _http(handler))
    for _ in range(2):
        analyze_photo(client, open_image(p), read_metadata(p), Annotation(), tmp_path / "c")
    assert len(calls) == 1
    names = [f.name for f in (tmp_path / "c").iterdir()]
    assert len(names) == 1 and "locale" in names[0] and ":" not in names[0]


def test_local_caption(make_candidate):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return _chat_reply(json.dumps({"text": "Soir d'été", "hashtags": ["#mer", "belle vue"]}))

    c = make_candidate(annotation=Annotation(location="Biarritz"))
    cap = write_caption(OllamaClient("gemma3:4b", _http(handler)), c)
    assert cap == Caption(text="Soir d'été", hashtags=["mer", "bellevue"])
    body = seen[0]
    assert body["format"]["required"] == ["text", "hashtags"] and "Biarritz" in body["messages"][-1]["content"]
    assert "images" not in body["messages"][-1]


@pytest.mark.parametrize("handler", [
    _refused,
    lambda r: _chat_reply("pas du JSON"),
    lambda r: _chat_reply(json.dumps({"aesthetic": "très beau"})),
    lambda r: httpx.Response(500, json={"error": "out of memory"}),
    lambda r: httpx.Response(200, json={"oups": 1}),
])
def test_local_errors_fall_back(tmp_path, make_photo, make_candidate, caplog, handler):
    p = make_photo("a.jpg")
    client = OllamaClient("gemma3:4b", _http(handler))
    a = analyze_photo(client, open_image(p), read_metadata(p), Annotation(), tmp_path / "c")
    assert a.source == "fallback" and "mode dégradé" in caplog.text
    assert not (tmp_path / "c").exists() or not any((tmp_path / "c").iterdir())
    c = make_candidate(annotation=Annotation(caption="Coucher"))
    assert write_caption(client, c).text == "Coucher"


# --- choix automatique de l'IA ---------------------------------------------

def _tags(*names):
    def handler(request):
        assert request.url.path == "/api/tags" and request.method == "GET"
        return httpx.Response(200, json={"models": [{"name": n, "model": n} for n in names]})
    return handler


@pytest.fixture
def no_claude(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("INSTAPICK_OLLAMA_MODEL", raising=False)


@pytest.fixture
def ollama(monkeypatch):
    def install(handler):
        monkeypatch.setattr(local_ai, "make_http", lambda timeout: _http(handler))
    return install


def test_auto_prefers_claude(monkeypatch, ollama, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    ollama(_tags("gemma3:4b"))
    client = _make_client("auto")
    assert client is not None and not isinstance(client, OllamaClient)
    assert "IA utilisée : Claude" in capsys.readouterr().out


def test_auto_uses_ollama_when_model_installed(no_claude, ollama, capsys):
    ollama(_tags("llama3:8b", "gemma3:4b"))
    client = _make_client("auto")
    assert isinstance(client, OllamaClient) and client.model == "gemma3:4b"
    assert "IA utilisée : IA locale Ollama (gemma3:4b)" in capsys.readouterr().out


def test_auto_model_from_env_and_latest_tag(no_claude, ollama, monkeypatch, capsys):
    monkeypatch.setenv("INSTAPICK_OLLAMA_MODEL", "llava")
    ollama(_tags("llava:latest"))
    client = _make_client("auto")
    assert isinstance(client, OllamaClient) and client.model == "llava"


def test_option_model_wins_over_env(no_claude, ollama, monkeypatch):
    monkeypatch.setenv("INSTAPICK_OLLAMA_MODEL", "llava")
    ollama(_tags("qwen2.5vl:7b"))
    assert _make_client("auto", "qwen2.5vl:7b").model == "qwen2.5vl:7b"


def test_auto_ollama_without_model_tells_pull_command(no_claude, ollama, capsys):
    ollama(_tags("llama3:8b"))
    assert _make_client("auto") is None
    out = capsys.readouterr().out
    assert "ollama pull gemma3:4b" in out and "mode sans IA" in out


def test_auto_without_anything_is_none(no_claude, ollama, capsys):
    ollama(_refused)
    assert _make_client("auto") is None
    out = capsys.readouterr().out
    assert "mode sans IA" in out and "instapick installer-ia" in out


def test_explicit_choices(no_claude, ollama, capsys):
    ollama(_tags("gemma3:4b"))
    assert _make_client("aucune") is None
    assert _make_client("claude") is None  # pas de clé : jamais de repli silencieux vers l'IA locale
    assert isinstance(_make_client("locale"), OllamaClient)
    out = capsys.readouterr().out
    assert "Pas d'accès à l'API Claude : mode sans IA" in out


def test_run_cli_passes_ia_and_model(no_claude, ollama, tmp_path, monkeypatch):
    import instapick.cli as cli

    seen = {}
    monkeypatch.setattr(cli, "run_pipeline", lambda lib, out, n, client, dry: seen.update(client=client))
    ollama(_tags("llava:13b"))
    (tmp_path / "lib").mkdir()
    assert main(["run", str(tmp_path / "lib"), "--ia", "locale", "--model", "llava:13b"]) == 0
    assert isinstance(seen["client"], OllamaClient) and seen["client"].model == "llava:13b"
    assert main(["run", str(tmp_path / "lib"), "--no-ai"]) == 0
    assert seen["client"] is None


def test_annotate_uses_selected_backend(no_claude, ollama, tmp_path, monkeypatch):
    seen = {}

    def fake_create_app(library, out, factory):
        seen["factory"] = factory
        return object()

    monkeypatch.setattr("instapick.web.app.create_app", fake_create_app)
    monkeypatch.setattr("uvicorn.run", lambda app, host, port: None)
    ollama(_tags("gemma3:4b"))
    (tmp_path / "lib").mkdir()
    assert main(["annotate", str(tmp_path / "lib"), "--no-browser", "--ia", "locale"]) == 0
    assert isinstance(seen["factory"](), OllamaClient)
    assert main(["annotate", str(tmp_path / "lib"), "--no-browser", "--no-ai"]) == 0
    assert seen["factory"]() is None


# --- installer-ia ------------------------------------------------------------

def test_installer_ia_without_ollama(ollama, capsys):
    ollama(_refused)
    assert main(["installer-ia"]) == 1
    out = capsys.readouterr().out
    assert "https://ollama.com/download/windows" in out and "instapick installer-ia" in out


def test_installer_ia_model_already_there(ollama, no_claude, capsys):
    ollama(_tags("gemma3:4b"))
    assert main(["installer-ia"]) == 0
    assert "déjà installé" in capsys.readouterr().out


def test_installer_ia_pulls_with_progress(ollama, no_claude, capsys):
    pulled = []
    lines = [
        {"status": "pulling manifest"},
        {"status": "pulling aaa", "digest": "sha256:aaa", "total": 1000, "completed": 0},
        {"status": "pulling aaa", "digest": "sha256:aaa", "total": 1000, "completed": 420},
        {"status": "pulling aaa", "digest": "sha256:aaa", "total": 1000, "completed": 1000},
        {"status": "verifying sha256 digest"},
        {"status": "success"},
    ]

    def handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": []})
        assert request.url.path == "/api/pull" and request.method == "POST"
        pulled.append(json.loads(request.content))
        return httpx.Response(200, content="\n".join(json.dumps(x) for x in lines).encode())

    ollama(handler)
    assert main(["installer-ia"]) == 0
    out = capsys.readouterr().out
    assert pulled[0]["model"] == pulled[0]["name"] == "gemma3:4b" and pulled[0]["stream"] is True
    assert "42 %" in out and "100 %" in out and "installé" in out


def test_installer_ia_pull_error(ollama, no_claude, capsys):
    def handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": []})
        return httpx.Response(200, content=json.dumps({"error": "pull model manifest: file does not exist"}).encode())

    ollama(handler)
    assert main(["installer-ia", "--model", "inconnu:1b"]) == 1
    assert "file does not exist" in capsys.readouterr().out


def test_web_run_uses_local_backend(tmp_path, make_photo):
    from fastapi.testclient import TestClient

    from instapick.web.app import create_app

    paths = []

    def handler(request):
        body = json.loads(request.content)
        paths.append("images" in body["messages"][-1])
        if "aesthetic" in body["format"]["properties"]:
            return _chat_reply(json.dumps({"aesthetic": 9, "instagram_fit": 9}))
        return _chat_reply(json.dumps({"text": "Bonjour", "hashtags": ["ete"]}))

    make_photo("lib/a.jpg", size=(1200, 900), color="noise")
    app = TestClient(create_app(tmp_path / "lib", tmp_path / "out",
                                lambda: OllamaClient("gemma3:4b", _http(handler))))
    posts = app.post("/api/run", json={"count": 1, "no_ai": False}).json()["posts"]
    assert len(posts) == 1 and paths == [True, False]
    assert (Path(posts[0]) / "caption.txt").read_text(encoding="utf-8").startswith("Bonjour")
    assert app.post("/api/run", json={"count": 1, "no_ai": True}).status_code == 200
    assert len(paths) == 2  # « sans IA » : aucun appel


# --- robustesse (disjoncteur, schéma simplifié, messages, statut) --------------

def _ask(client, label="x"):
    return client.structured(Analysis, [{"type": "text", "text": "hi"}], label)


def test_breaker_after_two_timeouts(capsys, caplog):
    calls = []

    def handler(request):
        calls.append(1)
        raise httpx.ReadTimeout("lent", request=request)

    client = OllamaClient("gemma3:4b", _http(handler))
    assert [_ask(client, f"p{i}") for i in range(5)] == [None] * 5
    assert len(calls) == 2
    out = capsys.readouterr().out + caplog.text
    assert out.count("L'IA locale ne répond plus : suite du traitement sans IA") == 1


def test_breaker_resets_on_success():
    calls = []
    ok = json.dumps({"aesthetic": 6})
    replies = iter(["fail", "ok", "fail", "ok", "fail", "ok"])

    def handler(request):
        calls.append(1)
        if next(replies) == "fail":
            raise httpx.ReadTimeout("lent", request=request)
        return _chat_reply(ok)

    client = OllamaClient("gemma3:4b", _http(handler))
    results = [_ask(client) for _ in range(6)]
    assert len(calls) == 6 and results[1] is not None and results[0] is None


def test_schema_subject_box_is_simple():
    schema = local_ai.output_schema(Analysis)
    assert schema["properties"]["subject_box"] == {"type": "array", "items": {"type": "number"}}
    assert "anyOf" not in json.dumps(schema["properties"]["subject_box"])
    assert "prefixItems" not in json.dumps(schema)


@pytest.mark.parametrize("box,expected", [([], None), ([0.1, 0.2], None), ([0.1, 0.2, 0.6, 0.9], (0.1, 0.2, 0.6, 0.9))])
def test_empty_or_wrong_length_box(box, expected):
    client = OllamaClient("m", _http(lambda r: _chat_reply(json.dumps({"subject_box": box, "aesthetic": 7}))))
    a = _ask(client)
    assert a is not None and a.subject_box == expected and a.aesthetic == 7


@pytest.mark.parametrize("handler,text", [
    (lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("t", request=r)), "délai dépassé"),
    (_refused, "Ollama ne répond pas"),
    (lambda r: httpx.Response(404, json={"error": "model 'zz' not found"}), "model 'zz' not found"),
])
def test_french_warnings(handler, text, caplog):
    assert _ask(OllamaClient("m", _http(handler)), "photo.jpg") is None
    assert text in caplog.text and "photo.jpg" in caplog.text


def test_image_extraction_error_is_caught(caplog):
    client = OllamaClient("m", _http(lambda r: _chat_reply("{}")))
    assert client.structured(Analysis, [{"type": "image"}], "p") is None


def test_status_distinguishes_refused_and_mute(ollama):
    ollama(_refused)
    assert local_ai.ollama_status("m") == "absent"
    ollama(lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("t", request=r)))
    assert local_ai.ollama_status("m") == "muet"
    ollama(lambda r: httpx.Response(503))
    assert local_ai.ollama_status("m") == "muet"
    assert local_ai.PROBE_TIMEOUT == 5.0


def test_installer_ia_mute_ollama_does_not_say_install(ollama, capsys):
    ollama(lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("t", request=r)))
    assert main(["installer-ia"]) == 1
    out = capsys.readouterr().out
    assert "ne répond pas" in out and "redémarrez" in out.lower() and "download" not in out


def test_auto_mute_ollama_message(no_claude, ollama, capsys):
    ollama(lambda r: httpx.Response(500))
    assert _make_client("auto") is None
    out = capsys.readouterr().out
    assert "ne répond pas" in out and "installer-ia" not in out


def test_pull_keyboard_interrupt(ollama, capsys):
    def handler(request):
        raise KeyboardInterrupt

    ollama(handler)
    assert local_ai.pull_model("m") is False
    assert "Téléchargement interrompu" in capsys.readouterr().out
