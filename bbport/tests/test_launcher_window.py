"""bbport_window.py, the launcher's side of its window: what it sends, what it does with the window's events, and
that the window's program (launcher-ui, Rust) knows every kind of widget and every property it is sent."""
import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'launcher'))
import bbport_window as window  # noqa: E402


class FakeLink:
    """The pipe: what was sent, and the events still to come."""

    def __init__(self, *events):
        self.sent, self.events = [], list(events)

    def read(self, _wait):
        return self.events.pop(0) if self.events else None

    def send(self, message):
        self.sent.append(json.loads(json.dumps(message)))  # as it arrives

    def widget(self, wanted):
        return next(entry for message in reversed(self.sent) for entry in message['w'] if entry['id'] == wanted.id)


class SendingTests(unittest.TestCase):
    def setUp(self):
        self.link = FakeLink()
        self.root = window.Window(self.link)

    def test_only_what_changed_is_sent(self):
        label = window.Label(self.root, text='one')
        label.pack()
        self.root.flush()
        self.assertEqual({entry['id'] for entry in self.link.sent[0]['w']}, {self.root.id, label.id})
        label.configure(text='two')
        self.root.flush()
        self.assertEqual([entry['id'] for entry in self.link.sent[1]['w']], [label.id])
        self.assertEqual(self.link.sent[1]['w'][0]['p']['t'], 'two')
        label.configure(text='two')
        self.root.flush()
        self.assertEqual(len(self.link.sent), 2, 'nothing changed, nothing is sent')

    def test_a_hidden_widget_is_no_child_and_a_destroyed_one_is_named(self):
        first, second = window.Frame(self.root), window.Frame(self.root)
        first.pack()
        second.pack(before=first)
        self.root.flush()
        self.assertEqual(self.link.widget(self.root)['c'], [second.id, first.id])
        first.pack_forget()
        self.root.flush()
        self.assertEqual(self.link.widget(self.root)['c'], [second.id])
        second.destroy()
        self.root.flush()
        self.assertEqual(self.link.sent[-1]['x'], [second.id])
        with self.assertRaises(window.TclError):
            second.configure(width=3)

    def test_a_misspelt_option_is_refused(self):
        with self.assertRaises(window.TclError):
            window.Label(self.root, txt='x')

    def test_a_log_sends_only_its_new_lines(self):
        log = window.Log(self.root)
        log.write('one\n')
        self.root.flush()
        log.write('two\n')
        self.root.flush()
        self.assertEqual([message['w'][-1]['add'] for message in self.link.sent], ['one\n', 'two\n'])
        self.assertEqual(log.get(), 'one\ntwo\n')
        log.clear()
        self.root.flush()
        self.assertTrue(self.link.sent[-1]['w'][0]['p']['clear'])


