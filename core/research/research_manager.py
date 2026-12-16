import re
import json

from datetime import date

from dataclasses import dataclass

from core.llm.base import BaseLLM
from core.research.comparison_state import ComparisonState

from core.research.source_planner import (
    ProductType,
    ResearchCategory,
    SourceSelection,
    detect_product_type,
    detect_research_category,
    plan_source_selection,
)


@dataclass
class ComparisonSetup:
    # Research state when the source plan is ready
    state: ComparisonState | None

    # Source-selection decision for this request
    source_selection: SourceSelection



def extract_response_text(content) -> str:
    # Return plain text responses directly
    if isinstance(content, str):
        return content

    # Extract text from block-based model responses
    if isinstance(content, list):
        return "".join(
            block.get("text", "")
            for block in content
            if isinstance(block, dict)
        )

    # Use string conversion as a final fallback
    return str(content)


async def extract_target_product_semantically(
    prompt: str,
    llm: BaseLLM,
    config: dict | None = None,
) -> str:
    # Extract only the product identity from the user's request.
    extraction_prompt = f"""
Extract only the specific product identity from the request below.

Rules:
- Return only the product name or model.
- Keep brand, model number, generation, and edition when explicitly mentioned.
- Remove shopping intent such as cheapest, compare, find, search, buy, or look for.
- Remove requested item counts; quantity is tracked separately.
- Do not add product information that the user did not provide.
- Do not guess a more complete official product name.
- Do not include explanations.

Examples:

Request:
bana Logitech Superlight 2 mouse bak ve en ucuzunu bul
Answer:
Logitech Superlight 2

Request:
RTX 5070 en ucuz nerede
Answer:
RTX 5070

Request:
iPhone 17 Pro 256 GB siyah fiyatlarını karşılaştır
Answer:
iPhone 17 Pro 256 GB siyah

Request:
{prompt}

Answer:
"""

    response = await llm.get_model().ainvoke(
        extraction_prompt,
        config=config,
    )

    # Show the raw model response for debugging
    print("\n[DEBUG] RAW TARGET PRODUCT RESPONSE:")
    print(repr(response.content))

    target_product = extract_response_text(
        response.content
    ).strip()

    # Show the extracted product name
    print("\n[DEBUG] EXTRACTED TARGET PRODUCT:")
    print(repr(target_product))

    # Fall back safely when extraction fails.
    if not target_product:
        return prompt.strip()

    return target_product



async def detect_category_semantically(
    prompt: str, 
    llm: BaseLLM,
    config: dict | None = None,
) -> ResearchCategory:
    # Ask the LLM to classify only the research category
    classification_prompt = f"""
Classify the following comparison request into exactly one category:

flight
hotel
car_rental
product
job
general

Request:
{prompt}

Return only the category name.
"""

    # Use the existing primary Jarvis model
    response = await llm.get_model().ainvoke(
        classification_prompt,
        config=config,
    )

    # Extract and normalize the category returned by the model
    category_name = extract_response_text(
        response.content
    ).strip().lower()


    # Convert the model response into a known category
    try:
        return ResearchCategory(category_name)
    except ValueError:
        return ResearchCategory.GENERAL


async def detect_product_type_semantically(
    prompt: str,
    llm: BaseLLM,
    config: dict | None = None,
) -> ProductType:
    # Ask the LLM to classify only the product type
    classification_prompt = f"""
Classify the product in the following request into exactly one category:

computer_hardware
general

Use computer_hardware for computer components and peripherals such as
mice, keyboards, monitors, GPUs, CPUs, SSDs, RAM, headsets, webcams,
and similar computer-related hardware.

Request:
{prompt}

Return only the category name.
"""

    # Use the existing primary Jarvis model
    response = await llm.get_model().ainvoke(
        classification_prompt,
        config=config,
    )

    # Extract and normalize the model response
    product_type_name = extract_response_text(
        response.content
    ).strip().lower()

    # Convert the model response into a known product type
    try:
        return ProductType(product_type_name)
    except ValueError:
        return ProductType.GENERAL


async def extract_flight_criteria_semantically(prompt: str, llm: BaseLLM, config: dict | None = None) -> dict:
    extraction_prompt = f"""
Extract the flight search criteria from the request below.

Return ONLY valid JSON with exactly these fields:

{{
    "origin": string or null,
    "destination": string or null,
    "departure_date": string or null,
    "return_date": string or null,
    "trip_type": "one_way" or "round_trip",
    "passengers": integer
}}

Rules:
- Do not invent cities or dates.
- Keep the requested origin and destination.
- Keep dates as written by the user.
- If there is no return date, use null.
- If there is no return date, trip_type must be "one_way".
- If there is a return date, trip_type must be "round_trip".
- If passenger count is not specified, use 1.
- Do not include explanations.
- Do not use Markdown code fences.

Request:
{prompt}
"""

    response = await llm.get_model().ainvoke(
        extraction_prompt,
        config=config
    )

    response_text = extract_response_text(response.content).strip()

    try:
        criteria = json.loads(response_text)

    except (json.JSONDecodeError, TypeError):
        # Keep the original request when structured extraction fails.
        return{
            "raw_request": prompt.strip()
        }

    # Always keep the original request for reference.
    criteria["raw_request"] = prompt.strip()

    return criteria


