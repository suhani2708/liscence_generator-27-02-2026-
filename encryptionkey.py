# encryptionkey.py
from cryptography.fernet import Fernet

# Generate a secure 32-byte key for Fernet encryption
key = Fernet.generate_key()

# Print it so you can copy it
print("Your encryption key is:")
print(key)
print("\n👉 Copy the line above (including b'...') and paste it into your license_generator.py as ENCRYPTION_KEY.")