"""Local HTTP only. Keep the deployed container settings unchanged."""
from config.settings_container import *  # noqa: F403

# The Compose network has no Azure TLS terminator.
SECURE_PROXY_SSL_HEADER = None
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
