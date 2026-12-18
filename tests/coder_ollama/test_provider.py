TOKEN = "s3cret-token-value"


def env(stub):
    return {"CODER_URL": stub.url, "CODER_SESSION_TOKEN": TOKEN}


def test_diff_creates_when_missing(mod):
    assert mod.diff(None) == {**mod.DESIRED, "api_keys": ["ollama"]}


def test_diff_empty_when_in_sync(mod):
    assert mod.diff(dict(mod.DESIRED, id="p1")) == {}


def test_diff_reports_base_url_enabled_and_display_name_drift(mod):
    have = dict(mod.DESIRED, id="p1", base_url="http://elsewhere/v1", enabled=False)
    assert mod.diff(have) == {"base_url": mod.DESIRED["base_url"], "enabled": True}
    have = dict(mod.DESIRED, id="p1", display_name="Old")
    assert mod.diff(have) == {"display_name": mod.DESIRED["display_name"]}


def test_find_provider_ignores_other_names(mod):
    other = {"name": "gpt-via-requesty"}
    mine = {"name": "ollama", "id": "p1"}
    assert mod.find_provider([other, mine]) == mine
    assert mod.find_provider([other]) is None


def test_apply_creates_once_then_noops(mod, stub):
    client = mod.Client(stub.url, TOKEN)
    assert mod.apply(client) == 0
    assert [(m, p) for m, p, _ in stub.writes] == [("POST", "/api/v2/ai/providers")]
    assert mod.apply(client) == 0
    assert len(stub.writes) == 1


def test_apply_patches_drift_only_ollama(mod, stub):
    stub.providers = [
        {"id": "p9", "name": "x-via-requesty", "enabled": False},
        dict(mod.DESIRED, id="p1", enabled=False),
    ]
    mod.apply(mod.Client(stub.url, TOKEN))
    assert stub.writes == [("PATCH", "/api/v2/ai/providers/p1", {"enabled": True})]


def test_check_exit_codes(mod, stub):
    client = mod.Client(stub.url, TOKEN)
    assert mod.check(client) == 1
    mod.apply(client)
    assert mod.check(client) == 0
    assert stub.writes and len(stub.writes) == 1


def test_main_requires_env(mod, capsys):
    assert mod.main(["check"], env={}) != 0
    assert "CODER_URL" in capsys.readouterr().err
    assert mod.main(["check"], env={"CODER_URL": "http://x"}) != 0
    assert "CODER_SESSION_TOKEN" in capsys.readouterr().err


def test_unauthorized_is_one_line(mod, stub, capsys):
    stub.fail_status = 401
    assert mod.main(["check"], env=env(stub)) != 0
    err = capsys.readouterr().err.strip()
    assert "401" in err
    assert "\n" not in err
    assert TOKEN not in err


def test_unreachable_is_one_line(mod, capsys):
    e = {"CODER_URL": "http://127.0.0.1:1", "CODER_SESSION_TOKEN": TOKEN}
    assert mod.main(["check"], env=e) != 0
    err = capsys.readouterr().err.strip()
    assert err and "\n" not in err
    assert TOKEN not in err
