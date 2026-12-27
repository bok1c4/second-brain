from pathlib import Path
from sb.config import Settings, load_settings


def test_defaults_and_overrides():
    s = load_settings({})
    assert s.bot_name == "Beležnik" and s.port == 8700 and s.audio_days == 30
    assert s.poll_seconds == 2.0 and s.my_names == ()
    s = load_settings({"SB_MY_NAMES": "Marko Marković, Marko", "SB_PORT": "9000"})
    assert s.my_names == ("Marko Marković", "Marko") and s.port == 9000


def test_default_second_pass_precision_fits_next_to_vexa_on_8gb():
    # float16 ne staje na karticu od 8 GB dok Vexina jedinica radi (docs/spikes.md).
    assert Settings().final_compute == "int8_float16"
    assert "SB_FINAL_COMPUTE=int8_float16" in (Path(__file__).parent.parent / ".env.example").read_text()


def test_service_listens_on_the_configured_port_and_only_locally(monkeypatch):
    # SB_PORT je ranije bio čitan, ali ga servis nije koristio.
    import uvicorn
    from sb import __main__ as entry
    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: seen.update(app=app, **kwargs))
    monkeypatch.setenv("SB_PORT", "9123")
    entry.main()
    # Otvoren panel drži vezu (tok transkripta); bez roka servis pri gašenju čeka na nju
    # i restart usred poziva traje do 90 s.
    assert seen == {"app": "sb.app:app", "host": "127.0.0.1", "port": 9123, "timeout_graceful_shutdown": 2}
    assert "TimeoutStopSec=10" in (Path(__file__).parent.parent / "deploy" / "second-brain.service").read_text()
    unit = (Path(__file__).parent.parent / "deploy" / "second-brain.service").read_text()
    assert "/.venv/bin/python -m sb" in unit and "--port" not in unit
