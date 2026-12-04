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
"""Tests for the redaction core. All data is synthetic."""

import json
import random
import re
import stat
import time

import pytest

from redacting_gateway.redaction import (
    TOKEN_RE,
    MalformedPlaceholder,
    MapVersionError,
    Redactor,
    TokenMap,
    UnknownPlaceholder,
    ips_in,
    is_internal_ip,
)

SID = "S-1-5-21-1111111111-2222222222-3333333333-1104"


def redactor() -> Redactor:
    return Redactor(TokenMap(run_id="test"))


def tokens_in(text: str) -> list[str]:
    return [m.group(0) for m in TOKEN_RE.finditer(text)]


@pytest.mark.parametrize(
    "forms",
    [
        [
            "198.51.100.7",
            "198[.]51[.]100[.]7",
            "198.51.100.7:443",
            "::ffff:198.51.100.7",
        ],
        [
            "2001:db8::1",
            "2001:0db8:0000:0000:0000:0000:0000:0001",
            "[2001:db8::1]:8443",
        ],
        ["10.1.2.3", "ip-10-1-2-3.example.internal", "10(.)1(.)2(.)3"],
    ],
)
def test_every_form_of_an_ip_gets_one_placeholder(forms) -> None:
    r = redactor()
    found = {token for form in forms for token in tokens_in(r.redact(form))}
    assert len(found) == 1
    assert r.find_leaks([r.redact(form) for form in forms]) == []


@pytest.mark.parametrize(
    ("address", "kind"),
    [
        ("10.1.2.3", "IP_INT"),
        ("172.16.5.4", "IP_INT"),
        ("192.168.1.5", "IP_INT"),
        ("100.64.0.9", "IP_INT"),
        ("127.0.0.1", "IP_INT"),
        ("fe80::1", "IP_INT"),
        ("fd00::7", "IP_INT"),
        ("203.0.113.9", "IP_EXT"),
        ("192.0.2.44", "IP_EXT"),
        ("2001:db8::9", "IP_EXT"),
    ],
)
def test_ips_are_typed_internal_or_external(address, kind) -> None:
    assert tokens_in(redactor().redact(f"conn to {address}")) == [f"[[{kind}_001]]"]


@pytest.mark.parametrize(
    "text",
    [
        "at 10:15:30",
        "mac 00:1a:2b:3c:4d:5e",
        "999.1.1.1",
        "version 1.2.3",
        "port 443",
        "std::vector",
    ],
)
def test_strings_that_are_not_ips_are_unchanged(text) -> None:
    assert redactor().redact(text) == text


def test_all_forms_of_a_user_collapse_to_one_placeholder() -> None:
    r = redactor()
    result = r.redact(
        {
            "note": "zqcanary logged in from ZQCANARY-LT then ZQCANARY_laptop",
            "principal": {
                "user": {
                    "userid": "CORP\\zqcanary",
                    "email_addresses": ["zqcanary@corp.example.com"],
                }
            },
        }
    )
    text = json.dumps(result)
    assert set(tokens_in(text)) == {"[[USER_001]]"}
    assert "[[USER_001]]-LT" in text
    assert "[[USER_001]]_laptop" in text
    assert "corp.example.com" in text
    assert "CORP" in text


def test_names_in_free_text_before_their_field_are_still_replaced() -> None:
    result = redactor().redact(
        {"a_first": "seen zqcanary", "z_last": {"user": {"userid": "zqcanary"}}}
    )
    assert result["a_first"] == "seen [[USER_001]]"


def test_display_names_and_sids_are_redacted() -> None:
    r = redactor()
    result = r.redact(
        {
            "target": {
                "user": {"user_display_name": "Quinn Zcanary", "windows_sid": SID}
            },
            "log": f"sid {SID}",
        }
    )
    text = json.dumps(result)
    assert "Quinn" not in text and SID not in text
    assert r.find_leaks(result) == []


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("C:\\Users\\zpcanary\\AppData\\x.ps1", "zpcanary"),
        ("/home/zpcanary/.ssh/id_rsa", "zpcanary"),
        ("/Users/zpcanary/Downloads", "zpcanary"),
        ("runas /user:CORP\\zrcanary cmd.exe", "zrcanary"),
        ('net use \\\\fs01\\share /user:"zrcanary" x', "zrcanary"),
        ("psexec \\\\host01 -u CORP\\zscanary cmd", "zscanary"),
        ("logon by CORP\\zdcanary failed", "zdcanary"),
        ("mail from zecanary@corp.example.com", "zecanary"),
    ],
)
def test_usernames_found_by_pattern(text, name) -> None:
    result = redactor().redact(text)
    assert name not in result
    assert "[[USER_001]]" in result


