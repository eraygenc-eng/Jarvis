"""Add or remove websites while the research is running."""
from dataclasses import dataclass

from core.research.comparison_state import SourceResearchState
from core.research.source_planner import (
    CATEGORY_SOURCES,
    PRODUCT_SOURCES,
    ResearchCategory,
    get_source_domain,
    is_dynamic_source,
)


@dataclass
class SourceUpdate:
    changed: bool
    message: str
    # Tells the model what changed
    note: str = ""
    # The website can only be added by starting the search again
    restart: bool = False


def _supported(category: str) -> set[str]:
    if category == ResearchCategory.PRODUCT.value:
        return {source for group in PRODUCT_SOURCES.values() for source in group}
    for known, sources in CATEGORY_SOURCES.items():
        if known.value == category:
            return set(sources)
    return set()


def update_research_sources(state, research, add, remove, *, cycles_per_source) -> SourceUpdate:
    planned = list(state.planned_sources)
    supported = _supported(state.category)
    added = [s for s in add if s not in planned and s in supported]
    removed = [s for s in remove if s in planned]
    replies = []

    unsupported = [s for s in add if s not in planned and s not in supported]
    if unsupported:
        replies.append(f"Bu aramada {', '.join(unsupported)} desteklenmiyor.")
    if [s for s in add if s in planned]:
        replies.append(f"{', '.join(s for s in add if s in planned)} zaten listede.")
    if [s for s in remove if s not in planned]:
        replies.append(f"{', '.join(s for s in remove if s not in planned)} zaten listede yok.")

    if removed and not added and len(removed) == len(planned):
        return SourceUpdate(
            False,
            "Bunu çıkarırsam bakacak site kalmıyor. Başka bir site ekle veya 'iptal' yaz.",
        )
    if not added and not removed:
        return SourceUpdate(False, " ".join(replies) or "Site listesi değişmedi.")

    for source in removed:
        state.planned_sources.remove(source)
        state.source_states.pop(source, None)
        if source in state.checked_sources:
            state.checked_sources.remove(source)
        research.dynamic_sources.discard(source)
        research.dynamic_domains.pop(source, None)
    state.results = [result for result in state.results if result.source not in removed]

    for source in added:
        state.planned_sources.append(source)
        state.source_states[source] = SourceResearchState(source=source)
        if is_dynamic_source(source):
            research.dynamic_sources.add(source)
        if research.max_steps is not None:
            research.max_steps += cycles_per_source

    # Rebuild it, because two sources can share one domain.
    research.allowed_domains = set().union(
        *(get_source_domain(source) for source in state.planned_sources)
    )
    research.max_sites = max(
        research.max_sites, len(research.visited_sources) + len(added), len(state.planned_sources),
    )
    research.record_progress()
    # An earlier winner may come from a removed website or lose to a new one.
    state.reset_finalization()

    if added:
        replies.append(f"{', '.join(added)} eklendi.")
    if removed:
        replies.append(f"{', '.join(removed)} çıkarıldı.")
    note = f"The planned websites are now: {', '.join(state.planned_sources)}."
    if removed:
        note += f" Stop working on {', '.join(removed)} and do not report its results."
    if added:
        note += f" Research {', '.join(added)} after the active website."
    return SourceUpdate(True, "Tamam. " + " ".join(replies), note)
