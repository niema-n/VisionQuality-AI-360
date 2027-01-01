"""Create or renew the local HTTPS identity of the portal gateway.

A private CA, constrained by X.509 name constraints to localhost, 127.0.0.1 and
::1, signs a one-year server certificate. Installing the CA certificate in a
trust store therefore cannot vouch for any other host. The CA private key stays
in --ca-dir and is never written to --out, which the gateway container mounts.
"""

import argparse
import ipaddress
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

CA_DAYS = 1826
LEAF_DAYS = 365
RENEW_BEFORE = timedelta(days=30)
LOOPBACK = (ipaddress.ip_address("127.0.0.1"), ipaddress.ip_address("::1"))


def write(path: Path, data: bytes, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)  # an earlier read-only file must be replaced, not rewritten
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(data)
    path.chmod(mode)


def private_pem(key) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def name(common_name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "VisionQuality AI 360 local"),
                      x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def load_or_create_ca(directory: Path, now: datetime):
    certificate, secret = directory / "ca.pem", directory / "ca-key.pem"
    if certificate.exists() and secret.exists():
        ca = x509.load_pem_x509_certificate(certificate.read_bytes())
        if ca.not_valid_after_utc - now > RENEW_BEFORE:
            return ca, serialization.load_pem_private_key(secret.read_bytes(), None)
    key = ec.generate_private_key(ec.SECP256R1())
    subject = name("VisionQuality local CA")
    ca = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
          .not_valid_after(now + timedelta(days=CA_DAYS))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
          .add_extension(x509.NameConstraints(
              [x509.DNSName("localhost"), *(x509.IPAddress(ipaddress.ip_network(a)) for a in LOOPBACK)], None),
              critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
          .sign(key, hashes.SHA256()))
    write(secret, private_pem(key), 0o600)
    write(certificate, ca.public_bytes(serialization.Encoding.PEM), 0o644)
    return ca, key


def issue_leaf(ca, ca_key, now: datetime):
    key = ec.generate_private_key(ec.SECP256R1())
    alternatives = [x509.DNSName("localhost"), *(x509.IPAddress(address) for address in LOOPBACK)]
    leaf = (x509.CertificateBuilder().subject_name(name("localhost")).issuer_name(ca.subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=LEAF_DAYS))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(True, False, False, False, False, False, False, False, False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectAlternativeName(alternatives), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
    return leaf, key


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ca-dir", type=Path, required=True, help="private directory for the CA key")
    parser.add_argument("--out", type=Path, required=True, help="directory mounted by the gateway")
    parser.add_argument("--force", action="store_true", help="issue a new server certificate now")
    options = parser.parse_args()
    now = datetime.now(UTC)
    ca, ca_key = load_or_create_ca(options.ca_dir, now)
    current = options.out / "gateway.pem"
    if not options.force and current.exists() and (options.out / "gateway-key.pem").exists():
        existing = x509.load_pem_x509_certificate(current.read_bytes())
        if existing.issuer == ca.subject and existing.not_valid_after_utc - now > RENEW_BEFORE:
            print("kept", existing.not_valid_after_utc.date())
            return
    leaf, key = issue_leaf(ca, ca_key, now)
    write(options.out / "gateway-key.pem", private_pem(key), 0o644)  # readable by the nginx user, never the CA key
    write(current, leaf.public_bytes(serialization.Encoding.PEM), 0o644)
    write(options.out / "ca.pem", ca.public_bytes(serialization.Encoding.PEM), 0o644)
    print("issued", leaf.not_valid_after_utc.date())


if __name__ == "__main__":
    main()
