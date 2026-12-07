"""Tests for the always-on-top, click-through HUD boxes."""
import ctypes
from ctypes import wintypes
import re
import unittest
from unittest import mock

import blackwater_overlay as ov


def snap(**kw):
    base = {'phase': 'diving', 'paused': False, 'oxygen': 17.2, 'air_percent': 54.0,
            'air_state': 'normal', 'cargo': 5, 'bank': 105, 'bonus_pot': 12,
            'depth': 2, 'multiplier': 3, 'relic_carried': False, 'rattle_in': 0.0,
            'decoy_left': 0.0, 'death_cause': None, 'message': ''}
    base.update(kw)
    return base


class MonitorTests(unittest.TestCase):
    """The HUD must live on the desk monitor, never on the laptop panel."""

    LAPTOP = {'device': r'\\.\DISPLAY1', 'rect': (1920, 0, 3456, 864), 'primary': False,
              'id': r'MONITOR\BOE0718\{4d36e96e-e325-11ce-bfc1-08002be10318}\0003'}
    DESK = {'device': r'\\.\DISPLAY2', 'rect': (0, 0, 1920, 1080), 'primary': True,
            'id': r'MONITOR\VSCE735\{4d36e96e-e325-11ce-bfc1-08002be10318}\0004'}

    def test_panel_vendors_are_recognised_as_the_internal_display(self):
        self.assertTrue(ov.is_internal(self.LAPTOP['id']))
        self.assertFalse(ov.is_internal(self.DESK['id']))

    def test_the_desk_monitor_is_chosen_even_when_it_is_not_primary(self):
        desk = dict(self.DESK, primary=False)
        laptop = dict(self.LAPTOP, primary=True)
        chosen = ov.pick_monitor([laptop, desk])
        self.assertEqual(chosen['device'], desk['device'], 'a primary laptop panel won')

    def test_single_screen_still_gets_a_hud(self):
        chosen = ov.pick_monitor([dict(self.LAPTOP, primary=True)])
        self.assertEqual(chosen['device'], self.LAPTOP['device'])

    def test_all_boxes_fit_inside_the_chosen_monitor(self):
        chosen = ov.pick_monitor([self.LAPTOP, self.DESK])
        boxes = ov.layout(chosen['rect'])
        left, top, right, bottom = (chosen['rect'][0], chosen['rect'][1],
                                    chosen['rect'][0] + chosen['rect'][2],
                                    chosen['rect'][1] + chosen['rect'][3])
        for name, b in boxes.items():
            self.assertGreaterEqual(b['x'], left, name)
            self.assertGreaterEqual(b['y'], top, name)
            self.assertLessEqual(b['x'] + b['w'], right, name)
            self.assertLessEqual(b['y'] + b['h'], bottom, name)

    def test_no_box_touches_the_laptop_display(self):
        chosen = ov.pick_monitor([self.LAPTOP, self.DESK])
        laptop_left = self.LAPTOP['rect'][0]
        for name, b in ov.layout(chosen['rect']).items():
            self.assertLessEqual(b['x'] + b['w'], laptop_left,
                                 f'{name} spills onto the laptop panel')


