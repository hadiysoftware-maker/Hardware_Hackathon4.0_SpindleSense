"""Prepare a local configuration and a unique shared board key. Never overwrite a pairing."""
from pathlib import Path
import secrets
import shutil

folder = Path(__file__).resolve().parents[1] / "firmware" / "SpindleSense"
config = folder / "config.h"
if not config.exists():
    shutil.copyfile(folder / "config.h.example", config)
key = folder / "link_key.h"
if not key.exists():
    with key.open("x", encoding="ascii") as stream:
        stream.write("#pragma once\n#include <stdint.h>\nstatic const uint8_t LINK_KEY[32] = {"
                     + ",".join(map(str, secrets.token_bytes(32))) + "};\n")
print("Pairing files ready. Edit Wi-Fi settings in firmware/SpindleSense/config.h.")
