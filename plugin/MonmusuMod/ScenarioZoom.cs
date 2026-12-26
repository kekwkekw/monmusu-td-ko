using Il2CppInterop.Runtime;
using UnityEngine;
using UnityEngine.Events;
using UnityEngine.EventSystems;
using Utage;

namespace MonmusuMod;

// AdvScene renders its graphic layers with SpriteCamera. The UI, including
// the backlog and choices, has its own camera and must keep its hit boxes.
internal static class ScenarioZoom
{
    internal static bool Ready { get; set; }
    static UtageScenarioMain? owner;
    static Camera? camera;
    static float zoom = 1, panX, panY;
    static bool applied;
    static float baseSize, drawnSize;
    static Vector3 basePosition, drawnPosition;

    static EventTrigger? inputArea;
    static EventTrigger.Entry? background, drag, release;
    static EventTrigger.TriggerEvent? native, routed;
    static int? pointerId;
    static int pressFrame = -1;
    static bool moved;
    static float startX, startY, startPanX, startPanY;

    public static void Bind(UtageScenarioMain view)
    {
        if (!Ready || view.gameObject.scene.name != "AdvScene" || view.m_engine == null) return;
        if (view == owner && camera != null) return;
        Reset();
        owner = view;
        var cameras = view.m_engine.CameraManager;
        var sprite = cameras == null ? null : cameras.transform.Find("SpriteCamera/SpriteCamera");
        camera = sprite?.GetComponent(Il2CppType.Of<Camera>())?.TryCast<Camera>();
        var area = view.m_engine.UiManager.transform.Find("InputManager");
        inputArea = area?.GetComponent(Il2CppType.Of<EventTrigger>())?.TryCast<EventTrigger>();
        var events = inputArea?.triggers;
        background = null;
        if (events != null)
            for (int i = 0; i < events.Count; i++)
                if (events[i].eventID == EventTriggerType.PointerDown) { background = events[i]; break; }
        if (camera == null)
            Plugin.Instance.Log.LogWarning("MM_ZOOM_UNAVAILABLE: AdvScene SpriteCamera not found");
        else
            Plugin.Instance.Log.LogInfo($"MM_ZOOM_READY camera={camera.name} size={camera.orthographicSize:F3} background={background != null}");
    }

    static bool CanControl()
    {
        if (!Ready || !RuntimeControls.ZoomEnabled || RuntimeControls.Blocked ||
            owner == null || !owner.isActiveAndEnabled || camera == null || !camera.isActiveAndEnabled ||
            owner.m_config == null || owner.m_config.gameObject.activeInHierarchy) return false;
        var engine = owner.m_engine;
        if (engine == null || engine.UiManager == null || engine.Config == null ||
            engine.SelectionManager == null || engine.Config.IsSkip ||
            engine.SelectionManager.IsShowing || engine.SelectionManager.IsWaitInput) return false;
        return engine.UiManager.Status is AdvUiManager.UiStatus.Default or AdvUiManager.UiStatus.HideMessageWindow;
    }

    // Only intercept Utage's own wheel queries; Unity scroll views remain native.
    public static bool Wheel(ref bool __result)
    {
        if (owner == null || !owner.isActiveAndEnabled) return true;
        if (!RuntimeControls.Blocked && (owner.m_config == null || !owner.m_config.gameObject.activeInHierarchy) &&
            !CanControl()) return true;
        __result = false;
        return false;
    }

    // The scene wires the background through a persistent UnityEvent. Route
    // this one callback while zoomed, leaving buttons and choices untouched.
    static void RouteBackground()
    {
        if (inputArea == null || background == null || native != null || background.callback == null) return;
        var handler = new EventTrigger.TriggerEvent();
        handler.AddListener((UnityAction<BaseEventData>)(Action<BaseEventData>)Pointer);
        drag = new EventTrigger.Entry { eventID = EventTriggerType.Drag };
        release = new EventTrigger.Entry { eventID = EventTriggerType.PointerUp };
        drag.callback.AddListener((UnityAction<BaseEventData>)(Action<BaseEventData>)Drag);
        release.callback.AddListener((UnityAction<BaseEventData>)(Action<BaseEventData>)Release);
        inputArea.triggers.Add(drag);
        inputArea.triggers.Add(release);
        native = background.callback;
        routed = handler;
        background.callback = handler;
    }

