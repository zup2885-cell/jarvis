"""The Mac's accessibility tree, read through the system library with nothing to install (added locally, not upstream).

Every app publishes a list of its controls (buttons, fields, rows) with a name and a place, for screen readers. It finds
buttons that are only an icon, which reading the picture of a window cannot. The idea of looking here first comes from
the open-source Freefall (MIT); the code is our own."""
import ctypes
import time

import objc
from Foundation import NSBundle

_PATH = "/System/Library/Frameworks/ApplicationServices.framework/Frameworks/HIServices.framework"
_lib = ctypes.CDLL(_PATH + "/HIServices")
_lib.AXUIElementGetTypeID.restype = ctypes.c_ulong
_lib.AXValueGetValue.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
_lib.AXValueGetValue.restype = ctypes.c_bool
_lib.AXValueGetTypeID.restype = ctypes.c_ulong
_EL = b"^{__AXUIElement=}"
objc.registerCFSignature("AXUIElementRef", _EL, _lib.AXUIElementGetTypeID())
objc.registerCFSignature("AXValueRef", b"^{__AXValue=}", _lib.AXValueGetTypeID())
_f = {}
objc.loadBundleFunctions(NSBundle.bundleWithPath_(_PATH), _f, [
    ("AXIsProcessTrusted", b"Z"),
    ("AXUIElementCreateApplication", _EL + b"i", "", {"retval": {"already_cfretained": True}}),
    ("AXUIElementCreateSystemWide", _EL, "", {"retval": {"already_cfretained": True}}),
    ("AXUIElementCopyAttributeValue", b"i" + _EL + b"@o^@", "", {"arguments": {2: {"already_cfretained": True}}}),
    ("AXUIElementSetAttributeValue", b"i" + _EL + b"@@"),
    ("AXUIElementSetMessagingTimeout", b"i" + _EL + b"f"),
])

BUTTONS = ("AXButton", "AXMenuButton", "AXPopUpButton", "AXCheckBox", "AXRadioButton", "AXTab", "AXLink", "AXDisclosureTriangle")
FIELDS = ("AXTextField", "AXTextArea", "AXSearchField", "AXComboBox")
OTHERS = ("AXImage", "AXCell", "AXRow", "AXStaticText", "AXMenuItem", "AXSlider")


def trusted():
    return bool(_f["AXIsProcessTrusted"]())


def get(el, key):
    err, v = _f["AXUIElementCopyAttributeValue"](el, key, None)
    return None if err else v


def _pair(v, kind):
    if v is None:
        return None
    out = (ctypes.c_double * 2)()
    return (out[0], out[1]) if _lib.AXValueGetValue(objc.pyobjc_id(v), kind, ctypes.byref(out)) else None


def box(el):
    """(x, y, w, h) on the screen, or None."""
    p, s = _pair(get(el, "AXPosition"), 1), _pair(get(el, "AXSize"), 2)
    return (*p, *s) if p and s else None


def name(el):
    """The control's own name. Never its value: a field's value may be private."""
    for k in ("AXTitle", "AXDescription", "AXHelp"):
        s = str(get(el, k) or "").strip()
        if s:
            return s[:80]
    if get(el, "AXRole") == "AXStaticText":
        return str(get(el, "AXValue") or "").strip()[:80]
    return ""


def app(pid):
    a = _f["AXUIElementCreateApplication"](pid)
    _f["AXUIElementSetMessagingTimeout"](a, 1.0)
    _f["AXUIElementSetAttributeValue"](a, "AXManualAccessibility", True)      # Electron apps publish the list only when asked
    return a


def controls(pid, seconds=2.5, most=2500):
    """[(x, y, w, h, name, role)] of the named controls in the app's front window."""
    a = app(pid)
    win = get(a, "AXFocusedWindow") or next(iter(get(a, "AXWindows") or []), None)
    if win is None:
        return []
    t, out, stack, seen = time.time(), [], [(win, 0)], 0
    while stack and seen < most and time.time() - t < seconds:
        el, depth = stack.pop()
        seen += 1
        role = str(get(el, "AXRole") or "")
        if role in BUTTONS + FIELDS + OTHERS:
            n = name(el)
            b = box(el) if n else None
            if b and b[2] > 2 and b[3] > 2:
                out.append((*b, n, role))
        if depth < 45:
            stack += [(c, depth + 1) for c in reversed(list(get(el, "AXChildren") or []))]
    return out


def in_password_field():
    """True / False, or None when the Mac does not say where the cursor is."""
    el = get(_f["AXUIElementCreateSystemWide"](), "AXFocusedUIElement")
    if el is None:
        return None
    return any("Secure" in str(get(el, k) or "") for k in ("AXRole", "AXSubrole"))
