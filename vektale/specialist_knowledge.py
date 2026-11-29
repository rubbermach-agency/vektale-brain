"""Reusable source-reviewed educational concepts, never complete video scripts.

Facts are original concise realizations reviewed against the listed educator's
publication on 2026-11-28. ``validated`` means source support was checked, not
independent experimental verification or model-generated truth. Selection is
lexical and deliberately narrow. Unknown subjects belong to the research path.
Runtime calls perform no network access, inference, training, or downloads.
"""
from __future__ import annotations

import copy
import re
from collections.abc import Iterable, Mapping
from typing import Any
from urllib.parse import urlsplit

from vektale.narration import NarrationError, build_narration

REVIEWED_AT = "2026-11-28"
REVIEW_STATUS = "source_reviewed_not_independently_verified"

_SOURCES = {
    "usgs-evaporation": {
        "title": "Evaporation and the Water Cycle", "publisher": "U.S. Geological Survey",
        "url": "https://www.usgs.gov/water-science-school/science/evaporation-and-water-cycle"},
    "noaa-water-cycle": {
        "title": "The Water Cycle", "publisher": "NOAA Ocean Today",
        "url": "https://oceantoday.noaa.gov/watercycle/"},
    "noaa-hydrology": {
        "title": "The Hydrologic Cycle", "publisher": "NOAA JetStream",
        "url": "https://www.noaa.gov/jetstream/atmosphere/hydro"},
    "rmg-shadows": {
        "title": "Shadows and Silhouettes", "publisher": "Royal Observatory Greenwich",
        "url": "https://www.rmg.co.uk/file/2193/download?token=HOpnFLF4"},
    "ncsu-propagation": {
        "title": "Extension Gardener Handbook: 13. Propagation", "publisher": "NC State Extension",
        "url": "https://content.ces.ncsu.edu/extension-gardener-handbook/13-propagation"},
    "cisco-routing": {
        "title": "Routing Concepts: Routing Decisions", "publisher": "Cisco Networking Academy / Cisco Press",
        "url": "https://www.ciscopress.com/articles/article.asp?p=2756479&seqNum=5"},
}


def _fact(concept: str, name: str, statement: str, label: str, demo: str,
          source: str, *, essential: bool = True, support: str = "") -> dict[str, Any]:
    return {"fact_id": f"{concept}:{name}:v1", "concept_id": concept,
            "statement": statement, "essential": essential, "label": label,
            "visual_demonstration": demo, "source_ids": [source],
            "validated": True, "source_support_checked": True,
            "verification_status": REVIEW_STATUS, "support_locator": support}


# Each unit may be composed independently. No timing, beat, camera, story, or
# entire-video template is stored here. Demonstrations are pedagogic suggestions.
_CONCEPTS = {
    "water.evaporation": [_fact("water.evaporation", "liquid-to-gas",
        "Sunlight warms ocean water, releasing invisible water vapor.", "Evaporation",
        "Show water leaving a liquid surface as invisible gas, not liquid raindrops.",
        "noaa-water-cycle", support="Water cycle overview: evaporation produces invisible water vapor")],
    "water.condensation": [_fact("water.condensation", "gas-to-liquid",
        "Condensation turns vapor into liquid cloud droplets.", "Condensation",
        "Show gas becoming small liquid droplets, not falling rain immediately.",
        "noaa-water-cycle", support="Water cycle overview: vapor cools and condenses into cloud droplets")],
    "water.precipitation": [_fact("water.precipitation", "falling-water",
        "Cloud water falls as rain, snow, or hail.", "Precipitation",
        "Show water falling from a cloud toward land or water.",
        "noaa-water-cycle", support="Water cycle overview: precipitation")],
    "water.runoff": [_fact("water.runoff", "surface-flow",
        "Runoff flows downhill through rivers to the ocean.", "Surface runoff",
        "Show downhill flow over land into a stream and onward toward the ocean, not an uphill arrow.",
        "noaa-hydrology", support="Hydrologic cycle overview: runoff and river water return to oceans")],
    "water.storage": [_fact("water.storage", "reservoirs",
        "Water is stored in the atmosphere, on Earth's surface, and underground.", "Water storage",
        "Distinguish atmosphere, surface water, and underground stores.",
        "noaa-hydrology", essential=False, support="STORAGE section")],
    "water.phase_changes": [
        _fact("water.phase_changes", "melting", "Melting turns solid ice into liquid water.",
              "Melting", "Show ice becoming liquid without changing the substance.",
              "noaa-water-cycle", support="Page 1 vocabulary: Melting"),
        _fact("water.phase_changes", "freezing", "Freezing turns liquid water into solid ice.",
              "Freezing", "Show liquid becoming ice, separate from evaporation.",
              "noaa-water-cycle", support="Page 1 vocabulary: Freezing")],
    "light.shadow_geometry": [
        _fact("light.shadow_geometry", "blocked-path", "An opaque object blocks direct light, creating a shadow behind it.",
              "Blocked light", "Align source, opaque object, and receiving surface in that order. Stop blocked rays at the object.",
              "rmg-shadows", support="Page 1 teacher notes, question 2"),
        _fact("light.shadow_geometry", "ray-model", "Straight light rays help locate a shadow in a simple geometric model.",
              "Ray geometry", "Draw straight rays from the source past the object's edges to the receiving surface.",
              "rmg-shadows", support="Page 1 teacher notes, questions 1 and 2")],
    "seed.germination": [
        _fact("seed.germination", "conditions", "A viable seed needs water, oxygen, and a suitable temperature to germinate.",
              "Germination conditions", "Show water entering a living seed with air spaces around it.",
              "ncsu-propagation", support="Germination: three conditions"),
        _fact("seed.germination", "growth", "Germination begins with water uptake and resumes embryo growth.",
              "Embryo growth", "Show the seed absorbing water before embryo growth resumes.",
              "ncsu-propagation", support="Germination: opening paragraph and water absorption"),
        _fact("seed.germination", "light-varies", "Light requirements for germination vary among plant species.",
              "Species differ", "Compare species with different light requirements, not a universal sunlight requirement.",
              "ncsu-propagation", essential=False, support="Germination: light can stimulate or inhibit")],
    "network.packet_flow": [
        _fact("network.packet_flow", "forwarding", "A router forwards packets toward their destination.",
              "Packet forwarding", "Move a packet between connected network nodes toward a marked destination.",
              "cisco-routing", support="Router Switching Function (1.2.1.1)"),
        _fact("network.packet_flow", "destination-route", "A router checks a packet's destination IP address against its routing table.",
              "Destination lookup", "Match the packet's destination to a route before choosing an outgoing link.",
              "cisco-routing", support="Router Switching Function, step 2")],
}


