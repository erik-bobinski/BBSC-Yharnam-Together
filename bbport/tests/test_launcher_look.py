"""The launcher's look (Kaniel 2026-10-16: "redesign launcher to not use bloodborne native images and look
more like a game"): it shows no picture of the game (the sce_sys cover art and icon of the player's copy),
and the pages are a game-style menu down the side, all of them in the Advanced view and Play alone in the
Simple one."""
import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'launcher'))

if sys.platform == 'win32':
    import bbport_coop
    import bbport_upnp
    import bbport_launcher_win as launcher
    import bbport_window

# A 1x1 PNG: a valid picture wherever one is opened.
PNG = bytes.fromhex('89504e470d0a1a0a0000000d4948445200000001000000010806000000'
                    '1f15c4890000000d49444154789c6360f8cfc0f01f0005000201a3a9b0'
                    'e20000000049454e44ae426082')


@unittest.skipUnless(sys.platform == 'win32', 'the Windows launcher')
class LookTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        scratch = Path(self.tmp.name)
        self.game = scratch / 'CUSA03173'
        (self.game / 'sce_sys').mkdir(parents=True)
        for name in ('pic0.png', 'pic1.png', 'icon0.png'):
            (self.game / 'sce_sys' / name).write_bytes(PNG)
        (scratch / 'config').mkdir()
        (scratch / 'config' / 'settings.json').write_text(
            json.dumps({'check_updates': False, 'game_dir': str(self.game)}), encoding='utf-8')
        self.opened = []
        from PIL import Image
        real_open = Image.open

        def recording_open(path, *args, **kwargs):
            self.opened.append(str(path))
            return real_open(path, *args, **kwargs)

        for patch in (mock.patch.dict(launcher.os.environ, {'BB_CONFIG': str(scratch / 'bbport.ini'),
                                                            'BB_LAUNCHER_ANIMATIONS': '0'}),
                      mock.patch.object(launcher, 'CONFIG_FILE', scratch / 'config' / 'settings.json'),
                      mock.patch.object(launcher, 'CONFIG_DIR', scratch / 'config'),
                      mock.patch.object(launcher, 'DATA_DIR', scratch),
                      mock.patch.object(launcher, 'connected_displays', return_value=[]),
                      mock.patch.object(launcher, 'gpu_tool', return_value=(scratch / 'no-such.exe', {})),
                      mock.patch.object(launcher, 'LANG', 'en'),
                      mock.patch.object(launcher, 'COOP_INSTALL', False),
                      mock.patch.object(bbport_coop, 'search_game', return_value=None),
                      mock.patch.object(launcher, 'fetch_patch_notes', return_value=None),
                      mock.patch.object(Image, 'open', side_effect=recording_open)):
            patch.start()
            self.addCleanup(patch.stop)
        self.root = bbport_window.Window()  # nothing is drawn: no program behind it
        self.addCleanup(self.root.destroy)
        self.app = launcher.Launcher(self.root, *bbport_window.modules(self.root))
        self.settle()

    def settle(self, seconds=0.35):
        end = time.time() + seconds
        while time.time() < end:
            self.root.update()
            time.sleep(0.02)

    def test_no_picture_of_the_game_is_shown(self):
        self.settle()
        game = str(self.game).lower()
        for path in self.opened:
            self.assertFalse(str(path).lower().startswith(game), f'game art shown: {path}')

    def test_the_side_menu_is_home_and_settings(self):
        """Kaniel 2026-10-16: no Simple/Advanced views; a short menu, every other page under Settings."""
        side = self.app.side
        self.assertEqual(side.visible(), ['home', 'settings'], 'Co-op only in the co-op release')
        self.assertEqual(self.app.current_page, 'home')
        self.assertFalse(hasattr(self.app, 'set_mode'))

    def test_settings_opens_its_tabs(self):
        side = self.app.side
        side.pick('settings')
        self.settle()
        self.assertEqual(self.app.current_page, 'general')
        self.assertEqual(side.active, 'settings')
        self.assertTrue(self.app.subtabs.winfo_ismapped())
        self.app.show('graphics')
        self.settle()
        self.assertEqual(self.app.subtabs.active, 'graphics')
        side.pick('home')
        self.settle()
        self.assertEqual(self.app.current_page, 'home')
        self.assertFalse(self.app.subtabs.winfo_ismapped())
        side.pick('settings')
        self.settle()
        self.assertEqual(self.app.current_page, 'graphics', 'Settings goes back to its last tab')

    def test_the_ready_check_is_icons_with_tooltips_in_the_bottom_bar(self):
        icons = self.app.checks
        self.assertEqual(set(icons), {'game', 'saves', 'gpu', 'fsr4', 'upscaler'})
        for key in ('game', 'saves', 'gpu', 'fsr4'):
            self.assertTrue(icons[key].winfo_ismapped(), key)
            self.assertTrue(icons[key].text, key)
        self.assertFalse(icons['upscaler'].winfo_ismapped(), 'only once the upscaler was changed')
        self.assertEqual(icons['game'].state, '✗', 'no eboot.bin in the test folder')

    def test_the_home_banner_is_this_forks_own_before_any_release(self):
        self.app.patch_notes = []
        self.app.render_news(launcher.NEWS)
        self.settle()
        texts = self.home_texts()
        for expected in (launcher.NEWS['title'], launcher.NEWS['intro'], 'All releases'):
            self.assertIn(expected, texts)
        self.assertIn('erik-bobinski', launcher.NEWS['link']['url'], "not the original project's page")

    def home_texts(self):
        texts = []

        def walk(widget):
            for child in widget.winfo_children():
                texts.extend(child.cget(option) for option in ('text', 'title', 'meta') if option in child.OPTIONS)
                walk(child)
        walk(self.app.news_holder)
        return texts

    def test_the_reshade_dropdown_of_a_release_shows_a_preset_that_is_gone(self):
        """A source tree has no ReShade, a release does: its dropdown shows the preset in use even when the
        preset's file is no longer there."""
        with mock.patch.object(launcher, 'reshade_presets', return_value=['Gothic.ini', 'Moon.ini']):
            box = self.app.reshade_box(self.app.pages['general'], simple=True)
            self.assertEqual(box.get(), 'Off')
            self.app.reshade_preset.set('Gone.ini')
            self.app.var('reshade', 'app').set(True)
            self.assertEqual((box.get(), box.current()), (launcher.reshade_preset_label('Gone.ini'), -1))
            box.on_pick({'at': 2})
            self.assertEqual(self.app.reshade_preset.get(), 'Moon.ini')

    def test_home_lists_every_releases_patch_notes(self):
        # Kaniel 2026-10-20: the latest release's notes in the banner, then every earlier one in a row
        self.app.patch_notes = [
            {'version': '1.0.0', 'date': '20 Oct 2026', 'notes': ['Chalices together'], 'known': ['Root chalices'], 'leads': [8]},
            {'version': '0.3.18-local', 'date': '19 Oct 2026', 'notes': ['Crash reports'], 'known': [], 'leads': []},
            {'version': '0.1.0', 'date': '13 Oct 2026', 'notes': ['First co-op'], 'known': [], 'leads': []}]
        self.app.render_news(launcher.NEWS)
        self.settle()
        texts = self.home_texts()
        joined = '\n'.join(t for t in texts if isinstance(t, str))
        for expected in ("What's new in v1.0.0", 'Chalices together', 'Known issue: Root chalices', 'Crash reports',
                         'First co-op'):
            self.assertIn(expected, joined)
        for stale in (launcher.NEWS['title'], launcher.NEWS['intro']):
            self.assertNotIn(stale, texts, 'the notes stand in its place')
        self.assertLess(joined.index('Crash reports'), joined.index('First co-op'), 'newest first')

    def test_the_first_words_of_a_note_stay_bold_through_the_kept_copy(self):
        found = bbport_coop.release_notes([{'tag_name': 'v1.6.0', 'published_at': '2026-12-27T08:00:00Z',
                                            'body': "**What's new**\n\n- **Loading ends.** No more waiting.\n- Plain\n"}])
        kept = launcher.valid_patch_notes(json.loads(json.dumps(found)))
        self.assertEqual((kept[0]['notes'], kept[0]['leads']), (['Loading ends. No more waiting.', 'Plain'], [13, 0]))
        del found[0]['leads']  # as an earlier launcher kept it
        self.assertEqual(launcher.valid_patch_notes(found)[0]['leads'], [])






