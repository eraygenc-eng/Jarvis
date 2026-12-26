"""Speaker, microphone and per-application volume through Windows Core Audio."""
from contextlib import contextmanager
from ctypes import HRESULT, POINTER, byref, c_float, c_int, c_void_p
from ctypes.wintypes import BOOL, DWORD, LPCWSTR, LPWSTR

import comtypes
from comtypes import COMMETHOD, GUID, IUnknown

from core.tools.app_names import all_names, process_name, simplify
from core.tools.close_application import _process_table


SPEAKER, MICROPHONE = 0, 1
_CONSOLE = 0
_CLSCTX_ALL = 23
_EXPIRED = 2


def _method(name, *arguments):
    return COMMETHOD([], HRESULT, name, *arguments)


def _in(kind, name):
    return (["in"], kind, name)


def _out(kind, name):
    return (["out"], POINTER(kind), name)


# COM finds methods by position, so unused ones must stay in the lists.
class _EndpointVolume(IUnknown):
    _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
    _methods_ = [
        _method("RegisterControlChangeNotify", _in(c_void_p, "notify")),
        _method("UnregisterControlChangeNotify", _in(c_void_p, "notify")),
        _method("GetChannelCount", _out(DWORD, "count")),
        _method("SetMasterVolumeLevel", _in(c_float, "db"), _in(c_void_p, "event")),
        _method("SetMasterVolumeLevelScalar", _in(c_float, "level"), _in(c_void_p, "event")),
        _method("GetMasterVolumeLevel", _out(c_float, "db")),
        _method("GetMasterVolumeLevelScalar", _out(c_float, "level")),
        _method("SetChannelVolumeLevel", _in(DWORD, "channel"), _in(c_float, "db"), _in(c_void_p, "event")),
        _method("SetChannelVolumeLevelScalar", _in(DWORD, "channel"), _in(c_float, "level"), _in(c_void_p, "event")),
        _method("GetChannelVolumeLevel", _in(DWORD, "channel"), _out(c_float, "db")),
        _method("GetChannelVolumeLevelScalar", _in(DWORD, "channel"), _out(c_float, "level")),
        _method("SetMute", _in(BOOL, "muted"), _in(c_void_p, "event")),
        _method("GetMute", _out(BOOL, "muted")),
    ]


class _SimpleVolume(IUnknown):
    _iid_ = GUID("{87CE5498-68D6-44E5-9215-6DA47EF883D8}")
    _methods_ = [
        _method("SetMasterVolume", _in(c_float, "level"), _in(c_void_p, "event")),
        _method("GetMasterVolume", _out(c_float, "level")),
        _method("SetMute", _in(BOOL, "muted"), _in(c_void_p, "event")),
        _method("GetMute", _out(BOOL, "muted")),
    ]


class _SessionControl(IUnknown):
    _iid_ = GUID("{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}")
    _methods_ = [
        _method("GetState", _out(c_int, "state")),
        _method("GetDisplayName", _out(LPWSTR, "name")),
        _method("SetDisplayName", _in(LPCWSTR, "name"), _in(c_void_p, "event")),
        _method("GetIconPath", _out(LPWSTR, "path")),
        _method("SetIconPath", _in(LPCWSTR, "path"), _in(c_void_p, "event")),
        _method("GetGroupingParam", _out(GUID, "group")),
        _method("SetGroupingParam", _in(c_void_p, "group"), _in(c_void_p, "event")),
        _method("RegisterAudioSessionNotification", _in(c_void_p, "notify")),
        _method("UnregisterAudioSessionNotification", _in(c_void_p, "notify")),
        _method("GetSessionIdentifier", _out(LPWSTR, "name")),
        _method("GetSessionInstanceIdentifier", _out(LPWSTR, "name")),
        _method("GetProcessId", _out(DWORD, "pid")),
    ]


class _SessionList(IUnknown):
    _iid_ = GUID("{E2F5BB11-0570-40CA-ACDD-3AA01277DEE8}")
    _methods_ = [
        _method("GetCount", _out(c_int, "count")),
        _method("GetSession", _in(c_int, "index"), _out(POINTER(IUnknown), "session")),
    ]


class _SessionManager(IUnknown):
    _iid_ = GUID("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}")
    _methods_ = [
        _method("GetAudioSessionControl", _in(c_void_p, "id"), _in(DWORD, "flags"), _out(POINTER(IUnknown), "control")),
        _method("GetSimpleAudioVolume", _in(c_void_p, "id"), _in(DWORD, "flags"), _out(POINTER(IUnknown), "volume")),
        _method("GetSessionEnumerator", _out(POINTER(_SessionList), "sessions")),
    ]


