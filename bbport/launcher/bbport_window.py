"""The launcher's window. What is on it is described here, in Python; BLauncher.exe draws it
(launcher-ui: Rust and GPUI). The two talk over a pipe, one JSON object per line:

    to the window    {"w": [{"id", "k", "p", "g", "c", "add"}], "x": [ids], "cmd": [...]}
                     widgets that changed (kind, properties, place in the parent, children in order,
                     text added to a log), widgets that are gone, and one-time orders (Window.order)
    from the window  {"ev": "click" | "pick" | "text" | ..., "id": ...}

The controls work the way tkinter's do (pack, grid, place, variables, after, bind), so a page reads as it
always did. Sizes are in pixels at 100 % scale: the window scales them itself. Colours and text styles are
names; theme.rs has their looks. Without a pipe nothing is drawn and everything else works: the tests."""
import collections
import heapq
import itertools
import json
import os
import queue
import sys
import threading
import time
import types
from pathlib import Path


class TclError(RuntimeError):
    """What tkinter raises for a widget that is gone or a value that is no number."""


# ---- variables -------------------------------------------------------------------------------------

class Variable:
    empty = ''

    def __init__(self, master=None, value=None, name=None):
        self.watchers = []
        self.value = self.convert(self.empty if value is None else value)

    def convert(self, value):
        return value

    def get(self):
        return self.value

    def set(self, value):
        self.value = self.convert(value)
        for watcher in list(self.watchers):
            watcher('', '', 'write')

    def trace_add(self, _mode, callback):
        self.watchers.append(callback)
        return callback


class StringVar(Variable):
    def convert(self, value):
        return str(value)


class BooleanVar(Variable):
    empty = False

    def convert(self, value):
        return value.strip().lower() in ('1', 'true', 'yes', 'on') if isinstance(value, str) else bool(value)


class DoubleVar(Variable):
    empty = 0.0

    def get(self):
        try:
            return float(self.value)
        except (TypeError, ValueError) as error:
            raise TclError(f'expected a number but got "{self.value}"') from error


# ---- widgets ---------------------------------------------------------------------------------------

def pair(value):
    """padx/pady: one number for both sides, or (before, after)."""
    first, last = value if isinstance(value, (tuple, list)) else (value, value)
    return [round(first), round(last)]


