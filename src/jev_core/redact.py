"""Remove likely secrets from a prompt before it leaves the machine.

Pattern-based, so it is a seatbelt, not a guarantee: it catches the common
key formats and `name = value` assignments of obvious secret names. Anything it
misses is still sent to the judge. The kinds found are logged, never the values.
"""

from __future__ import annotations

import re
import unicodedata

_SECRET_NAMES = (
    r"api[_-]?key|secret|token|passw(?:or)?d|passphrase|pwd|private[_-]?key|access[_-]?key|account[_-]?key"
)

# (kind, pattern). Order matters: specific formats before the generic ones.
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)),
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}")),
    ("openai_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")),
    ("npm_token", re.compile(r"\bnpm_[A-Za-z0-9]{30,}")),
    ("aws_key_id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("slack_token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("google_key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}")),
    ("stripe_key", re.compile(r"\b(?:[sr]k|whsec)_(?:live_|test_)?[A-Za-z0-9]{16,}")),
    ("gitlab_token", re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}")),
    ("huggingface_token", re.compile(r"\bhf_[A-Za-z0-9]{30,}")),
    ("basic_auth_arg", re.compile(r"(?i)(?<=\s)(?:-u|--user)[ =]+['\"]?[^\s:'\"]+:(?!//)[^\s'\"]{3,}")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("cookie", re.compile(r"(?i)\b((?:set-)?cookie\s*:\s*)[^\r\n]+")),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{20,}")),
    ("url_password", re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^\s:/@]*:[^\s@/]+@")),  # the user may be empty (redis)
    # From here on group 1 is kept (the header, flag or name) and only what follows it is replaced.
    (
        "authorization",
        re.compile(
            r"(?i)\b((?:proxy-)?authorization\\?[\"']?\s*[:=]\s*\\?[\"']?(?:basic|token|apikey|bearer)\s+)"
            r"(?!\[REDACTED)[A-Za-z0-9._~+/=-]{8,}"
        ),
    ),
    (
        "cli_password",
        re.compile(
            r"(?i)((?<!\S)--(?:password|passwd|passphrase|pass|pwd|token|secret|api-key|client-secret)(?:[ \t]+|=))"
            r"(?![\"']?\[REDACTED)(?:\"[^\"\n]*\"|'[^'\n]*'|(?!-)[^\s\"']{3,})"
        ),
    ),
    (
        "sshpass",
        re.compile(
            r"(?i)(\bsshpass(?:\s+-[veh])*\s+-p[ \t]*)(?![\"']?\[REDACTED)(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s\"']+)"
        ),
    ),
    (
        "docker_login",
        re.compile(
            r"(?i)(\b(?:docker|podman)[ \t]+login\b[^\n|;&]*?[ \t](?:-p[ \t]*|--password(?:[ \t]+|=)))"
            r"(?![\"']?\[REDACTED)(?:\"[^\"\n]*\"|'[^'\n]*'|(?!-)[^\s\"']+)"
        ),
    ),
    # A quoted value may hold spaces (passphrases) and may sit behind JSON-escaped quotes.
    (
        "assignment",
        re.compile(
            rf"(?i)\b([A-Z0-9_]*(?:{_SECRET_NAMES})[A-Z0-9_]*(?:\\?[\"'])?\s*[:=]\s*(\\?[\"']))"
            r"(?!\[REDACTED)(?:(?!\2)(?:\\.|[^\\\n])){6,500}(?=\2)"
        ),
    ),
    # An unquoted passphrase runs to the end of the line.
    (
        "assignment",
        re.compile(r"(?i)\b([A-Z0-9_]*passphrase[A-Z0-9_]*[ \t]*[:=][ \t]*)(?![\"'\\]|\[REDACTED)[^\n\"']{6,200}"),
    ),
    # KEY=value / password: value for obvious secret names (env files, YAML). A comma or semicolon is part of the
    # value unless what follows looks like the next item.
    (
        "assignment",
        re.compile(
            rf"(?i)\b([A-Z0-9_]*(?:{_SECRET_NAMES})[A-Z0-9_]*(?:\\?[\"'])?\s*[:=]\s*(?:\\?[\"'])?)(?!\[REDACTED)"
            r"(?:[^\s\"',;]|[,;](?![\s\"')\]}]|[\w .-]{0,40}=|$)){6,}"
        ),
    ),
]

