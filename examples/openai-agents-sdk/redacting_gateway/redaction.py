# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Reversible redaction of usernames and IP addresses.

Every real value is replaced by a typed placeholder such as [[IP_EXT_001]] or
[[USER_001]]. The same value always gets the same placeholder, and the
TokenMap that links the two never leaves this machine.

What counts as a username:
  * values of user fields in structured results (userid, user_name,
    email_addresses, user_display_name, windows_sid, assignee, managers and
    similar keys);
  * names in profile paths (C:\\Users\\<name>, /home/<name>, /Users/<name>);
  * DOMAIN\\user (the domain may be dotted or long), runas or net use
    /user:<name>, and psexec -u <name>;
  * the part of an email address before the @, also user@10.0.0.1 and
    user@host (but not role mailboxes such as network@ or id@);
  * domain account SIDs (S-1-5-21-...).
Once a name is known, it is replaced everywhere, including inside hostnames
such as JDOE-LT. Built-in accounts such as SYSTEM stay visible.

A name is replaced before secrets and IP addresses, so a value that embeds
both ("Alice (10.20.30.40)") is matched whole. A name is not replaced inside
an IP address or a tenant value when the name is only a part of it, so a
learned name such as "20" or "ed" leaves 10.20.30.40 and 2001:db8:ed::1 whole
and they are still recognized.

JSON object keys that are plain identifiers (id, ip, principal) are not
changed by name replacement: a short learned name would otherwise corrupt the
schema of every result. A key that is exactly a learned name of three or more
characters is still replaced, except for the schema words id, ip, network,
user, users and name. The trade-off is that a key which only contains a name
(jdoe_count) stays visible. Keys that are not plain identifiers (emails,
DOMAIN\\user, paths) are always redacted.

What counts as an IP address: IPv4 (also with leading zeros, defanged as
10[.]0[.]0[.]1 or 10[DOT]0[DOT]0[DOT]1, glued to a hostname label as
host1.10.0.0.1, and dash-encoded as ip-10-0-0-1, ec2-203-0-113-77.example.net
or 10-0-0-1.example.net), and IPv6 (compressed, full, IPv4-mapped, after a
label such as source:fe80::1).

Known gaps, which the leak check in find_leaks() cannot close either:
  * a name seen only in free text, in a form none of the rules recognize,
    before any user field has revealed it (so fetch the alert first);
  * a name glued to other letters (xjdoe), and a first name used on its own
    after a display name was seen;
  * IPv4 written as one integer or in hex, PTR names (typed by the reversed
    address), and base64-encoded payloads;
  * an IPv6 address glued to the end of a word is read as a label and a
    shorter address, so its first group stays visible, and a label made only
    of hex digits is read as the first group of the address.