@pytest.mark.parametrize(
    "text",
    [
        "C:\\Windows\\System32\\cmd.exe",
        "HKLM\\SOFTWARE\\Microsoft\\Windows",
        "ran as NT AUTHORITY\\SYSTEM",
        "/root/.bashrc",
        "C:\\Users\\Public\\x.txt",
        "report to abuse@registrar.example.com",
    ],
)
def test_paths_and_built_in_accounts_stay_visible(text) -> None:
    assert redactor().redact(text) == text


def test_built_in_user_fields_stay_visible() -> None:
    result = redactor().redact(
        {
            "principal": {"user": {"userid": "Administrator"}},
            "t": {"user": {"userid": "root"}},
        }
    )
    assert result == {
        "principal": {"user": {"userid": "Administrator"}},
        "t": {"user": {"userid": "root"}},
    }


@pytest.mark.parametrize("name", ["svc_backup", "backup-svc", "SQLService", "WS01$"])
def test_service_accounts_get_svc_placeholders(name) -> None:
    assert redactor().redact({"user": {"userid": name}}) == {
        "user": {"userid": "[[SVC_001]]"}
    }


def test_a_username_never_corrupts_placeholders() -> None:
    r = redactor()
    result = r.redact(
        {"user": {"userid": "user"}, "note": "user from 203.0.113.5 and 10.0.0.8"}
    )
    assert result["note"] == "[[USER_001]] from [[IP_EXT_001]] and [[IP_INT_001]]"


def test_placeholder_lookalikes_from_upstream_cannot_be_restored() -> None:
    r = redactor()
    result = r.redact("attacker wrote [[USER_001]] here")
    assert tokens_in(result) == []
    assert len(r.map) == 0


def test_round_trip_restores_every_value() -> None:
    rng = random.Random(316)
    ips = [
        "10.0.0.1",
        "10.0.0.12",
        "192.168.7.7",
        "203.0.113.1",
        "203.0.113.12",
        "2001:db8::5",
    ]
    names = ["zqcanary", "zrcanary", "Quinn Zcanary", "svc_zbackup"]
    words = ["login", "from", "to", "via", "failed", "port", "443", "-", ":", "/"]
    r = redactor()
    r.redact({"users": [{"user": {"userid": name}} for name in names]})
    for _ in range(300):
        text = " ".join(
            rng.choice(ips + names + words) for _ in range(rng.randint(1, 12))
        )
        redacted = r.redact(text)
        assert r.find_leaks(redacted) == []
        assert r.restore(redacted) == text


def test_redaction_is_deterministic() -> None:
    data = {
        "a": "203.0.113.3 then 10.0.0.4",
        "user": {"userid": "zqcanary", "user_display_name": "Quinn Zcanary"},
    }
    assert redactor().redact(data) == redactor().redact(data)


def test_numbered_placeholders_never_collide() -> None:
    r = redactor()
    redacted = r.redact(" ".join(f"203.0.113.{n}" for n in range(1, 13)))
    assert "[[IP_EXT_001]]" in redacted and "[[IP_EXT_012]]" in redacted
    assert r.restore("[[IP_EXT_001]]") == "203.0.113.1"
    assert r.restore("[[IP_EXT_012]]") == "203.0.113.12"


def test_restore_escapes_values_when_asked() -> None:
    r = redactor()
    token = r.redact("logon by CORP\\zdcanary").split("\\")[-1]
    assert (
        r.restore(f'user = "CORP\\\\{token}"', escape=lambda v: v.upper())
        == 'user = "CORP\\\\ZDCANARY"'
    )


@pytest.mark.parametrize("text", ["[[IP_EXT_999]]", "[[USER_002]]"])
def test_unknown_placeholders_are_rejected(text) -> None:
    r = redactor()
    r.redact("203.0.113.1 and {'user': 'x'}")
    with pytest.raises(UnknownPlaceholder):
        r.restore(text)


@pytest.mark.parametrize(
    "text",
    ["ip_ext_001", "IP_12", "[[IP_EXT_1]]", "[[user_001]]", "USER-3", "svc_7 host"],
)
def test_malformed_placeholders_are_rejected(text) -> None:
    r = redactor()
    r.redact("203.0.113.1")
    with pytest.raises(MalformedPlaceholder):
        r.restore(text)


