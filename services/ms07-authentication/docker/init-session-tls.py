"""Generate local TLS material and a technical credential in a new private directory."""

import ipaddress
import os
import secrets
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def subject(name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])


def certificate(name: str, issuer: x509.Name, public_key: ec.EllipticCurvePublicKey) -> x509.CertificateBuilder:
    now = datetime.now(UTC)
    return (
        x509.CertificateBuilder()
        .subject_name(subject(name)).issuer_name(issuer).public_key(public_key)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=30))
    )


def main(directory: Path) -> None:
    os.umask(0o077)
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = subject("VisionQuality local session CA")
    ca = (
        certificate("VisionQuality local session CA", ca_name, ca_key.public_key())
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, None, None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    (directory / "ca.pem").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    for file, name, identities in (
        ("authority", "ms07-authority", [x509.DNSName("ms07-authority")]),
        (
            "publisher",
            "localhost",
            [
                x509.DNSName("localhost"),
                x509.DNSName("ms03-publisher"),
                x509.DNSName("ms03-publisher.vq360"),
                x509.DNSName("ms03-publisher.vq360.svc"),
                x509.DNSName("ms03-publisher.vq360.svc.cluster.local"),
                x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
            ],
        ),
    ):
        key = ec.generate_private_key(ec.SECP256R1())
        cert = (
            certificate(name, ca.subject, key.public_key())
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName(identities), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256())
        )
        (directory / f"{file}.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        (directory / f"{file}-key.pem").write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
        ))
    (directory / "ms03-service-secret").write_text(secrets.token_urlsafe(48) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