class Widget:
    """One control. OPTIONS names what configure() takes and how the window calls it; anything else is
    refused, so a misspelt option is an error and not a control that silently looks wrong."""

    kind = 'frame'
    OPTIONS = {}

    def __init__(self, master, **options):
        self.master, self.root = master, master.root
        self.id = next(self.root.ids)
        self.kids, self.placed, self.binds, self.props = [], None, {}, {}
        self.columns, self.alive = {}, True
        master.kids.append(self)
        self.root.widgets[self.id] = self
        self.configure(**options)
        self.changed()

    # -- options
    def configure(self, **options):
        if not self.alive:
            raise TclError(f'the {self.kind} is gone')
        for name, value in options.items():
            if name not in self.OPTIONS:
                raise TclError(f'unknown option "{name}" for a {self.kind}')
            key = self.OPTIONS[name]
            if self.props.get(key) != value:
                self.props[key] = value
                self.changed()

    def cget(self, name):
        return self.props.get(self.OPTIONS[name], '')

    __getitem__ = cget

    def view(self):
        """The properties the window gets."""
        return {key: value for key, value in self.props.items() if value not in (None, '', False)}

    def changed(self):
        if self.alive:
            self.root.dirty[self.id] = self

    # -- where it is in its parent
    def pack(self, side='top', fill=None, expand=False, padx=0, pady=0, anchor=None, before=None, after=None):
        siblings = self.master.kids
        siblings.remove(self)
        near = before or after
        siblings.insert(siblings.index(near) + (after is not None) if near is not None else len(siblings), self)
        self.settle({'m': 'pack', 's': side[0], 'f': {None: '', 'none': '', 'both': 'xy'}.get(fill, fill),
                     'e': bool(expand), 'a': anchor or '', 'x': pair(padx), 'y': pair(pady)})

    def pack_configure(self, **options):
        names = {'padx': 'x', 'pady': 'y', 'side': 's', 'fill': 'f'}
        self.settle({**self.placed, **{names[key]: pair(value) if key.startswith('pad') else value
                                       for key, value in options.items()}})

    def grid(self, row=None, column=None, columnspan=None, sticky=None, padx=None, pady=None):
        given = {'r': row, 'c': column, 'n': columnspan, 'st': sticky, 'x': None if padx is None else pair(padx),
                 'y': None if pady is None else pair(pady)}
        before = self.last_grid if getattr(self, 'last_grid', None) else {
            'm': 'grid', 'r': 0, 'c': 0, 'n': 1, 'st': '', 'x': [0, 0], 'y': [0, 0]}
        self.last_grid = {**before, **{key: value for key, value in given.items() if value is not None}}
        self.settle(self.last_grid)

    def place(self, **options):
        self.settle({'m': 'place', **options})

    def settle(self, placed):
        if self.placed != placed:
            self.placed = placed
            self.changed()
        self.master.changed()

    def forget(self):
        if self.placed:
            self.placed = None
            self.master.changed()

    pack_forget = grid_forget = grid_remove = place_forget = forget

    def lift(self):
        self.master.kids.remove(self)
        self.master.kids.append(self)
        self.master.changed()

    def columnconfigure(self, column, weight=None, minsize=None, uniform=None):
        size, share = self.columns.get(column, (0, 0))
        self.columns[column] = (size if minsize is None else round(minsize), share if weight is None else weight)
        self.changed()

    def grid_size(self):
        cells = [kid.last_grid for kid in self.kids if getattr(kid, 'last_grid', None)]
        return (max((cell['c'] + cell['n'] for cell in cells), default=0),
                max((cell['r'] + 1 for cell in cells), default=0))

    def shown_kids(self):
        """The children on show, in the order the window lays them out: packed ones, then the grid's by row
        and column, then the placed ones, which lie over the others."""
        shown = [kid for kid in self.kids if kid.placed]
        order = {'pack': lambda _kid: (0, 0), 'grid': lambda kid: (kid.placed['r'], kid.placed['c'])}
        return [kid for manager in ('pack', 'grid', 'place')
                for kid in sorted((kid for kid in shown if kid.placed['m'] == manager),
                                  key=order.get(manager, order['pack']))]

    # -- what tkinter's programs ask a widget
    def winfo_children(self):
        return list(self.kids)

    def winfo_exists(self):
        return self.alive

    def winfo_manager(self):
        return self.placed['m'] if self.placed else ''

    def winfo_ismapped(self):
        return self.alive and self.placed is not None and self.master.winfo_ismapped()

    def bind(self, sequence, callback, add=None):
        if add:
            self.binds.setdefault(sequence, []).append(callback)
        else:
            self.binds[sequence] = [callback]
        self.changed()

    def fire(self, sequence, **details):
        """Runs what is bound; a widget without the binding passes a key or a click to its parent."""
        event = types.SimpleNamespace(widget=self, **details)
        for callback in list(self.binds.get(sequence, ())):
            callback(event)

    def after(self, ms, callback=None, *args):
        return self.root.after(ms, callback, *args)

    def destroy(self):
        if not self.alive:
            return
        for kid in list(self.kids):
            kid.destroy()
        self.alive = False
        self.master.kids.remove(self)
        self.master.changed()
        self.root.widgets.pop(self.id, None)
        self.root.dirty.pop(self.id, None)
        self.root.gone.append(self.id)

    # -- the window's events
    def on_click(self, _message):
        self.fire('<Button-1>', num=1)

    def on_key(self, message):
        self.fire(f'<{message["key"]}>', keysym=message['key'])


class Frame(Widget):
    """A box for other widgets. LOOK 'card', 'box' (a framed field) or 'cover' (a page over the window)."""
    OPTIONS = {'look': 'look', 'width': 'w', 'height': 'h', 'line': 'line', 'tip': 'tip'}


class Label(Widget):
    kind = 'label'
    OPTIONS = {'text': 't', 'style': 'st', 'fg': 'fg', 'wraplength': 'wrap', 'width': 'w', 'tip': 'tip',
               'one_line': 'one', 'lead': 'lead'}


