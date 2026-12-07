"""Blackwater's heads-up display: large, glanceable cards over the desktop.

A borderless, always-on-top, mouse-click-through window spanning every monitor.
Only the cards are painted; everything else is transparent. Gameplay keys are
local to this HUD when the user deliberately focuses it with the shortcut.

Design rules
------------
* Corners only - the middle of the screen stays clear for whatever he is watching.
* Four boxes, one job each: air, cash, the one thing that needs attention, and a
  short message. If a line is not worth reading while waiting, it is not here.
* Repaint only when the text actually changes; this runs beside the game loop.
"""
import ctypes
from ctypes import wintypes

# palette (RGB) - high contrast against the near-black panel
WHITE = (247, 251, 253)
LABEL = (176, 201, 207)
AMBER = (255, 186, 80)
PINK = (255, 92, 150)
GOLD = (255, 209, 102)
RED = (255, 92, 74)
CYAN = (67, 216, 224)
PANEL = (10, 13, 15)
BORDER = (58, 133, 145)
TRACK = (38, 48, 52)
KEY = (1, 2, 3)                     # transparent colour key; never used for content
BGR_PANEL = 0x0f0d0a                # GetPixel returns BGR
BGR_BORDER = 0x91853a              # #3a8591 in BGR

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

PAD = 24
W_AIR, H_AIR = 440, 190
W_CASH, H_CASH = 480, 190
W_STATUS, H_STATUS = 420, 78
W_MSG, H_MSG = 560, 72


def hexc(rgb):
    return '#%02x%02x%02x' % rgb


def virtual_screen():
    """Full desktop rectangle in physical pixels (all monitors)."""
    u = ctypes.windll.user32
    return (u.GetSystemMetrics(76), u.GetSystemMetrics(77),
            u.GetSystemMetrics(78), u.GetSystemMetrics(79))


class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('rcMonitor', wintypes.RECT),
                ('rcWork', wintypes.RECT), ('dwFlags', wintypes.DWORD),
                ('szDevice', wintypes.WCHAR * 32)]


class _DISPLAY_DEVICEW(ctypes.Structure):
    _fields_ = [('cb', wintypes.DWORD), ('DeviceName', wintypes.WCHAR * 32),
                ('DeviceString', wintypes.WCHAR * 128), ('StateFlags', wintypes.DWORD),
                ('DeviceID', wintypes.WCHAR * 128), ('DeviceKey', wintypes.WCHAR * 128)]


# EDID vendor prefixes used by laptop panels. A desk monitor from any of these
# companies would be misread, which is why the choice is also configurable.
PANEL_VENDORS = frozenset({'AUO', 'BOE', 'CMN', 'CPT', 'CSO', 'CSW', 'DJT', 'HKC',
                           'INL', 'IVO', 'LGD', 'SDC', 'SHP', 'TMA', 'SEC'})


def is_internal(device_id):
    """True when a monitor's EDID id names a panel maker (a laptop screen)."""
    parts = str(device_id or '').split('\\')
    vendor = parts[1][:3].upper() if len(parts) > 1 else ''
    return vendor in PANEL_VENDORS


def monitors():
    """Every attached display: rect, primary flag, device name and panel vendor."""
    u = ctypes.windll.user32
    found = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC,
                              ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def each(handle, hdc, rect, lparam):
        info = _MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(info)
        if not u.GetMonitorInfoW(handle, ctypes.byref(info)):
            return 1
        r = info.rcMonitor
        device = _DISPLAY_DEVICEW()
        device.cb = ctypes.sizeof(device)
        ident = ''
        if u.EnumDisplayDevicesW(info.szDevice, 0, ctypes.byref(device), 0):
            ident = device.DeviceID
        found.append({'device': info.szDevice,
                      'rect': (r.left, r.top, r.right - r.left, r.bottom - r.top),
                      'primary': bool(info.dwFlags & 1),
                      'id': ident,
                      'internal': is_internal(ident)})
        return 1

    u.EnumDisplayMonitors(None, None, proc(each), 0)
    return found


