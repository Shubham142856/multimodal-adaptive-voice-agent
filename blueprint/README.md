# Problems of the old server, as a script

```bash
python blueprint/audit/probes.py
```

It needs the packages in `requirements.txt`. It works on temporary databases and a local test server and does not call
outside services. Each line says `PRESENT` or `fixed`. Today 6 of 23 are fixed: the ones that moved money or gave approvals
without permission.

What used to be here has moved: the reference code is now `src/control/`, and the console became the call page in `src/live/`.
The design is in [`docs/blueprint/`](../docs/blueprint/README.md).