def test_find_leaks_reports_real_values_without_naming_them() -> None:
    r = redactor()
    r.redact({"user": {"userid": "zqcanary"}})
    leaks = r.find_leaks({"x": "zqcanary at 203.0.113.9"})
    assert sorted(leaks) == ["IP address", "known username"]
    assert all("zqcanary" not in leak for leak in leaks)


def test_map_round_trips_through_a_private_file(tmp_path) -> None:
    r = redactor()
    r.redact({"user": {"userid": "zqcanary"}, "ip": "203.0.113.9"})
    path = tmp_path / "map.json"
    r.map.save(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    loaded = Redactor(TokenMap.load(path))
    assert loaded.restore("[[USER_001]] [[IP_EXT_001]]") == "zqcanary 203.0.113.9"
    # Numbering continues after a reload instead of reusing a placeholder.
    assert loaded.redact("203.0.113.10") == "[[IP_EXT_002]]"
    assert not list(tmp_path.glob(".map.json.*"))


def test_map_rejects_an_unknown_version(tmp_path) -> None:
    path = tmp_path / "map.json"
    path.write_text(json.dumps({"version": 99, "entries": []}))
    with pytest.raises(MapVersionError):
        TokenMap.load(path)


def test_canaries_never_survive_redaction() -> None:
    canaries = [
        "zqcanary",
        "Quinn Zcanary",
        SID,
        "zpcanary",
        "zrcanary",
        "10.20.30.40",
        "203.0.113.77",
        "2001:db8::77",
    ]
    alert = {
        "principal": {
            "user": {
                "userid": "CORP\\zqcanary",
                "user_display_name": "Quinn Zcanary",
                "windows_sid": SID,
            }
        },
        "target": {"ip": ["203.0.113.77", "2001:db8::77"]},
        "events": [
            {
                "command_line": "runas /user:CORP\\zrcanary powershell -File C:\\Users\\zpcanary\\a.ps1"
            },
            {
                "summary": "zqcanary connected from 10.20.30.40 to 203[.]0[.]113[.]77:443"
            },
        ],
    }
    r = redactor()
    text = json.dumps(r.redact(alert), ensure_ascii=False).lower()
    assert [c for c in canaries if c.lower() in text] == []
    assert r.find_leaks(text) == []


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("from 010.001.002.003 now", "10.1.2.3"),
        ("host a.10.0.0.7 seen", "10.0.0.7"),
        ("addr x_2001:db8::3 seen", "2001:db8::3"),
        ("ip:2001:db8::6 seen", "2001:db8::6"),
        ("203-0-113-5.static.example.net", "203.0.113.5"),
    ],
)
def test_more_ip_forms_are_redacted(text, value) -> None:
    r = redactor()
    redacted = r.redact(text)
    assert value not in redacted and r.find_leaks(redacted) == []
    assert value in r.restore(redacted)


def test_unicode_email_local_parts_are_learned_whole() -> None:
    r = redactor()
    assert r.redact("mail from jörg@corp.example.com and later jörg") == (
        "mail from [[USER_001]]@corp.example.com and later [[USER_001]]"
    )


def test_nested_lists_in_user_fields_are_learned() -> None:
    result = redactor().redact(
        {"user": {"userid": ["zqcanary", ["zrcanary"]]}, "note": "zrcanary"}
    )
    assert result["note"] == "[[USER_002]]"


@pytest.mark.parametrize(
    "text",
    [
        "ran as NT AUTHORITY\\NETWORK SERVICE on the network",
        "IIS APPPOOL\\DefaultAppPool",
        "C:\\Temp\\payload.exe",
    ],
)
def test_built_in_two_word_accounts_and_paths_are_not_learned(text) -> None:
    r = redactor()
    assert r.redact(text) == text
    assert len(r.map) == 0


def test_profile_names_with_spaces_are_learned() -> None:
    redacted = redactor().redact(
        "C:\\Users\\Quinn Zqspace\\Desktop\\a.ps1 then Quinn Zqspace logged off"
    )
    assert "Zqspace" not in redacted


def test_unusual_case_folding_does_not_crash() -> None:
    r = redactor()
    r.redact({"user": {"userid": "zsam"}})
    assert r.redact("by zſam") == "by [[USER_001]]"