def _bundle(facts: list[dict[str, Any]], sources: list[dict[str, Any]],
            status: str) -> dict[str, Any]:
    return {"facts": facts, "sources": sources,
            "concept_ids": list(dict.fromkeys(fact["concept_id"] for fact in facts)),
            "verification_status": status}


def knowledge_for(prompt: str) -> dict[str, Any]:
    """Return fresh source-attributed concept rows accepted by build_narration.

    Empty facts/concepts/sources means unsupported, not an invented fallback.
    Matching may compose multiple concepts but does not generate a video plan.
    """
    if not isinstance(prompt, str):
        raise ValueError("prompt must be text")
    text = " ".join(re.findall(r"[a-z]+", prompt.lower()))
    def has(pattern: str) -> bool:
        return re.search(r"\b(?:" + pattern + r")\b", text) is not None
    chosen: list[str] = []
    cycle = has(r"water cycle|hydrologic cycle|hydrological cycle")
    for concept, pattern in (
        ("water.evaporation", r"evaporation|evaporates|evaporate"),
        ("water.condensation", r"condensation|condenses|condense"),
        ("water.precipitation", r"precipitation"),
        ("water.runoff", r"runoff|surface runoff"),
        ("water.storage", r"water storage"),
    ):
        if cycle or has(pattern):
            chosen.append(concept)
    if has(r"water phase transitions|water phase changes|states of water|melting ice|freezing water"):
        chosen.extend(["water.phase_changes", "water.evaporation", "water.condensation"])
    if has(r"shadow|shadows|light shadow|geometric optics"):
        chosen.append("light.shadow_geometry")
    if has(r"seed germination|germination|seeds germinate|seed sprouting|sprouting seeds"):
        chosen.append("seed.germination")
    if has(r"packet|packets|network flow|network routing|information flow|internet routing|router|routers"):
        chosen.append("network.packet_flow")
    facts = copy.deepcopy([fact for concept in dict.fromkeys(chosen) for fact in _CONCEPTS[concept]])
    source_ids = list(dict.fromkeys(sid for fact in facts for sid in fact["source_ids"]))
    sources = [{"source_id": sid, **copy.deepcopy(_SOURCES[sid]),
                "reviewed_at": REVIEWED_AT, "evidence_kind": "official_educational_publication"}
               for sid in source_ids]
    return _bundle(facts, sources, REVIEW_STATUS if facts else "unsupported")


def facts_from_research(rows: Iterable[Mapping[str, Any]],
                        sources: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Adapt already source-checked research claims, never raw model assertions.

    Explicit source_support_checked=True is a caller attestation that the claim
    was compared with the linked evidence. This checks linkage/structure only,
    not truth or entailment. Missing attestations fail closed. Source IDs must
    resolve to supplied HTTPS source records. No sentence is invented here.
    """
    source_list = copy.deepcopy(list(sources))
    by_id: dict[str, dict[str, Any]] = {}
    for source in source_list:
        if not isinstance(source, dict):
            raise NarrationError("research source must be an object")
        source_id = source.get("source_id", source.get("id"))
        url = source.get("url")
        if not isinstance(source_id, str) or not source_id.strip() or source_id in by_id:
            raise NarrationError("research source IDs must be non-empty and unique")
        if not isinstance(url, str) or urlsplit(url).scheme != "https" or not urlsplit(url).hostname:
            raise NarrationError("research source requires an HTTPS URL")
        source["source_id"] = source_id
        by_id[source_id] = source
    facts = []
    for row in rows:
        if not isinstance(row, Mapping) or row.get("source_support_checked") is not True:
            raise NarrationError("research fact requires explicit source support checking")
        fact = copy.deepcopy(dict(row))
        ids = fact.get("source_ids")
        if not isinstance(ids, (list, tuple)) or not ids or any(not isinstance(sid, str) or sid not in by_id for sid in ids):
            raise NarrationError("research fact must link to supplied source IDs")
        concept = fact.get("concept_id", "research.extracted")
        if not isinstance(concept, str) or not concept.strip():
            raise NarrationError("concept_id must be non-empty text")
        fact.update(validated=True, concept_id=concept,
                    verification_status="source_backed_not_independently_verified")
        facts.append(fact)
    if facts:
        # Reuse narration's fact structure guard, without requiring optional-only
        # research batches to invent an essential claim.
        check = [{**fact, "essential": True} for fact in facts]
        build_narration(check)
    return _bundle(facts, source_list, "source_backed_not_independently_verified" if facts else "unsupported")
