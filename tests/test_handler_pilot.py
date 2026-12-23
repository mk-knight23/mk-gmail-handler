from gmail_handler import config
from gmail_handler.reply_targeting import is_robot


def test_private_config(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "_cached", None)
    private = tmp_path / "private.yaml"
    private.write_text("account: {email: pilot@example.org}")
    monkeypatch.setenv("MK_HANDLER_CONFIG", str(private))
    assert config.load_config(reload=True).account_email == "pilot@example.org"
    other = tmp_path / "explicit.yaml"
    other.write_text("account: {email: other@example.org}")
    assert config.load_config(other).account_email == "other@example.org"


def test_relay_filter():
    for addr in ("reviews@ambitionbox.com", "relay==@naukri.com",
                 "weekly@substack.com", "jobs2@messages.naukri.com",
                 "weekly@hey.simplify.jobs", "jushey@tryinstahyre.com"):
        assert is_robot(addr)[0]
    assert not is_robot("priya@naukri.com")[0]
    assert not is_robot("reviews@example.com")[0]
