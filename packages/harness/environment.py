"""The subprocess environment, and the refusal that keeps it honest.

Stage 1 ran with a token-trimming proxy (llmtrim) in the shell, forwarded into every run by
the environment allowlist.  That applies part of the F1 treatment to the control arm and makes
billed tokens a different quantity from what the interface produced, which is a confound in the
measure the study exists to report.  `NO_PROXY` covered localhost and RFC1918 only, so the
Anthropic host was proxied by construction rather than by accident.

Nothing prevented recurrence, so proxy variables are no longer forwarded by default and a
campaign refuses to start while any is configured.  `--trust-proxy` is the deliberate opt-in for
a machine that genuinely needs a corporate TLS proxy, and it writes itself into campaign meta so
the fact can never be silent again.
"""

import hashlib
import os

# Everything that can move a run's traffic through, or trust, something other than the API.
PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy",
                   "NO_PROXY", "no_proxy", "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS")

# Allowlist, never a copy: ANTHROPIC_API_KEY or a provider variable leaking in would silently
# move runs off the subscription.
BASE_ENVIRONMENT = ("HOME", "USER", "LOGNAME", "XDG_CONFIG_HOME", "CLAUDE_CONFIG_DIR",
                    "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_OAUTH_REFRESH_TOKEN")


class ProxyConfigured(RuntimeError):
    """A network-interception variable is set and the campaign did not opt in to one."""


def configured_proxies(environment=None):
    """The proxy variables that are actually set, in declaration order."""
    source = os.environ if environment is None else environment
    return tuple(name for name in PROXY_VARIABLES if source.get(name))


def assert_no_proxy(trust_proxy=False, environment=None):
    """Refuse to plan or run while traffic could be intercepted, unless that was declared."""
    if trust_proxy:
        return
    found = configured_proxies(environment)
    if found:
        raise ProxyConfigured(
            "refusing to run: " + ", ".join(found) + " is set in this shell, which would put a "
            "proxy between the run and the API and make billed tokens a different quantity from "
            "what the interface produced. Unset them, or pass --trust-proxy to declare the proxy "
            "in the campaign's own metadata.")


def allowed_names(trust_proxy=False):
    return BASE_ENVIRONMENT + (PROXY_VARIABLES if trust_proxy else ())


def child_environment(trust_proxy=False, environment=None):
    """The inherited half of a run's environment, after the refusal has been made."""
    source = os.environ if environment is None else environment
    assert_no_proxy(trust_proxy, source)
    return {name: source[name] for name in allowed_names(trust_proxy) if name in source}


def environment_fingerprint(trust_proxy=False, environment=None):
    """Variable names and a hash of their values, so a campaign records what it inherited.

    Hashed rather than stored: `CLAUDE_CODE_OAUTH_TOKEN` is in the allowlist, and a published
    campaign file must be able to describe its own environment without leaking a credential.
    """
    source = os.environ if environment is None else environment
    return {"trust_proxy": bool(trust_proxy),
            "proxy_variables_set": list(configured_proxies(source)),
            "allowlist": {name: hashlib.sha256(source[name].encode()).hexdigest()[:16]
                          for name in allowed_names(trust_proxy) if name in source}}
