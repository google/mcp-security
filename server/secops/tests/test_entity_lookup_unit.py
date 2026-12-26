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
"""Unit tests for entity_lookup.lookup_entity formatting (#269)."""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from secops.chronicle.models import (
    Entity,
    EntityMetadata,
    EntityMetrics,
    EntitySummary,
    PrevalenceData,
)
from secops_mcp.tools.entity_lookup import lookup_entity

PROJECT_ID = "example-project"
CUSTOMER_ID = "a1b2c3d4-e5f6-4321-abcd-ef1234567890"


def _make_primary_entity() -> Entity:
    t0 = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    t1 = datetime(2026, 1, 2, 0, 0, tzinfo=UTC)
    return Entity(
        name="projects/example-project/locations/us/instances/inst/entities/primary",
        metadata=EntityMetadata(entity_type="ASSET", interval=None),
        metric=EntityMetrics(first_seen=t0, last_seen=t1),
        entity={"asset": {"ip": ["192.0.2.10"]}},
    )


@pytest.mark.asyncio
async def test_lookup_entity_formats_related_entity_names_and_attributes() -> None:
    """Related entities show name, type, IP/domain attributes, and cap at 5."""
    related = [
        Entity(
            name="asset-host-1",
            metadata=EntityMetadata(entity_type="ASSET", interval=None),
            metric=None,
            entity={"asset": {"ip": ["198.51.100.1", "198.51.100.2"]}},
        ),
        Entity(
            name="bad-domain-1",
            metadata=EntityMetadata(entity_type="DOMAIN_NAME", interval=None),
            metric=None,
            entity={"domain": {"name": "malicious.example.com"}},
        ),
        Entity(
            name="service-user-1",
            metadata=EntityMetadata(entity_type="USER", interval=None),
            metric=None,
            entity={},
        ),
        Entity(
            name="asset-host-2",
            metadata=EntityMetadata(entity_type="ASSET", interval=None),
            metric=None,
            entity={"asset": {"ip": ["203.0.113.5"]}},
        ),
        Entity(
            name="asset-host-3",
            metadata=EntityMetadata(entity_type="ASSET", interval=None),
            metric=None,
            entity={"asset": {"ip": ["203.0.113.6"]}},
        ),
        Entity(
            name="overflow-entity-6",
            metadata=EntityMetadata(entity_type="USER", interval=None),
            metric=None,
            entity={},
        ),
    ]
    summary = EntitySummary(
        primary_entity=_make_primary_entity(),
        related_entities=related,
    )
    chronicle = MagicMock()
    chronicle.summarize_entity.return_value = summary

    with patch(
        "secops_mcp.tools.entity_lookup.get_chronicle_client",
        return_value=chronicle,
    ):
        output = await lookup_entity(
            entity_value="192.0.2.10",
            project_id=PROJECT_ID,
            customer_id=CUSTOMER_ID,
            region="us",
        )

    assert "Related Entities (6):" in output
    assert "1. asset-host-1 (Type: ASSET) ip=198.51.100.1,198.51.100.2" in output
    assert "2. bad-domain-1 (Type: DOMAIN_NAME) domain=malicious.example.com" in output
    assert "3. service-user-1 (Type: USER)\n" in output
    assert "... and 1 more related entities" in output
    assert "overflow-entity-6" not in output


@pytest.mark.asyncio
async def test_lookup_entity_formats_prevalence_entries_capped_at_ten() -> None:
    """Prevalence lists timestamp and count for up to 10 entries instead of a placeholder."""
    base = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    prevalence = [
        PrevalenceData(prevalence_time=base + timedelta(days=i), count=i + 1)
        for i in range(12)
    ]
    summary = EntitySummary(
        primary_entity=_make_primary_entity(),
        prevalence=prevalence,
    )
    chronicle = MagicMock()
    chronicle.summarize_entity.return_value = summary

    with patch(
        "secops_mcp.tools.entity_lookup.get_chronicle_client",
        return_value=chronicle,
    ):
        output = await lookup_entity(
            entity_value="192.0.2.10",
            project_id=PROJECT_ID,
            customer_id=CUSTOMER_ID,
            region="us",
        )

    assert "Prevalence Information Available" not in output
    assert "Prevalence:\n" in output
    assert f"  - {prevalence[0].prevalence_time}: count=1\n" in output
    assert f"  - {prevalence[9].prevalence_time}: count=10\n" in output
    assert f"  - {prevalence[10].prevalence_time}: count=11\n" not in output


@pytest.mark.asyncio
async def test_lookup_entity_returns_not_found_when_primary_missing() -> None:
    """An empty EntitySummary returns the not-found message."""
    chronicle = MagicMock()
    chronicle.summarize_entity.return_value = EntitySummary(primary_entity=None)

    with patch(
        "secops_mcp.tools.entity_lookup.get_chronicle_client",
        return_value=chronicle,
    ):
        output = await lookup_entity(
            entity_value="192.0.2.99",
            project_id=PROJECT_ID,
            customer_id=CUSTOMER_ID,
            region="us",
        )

    assert output == "No information found for entity: 192.0.2.99"