class Rule(Widget):
    """An ornamental line under a heading."""
    kind = 'rule'


class Gem(Widget):
    """A small diamond: the mark of a list's point or, with 'pick', of a choice (filled when it is on)."""
    kind = 'gem'
    OPTIONS = {'fg': 'fg', 'pick': 'pick', 'on': 'on'}


class Button(Widget):
    kind = 'button'
    OPTIONS = {'text': 't', 'command': 'do', 'kind': 'look', 'state': 'state', 'width': 'w', 'tip': 'tip'}

    def view(self):
        shown = {key: value for key, value in super().view().items() if key not in ('do', 'state')}
        return {**shown, 'off': True} if not self.enabled else shown

    @property
    def text(self):
        return self.props.get('t', '')

    @property
    def state(self):
        return self.props.get('state', 'normal')

    @property
    def enabled(self):
        return self.state == 'normal'

    def invoke(self):
        if self.enabled and self.props.get('do'):
            self.props['do']()

    def on_click(self, _message):
        self.invoke()


class PlayButton(Button):
    kind = 'play'


class Switch(Widget):
    """An on/off switch of a BooleanVar. Greyed (set_enabled) it keeps its value and takes no click."""
    kind = 'switch'

    def __init__(self, master, var):
        self.var, self.enabled = var, True
        super().__init__(master)
        var.trace_add('write', lambda *_a: self.changed())

    def view(self):
        return {'on': bool(self.var.get()), 'off': not self.enabled}

    def set_enabled(self, enabled):
        self.enabled = enabled
        self.changed()

    def toggle(self):
        if self.enabled:
            self.var.set(not self.var.get())

    def on_click(self, _message):
        self.toggle()


class Typed(Widget):
    """A control whose value the player and the program can both change. The window counts what it sends; a
    value answered to an older count than its newest is dropped there, so typing fast loses no letter."""

    def __init__(self, master, var, **options):
        self.var, self.count, self.sent = var, 0, None
        super().__init__(master, **options)
        if var is not None:
            var.trace_add('write', lambda *_a: self.changed())

    def on_value(self, message):
        self.count = message['n']
        self.var.set(message['v'])


class Slider(Typed):
    kind = 'slider'
    OPTIONS = {'width': 'w'}

    def __init__(self, master, var, low, high, width=300):
        self.low, self.high = low, high
        super().__init__(master, var, width=width)

    def view(self):
        try:
            value = float(self.var.get())
        except TclError:
            value = self.low
        return {**super().view(), 'v': value, 'n': self.count, 'lo': self.low, 'hi': self.high}

    def on_value(self, message):
        self.count = message['n']
        self.var.set(round(float(message['v']), 2))


class Entry(Typed):
    kind = 'entry'
    OPTIONS = {'show': 'secret', 'width': 'w', 'state': 'state', 'style': 'st', 'hint': 'hint'}

    def __init__(self, master, textvariable=None, **options):
        super().__init__(master, StringVar() if textvariable is None else textvariable, **options)

    def view(self):
        return {**super().view(), 'v': str(self.var.get()), 'n': self.count}

    def get(self):
        return str(self.var.get())


class Combobox(Widget):
    """A dropdown of fixed choices. GREY: the indexes of the choices that cannot be picked."""
    kind = 'combo'
    OPTIONS = {'values': 'items', 'state': 'state', 'width': 'w', 'grey': 'grey'}

    def __init__(self, master, values=(), **options):
        self.index, self.other = -1, ''
        super().__init__(master, values=list(values), **options)

    def view(self):
        return {**super().view(), 'at': self.index, 't': self.get()}

    def configure(self, **options):
        if 'values' in options:
            options['values'] = list(options['values'])
        super().configure(**options)

    def current(self, index=None):
        if index is None:
            return self.index
        if index != self.index:
            self.index = index
            self.changed()
        return None

    def get(self):
        items = self.props.get('items') or []
        return items[self.index] if 0 <= self.index < len(items) else self.other

    def set(self, text):
        """Shows TEXT, also when it is none of the choices (a preset whose file is gone)."""
        items = self.props.get('items') or []
        self.index, self.other = (items.index(text), '') if text in items else (-1, text)
        self.changed()

    def on_pick(self, message):
        self.current(message['at'])
        self.fire('<<ComboboxSelected>>')
        self.changed()  # a refused choice: the window shows the old one again