_KEEP_PREFIX = {"cookie", "authorization", "cli_password", "sshpass", "docker_login", "assignment"}


# Cheap gate: a pattern can only match if one of these lowercase markers occurs in the text, so the
# slow regexes are skipped for the (vast majority of) text that has none. Every marker must be a
# necessary substring of its pattern; tests/test_context_hardening.py checks gated == ungated.
_MARKERS: dict[str, tuple[str, ...]] = {
    "private_key": ("private key",),
    "anthropic_key": ("sk-ant-",),
    "openai_key": ("sk-",),
    "github_token": ("ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_"),
    "npm_token": ("npm_",),
    "basic_auth_arg": ("-u", "--user"),
    "aws_key_id": ("akia", "asia"),
    "slack_token": ("xox",),
    "google_key": ("aiza",),
    "stripe_key": ("sk_", "rk_", "whsec_"),
    "jwt": ("eyj",),
    "cookie": ("cookie",),
    "bearer_token": ("bearer",),
    "url_password": ("://",),
    "gitlab_token": ("glpat-",),
    "huggingface_token": ("hf_",),
    "authorization": ("authorization",),
    "cli_password": ("--",),
    "sshpass": ("sshpass",),
    "docker_login": ("login",),
    "assignment": ("api", "secret", "token", "pass", "pwd", "private", "access", "account"),
}


def redact(text: str, gated: bool = True) -> tuple[str, list[str]]:
    """Returns the text with secrets replaced by `[REDACTED:<kind>]`, and the kinds found."""
    found: list[str] = []
    for kind, pattern in _PATTERNS:
        if gated:
            low = text.lower()
            if not any(m in low for m in _MARKERS[kind]):
                continue
        if kind in _KEEP_PREFIX:

            def keep(m: re.Match[str], kind: str = kind) -> str:
                found.append(kind)
                return f"{m.group(1)}[REDACTED:{'secret' if kind == 'assignment' else kind}]"

            text = pattern.sub(keep, text)
            continue

        def replace(m: re.Match[str], kind: str = kind) -> str:
            found.append(kind)
            return f"[REDACTED:{kind}]"

        text = pattern.sub(replace, text)
    return text, found


# Personal data. Used by the long-term log (which keeps text for years) but NOT by the router: names and
# paths are useful context for the judge, and telephone numbers are too ambiguous to match reliably.
_PERSONAL: list[tuple[str, re.Pattern[str]]] = [
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")),
    (
        "home_path",
        re.compile(
            r"(?i)(?:/home/[^\\/\s\"']+|(?:\b[a-z]:[\\/]+users[\\/]+|/users/)[^\\/\s\"']+"
            # Windows and macOS user folders may hold spaces: take further words only when the folder visibly goes
            # on to a separator or quote, or when they are capitalised and end the line.
            r"(?:(?: [^\\/\s\"',;:()<>|]+){1,3}(?=[\\/\"'])|(?: (?-i:[A-Z])[^\\/\s\"',;:()<>|.]*){1,2}(?=$|[\r\n]))?)"
        ),
    ),
]


def redact_personal(text: str) -> tuple[str, list[str]]:
    """`redact` plus e-mail addresses and home-directory user names. Phone numbers are NOT detected."""
    text, found = redact(text)
    text = unicodedata.normalize("NFKC", text)  # fullwidth look-alikes of "@" and letters
    for kind, pattern in _PERSONAL:

        def replace(m: re.Match[str], kind: str = kind) -> str:
            found.append(kind)
            return f"[REDACTED:{kind}]"

        text = pattern.sub(replace, text)
    return text, found
