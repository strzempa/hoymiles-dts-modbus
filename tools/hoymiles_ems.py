#!/usr/bin/env python3
"""Moved to hoymiles2mqtt/hoymiles_ems.py (also installable: pip install git+https://github.com/strzempa/hoymiles-dts-modbus
-> command `hoymiles-ems`). This shim keeps old command lines working.
PL: Przeniesione do hoymiles2mqtt/hoymiles_ems.py (instalacja pip -> polecenie `hoymiles-ems`)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hoymiles2mqtt"))
from hoymiles_ems import main  # noqa: E402

if __name__ == "__main__":
    main()
