from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def identity(directory: Path, address: str) -> tuple[Path, str]:
    """Keep one self-signed server identity per local address."""
    address = ip_address(address)
    path = directory / f"local-{address}.pem"
    now = datetime.now(timezone.utc)
    if path.exists():
        try:
            cert = x509.load_pem_x509_certificate(path.read_bytes())
            if cert.not_valid_before_utc <= now < cert.not_valid_after_utc:
                return path, cert.fingerprint(hashes.SHA256()).hex(":").upper()
        except ValueError:
            pass

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"PocketBridge {address}")])
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(address)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )
    combined = cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
    )
    temporary = path.with_suffix(".tmp")
    temporary.write_bytes(combined)
    temporary.replace(path)
    return path, cert.fingerprint(hashes.SHA256()).hex(":").upper()
