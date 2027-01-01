"""Which models are offered, which are chosen by default, and that "on this computer" means it."""

import hashlib

import pytest

from src.live import fetch
from src.live.parts import Parts


def parts(tmp_path, have=(), keys=None, cores=4, ollama=False):
    for name in have:
        for f in fetch.FILES[name]:
            p = tmp_path / f.path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x")
    return Parts(models=tmp_path, keys=keys or {}, cores=cores, ollama_models=lambda: ["llama3.2:1b"] if ollama else [])


def ready(p, kind):
    return {o["id"] for o in p.setup()[kind] if o["ready"]}


def test_what_is_missing_is_named_with_the_way_to_get_it(tmp_path):
    hears = {o["id"]: o for o in parts(tmp_path).setup()["hears"]}
    assert "src.live.fetch" in hears["parakeet"]["missing"] and "GROQ_API_KEY" in hears["groq-whisper"]["missing"]


def test_with_keys_the_quickest_parts_are_chosen(tmp_path):
    """Measured: the local recogniser beats the hosted one, the hosted voice beats the local one."""
    p = parts(tmp_path, ["parakeet", "kokoro", "turn"], {"groq": "k", "openrouter": "k"})
    assert p.setup()["defaults"] == {"hears": "parakeet", "thinks": "groq-gpt-oss-20b", "speaks": "router-inworld"}


def test_without_keys_everything_runs_here(tmp_path):
    p = parts(tmp_path, ["parakeet", "kokoro", "turn"], ollama=True)
    assert p.setup()["defaults"] == {"hears": "parakeet", "thinks": "ollama", "speaks": "kokoro"}


def test_a_setup_that_cannot_hold_a_call_says_so(tmp_path):
    assert parts(tmp_path).setup()["cannot"] == "Mava can't think and can't speak yet."
    assert parts(tmp_path, ["kokoro", "turn"], {"groq": "k"}).setup()["cannot"] == ""


def test_the_voice_on_this_computer_has_no_hosted_stand_in(tmp_path, monkeypatch):
    """Otherwise a sentence about a customer could leave the computer after all."""
    p = parts(tmp_path, ["parakeet", "kokoro", "turn"], {"groq": "k", "openrouter": "k"})
    monkeypatch.setattr(p, "_load", lambda name: name)
    assert p.line_up("speaks", "kokoro") == ["kokoro"]
    assert p.line_up("hears", "parakeet") == ["parakeet"]
    assert p.line_up("speaks", "router-inworld") == ["router-inworld", "router-kokoro", "router-fish", "kokoro"]
    assert p.line_up("hears", "groq-whisper") == ["groq-whisper", "parakeet"]


def test_a_download_that_was_changed_on_the_way_is_not_kept(tmp_path):
    f = fetch.File("a/b.bin", "https://x/b.bin", hashlib.sha256(b"good").hexdigest(), 4)
    with pytest.raises(ValueError, match="b.bin"):
        fetch.keep(f, tmp_path, iter([b"ba", b"d!"]))
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]
    fetch.keep(f, tmp_path, iter([b"go", b"od"]))
    assert (tmp_path / "a/b.bin").read_bytes() == b"good"


async def test_without_the_turn_model_the_call_works_and_only_waits_longer(tmp_path):
    p = parts(tmp_path, ["parakeet", "kokoro"], {"groq": "k"})
    assert p.setup()["typing_only"] is False
    assert await p.turn_end().completion(bytes(1024)) is None


def test_all_calls_share_one_connection_to_each_service(tmp_path):
    """A new connection for every answer costs the caller a few hundred milliseconds each time."""
    p = parts(tmp_path, ["kokoro"], {"groq": "k", "openrouter": "k"})
    clients = {id(m._client) for _ in range(2) for _, m in p.chain("groq-gpt-oss-20b", "RULES")._providers}
    clients |= {id(p._make(n)._client) for n in ("groq-whisper", "router-inworld")}
    assert len(clients) == 1
    assert p.web()._transport._pool._keepalive_expiry >= 60


def test_an_assistants_voice_decides_what_speaks(tmp_path):
    keys = {"openrouter": "k"}
    both = parts(tmp_path, ["kokoro"], keys)
    assert both.speaks_for({"base": "abby", "here": False}) == "router-inworld"
    assert both.speaks_for({"base": "ila", "here": False}) == "router-kokoro"
    assert both.speaks_for({"base": "ila", "here": True}) == "kokoro"
    assert parts(tmp_path, ["kokoro"]).speaks_for({"base": "ila", "here": False}) == "kokoro"         # no key
    assert parts(tmp_path / "empty", [], keys).speaks_for({"base": "ila", "here": True}) == "router-kokoro"     # not fetched


def test_a_stand_in_keeps_the_assistants_voice_and_the_studio_learns_who_speaks(tmp_path, monkeypatch):
    from src.control.providers import ProviderError
    from src.live.assistants import MAVA
    p, asked = parts(tmp_path, ["parakeet", "kokoro", "turn"], {"openrouter": "k"}), []

    class V:
        def __init__(self, name):
            self.name = name

        def like(self, voice, pace, pitch):
            asked.append((self.name, voice, pace, pitch))
            return self
    monkeypatch.setattr(p, "_load", V)
    p.voice("router-kokoro", {**MAVA, "base": "ila", "c": {**MAVA["c"], "pace": 1.1}})
    assert ("router-kokoro", "hf_alpha", 1.1, 0) in asked and ("kokoro", "hf_alpha", 1.1, 0) in asked
    assert p.trouble() == ""
    p._heard_of("router-inworld", ProviderError("refused", "m", "402 x"))
    p._heard_of("kokoro", None)
    assert p.trouble() == "Inworld TTS 2 on OpenRouter has no credit left, so Kokoro on this computer speaks instead."
    p._heard_of("router-inworld", None)
    assert p.trouble() == ""


def test_each_service_is_asked_for_a_voice_it_has(tmp_path, monkeypatch):
    """Abby exists only at Inworld. Without a key the first assistant was mute, because Kokoro was asked for "Abby"."""
    from src.live.assistants import MAVA, VOICES

    class V:
        def __init__(self, name):
            self.name = name

        def like(self, voice, pace, pitch):
            asked.append((self.name, voice, pace))
            return self
    quick = {**MAVA["c"], "pace": 1.1}
    for keys in ({}, {"openrouter": "k"}):
        p = parts(tmp_path, ["kokoro"], keys)
        monkeypatch.setattr(p, "_load", V)
        for base, *_ in VOICES:
            for here in (False, True):
                a, asked = {**MAVA, "base": base, "here": here, "c": quick}, []
                p.voice(p.speaks_for(a), a)
                assert asked, (base, here, keys)
                for service, voice, pace in asked:
                    assert pace == 1.1 and (voice == "Abby") == (service == "router-inworld"), (base, here, keys, asked)
