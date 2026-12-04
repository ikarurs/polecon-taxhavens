"""Shared Pydantic response types for evidence extraction and vote classification.
Imported by the analysis scripts using the shared uv environment. Validation returns
typed in-memory records or raises a validation error."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator


class Record(BaseModel):
    # 1. Reject unexpected fields and coercion for all stages.
    model_config = ConfigDict(extra="forbid", strict=True)


class Evidence(Record):
    source: str
    quote: str


class Decision(Record):
    decision: Literal["include", "domestic_comparison", "exclude", "needs_human_review"]
    rationale: str
    channel: str
    actors: str
    policy_type: Literal["FINANCIAL_CENTRE", "CORPORATE", "WEALTHY", "UNRESOLVED", "NA"]
    evidence: list[Evidence]
    contrary_evidence: list[Evidence]
    external_pressure: bool
    law_side: Literal["YES", "NO", "UNRESOLVED", "NA"]
    fallback_side: Literal["YES", "NO", "UNRESOLVED", "NA"]
    baseline: Literal["law_in_force", "forced_alternative", "unresolved", "NA"]

    # 2. Check evidence, mechanism and counterfactual after parsing the response.
    @model_validator(mode="after")
    def coherent(self):
        """Validate the decision's evidence, classification and baseline fields and return the checked record.
        Used by:
          4_analysis/utilities/vote_requests.py: validate (Pydantic callback for Decision and Judgment)"""
        if not self.evidence or not self.rationale.strip():
            raise ValueError("Every decision needs source evidence and a rationale")
        if self.decision == "include" and (
            self.baseline == "NA"
            or self.policy_type == "NA"
            or not self.channel.strip()
            or not self.actors.strip()
        ):
            raise ValueError(
                "Included votes require a channel, actors, type and baseline"
            )
        if self.baseline == "law_in_force" and self.law_side == "NA":
            raise ValueError("Supply the law-in-force direction or UNRESOLVED")
        if self.baseline == "forced_alternative" and (
            not self.external_pressure or self.fallback_side == "NA"
        ):
            raise ValueError(
                "A forced alternative needs pressure and a fallback direction"
            )
        if not self.external_pressure and self.fallback_side != "NA":
            raise ValueError("Fallback applies only under external pressure")
        return self


class Extract(Record):
    passages: list[Evidence]