class LayoutTests(unittest.TestCase):
    def test_cards_are_enlarged_for_peripheral_reading(self):
        boxes = ov.layout((0, 0, 3456, 1080))
        air, cash = boxes['air'], boxes['cash']
        self.assertGreaterEqual((air['w'], air['h']), (440, 190))
        self.assertGreaterEqual((cash['w'], cash['h']), (480, 190))
        status, message = boxes['status'], boxes['message']
        self.assertGreaterEqual((status['w'], status['h']), (420, 78))
        self.assertGreaterEqual((message['w'], message['h']), (560, 72))

    def test_compact_desktop_shrinks_cards_instead_of_overlapping(self):
        screen = (0, 0, 1366, 768)
        boxes = ov.layout(screen)
        for name, b in boxes.items():
            self.assertGreaterEqual(b['x'], screen[0], name)
            self.assertGreaterEqual(b['y'], screen[1], name)
            self.assertLessEqual(b['x'] + b['w'], screen[0] + screen[2], name)
            self.assertLessEqual(b['y'] + b['h'], screen[1] + screen[3], name)
        names = list(boxes)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                A, B = boxes[a], boxes[b]
                self.assertTrue(A['x'] + A['w'] <= B['x'] or B['x'] + B['w'] <= A['x']
                                or A['y'] + A['h'] <= B['y'] or B['y'] + B['h'] <= A['y'],
                                f'{a} overlaps {b} on 1366x768')
        # Still a glanceable HUD: the shrink is proportional, not a collapse.
        self.assertGreaterEqual(boxes['air']['w'], 360)
        self.assertGreaterEqual(boxes['air']['h'], 160)
        self.assertGreaterEqual(boxes['cash']['w'], 390)

    def test_local_rect_maps_screen_coordinates_into_canvas_space(self):
        screen = (-1920, -200, 3456, 1080)
        boxes = ov.layout(screen)
        self.assertEqual(ov.local_rect(boxes['air'], screen), (24, 24, 440, 190))
        for name, b in boxes.items():
            x, y, w, h = ov.local_rect(b, screen)
            self.assertEqual((w, h), (b['w'], b['h']), name)
            self.assertGreaterEqual(x, 0, name)
            self.assertGreaterEqual(y, 0, name)
            self.assertLessEqual(x + w, screen[2], name)
            self.assertLessEqual(y + h, screen[3], name)

    def test_boxes_are_at_the_edges_and_never_cover_the_middle(self):
        screen = (0, 0, 3456, 1080)
        boxes = ov.layout(screen)
        self.assertEqual(set(boxes), {'air', 'cash', 'status', 'message'})
        for name, b in boxes.items():
            self.assertGreaterEqual(b['x'], 0, name)
            self.assertGreaterEqual(b['y'], 0, name)
            self.assertLessEqual(b['x'] + b['w'], screen[2], name)
            self.assertLessEqual(b['y'] + b['h'], screen[3], name)
        mid = (screen[2] * .22, screen[3] * .10, screen[2] * .78, screen[3] * .82)
        for name in ('air', 'cash', 'status', 'message'):
            b = boxes[name]
            overlaps = not (b['x'] + b['w'] < mid[0] or b['x'] > mid[2]
                            or b['y'] + b['h'] < mid[1] or b['y'] > mid[3])
            self.assertFalse(overlaps, f'{name} covers the middle of the screen')
        names = list(boxes)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                A, B = boxes[a], boxes[b]
                self.assertTrue(A['x'] + A['w'] <= B['x'] or B['x'] + B['w'] <= A['x']
                                or A['y'] + A['h'] <= B['y'] or B['y'] + B['h'] <= A['y'],
                                f'{a} overlaps {b}')

    def test_second_monitor_gets_boxes_on_that_monitor(self):
        screen = (1920, 0, 1536, 1080)
        boxes = ov.layout(screen)
        for b in boxes.values():
            self.assertGreaterEqual(b['x'], 1920)
            self.assertLessEqual(b['y'] + b['h'], 1080)

    def test_text_is_only_what_matters(self):
        air = ov.air_text(snap())
        self.assertEqual(air['value'], '17s')
        self.assertEqual(air['detail'], '54%')
        self.assertEqual(air['color'], ov.WHITE)
        self.assertEqual(ov.air_text(snap(oxygen=.5, air_percent=2, air_state='critical'))['color'],
                         ov.PINK)
        self.assertEqual(ov.air_text(snap(oxygen=12, air_percent=38, air_state='reserve'))['color'],
                         ov.AMBER)
        cash = ov.cash_text(snap())
        self.assertEqual((cash['title'], cash['value'], cash['detail']),
                         ('BANK', '105', 'DIVE 2 · ×3 · BONUS 12'))
        self.assertIn('BONUS', ov.cash_text(snap(bonus_pot=0))['detail'])

    def test_status_line_names_the_one_thing_that_needs_attention(self):
        self.assertTrue(ov.status_text(snap())['text'].startswith('CARGO 5'))
        self.assertIn('RELIC', ov.status_text(snap(relic_carried=True, rattle_in=2))['text'])
        self.assertIn('RATTLING', ov.status_text(snap(relic_carried=True, rattle_in=.4))['text'])
        self.assertIn('DECOY', ov.status_text(snap(decoy_left=1.4))['text'])
        caught = ov.status_text(snap(phase='lost', death_cause='creature'))
        self.assertIn('CAUGHT', caught['text'])
        self.assertEqual(caught['color'], ov.RED)
        self.assertIn('AIR', ov.status_text(snap(phase='lost', death_cause='air'))['text'])
        self.assertIn('PAUSED', ov.status_text(snap(paused=True))['text'])
        self.assertIn('cash', ov.status_text(snap(phase='banked', bonus_pot=12))['text'].lower())
        ready = ov.status_text(snap(phase='ready', hotkey_label='Ctrl+Alt+Space'))
        self.assertEqual(ready['text'], 'READY — CTRL+ALT+SPACE TO DIVE')
        self.assertEqual(ov.status_text(snap(phase='ready', paused=True))['text'],
                         'READY — CTRL+ALT+SPACE TO DIVE',
                         'a waiting launch is ready, not a paused dive')

    def test_palette_is_high_contrast_for_peripheral_reading(self):
        def lum(rgb):
            def channel(value):
                value /= 255.0
                return value / 12.92 if value <= .03928 else ((value + .055) / 1.055) ** 2.4
            r, g, b = (channel(v) for v in rgb)
            return .2126 * r + .7152 * g + .0722 * b
        panel = lum(ov.PANEL)
        self.assertLess(panel, .006, 'the panel is not near-black')
        self.assertGreaterEqual((lum(ov.WHITE) + .05) / (panel + .05), 16,
                                'the big numbers do not pop off the panel')
        self.assertGreaterEqual((lum(ov.LABEL) + .05) / (panel + .05), 7,
                                'the small labels are too dim')

    def test_air_state_is_spelled_out_as_well_as_coloured(self):
        normal = ov.air_text(snap())
        self.assertEqual(normal['label'], 'OK')
        self.assertEqual(normal['accent'], ov.CYAN)
        low = ov.air_text(snap(oxygen=12, air_percent=38, air_state='reserve'))
        self.assertEqual(low['label'], 'LOW AIR')
        self.assertEqual(low['accent'], ov.AMBER)
        critical = ov.air_text(snap(oxygen=.5, air_percent=2, air_state='critical'))
        self.assertEqual(critical['label'], 'CRITICAL')
        self.assertEqual(critical['accent'], ov.PINK)

    def test_hud_message_is_persistent_and_beats_the_terminal_message(self):
        self.assertEqual(
            ov.message_text(snap(phase='diving', hud_message='F8 DIVE · P PAUSE')),
            'F8 DIVE · P PAUSE')
        self.assertEqual(
            ov.message_text(snap(phase='paused', hud_message='PAUSED — ENTER TO RESUME')),
            'PAUSED — ENTER TO RESUME')
        self.assertEqual(ov.message_text(snap(phase='banked', message='Banked +12',
                                             hud_message='')), 'Banked +12')
        self.assertEqual(ov.message_text(snap(phase='diving', message='Banked +12')), '')


