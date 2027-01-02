import asyncio
import ipaddress
import os
import sys
from pathlib import Path

import uvicorn

from .main import create_app

role = sys.argv[1]
if role == "worker":
    from .worker import serve

    asyncio.run(serve(os.environ["COLLECTOR_DB"]))
    raise SystemExit(0)

networks = os.getenv("ADMIN_NETWORKS", "127.0.0.1/32,::1/128")
# Docker maps traffic published on the host loopback to its bridge gateway.
# Never add the gateway automatically for a non-loopback host binding.
if role == "admin" and os.getenv("COMPOSE_ADMIN_BIND") == "127.0.0.1":
    for route in Path("/proc/net/route").read_text().splitlines()[1:]:
        _, dest, gateway, *_ = route.split()
        if dest == "00000000" and gateway != "00000000":
            networks += "," + str(ipaddress.IPv4Address(bytes.fromhex(gateway)[::-1]))
            break

app = create_app(
    os.environ["COLLECTOR_DB"],
    role,
    networks=networks,
    password_file=Path(os.getenv("ADMIN_PASSWORD_FILE", "/run/secrets/admin_password")),
)
certs = Path(os.getenv("CERT_DIR", "/tls"))
uvicorn.run(
    app,
    host=os.getenv("LISTEN_HOST", "0.0.0.0"),
    port=int(os.getenv("PORT", "8443")),
    proxy_headers=False,
    access_log=False,
    ssl_certfile=str(certs / "cert.pem"),
    ssl_keyfile=str(certs / "key.pem"),
)