def test_stored_casing_does_not_depend_on_set_order() -> None:
    r = redactor()
    r.redact({"a": {"user": {"userid": "jdoez"}}, "b": {"user": {"userid": "JDoez"}}})
    assert r.restore("[[USER_001]]") == "JDoez"


def test_placeholders_in_dict_keys_are_restored_and_checked() -> None:
    r = redactor()
    r.redact("203.0.113.1")
    assert r.restore({"[[IP_EXT_001]]": 1}) == {"203.0.113.1": 1}
    with pytest.raises(MalformedPlaceholder):
        r.restore({"ip_ext_1": 1})


def test_tenant_values_are_replaced_by_labels() -> None:
    r = Redactor(
        TokenMap(), secrets={"zq-project-316": "[project]", "ab": "[too-short]"}
    )
    redacted = r.redact("projects/ZQ-PROJECT-316/instances/x and ab")
    assert redacted == "projects/[project]/instances/x and ab"
    assert r.find_leaks("projects/zq-project-316") == ["tenant value"]


def test_long_text_without_at_signs_stays_fast() -> None:
    import time

    start = time.perf_counter()
    redactor().redact("a" * 200_000)
    assert time.perf_counter() - start < 1.0


def test_many_rows_with_distinct_values_stay_fast() -> None:
    import time

    rows = [
        {
            "user": {"userid": f"zuser{n:04d}"},
            "ip": f"10.0.{n // 250}.{n % 250}",
            "msg": f"zuser{n:04d} ok",
        }
        for n in range(2000)
    ]
    start = time.perf_counter()
    redactor().redact(rows)
    assert time.perf_counter() - start < 3.0


# IPv6 behind a label, and addresses written in unusual ways.


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("source:fe80::1", "source:[[IP_INT_001]]"),
        ("ipv6:fe80::1", "ipv6:[[IP_INT_001]]"),
        ("node:fe80::1", "node:[[IP_INT_001]]"),
        ("node1:fe80::1", "node1:[[IP_INT_001]]"),
        ("http://source:fe80::1/admin", "http://source:[[IP_INT_001]]/admin"),
        ("2001:db8::1_host", "[[IP_EXT_001]]_host"),
        ("x_2001:db8::1", "x_[[IP_EXT_001]]"),
    ],
)
def test_ipv6_labels_stay_intact_and_the_address_is_typed(text, expected) -> None:
    r = redactor()
    redacted = r.redact(text)
    assert redacted == expected
    assert r.find_leaks(redacted) == []
    assert r.restore(redacted) == text


def test_an_ipv6_address_after_a_label_is_seen_by_the_guard() -> None:
    # The GTI guard shares the regexes: the address must be found, and internal.
    found = ips_in("http://source:fe80::1/admin")
    assert found == ["fe80::1"]
    assert all(is_internal_ip(ip) for ip in found)


@pytest.mark.parametrize(
    ("text", "address"),
    [
        ("host1.10.20.30.40", "10.20.30.40"),
        ("srv12345.10.20.30.40", "10.20.30.40"),
        ("ec2-203-0-113-77.compute-1.amazonaws.com", "203.0.113.77"),
        ("my-host-10-20-30-40.corp.example", "10.20.30.40"),
        ("ip-10-20-30-40", "10.20.30.40"),
        ("10[DOT]0[DOT]0[DOT]1", "10.0.0.1"),
        ("10[Dot]0[.]0(.)1", "10.0.0.1"),
    ],
)
def test_ipv4_bypasses_are_redacted_and_seen_by_the_guard(text, address) -> None:
    r = redactor()
    redacted = r.redact(text)
    assert len(tokens_in(redacted)) == 1
    assert r.find_leaks(redacted) == []
    assert ips_in(text) == [address]
    assert r.map.value_for(tokens_in(redacted)[0]) == address
    # Typing is by address, so GTI skipping works on the guard side too.
    assert is_internal_ip(address) == (tokens_in(redacted)[0].startswith("[[IP_INT"))


@pytest.mark.parametrize(
    "text",
    [
        "1.10.20.30.40",
        "version 5.15.0.91.101",
        "backup-2026-12-03-10-30",
        "2026-12-03-10-30",
        "1-10-20-30-40",
    ],
)
def test_numbers_that_only_look_like_hosts_are_left_alone(text) -> None:
    assert redactor().redact(text) == text
    assert ips_in(text) == []


