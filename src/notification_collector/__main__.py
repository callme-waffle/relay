import os
import sys
from pathlib import Path

import uvicorn

from .main import create_app

role = sys.argv[1]
app = create_app(
    Path(os.environ["COLLECTOR_DB"]),
    role,
    networks=os.getenv("ADMIN_NETWORKS", "127.0.0.1/32,::1/128"),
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
