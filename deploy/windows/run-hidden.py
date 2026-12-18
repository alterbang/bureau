"""Launch Bureau processes without creating a console window."""

import os
from pathlib import Path
import subprocess
import sys
import traceback


def main():
    log = Path(os.environ["LOCALAPPDATA"]) / "Bureau" / "bureau-service.log"
    try:
        if sys.argv[1:2] == ["--app"]:
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open("ab") as output:
                return subprocess.call(
                    sys.argv[2:], stdout=output, stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
        powershell = (
            Path(os.environ["SystemRoot"])
            / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        )
        return subprocess.call(
            [str(powershell), *sys.argv[1:]],
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except OSError:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as file:
            traceback.print_exc(file=file)
        raise


if __name__ == "__main__":
    raise SystemExit(main())