@pytest.mark.parametrize(
    "address",
    [
        "0.0.0.5",
        "198.18.0.5",
        "198.19.255.1",
        "224.0.0.251",
        "239.255.255.250",
        "240.0.0.1",
        "255.255.255.255",
        "::",
        "ff02::1",
        "ff00::1",
        "64:ff9b::cb00:7105",
        "2002:cb00:7105::1",
        "::ffff:0:cb00:7105",
        "::ffff:10.0.0.1",
    ],
)
def test_non_global_addresses_are_typed_internal(address) -> None:
    assert is_internal_ip(address)
    assert tokens_in(redactor().redact(f"conn to {address}")) == ["[[IP_INT_001]]"]


def test_mapped_addresses_are_typed_by_their_ipv4_address() -> None:
    assert not is_internal_ip("::ffff:203.0.113.5")
    assert tokens_in(redactor().redact("::ffff:203.0.113.5")) == ["[[IP_EXT_001]]"]


# Regexes that must stay linear on hostile input.


@pytest.mark.parametrize(
    "text",
    [
        "psexec " * 15_000,
        "psexec -x " * 10_500,
        "psexec " * 15_000 + "-u zvcanary",
    ],
)
def test_a_long_line_of_psexec_stays_fast(text) -> None:
    assert len(text) > 100_000
    start = time.perf_counter()
    r = redactor()
    r.find_leaks(r.redact(text))
    assert time.perf_counter() - start < 1.0


def test_psexec_still_finds_the_user_within_its_bound() -> None:
    assert redactor().redact("psexec \\\\host -accepteula -u zacanary cmd") == (
        "psexec \\\\host -accepteula -u [[USER_001]] cmd"
    )


@pytest.mark.parametrize(
    "text",
    [
        "a.b\\" * 30_000,
        "a" * 60 + "\\" + "x" * 100_000,
        "1:" * 50_000,
        "ab-" * 35_000,
        "10.0.0.1." * 11_000,
        "x@" + "a." * 50_000,
        "/user:" * 17_000,
        "C:\\Users\\" * 11_000,
    ],
)
def test_other_hostile_lines_stay_fast(text) -> None:
    start = time.perf_counter()
    r = redactor()
    r.find_leaks(r.redact(text))
    assert time.perf_counter() - start < 1.0


# Pass order: a name that embeds an IP address or a tenant value is matched whole.


def test_a_name_with_an_ip_address_inside_is_replaced_whole() -> None:
    r = redactor()
    result = r.redact(
        {
            "user": {"user_display_name": "Zqalice (10.20.30.40)"},
            "note": "seen Zqalice (10.20.30.40) at 10.20.30.40",
        }
    )
    text = json.dumps(result)
    assert "Zqalice" not in text
    assert result["note"] == "seen [[USER_001]] at [[IP_INT_001]]"
    assert r.find_leaks(result) == []


def test_a_name_with_a_tenant_value_inside_is_replaced_whole() -> None:
    r = Redactor(TokenMap(), secrets={"zq-project-316": "[project]"})
    result = r.redact(
        {
            "user": {"userid": "sa-zq-project-316-zqalice"},
            "note": "sa-zq-project-316-zqalice ran in zq-project-316",
        }
    )
    text = json.dumps(result)
    assert "zqalice" not in text.lower()
    assert result["note"] == "[[SVC_001]] ran in [project]"
    assert r.find_leaks(result) == []


def test_a_secret_label_is_never_matched_inside_a_placeholder() -> None:
    r = Redactor(TokenMap(), secrets={"user": "[tenant]"})
    assert r.redact({"user": {"userid": "zqbob"}, "n": "zqbob"})["n"] == "[[USER_001]]"


# Role mailboxes and JSON keys.


def test_whois_role_mailboxes_do_not_corrupt_keys_or_words() -> None:
    payload = {
        "id": "203.0.113.9",
        "ip": "203.0.113.9",
        "network": {"cidr": "203.0.113.0/24", "name": "EXAMPLE-NET"},
        "contacts": [
            {"email": "network@isp.net"},
            {"email": "ip@isp.net"},
            {"email": "id@isp.net"},
            {"email": "zhcanary@isp.net"},
        ],
        "remarks": (
            "Send network@isp.net, ip@isp.net or id@isp.net your networking "
            "questions; the owner is zhcanary@isp.net"
        ),
    }
    r = redactor()
    result = r.redact(payload)
    assert list(result) == ["id", "ip", "network", "contacts", "remarks"]
    assert list(result["network"]) == ["cidr", "name"]
    assert "networking questions" in result["remarks"]
    assert "network@isp.net" in result["remarks"]
    assert "zhcanary" not in json.dumps(result)
    assert list(r.map.user_tokens()) == ["zhcanary"]
    assert r.find_leaks(result) == []


