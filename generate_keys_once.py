# generate_keys_once.py — run ONCE only!
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives import serialization
from pathlib import Path

CONFIG_DIR = Path("config")
CONFIG_DIR.mkdir(exist_ok=True)

private_key = rsa.generate_private_key(
    public_exponent=65537,
    key_size=2048,
)

public_key = private_key.public_key()

# Save private key — KEEP SECRET! Only in License Generator's config/
with open(CONFIG_DIR / "private_key.pem", "wb") as f:
    f.write(
        private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption()
        )
    )

# Save public key — this goes into FTB app
with open(CONFIG_DIR / "public_key.pem", "wb") as f:
    f.write(
        public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )

print("✅ Keys saved in config/ folder")
print("⚠️  private_key.pem = SECRET (never share)")
print("✅ public_key.pem = safe to embed in FTB")