def pick_monitor(found, preference='external'):
    """The display the HUD belongs on.

    'external' keeps the cards on the desk monitor even when the laptop panel is
    the primary display; 'internal' is the opposite; 'primary' just follows Windows.
    One screen always yields that screen.
    """
    found = [m for m in found if m.get('rect')]
    if not found:
        raise RuntimeError('no displays reported')

    def internal(monitor):
        if 'internal' in monitor:
            return bool(monitor['internal'])
        return is_internal(monitor.get('id'))

    if preference == 'internal':
        pool = [m for m in found if internal(m)]
    elif preference == 'primary':
        pool = [m for m in found if m.get('primary')]
    else:
        pool = [m for m in found if not internal(m)]
    pool = pool or found
    primary = [m for m in pool if m.get('primary')]
    return max(primary or pool, key=lambda m: m['rect'][2] * m['rect'][3])


def hud_screen(preference=None):
    """The screen rectangle the HUD covers, honouring the optional settings file."""
    from blackwater_settings import load
    wanted = preference or load()['monitor']
    return pick_monitor(monitors(), wanted)['rect']


def fit_scale(screen):
    """How much the cards must shrink to keep their gaps on this desktop.

    1.0 is the designed size; only narrow desktops (1366 wide and below) scale
    down. The bottom pair is the binding constraint: the centred message must
    clear the status card with a full PAD between them.
    """
    _, _, w, h = screen
    room_w = w - 4 * PAD
    room_h = h - 3 * PAD
    return max(0.35, min(1.0,
                       room_w / (W_AIR + W_CASH),
                       room_w / (W_MSG + 2 * W_STATUS),
                       room_h / (H_AIR + H_STATUS)))


def _px(value, scale):
    """A base measurement in physical pixels at this desktop's scale."""
    return max(1, int(round(value * scale)))


def layout(screen):
    """Box rectangles for a desktop rect. Corners only; the middle stays clear.

    Rectangles are in virtual-screen coordinates; the canvas paints them at
    their local offset (see local_rect).
    """
    x, y, w, h = screen
    s = fit_scale(screen)
    wa, ha = _px(W_AIR, s), _px(H_AIR, s)
    wc, hc = _px(W_CASH, s), _px(H_CASH, s)
    ws, hs = _px(W_STATUS, s), _px(H_STATUS, s)
    wm, hm = _px(W_MSG, s), _px(H_MSG, s)
    return {
        'air': {'x': x + PAD, 'y': y + PAD, 'w': wa, 'h': ha},
        'cash': {'x': x + w - PAD - wc, 'y': y + PAD, 'w': wc, 'h': hc},
        'status': {'x': x + PAD, 'y': y + h - PAD - hs, 'w': ws, 'h': hs},
        'message': {'x': x + (w - wm) // 2, 'y': y + h - PAD - hm,
                    'w': wm, 'h': hm},
    }


def local_rect(box, screen):
    """The same rectangle in canvas space (the window starts at screen[0:2])."""
    return (box['x'] - screen[0], box['y'] - screen[1], box['w'], box['h'])


