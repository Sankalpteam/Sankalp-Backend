import base64
import json

import pytest

from app.user.integrations import token_store


class _FakeCertificate:
    def __init__(self, source):
        self.source = source
        self.project_id = "sankalp-2140d"


@pytest.fixture
def fake_certificate(monkeypatch):
    from firebase_admin import credentials

    monkeypatch.setattr(credentials, "Certificate", _FakeCertificate)
    return _FakeCertificate


def _service_account_json() -> str:
    return json.dumps(
        {
            "type": "service_account",
            "project_id": "sankalp-2140d",
            "private_key": "line1\\nline2",
        }
    )


def test_credential_accepts_a_file_path(tmp_path, fake_certificate) -> None:
    path = tmp_path / "service-account.json"
    path.write_text(_service_account_json(), encoding="utf-8")

    credential = token_store._credential_from_value(str(path))

    assert credential.source == str(path)


def test_credential_accepts_json_content_and_fixes_escaped_newlines(fake_certificate) -> None:
    credential = token_store._credential_from_value(_service_account_json())

    assert isinstance(credential.source, dict)
    assert credential.source["project_id"] == "sankalp-2140d"
    assert credential.source["private_key"] == "line1\nline2"


def test_credential_accepts_quoted_json_content(fake_certificate) -> None:
    credential = token_store._credential_from_value(f"'{_service_account_json()}'")

    assert credential.source["project_id"] == "sankalp-2140d"


def test_credential_accepts_base64_json(fake_certificate) -> None:
    encoded = base64.b64encode(_service_account_json().encode("utf-8")).decode("ascii")

    credential = token_store._credential_from_value(encoded)

    assert credential.source["project_id"] == "sankalp-2140d"


def test_credential_reports_a_missing_file(monkeypatch) -> None:
    monkeypatch.delenv("HOME", raising=False)

    with pytest.raises(FileNotFoundError):
        token_store._credential_from_value("/definitely/not/a/service-account.json")