class Listbox(Widget):
    kind = 'list'
    OPTIONS = {'height': 'rows'}

    def __init__(self, master, **options):
        self.items, self.index = [], None
        super().__init__(master, **options)

    def view(self):
        return {**super().view(), 'items': self.items, 'at': -1 if self.index is None else self.index}

    def insert(self, _where, *items):
        self.items.extend(items)
        self.changed()

    def delete(self, _first, _last=None):
        self.items, self.index = [], None
        self.changed()

    def get(self):
        return tuple(self.items)

    def curselection(self):
        return () if self.index is None else (self.index,)

    def selection_set(self, index):
        self.index = index
        self.changed()

    def on_pick(self, message):
        self.selection_set(message['at'])
        self.fire('<<ListboxSelect>>')


class Log(Widget):
    """Lines that only grow; the window gets just the new ones and stays at the end while it is there."""
    kind = 'log'
    KEPT = 20000  # characters more than this many lines' worth are of no use on screen

    def __init__(self, master):
        self.lines, self.fresh, self.cleared = [''], [], False
        super().__init__(master)

    def write(self, text):
        first, *rest = text.split('\n')
        self.lines[-1] += first
        self.lines.extend(rest)
        del self.lines[:-self.KEPT]
        self.fresh.append(text)
        self.changed()

    def clear(self):
        self.lines, self.fresh, self.cleared = [''], [], True
        self.changed()

    def get(self):
        return '\n'.join(self.lines)

    def take_fresh(self):
        fresh, cleared = ''.join(self.fresh), self.cleared
        self.fresh, self.cleared = [], False
        return fresh, cleared


class Bar(Widget):
    """A progress bar: set(0..1)."""
    kind = 'bar'
    OPTIONS = {'width': 'w', 'value': 'v'}

    def set(self, fraction):
        self.configure(value=round(max(0.0, min(1.0, fraction)), 4))


class Spinner(Widget):
    """A small turning ring for work of unknown length."""
    kind = 'spinner'
    OPTIONS = {'size': 'w'}


class StatusIcon(Widget):
    """One item of the ready check: a glyph with a badge for its state, the full line as its tooltip. set() takes
    the ready check's line: its first character (✓ ⚠ ✗ •) is the state."""
    kind = 'status'
    STATES = {'✓': 'ok', '⚠': 'caution', '✗': 'bad', '•': 'dim'}

    def __init__(self, master, icon):
        self.icon, self.state, self.busy, self.text = icon, '•', False, ''
        super().__init__(master)

    def view(self):
        return {'icon': self.icon, 'state': self.STATES[self.state], 'busy': self.busy, 'tip': self.text}

    def set(self, text, busy=False):
        self.state, self.text = (text[0], text[1:].strip()) if text[:1] in self.STATES else ('•', text)
        self.busy = busy
        self.changed()


class StatusLine(Widget):
    """One line of a check: the state's mark (or a spinner while it works) and the text."""
    kind = 'line'

    def __init__(self, master):
        self.state, self.busy, self.text = '•', False, ''
        super().__init__(master)

    def view(self):
        return {'t': self.text, 'state': StatusIcon.STATES[self.state], 'busy': self.busy}

    def set(self, text, busy=False):
        self.state, self.text = (text[0], text[1:].strip()) if text[:1] in StatusIcon.STATES else ('•', text)
        self.busy = busy
        self.changed()


class Tabs(Widget):
    """The Settings page's tabs, or the steps of the co-op settings (look 'steps')."""
    kind = 'tabs'
    OPTIONS = {'look': 'look'}

    def __init__(self, master, tabs, command, **options):
        self.tabs, self.command, self.active, self.greyed = list(tabs), command, None, ()
        super().__init__(master, **options)

    def view(self):
        return {**super().view(), 'items': [title for _name, title in self.tabs],
                'at': next((i for i, (name, _title) in enumerate(self.tabs) if name == self.active), -1)}

    def select(self, name):
        self.active = name
        self.changed()

    def on_pick(self, message):
        self.command(self.tabs[message['at']][0])


