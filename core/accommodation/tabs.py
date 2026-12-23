"""Open and verify individual Booking tabs only for their owning task."""
import asyncio
import re

from langchain_core.messages import ToolMessage

from .booking import booking_hotel_key, booking_price_rows, is_results_url
from .prompts import TAB_PROMPT


def requested_count(prompt: str) -> int | None:
    m = re.search(
        r"\b(\d+|bir|iki|üç|dört|beş)\s+"
        r"(?:tane\s+)?(?:farklı\s+)?otel(?:i)?\b"
        r".*?\bsekme\w*\s+aç\b",
        prompt,
        re.I | re.S
    )

    if not m:
        return None
    n = m[1].casefold().replace("\u0307", "").replace("ı", "i")

    words = {
        "bir": 1,
        "iki": 2,
        "üç": 3,
        "dört": 4,
        "beş": 5,
    }

    limit = int(n) if n.isdecimal() else words[n]

    return limit if limit > 0 else None


class BookingTabs:
    def __init__(self, browser_manager):
        self.browser_manager = browser_manager
        self.observation_store = browser_manager.observations
        self._hotel_plans = {}

    def _human_verification_pending(self) -> bool:
        return bool(self.browser_manager._waiting_for_human_verification)

    def begin(self, task_id: str, limit: int) -> str:
        oid = self.observation_store.current_observation_id
        obs = self.observation_store.get(oid) if oid else None
        if obs is None or not is_results_url(obs.page_url):
            raise ValueError("Önce Booking arama sonuçlarını açalım.")
        self._hotel_plans[task_id] = {
            "limit": limit,
            "sent": {},
            "attempts": {},
            "lock": asyncio.Lock(),
        }

        return TAB_PROMPT

    def discard(self, task_id: str) -> None:
        self._hotel_plans.pop(task_id, None)

    async def finish(self, task_id: str, content: str) -> str:
        plan = self._hotel_plans.get(task_id)

        if plan is not None and not self._human_verification_pending():
            tabs = await self._sync_hotel_tabs(plan)

            if tabs is None:
                content = (
                    "Son sekme listesini okuyamadım. "
                    "Açılan otel sayısını doğrulayamıyorum."
                )

            elif len(plan["sent"]) != plan["limit"]:
                names = ", ".join(plan["sent"].values()) or "yok"

                content = (
                    f'{plan["limit"]} farklı otel istendi. '
                    f'Yeni sekmede doğrulayabildiğim otel sayısı '
                    f'{len(plan["sent"])}. '
                    f"Doğrulanan oteller — {names}."
                )

        return content

    async def _sync_hotel_tabs(self, plan):
        tabs = await self.browser_manager.booking_tabs()

        if tabs is None:
            return None

        # Verify newly opened hotel tabs
        confirmed = {}

        for index, key in tabs.items():
            attempt = plan["attempts"].get(key)

            if attempt and index not in attempt["before"]:
                confirmed[key] = attempt["name"]

        plan["sent"] = confirmed

        return tabs

    async def guard(self, request, handler):
        ctx = request.runtime.context
        plan = self._hotel_plans.get(getattr(ctx, "task_id", None))

        if plan is None:
            return await handler(request)

        call = request.tool_call
        args = call["args"]
        limit = plan["limit"]

        def note(reason, result=None):
            names = list(plan["sent"].values())

            msg = (
                f"[HotelTabs] {len(names)}/{limit} {reason} "
                f"| Doğrulananlar = {names}"
            )

            print(msg)

            if result is None:
                return ToolMessage(
                    content=msg,
                    tool_call_id=call["id"]
                )

            if not isinstance(result, ToolMessage):
                return result

            body = result.content

            if isinstance(body, str):
                body = msg + "\n" + body
            else:
                body = [{"type": "text", "text": msg}, *body]

            return result.model_copy(update={"content": body})

        if call["name"] == "browser_tabs" and args.get("action") == "new":
            return note("Otel başlığına Ctrl+tıkla.")

        if call["name"] != "browser_click":
            return await handler(request)

        async with plan["lock"]:

            if self._human_verification_pending():
                return note("İnsan doğrulaması bekleniyor. İşlemi durdur.")

            before = await self._sync_hotel_tabs(plan)

            if before is None:
                return note("Sekme listesi okunamadı. Tıklama yapılmadı.")

            if len(plan["sent"]) >= limit:
                return note("Hedefe ulaşıldı. Başka otel açma.")

            oid = self.observation_store.current_observation_id
            obs = self.observation_store.get(oid) if oid else None

            if obs is None or not is_results_url(obs.page_url):
                return note("Booking sonuç sekmesinde güncel snapshot al.")

            ref = (
                str(args.get("target") or "")
                .strip("[]")
                .removeprefix("ref=")
            )

            link = re.search(
                rf'- link "([^"\n]+) Yeni pencerede açılır"'
                rf'[^\n]*\[ref={re.escape(ref)}\][^\n]*\n'
                r'[ \t]*- /url: (https://(?:www\.)?booking\.com/hotel/[^\s]+)',
                obs.page_text,
            )

            if not link or "Control" not in (args.get("modifiers") or []):
                return note(
                    "Güncel snapshot al ve otel başlığına Ctrl+tıkla."
                )

            name, url = link.groups()

            budget = re.search(
                r"\btoplam\b[^\d\n]*(\d+(?:\.\d{3})*)\s*(?:TL|₺)?\s*"
                r"(?:ile|[-–—])\s*(\d+(?:\.\d{3})*)\s*(?:TL\b|₺)",
                ctx.user_message, re.I
            )

            if budget:
                low, high = sorted(
                    int(v.replace(".", ""))
                    for v in budget.groups()
                )

                price = re.search(
                    rf"\[ref={re.escape(ref)}\].*vergi dahil toplam (\d+) TL\b",
                    booking_price_rows(obs.page_text)
                )

                if not price:
                    return note(
                        "Toplam fiyat okunamadı. "
                        "Otel fiyatlarını tekrar kontrol et."
                    )

                if not low <= int(price[1]) <= high:
                    return note(
                        f"{name} bütçe dışında ({price[1]} TL). "
                        "Başka otel seç."
                    )

            key = booking_hotel_key(url)

            if not key or key in before.values():
                return note(
                    "Bağlantı geçersiz veya otel zaten açık. Başka otel seç."
                )

            attempt = plan["attempts"].setdefault(
                key,
                {
                    "name": name,
                    "before": set(before),
                    "count": 0
                }
            )

            if attempt.get("missing_ref") == ref:
                return note(
                    "Bu bağlantı bulunamadı. "
                    "Başka bir uygun otel seç."
                )

            if attempt["count"] >= 2:
                return note(
                    "Bu otel iki kez denendi. Başka uygun otel seç."
                )

            attempt["count"] += 1

            result = await handler(request)

            if self._human_verification_pending():
                return result

            error = f"Ref {ref} not found in the current page snapshot"

            if error in str(getattr(result, "content", "")):
                attempt["missing_ref"] = ref

                return note(
                    f"{name} için {ref} bulunamadı. "
                    "Otel fiyatlarını yenile. "
                    "Yalnızca yeni bir ref ile dene "
                    "veya başka uygun otel seç.",
                    result
                )

            for delay in (0, 0.2, 0.4, 0.8):

                if delay:
                    await asyncio.sleep(delay)

                if await self._sync_hotel_tabs(plan) is None:
                    return note(
                        "Sekme listesi okunamadı. "
                        "Sonucu doğrulamadan tekrar tıklama.",
                        result
                    )

                if key in plan["sent"]:
                    return note(
                        f"Yeni sekme doğrulandı — {name}",
                        result
                    )

            if attempt["count"] < 2:
                return note(
                    f"{name} doğrulanamadı. "
                    "Güncel snapshot alıp bir kez daha dene.",
                    result
                )

            return note(
                f"{name} doğrulanamadı. Başka uygun otel seç.",
                result
            )
