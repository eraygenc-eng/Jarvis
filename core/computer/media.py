"""Control the player that Windows shows in its own media controls."""
import json

from core.computer.shell import run_powershell


_ACTIONS = {
    "play": "TryPlayAsync", "pause": "TryPauseAsync", "toggle": "TryTogglePlayPauseAsync",
    "next": "TrySkipNextAsync", "previous": "TrySkipPreviousAsync",
}

# Windows PowerShell can use WinRT, so no extra package is needed.
_SCRIPT = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask=([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-Result($operation,$type) {
    $task=$asTask.MakeGenericMethod($type).Invoke($null,@($operation))
    if (-not $task.Wait(5000)) { throw 'The player did not answer.' }
    $task.Result
}
$type=[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime]
$properties=[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties,Windows.Media.Control,ContentType=WindowsRuntime]
$session=(Wait-Result ($type::RequestAsync()) $type).GetCurrentSession()
if ($null -eq $session) { '{"player":null}'; exit 0 }
$accepted=$null
$method='__METHOD__'
if ($method) {
    $accepted=Wait-Result ($session.$method()) ([bool])
    Start-Sleep -Milliseconds 600
}
$media=Wait-Result ($session.TryGetMediaPropertiesAsync()) $properties
@{ player=$session.SourceAppUserModelId; status="$($session.GetPlaybackInfo().PlaybackStatus)"
   title=$media.Title; artist=$media.Artist; album=$media.AlbumTitle; accepted=$accepted
} | ConvertTo-Json -Compress
"""


def _run(method: str) -> dict:
    result = run_powershell(_SCRIPT.replace("__METHOD__", method), timeout=15)
    if not result["success"]:
        raise ValueError(f"The media player could not be reached. {result.get('errors') or result.get('error')}")
    state = json.loads(result["output"])
    if state["player"] is None:
        raise ValueError("No media player is open.")
    # "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify" -> "Spotify"
    state["player"] = state["player"].rsplit("!", 1)[-1].removesuffix(".exe")
    return state


def now_playing() -> dict:
    state = _run("")
    del state["accepted"]
    return state


def control(action: str) -> dict:
    state = _run(_ACTIONS[action])
    state["success"] = bool(state.pop("accepted"))
    return state