@unittest.skipUnless(sys.platform == 'win32', 'the Windows launcher')
class CoopSettingsTests(unittest.TestCase):
    """Kaniel 2026-10-16: the co-op settings open over the window at the first start, and the launcher
    stays behind them until the game folder, the host's IP and the enemies are set."""

    PUBLIC = 'https://hunt.example.com'

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        scratch = Path(self.tmp.name)
        self.game = scratch / 'CUSA03173'
        (self.game / 'sce_sys').mkdir(parents=True)
        (self.game / 'eboot.bin').write_bytes(b'eboot')
        (scratch / 'config').mkdir()
        (scratch / 'config' / 'settings.json').write_text('{"check_updates": false}', encoding='utf-8')
        self.saved = []
        settings = dict(bbport_coop.DEFAULTS, game='', account='Lisara', password='pw')
        for patch in (mock.patch.dict(launcher.os.environ, {'BB_CONFIG': str(scratch / 'bbport.ini'),
                                                            'BB_LAUNCHER_ANIMATIONS': '0'}),
                      mock.patch.object(launcher, 'CONFIG_FILE', scratch / 'config' / 'settings.json'),
                      mock.patch.object(launcher, 'CONFIG_DIR', scratch / 'config'),
                      mock.patch.object(launcher, 'DATA_DIR', scratch),
                      mock.patch.object(launcher, 'connected_displays', return_value=[]),
                      mock.patch.object(launcher, 'gpu_tool', return_value=(scratch / 'no-such.exe', {})),
                      mock.patch.object(launcher, 'LANG', 'en'),
                      mock.patch.object(launcher, 'COOP_INSTALL', True),
                      # The sign-in stays for a server of our own some day (a 'global_server' setting).
                      mock.patch.object(bbport_coop, 'GLOBAL_SERVER', self.PUBLIC),
                      mock.patch.object(launcher, 'fetch_patch_notes', return_value=None),
                      mock.patch.object(bbport_coop, 'load_settings', return_value=settings),
                      mock.patch.object(bbport_coop, 'save_settings',
                                        side_effect=lambda _i, s: self.saved.append(dict(s))),
                      mock.patch.object(bbport_coop, 'search_game', return_value=None),
                      mock.patch.object(bbport_coop, 'fetch_newest_release', return_value=None),
                      mock.patch.object(bbport_coop, 'find_game_folder',
                                        side_effect=lambda folder, depth=3: Path(folder) if folder and
                                        (Path(folder) / 'eboot.bin').is_file() else None)):
            patch.start()
            self.addCleanup(patch.stop)
        self.root = bbport_window.Window()  # nothing is drawn: no program behind it
        self.addCleanup(self.root.destroy)
        self.app = launcher.Launcher(self.root, *bbport_window.modules(self.root))
        self.settle()

    def settle(self, seconds=0.35):
        end = time.time() + seconds
        while time.time() < end:
            self.root.update()
            time.sleep(0.02)

    def test_the_first_start_opens_the_co_op_settings_until_they_are_done(self):
        self.assertEqual(self.app.side.visible(), ['home', 'coop', 'settings'])
        cover = self.app.coop_cover
        self.assertTrue(cover.winfo_ismapped(), 'over the window at the first start')
        self.assertEqual(self.app.coop_vars['server_type'].get(), 'local', 'Local unless picked')
        self.assertEqual(self.app.coop_next.state, 'normal', 'Local needs nothing on the first step')
        self.app.coop_next.invoke()
        self.settle()
        self.assertEqual(self.app.coop_done.state, 'disabled')
        self.app.close_coop()
        self.settle()
        self.assertTrue(cover.winfo_ismapped(), 'Done does nothing while settings are missing')
        self.app.coop_vars['game'].set(str(self.game))
        self.app.coop_vars['host_ip'].set('26.1.2.3')
        self.settle()
        # Kaniel 2026-11-11: the game and the host is the last step (no Enemies or Travel in the launcher).
        self.assertEqual(self.app.coop_step, 1)
        self.assertEqual(self.app.coop_missing.cget('text'), '')
        self.assertTrue(self.app.coop_done.winfo_ismapped(), 'Done on the last step')
        self.assertEqual(self.app.coop_done.state, 'normal')
        self.app.coop_done.invoke()
        self.settle()
        self.assertFalse(cover.winfo_ismapped())
        self.assertEqual(self.saved[-1]['confirmed'], '1')
        self.assertFalse(self.app.coop_needs_setup(), 'not again at the next start')
        # From the menu it opens again; the server buttons are in the bottom bar.
        side = self.app.side
        side.pick('coop')
        self.settle()
        self.assertTrue(cover.winfo_ismapped())
        self.assertTrue(self.app.server_row.winfo_manager())
        # Kaniel 2026-11-05: once done, the page is settings, not the setup again: Done on every tab, no
        # Back or Next, and any tab can be picked.
        self.assertEqual(self.app.coop_step, 0)
        self.assertTrue(self.app.coop_done.winfo_ismapped(), 'Done on the first tab')
        self.assertFalse(self.app.coop_next.winfo_ismapped(), 'no Next once set up')
        self.assertFalse(self.app.coop_back.winfo_ismapped())
        self.app.coop_go(1)
        self.settle()
        self.assertEqual(self.app.coop_step, 1, 'any tab at once')
        self.assertFalse(self.app.coop_back.winfo_ismapped(), 'no Back once set up')
        # Kaniel 2026-11-05, 2026-11-11: the team's leader sets the enemies and travel rules in the game,
        # on the public server and on a local one: the same two tabs on both.
        with mock.patch.object(bbport_coop, 'is_signed_in_global', return_value=True):
            self.app.coop_vars['server_type'].set('global')
            self.app.coop_changed()
            self.settle()
            self.assertEqual(self.app.coop_step, 1)
            self.assertEqual(len(self.app.coop_tabs.tabs), 2)
            self.assertTrue(self.app.coop_tabs.winfo_ismapped())
            self.app.coop_vars['server_type'].set('local')
            self.app.coop_changed()
            self.settle()
        self.app.coop_done.invoke()
        self.settle()
        self.assertFalse(cover.winfo_ismapped())


    def test_play_never_starts_the_server(self):
        """Kaniel 2026-10-21: one server, started only with Start server; PLAY on the host's PC no longer
        starts it (players did not know it ran)."""
        scratch = Path(self.tmp.name)
        settings = dict(bbport_coop.DEFAULTS, host_ip='26.1.2.3', account='Lisara', password='pw')
        with mock.patch.object(launcher, 'PORT_DIR', scratch), \
                mock.patch.object(bbport_coop, 'is_this_pc', return_value=True), \
                mock.patch.object(bbport_coop, 'servers_running', return_value=False), \
                mock.patch.object(bbport_coop, 'start_servers') as start, \
                mock.patch.object(bbport_coop, 'needs_prepare', return_value=False), \
                mock.patch.object(bbport_coop, 'view_root', return_value=scratch), \
                mock.patch.object(bbport_coop, 'copy_events'), \
                mock.patch.object(self.app, 'coop_firewall', return_value=True), \
                mock.patch.object(self.app, 'coop_start_game') as start_game:
            self.app.coop_prepare_and_play(settings)
            self.settle()
        start.assert_not_called()
        start_game.assert_called_once()
        self.assertIsNone(start_game.call_args[0][2], 'the game still starts')

    def test_the_server_line_says_whether_the_server_runs(self):
        """Reddit 2026-10-21: the line beside Start server stayed empty while the server ran."""
        # The check the launcher started on its own asks the real port (0.3 s on Windows when nothing
        # listens); its answer must land before the mocked ones, not after.
        self.settle(0.6)  # it starts half a second after the window
        end = time.time() + 5
        while self.app.server_checking and time.time() < end:
            self.settle(0.05)
        self.settle()
        self.app.coop['host_ip'] = '26.1.2.3'
        with mock.patch.object(bbport_coop, 'is_this_pc', return_value=True):
            with mock.patch.object(bbport_coop, 'server_state', return_value='running'):
                self.app.coop_check_server()
                self.settle()
            self.assertEqual(self.app.coop_server_line.cget('text'), 'Co-op Server: Running')
            self.assertEqual(self.app.coop_server_line.cget('fg'), launcher.OK)
            self.assertTrue(self.app.server_stop.winfo_ismapped() and not self.app.server_start.winfo_ismapped())
            # 2026-10-22: the server ran while nothing answered the game's port 20443, and the host's
            # game failed to acquire the server information under a green "Running".
            with mock.patch.object(bbport_coop, 'server_state', return_value='no_backend'):
                self.app.coop_check_server()
                self.settle()
            self.assertEqual(self.app.coop_server_line.cget('text'), 'Co-op Server: ' + bbport_coop.NO_BACKEND_TEXT)
            with mock.patch.object(bbport_coop, 'server_state', return_value='stopped'):
                self.app.coop_check_server()
                self.settle()
            self.assertEqual(self.app.coop_server_line.cget('text'), 'Co-op Server: Not running')
            self.assertEqual(self.app.coop_server_line.cget('fg'), launcher.BAD)
            self.assertTrue(self.app.server_start.winfo_ismapped() and not self.app.server_stop.winfo_ismapped())
        with mock.patch.object(bbport_coop, 'is_this_pc', return_value=False), \
                mock.patch.object(bbport_coop, 'server_state', return_value='stopped'):
            self.app.coop_check_server()
            self.settle()
        self.assertEqual(self.app.coop_server_line.cget('text'), '', "a guest's server is the host's")

    def test_starting_and_stopping_the_server_leaves_only_its_state(self):
        """2026-12-27: "Started the co-op server." stayed beside "Not running" after Stop server."""
        self.app.coop['host_ip'] = '26.1.2.3'
        self.app.status.configure(text='')
        states = mock.patch.object(bbport_coop, 'server_state', return_value='running')
        with mock.patch.object(bbport_coop, 'is_this_pc', return_value=True), states as state, \
                mock.patch.object(bbport_coop, 'start_servers', return_value='') as start, \
                mock.patch.object(bbport_coop, 'stop_servers', return_value=1), \
                mock.patch.object(self.app, 'coop_firewall', return_value=True):
            self.app.coop_start_servers()
            self.settle(0.6)
            self.assertEqual(self.app.coop_server_line.cget('text'), 'Co-op Server: Running')
            self.assertEqual(self.app.status.cget('text'), '')
            state.return_value = 'stopped'
            self.app.coop_stop_servers()
            self.settle(0.6)
            self.assertEqual(self.app.coop_server_line.cget('text'), 'Co-op Server: Not running')
            self.assertEqual(self.app.status.cget('text'), '')
            # What went wrong is said, until the next press; what the game says there is left alone.
            start.return_value = 'The co-op server did not start (log: x).'
            self.app.coop_start_servers()
            self.settle(0.6)
            self.assertIn('did not start', self.app.status.cget('text'))
            self.app.coop_stop_servers()
            self.settle(0.6)
            self.assertEqual(self.app.status.cget('text'), '')
            self.app.status.configure(text='Could not start: x')
            self.app.coop_stop_servers()
            self.settle(0.6)
            self.assertEqual(self.app.status.cget('text'), 'Could not start: x')

    def test_start_server_opens_the_router_and_the_help_shows_the_internet_address(self):
        """UPnP (Kaniel 2026-10-21): without a VPN, Start server asks the router to open the ports and says
        what came of it; the help shows the internet address to give the friends, and Stop closes them."""
        self.app.coop_vars['host_ip'].set('192.168.4.25')
        self.settle()
        opened = {'state': 'open', 'public': '203.0.113.7', 'local': '192.168.4.25', 'failed': []}
        with mock.patch.object(bbport_coop, 'is_this_pc', return_value=True), \
                mock.patch.object(bbport_coop, 'start_servers', return_value=''), \
                mock.patch.object(bbport_coop, 'servers_running', return_value=True), \
                mock.patch.object(bbport_upnp, 'open_ports', return_value=opened) as open_ports, \
                mock.patch.object(self.app, 'coop_firewall', return_value=True):
            self.app.coop_start_servers()
            self.settle(1.0)
        open_ports.assert_called_once()
        self.assertNotIn('203.0.113.7', self.app.status.cget('text'), 'the address is in the help')
        with mock.patch.object(bbport_coop, 'vpn_addresses', return_value=[]):
            self.app.open_coop_help()
            self.settle()
        self.assertEqual(self.app.coop_help_public.cget('text'),
                         'Without a VPN, friends type your internet address: 203.0.113.7')
        self.assertTrue(self.app.coop_help_copy.winfo_ismapped())
        self.app.coop_help_copy.invoke()
        self.assertEqual(self.root.copied, '203.0.113.7')
        with mock.patch.object(bbport_upnp, 'close_ports', return_value=4) as close_ports, \
                mock.patch.object(bbport_coop, 'stop_servers', return_value=1):
            self.app.coop_stop_servers()
            self.settle(1.0)
        close_ports.assert_called_once()
        self.assertFalse(self.app.coop_help_copy.winfo_ismapped(), 'no address once the ports are closed')
        # Behind carrier-grade NAT the host is told the friends need the VPN.
        cgnat = {'state': 'cgnat', 'public': '100.72.1.9', 'local': '192.168.4.25', 'failed': []}
        with mock.patch.object(bbport_coop, 'is_this_pc', return_value=True), \
                mock.patch.object(bbport_coop, 'start_servers', return_value=''), \
                mock.patch.object(bbport_coop, 'servers_running', return_value=True), \
                mock.patch.object(bbport_upnp, 'open_ports', return_value=cgnat), \
                mock.patch.object(self.app, 'coop_firewall', return_value=True):
            self.app.coop_start_servers()
            self.settle(1.0)
        self.assertIn('Radmin VPN', self.app.status.cget('text'))
        # On a VPN address the router is left alone.
        self.app.coop_vars['host_ip'].set('26.12.34.56')
        self.settle()
        with mock.patch.object(bbport_coop, 'is_this_pc', return_value=True), \
                mock.patch.object(bbport_coop, 'start_servers', return_value=''), \
                mock.patch.object(bbport_coop, 'servers_running', return_value=True), \
                mock.patch.object(bbport_upnp, 'open_ports') as open_ports, \
                mock.patch.object(self.app, 'coop_firewall', return_value=True):
            self.app.coop_start_servers()
            self.settle(1.0)
        open_ports.assert_not_called()

    def test_the_setup_is_two_steps_with_no_party_settings(self):
        """Kaniel 2026-11-01: which server first, then the game and the host's IP; a step opens only once
        the ones before it lack nothing. Kaniel 2026-11-11: no Enemies or Travel steps on any server: the
        team's rules are its leader's, on the game's team screen."""
        app = self.app
        self.assertEqual(len(app.coop_steps), 2)
        self.assertEqual(len(app.coop_tabs.tabs), 2)
        self.assertEqual(app.coop_visible_steps(), [0, 1])
        for key in bbport_coop.OLD_RULE_KEYS:
            self.assertNotIn(key, app.coop_vars, key)
            self.assertNotIn(key, app.coop, key)
        self.assertEqual(app.coop_step, 0)
        self.assertTrue(app.coop_steps[0].winfo_ismapped())
        self.assertFalse(app.coop_back.winfo_ismapped(), 'no Back on the first step')
        app.coop_next.invoke()
        self.settle()
        self.assertEqual(app.coop_step, 1)
        self.assertTrue(app.coop_steps[1].winfo_ismapped() and not app.coop_steps[0].winfo_ismapped())
        self.assertTrue(app.coop_done.winfo_ismapped(), 'the game and the host is the last step')
        self.assertEqual(app.coop_done.state, 'disabled', 'no game folder or IP yet')
        app.coop_vars['game'].set(str(self.game))
        app.coop_vars['host_ip'].set('26.1.2.3')
        self.settle(0.5)
        self.assertEqual(app.coop_done.state, 'normal')
        app.coop_go(5)
        self.settle()
        self.assertEqual(app.coop_step, 1, 'there is no later step')
        for saved in self.saved:
            self.assertFalse(set(saved) & set(bbport_coop.OLD_RULE_KEYS), 'none saved')
        app.coop_back.invoke()
        self.settle()
        self.assertEqual(app.coop_step, 0)
        app.coop_go(1)
        app.open_coop()
        self.settle()
        self.assertEqual(app.coop_step, 0, 'opens at the first step')

    def global_server(self, url='https://play.example.com'):
        self.app.coop['global_server'] = url
        self.app.coop_vars['server_type'].set('global')
        self.settle(0.5)

    PASSWORD = 'a long and fine password'

    def account(self, **extra):
        return dict({'id': 'u0123456789abcd', 'secret': format(int(time.time()), '08x') + 'a' * 24,
                     'name': 'Kaniel'}, **extra)

    def type_in(self, **fields):
        for key, value in fields.items():
            self.app.coop_auth_fields[key].set(value)

    def press(self, patch_name, result=None, error=None):
        """The view's button with bbport_auth.<patch_name> answering `result` (or raising `error`)."""
        side = {'side_effect': error} if error else {'return_value': result}
        with mock.patch.object(launcher.bbport_auth, patch_name, **side) as call:
            self.app.coop_auth_pressed()
            self.settle(0.5)
        return call

    def test_global_signs_in_with_a_name_and_a_password_and_never_asks_for_an_ip(self):
        """Kaniel 2026-11-03: Global is the server's own accounts, secure by default."""
        app = self.app
        self.assertNotIn('password', [str(k) for k in app.coop_vars], 'no password in the settings')
        self.global_server()
        self.assertEqual(app.coop_auth_view, 'sign_in')
        self.assertEqual(app.coop_next.state, 'disabled', 'not signed in yet')
        self.assertIn('Sign in to the public server', app.coop_missing.cget('text'))
        password = app.coop_auth_entries['password']
        self.assertEqual(password.cget('show'), '•', 'hidden while typed')
        password.eye.invoke()
        self.assertEqual(password.cget('show'), '', 'the eye shows it')
        password.eye.invoke()
        self.type_in(name='Kaniel', password=self.PASSWORD)
        call = self.press('sign_in', self.account())
        self.assertEqual(call.call_args[0], ('https://play.example.com', 'Kaniel', self.PASSWORD))
        self.assertEqual(app.coop_auth_view, 'signed_in')
        self.assertEqual(app.coop_auth_text.cget('text'), 'Signed in as Kaniel')
        self.assertEqual(app.coop_auth_fields['password'].get(), '', 'the field is emptied once sent')
        self.assertEqual(app.coop_next.state, 'normal')
        self.assertEqual(self.saved[-1]['global_name'], 'Kaniel')
        for saved in self.saved:
            self.assertNotIn(self.PASSWORD, json.dumps(saved), 'never saved')
        app.coop_vars['game'].set(str(self.game))
        self.settle(0.5)
        app.coop_next.invoke()
        self.settle()
        self.assertFalse(app.coop_host_cell.winfo_ismapped(), 'no host address on Global')
        app.coop_back.invoke()
        self.settle()
        with mock.patch.object(launcher.bbport_auth, 'sign_out') as sign_out:
            app.coop_auth_pressed()  # Sign out
            self.settle(0.5)
        self.assertEqual(sign_out.call_args[0][1], 'u0123456789abcd')
        self.assertEqual(app.coop_auth_view, 'sign_in')
        self.assertEqual(app.coop_next.state, 'disabled')
        self.assertEqual(app.coop['global_name'], '')

    def test_a_new_account_shows_its_recovery_code_once(self):
        app = self.app
        self.global_server()
        app.coop_auth_tab_create.invoke()
        self.settle()
        self.assertEqual(app.coop_auth_view, 'create')
        self.type_in(name='Kaniel', password='short')
        self.settle(0.2)
        self.assertEqual(app.coop_auth_strength.cget('text'), 'At least 10 characters')
        self.type_in(password=self.PASSWORD)
        self.settle(0.2)
        self.assertEqual(app.coop_auth_strength.cget('text'), 'Strength: strong')
        self.press('sign_up', self.account(recovery_code='ABCD-EFGH-JKMN-PQRS-TVWX'))
        self.assertEqual(app.coop_auth_view, 'code')
        # A read-only entry (c9b2240): the code can be selected and copied by hand too.
        self.assertEqual(app.coop_auth_code_text.get(), 'ABCD-EFGH-JKMN-PQRS-TVWX')
        self.assertEqual(str(app.coop_auth_code_text.cget('state')), 'readonly')
        self.assertEqual(app.coop_auth_action.state, 'disabled', 'not before "I saved it"')
        for saved in self.saved:
            self.assertNotIn('ABCD-EFGH', json.dumps(saved), 'the code is never kept')
        with mock.patch.object(app.root, 'clipboard_append') as copied:
            app.coop_auth_other.invoke()
        copied.assert_called_once_with('ABCD-EFGH-JKMN-PQRS-TVWX')
        self.assertEqual(app.coop_auth_other.text, 'Copied', 'Copy says it did something')
        app.coop_auth_saved.set(True)
        self.settle(0.2)
        self.assertEqual(app.coop_auth_action.state, 'normal')
        app.coop_auth_pressed()
        self.settle()
        self.assertEqual(app.coop_auth_view, 'signed_in')
        self.assertEqual(app.coop_auth_code, '', 'forgotten once saved')

    def test_a_refusal_says_why_and_keeps_the_name(self):
        app = self.app
        self.global_server()
        self.type_in(name='Kaniel', password='not the password')
        self.press('sign_in', error=launcher.bbport_auth.AuthError(launcher.bbport_auth.WAIT_TEXT, 8))
        self.assertEqual(app.coop_auth_error.cget('text'), 'Too many wrong tries: wait 8 s and try again.')
        self.assertEqual(app.coop_auth_fields['name'].get(), 'Kaniel')
        self.assertEqual(app.coop_auth_fields['password'].get(), '')
        self.assertEqual(app.coop_next.state, 'disabled')

    def test_forgot_password_and_change_password(self):
        app = self.app
        self.global_server()
        app.coop_auth_other.invoke()  # Forgot password?
        self.settle()
        self.assertEqual(app.coop_auth_view, 'forgot')
        self.type_in(name='Kaniel', code='abcd efgh', new_password='a new and better password')
        call = self.press('recover', self.account(recovery_code='ZZZZ-EFGH-JKMN-PQRS-TVWX'))
        self.assertEqual(call.call_args[0][1:], ('Kaniel', 'abcd efgh', 'a new and better password'))
        self.assertEqual(app.coop_auth_view, 'code', 'the new code, once')
        app.coop_auth_saved.set(True)
        app.coop_auth_pressed()
        self.settle()
        app.coop_auth_other.invoke()  # Change password
        self.settle()
        self.assertEqual(app.coop_auth_view, 'change')
        self.type_in(password='a new and better password', new_password='the third password here')
        call = self.press('change_password', self.account())
        self.assertEqual(call.call_args[0][1:], ('Kaniel', 'a new and better password', 'the third password here'))
        self.assertEqual(app.coop_auth_view, 'signed_in')

    def test_each_step_has_its_own_page(self):
        """1.3.2 had the travel choice on the enemies' step (the Server step came first and the steps moved
        on): step 3 ran past the window and step 4 was empty. Kaniel 2026-11-11: two steps, neither empty."""
        app = self.app
        self.assertEqual(len(app.coop_steps), 2)
        for page in app.coop_steps:
            self.assertTrue(page.winfo_children(), 'no step is empty')
        for name in ('coop_tempo', 'coop_travel_mode_frame', 'coop_enemies', 'coop_custom'):
            self.assertFalse(hasattr(app, name), name)

    def test_no_public_server_is_offered(self):
        # the original project's is for its own release: a fork's players could not play there
        with mock.patch.object(bbport_coop, 'GLOBAL_SERVER', ''):
            holder = bbport_window.Frame(self.root)
            made = {}

            def var(key, value=''):
                made[key] = bbport_window.StringVar(value=value)
                return made[key]
            self.app.build_coop_server(holder, var)
            self.settle()
            shown = [child for child in holder.winfo_children() if child.winfo_manager()]
        self.assertEqual(len(shown), 1, 'Local alone')

    def test_the_public_server_not_open_yet(self):
        with mock.patch.object(bbport_coop, 'GLOBAL_SERVER', ''):
            self.app.coop_vars['server_type'].set('global')
            self.settle(0.5)
            self.app.coop_auth_show()
        self.assertIn('not open yet', self.app.coop_auth_text.cget('text'))
        # Nothing asks for a sign-in nobody can make: Local is the way meanwhile.
        with mock.patch.object(bbport_coop, 'GLOBAL_SERVER', ''):
            missing = self.app.coop_missing_by_step()
        self.assertEqual(missing[0], (0, 'Local (the public server is not open yet)'))

    def test_every_player_is_offered_the_public_server_once(self):
        """Kaniel 2026-11-06: a popup asks every player, new and old, to make the public server their default;
        Keep Local declines, and the question is not asked again."""
        app = self.app
        offer = app.public_offer
        self.assertIsNotNone(offer, 'asked at the start')
        self.assertTrue(offer.winfo_ismapped())
        app.public_keep.invoke()
        self.settle(0.3)
        self.assertIsNone(app.public_offer)
        self.assertEqual(self.saved[-1]['public_asked'], '1')
        self.assertEqual(self.saved[-1]['server_type'], 'local', 'declined: Local stays')
        self.assertEqual(app.coop_vars['server_type'].get(), 'local')
        self.assertIsNone(app.coop_offer_public(), 'not asked again')
        # Asked again (another install): yes picks Global and opens the co-op settings on its sign-in.
        app.coop['public_asked'] = ''
        app.coop_offer_public()
        self.settle(0.3)
        app.public_switch.invoke()
        self.settle(0.5)
        self.assertIsNone(app.public_offer)
        self.assertEqual(app.coop_vars['server_type'].get(), 'global')
        self.assertEqual(self.saved[-1]['server_type'], 'global')
        self.assertEqual(self.saved[-1]['public_asked'], '1')
        self.assertTrue(app.coop_cover.winfo_ismapped())
        self.assertEqual(app.coop_step, 0, 'the sign-in tab')
        self.assertIsNone(app.coop_offer_public(), 'never asked on Global')

    def test_no_offer_without_a_public_server(self):
        with mock.patch.object(bbport_coop, 'GLOBAL_SERVER', ''):
            self.app.coop['public_asked'] = ''
            self.assertIsNone(self.app.coop_offer_public())

    def test_the_3d_map_sees_a_game_folder_picked_in_co_op_setup(self):
        """The 3D map's Prepare button stayed off ("Choose your game folder first.") after the game folder
        was picked in Co-op setup, until the launcher was started again: only the co-op card changed."""
        app = self.app
        if not hasattr(app, 'map_label'):
            self.skipTest('no 3D map section in this build')
        self.assertIn('game folder first', app.map_label.cget('text'))
        (self.game / 'dvdroot_ps4').mkdir()
        app.coop_vars['game'].set(str(self.game))
        app.coop_changed()
        self.settle(0.3)
        self.assertNotIn('game folder first', app.map_label.cget('text'))

    def test_start_and_stop_server_only_on_local(self):
        """Kaniel 2026-11-06: on the public server nobody runs a server, so its buttons go."""
        app = self.app
        self.assertTrue(app.server_row.winfo_manager(), 'Local: the host starts the server')
        app.coop_vars['server_type'].set('global')
        app.coop_changed()
        self.settle(0.3)
        self.assertFalse(app.server_row.winfo_manager(), 'Global: no Start server or Stop server')
        app.coop_vars['server_type'].set('local')
        app.coop_changed()
        self.settle(0.3)
        self.assertTrue(app.server_row.winfo_manager())

    def test_the_upnp_button_asks_the_router_and_shows_the_answer(self):
        """Kaniel 2026-10-21 asked for a UPnP button in the help; Stop server closes what it opened."""
        with mock.patch.object(bbport_coop, 'vpn_addresses', return_value=[]):
            self.app.open_coop_help()
            self.settle()
        self.assertTrue(self.app.coop_help_router.winfo_ismapped())
        refused = {'state': 'none', 'public': '', 'local': '', 'failed': []}
        with mock.patch.object(bbport_upnp, 'open_ports', return_value=refused) as open_ports:
            self.app.coop_help_router.invoke()
            self.settle(1.0)
        open_ports.assert_called_once()
        self.assertIn('No router answered', self.app.coop_help_public.cget('text'))
        self.assertTrue(self.app.coop_help_router.winfo_ismapped(), 'it can be tried again')
        opened = {'state': 'open', 'public': '203.0.113.7', 'local': '192.168.4.25', 'failed': []}
        with mock.patch.object(bbport_upnp, 'open_ports', return_value=opened):
            self.app.coop_help_router.invoke()
            self.settle(1.0)
        self.assertIn('203.0.113.7', self.app.coop_help_public.cget('text'))
        self.assertTrue(self.app.coop_help_copy.winfo_ismapped())
        self.assertFalse(self.app.coop_help_router.winfo_ismapped())
        self.app.coop_vars['host_ip'].set('26.12.34.56')
        self.settle()
        with mock.patch.object(bbport_upnp, 'close_ports', return_value=3) as close_ports, \
                mock.patch.object(bbport_coop, 'stop_servers', return_value=0):
            self.app.coop_stop_servers()
            self.settle(1.0)
        close_ports.assert_called_once()

    def test_how_to_connect_shows_the_steps_and_gives_the_host_their_vpn_address(self):
        """Kaniel 2026-10-21: players got lost at the VPN step; the co-op card has a help button with the
        Radmin VPN steps, and the host can take this PC's Radmin address with one press."""
        card = self.app.coop_card
        self.assertTrue(card.winfo_ismapped())
        with mock.patch.object(bbport_coop, 'vpn_addresses', return_value=[('Radmin VPN', '26.12.34.56')]):
            self.app.open_coop_help()
            self.settle()
            self.assertFalse(card.winfo_ismapped(), 'the help takes the card\'s place')
            self.assertTrue(self.app.coop_help.winfo_ismapped())
            self.assertEqual(self.app.coop_help_address.cget('text'), "This PC's Radmin VPN address: 26.12.34.56")
            self.assertTrue(self.app.coop_help_use.winfo_ismapped())
            self.app.coop_help_use.invoke()
            self.settle()
            self.assertEqual(self.app.coop_vars['host_ip'].get(), '26.12.34.56')
            self.assertFalse(self.app.coop_help_use.winfo_ismapped(), 'nothing left to take')
        with mock.patch.object(bbport_coop, 'vpn_addresses', return_value=[]):
            self.app.coop_help_refresh()
        self.assertIn('No Radmin VPN address', self.app.coop_help_address.cget('text'))
        self.app.close_coop_help()
        self.settle()
        self.assertTrue(card.winfo_ismapped())
        self.assertFalse(self.app.coop_help.winfo_ismapped())

    def test_the_side_column_shows_the_releases_version_not_the_ports(self):
        """Kaniel 2026-10-16: the version is the co-op release's (VERSION.txt), not the upstream fork's."""
        sub = self.app.side.version
        self.assertNotIn(launcher.VERSION, sub)
        self.assertIn('development build', sub, 'a source tree has no release version')

    def test_a_press_on_the_version_checks_for_updates(self):
        """Kaniel 2026-10-20: a check for updates always at hand; it says what it found, and the Update button
        shows once a newer release is out."""
        self.assertEqual(self.app.side.view()['tip'], 'Check for updates')
        self.assertFalse(self.app.update_button.winfo_manager(), 'nothing offered yet')
        with mock.patch.object(launcher, 'coop_release_version', return_value='1.0.0'), \
                mock.patch.object(bbport_coop, 'fetch_newest_release', return_value=None):
            self.app.side.on_click({})
            self.assertTrue(self.app.side.checking)
            deadline = time.monotonic() + 5
            while self.app.side.checking and time.monotonic() < deadline:
                self.settle()
        # 2026-12-27: the answer is under the button, not across the window on the status line.
        self.assertEqual(self.app.side.view()['hint'], 'You have the latest version.')
        self.assertNotIn('version', self.app.status.cget('text'))
        release = {'version': '1.0.1', 'setup': 'https://example.test/s.exe', 'sha256': 'https://example.test/s.sha256',
                   'page': '', 'notes': '', 'name': 's.exe'}
        with mock.patch.object(launcher, 'coop_release_version', return_value='1.0.0'), \
                mock.patch.object(bbport_coop, 'fetch_newest_release', return_value=release):
            self.app.coop_check_update(manual=True)
            self.settle()
        self.assertTrue(self.app.update_button.winfo_manager())
        self.assertEqual(self.app.side.view()['hint'], 'Version 1.0.1 is available.', 'not left on Checking…')

    def test_the_launcher_has_the_new_name(self):
        self.assertEqual(self.root.title(), "syan's Better Co-op")
        window = Path(launcher.__file__).parents[1] / 'launcher-ui' / 'src' / 'view.rs'
        self.assertIn('syan’s Better Co-op', window.read_text(encoding='utf-8'), 'under the emblem')

    def test_a_newer_release_shows_the_update_button_and_installs_with_the_switch(self):
        """Kaniel 2026-10-16: an Update button when a newer release is out; with the automatic update
        switch on, the update starts by itself at the launcher's start."""
        release = {'version': '0.3.4', 'setup': 'https://example.test/s.exe', 'sha256': 'https://example.test/s.sha256',
                   'page': '', 'notes': '', 'name': 's.exe'}
        self.assertFalse(self.app.update_button.winfo_manager(), 'nothing offered yet')
        with mock.patch.object(launcher, 'coop_release_version', return_value='0.3.3-local'),                 mock.patch.object(bbport_coop, 'fetch_newest_release', return_value=release),                 mock.patch.object(self.app, 'coop_install_update') as install:
            self.app.coop_check_update(manual=True)
            self.settle()
            self.assertTrue(self.app.update_button.winfo_manager())
            self.assertIn('0.3.4', self.app.update_button.text)
            install.assert_not_called()
            self.app.var('auto_update', 'app').set(True)
            self.app.coop_check_update(auto=True)
            self.settle()
            install.assert_called_once()
        with mock.patch.object(launcher, 'coop_release_version', return_value='0.3.4'),                 mock.patch.object(bbport_coop, 'fetch_newest_release', return_value=release):
            self.app.coop_check_update(manual=True)
            self.settle()
            self.assertIn('latest', self.app.update_line.cget('text'))

if __name__ == '__main__':
    unittest.main()
