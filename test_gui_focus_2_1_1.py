"""Pruebas de foco con Tk real y núcleo simulado; no usan API ni base de datos."""
import tkinter as tk
import unittest
from genni_gui import GenniWindow, ContextDialog, CONTEXT_ACK


class FakeCore:
    model = 'motor-de-prueba'

    def __init__(self, events):
        self.events = events
        self.sent = []

    def send(self, text, profile='auto'):
        self.sent.append(text)


class FocusTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.app = GenniWindow(self.root, core_factory=FakeCore)
        self.root.update()
        self.app.handle({'kind': 'ready'})
        self.app.editor.focus_force()  # Activar la ventana de prueba en Xvfb.
        self.root.update()

    def tearDown(self):
        # El núcleo real no se inició; cancelar callbacks antes de destruir Tk.
        for job in self.root.tk.splitlist(self.root.tk.call('after', 'info')):
            self.root.after_cancel(job)
        self.root.destroy()

    def key(self, key):
        self.root.update()
        target = self.root.focus_get()
        self.assertIsNotNone(target)
        target.event_generate('<KeyPress>', keysym=key)
        self.root.update()

    def assert_typing(self, expected='x'):
        self.assertIs(self.root.focus_get(), self.app.editor)
        self.assertIsNone(self.root.grab_current())
        self.key('x')
        self.assertEqual(self.app.editor_text(), expected)

    def ready(self):
        self.app.handle({'kind': 'ready'})
        self.root.update()

    def test_records_escape_restores_typing(self):
        self.app.menu_button.invoke()
        self.root.update()
        self.assertIs(self.root.focus_get(), self.app.menu.canvas)
        self.key('Escape')
        self.assertIsNone(self.app.menu.popup)
        self.assert_typing()

    def test_records_keyboard_selection_preserves_draft_and_typing(self):
        self.key('a')
        self.app.menu_button.invoke()
        self.root.update()
        self.key('Down')
        self.key('Return')
        self.assertEqual(self.app.core.sent, ['/memoria'])
        self.assertFalse(self.app.ready)
        self.assert_typing('ax')  # También se puede redactar mientras responde.
        self.ready()
        self.key('b')
        self.assertEqual(self.app.editor_text(), 'axb')

    def test_records_mouse_selection(self):
        self.app.menu_button.invoke()
        self.root.update()
        menu = self.app.menu
        _, y1, y2 = menu.rows[0]
        menu.canvas.event_generate('<Button-1>', x=20, y=(y1+y2)//2)
        self.root.update()
        self.assertEqual(self.app.core.sent, ['/memoria'])
        self.assert_typing()

    def test_records_toggle_and_outside_click(self):
        self.app.menu_button.invoke()
        self.root.update()
        self.app.menu_button.invoke()
        self.root.update()
        self.assert_typing()
        self.app.menu_button.invoke()
        self.root.update()
        self.app.editor.event_generate('<ButtonPress-1>', x=5, y=5)
        self.app.editor.event_generate('<ButtonRelease-1>', x=5, y=5)
        self.root.update()
        self.assertIsNone(self.app.menu.popup)
        self.assertIs(self.root.focus_get(), self.app.editor)

    def test_records_view_action(self):
        self.app.menu_button.invoke()
        self.root.update()
        menu = self.app.menu
        menu.selected = next(i for i, row in enumerate(menu.rows) if row[0][0] == 'Limpiar solo la vista')
        self.key('Return')
        self.assertEqual(self.app.core.sent, [])
        self.assert_typing()

    def dialog_action(self, confirm=False, mouse=False):
        def interact():
            panel = self.root.focus_get()
            self.assertIsInstance(panel, tk.Canvas)
            self.assertIs(self.root.grab_current(), panel)
            if mouse:
                # Obtener los rectángulos reales del diálogo sin alterar su lógica.
                for item in panel.find_withtag('button'):
                    if panel.type(item) == 'text' and panel.itemcget(item, 'text') == ('Nuevo contexto' if confirm else 'Cancelar'):
                        x, y = map(int, panel.coords(item))
                        panel.event_generate('<ButtonPress-1>', x=x, y=y)
                        panel.event_generate('<ButtonRelease-1>', x=x, y=y)
                        return
                self.fail('No se encontró el botón del diálogo')
            else:
                if confirm:
                    panel.event_generate('<KeyPress>', keysym='Right')
                panel.event_generate('<KeyPress>', keysym='Return' if confirm else 'Escape')
        self.root.after(50, interact)
        self.app.new_button.invoke()
        self.root.update()

    def test_context_cancel_keyboard(self):
        self.key('a')
        self.dialog_action()
        self.assertEqual(self.app.core.sent, [])
        self.assert_typing('ax')

    def test_context_confirm_keyboard(self):
        self.key('a')
        self.dialog_action(confirm=True)
        self.assertEqual(self.app.core.sent, ['/contexto_nuevo'])
        self.assert_typing('ax')
        self.app.handle({'kind': 'output', 'text': CONTEXT_ACK})
        self.ready()
        self.assertIsNone(self.app.context_output)
        self.key('b')
        self.assertEqual(self.app.editor_text(), 'axb')

    def test_context_mouse_cancel(self):
        self.dialog_action(mouse=True)
        self.assertEqual(self.app.core.sent, [])
        self.assert_typing()

    def test_context_mouse_confirm(self):
        self.dialog_action(confirm=True, mouse=True)
        self.assertEqual(self.app.core.sent, ['/contexto_nuevo'])
        self.assert_typing()

    def test_speed_keeps_focus(self):
        self.app.speed_button.invoke()
        self.root.update()
        self.key('Down')
        self.key('Return')
        self.assert_typing()


if __name__ == '__main__':
    unittest.main()
