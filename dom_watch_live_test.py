import asyncio
import sys
from time import perf_counter

from core.tools.browser import BrowserManager
from core.tools.dom_watch import read_dom_state, compare_dom_states


async def main():
    browser = BrowserManager()

    try:
        await browser.start()
        session = browser.session

        async def call(name, **args):
            result = await session.call_tool(name, arguments=args)

            if result.isError:
                raise RuntimeError(f"{name}: {result.content}")

        async def check(previous, expected):
            current = await read_dom_state(session)
            status = compare_dom_states(previous, current)

            print(f"[DOM] {status} | {current}")

            if status != expected:
                raise RuntimeError(
                    f"Beklenen {expected}, gelen {status}"
                )

            return current

        # Test 1 - İlk DOM okuması
        await call("browser_navigate", url="about:blank")

        first = await read_dom_state(session)
        print(f"[DOM] İlk okuma | {first}")

        if first is None:
            raise RuntimeError("İlk DOM okuması başarısız.")

        # Test 2 - Değişiklik olmayan sayfa
        stable = await check(first, "unchanged")

        # Test 3 - Gecikmeli DOM değişikliği
        await call("browser_evaluate", function="""async () => {
            if (location.href !== "about:blank") {
                throw new Error("Test sayfası açık değil");
            }

            await new Promise(resolve => setTimeout(resolve, 500));
            document.body.append("Otel sonuçları yüklendi");

            return true;
        }""")

        changed = await check(stable, "dom_changed")

        # Test 4 - Yeni sayfa belgesi
        await call("browser_navigate", url="about:blank")

        await check(changed, "page_changed")

        print("[DOM] Test başarılı.")

        if "--booking" in sys.argv:
            await call("browser_navigate", url="https://www.booking.com/")

            await asyncio.to_thread(
                input, "Sayfa hazırsa Enter'a bas ve tarayıcıya dokunma. "
            )

            previous = await read_dom_state(session)
            print("[Başlangıç]", previous)

            for i in range(1, 6):
                t0 = perf_counter()

                await call("browser_evaluate", function="() => 1")

                t1 = perf_counter()

                current = await read_dom_state(session)

                t2 = perf_counter()

                if current is None:
                    raise RuntimeError("DOM okunamadı.")

                await call("browser_snapshot")

                t3 = perf_counter()

                print(
                    f"[{i}] Basit JS={(t1-t0)*1000:.0f} ms | "
                    f"DOM={(t2-t1)*1000:.0f} ms | "
                    f"Snapshot={(t3-t2)*1000:.0f} ms | "
                    f"{compare_dom_states(previous, current)}"
                )

                previous = current

            await asyncio.to_thread(
                input, "Şimdi tarih takvimini aç, açık bırak ve Enter'a bas. "
            )

            current = await read_dom_state(session)

            print("[Takvim]", compare_dom_states(previous, current), current)

    finally:
        await browser.stop()


if __name__ == "__main__":
    asyncio.run(main())