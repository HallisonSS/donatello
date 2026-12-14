"""LLM: Ollama remoto (via WireGuard) e/ou OpenAI. LLM_PROVIDER=ollama|openai|auto."""
import httpx

from . import config as C


def _timeout():
    return httpx.Timeout(C.LLM_TIMEOUT, connect=5)


def _ollama(messages):
    r = httpx.post(f"{C.OLLAMA_URL}/api/chat", timeout=_timeout(), json={
        "model": C.OLLAMA_MODEL, "messages": messages, "stream": False, "keep_alive": "10m",
        "options": {"temperature": 0.2, "num_ctx": C.OLLAMA_NUM_CTX},
    })
    r.raise_for_status()
    return r.json()["message"]["content"]


def _openai(messages):
    r = httpx.post("https://api.openai.com/v1/chat/completions", timeout=_timeout(),
                   headers={"Authorization": f"Bearer {C.OPENAI_API_KEY}"},
                   json={"model": C.OPENAI_MODEL, "messages": messages, "temperature": 0.2})
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def chat(messages):
    """Retorna (texto, provedor_usado)."""
    order = {"ollama": ["ollama"], "openai": ["openai"]}.get(C.LLM_PROVIDER, ["ollama", "openai"])
    if not C.OPENAI_API_KEY:
        order = [p for p in order if p != "openai"]
    errors = []
    for p in order:
        try:
            return (_ollama if p == "ollama" else _openai)(messages).strip(), p
        except Exception as e:  # noqa: BLE001
            errors.append(f"{p}: {type(e).__name__}")
    raise RuntimeError("LLM indisponível (" + ", ".join(errors) + ")" if errors else "nenhum provedor LLM configurado")