class EventTests(unittest.TestCase):
    def run_events(self, make, *events):
        link = FakeLink()
        root = window.Window(link)
        made = make(root)
        link.events = [dict(event, id=made.id) for event in events]
        root.update()
        return root, made, link

    def test_a_click_presses_a_button_that_is_not_off(self):
        pressed = []
        _root, button, _link = self.run_events(
            lambda root: window.Button(root, text='Go', command=lambda: pressed.append(1)), {'ev': 'click'})
        self.assertEqual(pressed, [1])
        button.configure(state='disabled')
        button.on_click({})
        self.assertEqual(pressed, [1])

    def test_typing_reaches_the_variable_and_says_how_far_it_came(self):
        var = window.StringVar()
        _root, entry, link = self.run_events(lambda root: window.Entry(root, textvariable=var),
                                             {'ev': 'value', 'v': '1', 'n': 1}, {'ev': 'value', 'v': '12', 'n': 2})
        self.assertEqual(var.get(), '12')
        self.assertEqual((link.widget(entry)['p']['v'], link.widget(entry)['p']['n']), ('12', 2))

    def test_an_event_for_a_widget_that_is_gone_is_ignored(self):
        link = FakeLink()
        root = window.Window(link)
        label = window.Label(root)
        label.destroy()
        link.events = [{'ev': 'click', 'id': label.id}]
        root.update()
        self.assertTrue(root.alive)

    def test_an_error_in_a_callback_is_reported_and_the_window_lives_on(self):
        failures, pressed = [], []
        link = FakeLink()
        root = window.Window(link)
        root.report_callback_exception = lambda *failure: failures.append(failure[0])
        bad = window.Button(root, command=lambda: 1 / 0)
        good = window.Button(root, command=lambda: pressed.append(1))
        link.events = [{'ev': 'click', 'id': bad.id}, {'ev': 'click', 'id': good.id}]
        root.update()
        self.assertEqual((failures, pressed), ([ZeroDivisionError], [1]))

    def test_a_question_waits_for_its_answer_while_the_launcher_goes_on(self):
        link = FakeLink()
        root = window.Window(link)
        ticks = []
        root.after(0, lambda: ticks.append(1))

        def read(_wait):
            asked = [order for message in link.sent for order in message['cmd'] if order['do'] == 'message']
            return {'ev': 'answer', 'id': asked[0]['id'], 'v': 1} if asked and ticks else None
        with mock.patch.object(link, 'read', read):
            self.assertIs(window.MessageBox(root).askyesno('Restore', 'Now?'), True)
        self.assertEqual(ticks, [1])

    def test_the_end_of_the_window_ends_the_questions_and_the_loop(self):
        link = FakeLink({'ev': 'closed'})
        root = window.Window(link)
        self.assertIs(window.MessageBox(root).askyesno('Restore', 'Now?'), False, 'the safe answer')
        self.assertFalse(root.alive)
        root.mainloop()

    def test_only_the_wanted_files_are_taken(self):
        link = FakeLink()
        root = window.Window(link)
        with mock.patch.object(root, 'ask', return_value=['C:\\a.pkg', 'C:\\b.txt']):
            picked = window.FileDialog(root).askopenfilenames(filetypes=[('Packages', '*.pkg')])
        self.assertEqual(picked, ('C:\\a.pkg',))


class SameWordsTests(unittest.TestCase):
    """The two sides are two languages: what one says, the other must know."""

    def setUp(self):
        source = ROOT / 'launcher-ui' / 'src'
        self.tree = (source / 'tree.rs').read_text(encoding='utf-8')
        self.view = (source / 'view.rs').read_text(encoding='utf-8')
        self.theme = (source / 'theme.rs').read_text(encoding='utf-8')

    def widgets(self):
        return [kind for kind in vars(window).values() if isinstance(kind, type) and issubclass(kind, window.Widget)]

    def test_the_window_draws_every_kind(self):
        for kind in {widget.kind for widget in self.widgets()} - {'frame', 'window'}:
            self.assertIn(f'"{kind}"', self.view, kind)

    def test_the_window_reads_every_property(self):
        fields = set(re.findall(r'^    pub (\w+):', self.tree[:self.tree.index('pub enum Place')], re.M))
        for widget in self.widgets():
            for option, name in widget.OPTIONS.items():
                if name not in ('do', 'look' if widget is window.Button else ''):  # a function stays here
                    self.assertIn(name, fields, f'{widget.__name__}: {option}')

    def test_the_layer_that_turns_the_wheel_has_its_place(self):
        """2026-12-27: it had none and lay below the page; each notch jumped (cargo test --features pictures
        turns a wheel, but no CI job runs it)."""
        glide = (ROOT / 'launcher-ui' / 'src' / 'scroll.rs').read_text(encoding='utf-8').split('pub fn glide(', 1)[1]
        self.assertRegex(glide, r'\.absolute\(\)\s*\.top_0\(\)\s*\.left_0\(\)\s*\.size_full\(\)')

    def test_the_window_has_every_order_colour_and_text_style(self):
        launcher = (ROOT / 'launcher' / 'bbport_launcher_win.py').read_text(encoding='utf-8')
        orders = set(re.findall(r"\.(?:order|ask)\('(\w+)'", launcher + (ROOT / 'launcher' / 'bbport_window.py').read_text(
            encoding='utf-8')))
        self.assertGreater(len(orders), 6)
        for order in orders:
            self.assertRegex(self.tree, rf'\b{order.capitalize()}\b', order)
        colours = set(re.findall(r"^(?:[A-Z]+, )+[A-Z]+ = (.*)$", launcher, re.M))
        for colour in {name for line in colours for name in re.findall(r"'(\w+)'", line)} - {'text'}:
            self.assertIn(f'"{colour}" =>', self.theme, colour)


if __name__ == '__main__':
    unittest.main()
