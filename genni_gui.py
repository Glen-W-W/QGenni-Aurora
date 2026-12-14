"""Interfaz local y separada para QGenni 0.7.4a. Solo biblioteca estándar."""
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk, font as tkfont
from response_profiles import PROFILES

ROOT = Path(__file__).resolve().parent
from engine import DEFAULT_MODEL, selected_backend
from groq_backend import MODEL as GROQ_MODEL
BG = '#191919'
CARD = '#303030'
INK = '#efefef'
MUTED = '#a4a4a4'
ACCENT = '#ededed'
LINE = '#3b3b3b'
CONTEXT_ACK = '[Contexto reciente reiniciado para este diálogo. Historial y registros conservados; los autoexámenes pueden seguir consultándolos.]'


def enable_dpi_awareness():
    """Evita que Windows amplíe un bitmap de la ventana. Antes de crear Tk."""
    if sys.platform != 'win32':
        return
    import ctypes
    try:
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except (AttributeError, OSError):
        pass
    try:
        # System DPI awareness es suficiente si no está disponible Per-Monitor V2.
        if ctypes.windll.shcore.SetProcessDpiAwareness(1) == 0:
            return
    except (AttributeError, OSError):
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass


def rounded(canvas, x1, y1, x2, y2, radius, fill, tag):
    r = max(1, min(radius, (x2-x1)/2, (y2-y1)/2))
    return canvas.create_polygon(
        x1+r,y1, x2-r,y1, x2,y1, x2,y1+r, x2,y2-r, x2,y2,
        x2-r,y2, x1+r,y2, x1,y2, x1,y2-r, x1,y1+r, x1,y1,
        smooth=True, splinesteps=24, fill=fill, outline='', tags=tag)


class UserBubble(tk.Canvas):
    """Una burbuja del tamaño del mensaje, no una franja de todo el ancho."""
    def __init__(self, parent, text, font, px):
        super().__init__(parent, bg=BG, bd=0, highlightthickness=0,
                         width=1, height=1)
        self.text, self.font, self.px = text, font, px
        self.menu = tk.Menu(self, tearoff=False)
        self.menu.add_command(label='Copiar mensaje', command=self.copy)
        self.bind('<Button-3>', self.open_menu)
        self.bind('<Control-c>', lambda e: self.copy())

    def copy(self):
        self.clipboard_clear()
        self.clipboard_append(self.text)

    def open_menu(self, event):
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()

    def layout(self, available):
        p = self.px
        inset, vertical = p(15), p(10)
        limit = max(p(60), min(p(560), int(available * .78)))
        natural = max((self.font.measure(line) for line in self.text.split('\n')), default=0)
        width = max(p(55), min(limit, natural + 2*inset + p(4)))
        self.delete('all')
        item = self.create_text(inset, vertical, anchor='nw', fill=INK,
                                text=self.text, font=self.font,
                                width=max(1, width-2*inset))
        bbox = self.bbox(item)
        height = max(p(42), bbox[3] + vertical + p(1))
        self.configure(width=width, height=height)
        rounded(self, 0, 0, width, height, p(26), CARD, 'bubble')
        self.tag_lower('bubble')


class SendButton(tk.Canvas):
    def __init__(self, parent, command, px):
        self.px, self.command = px, command
        self.enabled = False
        self.hover = False
        n = px(36)
        super().__init__(parent, width=n, height=n, bg=CARD, bd=0,
                         highlightthickness=0, takefocus=1)
        self.bind('<Button-1>', self.invoke)
        self.bind('<Return>', self.invoke)
        self.bind('<space>', self.invoke)
        self.bind('<Enter>', lambda e: self.set_hover(True))
        self.bind('<Leave>', lambda e: self.set_hover(False))
        self.bind('<FocusIn>', lambda e: self.draw())
        self.bind('<FocusOut>', lambda e: self.draw())
        self.draw()

    def set_hover(self, value):
        self.hover = value
        self.draw()

    def set_enabled(self, value):
        self.enabled = bool(value)
        self.configure(cursor='hand2' if self.enabled else '', takefocus=int(self.enabled))
        self.draw()

    def invoke(self, event=None):
        if self.enabled:
            self.command()
        return 'break'

    def draw(self):
        p = self.px
        n = p(36)
        self.delete('all')
        bg = ('#ffffff' if self.hover else ACCENT) if self.enabled else '#464646'
        fg = BG if self.enabled else '#858585'
        self.create_oval(p(1), p(1), n-p(1), n-p(1), fill=bg, outline='')
        self.create_line(p(18), p(26), p(18), p(10), fill=fg, width=p(2), capstyle='round')
        self.create_line(p(11), p(17), p(18), p(10), p(25), p(17),
                         fill=fg, width=p(2), capstyle='round', joinstyle='round')
        if self.enabled and self.focus_get() is self:
            self.create_oval(p(1),p(1),n-p(1),n-p(1),outline='#8bb5e8',width=p(2))



