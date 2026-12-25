"""Independent worker polls each registered workspace, isolating failures."""
import time
import logging
from . import core, auth

def cycle():
    processed=False
    for workspace in auth.workspaces():
        try:
            with core.use_db(auth.workspace_path(workspace)):
                processed=core.deliver_one() or processed
        except Exception:
            logging.exception("Workspace delivery retry")
    return processed

if __name__=="__main__":
    logging.basicConfig(level=logging.INFO)
    auth.init()
    while True:
        try:
            if not cycle(): time.sleep(1)
        except Exception:
            logging.exception("Worker retry")
            time.sleep(2)
