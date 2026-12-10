from sentinela.bot import para_telegram, permitidos


def test_markdown_is_converted_for_telegram():
    assert para_telegram("**dentro do normal**\n* item\n- outro") == "*dentro do normal*\n• item\n• outro"


def test_allowed_chats_parse(monkeypatch):
    monkeypatch.setenv("ALLOWED_CHAT_IDS", "123, 456 789")
    assert permitidos() == {123, 456, 789}
    monkeypatch.setenv("ALLOWED_CHAT_IDS", "")
    assert permitidos() == set()


def test_authorized_file_extends_env_list(tmp_path, monkeypatch):
    import json

    from sentinela import bot

    monkeypatch.setattr(bot, "AUTORIZADOS", tmp_path / "a.json")
    monkeypatch.setenv("ALLOWED_CHAT_IDS", "111")
    assert bot.admin() == 111 and bot.permitidos() == {111}
    (tmp_path / "a.json").write_text(json.dumps({"autorizados": {"222": "Fulano"}, "pedidos": {}}))
    assert bot.permitidos() == {111, 222}
    assert bot.admin() == 111  # only the .env owner administers