    static void RestoreBackground()
    {
        if (native != null && background != null && routed != null && background.callback?.Pointer == routed.Pointer)
            background.callback = native;
        if (inputArea != null && drag != null) inputArea.triggers.Remove(drag);
        if (inputArea != null && release != null) inputArea.triggers.Remove(release);
        drag = release = null;
        routed = native = null;
    }

    static void Pointer(BaseEventData data)
    {
        if (RuntimeControls.Blocked) return;
        var pointer = data?.TryCast<PointerEventData>();
        if (pointer != null && pointer.button == PointerEventData.InputButton.Middle) return;
        if (pointer == null || pointer.button != PointerEventData.InputButton.Left || zoom <= 1 || !CanControl())
        {
            native?.Invoke(data);
            return;
        }
        var at = pointer.position;
        pointerId = pointer.pointerId;
        pressFrame = Time.frameCount;
        moved = false;
        startX = at.x;
        startY = at.y;
        startPanX = panX;
        startPanY = panY;
        Report($"press frame={Time.frameCount} at={startX:F0},{startY:F0}");
    }

    // A fast stroke can cross a whole frame before EventSystem polls the cursor.
    // Use the original press event, only for the already accepted background hit.
    public static void ObserveMouseDown()
    {
        if (pointerId != -1 || pressFrame != Time.frameCount) return;
        var e = Event.current;
        if (e == null || e.rawType != EventType.MouseDown || e.button != 0) return;
        var pos = e.mousePosition;
        startX = pos.x;
        startY = Screen.height - pos.y;
        Report($"origin frame={pressFrame} at={startX:F0},{startY:F0}");
    }

    public static void Update()
    {
        // Leave Utage's native pose in place during story animation and saving.
        RestorePose();
        if (owner == null || camera == null || !RuntimeControls.ZoomEnabled)
        {
            if (zoom != 1) Reset();
            return;
        }
        bool reset = zoom > 1 && (Input.GetKeyDown(KeyCode.R) || Input.GetMouseButtonDown(2));
        float wheel = Input.mouseScrollDelta.y;
        if (Input.GetKeyDown(KeyCode.KeypadPlus)) wheel += 1;
        if (Input.GetKeyDown(KeyCode.KeypadMinus)) wheel -= 1;
        float keyX = 0, keyY = 0;
        if (zoom > 1 && !pointerId.HasValue)
        {
            keyX = Step(KeyCode.L) - Step(KeyCode.J);
            keyY = Step(KeyCode.I) - Step(KeyCode.K);
        }
        if (!reset && !pointerId.HasValue && keyX == 0 && keyY == 0 && Math.Abs(wheel) <= .01f) return;
        if (!CanControl()) { CancelPress(); return; }
        if (reset)
        {
            ResetView();
            return;
        }
        if (Math.Abs(wheel) > 0.01f)
        {
            CancelPress();
            float next = Math.Clamp(wheel > 0 ? zoom * 1.15f : zoom / 1.15f, 1f, 3.5f);
            if (next <= 1.03f) { if (zoom > 1) Reset(); return; }
            var rect = camera.pixelRect;
            var mouse = Input.mousePosition;
            float x = Math.Clamp((mouse.x - rect.x) / Math.Max(1f, rect.width) - .5f, -.5f, .5f);
            float y = Math.Clamp((mouse.y - rect.y) / Math.Max(1f, rect.height) - .5f, -.5f, .5f);
            // Track pan in fractions of the letterboxed viewport so resizing
            // doesn't move the point under the cursor or expose empty borders.
            panX = (panX - x) * (next / zoom) + x;
            panY = (panY - y) * (next / zoom) + y;
            zoom = next;
            ClampPan();
            RouteBackground();
            Report("zoom");
        }
        if (keyX != 0 || keyY != 0)
        {
            panX += keyX;
            panY += keyY;
            ClampPan();
            if (Math.Abs(keyX) >= .04f || Math.Abs(keyY) >= .04f) Report("key-pan");
        }
    }