class WindowTests(unittest.TestCase):
    """Objective proof: real window styles, real pixels, real click-through."""

    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        cls.root = tk.Tk()
        cls.root.geometry('360x200+40+40')
        cls.root.update()
        cls.hud = ov.Overlay(cls.root)
        cls.hud.update(snap())
        cls.root.update()

    @classmethod
    def tearDownClass(cls):
        cls.hud.close()
        cls.root.destroy()

    def hwnd(self):
        return self.hud.hwnd

    def test_window_covers_only_the_desk_monitor_and_is_layered(self):
        u = ctypes.windll.user32
        screen = self.hud.screen
        chosen = ov.pick_monitor(ov.monitors())
        self.assertEqual(list(screen), list(chosen['rect']),
                         'the HUD was not laid out on the chosen monitor')
        rect = wintypes.RECT()
        u.GetWindowRect(self.hwnd(), ctypes.byref(rect))
        self.assertEqual((rect.left, rect.top, rect.right, rect.bottom),
                         (screen[0], screen[1], screen[0] + screen[2], screen[1] + screen[3]))
        self.assertLessEqual(rect.right, 1920, 'the overlay window extends past the desk monitor')
        style = u.GetWindowLongW(self.hwnd(), -20)
        for bit, name in ((ov.WS_EX_LAYERED, 'LAYERED'), (ov.WS_EX_TRANSPARENT, 'TRANSPARENT'),
                          (ov.WS_EX_TOOLWINDOW, 'TOOLWINDOW'), (ov.WS_EX_NOACTIVATE, 'NOACTIVATE')):
            self.assertTrue(style & bit, f'{name} is not set on the HUD window')

    def test_clicks_pass_through_the_boxes(self):
        u = ctypes.windll.user32
        air = self.hud.boxes['air']
        point = wintypes.POINT(air['x'] + air['w'] // 2, air['y'] + air['h'] // 2)
        hit = u.WindowFromPoint(point)
        self.assertNotEqual(hit, self.hwnd(), 'a click on the HUD would be swallowed')
        self.assertEqual(u.WindowFromPoint(wintypes.POINT(*ov.centre(air))), hit)

    def configured_font_size(self, item):
        """Tk keeps the exact -pixels size in the canvas item spec (actual() converts)."""
        spec = self.hud.canvas.itemcget(self.hud.items[item], 'font')
        return int([part for part in spec.split() if re.fullmatch(r'-?\d+', part)][-1])

    def test_numbers_are_64px_bold_and_every_font_is_pixel_sized(self):
        import tkinter.font as tkfont
        self.root.update()
        for item in ('air_value', 'bank_value'):
            self.assertEqual(self.configured_font_size(item), -64, item)
            font = tkfont.Font(font=self.hud.canvas.itemcget(self.hud.items[item], 'font'))
            self.assertEqual(font.actual('weight'), 'bold', item)
        text_items = [name for name, i in self.hud.items.items()
                      if self.hud.canvas.type(i) == 'text']
        self.assertGreaterEqual(len(text_items), 7)
        for item in text_items:
            size = self.configured_font_size(item)
            self.assertLess(size, 0, f'{item} uses point sizing, not pixels')
            self.assertGreaterEqual(abs(size), 14, f'{item} is too small to read')

    def test_air_bar_is_thick_enough_for_peripheral_vision(self):
        self.hud.update(snap(oxygen=16, air_percent=50))
        self.root.update()
        x0, y0, x1, y1 = self.hud.canvas.coords(self.hud.items['air_bar_bg'])
        self.assertGreaterEqual(y1 - y0, 23)
        self.assertLessEqual(y1 - y0, 26)
        self.assertGreaterEqual(x1 - x0, 380)
        self.hud.update(snap(oxygen=8, air_percent=25))
        self.root.update()
        bx0, _, bx1, _ = self.hud.canvas.coords(self.hud.items['air_bar'])
        self.assertAlmostEqual(bx1 - bx0, (x1 - x0) * .25, delta=2)
        self.assertEqual(self.hud.canvas.itemcget(self.hud.items['air_bar'], 'fill'),
                         ov.hexc(ov.WHITE))

    def test_air_edge_thickens_and_turns_with_the_air_state(self):
        self.hud.update(snap(oxygen=17.2, air_percent=54, air_state='normal'))
        self.root.update()
        panel = self.hud.items['air_panel']
        self.assertEqual(self.hud.canvas.itemcget(panel, 'outline'), ov.hexc(ov.CYAN))
        self.assertEqual(int(float(self.hud.canvas.itemcget(panel, 'width'))), 4)
        self.hud.update(snap(oxygen=.5, air_percent=2, air_state='critical'))
        self.root.update()
        self.assertEqual(self.hud.canvas.itemcget(panel, 'outline'), ov.hexc(ov.PINK))
        self.assertGreaterEqual(int(float(self.hud.canvas.itemcget(panel, 'width'))), 6)
        self.assertEqual(self.hud.canvas.itemcget(self.hud.items['air_state'], 'text'),
                         'CRITICAL')
        self.hud.update(snap(oxygen=12, air_percent=38, air_state='reserve'))
        self.root.update()
        self.assertEqual(self.hud.canvas.itemcget(panel, 'outline'), ov.hexc(ov.AMBER))
        self.assertGreaterEqual(int(float(self.hud.canvas.itemcget(panel, 'width'))), 6)
        self.assertEqual(self.hud.canvas.itemcget(self.hud.items['air_state'], 'text'),
                         'LOW AIR')

    def test_content_sits_inside_its_card_without_clipping(self):
        self.hud.update(snap(phase='paused', oxygen=123.0, air_percent=100.0,
                             bank=1234567, bonus_pot=99999, depth=12, multiplier=7,
                             hud_message='PAUSED — ENTER TO RESUME'))
        self.root.update()
        cards = {'air': ('air_label', 'air_value', 'air_detail'),
                 'cash': ('cash_label', 'bank_value', 'bank_detail'),
                 'status': ('status',), 'message': ('message',)}
        for card, names in cards.items():
            lx, ly, lw, lh = self.hud.local[card]
            for name in names:
                bbox = self.hud.canvas.bbox(self.hud.items[name])
                self.assertIsNotNone(bbox, f'{name} painted nothing')
                x0, y0, x1, y1 = bbox
                self.assertGreaterEqual(x0, lx + 8, f'{name} clipped left')
                self.assertGreaterEqual(y0, ly + 8, f'{name} clipped top')
                self.assertLessEqual(x1, lx + lw - 8, f'{name} clipped right')
                self.assertLessEqual(y1, ly + lh - 8, f'{name} clipped bottom')
        b = self.hud.canvas.bbox
        self.assertLessEqual(b(self.hud.items['air_label'])[3],
                             b(self.hud.items['air_value'])[1],
                             'the AIR label collides with the number')
        self.assertLessEqual(b(self.hud.items['air_value'])[3],
                             self.hud.canvas.coords(self.hud.items['air_bar_bg'])[1],
                             'the air bar paints over the number')
        self.assertLessEqual(b(self.hud.items['cash_label'])[3],
                             b(self.hud.items['bank_value'])[1],
                             'the CASH label collides with the number')
        self.assertLessEqual(b(self.hud.items['bank_value'])[3],
                             b(self.hud.items['bank_detail'])[1],
                             'the cash detail paints over the number')

    def test_show_never_steals_focus_implicitly(self):
        u = ctypes.windll.user32
        self.hud.show(True)
        before = u.GetForegroundWindow()
        self.hud.show(False)
        self.root.update()
        self.hud.show(True)
        self.root.update()
        self.assertEqual(u.GetForegroundWindow(), before,
                         'show()/hide() changed the focused window')

    def test_negative_virtual_origin_paints_relative_to_the_window(self):
        screen = (-1920, 0, 3456, 1080)
        with mock.patch.object(ov, 'hud_screen', return_value=screen):
            hud = ov.Overlay(self.root)
        try:
            self.root.update()
            self.assertEqual(hud.boxes['air']['x'], -1920 + ov.PAD)
            for item in ('air_value', 'bank_value', 'air_bar_bg'):
                self.assertGreaterEqual(min(hud.canvas.coords(hud.items[item])), 0, item)
            rect = wintypes.RECT()
            ctypes.windll.user32.GetWindowRect(hud.hwnd, ctypes.byref(rect))
            self.assertEqual((rect.left, rect.top), (-1920, 0))
            self.assertEqual((rect.right, rect.bottom), (1536, 1080))
        finally:
            hud.close()

    def test_it_never_steals_focus_from_the_game(self):
        u = ctypes.windll.user32
        before = u.GetForegroundWindow()
        self.hud.update(snap(bonus_pot=40))
        self.root.update()
        after = u.GetForegroundWindow()
        self.assertNotEqual(after, self.hwnd(), 'the HUD became the focused window')
        self.assertEqual(before, after, 'showing/updating the HUD changed the focused window')

    def test_boxes_are_really_painted_and_the_rest_is_really_transparent(self):
        u = ctypes.windll.user32
        g = ctypes.windll.gdi32
        dc = u.GetDC(0)
        try:
            air = self.hud.boxes['air']
            inside = g.GetPixel(dc, air['x'] + 6, air['y'] + air['h'] - 6)
            self.assertIn(inside, (ov.BGR_PANEL, ov.BGR_BORDER),
                          f'nothing was drawn inside the air box: {inside:#08x}')
            far = ov.centre(self.hud.boxes['air'])
            outside = g.GetPixel(dc, far[0], far[1] + 200)
            self.assertNotIn(outside, (0xFFFFFF,))
            key = g.GetPixel(dc, self.hud.boxes['cash']['x'] - 8,
                             self.hud.boxes['cash']['y'] - 8)
            self.assertNotEqual(key, ov.BGR_PANEL, 'empty overlay area must be see-through')
        finally:
            u.ReleaseDC(0, dc)

    def test_update_is_cheap_and_only_repaints_on_change(self):
        self.hud.update(snap())          # settle on this state first
        before = self.hud.paints
        for _ in range(20):
            self.hud.update(snap())
        self.hud.root.update()
        self.assertEqual(self.hud.paints, before, 'identical state repainted')
        self.hud.update(snap(oxygen=3.0, air_percent=9, air_state='critical'))
        self.root.update()
        self.assertGreater(self.hud.paints, before)
        self.assertEqual(self.hud.texts['air_value'], '3s')


if __name__ == '__main__':
    unittest.main()
