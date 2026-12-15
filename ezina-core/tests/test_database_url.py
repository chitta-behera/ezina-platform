"""DATABASE_URL handling: SSL is always verified; sslrootcert trusts a given CA bundle (AWS RDS global-bundle.pem)."""
from __future__ import annotations

import ssl
import subprocess

import pytest

from app.database import normalize_database_url as core_normalize
from ezina_domain.database import normalize_database_url as domain_normalize

BOTH = pytest.mark.parametrize("normalize", [core_normalize, domain_normalize])


def ca_file(tmp_path) -> str:
    key, crt = tmp_path / "ca.key", tmp_path / "ca.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(crt),
                    "-days", "1", "-subj", "/CN=test-ca"], check=True, capture_output=True)
    return str(crt)


@BOTH
def test_require_verifies_with_the_system_cas(normalize):
    url, args = normalize("postgresql://u:p@db.example.com:5432/ezina?sslmode=require")
    assert url == "postgresql+asyncpg://u:p@db.example.com:5432/ezina" and args["ssl"] is True


@BOTH
def test_sslrootcert_trusts_that_bundle_and_still_verifies(normalize, tmp_path):
    cafile = ca_file(tmp_path)
    url, args = normalize(f"postgresql://u:p@x.rds.amazonaws.com/ezina?sslmode=verify-full&sslrootcert={cafile}")
    assert "sslrootcert" not in url and "sslmode" not in url
    ctx = args["ssl"]
    assert isinstance(ctx, ssl.SSLContext) and ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
    assert any(c["subject"] == ((("commonName", "test-ca"),),) for c in ctx.get_ca_certs())


@BOTH
def test_no_ssl_and_a_missing_bundle(normalize, tmp_path):
    assert "ssl" not in normalize("postgresql://u:p@localhost/ezina")[1]
    assert "ssl" not in normalize("postgresql://u:p@localhost/ezina?sslmode=disable")[1]
    with pytest.raises(FileNotFoundError):
        normalize(f"postgresql://u:p@h/ezina?sslmode=require&sslrootcert={tmp_path}/missing.pem")