class RecordsMenu:
    """Menú superpuesto dentro de la ventana principal, sin Toplevel ni grab."""
    SURFACE = '#272727'
    BORDER = '#3d3d3d'
    HOVER = '#393939'
    DISABLED = '#777777'
    TRANSPARENT = '#010203'

    def __init__(self, root, anchor, px, entries, editor):
        self.root, self.anchor, self.p = root, anchor, px
        self.editor = editor
        # entries: (etiqueta, acción, requiere núcleo listo); None separa grupos.
        self.entries = entries
        self.popup = self.canvas = None
        self.rows = []
        self.ready = False
        self.ended = False
        self.selected = None
        self.previous_focus = None
        self.width = px(250)
        self.font = tkfont.Font(root=root, family='Segoe UI', size=11)
        root.bind('<ButtonPress-1>', self.outside_click, add='+')

    def enabled(self, entry):
        requirement = entry[2]
        return (self.ready or (requirement == 'view' and self.ended)
                or requirement == 'always')

    def set_ready(self, ready, ended=False):
        self.ready, self.ended = ready, ended
        if self.popup is not None:
            if self.selected is not None and not self.enabled(self.rows[self.selected][0]):
                self.selected = None
            self.draw()

    def show(self):
        if self.popup is not None:
            self.hide()
            return
        p = self.p
        self.previous_focus = self.root.focus_get()
        self.width = min(max(p(230), max(self.font.measure(e[0]) for e in self.entries if e) + p(46)),
                         max(1, self.root.winfo_width() - p(8)))
        self.rows, self.separators = [], []
        y = p(7)
        count = sum(entry is not None for entry in self.entries)
        separators = sum(entry is None for entry in self.entries)
        available = self.root.winfo_height() - p(4) - p(14) - separators * p(11)
        row_h = min(max(p(32), self.font.metrics('linespace') + p(12)),
                    max(self.font.metrics('linespace') + p(4), available // max(1, count)))
        for entry in self.entries:
            if entry is None:
                self.separators.append(y + p(5))
                y += p(11)
            else:
                self.rows.append((entry, y, y + row_h))
                y += row_h
        self.height = y + p(7)
        c = self.popup = self.canvas = tk.Canvas(self.root, bg=BG, bd=0,
                    highlightthickness=0, takefocus=1, width=self.width, height=self.height)
        c.bind('<Motion>', self.motion)
        c.bind('<Leave>', self.leave)
        c.bind('<Button-1>', self.click)
        c.bind('<Escape>', lambda e: self.dismiss())
        c.bind('<Up>', lambda e: self.move(-1))
        c.bind('<Down>', lambda e: self.move(1))
        c.bind('<Tab>', lambda e: self.move(-1 if e.state & 1 else 1))
        c.bind('<Return>', lambda e: self.activate())
        c.bind('<space>', lambda e: self.activate())
        c.bind('<FocusOut>', lambda e: self.root.after_idle(self.check_focus, c))
        self.selected = None
        self.draw()
        x = self.anchor.winfo_rootx() - self.root.winfo_rootx() + self.anchor.winfo_width() - self.width
        y = self.anchor.winfo_rooty() - self.root.winfo_rooty()
        below = y + self.anchor.winfo_height() + p(5)
        y = below if below + self.height <= self.root.winfo_height() else y - self.height - p(5)
        x = max(p(4), min(x, self.root.winfo_width() - self.width - p(4)))
        y = max(p(2), min(y, self.root.winfo_height() - self.height - p(2)))
        c.place(x=x, y=y, width=self.width, height=self.height)
        c.tk.call('raise', c._w)
        c.focus_set()

    def draw(self):
        c, p = self.canvas, self.p
        c.delete('all')
        rounded(c, 0, 0, self.width, self.height, p(15), self.BORDER, 'surface')
        rounded(c, p(1), p(1), self.width-p(1), self.height-p(1), p(14), self.SURFACE, 'surface')
        for y in self.separators:
            c.create_line(p(12), y, self.width-p(12), y, fill=self.BORDER)
        for i, (entry, y1, y2) in enumerate(self.rows):
            active = self.enabled(entry)
            if active and i == self.selected:
                rounded(c, p(5), y1, self.width-p(5), y2, p(8), self.HOVER, 'hover')
            c.create_text(p(15), (y1+y2)/2, text=entry[0], anchor='w',
                          font=self.font, fill=INK if active else self.DISABLED)

    def row_at(self, x, y):
        if not (0 <= x < self.width):
            return None
        for i, (entry, y1, y2) in enumerate(self.rows):
            if y1 <= y < y2 and self.enabled(entry):
                return i
        return None

    def motion(self, event):
        index = self.row_at(event.x, event.y)
        if self.selected != index:
            self.selected = index
            self.canvas.configure(cursor='hand2' if index is not None else '')
            self.draw()

    def leave(self, _event):
        if self.popup is not None and self.selected is not None:
            self.selected = None
            self.draw()

    def click(self, event):
        if self.popup is None:
            return 'break'
        x = event.x_root - self.canvas.winfo_rootx()
        y = event.y_root - self.canvas.winfo_rooty()
        self.selected = self.row_at(x, y)
        if self.selected is not None:
            return self.activate()
        if not (0 <= x < self.width and 0 <= y < self.height):
            return self.dismiss()
        return 'break'

    def move(self, direction):
        enabled = [i for i, row in enumerate(self.rows) if self.enabled(row[0])]
        if enabled:
            if self.selected not in enabled:
                self.selected = enabled[0 if direction > 0 else -1]
            else:
                self.selected = enabled[(enabled.index(self.selected) + direction) % len(enabled)]
            self.draw()
        return 'break'

    def activate(self):
        if self.selected is not None:
            entry = self.rows[self.selected][0]
            if self.enabled(entry):
                self.hide()
                entry[1]()
        return 'break'

    def check_focus(self, pop):
        if self.popup is pop:
            target = self.root.focus_get()
            if target is not self.canvas:
                self.hide(restore=target is None or target is self.root)

    def dismiss(self):
        self.hide()
        return 'break'

    def outside_click(self, event):
        if self.popup is not None and event.widget not in (self.canvas, self.anchor):
            self.hide()

    def hide(self, restore=True):
        c = self.popup
        if c is None:
            return
        self.popup = self.canvas = None
        self.selected = None
        c.destroy()
        if restore and self.editor.winfo_exists():
            self.editor.focus_set()


class SpeedMenu(RecordsMenu):
    """El selector de velocidad comparte el mecanismo de foco de Registros."""


class ContextDialog:
    """Confirmación modal local, con la misma superficie que el menú Registros."""
    SURFACE = RecordsMenu.SURFACE
    BORDER = RecordsMenu.BORDER

    def __init__(self, root, px, editor=None):
        self.root, self.p = root, px
        self.editor = editor
        self.result = False
        self.selected = 'cancel'
        self.hover = None
        self.pressed = None
        self.previous_focus = root.focus_get()
        p = px
        root.update_idletasks()
        self.width = min(p(440), max(p(300), root.winfo_width() - p(28)))
        self.window = self.canvas = c = tk.Canvas(root, width=self.width, height=p(180), bg=BG,
                                                  bd=0, highlightthickness=0, takefocus=1)
        self.title_font = tkfont.Font(root=root, family='Segoe UI', size=15, weight='bold')
        self.body_font = tkfont.Font(root=root, family='Segoe UI', size=11)
        self.button_font = tkfont.Font(root=root, family='Segoe UI', size=10, weight='bold')
        left = p(23)
        title = c.create_text(left, p(22), anchor='nw', text='¿Iniciar un nuevo contexto?',
                              fill=INK, font=self.title_font, width=self.width-2*left)
        body_y = c.bbox(title)[3] + p(12)
        body = c.create_text(left, body_y, anchor='nw', fill=MUTED, font=self.body_font,
                             text='Se reiniciará el contexto reciente de la conversación. Tus recuerdos y el historial guardado se conservan.',
                             width=self.width-2*left)
        button_y = c.bbox(body)[3] + p(23)
        h = p(38)
        confirm_w = max(p(137), self.button_font.measure('Nuevo contexto') + p(24))
        cancel_w = max(p(90), self.button_font.measure('Cancelar') + p(24))
        right = self.width - left
        self.buttons = {
            'confirm': (right-confirm_w, button_y, right, button_y+h),
            'cancel': (right-confirm_w-p(8)-cancel_w, button_y, right-confirm_w-p(8), button_y+h),
        }
        self.height = button_y + h + p(22)
        c.configure(height=self.height)
        rounded(c, 0, 0, self.width, self.height, p(19), self.BORDER, 'surface')
        rounded(c, p(1), p(1), self.width-p(1), self.height-p(1), p(18), self.SURFACE, 'surface')
        c.tag_lower('surface')
        # tag_lower preserves the order of both background shapes.
        self.draw_buttons()
        c.bind('<Motion>', self.motion)
        c.bind('<Leave>', self.leave)
        c.bind('<ButtonPress-1>', self.press)
        c.bind('<ButtonRelease-1>', self.release)
        c.bind('<Escape>', lambda e: self.finish(False))
        c.bind('<Tab>', self.toggle)
        c.bind('<ISO_Left_Tab>', self.toggle)
        c.bind('<Left>', self.toggle)
        c.bind('<Right>', self.toggle)
        c.bind('<Return>', lambda e: self.finish(self.selected == 'confirm'))
        c.bind('<space>', lambda e: self.finish(self.selected == 'confirm'))
        c.bind('<Alt-F4>', lambda e: self.finish(False))

    def draw_buttons(self):
        c, p = self.canvas, self.p
        c.delete('button')
        for key, coords in self.buttons.items():
            x1, y1, x2, y2 = coords
            primary = key == 'confirm'
            fill = ('#ffffff' if self.hover == key else ACCENT) if primary else ('#454545' if self.hover == key else '#343434')
            if self.selected == key:
                rounded(c, x1-p(2), y1-p(2), x2+p(2), y2+p(2), p(13), '#8bb5e8', 'button')
                rounded(c, x1-p(1), y1-p(1), x2+p(1), y2+p(1), p(12), self.SURFACE, 'button')
            rounded(c, x1, y1, x2, y2, p(11), fill, 'button')
            c.create_text((x1+x2)/2, (y1+y2)/2, text='Nuevo contexto' if primary else 'Cancelar',
                          font=self.button_font, fill=BG if primary else INK, tags='button')

    def button_at(self, x, y):
        for key, (x1, y1, x2, y2) in self.buttons.items():
            if x1 <= x <= x2 and y1 <= y <= y2:
                return key
        return None

    def motion(self, event):
        key = self.button_at(event.x, event.y)
        if key != self.hover:
            self.hover = key
            self.canvas.configure(cursor='hand2' if key else '')
            self.draw_buttons()

    def leave(self, _event):
        self.hover = None
        self.draw_buttons()

    def press(self, event):
        self.pressed = self.button_at(event.x, event.y)
        if self.pressed:
            self.selected = self.pressed
            self.draw_buttons()
        return 'break'

    def release(self, event):
        key, self.pressed = self.pressed, None
        if key and key == self.button_at(event.x, event.y):
            return self.finish(key == 'confirm')
        return 'break'

    def toggle(self, _event=None):
        self.selected = 'confirm' if self.selected == 'cancel' else 'cancel'
        self.draw_buttons()
        return 'break'

    def finish(self, result):
        self.result = bool(result)
        try:
            if self.window.grab_current() is self.window:
                self.window.grab_release()
            self.window.destroy()
        except tk.TclError:
            pass
        return 'break'

    def ask(self):
        panel = self.window
        try:
            panel.place(relx=.5, rely=.5, anchor='center', width=self.width, height=self.height)
            panel.tk.call('raise', panel._w)
            self.root.update_idletasks()
            panel.grab_set()
            panel.focus_set()
            self.root.wait_window(panel)
        except tk.TclError:
            self.finish(False)
        finally:
            try:
                target = self.editor if self.editor is not None else self.previous_focus
                if target is not None and target.winfo_exists():
                    target.focus_set()
            except tk.TclError:
                pass
        return self.result


class Toast:
    """Aviso no modal dentro de la ventana; nunca toma el foco ni altera el chat."""
    def __init__(self, root, px, anchor):
        self.root, self.p, self.anchor = root, px, anchor
        self.canvas = tk.Canvas(root, bg=BG, bd=0, highlightthickness=0,
                                takefocus=0, width=1, height=1)
        self.title_font = tkfont.Font(root=root, family='Segoe UI', size=11, weight='bold')
        self.body_font = tkfont.Font(root=root, family='Segoe UI', size=10)
        self.job = None
        self.message = None
        self.canvas.bind('<Button-1>', lambda e: self.hide())

    def show(self, title, detail, duration=4000):
        self.hide()
        self.message = (title, detail)
        self.layout()
        self.job = self.root.after(duration, self.expire)

    def layout(self):
        if self.message is None:
            return
        p, c = self.p, self.canvas
        title, detail = self.message
        margin = p(20)
        width = max(p(120), min(p(330), self.root.winfo_width() - 2*margin))
        c.delete('all')
        left = p(47)
        wrap = max(1, width-left-p(15))
        t = c.create_text(left, p(13), anchor='nw', font=self.title_font,
                          text=title, fill=INK, width=wrap)
        b = c.create_text(left, c.bbox(t)[3]+p(4), anchor='nw', font=self.body_font,
                          text=detail, fill=MUTED, width=wrap)
        height = max(p(68), c.bbox(b)[3]+p(13))
        rounded(c, 0, 0, width, height, p(15), '#3d3d3d', 'surface')
        rounded(c, p(1), p(1), width-p(1), height-p(1), p(14), '#272727', 'surface')
        c.tag_lower('surface')
        c.create_oval(p(14), p(14), p(35), p(35), fill='#29483b', outline='')
        c.create_line(p(19),p(24),p(23),p(28),p(30),p(20), fill='#9ddbb9',
                      width=p(2), capstyle='round', joinstyle='round')
        c.configure(width=width, height=height)
        # Esquina superior derecha, debajo de los botones del encabezado.
        y = self.anchor.winfo_y() + self.anchor.winfo_height() + p(12)
        c.place(relx=1, x=-margin, y=y, anchor='ne', width=width, height=height)
        c.tk.call('raise', c._w)

    def expire(self):
        self.job = None
        self.hide()

    def hide(self):
        if self.job is not None:
            self.root.after_cancel(self.job)
            self.job = None
        self.message = None
        self.canvas.place_forget()


class CoreProcess:
    def __init__(self, events, root=ROOT, model=None):
        self.events = events
        backend = selected_backend()
        self.model = GROQ_MODEL if backend == 'groq' else (model or os.environ.get('GENNI_MODEL', '').strip() or DEFAULT_MODEL)
        env = os.environ.copy()
        env.update(GENNI_BACKEND=backend, GENNI_MANAGED_SESSION='1',
                   PYTHONIOENCODING='utf-8', PYTHONUTF8='1')
        if backend == 'local':
            env['GENNI_MODEL'] = self.model
            env.pop('GROQ_API_KEY', None)
        exe = Path(sys.executable)
        if exe.name.lower() == 'pythonw.exe':
            exe = exe.with_name('python.exe')
        self.process = subprocess.Popen(
            [str(exe), '-u', str(root / 'genni_gui_bridge.py')], cwd=root,
            env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace',
            bufsize=1, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for line in self.process.stdout:
                try:
                    event = json.loads(line)
                    if not isinstance(event, dict) or 'kind' not in event:
                        raise ValueError('Evento inválido')
                except (ValueError, TypeError):
                    event = {'kind': 'output', 'text': line}
                self.events.put(event)
        finally:
            self.process.stdout.close()
            code = self.process.wait()
            self.events.put({'kind': 'ended', 'code': code})

    def send(self, text, profile='auto'):
        if self.process.poll() is not None:
            raise RuntimeError('El núcleo no está activo.')
        self.process.stdin.write(json.dumps({'text': text, 'profile': profile}, ensure_ascii=True) + '\n')
        self.process.stdin.flush()


class GenniWindow:
    """Una conversación, un compositor multilínea y un menú de registros."""
    def __init__(self, root, core_factory=CoreProcess):
        self.root = root
        self.events = queue.Queue()
        self.core = None
        self.ready = False
        self.closing = False
        self.ended = False
        self.started = None
        self.profile = 'auto'
        self.startup = True
        self.warming_since = None
        self.lifecycle_error = None
        self.startup_text = ''
        self.mode_tag = 'system'
        self.context_output = None
        self.context_failed = False
        self.resize_job = None
        self.layout_job = None
        self.bubbles = []
        self.scale = max(.75, min(3.0, root.winfo_fpixels('1i') / 96.0))
        self.p = lambda n: max(1, round(n * self.scale))
        self.body_font = tkfont.Font(root=root, family='Segoe UI', size=12)
        root.title('Genni')
        root.geometry(f'{self.p(1040)}x{self.p(740)}')
        root.minsize(self.p(440), self.p(390))
        root.configure(bg=BG)
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.make_ui()
        try:
            self.core = core_factory(self.events)
            self.model_text.set(self.core.model + (' · Remoto' if selected_backend() == 'groq' else ' · Local'))
        except (OSError, ValueError) as exc:
            self.append(f'No se pudo iniciar Genni: {exc}\n', 'error')
            self.ended = True
            self.status.set('Error de inicio')
        self.root.after(35, self.poll)

    def label(self, parent, text='', size=11, fg=INK, bg=BG, bold=False, **kw):
        return tk.Label(parent, text=text, bg=bg, fg=fg,
                        font=('Segoe UI', size, 'bold' if bold else 'normal'), **kw)

    def button(self, parent, text, command, **kw):
        colors = dict(bg=BG, fg=INK, activebackground=CARD, activeforeground=INK)
        colors.update(kw)
        return tk.Button(parent, text=text, command=command, bd=0, relief='flat',
                         font=('Segoe UI', 10), cursor='hand2', padx=self.p(10), pady=self.p(6),
                         highlightthickness=0,
                         disabledforeground='#777777', **colors)

    def make_ui(self):
        r, p = self.root, self.p
        r.grid_columnconfigure(0, weight=1)
        r.grid_rowconfigure(1, weight=1, minsize=p(50))
        header = tk.Frame(r, bg=BG)
        header.grid(row=0, column=0, sticky='ew', padx=p(22), pady=(p(14), p(7)))
        title = tk.Frame(header, bg=BG)
        title.pack(side='left')
        self.label(title, 'Genni', 19, bold=True, anchor='w').pack(anchor='w')
        self.model_text = tk.StringVar(value=DEFAULT_MODEL)
        self.label(title, size=9, fg=MUTED, textvariable=self.model_text).pack(anchor='w')
        self.menu_button = self.button(header, 'Registros  ▾', self.open_menu)
        self.menu_button.pack(side='right')
        self.new_button = self.button(header, '+  Nuevo contexto', self.new_context)
        self.new_button.pack(side='right', padx=(0, p(4)))
        entries = [(caption, lambda c=command: self.submit(c), 'ready')
                   for caption, command in [('Memoria', '/memoria'), ('Historial de memoria', '/historial'), ('Memoria automática', '/memoria_auto'), ('Creencias', '/creencias'),
                       ('Preferencias', '/preferencias'), ('Estados internos', '/estado_interno'),
                       ('Autoconocimiento', '/autoconocimiento'), ('Personalidad', '/personalidad'),
                       ('Diario de reflexión', '/diario_reflexion'), ('Rendimiento', '/rendimiento')]]
        entries += [None, ('Limpiar solo la vista', self.clear_view, 'view'),
                    ('Diagnóstico de inicio', self.show_startup, 'always')]
        self.toast = Toast(r, p, header)

        # La barra oscura tiene solo el indicador, sin las flechas de Windows.
        style = ttk.Style(r)
        style.theme_use('clam')
        style.layout('Chat.Vertical.TScrollbar', [
            ('Vertical.Scrollbar.trough', {'sticky': 'ns', 'children': [
                ('Vertical.Scrollbar.thumb', {'expand': '1', 'sticky': 'nswe'})]})])
        style.configure('Chat.Vertical.TScrollbar', background='#454545',
                        troughcolor=BG, bordercolor=BG, lightcolor='#454545',
                        darkcolor='#454545', gripcount=0, width=p(8), relief='flat')
        style.map('Chat.Vertical.TScrollbar', background=[('active', '#666666')])

        self.transcript = tk.Frame(r, bg=BG)
        self.transcript.grid(row=1, column=0, sticky='nsew', padx=p(18), pady=(p(6), 0))
        self.transcript.grid_columnconfigure(0, weight=1)
        self.transcript.grid_rowconfigure(0, weight=1)
        self.scroll = ttk.Scrollbar(self.transcript, orient='vertical', style='Chat.Vertical.TScrollbar')
        # Mantener el espacio del scrollbar evita que salte el ancho del texto.
        self.scroll_slot = tk.Frame(self.transcript, bg=BG, width=p(9))
        self.scroll_slot.grid(row=0, column=1, sticky='ns')
        self.chat = tk.Text(self.transcript, bg=BG, fg=INK, bd=0, highlightthickness=0,
                            wrap='word', width=1, height=1, padx=p(7), pady=p(12),
                            font=self.body_font, spacing2=p(4), state='disabled',
                            selectbackground='#505050', yscrollcommand=self.sync_scroll)
        self.chat.grid(row=0, column=0, sticky='nsew')
        self.scroll.configure(command=self.chat.yview)
        self.chat.tag_configure('user_line', justify='right', rmargin=p(3), spacing1=p(14), spacing3=p(16))
        self.chat.tag_configure('speaker', foreground=INK, font=('Segoe UI', 11, 'bold'), spacing1=p(5), spacing3=p(4))
        self.chat.tag_configure('assistant', foreground=INK, spacing3=p(3))
        self.chat.tag_configure('system', foreground=MUTED, font=('Segoe UI', 10), spacing2=p(2))
        self.chat.tag_configure('error', foreground='#ffb6a1', font=('Segoe UI', 10))
        self.chat.bind('<Configure>', self.adjust_chat, add='+')

        # El compositor se dibuja como una superficie redondeada, sin bordes nativos.
        self.footer = tk.Frame(r, bg=BG)
        self.footer.grid(row=2, column=0, sticky='ew', padx=p(18), pady=(p(10), p(10)))
        self.footer.grid_columnconfigure(0, weight=1)
        self.composer = tk.Canvas(self.footer, bg=BG, height=p(100), bd=0, highlightthickness=0)
        self.composer.grid(row=0, column=0, sticky='ew')
        box = tk.Frame(self.composer, bg=CARD)
        self.composer_inner = box
        self.composer_window = self.composer.create_window(p(15), p(10), anchor='nw', window=box)
        box.grid_columnconfigure(0, weight=1)
        self.editor = tk.Text(box, bg=CARD, fg=INK, insertbackground=INK, width=1,
                              height=1, wrap='word', font=self.body_font, undo=True,
                              bd=0, highlightthickness=0, padx=p(2), pady=p(5),
                              selectbackground='#555555')
        self.editor.grid(row=0, column=0, sticky='ew')
        self.placeholder = self.label(box, 'Escribe un mensaje…', 12, MUTED, CARD)
        self.placeholder.bind('<Button-1>', lambda e: self.editor.focus_set())
        self.editor.bind('<Return>', self.on_enter)
        self.editor.bind('<Shift-Return>', self.insert_newline)
        self.editor.bind('<Control-Return>', self.on_enter)
        self.editor.bind('<<Modified>>', self.on_modified)
        self.editor.bind('<Configure>', self.schedule_editor_resize, add='+')
        controls = tk.Frame(box, bg=CARD)
        controls.grid(row=1, column=0, sticky='ew', pady=(p(5), 0))
        self.status = tk.StringVar(value='Conectando con Genni…')
        self.label(controls, size=9, fg=MUTED, bg=CARD, textvariable=self.status).pack(side='left', padx=p(2))
        self.send_button = SendButton(controls, self.submit, p)
        self.send_button.pack(side='right')
        self.speed_button = self.button(controls, 'Equilibrado  ▾', self.open_speed,
                                        bg=CARD, activebackground='#414141')
        self.speed_button.pack(side='right', padx=(0, p(5)))
        self.menu = RecordsMenu(r, self.menu_button, p, entries, self.editor)
        self.speed_menu = SpeedMenu(r, self.speed_button, p, self.speed_entries(), self.editor)
        self.label(self.footer, 'Enter para enviar  ·  Shift + Enter para nueva línea', 9, MUTED).grid(row=1, column=0, pady=(p(6), 0))
        self.composer.bind('<Configure>', self.schedule_composer, add='+')
        box.bind('<Configure>', self.schedule_composer, add='+')
        r.bind('<Configure>', self.center_columns, add='+')
        self.refresh_editor()
        self.set_ready(False)
        self.editor.focus_set()

    def sync_scroll(self, first, last):
        self.scroll.set(first, last)
        if float(first) <= 0 and float(last) >= .999:
            self.scroll.place_forget()
        else:
            # La barra pertenece al historial, pero no modifica su geometría.
            self.scroll.place(in_=self.scroll_slot, relx=0, rely=0, relwidth=1, relheight=1)

    def schedule_composer(self, _event=None):
        if self.layout_job is None:
            self.layout_job = self.root.after_idle(self.draw_composer)

    def draw_composer(self):
        self.layout_job = None
        p = self.p
        width = self.composer.winfo_width()
        if width < p(40):
            return
        inner = width - p(30)
        if int(float(self.composer.itemcget(self.composer_window, 'width'))) != inner:
            self.composer.itemconfigure(self.composer_window, width=inner)
        height = self.composer_inner.winfo_reqheight() + p(22)
        if int(float(self.composer.cget('height'))) != height:
            self.composer.configure(height=height)
        self.composer.delete('surface')
        rounded(self.composer, 0, 0, width, height, p(32), CARD, 'surface')
        self.composer.tag_lower('surface')

    def center_columns(self, event):
        if event.widget is not self.root:
            return
        self.menu.hide()
        self.speed_menu.hide()
        # Ancho de lectura constante en unidades lógicas, con adaptación a la ventana.
        pad = max(self.p(14), (event.width - self.p(790)) // 2)
        self.transcript.grid_configure(padx=pad)
        self.footer.grid_configure(padx=pad)
        self.toast.layout()
        self.schedule_editor_resize()

    def adjust_chat(self, event):
        for bubble in self.bubbles:
            bubble.layout(event.width - self.p(18))

    def editor_text(self):
        return self.editor.get('1.0', 'end-1c')

    def on_modified(self, _event=None):
        if not self.editor.edit_modified():
            return
        self.editor.edit_modified(False)
        self.refresh_editor()

    def refresh_editor(self):
        if self.editor_text():
            self.placeholder.place_forget()
        else:
            self.placeholder.place(in_=self.editor, x=self.p(3), y=self.p(4))
        self.update_send()
        self.schedule_editor_resize()

    def schedule_editor_resize(self, _event=None):
        if self.resize_job is None:
            self.resize_job = self.root.after_idle(self.resize_editor)

    def resize_editor(self):
        self.resize_job = None
        # displaylines toma en cuenta también el ajuste automático de palabras.
        result = self.editor.count('1.0', 'end-1c', 'displaylines')
        lines = (result[0] if result else 0) + 1
        maximum = max(1, min(7, self.root.winfo_height() // self.p(100)))
        desired = max(1, min(maximum, lines))
        if int(self.editor.cget('height')) != desired:
            self.editor.configure(height=desired)
        self.editor.see('insert')
        self.schedule_composer()

    def update_send(self):
        enabled = self.ready and bool(self.editor_text().strip())
        self.send_button.set_enabled(enabled)

    def set_ready(self, value):
        self.ready = bool(value and not self.closing and not self.ended)
        self.new_button.configure(state='normal' if self.ready else 'disabled')
        self.menu.set_ready(self.ready, self.ended)
        self.speed_button.configure(state='disabled' if self.closing or self.ended else 'normal')
        self.update_send()

    def on_enter(self, _event=None):
        self.submit()
        return 'break'

    def insert_newline(self, _event=None):
        self.editor.insert('insert', '\n')
        return 'break'

    def append(self, value, tag='assistant'):
        if not value:
            return
        at_bottom = self.chat.yview()[1] >= .98
        self.chat.configure(state='normal')
        self.chat.insert('end-1c', value, tag)
        self.chat.configure(state='disabled')
        if at_bottom:
            self.chat.see('end')

    def show_user(self, text):
        if text.startswith('/'):
            self.append('\n› ' + text + '\n', 'system')
        else:
            self.chat.configure(state='normal')
            # El widget ocupa su propio párrafo, alineado a la derecha.
            if self.chat.index('end-1c') != '1.0' and self.chat.get('end-2c', 'end-1c') != '\n':
                self.chat.insert('end-1c', '\n')
            start = self.chat.index('end-1c')
            bubble = UserBubble(self.chat, text, self.body_font, self.p)
            bubble.layout(max(self.p(80), self.chat.winfo_width()-self.p(18)))
            self.bubbles.append(bubble)
            self.chat.window_create('end-1c', window=bubble)
            self.chat.insert('end-1c', '\n')
            self.chat.tag_add('user_line', start, 'end-1c')
            self.chat.configure(state='disabled')
        self.chat.see('end')

    def submit(self, value=None):
        if not self.ready or not self.core:
            return
        text = (self.editor_text() if value is None else value).strip()
        if not text:
            return
        text = text.replace('\r\n', '\n').replace('\r', '\n')
        if text.startswith('/') and '\n' in text:
            messagebox.showinfo('Genni', 'Escribe cada comando / en una sola línea.')
            return
        if text.casefold() == '/exit':
            self.close()
            return
        # No borrar el borrador hasta que el transporte acepte el mensaje.
        try:
            self.core.send(text, profile=self.profile)
        except (OSError, RuntimeError, ValueError) as exc:
            self.append(f'\nError al enviar: {exc}\n', 'error')
            self.status.set('Error de comunicación')
            return
        if value is None:
            self.editor.delete('1.0', 'end')
            self.editor.edit_reset()
            self.refresh_editor()
        if text.casefold() == '/contexto_nuevo':
            self.toast.hide()
            self.context_output = []
            self.context_failed = False
        else:
            self.show_user(text)
        self.mode_tag = 'system'
        self.started = time.monotonic()
        self.status.set('Reiniciando contexto…' if self.context_output is not None else 'Genni está respondiendo…')
        self.set_ready(False)
        self.editor.focus_set()

    def speed_entries(self):
        return [(('✓  ' if key == self.profile else '    ') + label + ' · ' + detail,
                 lambda k=key: self.select_speed(k), 'always')
                for key, (label, detail) in PROFILES.items()]

    def select_speed(self, profile):
        if profile not in PROFILES or self.closing or self.ended:
            return
        self.profile = profile
        label, detail = PROFILES[profile]
        self.speed_button.configure(text=label + '  ▾')
        self.toast.show('Modo ' + label, detail + '. Se aplica al próximo mensaje de chat.')
        self.editor.focus_set()
        # Recuperar el foco después de que Tk complete los eventos del menú.
        self.root.after_idle(self.restore_editor_after_speed)

    def restore_editor_after_speed(self):
        if not self.closing and not self.ended and self.speed_menu.popup is None and self.menu.popup is None:
            self.editor.focus_set()

    def open_speed(self):
        if self.closing or self.ended:
            return
        self.menu.hide()
        self.speed_menu.entries = self.speed_entries()
        self.speed_menu.show()

    def open_menu(self):
        self.speed_menu.hide()
        self.menu.show()

    def new_context(self):
        if not self.ready:
            return
        self.menu.hide()
        self.speed_menu.hide()
        if ContextDialog(self.root, self.p, self.editor).ask() and self.ready:
            self.submit('/contexto_nuevo')
        # Tanto cancelar como confirmar deben devolver el foco al compositor.
        if not self.closing and not self.ended:
            self.restore_editor_after_speed()
            self.root.after_idle(self.restore_editor_after_speed)

    def clear_view(self):
        if not self.ready and not self.ended:
            return
        self._clear_transcript()

    def _clear_transcript(self):
        self.chat.configure(state='normal')
        self.chat.delete('1.0', 'end')
        for bubble in self.bubbles:
            if bubble.winfo_exists():
                bubble.destroy()
        self.bubbles.clear()
        self.chat.configure(state='disabled')

    def finish_context(self, ready):
        if self.context_output is None:
            return
        output = ''.join(self.context_output)
        success = ready and not self.context_failed and output.strip() == CONTEXT_ACK
        self.context_output = None
        self.context_failed = False
        if success:
            self._clear_transcript()
            if not self.closing:
                self.toast.show('Nuevo contexto', 'Historial y recuerdos conservados.')
        else:
            # No vaciar el chat ante un error ni anunciar un reinicio sin confirmación.
            self.append('\nNo se pudo confirmar el reinicio del contexto.\n', 'error')
            if output.strip():
                self.append(output + '\n', 'system')

    def show_startup(self):
        self.append('\n' + (self.startup_text or 'No hay diagnóstico disponible.') + '\n', 'system')
        self.chat.see('end')

    def handle(self, event):
        kind = event.get('kind')
        if kind == 'warming':
            self.warming_since = time.monotonic()
            self.status.set('Cargando motor…')
        elif kind == 'unloading':
            self.warming_since = None
            self.status.set('Liberando motor…')
        elif kind == 'lifecycle_error':
            self.lifecycle_error = event.get('text', 'Error al liberar el motor.')
            self.append('\n' + self.lifecycle_error + '\n', 'error')
        elif kind == 'output':
            value = event.get('text', '')
            if self.startup:
                self.startup_text += value
            elif self.context_output is not None:
                self.context_output.append(value)
            elif value.startswith('\nGenni: '):
                self.mode_tag = 'assistant'
                self.append('Genni\n', 'speaker')
                self.append(value[len('\nGenni: '):], 'assistant')
            elif value.startswith(('\n[Propuesta #', '\n[Respuesta no guardada:', '\n[Respuesta truncada')):
                self.mode_tag = 'system'
                self.append(value, 'system')
            else:
                self.append(value, self.mode_tag)
        elif kind == 'ready':
            self.warming_since = None
            self.finish_context(ready=True)
            if self.startup:
                self.startup = False
            if self.closing:
                self.send_exit()
            else:
                elapsed = time.monotonic() - self.started if self.started is not None else None
                self.status.set('En línea · local' if elapsed is None else f'En línea · {elapsed:.1f} s')
                self.started = None
                self.set_ready(True)
        elif kind == 'error':
            if self.context_output is not None:
                self.context_failed = True
                self.context_output.append(event.get('text', ''))
            else:
                self.append(event.get('text', ''), 'error')
        elif kind == 'ended':
            self.warming_since = None
            self.finish_context(ready=False)
            self.ended = True
            self.set_ready(False)
            if self.startup and self.startup_text:
                self.append(self.startup_text, 'system')
            if self.closing:
                if self.lifecycle_error:
                    messagebox.showwarning('Genni', self.lifecycle_error, parent=self.root)
                self.root.destroy()
            else:
                self.status.set('Desconectada')
                self.append(f'\nGenni se ha detenido (código {event.get("code", "?")}). Vuelve a abrir la ventana.\n', 'system')

    def poll(self):
        for _ in range(250):
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            self.handle(event)
            if self.ended and self.closing:
                return
        if self.warming_since is not None and not self.closing and not self.ended:
            self.status.set(f'Cargando motor… {time.monotonic()-self.warming_since:.0f} s')
        if self.started is not None and not self.closing and not self.ended:
            action = 'Reiniciando contexto' if self.context_output is not None else 'Respondiendo'
            self.status.set(f'{action}… {time.monotonic()-self.started:.0f} s')
        self.root.after(35, self.poll)

    def send_exit(self):
        try:
            self.core.send('/exit')
        except (OSError, RuntimeError):
            # El evento ended cerrará la ventana cuando termine el núcleo.
            pass

    def close(self):
        self.menu.hide()
        self.speed_menu.hide()
        self.toast.hide()
        if self.ended or not self.core:
            self.root.destroy()
            return
        if self.closing:
            return
        was_ready = self.ready
        if not was_ready and not messagebox.askyesno('Cerrar Genni', 'Hay una operación en curso. ¿Cerrar al terminar para conservar el turno?'):
            return
        self.closing = True
        self.set_ready(False)
        self.status.set('Cerrando al terminar…')
        if was_ready:
            self.send_exit()


if __name__ == '__main__':
    enable_dpi_awareness()
    window = tk.Tk()
    if sys.platform == 'win32':
        try:
            import ctypes
            dpi = ctypes.windll.user32.GetDpiForWindow(ctypes.c_void_p(window.winfo_id()))
            if 72 <= dpi <= 384:
                window.tk.call('tk', 'scaling', dpi / 72.0)
        except (AttributeError, OSError, tk.TclError):
            pass
    GenniWindow(window)
    window.mainloop()