def centre(box):
    return (box['x'] + box['w'] // 2, box['y'] + box['h'] // 2)


def air_text(snap):
    """The number he actually needs: seconds left, and the hue the strip is using."""
    state = snap.get('air_state') or 'normal'
    color = {'critical': PINK, 'reserve': AMBER}.get(state, WHITE)
    label, accent = {'critical': ('CRITICAL', PINK),
                     'reserve': ('LOW AIR', AMBER)}.get(state, ('OK', CYAN))
    oxygen = snap.get('oxygen') or 0.0
    percent = snap.get('air_percent')
    if percent is None:
        percent = oxygen / 32.0 * 100.0
    return {'value': f'{oxygen:.0f}s', 'detail': f'{percent:.0f}%',
            'fraction': max(0.0, min(1.0, percent / 100.0)), 'color': color,
            'label': label, 'accent': accent}


def cash_text(snap):
    """Safe money, and what is riding on the next dive."""
    return {'title': 'BANK', 'value': str(snap.get('bank', 0)),
            'detail': 'DIVE {} · ×{} · BONUS {}'.format(snap.get('depth', 1),
                                                       snap.get('multiplier', 1),
                                                       snap.get('bonus_pot', 0)),
            'color': GOLD if snap.get('bonus_pot') else WHITE}


def status_text(snap):
    """Exactly one line: the thing that needs a decision right now."""
    if snap.get('death_cause') == 'creature':
        return {'text': 'CAUGHT — ENTER to retry', 'color': RED}
    if snap.get('death_cause') == 'air':
        return {'text': 'OUT OF AIR — ENTER to retry', 'color': CYAN}
    if snap.get('phase') == 'banked' and snap.get('bonus_pot'):
        return {'text': f"AT HOME — C to cash {snap['bonus_pot']}", 'color': GOLD}
    if snap.get('phase') == 'ready':
        chord = (snap.get('hotkey_label') or 'Ctrl+Alt+Space').upper()
        return {'text': f'READY — {chord} TO DIVE', 'color': WHITE}
    if snap.get('paused'):
        return {'text': 'PAUSED', 'color': AMBER}
    if snap.get('decoy_left'):
        return {'text': f"DECOY {snap['decoy_left']:.1f}s — MOVE", 'color': (75, 224, 138)}
    if snap.get('relic_carried'):
        if snap.get('rattle_in', 99) <= 1.0:
            return {'text': 'RELIC RATTLING — S to shed', 'color': PINK}
        return {'text': f"RELIC {snap.get('rattle_in', 0):.1f}s TO RATTLE", 'color': GOLD}
    if snap.get('cargo'):
        return {'text': f"CARGO {snap['cargo']} — GET HOME", 'color': GOLD}
    return {'text': 'CARGO 0', 'color': WHITE}


def message_text(snap):
    """The message band: persistent runtime hints first, then the dive result."""
    hud = snap.get('hud_message')
    if hud:
        return str(hud)
    if snap.get('phase') in ('banked', 'lost'):
        return snap.get('message') or ''
    return ''


class Overlay:
    """The HUD itself: one borderless layered window, painted in place."""

    def __init__(self, root, screen=None):
        import tkinter as tk
        self.root = root
        self.paints = 0
        self.items = {}             # canvas item ids
        self.texts = {}             # the strings currently displayed
        self._last = None
        self.visible = True
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.withdraw()
        self.win.wm_attributes('-transparentcolor', hexc(KEY))
        self.win.wm_attributes('-topmost', True)
        self.win.configure(bg=hexc(KEY))
        self.screen = tuple(screen) if screen is not None else hud_screen()
        self.scale = fit_scale(self.screen)
        self.boxes = layout(self.screen)
        self.local = {name: local_rect(box, self.screen)
                      for name, box in self.boxes.items()}
        x, y, w, h = self.screen
        self.win.geometry(f'{w}x{h}+{x}+{y}')
        self.canvas = tk.Canvas(self.win, bg=hexc(KEY), highlightthickness=0,
                                bd=0, takefocus=0)
        self.canvas.pack(fill='both', expand=True)
        self._build()
        self.win.update_idletasks()
        self.hwnd = self.win.winfo_id()
        self.hwnd = ctypes.windll.user32.GetParent(self.hwnd) or self.hwnd
        self._click_through()
        self.win.deiconify()
        self.win.wm_attributes('-topmost', True)

    # ------------------------------------------------------------------ window
    def _click_through(self):
        u = ctypes.windll.user32
        u.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        u.SetWindowLongW.restype = ctypes.c_long
        ex = u.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        u.SetWindowLongW(self.hwnd, GWL_EXSTYLE,
                         ex | WS_EX_LAYERED | WS_EX_TRANSPARENT
                         | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)

    def show(self, want):
        """Show or hide without ever touching focus. No-op when already correct."""
        want = bool(want)
        if want == self.visible:
            return False
        if want:
            self.win.deiconify()
            self.win.wm_attributes('-topmost', True)
        else:
            self.win.withdraw()
        self.visible = want
        return True

    def toggle(self):
        self.show(not self.visible)
        return self.visible

    def close(self):
        try:
            self.win.destroy()
        except Exception:
            pass

    # ------------------------------------------------------------------- paint
    def _panel(self, b, accent):
        c = self.canvas
        return c.create_rectangle(b['x'], b['y'], b['x'] + b['w'], b['y'] + b['h'],
                                  fill=hexc(PANEL), outline=hexc(accent), width=2)

    def _font(self, px, weight='normal'):
        """A Tk font at an exact physical pixel height (negative size = pixels)."""
        return ('Segoe UI', -max(10, int(round(px * self.scale))), weight)

    def _build(self):
        c = self.canvas
        air, cash, status, message = (
            dict(zip(('x', 'y', 'w', 'h'), self.local[k]))
            for k in ('air', 'cash', 'status', 'message'))

        self.items['air_panel'] = self._panel(air, CYAN)
        self.items['air_label'] = c.create_text(
            air['x'] + 22, air['y'] + 18, text='AIR', anchor='nw',
            fill=hexc(LABEL), font=self._font(15, 'bold'))
        self.items['air_state'] = c.create_text(
            air['x'] + air['w'] - 22, air['y'] + 18, text='OK', anchor='ne',
            fill=hexc(CYAN), font=self._font(15, 'bold'))
        self.items['air_value'] = c.create_text(
            air['x'] + 20, air['y'] + 40, text='—', anchor='nw',
            fill=hexc(WHITE), font=self._font(64, 'bold'))
        self.items['air_detail'] = c.create_text(
            air['x'] + air['w'] - 22, air['y'] + 62, text='', anchor='ne',
            fill=hexc(WHITE), font=self._font(30, 'bold'))
        bar_y = air['y'] + air['h'] - 48
        self.items['air_bar_bg'] = c.create_rectangle(
            air['x'] + 22, bar_y, air['x'] + air['w'] - 22, bar_y + 24,
            fill=hexc(TRACK), outline='')
        self.items['air_bar'] = c.create_rectangle(
            air['x'] + 22, bar_y, air['x'] + 22, bar_y + 24,
            fill=hexc(WHITE), outline='')

        self._panel(cash, BORDER)
        self.items['cash_label'] = c.create_text(
            cash['x'] + 22, cash['y'] + 18, text='CASH', anchor='nw',
            fill=hexc(LABEL), font=self._font(15, 'bold'))
        self.items['bank_value'] = c.create_text(
            cash['x'] + 20, cash['y'] + 40, text='0', anchor='nw',
            fill=hexc(WHITE), font=self._font(64, 'bold'))
        self.items['bank_detail'] = c.create_text(
            cash['x'] + 22, cash['y'] + cash['h'] - 46, text='', anchor='nw',
            fill=hexc(GOLD), font=self._font(15))

        self._panel(status, BORDER)
        self.items['status'] = c.create_text(
            status['x'] + 22, status['y'] + status['h'] // 2,
            text='', anchor='w', fill=hexc(WHITE), font=self._font(17, 'bold'))

        self._panel(message, BORDER)
        self.items['message'] = c.create_text(
            message['x'] + message['w'] // 2,
            message['y'] + message['h'] // 2,
            text='', anchor='center', fill=hexc(WHITE), font=self._font(16))

    def update(self, snap):
        """Repaint only when the rendered content would actually differ."""
        if snap is None or not self.visible:
            return False
        air = air_text(snap)
        cash = cash_text(snap)
        status = status_text(snap)
        message = message_text(snap)
        key = (air['value'], air['detail'], round(air['fraction'], 2), air['color'],
               air['label'], air['accent'],
               cash['value'], cash['detail'], cash['color'], status['text'], status['color'],
               message)
        if key == self._last:
            return False
        self._last = key
        c = self.canvas
        c.itemconfigure(self.items['air_value'], text=air['value'], fill=hexc(air['color']))
        c.itemconfigure(self.items['air_detail'], text=air['detail'], fill=hexc(air['color']))
        c.itemconfigure(self.items['air_state'], text=air['label'], fill=hexc(air['accent']))
        c.itemconfigure(self.items['air_panel'], outline=hexc(air['accent']),
                        width=4 if air['label'] == 'OK' else 6)
        bar = dict(zip(('x', 'y', 'w', 'h'), self.local['air']))
        width = (bar['w'] - 44) * air['fraction']
        x0 = bar['x'] + 22
        y0 = bar['y'] + bar['h'] - 48
        c.coords(self.items['air_bar'], x0, y0, x0 + max(0.0, width), y0 + 24)
        c.itemconfigure(self.items['air_bar'], fill=hexc(air['color']))
        c.itemconfigure(self.items['bank_value'], text=cash['value'], fill=hexc(cash['color']))
        c.itemconfigure(self.items['bank_detail'], text=cash['detail'], fill=hexc(GOLD))
        c.itemconfigure(self.items['status'], text=status['text'], fill=hexc(status['color']))
        c.itemconfigure(self.items['message'], text=message)
        self.texts = {'air_value': air['value'], 'air_detail': air['detail'],
                      'bank_value': cash['value'], 'bank_detail': cash['detail'],
                      'status': status['text'], 'message': message}
        self.paints += 1
        return True
