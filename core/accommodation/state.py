"""Booking listing evidence, scoped to the accommodation session."""
from dataclasses import dataclass

from core.research.comparison_state import ComparisonState, SourceResearchState, SourceStatus


@dataclass
class HotelSourceState(SourceResearchState):
    hotel_listing_observation_id: str | None = None


@dataclass
class HotelState(ComparisonState):
    def __post_init__(self) -> None:
        for source in self.planned_sources:
            self.source_states.setdefault(source, HotelSourceState(source=source))
        super().__post_init__()

    @property
    def list_hotel_offers(self) -> bool:
        return (
            self.category == "hotel"
            and self.planned_sources == ["Booking"]
            and not self.requires_staging
            and bool(self.criteria.get("booking_list"))
        )

    def complete_source(
        self,
        source: str,
        status: SourceStatus,
        reason: str | None = None,
        *,
        flight_listing_observation_id: str | None = None,
        hotel_listing_observation_id: str | None = None,
    ) -> bool:
        if status != SourceStatus.COMPLETED or not self.list_hotel_offers:
            return super().complete_source(
                source, status, reason,
                flight_listing_observation_id=flight_listing_observation_id,
            )

        record = self.get_source_state(source)
        if (
            record is None
            or record.status != SourceStatus.RESEARCHING
            or not hotel_listing_observation_id
        ):
            return False

        record.hotel_listing_observation_id = hotel_listing_observation_id
        record.status = status
        record.completion_reason = reason
        if record.source not in self.checked_sources:
            self.checked_sources.append(record.source)
        return True

    def is_ready_to_return(self) -> bool:
        if self.list_hotel_offers:
            return self.coverage_complete()
        return super().is_ready_to_return()