"""

import ipaddress
import json
import os
import re
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

MAP_VERSION = 1

IP_INT = "IP_INT"
IP_EXT = "IP_EXT"
USER = "USER"
SVC = "SVC"
KINDS = (IP_INT, IP_EXT, USER, SVC)

# The exact placeholder format. Only this form is ever restored.
TOKEN_RE = re.compile(r"\[\[(IP_INT|IP_EXT|USER|SVC)_(\d{3,})\]\]")
# Anything that looks like an attempt at a placeholder, such as ip_ext_1,
# IP-12 or USER_7. Outgoing text that contains one is rejected. A match that is
# part of a longer identifier, host name or path (ru_user_123, svc-01.corp.local,
# /user_1/) is ordinary text and passes.
LOOSE_TOKEN_RE = re.compile(
    r"(?<![\w/\\.-])(?:IP_INT|IP_EXT|IP|USER|SVC)[_-]\d+(?![\w/\\@-]|\.\w)",
    re.IGNORECASE,
)

_OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d|0\d{1,2})"
_DOT = r"(?:\.|\[\.\]|\(\.\)|\[dot\])"
# A match that follows "<digit>." is accepted only after _ipv4_prefix_ok().
IPV4_RE = re.compile(
    rf"(?<!\d){_OCTET}(?:{_DOT}{_OCTET}){{3}}(?!\d|\.\d)", re.IGNORECASE
)
_DASHED = rf"{_OCTET}(?:-{_OCTET}){{3}}"
# 10-0-0-1 in a host name. Whether it counts depends on its surroundings, see
# _dashed_ok(): after a label and a hyphen (ip-10-0-0-1, ec2-203-0-113-77) or as
# the first label of a host name (10-0-0-1.example.net).
DASHED_IPV4_RE = re.compile(rf"(?<![^\W_]){_DASHED}(?!\d)")
# A candidate may start after a label's colon (source:fe80::1) but not inside a
# word, so a label that ends in a hex digit ("source", "ipv6") stays intact.
IPV6_CANDIDATE_RE = re.compile(
    r"(?:(?<![^\W_])(?<![.:])|(?<=\w:)(?!:))(?:[0-9A-Fa-f]{0,4}:){2,7}"
    r"(?:(?:\d{1,3}\.){3}\d{1,3}|[0-9A-Fa-f]{0,4})(?![^\W_]|:)"
)

# Everything that is not a global address. Values in these ranges are typed
# IP_INT, so the GTI guard never sends them to a third party.
_INTERNAL_NETWORKS = tuple(
    ipaddress.ip_network(net)
    for net in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "0.0.0.0/8",
        "198.18.0.0/15",
        "224.0.0.0/4",
        "240.0.0.0/4",
        "::1/128",
        "::/128",
        "fc00::/7",
        "fe80::/10",
        "ff00::/8",
        # IPv4-mapped addresses are unmapped and typed by their IPv4 address
        # first (see is_internal_ip); the range is listed for completeness.
        "::ffff:0:0/96",
        # SIIT, IPv4-translated (RFC 6145).
        "::ffff:0:0:0/96",
        "64:ff9b::/96",
        "2002::/16",
    )
)

# Keys (lowercase, letters and digits only) whose string values are usernames.
_USER_KEYS = frozenset(
    {
        "user",
        "userid",
        "username",
        "accountname",
        "samaccountname",
        "userprincipalname",
        "userdisplayname",
        "email",
        "emailaddress",
        "emailaddresses",
        "windowssid",
        "usersid",
        "targetusername",
        "subjectusername",
        "srcuser",
        "dstuser",
        "firstname",
        "lastname",
        "givenname",
        "familyname",
        "fullname",
        "users",
        "manager",
        "managers",
        "assignee",
        "assignees",
    }
)
# Keys such as lastModifyingUserId or targetUserName also hold usernames.
_USER_KEY_SUFFIXES = ("userid", "username")
# Keys that hold usernames only inside a user object, e.g. user.display_name.
_USER_OBJECT_KEYS = frozenset({"displayname", "sid", "name"})
# Keys whose value is a user object, or a list of them.
_USER_OBJECT_SUFFIXES = (
    "user",
    "users",
    "manager",
    "managers",
    "assignee",
    "assignees",
)

# Accounts, folders and role mailboxes that do not identify a person stay visible.
_BUILT_IN_ACCOUNTS = frozenset(
    {
        "system",
        "local service",
        "localservice",
        "network service",
        "networkservice",
        "root",
        "administrator",
        "guest",
        "public",
        "default",
        "default user",
        "all users",
        "anonymous logon",
        "shared",
        "abuse",
        "admin",
        "billing",
        "contact",
        "help",
        "hostmaster",
        "info",
        "noreply",
        "no-reply",
        "postmaster",
        "sales",
        "security",
        "support",
        "webmaster",
    }
)
_NOT_A_NAME = frozenset({"", "-", "n/a", "na", "none", "null", "unknown"})
# Local parts of email addresses that name a role or a placeholder, not a
# person. WHOIS and abuse contacts use them (network@isp.example), and learning
# one would replace an ordinary word everywhere, including JSON keys such as
# "id" and "ip". Unlike _BUILT_IN_ACCOUNTS this applies only to values that are
# email addresses, because in a plain user field "user" can be a real account.
_NON_PERSONAL_LOCAL_PARTS = frozenset(
    {
        "network",
        "networks",
        "networking",
        "ip",
        "ips",
        "id",
        "user",
        "users",
        "username",
        "name",
        "host",
        "hostname",
        "domain",
        "domains",
        "dns",
        "noc",
        "soc",
        "netops",
        "netadmin",
        "ipadmin",
        "sysadmin",
        "ops",
        "peering",
        "registry",
        "registrar",
        "tech",
        "technical",
        "email",
        "mail",
        "www",
        "git",
        "nobody",
        "test",
        "example",
        "me",
        "you",
        "someone",
        "firstname.lastname",
        "first.last",
    }
)

# Keys that stay visible even when an account has the same name.
_SCHEMA_WORDS = frozenset({"id", "ip", "network", "user", "users", "name"})

_PROFILE_RE = re.compile(
    # A profile name may contain spaces when a backslash follows it.
    r"(?:[A-Za-z]:)?\\{1,2}Users\\{1,2}"
    r"(?:([^\\/:*?\"<>|\r\n]{1,64}?)(?=\\)|([^\\/:*?\"<>|\s)\]},;']+))"
    r"|/(?:home|Users)/([^/\s\"':)\]},;]+)",
    re.IGNORECASE,
)
# The domain may be dotted (CORP.LOCAL) or long (CONTOSO_ENTERPRISE). The (?!::)
# keeps PowerShell provider paths (Microsoft.PowerShell.Core\Registry::HKLM) out.
_DOMAIN_USER_RE = re.compile(
    r"(?<![\\/\w.$-])([A-Za-z][\w.-]{0,62})\\{1,2}([\w.$-]{1,64})(?![\\/\w$-]|::)"
)
# DOMAIN\name pairs that are really built-in accounts, registry keys or paths.
_NOT_A_DOMAIN = frozenset(
    {
        "authority",
        "apppool",
        "hklm",
        "hkcu",
        "hkcr",
        "hku",
        "hkey_local_machine",
        "hkey_current_user",
        "hkey_classes_root",
        "hkey_users",
        "hkey_current_config",
        "temp",
        "tmp",
        "windows",
        "system32",
    }
)
_FILE_NAME_RE = re.compile(
    r"\.(?:exe|dll|sys|ps1|psm1|bat|cmd|vbs|js|txt|log|tmp|dat|ini)$", re.IGNORECASE
)
_SLASH_USER_RE = re.compile(r"/user:\"?(?:[\w.-]+\\{1,2})?([^\s\"\\/]+)", re.IGNORECASE)
# The gap between psexec and -u is bounded: an unbounded one is quadratic on a
# long line with many "psexec " and no -u.
_PSEXEC_USER_RE = re.compile(
    r"\bpsexec(?:64)?(?:\.exe)?\b[^\r\n]{0,256}?\s-u\s+\"?(?:[\w.-]+\\{1,2})?([^\s\"\\]+)",
    re.IGNORECASE,
)
# The lookbehind lets a match start only at the beginning of a local part, which
# keeps long runs of text without an @ linear instead of quadratic. The host
# part is a domain, an IPv4 address (ssh alice@10.20.30.40) or a single label
# (alice@corp). A single label is not a version, tag or digest (pkg@latest,
# image@sha256:...).
_EMAIL_RE = re.compile(
    r"(?<![\w.%+-])([\w.%+-]+)@(?:"
    r"[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}"
    rf"|{_OCTET}(?:\.{_OCTET}){{3}}(?!\d)"
    r"|(?!(?:sha\d+|latest|next|beta|alpha|canary|stable|nightly|dev|main|master|rc\d*)(?![\w-]))"
    r"[A-Za-z][\w-]*"
    r")"
)
_SID_RE = re.compile(r"\bS-1-5-21(?:-\d+){4}\b")
_SERVICE_RE = re.compile(r"^svc|[_.-]svc$|^sa[_.-]|service|\$$", re.IGNORECASE)


class PlaceholderError(ValueError):
    """Outgoing text holds a placeholder that cannot be restored."""


class UnknownPlaceholder(PlaceholderError):
    """A well-formed placeholder that is not in the map."""


class MalformedPlaceholder(PlaceholderError):
    """Text that looks like a placeholder but does not match the format."""


class MapVersionError(ValueError):
    """The map file was written in a format this code cannot read."""


def is_internal_ip(address: str) -> bool:
    """Return whether the address is not a global one (private, loopback, CGNAT,
    link-local, multicast, reserved, NAT64, 6to4 and similar)."""
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip in net for net in _INTERNAL_NETWORKS if ip.version == net.version)


def _canonical_ip(text: str) -> str | None:
    """Return the canonical form of an IP address, or None if it is not one."""
    text = re.sub(r"\[\.\]|\(\.\)|\[dot\]", ".", text, flags=re.IGNORECASE)
    if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", text):
        text = ".".join(str(int(part)) for part in text.split("."))
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return str(ip)


def _ipv6_parts(candidate: str) -> tuple[str, str | None]:
    """Split an IPv6 candidate into a prefix to keep and its canonical address.

    A candidate can start with the colon of a label such as "ip:2001:db8::6".
    """
    canonical = _canonical_ip(candidate)
    if (
        canonical is None
        and candidate.startswith(":")
        and not candidate.startswith("::")
    ):
        return ":", _canonical_ip(candidate[1:])
    return "", canonical


def _label_before(text: str, end: int) -> str:
    """Return the hostname label that ends just before text[end]."""
    start = end
    while (
        start > 0
        and end - start < 64
        and (text[start - 1].isalnum() or text[start - 1] in "_-")
    ):
        start -= 1
    return text[start:end]


def _ipv4_prefix_ok(text: str, match: re.Match[str]) -> bool:
    """Reject 1.10.20.30.40, accept host1.10.20.30.40.

    An address after "<digit>." is only part of a longer number (a version or
    an OID) unless the digit ends a hostname label that has a letter in it.
    """
    start = match.start()
    if start >= 2 and text[start - 1] == "." and text[start - 2].isdigit():
        return any(c.isalpha() for c in _label_before(text, start - 1))
    return True


def _dashed_ok(text: str, match: re.Match[str]) -> bool:
    """Accept ip-10-0-0-1, ec2-203-0-113-77 and 10-0-0-1.example.net."""
    start, end = match.span()
    before = text[start - 1] if start else ""
    if before == "-":
        # The label in front of the address, such as ip or ec2, needs a letter,
        # so a date like 2026-12-03-10-30 is not an address.
        label = _label_before(text, start - 1)
        return any(c.isalpha() for c in label.rsplit("-", 1)[-1])
    if before.isalnum() or before == "_":
        return False
    return re.match(r"\.[A-Za-z]", text[end : end + 2]) is not None


def _sub_checked(
    pattern: re.Pattern[str],
    accept: Callable[[str, re.Match[str]], bool],
    replace: Callable[[re.Match[str]], str],
    text: str,
) -> str:
    """Like pattern.sub, but only the matches that accept() allows are replaced."""
    return pattern.sub(lambda m: replace(m) if accept(text, m) else m.group(0), text)


def _ip_matches(text: str) -> list[tuple[int, int, str]]:
    """Every IP address in text as (start, end, canonical form)."""
    found = []
    for m in IPV6_CANDIDATE_RE.finditer(text):
        prefix, canonical = _ipv6_parts(m.group(0))
        if canonical:
            found.append((m.start() + len(prefix), m.end(), canonical))
    for m in IPV4_RE.finditer(text):
        canonical = _canonical_ip(m.group(0))
        if canonical and _ipv4_prefix_ok(text, m):
            found.append((m.start(), m.end(), canonical))
    for m in DASHED_IPV4_RE.finditer(text):
        canonical = _canonical_ip(m.group(0).replace("-", "."))
        if canonical and _dashed_ok(text, m):
            found.append((m.start(), m.end(), canonical))
    return found


def ips_in(text: str) -> list[str]:
    """Return the canonical form of every IP address in text."""
    return [canonical for _, _, canonical in _ip_matches(text)]


def _base_name(value: str) -> str:
    """Strip a DOMAIN\\ prefix and an @domain suffix from an account name."""
    value = value.strip().rstrip(".")
    value = re.split(r"\\+", value)[-1]
    if "@" in value:
        value = value.split("@", 1)[0]
    return value.strip()


def _is_name(value: str) -> bool:
    folded = value.lower()
    return (
        len(value) >= 2
        and folded not in _NOT_A_NAME
        and folded not in _BUILT_IN_ACCOUNTS
        and _canonical_ip(value) is None
        and not TOKEN_RE.fullmatch(value)
    )


def _outside_tokens(text: str, replace: Callable[[str], str]) -> str:
    """Apply replace() to every part of text that is not a placeholder."""
    parts = []
    last = 0
    for match in TOKEN_RE.finditer(text):
        parts.append(replace(text[last : match.start()]))
        parts.append(match.group(0))
        last = match.end()
    parts.append(replace(text[last:]))
    return "".join(parts)


def _name_pattern(names: list[str]) -> re.Pattern[str] | None:
    if not names:
        return None
    alternatives = "|".join(
        re.escape(name) for name in sorted(names, key=len, reverse=True)
    )
    # A name matches only where it is not part of a longer word; "_", "-",
    # "." and "\" count as separators, so jdoe matches in JDOE-LT.
    return re.compile(rf"(?<![^\W_])(?:{alternatives})(?![^\W_])", re.IGNORECASE)


class TokenMap:
    """The placeholder-to-value pairs of one run."""

    def __init__(self, run_id: str = "") -> None:
        self.run_id = run_id
        self._token_by_key: dict[str, str] = {}
        self._value_by_token: dict[str, str] = {}
        self._kind_by_token: dict[str, str] = {}
        self._user_tokens: dict[str, str] = {}
        self._counts = dict.fromkeys(KINDS, 0)

    def __len__(self) -> int:
        return len(self._value_by_token)

    def token_for(self, kind: str, key: str, value: str) -> str:
        """Return the placeholder for key, creating one if needed."""
        token = self._token_by_key.get(key)
        if token is None:
            self._counts[kind] += 1
            token = f"[[{kind}_{self._counts[kind]:03d}]]"
            self._add(token, kind, key, value)
        return token

    def _add(self, token: str, kind: str, key: str, value: str) -> None:
        if key in self._token_by_key or token in self._value_by_token:
            raise ValueError(f"Duplicate map entry: {token}")
        self._token_by_key[key] = token
        self._value_by_token[token] = value
        self._kind_by_token[token] = kind
        if key.startswith("user:"):
            self._user_tokens[key.removeprefix("user:")] = token

    def value_for(self, token: str) -> str | None:
        return self._value_by_token.get(token)

    def user_tokens(self) -> dict[str, str]:
        """Return the known usernames (lowercase) and their placeholders. Do not modify."""
        return self._user_tokens

    def values(self) -> list[str]:
        return list(self._value_by_token.values())

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": MAP_VERSION,
            "run_id": self.run_id,
            "entries": [
                {
                    "token": token,
                    "kind": self._kind_by_token[token],
                    "key": key,
                    "value": self._value_by_token[token],
                }
                for key, token in self._token_by_key.items()
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TokenMap":
        version = data.get("version")
        if version != MAP_VERSION:
            raise MapVersionError(f"Unsupported map version: {version!r}")
        token_map = cls(run_id=data.get("run_id", ""))
        entries = data.get("entries")
        if not isinstance(entries, list):
            raise ValueError("The map has no entries list")  # noqa: TRY004 - a malformed file
        for entry in entries:
            match = TOKEN_RE.fullmatch(entry["token"])
            if match is None or match.group(1) != entry["kind"]:
                raise ValueError(f"Bad map entry: {entry['token']!r}")
            token_map._add(entry["token"], entry["kind"], entry["key"], entry["value"])
            token_map._counts[entry["kind"]] = max(
                token_map._counts[entry["kind"]], int(match.group(2))
            )
        return token_map

    def save(self, path: Path) -> None:
        """Write the map atomically, readable by the owner only."""
        path = Path(path)
        fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                # ASCII only: a value with a lone surrogate (valid in JSON) cannot be
                # written as UTF-8.
                json.dump(self.to_dict(), handle, ensure_ascii=True, indent=1)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, path)
        except BaseException:
            Path(temp_name).unlink(missing_ok=True)
            raise

    @classmethod
    def load(cls, path: Path) -> "TokenMap":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


class _DefinitionMap(TokenMap):
    """A throwaway map for Redactor.redact_definition: it keeps nothing."""

    def token_for(self, kind: str, key: str, value: str) -> str:
        return f"[{kind}]"


class Redactor:
    """Replaces real values with placeholders and restores them."""

    def __init__(
        self, token_map: TokenMap, secrets: dict[str, str] | None = None
    ) -> None:
        """secrets maps fixed values, such as tenant IDs, to labels that replace them.

        Unlike placeholders, labels are never restored.
        """
        self.map = token_map
        # Very short values would match ordinary text, so they are ignored.
        self._secrets = {
            real.lower(): label
            for real, label in (secrets or {}).items()
            if len(real) >= 4
        }
        self._secret_pattern = (
            re.compile(
                "|".join(
                    re.escape(real)
                    for real in sorted(self._secrets, key=len, reverse=True)
                ),
                re.IGNORECASE,
            )
            if self._secrets
            else None
        )
        self._pattern: re.Pattern[str] | None = None
        self._pattern_size = -1

    # Redaction (upstream results on their way to the model).

    def redact(self, value: Any) -> Any:
        """Return a copy of a string or JSON-like value with real values replaced.

        All usernames in the whole value are learned first, so a name that
        appears in free text before its user field is still replaced.
        """
        names: set[str] = set()
        _collect_names(value, names, in_user_object=False)
        for name in sorted(names, key=lambda name: (name.lower(), name)):
            self._add_user(name)
        return self._redact_value(value)

    def _add_user(self, name: str) -> str:
        kind = SVC if _SERVICE_RE.search(name) else USER
        return self.map.token_for(kind, f"user:{name.lower()}", name)

    def redact_definition(self, value: Any) -> Any:
        """Return a copy of a static tool definition with sensitive values hidden.

        For tool descriptions and schemas, which are read before any call. It
        replaces secrets and IP addresses, and nothing that depends on learned
        names. It never touches the live map and learns no names, so examples
        such as "user@example.com" cannot turn the word "user" into a username.
        An IP address gets a label of its type, [IP_INT] or [IP_EXT], which is
        not a placeholder: it is never restored and cannot be mistaken for a
        live [[IP_INT_001]].
        """
        return Redactor(_DefinitionMap(), secrets=self._secrets)._redact_value(value)

    def _redact_value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self._redact_text(value)
        if isinstance(value, dict):
            # Keys that are plain identifiers are schema, not data; see the
            # module docstring for the trade-off.
            return {
                self._redact_text(str(k), names=not self._is_schema_key(k)): (
                    self._redact_value(v)
                )
                for k, v in value.items()
            }
        if isinstance(value, list):
            return [self._redact_value(item) for item in value]
        return value

    def _redact_text(self, text: str, names: bool = True) -> str:
        # Text from upstream that already looks like a placeholder is broken
        # up, so it can never be restored into a real value.
        text = TOKEN_RE.sub(lambda m: "[ [" + m.group(0)[2:], text)
        # Names go first: a name can contain an IP address or a tenant value
        # ("Alice (10.20.30.40)", "sa-<project>-alice"), and replacing those
        # first would stop the whole name from matching.
        if names:
            text = _outside_tokens(text, self._replace_names)
        text = _outside_tokens(text, self._replace_secrets)
        return _outside_tokens(text, self._replace_ips)

    def _replace_secrets(self, text: str) -> str:
        if self._secret_pattern is None:
            return text
        return self._secret_pattern.sub(
            lambda m: self._secrets[m.group(0).lower()], text
        )

    def _ip_token(self, match: re.Match[str]) -> str:
        canonical = _canonical_ip(match.group(0))
        if canonical is None:
            return match.group(0)
        kind = IP_INT if is_internal_ip(canonical) else IP_EXT
        return self.map.token_for(kind, f"ip:{canonical}", canonical)

    def _ipv6_token(self, match: re.Match[str]) -> str:
        prefix, canonical = _ipv6_parts(match.group(0))
        if canonical is None:
            return match.group(0)
        kind = IP_INT if is_internal_ip(canonical) else IP_EXT
        return prefix + self.map.token_for(kind, f"ip:{canonical}", canonical)

    def _replace_ips(self, text: str) -> str:
        text = IPV6_CANDIDATE_RE.sub(self._ipv6_token, text)
        text = _outside_tokens(
            text,
            lambda part: _sub_checked(IPV4_RE, _ipv4_prefix_ok, self._ip_token, part),
        )

        def dashed(match: re.Match[str]) -> str:
            canonical = _canonical_ip(match.group(0).replace("-", "."))
            if canonical is None:
                return match.group(0)
            kind = IP_INT if is_internal_ip(canonical) else IP_EXT
            return self.map.token_for(kind, f"ip:{canonical}", canonical)

        return _outside_tokens(
            text, lambda part: _sub_checked(DASHED_IPV4_RE, _dashed_ok, dashed, part)
        )

    def _is_schema_key(self, key: Any) -> bool:
        """Whether name replacement and the leak check skip this dict key.

        A plain identifier is skipped, unless it is exactly a learned name of
        three or more characters (and not one of the schema words).
        """
        if not _is_schema_key(key):
            return False
        pattern = self._names()
        return not (
            len(key) >= 3
            and key.lower() not in _SCHEMA_WORDS
            and pattern is not None
            and pattern.fullmatch(key)
        )

    def _names(self) -> re.Pattern[str] | None:
        users = self.map.user_tokens()
        if self._pattern_size != len(users):
            self._pattern = _name_pattern(list(users))
            self._pattern_size = len(users)
        return self._pattern

    def _replace_names(self, text: str) -> str:
        pattern = self._names()
        if pattern is None:
            return text
        tokens = self.map.user_tokens()
        protected: list[tuple[int, int]] | None = None

        def token(match: re.Match[str]) -> str:
            nonlocal protected
            # A name that is only a piece of an IP address or a tenant value
            # ("20" in 10.20.30.40) is left alone, so the value is still
            # recognized whole. A name that contains the whole value stays.
            if protected is None:
                protected = [(start, end) for start, end, _ in _ip_matches(text)]
                if self._secret_pattern is not None:
                    protected += [m.span() for m in self._secret_pattern.finditer(text)]
            start, end = match.span()
            if any(
                low < end and start < high and not (start <= low and high <= end)
                for low, high in protected
            ):
                return match.group(0)
            found = tokens.get(match.group(0).lower())
            if found is None:
                # re's case folding differs from str.lower() for a few letters (ſ, ı).
                found = next(
                    t
                    for name, t in tokens.items()
                    if re.fullmatch(re.escape(name), match.group(0), re.IGNORECASE)
                )
            return found

        return pattern.sub(token, text)

    # Restoring (model arguments on their way to an upstream tool).

    def restore(self, value: Any, escape: Callable[[str], str] | None = None) -> Any:
        """Return a copy of value with every placeholder replaced by its real value.

        Raises UnknownPlaceholder or MalformedPlaceholder rather than send a
        placeholder upstream, where it would silently match nothing.
        """
        if isinstance(value, str):
            return self._restore_text(value, escape)
        if isinstance(value, dict):
            return {
                self.restore(k, escape): self.restore(v, escape)
                for k, v in value.items()
            }
        if isinstance(value, list):
            return [self.restore(item, escape) for item in value]
        return value

    def _restore_text(self, text: str, escape: Callable[[str], str] | None) -> str:
        loose = LOOSE_TOKEN_RE.search(TOKEN_RE.sub(" ", text))
        if loose:
            raise MalformedPlaceholder(
                f"{loose.group(0)!r} is not a valid placeholder; copy placeholders exactly, "
                "for example [[IP_EXT_001]]"
            )

        def real(match: re.Match[str]) -> str:
            value = self.map.value_for(match.group(0))
            if value is None:
                raise UnknownPlaceholder(f"{match.group(0)} is not a known placeholder")
            return escape(value) if escape else value

        return TOKEN_RE.sub(real, text)

    # The final check before anything is sent to the model.

    def find_leaks(self, value: Any) -> list[str]:
        """Describe real values still present in value, without naming them."""
        leaks: list[str] = []
        pattern = self._names()
        # Long names are also looked for inside other words, as the brief's
        # egress guard asks; short ones would match too much ordinary text.
        long_names = [name for name in self.map.user_tokens() if len(name) >= 6]
        for text, is_schema_key in _strings(value, self._is_schema_key):
            outside = TOKEN_RE.sub(" ", text)
            lowered = outside.lower()
            if ips_in(outside):
                leaks.append("IP address")
            # Schema keys are exempt from name replacement, so from this too.
            if not is_schema_key and (
                (pattern is not None and pattern.search(outside))
                or any(name in lowered for name in long_names)
            ):
                leaks.append("known username")
            if any(real in lowered for real in self._secrets):
                leaks.append("tenant value")
        return leaks


def _is_schema_key(key: Any) -> bool:
    """Whether a dict key is a plain identifier such as id, ip or lastModified."""
    return (
        isinstance(key, str)
        and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) is not None
    )


def _strings(value: Any, is_schema_key: Callable[[Any], bool]):
    """Yield every string in value with whether it is a schema key."""
    if isinstance(value, str):
        yield value, False
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key), is_schema_key(key)
            yield from _strings(item, is_schema_key)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item, is_schema_key)


def _normal_key(key: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


def _collect_names(value: Any, names: set[str], in_user_object: bool) -> None:
    if isinstance(value, str):
        _collect_from_text(value, names)
    elif isinstance(value, list):
        for item in value:
            _collect_names(item, names, in_user_object)
    elif isinstance(value, dict):
        for key, item in value.items():
            normal = _normal_key(key)
            is_user_field = (
                normal in _USER_KEYS
                or normal.endswith(_USER_KEY_SUFFIXES)
                or (in_user_object and normal in _USER_OBJECT_KEYS)
            )
            if is_user_field:
                for text in _flat_strings(item):
                    base = _base_name(text)
                    # A role mailbox in an email field is not a person.
                    if _is_name(base) and not (
                        "@" in text and base.lower() in _NON_PERSONAL_LOCAL_PARTS
                    ):
                        names.add(base)
            # UDM nests user fields under principal.user, target.user and so on.
            _collect_names(
                item, names, in_user_object=normal.endswith(_USER_OBJECT_SUFFIXES)
            )


def _flat_strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _flat_strings(item)


def _collect_from_text(text: str, names: set[str]) -> None:
    for match in _PROFILE_RE.finditer(text):
        candidate = (match.group(1) or match.group(2) or match.group(3) or "").strip()
        # A profile name with spaces may run into other words; learn its first word too.
        for name in {candidate, candidate.split()[0] if candidate else ""}:
            if _is_name(name):
                names.add(name)
    for match in _DOMAIN_USER_RE.finditer(text):
        domain, candidate = match.group(1), match.group(2).rstrip(".")
        if (
            domain.lower() not in _NOT_A_DOMAIN
            and not _FILE_NAME_RE.search(candidate)
            and _is_name(candidate)
        ):
            names.add(candidate)
    for pattern in (_SLASH_USER_RE, _PSEXEC_USER_RE, _EMAIL_RE):
        for match in pattern.finditer(text):
            candidate = match.group(1).rstrip(".")
            if _is_name(candidate) and not (
                pattern is _EMAIL_RE and candidate.lower() in _NON_PERSONAL_LOCAL_PARTS
            ):
                names.add(candidate)
    for match in _SID_RE.finditer(text):
        names.add(match.group(0))