async def extract_hotel_criteria_semantically(prompt: str, llm: BaseLLM, config: dict | None = None) -> dict:

    extraction_prompt = f"""
Extract the hotel search criteria from the user's request.

Return only valid JSON with these fields:

{{
    "city": string,
    "checkin": "YYYY-MM-DD",
    "checkout": "YYYY-MM-DD",
    "group_adults": integer,
    "no_rooms": integer
}}

Rules:
- Extract only explicitly provided information.
- Keep the city name in the user's language.
- Remove grammatical suffixes from city names.
- Never invent missing information.
- Return an empty JSON object if information is missing.
- Return an empty JSON object for budget restrictions,
  comparisons, price verification, additional filters,
  children, reservations or opening separate tabs.
- Do not include Markdown or explanations.

Request:
{prompt}
"""

    response = await llm.get_model().ainvoke(
        extraction_prompt,
        config=config
    )

    try:
        criteria = json.loads(
            extract_response_text(response.content).strip()
        )

        if not isinstance(criteria, dict):
            return {}

        if not isinstance(criteria.get("city"), str):
            return {}

        if not criteria["city"].strip():
            return {}

        checkin = date.fromisoformat(criteria["checkin"])
        checkout = date.fromisoformat(criteria["checkout"])

        if checkout <= checkin:
            return {}

        for key in ("group_adults", "no_rooms"):
            if type(criteria[key]) is not int or criteria[key] < 1:
                return {}

        return criteria

    except (ValueError, TypeError, KeyError):
        return {}


async def create_comparison_state(
    prompt: str,
    llm: BaseLLM,
    config: dict | None = None,
    source_prompt: str | None = None
) -> ComparisonSetup:
    # Try the fast keyword-based category detection first
    category = detect_research_category(prompt)

    # Use semantic classification only when keywords are not enough
    if category == ResearchCategory.GENERAL:
        category = await detect_category_semantically(
            prompt,
            llm,
            config=config,
        )

    # Product comparisons may need a second level of classification
    product_type = None
    target_product = None

    # Category-specific structured search criteria
    criteria = {}

    if category == ResearchCategory.PRODUCT:
        # Extract a clean product identity once for the whole research.
        target_product = await extract_target_product_semantically(
            prompt,
            llm,
            config=config,
        )

        # Try the fast keyword-based product type detection first
        product_type = detect_product_type(prompt)

        # Use semantic product classification when keywords are not enough
        if product_type == ProductType.GENERAL:
            product_type = await detect_product_type_semantically(
                prompt,
                llm,
                config=config,
            )

    if category == ResearchCategory.FLIGHT:
        criteria = await extract_flight_criteria_semantically(
            prompt,
            llm,
            config=config
        )

    # Use a separate prompt when resolving source clarification
    planning_prompt = source_prompt or prompt

    # Plan sources using the resolved category and product type
    source_selection = plan_source_selection(
        planning_prompt,
        category=category,
        product_type=product_type,
    )

    # Stop before creating research state when
    # the source request needs clarification
    if source_selection.needs_clarification:
        return ComparisonSetup(
            state=None,
            source_selection=source_selection,
        )

    # Purchasable or bookable comparisons should end
    # at a safe pre-commit transaction stage
    requires_staging = False

    extra_request = re.search(
        r"fiyat|bütçe|karşılaştır|kıyasla|en (ucuz|iyi|uygun)|"
        r"sekme|rezervasyon|doğrula|çocuk|[₺€$]|"
        r"\b(tl|try|eur|usd|compare|budget|price|tabs?)\b",
        prompt,
        re.I
    )

    if (
        category == ResearchCategory.HOTEL
        and source_selection.sources == ["Booking"]
        and not extra_request
    ):
        hotel_criteria = await extract_hotel_criteria_semantically(
            prompt,
            llm,
            config=config
        )

        if hotel_criteria:
            criteria["booking_list"] = hotel_criteria

            print("[HotelCriteria]", hotel_criteria)

    # Create the research state only after
    # the source plan is fully resolved
    state = ComparisonState(
        query=prompt,
        category=category.value,
        target_product=target_product,
        criteria=(
            product_criteria(prompt)
            if category == ResearchCategory.PRODUCT
            else criteria
        ),
        planned_sources=source_selection.sources,
        requires_staging=requires_staging,
    )

    return ComparisonSetup(
        state=state,
        source_selection=source_selection,
    )


def product_criteria(prompt: str) -> dict:
    """Keep explicit item counts out of product identity and price ranking."""
    match = re.search(r"\b(\d+)\s*(?:adet|tane|items?|units?|pieces?)\b", prompt, re.I)
    return {"quantity": int(match[1]) if match else 1}
