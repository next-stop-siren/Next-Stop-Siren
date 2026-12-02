"""Maintenance argument failures never connect or echo pasted secrets."""

from unittest.mock import patch

import pytest

from app.admin import main


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--user-id", "0"],
        ["--user-id", "01"],
        ["--user-id", "9223372036854775808"],
        ["--user-id", "fixture-secret@example.test"],
        ["--user-id", "1", "--grant", "--revoke"],
        ["--user-id", "1", "--password", "fixture-secret"],
    ],
)
def test_invalid_maintenance_arguments_never_connect_or_echo_input(args, capsys):
    with patch("app.db.create_db_engine") as create, pytest.raises(SystemExit) as caught:
        main(args)
    assert caught.value.code == 2
    create.assert_not_called()
    output = capsys.readouterr()
    assert "fixture-secret" not in output.out + output.err