    static float Step(KeyCode key) => Input.GetKeyDown(key) ? .04f :
        Input.GetKey(key) ? Math.Min(.05f, Time.unscaledDeltaTime) * .65f : 0;

    // Use EventSystem's pointer lifetime and coordinates end to end. Polling
    // legacy mouse state here can finish a click before the drag arrives.
    static void Drag(BaseEventData data) => Track(data, false);
    static void Release(BaseEventData data) => Track(data, true);

    static void Track(BaseEventData data, bool released)
    {
        if (!pointerId.HasValue || data?.TryCast<PointerEventData>() is not { } pointer ||
            pointer.pointerId != pointerId) return;
        if (!CanControl()) { CancelPress(); return; }
        var cursor = pointer.position;
        float dx = cursor.x - startX, dy = cursor.y - startY;
        moved |= !released || pointer.dragging || dx * dx + dy * dy >= 36;
        if (moved)
        {
            var rect = camera!.pixelRect;
            panX = startPanX + dx / Math.Max(1f, rect.width);
            panY = startPanY + dy / Math.Max(1f, rect.height);
            ClampPan();
        }
        if (!released) return;
        CancelPress();
        Report($"{(moved ? "pan" : "click")} frame={Time.frameCount} at={cursor.x:F0},{cursor.y:F0}");
        if (!moved) native?.Invoke(pointer);
    }

    static void ClampPan()
    {
        float limit = (zoom - 1) * .5f;
        panX = Math.Clamp(panX, -limit, limit);
        panY = Math.Clamp(panY, -limit, limit);
    }

    public static void LateUpdate()
    {
        // A middle-button reset may arrive before EventSystem dispatch.
        if (zoom <= 1) { if (native != null) RestoreBackground(); return; }
        if (camera == null || owner == null || !camera.isActiveAndEnabled) return;
        var rect = camera.pixelRect;
        if (rect.width <= 0 || rect.height <= 0) return;
        baseSize = camera.orthographicSize;
        basePosition = camera.transform.localPosition;
        drawnSize = baseSize / zoom;
        drawnPosition = basePosition;
        drawnPosition.x -= panX * 2 * drawnSize * rect.width / rect.height;
        drawnPosition.y -= panY * 2 * drawnSize;
        applied = true;
        camera.orthographicSize = drawnSize;
        camera.transform.localPosition = drawnPosition;
    }

    static void RestorePose()
    {
        if (!applied) return;
        applied = false;
        if (camera == null) return;
        if (camera.orthographicSize == drawnSize) camera.orthographicSize = baseSize;
        var position = camera.transform.localPosition;
        if (position.x == drawnPosition.x) position.x = basePosition.x;
        if (position.y == drawnPosition.y) position.y = basePosition.y;
        camera.transform.localPosition = position;
    }

    static void CancelPress() => pointerId = null;

    public static void Reset()
    {
        RestoreBackground();
        ResetView();
    }

    static void ResetView()
    {
        RestorePose();
        CancelPress();
        bool changed = zoom != 1;
        zoom = 1;
        panX = panY = 0;
        if (changed) Report("reset");
    }

    static void Report(string action) =>
        Plugin.Instance.Log.LogInfo($"MM_ZOOM action={action} scale={zoom:F3} pan={panX:F3},{panY:F3}");
}
