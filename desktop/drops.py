"""Files dropped from Explorer onto a widget (Windows only; elsewhere choosing a file is the way).

A Tk widget is a window of its own on Windows. It is told to accept files, and its window procedure is wrapped
so the one message that carries the dropped paths reaches us; every other message goes on unchanged.
"""
import sys

WM_DROPFILES = 0x0233
GWL_WNDPROC = -4
_kept = []                      # a procedure handed to Windows must stay alive as long as its window may call it


def accept(widget, took):
    """Call took([paths]) when files are dropped on the widget. False where dropping is not available."""
    if sys.platform != 'win32':
        return False
    try:
        import ctypes
        from ctypes import wintypes
        user32, shell32 = ctypes.WinDLL('user32'), ctypes.WinDLL('shell32')
        result = ctypes.c_ssize_t
        procedure = ctypes.WINFUNCTYPE(result, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        call = user32.CallWindowProcW
        call.argtypes = (ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        call.restype = result
        replace = getattr(user32, 'SetWindowLongPtrW', None) or user32.SetWindowLongW
        replace.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_void_p)
        replace.restype = ctypes.c_void_p
        query = shell32.DragQueryFileW
        query.argtypes = (ctypes.c_void_p, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT)
        query.restype = wintypes.UINT
        shell32.DragFinish.argtypes = (ctypes.c_void_p,)
        shell32.DragFinish.restype = None
        shell32.DragAcceptFiles.argtypes = (wintypes.HWND, wintypes.BOOL)
        shell32.DragAcceptFiles.restype = None
        window = widget.winfo_id()
        state = {}

        def handle(hwnd, message, wparam, lparam):
            if message == WM_DROPFILES and state.get('old'):
                try:
                    paths = []
                    for i in range(query(wparam, 0xFFFFFFFF, None, 0)):
                        size = query(wparam, i, None, 0) + 1
                        text = ctypes.create_unicode_buffer(size)
                        query(wparam, i, text, size)
                        paths.append(text.value)
                    shell32.DragFinish(wparam)
                    widget.after(1, lambda: took(paths))         # out of the window procedure before anything is done
                except Exception:
                    pass
                return 0
            return call(state['old'], hwnd, message, wparam, lparam) if state.get('old') else 0

        thunk = procedure(handle)
        current = getattr(user32, 'GetWindowLongPtrW', None) or user32.GetWindowLongW
        current.argtypes = (wintypes.HWND, ctypes.c_int)
        current.restype = ctypes.c_void_p
        state['old'] = current(window, GWL_WNDPROC)
        if not state['old']:
            return False
        _kept.append(thunk)
        replace(window, GWL_WNDPROC, ctypes.cast(thunk, ctypes.c_void_p))
        shell32.DragAcceptFiles(window, True)
        return True
    except Exception:
        return False