def test_keys_that_are_plain_identifiers_are_not_renamed() -> None:
    r = redactor()
    # A short real username that is also a schema word.
    result = r.redact({"user": {"userid": "id"}, "id": 7, "note": "the id of it"})
    assert result == {
        "user": {"userid": "[[USER_001]]"},
        "id": 7,
        "note": "the [[USER_001]] of it",
    }
    assert r.find_leaks(result) == []


def test_keys_that_are_not_plain_identifiers_are_still_redacted() -> None:
    r = redactor()
    result = r.redact(
        {
            "user": {"userid": "zkcanary"},
            "zkcanary@corp.example.com": 1,
            "CORP\\zkcanary": 2,
            "/home/zkcanary": 3,
        }
    )
    assert "zkcanary" not in json.dumps(result)
    assert r.find_leaks(result) == []


# More forms of usernames.


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("logon by CORP.LOCAL\\zacanary failed", "zacanary"),
        ("logon by CONTOSO_ENTERPRISE\\zbcanary failed", "zbcanary"),
        ("ssh zccanary@10.20.30.40 -p 22", "zccanary"),
        ("login as zdcanary@corp now", "zdcanary"),
        ("profile (/home/zecanary) found", "zecanary"),
        ("profile (C:\\Users\\zfcanary) found", "zfcanary"),
    ],
)
def test_more_username_forms_are_found(text, name) -> None:
    r = redactor()
    result = r.redact(text)
    assert name not in result
    assert r.find_leaks(result) == []
    assert result.count("[[USER_001]]") == 1


def test_a_profile_name_does_not_take_the_closing_bracket() -> None:
    r = redactor()
    assert r.redact("(/home/zecanary) and [C:\\Users\\zfcanary]") == (
        "(/home/[[USER_001]]) and [C:\\Users\\[[USER_002]]]"
    )
    assert list(r.map.user_tokens()) == ["zecanary", "zfcanary"]


def test_plural_and_other_user_keys_are_collected() -> None:
    r = redactor()
    result = r.redact(
        {
            "a_note": "zgcanary zhcanary zicanary zjcanary zkcanary",
            "users": ["zgcanary"],
            "managers": [{"name": "zhcanary"}],
            "assignee": "zicanary",
            "lastModifyingUserId": "zjcanary",
            "reporter": {"user": {"userid": "zkcanary"}},
        }
    )
    assert result["a_note"] == " ".join(f"[[USER_00{n}]]" for n in range(1, 6))
    assert r.find_leaks(result) == []


@pytest.mark.parametrize(
    "text",
    [
        "HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Windows",
        "HKEY_CURRENT_USER\\Software\\Classes",
        "Microsoft.PowerShell.Core\\Registry::HKEY_USERS\\Console",
        "C:\\Windows\\System32\\cmd.exe and /usr/bin/env",
        "npm i pkg@latest react@18 lodash@4.17.21 img@sha256:0123abcd",
        "at 10:15:30 on host-1 (/root/.bashrc)",
    ],
)
def test_ordinary_text_does_not_learn_false_names(text) -> None:
    r = redactor()
    assert r.redact(text) == text
    assert len(r.map) == 0


# Placeholder look-alikes versus ordinary identifiers.


@pytest.mark.parametrize(
    "text",
    [
        "svc-01.corp.local",
        "https://evil.com/user_1/payload.exe",
        "ru_user_123",
        "C:\\temp\\user_1\\x.exe",
        "svc-01-prod",
        "mail@svc-01.corp.local",
    ],
)
def test_ordinary_identifiers_are_not_malformed_placeholders(text) -> None:
    r = redactor()
    r.redact("203.0.113.1")
    assert r.restore(text) == text


@pytest.mark.parametrize("text", ["see USER_3.", "(svc_7)", "x = IP-12", "[[SVC_7]]"])
def test_malformed_placeholders_in_sentences_are_still_rejected(text) -> None:
    r = redactor()
    with pytest.raises(MalformedPlaceholder):
        r.restore(text)


