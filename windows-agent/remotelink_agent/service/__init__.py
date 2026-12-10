"""RemoteLink service side: the always-on LocalSystem component (tunnel, front door, sign-in-screen endpoint, unlock broker).

Layout:  ipc.py (pipes)  vault.py (Windows credential in an LSA secret)  state.py (lock/sleep state machine)
         broker.py (unlock tickets + the two IPC endpoints)  frontdoor.py (TLS proxy)  gatekeeper.py (endpoint while no
         desktop agent runs)  host.py (everything assembled; also runnable on any OS for development)
"""