class Side(Widget):
    """The left column: the emblem and the name, the menu, and the picture of the night with its lantern."""
    kind = 'side'

    def __init__(self, master, entries, command, check=None, check_text=''):
        """CHECK: what a press on the version does (CHECK_TEXT says it)."""
        self.entries, self.command, self.active, self.version, self.game = list(entries), command, None, '', ''
        self.check, self.check_text, self.checking = check, check_text, False
        self.note, self.note_color = '', ''
        super().__init__(master)

    def view(self):
        return {'items': [title for _name, title in self.entries], 't': self.version, 'info': self.game,
                'tip': self.check_text if self.check else '', 'busy': self.checking,
                'hint': self.note, 'fg': self.note_color,
                'at': next((i for i, (name, _title) in enumerate(self.entries) if name == self.active), -1)}

    def visible(self):
        return [name for name, _title in self.entries]

    def set_version(self, text):
        self.version = text
        self.changed()

    def set_checking(self, checking):
        """The version's mark turns while the launcher looks for an update."""
        self.checking = checking
        self.changed()

    def set_note(self, text, color=''):
        """What the update has to say, under the version that is pressed for it."""
        self.note, self.note_color = text, color
        self.changed()

    def on_click(self, _message):
        if self.check and not self.checking:
            self.check()

    def set_game(self, text):
        self.game = text
        self.changed()

    def select(self, name):
        self.active = name
        self.changed()

    def pick(self, name):
        self.command(name)

    def on_pick(self, message):
        self.pick(self.entries[message['at']][0])


class Banner(Widget):
    """The picture over the newest patch notes, with the release and its title on its dark side."""
    kind = 'banner'
    OPTIONS = {'meta': 'info', 'title': 't'}


class Scroll(Widget):
    """A page that scrolls when it is taller than the window."""
    kind = 'scroll'


class Toplevel(Widget):
    """A dialog. It lies over the launcher, which waits behind it until the dialog is closed."""
    kind = 'dialog'
    OPTIONS = {'title': 't', 'width': 'w'}

    def __init__(self, master, **options):
        super().__init__(master.root, **options)
        self.settle({'m': 'place'})
        self.bind('<Escape>', lambda _event: self.destroy())


# ---- the window ------------------------------------------------------------------------------------

