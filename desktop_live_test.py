"""Jarvis için bağımsız Windows masaüstü deneyi.

main.py'nin yanında, etkin sanal ortamda çalıştırın.
    python desktop_live_test.py
    python desktop_live_test.py --no-click

Yalnızca bu çalışmada oluşturulan boş klasör hedeflenir.
Ekran görüntüleri kaydedilmez, dışarı gönderilmez.
"""

from __future__ import annotations

import argparse
import ctypes as ct
from ctypes import wintypes as wt
import os
from pathlib import Path
import queue
import secrets
import statistics
import subprocess
import sys
import threading
from time import perf_counter, sleep


# Windows UI Automation bağlantısı
PS = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

function Reply([string]$text) {
    [Console]::Out.WriteLine(('JV|' + $text))
    [Console]::Out.Flush()
}

try {
    Add-Type -AssemblyName WindowsBase
    Add-Type -AssemblyName UIAutomationTypes
    Add-Type -AssemblyName UIAutomationClient

    $shell = New-Object -ComObject Shell.Application
    $name = [IO.Path]::GetFileName($env:JV_TARGET)

    $h = [IntPtr]::new([long]$env:JV_VIEW)

    $view = [System.Windows.Automation.AutomationElement]::FromHandle($h)

    $scope = [System.Windows.Automation.TreeScope]::Descendants

    $item = [System.Windows.Automation.PropertyCondition]::new(
        [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
        [System.Windows.Automation.ControlType]::ListItem
    )

    $byName = [System.Windows.Automation.PropertyCondition]::new(
        [System.Windows.Automation.AutomationElement]::NameProperty,
        $name
    )

    $one = [System.Windows.Automation.AndCondition]::new(
        $item,
        $byName
    )

    $req = [System.Windows.Automation.CacheRequest]::new()

    $req.Add(
        [System.Windows.Automation.AutomationElement]::NameProperty
    )

    $req.Add(
        [System.Windows.Automation.AutomationElement]::BoundingRectangleProperty
    )

    $req.TreeScope = [System.Windows.Automation.TreeScope]::Element

    $walk = [System.Windows.Automation.TreeWalker]::RawViewWalker

    Reply ('READY|' + [int][bool]($shell.GetSetting(0x80)))

    while ($null -ne ($line = [Console]::In.ReadLine())) {

        $parts = $line.Split('|')
        $cmd = $parts[0]

        if ($cmd -eq 'QUIT') {
            break
        }

        if ($cmd -eq 'OPEN') {

            $found = $false

            foreach ($win in $shell.Windows()) {
                try {
                    if ($win.Document.Folder.Self.Path -ieq $env:JV_TARGET) {
                        $found = $true
                        break
                    }
                } catch {
                    continue
                }
            }

            Reply ([string][int]$found)
            continue
        }

        if ($cmd -eq 'HIT') {

            $p = [System.Windows.Point]::new(
                [double]$parts[1],
                [double]$parts[2]
            )

            $node = [System.Windows.Automation.AutomationElement]::FromPoint($p)

            $found = $false

            for ($i=0; $i -lt 6 -and $null -ne $node; $i++) {

                if (
                    $node.Current.ControlType -eq
                    [System.Windows.Automation.ControlType]::ListItem -and
                    $node.Current.Name -ceq $name
                ) {
                    $found = $true
                    break
                }

                $node = $walk.GetParent($node)
            }

            Reply ([string][int]$found)
            continue
        }

        if ($cmd -eq 'ONE') {
            $filter = $one
        }
        elseif ($cmd -eq 'ALL') {
            $filter = $item
        }
        else {
            throw 'Unknown request'
        }

        $token = $req.Activate()

        try {
            $nodes = $view.FindAll($scope, $filter)
        }
        finally {
            $token.Dispose()
        }

        $n = 0

        foreach ($node in $nodes) {

            if ($node.Cached.Name -ceq $name) {

                $n++
                $rect = $node.Cached.BoundingRectangle
            }
        }

        if (
            $n -ne 1 -or
            $rect.IsEmpty -or
            $rect.Width -lt 4 -or
            $rect.Height -lt 4
        ) {
            Reply 'MISS'
            continue
        }

        $x = [int][math]::Round(
            $rect.Left + $rect.Width / 2
        )

        $y = [int][math]::Round(
            $rect.Top + $rect.Height / 3
        )

        Reply (@($x, $y, $nodes.Count) -join '|')
    }

} catch {

    Reply ('ERROR|' + $_.Exception.Message.Replace([char]10, [char]32))
    exit 1
}
"""


class Desktop:
    """Windows masaüstünün gerçek simge listesi üzerinde çalışır."""

    def __init__(self):

        self.user = u = ct.WinDLL(
            "user32",
            use_last_error=True
        )

        try:
            if not u.SetProcessDpiAwarenessContext(ct.c_void_p(-4)):
                u.SetProcessDPIAware()

        except AttributeError:
            u.SetProcessDPIAware()

        u.FindWindowExW.argtypes = [
            wt.HWND,
            wt.HWND,
            wt.LPCWSTR,
            wt.LPCWSTR
        ]

        u.FindWindowExW.restype = wt.HWND

        u.WindowFromPoint.argtypes = [wt.POINT]
        u.WindowFromPoint.restype = wt.HWND

        u.GetAsyncKeyState.argtypes = [ct.c_int]
        u.GetAsyncKeyState.restype = ct.c_short

        u.IsWindowVisible.argtypes = [wt.HWND]
        u.IsWindowVisible.restype = wt.BOOL

        u.GetCursorPos.argtypes = [ct.POINTER(wt.POINT)]
        u.GetCursorPos.restype = wt.BOOL

        self.width = u.GetSystemMetrics(0)
        self.height = u.GetSystemMetrics(1)

        self.hwnd = self.icon_view()


    def icon_view(self):

        find = self.user.FindWindowExW

        for cls in ("Progman", "WorkerW"):

            host = None

            while True:

                host = find(None, host, cls, None)

                if not host:
                    break

                parents = [host]
                child = None

                while True:

                    child = find(
                        host,
                        child,
                        "WorkerW",
                        None
                    )

                    if not child:
                        break

                    parents.append(child)

                for parent in parents:

                    view = find(
                        parent,
                        None,
                        "SHELLDLL_DefView",
                        None
                    )

                    if view:

                        icons = find(
                            view,
                            None,
                            "SysListView32",
                            None
                        )

                        if icons:
                            return icons

        raise RuntimeError(
            "Windows masaüstü simge listesine ulaşılamadı."
        )


    def check(self, point, *, at_cursor=False):

        x, y = point

        if not (
            0 < x < self.width - 1
            and 0 < y < self.height - 1
        ):
            raise RuntimeError(
                "Deneme klasörü ana monitörde görünmüyor."
            )

        if not self.user.IsWindowVisible(self.hwnd):
            raise RuntimeError(
                "Windows masaüstü simgeleri gizli."
            )

        if self.user.WindowFromPoint(wt.POINT(x, y)) != self.hwnd:
            raise RuntimeError(
                "Simgenin üstünde başka bir pencere var. "
                "Win+D ile masaüstünü gösterin."
            )

        if any(
            self.user.GetAsyncKeyState(k) & 0x8000
            for k in (1, 2, 16, 17, 18, 27, 91, 92)
        ):
            raise RuntimeError(
                "Bir fare düğmesi, Esc veya değiştirici tuş basılı."
            )

        if at_cursor:

            pos = wt.POINT()

            if (
                not self.user.GetCursorPos(ct.byref(pos))
                or (pos.x, pos.y) != point
            ):
                raise RuntimeError(
                    "Fare hedefin dışına çıktı."
                )


def desktop_directory():

    buf = ct.create_unicode_buffer(260)

    result = ct.WinDLL("shell32").SHGetFolderPathW(
        None,
        0x10,
        None,
        0,
        buf
    )

    if (
        result != 0
        or not buf.value
        or not Path(buf.value).is_dir()
    ):
        raise RuntimeError(
            "Windows masaüstü klasörü bulunamadı."
        )

    return Path(buf.value)


class WindowsUI:

    def __init__(self, target, hwnd):

        self.messages = queue.Queue()

        exe = (
            Path(os.environ["SystemRoot"])
            / "System32/WindowsPowerShell/v1.0/powershell.exe"
        )

        self.proc = subprocess.Popen(
            [
                str(exe),
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-STA",
                "-Command",
                PS
            ],

            env=dict(
                os.environ,
                JV_VIEW=str(hwnd),
                JV_TARGET=str(target)
            ),

            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,

            encoding="utf-8",
            errors="replace",

            creationflags=subprocess.CREATE_NO_WINDOW,
        )

        threading.Thread(
            target=self._read,
            daemon=True
        ).start()


    def _read(self):

        other = ""

        try:

            for line in self.proc.stdout:

                if line.startswith("JV|"):
                    self.messages.put(line[3:].strip())

                elif line.strip() and not other:
                    other = line.strip()[:180]

        finally:

            self.messages.put(
                "ERROR|" + (
                    other or
                    "Windows UI Automation bağlantısı kapandı."
                )
            )


    def ask(self, request=None):

        if request is not None:

            self.proc.stdin.write(request + "\n")
            self.proc.stdin.flush()

        try:

            line = self.messages.get(
                timeout=15 if request is None else 6
            )

        except queue.Empty as exc:

            raise RuntimeError(
                "Windows yanıt vermedi, test durduruldu."
            ) from exc

        if line.startswith("ERROR|"):
            raise RuntimeError(line[6:])

        return line


    def find(self, mode):

        line = self.ask(mode)

        if line == "MISS":
            raise RuntimeError(
                "Tek bir görünür test simgesi bulunamadı. "
                "Masaüstü simgelerini kontrol edin."
            )

        x, y, count = map(int, line.split("|"))

        return (x, y), count


    def hit(self, point):

        return self.ask(
            f"HIT|{point[0]}|{point[1]}"
        ) == "1"


    def close(self):

        try:

            self.proc.stdin.close()
            self.proc.wait(timeout=1)

        except (OSError, subprocess.TimeoutExpired):

            self.proc.terminate()
            self.proc.wait(timeout=3)


def ms(seconds):

    return 1000 * seconds


def benchmark(desktop, ui, capture, rounds=6):

    values = {
        "ONE": [],
        "ALL": [],
        "RGB": []
    }

    reference = None

    def sample(method):

        nonlocal reference

        start = perf_counter()

        # Ekran görüntüsü alma testi
        if method == "RGB":

            image = capture.capture_region(
                0,
                0,
                desktop.width,
                desktop.height
            )

            elapsed = ms(perf_counter() - start)

            image.close()

            return elapsed

        # Windows UI Automation testi
        pos, count = ui.find(method)

        elapsed = ms(perf_counter() - start)

        if reference is None:
            reference = pos

        if pos != reference or count < 1:
            raise RuntimeError(
                "Ölçümler aynı noktayı göstermedi."
            )

        return elapsed


    # İlk yükleme ve ısınma ortalamaya dahil edilmez
    for key in values:
        sample(key)

    desktop.check(reference)

    if not ui.hit(reference):
        raise RuntimeError(
            "Deneme simgesi tıklama noktasında doğrulanamadı."
        )

    print("\nTur      UIA hedef        UIA liste       Ham görüntü")

    # Performans ölçümleri
    for i in range(rounds):

        keys = (
            ("ONE", "ALL", "RGB")
            if i % 2 == 0
            else ("RGB", "ALL", "ONE")
        )

        for key in keys:

            values[key].append(sample(key))

        print(
            f"{i+1:>3} "
            + "".join(
                f"{d[-1]:>12.1f} ms"
                for d in values.values()
            )
        )

    # Ortalama ve medyan hesaplamaları
    for label, fn in [
        ("Ort", statistics.mean),
        ("Med", statistics.median)
    ]:

        print(
            label + " "
            + "".join(
                f"{fn(d):>12.1f} ms"
                for d in values.values()
            )
        )

    direct = statistics.median(values["ONE"])
    full = statistics.median(values["ALL"])

    if max(direct, full) > 0:

        if abs(direct - full) / max(direct, full) < 0.05:

            print(
                "İki UIA medyanının farkı yüzde 5'in altında."
            )

        else:

            faster = (
                "UIA hedef"
                if direct < full
                else "UIA liste"
            )

            diff = abs(direct - full)

            print(
                f"Bu testte {faster} medyanı "
                f"{diff:.1f} ms daha düşük."
            )

    print(
        "UIA liste, simgelerin ad ve konumlarını "
        "topluca alır ve hedefi bulur."
    )

    print(
        "Ham görüntü sütunu yalnızca ekran yakalamayı ölçer. "
        "Hedef araması içermez."
    )

    return reference


def same_folder(path, original):

    try:

        return (
            not path.is_symlink()
            and not getattr(
                path,
                "is_junction",
                lambda: False
            )()
            and path.is_dir()
            and os.path.samestat(original, path.stat())
        )

    except OSError:

        return False


def open_target(
    desktop,
    ui,
    controls,
    point,
    path,
    original
):

    if ui.ask("OPEN") != "0":

        raise RuntimeError(
            "Deneme klasörü zaten açık. "
            "Tıklama iptal edildi."
        )


    def verify(at_cursor):

        if (
            not same_folder(path, original)
            or any(path.iterdir())
        ):
            raise RuntimeError(
                "Deneme klasörü değiştirilmiş."
            )

        if (
            ui.find("ONE")[0] != point
            or not ui.hit(point)
        ):
            raise RuntimeError(
                "Hedef değişti veya üzeri kapandı."
            )

        desktop.check(
            point,
            at_cursor=at_cursor
        )


    started = threading.Event()
    stop = threading.Event()

    detected = []
    errors = []


    def wait_for_folder():

        started.wait()

        deadline = perf_counter() + 10

        try:

            while (
                not stop.is_set()
                and perf_counter() < deadline
            ):

                if ui.ask("OPEN") == "1":

                    detected.append(perf_counter())

                    return

                stop.wait(0.025)

        except Exception as exc:

            errors.append(exc)


    monitor = threading.Thread(
        target=wait_for_folder,
        daemon=True
    )

    monitor.start()

    try:

        begin = perf_counter()

        # Hedefi doğrula
        verify(False)

        # Fare hareketini ölç
        move = perf_counter()

        controls.move_mouse(*point)

        moved = perf_counter()

        # Tıklamadan önce tekrar doğrula
        verify(True)

        # Çift tıklamayı ölç
        click = perf_counter()

        started.set()

        controls.double_click(*point)

        returned = perf_counter()

        monitor.join(timeout=17)

    finally:

        stop.set()
        started.set()

        monitor.join(timeout=1)

    print(
        f"\nHedefi bulma ve iki kontrol   "
        f"{ms(move-begin+click-moved):8.1f} ms"
    )

    print(
        f"Jarvis fare hareketi          "
        f"{ms(moved-move):8.1f} ms"
    )

    print(
        f"Jarvis çift tıklama çağrısı   "
        f"{ms(returned-click):8.1f} ms"
    )

    if errors:
        raise errors[0]

    if not detected:

        raise RuntimeError(
            "Gezgin'de doğru klasör yolu doğrulanamadı. "
            "İkinci kez tıklanmadı."
        )

    print(
        f"Tıklama başlangıcı - Gezgin   "
        f"{ms(detected[0]-click):8.1f} ms"
    )

    print(
        f"Hedef arama - Gezgin          "
        f"{ms(detected[0]-begin):8.1f} ms"
    )

    print(
        f"İşlemin tamamı                "
        f"{ms(max(detected[0],returned)-begin):8.1f} ms"
    )

    print(
        "Açılış kontrolü çift tıklama ile örtüşür. "
        "Bu iki süreyi toplamayın."
    )

    print(
        "[OK] Deneme klasörünün tam yolu "
        "Dosya Gezgini'nde doğrulandı."
    )


def load_jarvis():

    for folder in (
        Path(__file__).resolve().parent,
        Path.cwd()
    ):

        if (
            (folder / "core/tools/desktop_control.py").is_file()
            and
            (folder / "core/tools/screen_capture.py").is_file()
        ):

            sys.path.insert(0, str(folder))
            break

    else:

        raise RuntimeError(
            "Bu dosyayı Jarvis klasöründe "
            "main.py yanına koyun."
        )

    from core.tools import desktop_control
    from core.tools.screen_capture import ScreenCapture

    return desktop_control, ScreenCapture()


def run(click_enabled):

    desktop = Desktop()

    controls, capture = load_jarvis()

    target = desktop_directory() / (
        "JV-" + secrets.token_hex(4)
    )

    target.mkdir(exist_ok=False)

    original = target.stat()

    ui = None
    attempting = False

    try:

        print(
            "Deneme için oluşturulan boş masaüstü klasörü:",
            target.name,
            flush=True
        )

        t = perf_counter()

        ui = WindowsUI(target, desktop.hwnd)

        ready = ui.ask()

        if ready not in ("READY|0", "READY|1"):

            raise RuntimeError(
                "Windows UI Automation başlatılamadı."
            )

        if click_enabled and ready != "READY|1":

            raise RuntimeError(
                "Windows tek tık modunda. "
                "Yalnız ölçüm için --no-click kullanın."
            )

        print(
            f"Windows yardımcısının tek seferlik açılışı "
            f"{ms(perf_counter()-t):.0f} ms."
        )

        print(
            "Fare hareket edecek ve yalnızca "
            "deneme klasörüne çift tıklanacak."
            if click_enabled
            else
            "Yalnızca ölçüm yapılacak. Fare hareket etmeyecek."
        )

        input(
            "Hazırsanız Enter'a basın, ardından "
            "8 saniye içinde Win+D ile masaüstünü gösterin. "
        )

        print(
            "Şimdi Win+D. Fareyi sabit tutun. "
            "İptal için Esc tuşunu basılı tutun.",
            flush=True
        )

        for _ in range(80):

            if desktop.user.GetAsyncKeyState(27) & 0x8000:

                raise RuntimeError(
                    "Esc ile iptal edildi."
                )

            sleep(0.1)

        # Performans testini başlat
        point = benchmark(
            desktop,
            ui,
            capture
        )

        # Gerçek fare hareketi ve çift tıklama
        if click_enabled:

            attempting = True

            open_target(
                desktop,
                ui,
                controls,
                point,
                target,
                original
            )

    finally:

        if ui is not None:
            ui.close()

        if attempting:

            try:

                input(
                    "\nTest klasörü açıldıysa kapatın. "
                    "Alt+Tab ile terminale dönüp Enter'a basın. "
                )

            except (EOFError, KeyboardInterrupt):
                pass

        if same_folder(target, original):

            try:

                target.rmdir()

                print(
                    "Boş deneme klasörü kaldırıldı."
                )

            except OSError:

                print(
                    "Klasör açık veya dolu olduğu için "
                    "yerinde bırakıldı:",
                    target.name
                )


def main():

    parser = argparse.ArgumentParser(
        description="Jarvis masaüstü hız testi"
    )

    parser.add_argument(
        "--no-click",
        action="store_true",
        help="Yalnızca ölçüm yap"
    )

    args = parser.parse_args()

    if sys.platform != "win32":

        print(
            "Bu test Windows masaüstünde çalışır."
        )

        return 1

    try:

        run(not args.no_click)

    except KeyboardInterrupt:

        print("Kullanıcı testi durdurdu.")

        return 1

    except Exception as exc:

        print(
            f"[DURDU] {type(exc).__name__} - {exc}"
        )

        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())