"""Regresión de foco, con Tk real y transporte simulado (sin Ollama)."""
import tkinter as tk
from genni_gui import GenniWindow, CONTEXT_ACK


class FakeCore:
    model = 'simulado'

    def __init__(self, events):
        self.sent = []
        events.put({'kind': 'ready'})

    def send(self, text, profile='auto'):
        self.sent.append((text, profile))


def pump(root, ms=90):
    root.after(ms, root.quit)
    root.mainloop()


def key(root, keysym):
    target = root.focus_get()
    assert target is not None, 'Se perdió el foco'
    target.event_generate('<KeyPress>', keysym=keysym)
    pump(root)


def mouse(widget, x, y):
    widget.event_generate('<ButtonPress-1>', x=x, y=y,
                          rootx=widget.winfo_rootx()+x, rooty=widget.winfo_rooty()+y)


def test(scale):
    root = tk.Tk()
    root.tk.call('tk', 'scaling', scale*96/72)
    app = GenniWindow(root, FakeCore)
    root.geometry(f'{app.p(440)}x{app.p(390)}+0+0')
    pump(root)
    root.focus_force()  # Solo en el test: Xvfb no tiene gestor de ventanas.
    app.editor.focus_set()
    pump(root)
    assert app.ready and root.focus_get() is app.editor
    key(root, 'a')
    assert app.editor_text() == 'a'
    # Abrir mediante el botón, seleccionar con clic real de Tk.
    app.speed_button.invoke()
    pump(root)
    c = app.speed_menu.canvas
    assert c is not None and root.focus_get() is c
    assert root.grab_current() is None
    assert c.winfo_toplevel() is root
    _, y1, y2 = app.speed_menu.rows[0]
    mouse(c, app.p(18), (y1+y2)//2)
    pump(root)
    assert app.profile == 'fast' and app.speed_menu.popup is None
    assert root.focus_get() is app.editor and root.grab_current() is None
    assert app.editor_text() == 'a' and app.toast.canvas.winfo_ismapped()
    key(root, 'b')
    assert app.editor_text() == 'ab' and app.send_button.enabled
    key(root, 'Return')
    assert app.core.sent == [('ab', 'fast')] and not app.ready
    # Cambiar mediante teclado mientras el núcleo está ocupado.
    app.speed_button.invoke()
    pump(root)
    key(root, 'Up')
    key(root, 'Return')
    assert app.profile == 'detail' and root.focus_get() is app.editor
    assert root.grab_current() is None
    key(root, 'c')
    assert app.editor_text() == 'c' and not app.send_button.enabled
    app.events.put({'kind': 'ready'})
    pump(root)
    key(root, 'd')
    assert app.editor_text() == 'cd' and app.send_button.enabled
    # Escape no altera borrador ni perfil.
    app.speed_button.invoke()
    pump(root)
    key(root, 'Escape')
    assert app.profile == 'detail' and app.editor_text() == 'cd'
    assert root.focus_get() is app.editor
    # Clic exterior: el editor vuelve a admitir entrada.
    app.speed_button.invoke()
    pump(root)
    mouse(app.editor, app.p(8), app.p(8))
    pump(root)
    assert app.speed_menu.popup is None and root.focus_get() is app.editor
    assert root.grab_current() is None
    key(root, 'End')
    key(root, 'e')
    assert app.editor_text() == 'cde'
    key(root, 'Return')
    assert app.core.sent[-1] == ('cde', 'detail')
    app.events.put({'kind': 'ready'})
    pump(root)
    app.submit('/contexto_nuevo')
    app.events.put({'kind': 'output', 'text': CONTEXT_ACK})
    app.events.put({'kind': 'ready'})
    pump(root)
    assert app.chat.get('1.0', 'end-1c') == ''
    assert app.profile == 'detail'
    for job in root.tk.splitlist(root.tk.call('after', 'info')):
        root.after_cancel(job)
    root.destroy()
    print(f'PASS {scale:.0%}: foco, clic, teclado, Escape, borrador, cambio durante respuesta, contexto')


if __name__ == '__main__':
    for scale in (1, 1.25, 1.5, 2):
        test(scale)