class Window(Widget):
    """The launcher's window and its loop."""
    kind = 'window'

    def __init__(self, link=None):
        self.root, self.link = self, link
        self.ids, self.widgets, self.dirty, self.gone, self.orders = itertools.count(1), {}, {}, [], []
        self.kids, self.placed, self.binds, self.props, self.columns, self.alive = [], None, {}, {}, {}, True
        self.id, self.name, self.copied, self.focused, self.on_close = 0, '', '', True, self.destroy
        self.widgets[0] = self
        self.timers, self.timer_ids, self.dropped = [], itertools.count(1), set()
        self.answers, self.questions = {}, itertools.count(1)
        self.report_callback_exception = lambda *failure: sys.__excepthook__(*failure)
        self.changed()

    def winfo_ismapped(self):
        return self.alive

    def title(self, text=None):
        if text is None:
            return self.name
        self.name = text
        self.order('title', text=text)
        return None

    def protocol(self, _name, callback):
        self.on_close = callback

    def order(self, name, **details):
        """Something the window does once: focus, clipboard, a message box, an animation."""
        self.orders.append({'do': name, **details})

    # -- timers
    def after(self, ms, callback=None, *args):
        if callback is None:
            time.sleep(ms / 1000)
            return None
        number = next(self.timer_ids)
        heapq.heappush(self.timers, (time.monotonic() + ms / 1000, number, callback, args))
        return number

    def after_idle(self, callback, *args):
        return self.after(0, callback, *args)

    def after_cancel(self, number):
        self.dropped.add(number)

    # -- the loop
    def run(self, callback, *args):
        """One callback: what goes wrong in it is reported, and the window lives on."""
        try:
            callback(*args)
        except Exception:
            self.report_callback_exception(*sys.exc_info())

    def turn(self, wait):
        """The timers that are due, then one event of the window, waiting for it up to WAIT seconds (less when a
        timer is due before that). False when nothing happened."""
        now, due = time.monotonic(), []
        while self.timers and self.timers[0][0] <= now:
            due.append(heapq.heappop(self.timers))
        for _when, number, callback, args in due:
            if number in self.dropped:
                self.dropped.discard(number)
            elif self.alive:
                self.run(callback, *args)
        self.flush()
        if due or not self.alive:
            return True
        if self.timers:
            wait = min(wait, max(0.0, self.timers[0][0] - time.monotonic()))
        message = self.link.read(wait) if self.link else (time.sleep(min(wait, 0.01)), None)[1]
        if message is None:
            return False
        self.run(self.take, message)
        self.flush()
        return True

    def mainloop(self):
        while self.alive:
            self.turn(60.0)

    def update(self):
        while self.alive and self.turn(0.0):
            pass

    update_idletasks = update

    def take(self, message):
        """One event of the window."""
        kind = message['ev']
        if kind == 'closed':  # the window's process is gone: nobody is left to ask
            self.destroy()
        elif kind == 'close':
            self.on_close()
        elif kind == 'focus':
            self.focused = message['on']
        elif kind == 'answer':
            self.answers[message['id']] = message.get('v')
        elif kind == 'wheel':
            self.fire('<MouseWheel>', delta=message['delta'])
        elif message.get('id') in self.widgets:  # else the event crossed the widget's end
            getattr(self.widgets[message['id']], 'on_' + kind)(message)

    def flush(self):
        """Sends what changed since the last time."""
        if not self.link or not (self.dirty or self.gone or self.orders):
            return
        widgets = []
        for widget in self.dirty.values():
            entry = {'id': widget.id, 'k': widget.kind, 'p': widget.view(),
                     'c': [kid.id for kid in widget.shown_kids()]}
            if widget.placed:
                entry['g'] = widget.placed
            if widget.columns:
                entry['p']['cols'] = [widget.columns.get(i, (0, 0)) for i in range(max(widget.columns) + 1)]
            if widget.binds.keys() & {'<Button-1>'}:
                entry['p']['click'] = True
            if isinstance(widget, Log):
                entry['add'], entry['p']['clear'] = widget.take_fresh()
            widgets.append(entry)
        message = {'w': widgets, 'x': self.gone, 'cmd': self.orders}
        self.dirty, self.gone, self.orders = {}, [], []
        self.link.send(message)

    def ask(self, name, **details):
        """An order with an answer (a message box, a folder): the launcher's loop runs until it is there. None
        when the window went away first, or there is none."""
        if not self.link:
            return None
        number = next(self.questions)
        self.order(name, id=number, **details)
        while self.alive and number not in self.answers:
            self.turn(60.0)
        return self.answers.pop(number, None)

    def destroy(self):
        if not self.alive:
            return
        for kid in list(self.kids):
            kid.destroy()
        self.order('quit')
        self.flush()
        self.alive = False

    # -- the clipboard
    def clipboard_clear(self):
        self.copied = ''

    def clipboard_append(self, text):
        self.copied += text
        self.order('copy', text=self.copied)


# ---- the questions ---------------------------------------------------------------------------------

