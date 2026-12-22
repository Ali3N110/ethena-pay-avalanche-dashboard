"""Entry point: python scripts/build_data.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from epay import build  # noqa: E402
from epay.net import say  # noqa: E402

if __name__ == "__main__":
    try:
        code = build.run(offline="--offline" in sys.argv)
    except Exception as e:  # noqa: BLE001 (a traceback could print an address into a public log)
        tb, where = e.__traceback__, ""
        while tb:
            where, tb = f"{os.path.basename(tb.tb_frame.f_code.co_filename)}:{tb.tb_lineno}", tb.tb_next
        say(f"error at {where}: {type(e).__name__}: {e}")
        build.mark_failed(f"The run stopped: {type(e).__name__}")
        code = 1
    sys.exit(code)