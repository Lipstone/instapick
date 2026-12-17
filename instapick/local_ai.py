"""IA locale gratuite via Ollama (http://127.0.0.1:11434), sans clé ni compte."""
from __future__ import annotations

import json
import logging
import os
import re

import httpx
from pydantic import BaseModel

log = logging.getLogger(__name__)

OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "gemma3:4b"
MODEL_ENV = "INSTAPICK_OLLAMA_MODEL"
DOWNLOAD_URL = "https://ollama.com/download/windows"
CHAT_TIMEOUT = 300.0
PROBE_TIMEOUT = 2.0
# Un téléchargement de plusieurs Go : pas de limite globale, mais 10 min sans aucun octet = échec.
PULL_TIMEOUT = httpx.Timeout(10.0, read=600.0)

JSON_HINT = "Réponds uniquement par un objet JSON conforme au schéma demandé."


def make_http(timeout) -> httpx.Client:
    # trust_env=False : un proxy système (fréquent en entreprise) ne doit pas intercepter 127.0.0.1.
    return httpx.Client(base_url=OLLAMA_URL, timeout=timeout, trust_env=False)


def model_name(option: str | None = None) -> str:
    return option or os.environ.get(MODEL_ENV) or DEFAULT_MODEL


def _full(name: str) -> str:
    return name if ":" in name else f"{name}:latest"


def ollama_status(model: str) -> str:
    """« absent » (Ollama ne répond pas), « sans-modele » ou « pret »."""
    try:
        with make_http(PROBE_TIMEOUT) as http:
            resp = http.get("/api/tags")
            resp.raise_for_status()
            models = resp.json().get("models") or []
    except (httpx.HTTPError, ValueError, AttributeError):
        return "absent"
    names = {_full(m.get("name") or m.get("model") or "") for m in models if isinstance(m, dict)}
    return "pret" if _full(model) in names else "sans-modele"


def output_schema(output_format: type[BaseModel]) -> dict:
    """Schéma JSON imposé au modèle : tous les champs obligatoires (sinon un petit modèle répond
    souvent « {} »), sans le champ interne `source` que l'outil remplit lui-même."""
    schema = output_format.model_json_schema()
    schema["properties"].pop("source", None)
    schema["required"] = list(schema["properties"])
    return schema


class OllamaClient:
    """Client minimal offrant l'appel structuré utilisé par l'analyse et les légendes."""

    def __init__(self, model: str = DEFAULT_MODEL, http: httpx.Client | None = None):
        self.model = model
        self._http = http

    @property
    def cache_tag(self) -> str:
        # Nom de fichier valable sous Windows : « gemma3:4b » → « locale-gemma3_4b ».
        return "locale-" + re.sub(r"[^A-Za-z0-9._-]", "_", self.model)

    def _client(self) -> httpx.Client:
        if self._http is None:
            self._http = make_http(CHAT_TIMEOUT)
        return self._http

    def structured(self, output_format: type[BaseModel], content: list, label: str):
        texts = [b["text"] for b in content if b.get("type") == "text"]
        images = [b["source"]["data"] for b in content if b.get("type") == "image"]
        message = {"role": "user", "content": "\n\n".join([*texts, JSON_HINT])}
        if images:
            message["images"] = images
        body = {
            "model": self.model,
            "messages": [message],
            "stream": False,
            "format": output_schema(output_format),
            "options": {"temperature": 0.2},
        }
        try:
            resp = self._client().post("/api/chat", json=body)
            resp.raise_for_status()
            return output_format.model_validate_json(resp.json()["message"]["content"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            # ValueError couvre le JSON invalide et la ValidationError de pydantic.
            log.warning("IA locale indisponible pour %s (%s) : mode dégradé", label, exc)
            return None


def pull_model(model: str, out=print) -> bool:
    """Télécharge le modèle via `POST /api/pull` en affichant un pourcentage (par pas de 5 %
    par fichier du modèle) ; True si réussi. `name` en plus de `model` pour les anciens Ollama."""
    last = None
    try:
        with make_http(PULL_TIMEOUT) as http:
            with http.stream("POST", "/api/pull", json={"model": model, "name": model, "stream": True}) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if not line.strip():
                        continue
                    event = json.loads(line)
                    if not isinstance(event, dict):
                        continue
                    if event.get("error"):
                        out(f"Erreur d'Ollama : {event['error']}")
                        return False
                    total, done = event.get("total"), event.get("completed")
                    if total and done is not None:
                        pct = int(done * 100 / total)
                        if last is None or pct < last or pct - last >= 5 or (pct == 100 and last != 100):
                            out(f"  Téléchargement : {pct} %")
                            last = pct
                    if event.get("status") == "success":
                        return True
    except (httpx.HTTPError, ValueError) as exc:
        out(f"Téléchargement interrompu ({exc}). Relancez : instapick installer-ia")
        return False
    out("Téléchargement inachevé. Relancez : instapick installer-ia")
    return False
