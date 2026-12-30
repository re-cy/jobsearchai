"""The port the server serves on (brief 69 (c)): DEFAULT_PORT, the port when none is set;
SERVE_PORT, the port this process serves on, None until cmd_serve sets it at start through
set_serve_port, its one rebinding; and api_port, the port a single run is told; moved out of
server.py unchanged, but for set_serve_port, which is new, declared with the edit of cmd_serve in
bin/edits/69.json. REN-364 (a): serving, whether this process is a server (its port is set); the
scheduler starts a sweep only where it is. No imports.
"""


DEFAULT_PORT = 8765
# Brief 38: the port this process serves on, set once by cmd_serve. Every agent's browser guard is told this
# port (jobsearchai.adapter), never the live default, so that a scratch server's agents are kept from that server.
SERVE_PORT = None


def api_port():
    """The port a single run is told: the one this server resolved at start, else the default."""
    return SERVE_PORT or DEFAULT_PORT


def serving():
    """REN-364 (a): whether this process serves, which is whether cmd_serve has set its port. In a process that never
    served (a probe, a test, a command of server.py other than serve) api_port() is the default port, the live
    server's: on 2026-11-17 a probe's tick posted a sweep's start there (run 9390). The scheduler's fire and its POST
    ask this first and send nothing where it is False."""
    return bool(SERVE_PORT)


def set_serve_port(port):
    """Brief 69: set once by cmd_serve at start, the port this process serves on and what a single
    run is told from then on (api_port); the one rebinding of SERVE_PORT, held in this module."""
    global SERVE_PORT
    SERVE_PORT = port