class MessageBox:
    """tkinter.messagebox, inside the launcher's window."""

    def __init__(self, window):
        self.window = window

    def show(self, look, title, text, buttons, parent=None):
        """BUTTONS: (text, value) from the safe one to the one that acts. Escape gives the first one's value."""
        picked = self.window.ask('message', look=look, title=title, text=str(text),
                                 buttons=[label for label, _value in buttons])
        return buttons[picked if isinstance(picked, int) else 0][1]

    def texts(self):
        """OK, Cancel, Yes and No in the launcher's language (bbport_launcher_win sets it)."""
        return self.words()

    words = staticmethod(lambda: ('OK', 'Cancel', 'Yes', 'No'))

    def showinfo(self, title, text, parent=None):
        return self.show('info', title, text, [(self.texts()[0], 'ok')])

    def showwarning(self, title, text, parent=None):
        return self.show('warning', title, text, [(self.texts()[0], 'ok')])

    def showerror(self, title, text, parent=None):
        return self.show('error', title, text, [(self.texts()[0], 'ok')])

    def askokcancel(self, title, text, parent=None):
        ok, cancel, _yes, _no = self.texts()
        return self.show('question', title, text, [(cancel, False), (ok, True)])

    def askyesno(self, title, text, parent=None):
        _ok, _cancel, yes, no = self.texts()
        return self.show('question', title, text, [(no, False), (yes, True)])

    def askyesnocancel(self, title, text, parent=None):
        _ok, cancel, yes, no = self.texts()
        return self.show('question', title, text, [(cancel, None), (no, False), (yes, True)])


class FileDialog:
    """tkinter.filedialog: Windows' own dialogs."""

    def __init__(self, window):
        self.window = window

    def askdirectory(self, title='', initialdir='', parent=None):
        return (self.window.ask('folder', title=title, start=str(initialdir)) or [''])[0]

    def askopenfilenames(self, title='', initialdir='', filetypes=(), parent=None):
        """The files picked whose name fits one of FILETYPES' patterns ('*.pkg')."""
        ends = tuple(end.lstrip('*').lower() for _name, patterns in filetypes
                     for end in (patterns.split() if isinstance(patterns, str) else patterns))
        picked = self.window.ask('files', title=title, start=str(initialdir)) or []
        return tuple(path for path in picked if not ends or path.lower().endswith(ends))


# ---- the pipe --------------------------------------------------------------------------------------

class Link:
    """The pipe to the window: a thread reads its events, send() writes. The end of the pipe is the event
    'closed', the last one."""

    def __init__(self, source, target):
        self.source, self.target, self.events = source, target, queue.Queue()
        self.lock = threading.Lock()
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        try:
            for line in self.source:
                self.events.put(json.loads(line))
        except (OSError, ValueError):
            pass
        self.events.put({'ev': 'closed'})

    def read(self, wait):
        try:
            return self.events.get(timeout=wait) if wait > 0 else self.events.get_nowait()
        except queue.Empty:
            return None

    def send(self, message):
        data = json.dumps(message, ensure_ascii=False, separators=(',', ':')).encode('utf-8') + b'\n'
        with self.lock:
            try:
                self.target.write(data)
                self.target.flush()
            except (OSError, ValueError):
                pass  # the window is gone: listen() says so


def parent_link():
    """The link when BLauncher.exe started this process (it sets BB_WINDOW_PIPE): its pipes are the standard
    input and output, taken here for good, so that no print() of any module lands between the messages."""
    if os.environ.pop('BB_WINDOW_PIPE', '') != '1':
        return None
    source, target = os.fdopen(os.dup(0), 'rb'), os.fdopen(os.dup(1), 'wb')
    nothing = os.open(os.devnull, os.O_RDWR)
    os.dup2(nothing, 0)
    os.dup2(nothing, 1)
    os.close(nothing)
    if sys.stdout is not None:
        sys.stdout = open(os.devnull, 'w', encoding='utf-8')
    return Link(source, target)


def window_program(port_dir):
    """The window's program for a launcher started from its source: BB_WINDOW, or the one cargo built."""
    name = 'BLauncher.exe' if sys.platform == 'win32' else 'BLauncher'
    built = Path(port_dir) / 'launcher-ui' / 'target' / 'release' / name
    return Path(os.environ.get('BB_WINDOW') or built)


def child_link(program, environment=None):
    """Starts the window's PROGRAM and links to it: the other way round from parent_link()."""
    import subprocess
    process = subprocess.Popen([str(program), '--attach'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               env=environment)
    link = Link(process.stdout, process.stdin)
    link.process = process
    return link


# What Launcher takes in place of the tkinter, ttk, filedialog and messagebox modules.
Modules = collections.namedtuple('Modules', 'messagebox filedialog')


def modules(window):
    return Modules(MessageBox(window), FileDialog(window))
