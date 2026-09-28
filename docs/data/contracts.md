# Data Contracts

A data contract is this project's written and enforced expectation of one source dataset.
We don't control the sources, so the contract is one-sided: it describes what we rely on and
what we do when the source breaks it.

## Where contracts live

- **Human-readable:** in the dataset section of its [source doc](sources/README.md).
- **Enforced:** in code at ingestion. Pydantic models or explicit schema checks are the likely choice, decided in M1. One contract per dataset. Contract tests use saved real payloads (see [testing](../engineering/testing.md)).

A contract is written only from **VERIFIED** source facts.

## What a contract captures

| Item | Notes |
|---|---|
| Required fields | Missing means structural break |
| Optional fields | May be absent or null |
| Expected types | As received (e.g. numeric string) and as parsed |
| Accepted values | Enumerations, ranges, formats, where applicable |
| Uniqueness assumption | The business key within one payload |
| Nullability | Plus the source's null markers (e.g. `".."`, `"-"`, blank) mapped explicitly |
| Schema version | Source-provided version or base year if it exists; otherwise our own `contract_version` |
| Quarantine threshold | See [quality](quality.md#invalid-data-fail-or-quarantine) |
| Identifier stability | Which source fields are stable identifiers. PSA PXWeb value codes are **positional and unstable**; identity comes from labels (see [psa.md](sources/psa.md#identity-hazards-all-observed)) |
| Response completeness | How to prove the response contains everything requested (PSA: row count = product of selection sizes), since some sources return 200 with empty or partial data |

## Change handling

| Change | Behavior | Why |
|---|---|---|
| Unknown new field | **Accept and log** a warning. Keep it in the raw payload; do not load it as a column until the contract is updated. | Additive changes are usually harmless, and the raw payload keeps it anyway. |
| Missing required field | **FAIL** | Loading would produce nulls in meaning-bearing columns. |
| Missing optional field | Accept | By definition. |
| Changed type (e.g. number → text) | **FAIL** | Silent coercion corrupts values. |
| Renamed field | **FAIL** (it shows up as missing required plus unknown new) | A rename cannot be told apart from a semantic change automatically. A human maps it. |
| New accepted value (e.g. new region code) | **FAIL or quarantine**, per dataset | New codes need dimension updates. |
| Base-year / methodology change | **FAIL** until handled explicitly | Changes the meaning of every value. |

After a contract break: diagnose using the preserved payload, update the source doc and contract,
bump `contract_version`, add the new payload as a test fixture, then rerun.
The procedure becomes a `source-schema-change` [runbook](../runbooks/README.md) in M1.