class _Device(IUnknown):
    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = [
        _method("Activate", _in(POINTER(GUID), "iid"), _in(DWORD, "context"), _in(c_void_p, "parameters"), _out(POINTER(IUnknown), "interface")),
    ]


class _DeviceEnumerator(IUnknown):
    _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _methods_ = [
        _method("EnumAudioEndpoints", _in(c_int, "flow"), _in(DWORD, "mask"), _out(POINTER(IUnknown), "devices")),
        _method("GetDefaultAudioEndpoint", _in(c_int, "flow"), _in(c_int, "role"), _out(POINTER(_Device), "device")),
    ]


_DEVICES = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")


@contextmanager
def _com():
    # Tools run in worker threads, and each thread needs its own COM setup.
    comtypes.CoInitialize()
    try:
        yield
    finally:
        comtypes.CoUninitialize()


def _activate(flow, interface):
    devices = comtypes.CoCreateInstance(_DEVICES, _DeviceEnumerator)
    try:
        device = devices.GetDefaultAudioEndpoint(flow, _CONSOLE)
    except comtypes.COMError as error:
        name = "microphone" if flow == MICROPHONE else "speaker"
        raise ValueError(f"Windows has no active {name}.") from error
    return device.Activate(byref(interface._iid_), _CLSCTX_ALL, None).QueryInterface(interface)


def _percent(level: float) -> int:
    return round(level * 100)


def _sessions() -> list[tuple[str, object]]:
    """Return (program name, volume control) of every program that plays sound."""
    sessions = _activate(SPEAKER, _SessionManager).GetSessionEnumerator()
    processes = _process_table()
    found = []
    for index in range(sessions.GetCount()):
        session = sessions.GetSession(index)
        control = session.QueryInterface(_SessionControl)
        process = processes.get(control.GetProcessId())
        if process is None or not control.GetProcessId() or control.GetState() == _EXPIRED:
            continue
        found.append((process[1].removesuffix(".exe"), session.QueryInterface(_SimpleVolume)))
    return found


def _app_sessions(application: str):
    names = {simplify(name) for name in all_names(application)}
    process = process_name(application)
    if process:
        names.add(simplify(process.removesuffix(".exe")))
    sessions = _sessions()
    exact = [s for s in sessions if simplify(s[0]) in names]
    matches = exact or [
        s for s in sessions
        if any(len(name) > 2 and name in simplify(s[0]) for name in names)
    ]
    if not matches:
        running = ", ".join(sorted({name for name, _ in sessions})) or "none"
        raise ValueError(f"{application} plays no sound now. Programs with sound: {running}.")
    return matches


def _state(volume, simple=False) -> dict:
    level = volume.GetMasterVolume() if simple else volume.GetMasterVolumeLevelScalar()
    return {"volume": _percent(level), "muted": bool(volume.GetMute())}


def read_volume() -> dict:
    with _com():
        return _read_volume()


def _read_volume() -> dict:
    result = {"speaker": _state(_activate(SPEAKER, _EndpointVolume))}
    try:
        result["microphone"] = _state(_activate(MICROPHONE, _EndpointVolume))
    except ValueError:
        result["microphone"] = None
    # One program can have several sessions
    result["applications"] = {name: _state(volume, True) for name, volume in _sessions()}
    return result


def set_volume(level: int | None = None, change: int | None = None, application: str = "") -> dict:
    """Set an exact level, or change the present one, in percent."""
    if (level is None) == (change is None):
        raise ValueError("Give either level or change.")
    with _com():
        return _set_volume(level, change, application.strip())


def _set_volume(level, change, application) -> dict:
    def target(now: float) -> float:
        wanted = level if level is not None else _percent(now) + change
        return min(100, max(0, wanted)) / 100

    if application:
        for name, volume in _app_sessions(application):
            volume.SetMasterVolume(target(volume.GetMasterVolume()), None)
        return {"application": name, **_state(volume, True)}

    volume = _activate(SPEAKER, _EndpointVolume)
    volume.SetMasterVolumeLevelScalar(target(volume.GetMasterVolumeLevelScalar()), None)
    return {"speaker": _state(volume)}


def set_mute(muted: bool, target: str = "speaker") -> dict:
    """The target is "speaker", "microphone" or the name of a program."""
    with _com():
        return _set_mute(muted, target.strip())


def _set_mute(muted, target) -> dict:
    if target in {"speaker", "microphone"}:
        volume = _activate(MICROPHONE if target == "microphone" else SPEAKER, _EndpointVolume)
        volume.SetMute(muted, None)
        return {target: _state(volume)}
    for name, volume in _app_sessions(target):
        volume.SetMute(muted, None)
    return {"application": name, **_state(volume, True)}