# Static tool definitions.


def test_definitions_are_redacted_without_touching_the_live_map() -> None:
    r = redactor()
    r.redact({"user": {"userid": "zlcanary"}, "ip": "203.0.113.9"})
    before = json.dumps(r.map.to_dict())
    definition = {
        "description": "Look up an entity, e.g. user@example.com or 192.168.1.1",
        "inputSchema": {"properties": {"user": {"type": "string"}, "id": {}}},
    }
    result = r.redact_definition(definition)
    assert result["description"] == (
        "Look up an entity, e.g. user@example.com or [IP_INT]"
    )
    assert result["inputSchema"] == definition["inputSchema"]
    assert json.dumps(r.map.to_dict()) == before
    # Nothing was learned: the generic words stay ordinary words.
    assert r.redact("the user id") == "the user id"
    assert r.find_leaks(result) == []


def test_definition_labels_are_not_placeholders() -> None:
    r = redactor()
    text = r.redact_definition("from 203.0.113.9 to 10.0.0.1 via 2001:db8::1")
    assert text == "from [IP_EXT] to [IP_INT] via [IP_EXT]"
    assert tokens_in(text) == []
    assert r.restore(text) == text


def test_definitions_hide_secrets_but_do_not_use_learned_names() -> None:
    r = Redactor(TokenMap(), secrets={"zq-project-316": "[project]"})
    r.redact({"user": {"userid": "zmcanary"}})
    result = r.redact_definition({"d": "in ZQ-PROJECT-316 as zmcanary"})
    assert result == {"d": "in [project] as zmcanary"}
    assert len(r.map) == 1


# A short name never breaks an IP address or a tenant value it is only part of.


@pytest.mark.parametrize(
    ("name", "address"),
    [
        ("20", "10.20.30.40"),
        ("113", "203.0.113.77"),
        ("ed", "2001:db8:ed::1"),
        ("dead", "2001:db8:dead:beef::1"),
        ("30", "ip-10-20-30-40.example.net"),
    ],
)
def test_a_name_inside_an_ip_address_does_not_break_the_address(name, address) -> None:
    r = redactor()
    result = r.redact(
        {"user": {"userid": name}, "address": address, "note": f"{name} at {address}"}
    )
    assert re.fullmatch(r"\[\[IP_(INT|EXT)_001\]\]", result["address"]) or (
        address.startswith("ip-") and "[[USER" not in result["address"]
    )
    assert re.fullmatch(
        r"\[\[USER_001\]\] at .*\[\[IP_(INT|EXT)_001\]\].*", result["note"]
    )
    assert r.find_leaks(result) == []


def test_a_name_inside_a_tenant_value_does_not_break_the_value() -> None:
    r = Redactor(TokenMap(), secrets={"acme-prod": "[project]"})
    result = r.redact({"user": {"userid": "acme"}, "note": "acme-prod and acme"})
    assert result["note"] == "[project] and [[USER_001]]"
    assert r.find_leaks(result) == []


# A dict key that is exactly a learned name is redacted.


def test_a_key_that_is_a_learned_name_is_redacted_and_checked() -> None:
    r = redactor()
    r.redact({"user": {"userid": "zkate"}})
    result = r.redact({"zkate": 1, "zkate_count": 2, "id": 3, "k": "zkate@x.com"})
    assert result == {
        "[[USER_001]]": 1,
        "zkate_count": 2,
        "id": 3,
        "k": "[[USER_001]]@x.com",
    }
    assert r.find_leaks({"zkate": 1}) == ["known username"]
    assert r.find_leaks(result) == []


def test_schema_words_stay_keys_even_when_an_account_has_that_name() -> None:
    r = redactor()
    result = r.redact({"principal": {"user": {"userid": "network"}}, "network": 1})
    assert result["principal"]["user"] == {"userid": "[[USER_001]]"}
    assert "network" in result
    assert r.find_leaks(result) == []


# A value that cannot be written as UTF-8 must not stop the map from being saved.


def test_a_map_with_a_lone_surrogate_can_be_saved_and_loaded(tmp_path) -> None:
    token_map = TokenMap(run_id="test")
    name = "ab\ud800cd"
    token = token_map.token_for("USER", f"user:{name}", name)
    path = tmp_path / "map.json"
    token_map.save(path)
    assert path.read_bytes().isascii()
    assert TokenMap.load(path).value_for(token) == name
