"""Basic UI and non‑UI tests for CapsQual – focuses on initialisation and core logic without GUI."""
import sys
import os
import json
import pytest
from unittest.mock import patch, Mock, MagicMock, PropertyMock
from PyQt5.QtWidgets import QApplication, QWidget, QVBoxLayout, QHBoxLayout
from PyQt5.QtGui import QColor
from PyQt5.QtCore import QEvent, Qt
from editor import SRTEditor
from parsers import parse_json
from generators import (
    format_timestamp, time_to_seconds, time_to_ms, _ms_to_time as ms_to_time
)

# ── helpers ───────────────────────────────────────────────────────

def _make_mock_layout(name="mock_layout"):
    """Return a MagicMock that quacks like a QLayout with count()/itemAt()."""
    layout = MagicMock()
    layout.count.return_value = 0
    return layout

# ── fixtures ─────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def app():
    """Create a QApplication instance (required for any Qt object)."""
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    yield app

@pytest.fixture
def editor(app):
    """Create an SRTEditor instance with the UI initialisation mocked."""
    with patch.object(SRTEditor, 'init_ui'):
        editor = SRTEditor()
        # Provide minimal UI-like attributes for methods that assume widgets exist.
        editor.speaker_count_label = Mock()
        editor.speaker_count_label.setText = Mock()
        editor.btn_add_speaker = Mock()
        editor.btn_remove_speaker = Mock()
        editor.create_speaker_widgets = Mock()
        editor.setup_shortcuts = Mock()
        editor.update_display = Mock()
        editor.update_speaker_buttons = Mock()
        editor.speaker_colors = [QColor(200, 200, 200)]
        yield editor
        editor.has_unsaved_changes = False
        editor.close()

# ── initialisation tests ─────────────────────────────────────────

def test_initial_attributes(editor):
    """Check that basic attributes are set correctly before init_ui."""
    assert editor.srt_blocks == []
    assert editor.speakers == ["A", "B", "C", "D"]
    assert editor.current_block_index == 0
    assert editor.file_has_timestamps is True
    assert editor.project_name == ""
    assert editor.project_memo == ""
    assert editor.cjk_mode is False

# ── speaker management tests ─────────────────────────────────────

def test_speaker_management(editor):
    """Test speaker count adjustment and renaming (no UI needed)."""
    # Initial speaker count
    assert len(editor.speakers) == 4
    # Increase
    editor.increase_speaker_count()
    assert len(editor.speakers) == 5
    assert editor.speakers[4] == "E"   # next letter
    # Decrease (but need to handle assigned blocks – none assigned)
    editor.decrease_speaker_count()
    assert len(editor.speakers) == 4

def test_update_speaker_count_increases(editor):
    """update_speaker_count should add new speakers and update UI."""
    editor.update_speaker_count(6)
    assert len(editor.speakers) == 6
    assert editor.speakers[4] == "E"
    assert editor.speakers[5] == "F"
    editor.create_speaker_widgets.assert_called_once()
    editor.setup_shortcuts.assert_called_once()
    editor.update_display.assert_called_once()
    editor.speaker_count_label.setText.assert_called_with("6")
    editor.update_speaker_buttons.assert_called()

def test_update_speaker_count_decreases(editor):
    """update_speaker_count should pop speakers when decreasing."""
    editor.update_speaker_count(2)
    assert len(editor.speakers) == 2
    assert editor.speakers == ["A", "B"]

def test_count_blocks_for_speaker(editor):
    """count_blocks_for_speaker should count blocks assigned to a speaker index."""
    editor.srt_blocks = [
        {'speaker': 0, 'text': 'A1'},
        {'speaker': 0, 'text': 'A2'},
        {'speaker': 1, 'text': 'B1'},
        {'speaker': None, 'text': 'unassigned'},
    ]
    assert editor.count_blocks_for_speaker(0) == 2
    assert editor.count_blocks_for_speaker(1) == 1
    assert editor.count_blocks_for_speaker(2) == 0

def test_rename_speaker(editor):
    """rename_speaker should update the speaker name."""
    # Set up speaker_widgets with mock name edits
    mock_edit = Mock()
    mock_edit.text.return_value = "Alice"
    editor.speaker_widgets = [{'name_edit': mock_edit}]
    editor.push_undo = Mock()
    editor.rename_speaker(0)
    assert editor.speakers[0] == "Alice"
    editor.push_undo.assert_called_once()
    editor.update_display.assert_called()

# ── undo/redo tests ──────────────────────────────────────────────

def test_undo_redo_basic(editor):
    """Test undo/redo stack operations."""
    editor.srt_blocks = [{'text': 'Original', 'speaker': None}]
    editor.push_undo()
    editor.srt_blocks[0]['text'] = 'Modified'
    editor.undo()
    assert editor.srt_blocks[0]['text'] == 'Original'
    editor.redo()
    assert editor.srt_blocks[0]['text'] == 'Modified'

# ── unsaved changes tests ────────────────────────────────────────

def test_mark_unsaved_changes(editor):
    """Test the unsaved changes flag and window title."""
    editor.project_name = "Test"
    editor.mark_unsaved_changes()
    assert editor.has_unsaved_changes is True
    assert "*" in editor.windowTitle()
    editor.clear_unsaved_changes()
    assert editor.has_unsaved_changes is False
    assert "*" not in editor.windowTitle()

# ── load_file tests ──────────────────────────────────────────────

def test_load_file_returns_when_unsaved_cancelled(editor):
    """load_file should return early if check_unsaved_changes is cancelled."""
    editor.check_unsaved_changes = Mock(return_value=False)
    with patch('editor.QFileDialog') as mock_fd:
        result = editor.load_file()
        assert result is None
        mock_fd.getOpenFileName.assert_not_called()

# ── old-format overlap detection tests ───────────────────────────

INDENT_PL = '\u2423'  # ␣ placeholder character

def test_detect_old_overlap_blocks_gat2(editor):
    """Detect blocks with old-format GAT2 overlap markers."""
    editor.srt_blocks = [
        {'raw_text': f'some text{INDENT_PL}{INDENT_PL}[overlap]', 'overlap_info': None},
        {'raw_text': 'normal block', 'overlap_info': None},
    ]
    result = editor._detect_old_overlap_blocks()
    assert len(result) == 1
    assert result[0][0] == 0

def test_detect_old_overlap_blocks_tiq(editor):
    """Detect blocks with old-format TiQ overlap markers."""
    editor.srt_blocks = [
        {'raw_text': f'some text{INDENT_PL}{INDENT_PL}└overlap', 'overlap_info': None},
    ]
    result = editor._detect_old_overlap_blocks()
    assert len(result) == 1

def test_detect_old_overlap_blocks_skips_new_format(editor):
    """Blocks with overlap_info already set should not be detected as old-format."""
    editor.srt_blocks = [
        {'raw_text': f'some text{INDENT_PL}{INDENT_PL}[overlap]',
         'overlap_info': {'indent': 2, 'overlap_text': '[overlap]'}},
    ]
    result = editor._detect_old_overlap_blocks()
    assert len(result) == 0

def test_detect_old_overlap_blocks_skips_empty(editor):
    """Empty raw_text should not cause errors."""
    editor.srt_blocks = [
        {'raw_text': ''},
        {'raw_text': None},
    ]
    result = editor._detect_old_overlap_blocks()
    assert len(result) == 0

# ── upgrade old-format tests ─────────────────────────────────────

def test_upgrade_old_overlap_format_tiq(editor):
    """Upgrade TiQ-format blocks to overlap_info."""
    editor.srt_blocks = [
        {'raw_text': 'first line', 'speaker': 0, 'is_turn_start': True},
        {'raw_text': f'some text{INDENT_PL}{INDENT_PL}└overlap more',
         'speaker': 1, 'is_turn_start': True, 'overlap_info': None},
    ]
    old_blocks = editor._detect_old_overlap_blocks()
    count = editor._upgrade_old_overlap_format(old_blocks)
    assert count == 1
    info = editor.srt_blocks[1]['overlap_info']
    assert info is not None
    assert info['convention'] == 'tiq'
    assert info['indent'] == 2
    assert '└overlap' in info['overlap_text']

def test_upgrade_old_overlap_format_gat2(editor):
    """Upgrade GAT2-format blocks to overlap_info."""
    editor.srt_blocks = [
        {'raw_text': 'first line', 'speaker': 0, 'is_turn_start': True},
        {'raw_text': f'some text{INDENT_PL}{INDENT_PL}{INDENT_PL}[overlap]after',
         'speaker': 1, 'is_turn_start': True, 'overlap_info': None},
    ]
    old_blocks = editor._detect_old_overlap_blocks()
    count = editor._upgrade_old_overlap_format(old_blocks)
    assert count == 1
    info = editor.srt_blocks[1]['overlap_info']
    assert info is not None
    assert info['convention'] == 'gat2'
    assert info['indent'] == 3
    assert info['overlap_text'] == '[overlap]'
    assert info['text_after'] == 'after'

# ── create_speaker_widgets smoke test ────────────────────────────

def test_create_speaker_widgets_needs_layout(editor):
    """create_speaker_widgets requires speaker_layout — verify method exists."""
    assert hasattr(editor, 'create_speaker_widgets')
    assert callable(editor.create_speaker_widgets)



# ── waveform audio lifecycle tests ───────────────────────────────

def test_clear_waveform_audio_no_viewer(editor):
    """_clear_waveform_audio should not crash when waveform_viewer doesn't exist."""
    if hasattr(editor, 'waveform_viewer'):
        del editor.waveform_viewer
    # Should not raise
    editor._clear_waveform_audio()

def test_clear_waveform_audio_with_viewer(editor):
    """_clear_waveform_audio should call clear_audio on the waveform viewer."""
    mock_viewer = MagicMock()
    editor.waveform_viewer = mock_viewer
    editor._clear_waveform_audio()
    mock_viewer.clear_audio.assert_called_once()

def test_load_waveform_audio_delegates(editor):
    """_load_waveform_audio should delegate to waveform viewer."""
    mock_viewer = MagicMock()
    editor.waveform_viewer = mock_viewer
    editor._load_waveform_audio("/fake/path.wav")
    mock_viewer.load_audio.assert_called_once_with("/fake/path.wav")

def test_waveform_drag_pushes_undo_once_per_drag(editor):
    """A single waveform handle drag pushes exactly ONE undo snapshot.

    Regression: previously every mouse-move during a drag emitted
    segment_start_changed/segment_end_changed, and each emission called
    push_undo(). That flooded the undo stack with micro-steps, so undo
    only nudged the boundary by a few milliseconds instead of reverting
    the whole drag. The drag_started signal now captures the pre-drag
    state once, so one undo restores the entire drag.
    """
    from widgets import WaveformViewer

    viewer = WaveformViewer()
    viewer.end_time = 20.0
    viewer.set_segment = Mock()
    editor.waveform_viewer = viewer
    editor.srt_blocks = [{
        'text': 'X', 'raw_text': 'X',
        'start_time': '00:00:10,000', 'end_time': '00:00:20,000',
    }]
    editor.current_block_index = 0
    editor._seconds_to_srt = Mock(side_effect=lambda s: f"00:00:{int(s):02d},000")
    editor.mark_unsaved_changes = Mock()

    viewer.drag_started.connect(editor._on_waveform_drag_started)
    viewer.segment_start_changed.connect(editor._on_waveform_start_changed)

    # Simulate one drag gesture: handle press + several mouse moves
    viewer.drag_started.emit()
    for i in range(1, 6):
        viewer.segment_start_changed.emit(10.0 + i)  # 11, 12, 13, 14, 15

    # Exactly one undo entry for the whole gesture
    assert len(editor.undo_stack) == 1

    editor.undo()
    assert editor.srt_blocks[0]['start_time'] == '00:00:10,000'

    editor.redo()
    assert editor.srt_blocks[0]['start_time'] == '00:00:15,000'

def test_waveform_end_drag_pushes_undo_once_per_drag(editor):
    """The end-handle drag has the same once-per-gesture undo behaviour."""
    from widgets import WaveformViewer

    viewer = WaveformViewer()
    viewer.start_time = 10.0
    viewer.set_segment = Mock()
    editor.waveform_viewer = viewer
    editor.srt_blocks = [{
        'text': 'X', 'raw_text': 'X',
        'start_time': '00:00:10,000', 'end_time': '00:00:20,000',
    }]
    editor.current_block_index = 0
    editor._seconds_to_srt = Mock(side_effect=lambda s: f"00:00:{int(s):02d},000")
    editor.mark_unsaved_changes = Mock()

    viewer.drag_started.connect(editor._on_waveform_drag_started)
    viewer.segment_end_changed.connect(editor._on_waveform_end_changed)

    viewer.drag_started.emit()
    for i in range(1, 6):
        viewer.segment_end_changed.emit(20.0 + i)  # 21, 22, 23, 24, 25

    assert len(editor.undo_stack) == 1

    editor.undo()
    assert editor.srt_blocks[0]['end_time'] == '00:00:20,000'

    editor.redo()
    assert editor.srt_blocks[0]['end_time'] == '00:00:25,000'

# ── waveform keyboard-control tests ───────────────────────────────

def _key_event(key, modifiers, autorep=False):
    """Build a synthetic QKeyEvent for driving the waveform viewer's keyboard handling."""
    from PyQt5.QtGui import QKeyEvent
    return QKeyEvent(QEvent.KeyPress, key, modifiers, "", autorep)

def _make_viewer():
    from widgets import WaveformViewer
    viewer = WaveformViewer()
    viewer.duration = 30.0
    viewer.view_start, viewer.view_end = 0.0, 30.0
    viewer.start_time, viewer.end_time = 10.0, 20.0
    return viewer

def test_waveform_keyboard_nudge_start_marker(app):
    """Ctrl+Left/Right nudges the start marker by one step."""
    viewer = _make_viewer()
    changed, started = [], []
    viewer.segment_start_changed.connect(changed.append)
    viewer.drag_started.connect(lambda: started.append(1))

    viewer.keyPressEvent(_key_event(Qt.Key_Left, Qt.ControlModifier))
    assert viewer.start_time == 9.9
    assert changed == [9.9]
    assert len(started) == 1  # one undo snapshot per press

    viewer.keyPressEvent(_key_event(Qt.Key_Right, Qt.ControlModifier))
    assert viewer.start_time == 10.0

def test_waveform_keyboard_nudge_end_marker(app):
    """Ctrl+Shift+Left/Right nudges the end marker by one step."""
    viewer = _make_viewer()
    changed = []
    viewer.segment_end_changed.connect(changed.append)

    viewer.keyPressEvent(_key_event(Qt.Key_Right, Qt.ControlModifier | Qt.ShiftModifier))
    assert viewer.end_time == 20.1
    assert changed == [20.1]

    viewer.keyPressEvent(_key_event(Qt.Key_Left, Qt.ControlModifier | Qt.ShiftModifier))
    assert viewer.end_time == 20.0

def test_waveform_keyboard_set_markers_to_playhead(app):
    """Ctrl+Shift+Alt+Left/Right snaps a marker to the current playhead."""
    viewer = _make_viewer()
    viewer.playback_position = 15.0
    started = []
    viewer.drag_started.connect(lambda: started.append(1))

    viewer.keyPressEvent(_key_event(
        Qt.Key_Left, Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier))
    assert viewer.start_time == 15.0
    assert len(started) == 1

    viewer.start_time = 10.0
    viewer.keyPressEvent(_key_event(
        Qt.Key_Right, Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier))
    assert viewer.end_time == 15.0

def test_waveform_keyboard_nudge_keeps_segment_valid(app):
    """Nudging start right cannot push it past the end marker."""
    viewer = _make_viewer()
    viewer.start_time, viewer.end_time = 10.0, 10.5
    for _ in range(20):
        viewer.keyPressEvent(_key_event(Qt.Key_Right, Qt.ControlModifier))
    assert viewer.start_time == pytest.approx(10.5 - 0.001)

def test_waveform_keyboard_nudge_undo_integration(editor):
    """A keyboard nudge creates ONE undo entry; auto-repeat doesn't add more."""
    from widgets import WaveformViewer
    viewer = _make_viewer()
    viewer.set_segment = Mock()
    editor.waveform_viewer = viewer
    editor.srt_blocks = [{
        'text': 'X', 'raw_text': 'X',
        'start_time': '00:00:10,000', 'end_time': '00:00:20,000',
    }]
    editor.current_block_index = 0
    editor._seconds_to_srt = Mock(side_effect=lambda s: (
        f"00:00:{int(s):02d},{int(round((s - int(s)) * 1000)):03d}"))
    editor.mark_unsaved_changes = Mock()

    viewer.drag_started.connect(editor._on_waveform_drag_started)
    viewer.segment_start_changed.connect(editor._on_waveform_start_changed)

    # A real keypress nudges start to 9.9 and pushes one undo snapshot
    viewer.keyPressEvent(_key_event(Qt.Key_Left, Qt.ControlModifier))
    assert len(editor.undo_stack) == 1
    assert editor.srt_blocks[0]['start_time'] == '00:00:09,900'

    # Auto-repeat (held key) keeps moving but must NOT push another snapshot
    viewer.keyPressEvent(_key_event(Qt.Key_Left, Qt.ControlModifier, autorep=True))
    assert len(editor.undo_stack) == 1
    assert editor.srt_blocks[0]['start_time'] == '00:00:09,800'

    editor.undo()
    assert editor.srt_blocks[0]['start_time'] == '00:00:10,000'

    editor.redo()
    assert editor.srt_blocks[0]['start_time'] == '00:00:09,800'

def test_waveform_keyboard_shortcuts_work_without_waveform_focus(editor):
    """The editor routes waveform shortcuts globally, no waveform click needed."""
    from widgets import WaveformViewer
    viewer = _make_viewer()
    viewer.set_segment = Mock()
    editor.waveform_viewer = viewer
    editor.srt_blocks = [{
        'text': 'X', 'raw_text': 'X',
        'start_time': '00:00:10,000', 'end_time': '00:00:20,000',
    }]
    editor.current_block_index = 0
    editor._seconds_to_srt = Mock(side_effect=lambda s: (
        f"00:00:{int(s):02d},{int(round((s - int(s)) * 1000)):03d}"))
    editor.mark_unsaved_changes = Mock()
    viewer.drag_started.connect(editor._on_waveform_drag_started)
    viewer.segment_start_changed.connect(editor._on_waveform_start_changed)
    viewer.segment_end_changed.connect(editor._on_waveform_end_changed)

    # Ctrl+Right handled by the editor's global shortcut router
    handled = editor._handle_waveform_shortcut(
        _key_event(Qt.Key_Right, Qt.ControlModifier))
    assert handled is True
    assert editor.srt_blocks[0]['start_time'] == '00:00:10,100'
    assert len(editor.undo_stack) == 1

    # Ctrl+Shift+Right nudges the end marker
    handled = editor._handle_waveform_shortcut(
        _key_event(Qt.Key_Right, Qt.ControlModifier | Qt.ShiftModifier))
    assert handled is True
    assert editor.srt_blocks[0]['end_time'] == '00:00:20,100'

    # Unrelated keys pass through (not consumed)
    handled = editor._handle_waveform_shortcut(_key_event(Qt.Key_A, Qt.ControlModifier))
    assert handled is False

def test_waveform_shortcut_text_input_guard(editor):
    """Editable text fields keep Ctrl+arrows; read-only displays don't block them."""
    from widgets import WaveformViewer
    from editor import _is_editable_text_widget
    from PyQt5.QtWidgets import QTextEdit, QLineEdit

    viewer = _make_viewer()
    editor.waveform_viewer = viewer

    # Read-only transcript (the app's main display) must NOT be protected
    ro_display = QTextEdit()
    ro_display.setReadOnly(True)
    assert _is_editable_text_widget(ro_display) is False

    # A truly editable text area must be protected (Ctrl+arrow = word nav)
    editable = QTextEdit()
    assert _is_editable_text_widget(editable) is True
    line_edit = QLineEdit()
    assert _is_editable_text_widget(line_edit) is True

    # Non-text widgets are never protected
    assert _is_editable_text_widget(viewer) is False

# ── shortcuts dialog tests ───────────────────────────────────────

def test_shortcuts_dialog_fits_small_screen(app):
    """The F1 shortcuts dialog must fit an 800x600 screen (scrollable, capped)."""
    from dialogs import ShortcutsDialog
    dlg = ShortcutsDialog()
    try:
        assert dlg.width() <= 800
        assert dlg.height() <= 600
    finally:
        dlg.close()

def test_shortcuts_dialog_lists_all_sections(app):
    """Every documented shortcut category is present in the dialog tree."""
    from dialogs import ShortcutsDialog, SHORTCUT_SECTIONS
    dlg = ShortcutsDialog()
    try:
        assert dlg.tree.topLevelItemCount() == len(SHORTCUT_SECTIONS)
        for i, (name, entries) in enumerate(SHORTCUT_SECTIONS):
            item = dlg.tree.topLevelItem(i)
            assert item.text(0) == name
            assert item.childCount() == len(entries)
    finally:
        dlg.close()

def test_shortcuts_dialog_filter(app):
    """Typing in the filter narrows the list to matching categories."""
    from dialogs import ShortcutsDialog
    dlg = ShortcutsDialog()
    try:
        dlg.filter_edit.setText("waveform")
        visible = [i for i in range(dlg.tree.topLevelItemCount())
                   if not dlg.tree.topLevelItem(i).isHidden()]
        assert len(visible) == 1
        assert dlg.tree.topLevelItem(visible[0]).text(0) == "Waveform Viewer"

        dlg.filter_edit.setText("ctrl+z")
        visible = [i for i in range(dlg.tree.topLevelItemCount())
                   if not dlg.tree.topLevelItem(i).isHidden()]
        assert visible == []

        dlg.filter_edit.setText("")
        visible = [i for i in range(dlg.tree.topLevelItemCount())
                   if not dlg.tree.topLevelItem(i).isHidden()]
        assert len(visible) == dlg.tree.topLevelItemCount()
    finally:
        dlg.close()

def test_shortcuts_dialog_header_is_theme_aware(app):
    """The tree header follows the app theme (dark vs light stylesheet)."""
    from dialogs import ShortcutsDialog
    dlg = ShortcutsDialog()
    try:
        # Light theme (default palette)
        dlg.dark = False
        dlg._apply_theme()
        light_ss = dlg.tree.styleSheet()
        assert "#f0f0f0" in light_ss      # light header background
        assert "#333333" in light_ss      # light header text
        assert "#3a3a3a" not in light_ss  # no dark colours in light mode

        # Dark theme
        dlg.dark = True
        dlg._apply_theme()
        dark_ss = dlg.tree.styleSheet()
        assert "#3a3a3a" in dark_ss       # dark header background
        assert "#cccccc" in dark_ss       # dark header text
        assert "#2d2d2d" in dark_ss       # dark tree background
        assert "#f0f0f0" not in dark_ss   # no light colours in dark mode
    finally:
        dlg.close()

# ── user-data location & custom-symbols tests ────────────────────

def test_app_data_dir_windows(monkeypatch, tmp_path):
    """Windows: custom data goes to %APPDATA%\\CapsQual."""
    from utils import app_data_dir
    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    expected = os.path.join(str(tmp_path), "CapsQual")
    assert app_data_dir() == expected
    assert os.path.isdir(expected)

def test_app_data_dir_windows_no_appdata(monkeypatch, tmp_path):
    """Windows without APPDATA falls back to the home directory."""
    from utils import app_data_dir
    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(tmp_path))
    assert app_data_dir() == os.path.join(str(tmp_path), "CapsQual")

def test_app_data_dir_macos(monkeypatch, tmp_path):
    """macOS: custom data goes to ~/Library/Application Support/CapsQual."""
    from utils import app_data_dir
    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(tmp_path))
    assert app_data_dir() == os.path.join(str(tmp_path), "CapsQual")

def test_app_data_dir_linux(monkeypatch, tmp_path):
    """Linux: custom data goes to $XDG_DATA_HOME/CapsQual (else ~/.local/share)."""
    from utils import app_data_dir
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert app_data_dir() == os.path.join(str(tmp_path), "CapsQual")

def test_custom_symbols_file_lives_in_app_data(app):
    """custom_symbols.json must NOT live next to the executable/source."""
    import dialogs
    from dialogs import EnhancedSymbolDialog
    from utils import app_data_dir
    path = os.path.abspath(EnhancedSymbolDialog.custom_symbols_file)
    assert path == os.path.abspath(os.path.join(app_data_dir(), "custom_symbols.json"))
    # The source/install directory must not be the parent.
    source_dir = os.path.abspath(os.path.dirname(dialogs.__file__))
    assert os.path.dirname(path) != source_dir

def test_custom_symbols_migration_from_install_dir(app, monkeypatch, tmp_path):
    """Legacy install-dir custom_symbols.json is migrated to the app-data dir."""
    from dialogs import EnhancedSymbolDialog

    new_dir = tmp_path / "new"
    legacy_file = tmp_path / "legacy_custom_symbols.json"
    legacy_file.write_text(
        json.dumps([{"type": "simple", "display": "MIGRATED", "value": "MIGRATED"}]),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        EnhancedSymbolDialog, "custom_symbols_file",
        str(new_dir / "custom_symbols.json"))
    monkeypatch.setattr(
        EnhancedSymbolDialog, "_legacy_custom_symbols_file", str(legacy_file))

    dlg = EnhancedSymbolDialog()
    try:
        assert dlg.custom_symbols == [
            {"type": "simple", "display": "MIGRATED", "value": "MIGRATED"}]
        assert (new_dir / "custom_symbols.json").exists()
    finally:
        dlg.close()

def test_custom_symbols_save_and_load(app, monkeypatch, tmp_path):
    """Custom symbols round-trip through the app-data file (dir auto-created)."""
    from dialogs import EnhancedSymbolDialog

    target = tmp_path / "nested" / "custom_symbols.json"
    monkeypatch.setattr(EnhancedSymbolDialog, "custom_symbols_file", str(target))
    monkeypatch.setattr(
        EnhancedSymbolDialog, "_legacy_custom_symbols_file",
        str(tmp_path / "does_not_exist.json"))

    symbols = [
        {"type": "simple", "display": "X1", "value": "X1", "description": "X1"},
        {"type": "wrapper", "display": "<<text>>", "left": "<<", "right": ">>",
         "description": "wrapper"},
    ]
    dlg = EnhancedSymbolDialog()
    try:
        dlg.custom_symbols = symbols
        dlg.save_custom_symbols()
        assert target.exists()

        dlg2 = EnhancedSymbolDialog()
        assert dlg2.custom_symbols == symbols
        dlg2.close()
    finally:
        dlg.close()

# ── format & time conversion tests ───────────────────────────────

def test_format_timestamp(editor):
    """Test timestamp formatting."""
    assert format_timestamp(90.5, "curly") == "{00:01:30}"
    assert format_timestamp(90.5, "hash") == "#00:01:30-5#"
    assert format_timestamp(90.5, "bracket") == "[00:01:30]"

def test_time_conversion(editor):
    """Test helper methods for time conversion."""
    assert time_to_seconds("00:01:30,500") == 90.5
    assert time_to_ms("00:01:30,500") == 90500
    assert ms_to_time(90500) == "00:01:30,500"

# ── subtitle import (menu + drag-and-drop parity) ────────────────

def _write_srt(tmpdir, name="import.srt"):
    path = os.path.join(tmpdir, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("1\n00:00:01,000 --> 00:00:02,000\nHello\n\n"
                 "2\n00:00:03,000 --> 00:00:04,000\nWorld\n")
    return path


def _stub_questions(monkeypatch, reply_map=None):
    """Replace the message boxes with recorders.

    Both ``question`` and ``critical`` are stubbed: an unexpected error
    raised inside ``load_file_from_path`` is reported through a modal
    ``critical`` box, which would hang the suite instead of failing it.
    Errors are collected in ``box_errors`` so a test can assert on them.

    Returns the list of dialog titles that were asked, so tests can assert
    which confirmations the user actually saw.
    """
    from PyQt5.QtWidgets import QMessageBox
    asked = []
    reply_map = reply_map or {}

    def fake_question(parent, title, text, *args, **kwargs):
        asked.append(title)
        return reply_map.get(title, QMessageBox.Yes)

    def fake_critical(parent, title, text, *args, **kwargs):
        _stub_questions.errors.append((title, text))
        return QMessageBox.Ok

    monkeypatch.setattr(QMessageBox, "question", staticmethod(fake_question))
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(fake_critical))
    _stub_questions.errors = []
    return asked


_SHARED_WINDOW = None


def _import_window(app):
    """A real SRTEditor for tests that need the full widget tree.

    The shared ``editor`` fixture patches ``init_ui``, so widgets that
    ``load_file_from_path`` and the display code touch do not exist on it.

    ONE window is reused across the whole session rather than building a new
    SRTEditor per test. Each instance wires VLC, a waveform viewer and an
    app-wide event filter; constructing ~35 of them in one run pushed the
    interpreter into a native crash with no Python traceback (exit
    0xC0000005 / 0xC0000409). Reuse keeps the suite stable and much faster.
    """
    global _SHARED_WINDOW
    if _SHARED_WINDOW is None:
        from editor import SRTEditor as _Ed
        _SHARED_WINDOW = _Ed()
        _SHARED_WINDOW.show()
        app.processEvents()
    win = _SHARED_WINDOW
    # Reset to a clean slate so tests cannot leak state into each other.
    win.srt_blocks = []
    win.current_block_index = 0
    win._window_anchor_index = 0
    win._last_rendered_window = None
    win.audio_file_path = None
    win.project_name = ""
    win.project_memo = ""
    win.playback_speed = 1.0
    win.undo_stack.clear()
    win.redo_stack.clear()
    # Session-scoped flag set by "don't ask again"; without this reset one
    # test's choice suppresses the prompt for every later test.
    win.skip_delete_confirmation = False
    win.clear_unsaved_changes()
    win.update_display()
    app.processEvents()
    return win


def _close_window(win):
    """Reset a shared test window (deliberately does not destroy it)."""
    win.has_unsaved_changes = False
    win.srt_blocks = []


AUDIO_PATH = "/fake/interview.mp3"


def _prepare(win, monkeypatch, blocks=1, audio=True):
    """Put a window into the 'project with a transcript open' state."""
    _stub_questions(monkeypatch)
    win.srt_blocks = _blocks(blocks)
    win.current_block_index = 0
    if audio:
        win.audio_file_path = AUDIO_PATH
        win.audio_info_label.setText("Audio loaded: interview.mp3")
    win.update_display()


def test_drop_subtitle_keeps_audio(app, monkeypatch, tmp_path):
    """Dropping a subtitle must not unload the audio (the reported bug)."""
    win = _import_window(app)
    try:
        _prepare(win, monkeypatch)
        win._drop_subtitle_file(_write_srt(str(tmp_path)))

        assert not _stub_questions.errors, _stub_questions.errors
        assert win.audio_file_path == AUDIO_PATH, "drop unloaded the audio"
        assert len(win.srt_blocks) == 2
        assert win.srt_blocks[0]['text'] == "Hello"
    finally:
        _close_window(win)


def test_menu_import_keeps_audio(app, monkeypatch, tmp_path):
    """The menu import path keeps the audio too."""
    win = _import_window(app)
    try:
        _prepare(win, monkeypatch)
        win._import_subtitle_file(_write_srt(str(tmp_path)))

        assert not _stub_questions.errors, _stub_questions.errors
        assert win.audio_file_path == AUDIO_PATH
        assert len(win.srt_blocks) == 2
    finally:
        _close_window(win)


def test_menu_import_asks_before_replacing(app, monkeypatch, tmp_path):
    """Menu import now confirms before discarding the open transcript."""
    win = _import_window(app)
    try:
        _prepare(win, monkeypatch)
        asked = _stub_questions(monkeypatch)
        win._import_subtitle_file(_write_srt(str(tmp_path)))

        assert "Replace Transcript?" in asked, (
            "menu import did not ask before replacing the transcript")
    finally:
        _close_window(win)


def test_declining_replace_leaves_everything_alone(app, monkeypatch, tmp_path):
    """Answering No to the replace prompt must be a complete no-op."""
    from PyQt5.QtWidgets import QMessageBox
    win = _import_window(app)
    try:
        _prepare(win, monkeypatch)
        win.srt_blocks[0]['text'] = "ORIGINAL"
        win.srt_blocks[0]['raw_text'] = "ORIGINAL"
        _stub_questions(monkeypatch, {"Replace Transcript?": QMessageBox.No})

        win._import_subtitle_file(_write_srt(str(tmp_path)))

        assert len(win.srt_blocks) == 1
        assert win.srt_blocks[0]['text'] == "ORIGINAL"
        assert win.audio_file_path == AUDIO_PATH
    finally:
        _close_window(win)


def test_import_preserves_project_identity(app, monkeypatch, tmp_path):
    """Replacing the transcript must not wipe the project name or memo."""
    win = _import_window(app)
    try:
        _prepare(win, monkeypatch)
        win.project_name = "My Project"
        win.project_memo = "a memo"
        win.playback_speed = 1.5
        win._import_subtitle_file(_write_srt(str(tmp_path)))

        assert win.project_name == "My Project"
        assert win.project_memo == "a memo"
        assert win.playback_speed == 1.5
    finally:
        _close_window(win)


def test_import_into_blank_editor_does_not_prompt(app, monkeypatch, tmp_path):
    """With nothing open there is nothing to replace, so no prompt."""
    win = _import_window(app)
    try:
        win.srt_blocks = []
        win.current_block_index = 0
        asked = _stub_questions(monkeypatch)
        win._import_subtitle_file(_write_srt(str(tmp_path)))

        assert "Replace Transcript?" not in asked
        assert len(win.srt_blocks) == 2
    finally:
        _close_window(win)


def _stub_file_chooser(monkeypatch, path):
    """Make QFileDialog.getOpenFileName return a fixed path."""
    from PyQt5.QtWidgets import QFileDialog
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: (path, "")))


def test_menu_import_asks_unsaved_then_replace(app, monkeypatch, tmp_path):
    """Menu import asks about unsaved work, then about replacing.

    Exactly once each. Asking 'Unsaved Changes' a second time (which happens
    if the shared helper re-checks after the caller already did) is confusing
    because Discard leaves has_unsaved_changes set.
    """
    win = _import_window(app)
    try:
        from PyQt5.QtWidgets import QMessageBox
        _prepare(win, monkeypatch)
        win.mark_unsaved_changes()
        # Discard, not Save: choosing Save opens a Save-As dialog, which this
        # test does not stub, and the resulting cancel would abort the import.
        asked = _stub_questions(monkeypatch,
                                {"Unsaved Changes": QMessageBox.Discard})
        _stub_file_chooser(monkeypatch, _write_srt(str(tmp_path)))

        win.import_subtitles()

        assert asked == ["Unsaved Changes", "Replace Transcript?"], asked
        assert not _stub_questions.errors, _stub_questions.errors
        assert len(win.srt_blocks) == 2
        assert win.audio_file_path == AUDIO_PATH
    finally:
        _close_window(win)


def test_menu_import_without_unsaved_changes_only_asks_replace(
        app, monkeypatch, tmp_path):
    """No unsaved work means no unsaved-changes prompt at all."""
    win = _import_window(app)
    try:
        _prepare(win, monkeypatch)
        win.clear_unsaved_changes()
        asked = _stub_questions(monkeypatch)
        _stub_file_chooser(monkeypatch, _write_srt(str(tmp_path)))

        win.import_subtitles()

        assert asked == ["Replace Transcript?"], asked
    finally:
        _close_window(win)


def test_menu_import_cancelled_at_unsaved_prompt_does_nothing(
        app, monkeypatch, tmp_path):
    """Cancelling the save prompt must abort before the file dialog."""
    from PyQt5.QtWidgets import QMessageBox
    win = _import_window(app)
    try:
        _prepare(win, monkeypatch)
        win.srt_blocks[0]['text'] = "ORIGINAL"
        win.srt_blocks[0]['raw_text'] = "ORIGINAL"
        win.mark_unsaved_changes()
        asked = _stub_questions(monkeypatch,
                                {"Unsaved Changes": QMessageBox.Cancel})
        _stub_file_chooser(monkeypatch, _write_srt(str(tmp_path)))

        win.import_subtitles()

        assert asked == ["Unsaved Changes"], asked
        assert len(win.srt_blocks) == 1
        assert win.srt_blocks[0]['text'] == "ORIGINAL"
        assert win.audio_file_path == AUDIO_PATH
    finally:
        _close_window(win)


def test_menu_import_declining_replace_keeps_transcript(
        app, monkeypatch, tmp_path):
    """Declining the replace prompt after saving must leave the transcript."""
    from PyQt5.QtWidgets import QMessageBox
    win = _import_window(app)
    try:
        _prepare(win, monkeypatch)
        win.srt_blocks[0]['text'] = "ORIGINAL"
        win.srt_blocks[0]['raw_text'] = "ORIGINAL"
        win.mark_unsaved_changes()
        asked = _stub_questions(
            monkeypatch,
            {"Unsaved Changes": QMessageBox.Discard,
             "Replace Transcript?": QMessageBox.No})
        _stub_file_chooser(monkeypatch, _write_srt(str(tmp_path)))

        win.import_subtitles()

        assert asked == ["Unsaved Changes", "Replace Transcript?"]
        assert len(win.srt_blocks) == 1
        assert win.srt_blocks[0]['text'] == "ORIGINAL"
    finally:
        _close_window(win)


def test_both_import_paths_behave_the_same(app, monkeypatch, tmp_path):
    """Drop and menu must produce identical results and prompts."""
    results = []
    for invoke in (lambda w, p: w._drop_subtitle_file(p),
                   lambda w, p: w._import_subtitle_file(p)):
        win = _import_window(app)
        try:
            _prepare(win, monkeypatch)
            asked = _stub_questions(monkeypatch)
            invoke(win, _write_srt(str(tmp_path)))
            results.append((asked, len(win.srt_blocks),
                            win.audio_file_path,
                            [b['text'] for b in win.srt_blocks]))
        finally:
            _close_window(win)

    assert results[0] == results[1], f"paths differ: {results}"


# ── configurable seek interval ───────────────────────────────────

class _FakePlayer:
    """Minimal stand-in for VlcAudioPlayer.

    ``cleanup()`` is not optional: the ``editor`` fixture closes the window at
    teardown, and ``SRTEditor.closeEvent`` calls ``audio_player.cleanup()``.
    Without it the AttributeError is raised from inside a Qt virtual, which
    PyQt turns into a silent fail-fast crash of the interpreter rather than a
    test failure.
    """

    def __init__(self, position, duration=100.0):
        self.position = position
        self.duration = duration

    def get_position(self):
        return self.position

    def seek(self, position):
        self.position = position

    def cleanup(self):
        pass


class _FakeSettings:
    """Stands in for QSettings, returning a fixed value for any key."""

    def __init__(self, value=None, present=True):
        self._value = value
        self._present = present

    def value(self, key, default=None):
        return self._value if self._present else default


def test_seek_interval_defaults_to_five(editor):
    """With no stored preference the transport step is 5 s."""
    assert editor._load_seek_interval(_FakeSettings(present=False)) == 5.0


def test_seek_interval_reads_stored_value(editor):
    """A stored numeric preference is honoured."""
    assert editor._load_seek_interval(_FakeSettings(12)) == 12.0


def test_seek_interval_accepts_string_value(editor):
    """QSettings hands back strings when the key was written by hand."""
    assert editor._load_seek_interval(_FakeSettings("12")) == 12.0


def test_seek_interval_falls_back_on_junk(editor):
    """An unreadable preference must not crash startup."""
    assert editor._load_seek_interval(_FakeSettings("garbage")) == 5.0


def test_seek_interval_falls_back_on_nan(editor):
    """NaN/inf parse as floats but cannot be used as a step."""
    assert editor._load_seek_interval(_FakeSettings(float("nan"))) == 5.0
    assert editor._load_seek_interval(_FakeSettings(float("inf"))) == 5.0


def test_seek_interval_is_clamped_to_range(editor):
    """Out-of-range stored values are clamped, not obeyed."""
    from utils import SEEK_INTERVAL_MIN, SEEK_INTERVAL_MAX
    assert editor._load_seek_interval(_FakeSettings(9999)) == SEEK_INTERVAL_MAX
    assert editor._load_seek_interval(_FakeSettings(-4)) == SEEK_INTERVAL_MIN


def test_rewind_uses_configured_interval(editor):
    """PgUp moves back by the configured step, not a hardcoded 5 s."""
    editor.seek_interval = 2.0
    editor.audio_player = _FakePlayer(50.0)
    editor.rewind_audio()
    assert editor.audio_player.position == 48.0


def test_forward_uses_configured_interval(editor):
    """PgDn moves forward by the configured step."""
    editor.seek_interval = 20.0
    editor.audio_player = _FakePlayer(50.0)
    editor.forward_audio()
    assert editor.audio_player.position == 70.0


def test_rewind_never_goes_negative(editor):
    """Rewinding near the start clamps at zero."""
    editor.seek_interval = 30.0
    editor.audio_player = _FakePlayer(10.0)
    editor.rewind_audio()
    assert editor.audio_player.position == 0


def test_forward_never_passes_duration(editor):
    """Fast-forwarding near the end clamps at the duration."""
    editor.seek_interval = 30.0
    editor.audio_player = _FakePlayer(90.0, duration=100.0)
    editor.forward_audio()
    assert editor.audio_player.position == 100.0


# ── undo integrity ───────────────────────────────────────────────

def _blocks(n=6, speaker=None):
    return [
        {'index': i + 1, 'start_time': '', 'end_time': '',
         'text': f'line {i}', 'raw_text': f'line {i}',
         'speaker': speaker, 'is_turn_start': True}
        for i in range(n)
    ]


def _wire_undo_widgets(editor):
    """Give an init_ui-mocked editor the widgets the undo path touches."""
    editor.unassigned_list = Mock()
    editor.unassigned_blocks_label = Mock()
    editor.current_info_label = Mock()
    editor.lbl_current = Mock()
    editor.text_display = Mock()


class _FakeNameEdit:
    """Records text without needing a real QLineEdit."""

    def __init__(self, text):
        self._text = text

    def text(self):
        return self._text

    def setText(self, text):
        self._text = text


def _fake_speaker_widgets(editor):
    """Replace create_speaker_widgets with a lightweight stand-in.

    Building real speaker rows needs a live QVBoxLayout and would defeat the
    point of the init_ui-mocked fixture; the undo logic only ever reads
    ``name_edit.text()``, so a fake is sufficient and keeps these tests
    headless.
    """
    def _build():
        editor.speaker_widgets = [
            {'name_edit': _FakeNameEdit(name), 'button': Mock()}
            for name in editor.speakers
        ]
    editor.create_speaker_widgets = _build
    _build()


def test_undo_reverts_speaker_assignment(editor):
    """Ctrl+Z must restore the speaker that was assigned over."""
    _wire_undo_widgets(editor)
    editor.srt_blocks = _blocks()
    editor.current_block_index = 0

    editor.assign_speaker(0)
    assert editor.srt_blocks[0]['speaker'] == 0

    editor.undo()
    assert editor.srt_blocks[0]['speaker'] is None


def test_undo_survives_speaker_name_edit_focus(app):
    """Undo must not be clobbered by a phantom rename.

    Uses a REAL SRTEditor with real QLineEdits, because the bug lives in the
    widget lifecycle: ``_restore_state`` used to rebuild the speaker widgets,
    which destroyed the name QLineEdit. Losing focus makes it emit
    ``editingFinished``, which calls ``rename_speaker``, which called
    ``push_undo`` -- re-pushing the state the undo had just reverted and
    clearing the redo stack. The undo appeared to do nothing.

    A mocked ``create_speaker_widgets`` cannot reproduce this: it rebuilds
    plain objects, so nothing is destroyed and no signal is emitted.
    """
    win = _import_window(app)
    try:
        win.srt_blocks = _blocks(8)
        win.current_block_index = 0
        win.update_display()
        app.processEvents()

        for _ in range(3):
            win.assign_speaker(0)
        depth_before = len(win.undo_stack)
        assert depth_before == 3

        # Type into the name field without committing.
        name_edit = win.speaker_widgets[0]['name_edit']
        name_edit.setFocus()
        name_edit.setText("Alice")
        app.processEvents()

        win.undo()
        app.processEvents()

        assert len(win.undo_stack) == depth_before - 1, (
            "undo step was re-pushed by an editingFinished -> rename_speaker")
        assert len(win.redo_stack) == 1, "redo stack was wiped by the phantom rename"
        assert win.speakers[0] == "A", "an uncommitted name leaked into the model"
    finally:
        win.has_unsaved_changes = False
        win.close()


def test_rename_speaker_without_change_does_not_push_undo(editor):
    """editingFinished fires on focus loss too; an unchanged name is a no-op."""
    _wire_undo_widgets(editor)
    _fake_speaker_widgets(editor)
    editor.srt_blocks = _blocks()
    depth_before = len(editor.undo_stack)
    # No edit made -- the text still matches the model.
    editor.rename_speaker(0)
    assert len(editor.undo_stack) == depth_before


def test_rename_speaker_with_change_pushes_one_undo(editor):
    """A real rename is still undoable."""
    _wire_undo_widgets(editor)
    _fake_speaker_widgets(editor)
    editor.srt_blocks = _blocks()
    depth_before = len(editor.undo_stack)

    editor.speaker_widgets[0]['name_edit'].setText("Alice")
    editor.rename_speaker(0)

    assert editor.speakers[0] == "Alice"
    assert len(editor.undo_stack) == depth_before + 1


def test_undo_restores_speaker_colors_length(editor):
    """speaker_colors is not in the snapshot but must track the speaker list."""
    editor.srt_blocks = _blocks()
    editor.increase_speaker_count()          # 4 -> 5 speakers
    assert len(editor.speakers) == 5

    editor.undo()
    assert len(editor.speakers) == 4
    assert len(editor.speaker_colors) == len(editor.speakers)


def test_undo_many_times_is_stable(editor):
    """Held Ctrl+Z: repeated undo must drain the stack and then be a no-op."""
    _wire_undo_widgets(editor)
    editor.srt_blocks = _blocks(10)
    editor.current_block_index = 0
    for _ in range(5):
        editor.assign_speaker(0)

    for _ in range(50):
        editor.undo()

    assert editor.undo_stack == []
    assert all(b['speaker'] is None for b in editor.srt_blocks)
    assert len(editor.speaker_colors) == len(editor.speakers)


def test_find_next_unassigned_with_empty_blocks_does_not_crash(editor):
    """Guard for the ZeroDivisionError in the modulo loop."""
    editor.srt_blocks = []
    editor.current_block_index = 0
    editor.find_next_unassigned()          # must not raise


def test_assign_speaker_with_stale_block_index_does_not_crash(editor):
    """A stale index (e.g. after undo shortened the list) must be ignored."""
    editor.srt_blocks = _blocks(1)
    editor.current_block_index = 99
    editor.assign_speaker(0)               # must not raise IndexError


def test_reassigning_same_speaker_does_not_push_undo(editor):
    """Autorepeating a speaker key at the bottom must not flood the undo stack.

    Holding a speaker key down makes it autorepeat; once the selection hits
    the last block, every further press re-assigns it to the speaker it
    already has. Each of those used to push an identical snapshot, so Ctrl+Z
    restored a state indistinguishable from the current one and undo *looked*
    broken.
    """
    _wire_undo_widgets(editor)
    editor.srt_blocks = _blocks(5)
    editor.current_block_index = 0

    for _ in range(5):
        editor.assign_speaker(0)
    depth = len(editor.undo_stack)
    assert depth == 5

    for _ in range(20):                    # keep holding the key
        editor.assign_speaker(0)

    assert len(editor.undo_stack) == depth, (
        "redundant re-assignment pushed undo steps")


def test_redundant_reassignment_does_not_mark_unsaved(editor):
    """A no-op re-assignment must not dirty the project."""
    _wire_undo_widgets(editor)
    editor.srt_blocks = _blocks(3)
    editor.current_block_index = 0
    editor.assign_speaker(0)

    # assign_speaker() advances the selection, so point it back at the block
    # that is now already speaker 0 -- otherwise this tests a fresh
    # assignment to the next (still unassigned) block instead.
    editor.current_block_index = 0
    editor.has_unsaved_changes = False
    editor.mark_unsaved_changes = Mock()
    editor.assign_speaker(0)               # same speaker, same block

    editor.mark_unsaved_changes.assert_not_called()


def test_redundant_reassignment_still_moves_selection(editor):
    """The selection must keep advancing even when the speaker is unchanged."""
    _wire_undo_widgets(editor)
    editor.srt_blocks = _blocks(6)
    editor.current_block_index = 0

    visited = []
    for _ in range(6):
        editor.assign_speaker(0)
        visited.append(editor.current_block_index)

    # Every block got assigned, so it walks forward and parks on the last one.
    assert visited == [1, 2, 3, 4, 5, 5]


def test_undo_after_redundant_repeats_changes_state(editor):
    """Ctrl+Z after holding the key must visibly revert something."""
    _wire_undo_widgets(editor)
    editor.srt_blocks = _blocks(4)
    editor.current_block_index = 0
    for _ in range(4):
        editor.assign_speaker(0)
    for _ in range(10):
        editor.assign_speaker(0)

    before = [b['speaker'] for b in editor.srt_blocks]
    editor.undo()
    after = [b['speaker'] for b in editor.srt_blocks]

    assert before != after, "undo restored an identical state"
    assert after[-1] is None


def test_switching_speaker_is_still_undoable(editor):
    """Only *identical* re-assignments are skipped; real changes must record."""
    _wire_undo_widgets(editor)
    editor.srt_blocks = _blocks(2)
    editor.current_block_index = 0

    editor.assign_speaker(0)               # block 0 -> A
    editor.current_block_index = 0
    depth = len(editor.undo_stack)

    editor.assign_speaker(1)               # block 0 -> B (real change)
    assert editor.srt_blocks[0]['speaker'] == 1
    assert len(editor.undo_stack) == depth + 1

    editor.current_block_index = 0
    depth = len(editor.undo_stack)
    editor.assign_speaker(1)               # B -> B (no change)
    assert len(editor.undo_stack) == depth


# ── transcript viewer mouse interaction ──────────────────────────

def _seg_blocks(n, speaker=None):
    return [{'index': i + 1, 'start_time': '', 'end_time': '',
             'text': f'SEG{i}', 'raw_text': f'SEG{i}',
             'speaker': speaker, 'is_turn_start': True} for i in range(n)]


def test_segment_index_maps_every_displayed_paragraph(app):
    """Clicking any paragraph maps to the right segment.

    The display renders each segment plus a blank spacer, and clips the
    window around the current segment, so this must hold at the top, in the
    middle and at the end of the transcript.
    """
    from PyQt5.QtGui import QTextCursor
    win = _import_window(app)
    try:
        win.srt_blocks = _seg_blocks(20)
        for current in (0, 12, 19):
            win.current_block_index = current
            win.update_display()
            app.processEvents()

            doc = win.text_display.document()
            start = win._display_window_start_index()
            for para in range(doc.blockCount()):
                cursor = QTextCursor(doc.findBlockByNumber(para))
                idx = win._segment_index_at_cursor(cursor)
                expected = start + para // 2
                if expected >= len(win.srt_blocks):
                    assert idx is None, (
                        f"current={current} para={para} should map past the end")
                else:
                    assert idx == expected, (
                        f"current={current} para={para}: got {idx}, "
                        f"expected {expected}")
    finally:
        _close_window(win)


def test_clicking_blank_spacer_maps_to_segment_above(app):
    """The blank line between segments belongs to the segment above it."""
    from PyQt5.QtGui import QTextCursor
    win = _import_window(app)
    try:
        win.srt_blocks = _seg_blocks(6)
        win.current_block_index = 0
        win.update_display()
        app.processEvents()

        doc = win.text_display.document()
        # Paragraph 1 is the spacer after segment 0.
        cursor = QTextCursor(doc.findBlockByNumber(1))
        assert win._segment_index_at_cursor(cursor) == 0
    finally:
        _close_window(win)


def test_select_segment_sets_current_index(app):
    """A single click selects the segment."""
    win = _import_window(app)
    try:
        win.srt_blocks = _seg_blocks(6)
        win.current_block_index = 0
        win.update_display()
        win._select_segment(4)
        assert win.current_block_index == 4
        # Out-of-range is ignored rather than raising.
        win._select_segment(99)
        assert win.current_block_index == 4
    finally:
        _close_window(win)


def test_copy_current_block_text_excludes_display_marker(app):
    """Copy yields the raw segment text, without the '>> ' marker."""
    win = _import_window(app)
    try:
        win.srt_blocks = _seg_blocks(5)
        win.current_block_index = 2
        QApplication.clipboard().setText("PRE-EXISTING")
        win.copy_current_block_text()
        assert QApplication.clipboard().text() == "SEG2"
        assert not QApplication.clipboard().text().startswith(">>")
    finally:
        _close_window(win)


def test_delete_current_block_removes_and_undoes(app):
    """Delete removes the segment, moves selection sensibly, and is undoable."""
    win = _import_window(app)
    try:
        win.srt_blocks = _seg_blocks(5)
        win.current_block_index = 2
        win.skip_delete_confirmation = True
        win.update_display()

        win.delete_current_block()

        assert [b['text'] for b in win.srt_blocks] == \
            ['SEG0', 'SEG1', 'SEG3', 'SEG4']
        # Selection lands on the segment that took its place.
        assert win.current_block_index == 2
        assert win.srt_blocks[2]['text'] == 'SEG3'

        win.undo()
        assert [b['text'] for b in win.srt_blocks] == \
            ['SEG0', 'SEG1', 'SEG2', 'SEG3', 'SEG4']
    finally:
        _close_window(win)


def test_delete_last_segment_clamps_selection(app):
    """Deleting the final segment must not leave the index past the end."""
    win = _import_window(app)
    try:
        win.srt_blocks = _seg_blocks(3)
        win.current_block_index = 2
        win.skip_delete_confirmation = True

        win.delete_current_block()

        assert [b['text'] for b in win.srt_blocks] == ['SEG0', 'SEG1']
        assert win.current_block_index == 1
    finally:
        _close_window(win)


def test_delete_reindexes_overlap_prev_block_idx(app):
    """overlap_info['prev_block_idx'] is a list position and must shift.

    The generators index transcript.blocks with this value, so a stale index
    would point an overlap at the wrong speaker (or out of range).
    """
    win = _import_window(app)
    try:
        win.srt_blocks = _seg_blocks(4)
        win.srt_blocks[3]['overlap_info'] = {'prev_block_idx': 2}
        win.srt_blocks[1]['overlap_info'] = {'prev_block_idx': 0}
        win.current_block_index = 1
        win.skip_delete_confirmation = True

        win.delete_current_block()

        # Blocks are now SEG0, SEG2, SEG3. The overlap that pointed at old
        # index 2 must now point at 1.
        by_text = {b['text']: b for b in win.srt_blocks}
        assert by_text['SEG3']['overlap_info']['prev_block_idx'] == 1
        # The overlap on the deleted segment is gone with it.
        assert 'SEG1' not in by_text
    finally:
        _close_window(win)


def test_delete_refresh_turn_start(app):
    """Deleting can join two segments, changing the survivor's turn flag."""
    win = _import_window(app)
    try:
        win.srt_blocks = [
            {'index': 1, 'start_time': '', 'end_time': '', 'text': 'a',
             'raw_text': 'a', 'speaker': 0, 'is_turn_start': True},
            {'index': 2, 'start_time': '', 'end_time': '', 'text': 'b',
             'raw_text': 'b', 'speaker': 1, 'is_turn_start': True},
            {'index': 3, 'start_time': '', 'end_time': '', 'text': 'c',
             'raw_text': 'c', 'speaker': 0, 'is_turn_start': True},
        ]
        win.current_block_index = 1
        win.skip_delete_confirmation = True

        win.delete_current_block()

        # SEG c now follows speaker 0, so it is no longer a turn start.
        assert win.srt_blocks[1]['text'] == 'c'
        assert win.srt_blocks[1]['is_turn_start'] is False
    finally:
        _close_window(win)


def test_delete_on_empty_transcript_is_safe(app):
    """No blocks means nothing to delete and no crash."""
    win = _import_window(app)
    try:
        win.srt_blocks = []
        win.current_block_index = 0
        win.skip_delete_confirmation = True
        win.delete_current_block()          # must not raise
    finally:
        _close_window(win)


def _para_point(win, para):
    """Screen point at the centre of a document paragraph."""
    from PyQt5.QtCore import QPoint
    doc = win.text_display.document()
    rect = doc.documentLayout().blockBoundingRect(
        doc.findBlockByNumber(para))
    return QPoint(int(rect.center().x()), int(rect.center().y()))


def test_real_mouse_click_selects_segment(app):
    """A genuine left-click on a segment paragraph selects it.

    Goes through the QEvent filter rather than calling _select_segment, so
    the wiring itself is covered -- not just the mapping helper.
    """
    from PyQt5.QtCore import Qt
    from PyQt5.QtTest import QTest

    win = _import_window(app)
    try:
        win.resize(900, 700)
        win.srt_blocks = _seg_blocks(12)
        win.current_block_index = 0
        win.update_display()
        app.processEvents()

        viewport = win.text_display.viewport()
        for target in (1, 3, 5):
            win.current_block_index = 0
            win.update_display()
            app.processEvents()
            QTest.mouseClick(viewport, Qt.LeftButton, Qt.NoModifier,
                             _para_point(win, target * 2))
            app.processEvents()
            assert win.current_block_index == target, (
                f"click on segment {target} selected "
                f"{win.current_block_index}")
    finally:
        _close_window(win)


def test_real_mouse_double_click_plays_from_segment(app):
    """A double-click selects the segment and starts playback there."""
    from PyQt5.QtCore import Qt
    from PyQt5.QtTest import QTest

    win = _import_window(app)
    try:
        win.resize(900, 700)
        win.srt_blocks = _seg_blocks(12)
        win.current_block_index = 0
        win.update_display()
        app.processEvents()

        played = []
        win.play_from_current_segment = lambda: played.append(
            win.current_block_index)

        QTest.mouseDClick(win.text_display.viewport(), Qt.LeftButton,
                          Qt.NoModifier, _para_point(win, 4))
        app.processEvents()

        assert played == [2], f"play triggered for {played}"
        assert win.current_block_index == 2
    finally:
        _close_window(win)


def test_real_right_click_opens_menu_and_selects(app, monkeypatch):
    """Right-click selects the segment and opens the five-item menu."""
    from PyQt5.QtCore import Qt
    from PyQt5.QtTest import QTest
    import editor as editor_module

    win = _import_window(app)
    try:
        win.resize(900, 700)
        win.srt_blocks = _seg_blocks(12)
        win.current_block_index = 0
        win.update_display()
        app.processEvents()

        recorded = []

        class _Action(str):
            def setEnabled(self, flag):
                pass

        class _RecordingMenu:
            def __init__(self, parent=None):
                self._actions = []

            def addAction(self, text):
                self._actions.append(str(text))
                return _Action(text)

            def addSeparator(self):
                pass

            def exec_(self, *a):
                recorded.append(list(self._actions))
                return None          # dismissed without choosing

        monkeypatch.setattr(editor_module, "QMenu", _RecordingMenu)

        QTest.mouseClick(win.text_display.viewport(), Qt.RightButton,
                         Qt.NoModifier, _para_point(win, 6))
        app.processEvents()

        assert recorded == [["Edit", "Delete", "Split",
                             "Merge with following", "Copy"]], recorded
        assert win.current_block_index == 3
    finally:
        _close_window(win)


def test_mouse_click_does_not_move_the_window(app):
    """Clicking a segment must not re-centre or scroll the view.

    Keyboard navigation walks segments sequentially, so centring there is
    helpful. With a mouse it makes text jump out from under the cursor.
    """
    from PyQt5.QtCore import Qt
    from PyQt5.QtTest import QTest

    win = _import_window(app)
    try:
        win.resize(900, 700)
        win.srt_blocks = _seg_blocks(30)
        win.current_block_index = 10
        win._sync_window_anchor()
        win.update_display()
        app.processEvents()

        scrollbar = win.text_display.verticalScrollBar()
        scrollbar.setValue(40)
        app.processEvents()

        window_before = win._display_window_start_index()
        scroll_before = scrollbar.value()

        QTest.mouseClick(win.text_display.viewport(), Qt.LeftButton,
                         Qt.NoModifier, _para_point(win, 2))
        app.processEvents()

        assert win.current_block_index != 10, "click did not select"
        assert win._window_anchor_index == 10, "anchor moved on mouse click"
        assert win._display_window_start_index() == window_before, \
            "visible window shifted on mouse click"
        assert scrollbar.value() == scroll_before, \
            "view scrolled on mouse click"
    finally:
        _close_window(win)


def test_keyboard_navigation_recentres_the_window(app):
    """next/previous walk the window with the selection."""
    win = _import_window(app)
    try:
        win.srt_blocks = _seg_blocks(30)
        win.current_block_index = 10
        win._sync_window_anchor()
        win.update_display()
        app.processEvents()

        win.next_block()
        win.next_block()

        assert win.current_block_index == 12
        assert win._window_anchor_index == 12, "keyboard did not re-centre"
        assert win._display_window_start_index() == 12 - win.context_blocks
    finally:
        _close_window(win)


def test_jump_to_block_recentres(app):
    """An explicit jump should bring the segment into view."""
    win = _import_window(app)
    try:
        win.srt_blocks = _seg_blocks(30)
        win.current_block_index = 0
        win._sync_window_anchor()
        win.update_display()
        app.processEvents()

        class _Item:
            def text(self):
                return "20: segment twenty"

        win.jump_to_block(_Item())

        assert win.current_block_index == 19
        assert win._window_anchor_index == 19
    finally:
        _close_window(win)


def test_wheel_pages_window_without_moving_selection(app):
    """The wheel pans the transcript view but leaves the selection alone."""
    from PyQt5.QtCore import Qt, QPoint, QPointF
    from PyQt5.QtGui import QWheelEvent

    win = _import_window(app)
    try:
        win.resize(900, 700)
        win.srt_blocks = _seg_blocks(30)
        win.current_block_index = 12
        win._sync_window_anchor()
        win.update_display()
        app.processEvents()

        selection_before = win.current_block_index
        anchor_before = win._window_anchor_index

        viewport = win.text_display.viewport()
        app.sendEvent(viewport, QWheelEvent(
            QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, -120),
            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
        app.processEvents()

        assert win.current_block_index == selection_before, \
            "wheel changed the selection"
        assert win._window_anchor_index > anchor_before, "wheel did not page"

        # Scrolling back up returns toward the start.
        moved = win._window_anchor_index
        app.sendEvent(viewport, QWheelEvent(
            QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, 120),
            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
        app.processEvents()
        assert win._window_anchor_index < moved
        assert win.current_block_index == selection_before
    finally:
        _close_window(win)


def _write_project(tmp_path, saved_index, name="proj.capsqual", count=40):
    """Write a minimal .capsqual project resuming at ``saved_index``."""
    blocks = [{'index': i + 1, 'start_time': f"00:00:{i:02d},000",
               'end_time': f"00:00:{i:02d},500",
               'text': f'SEG{i}', 'raw_text': f'SEG{i}',
               'speaker': None, 'is_turn_start': True} for i in range(count)]
    path = os.path.join(str(tmp_path), name)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({
            'srt_blocks': blocks,
            'current_block_index': saved_index,
            'speakers': ['A', 'B', 'C', 'D'],
            'source_file': '',
            'file_has_timestamps': True,
            'audio_file_path': None,
            'project_name': 'Reopen',
            'project_memo': '',
            'text_display_font': {'family': 'Arial', 'size': 12},
            'playback_speed': 1.0,
            'cjk_mode': False,
            'timestamp_style': 'curly',
            'custom_timestamp_pattern': '{HH:mm:ss}',
        }, fh)
    return path


def test_reopening_project_centres_the_saved_segment(app, monkeypatch, tmp_path):
    """A reopened project must show the last-worked-on segment, centred.

    Keyboard navigation is the default way of moving through a transcript,
    so reopening restores that same view: the saved segment in the middle of
    the window.
    """
    from PyQt5.QtWidgets import QMessageBox

    _stub_questions(monkeypatch)
    monkeypatch.setattr(QMessageBox, "information",
                        staticmethod(lambda *a, **k: QMessageBox.Ok))

    win = _import_window(app)
    try:
        win.resize(900, 700)
        path = _write_project(tmp_path, 25)
        win.load_project_from_path(path)
        app.processEvents()

        assert win.current_block_index == 25
        assert win._window_anchor_index == 25, (
            "window was not re-centred on the restored segment")

        start, end = win._window_visible_range()
        assert start <= 25 < end, "restored segment is off-screen"
        # Centred: as many segments below as above within the window.
        assert (start + end - 1) // 2 == 25
    finally:
        _close_window(win)


def test_reopening_project_centres_at_the_edges(app, monkeypatch, tmp_path):
    """First and last saved segments stay visible and are not over-scrolled."""
    from PyQt5.QtWidgets import QMessageBox

    _stub_questions(monkeypatch)
    monkeypatch.setattr(QMessageBox, "information",
                        staticmethod(lambda *a, **k: QMessageBox.Ok))

    win = _import_window(app)
    try:
        win.resize(900, 700)
        for saved in (0, 39):
            path = _write_project(tmp_path, saved,
                                  name=f"p{saved}.capsqual")
            win.load_project_from_path(path)
            app.processEvents()

            assert not _stub_questions.errors, _stub_questions.errors
            assert win.current_block_index == saved
            assert win._window_anchor_index == saved
            start, end = win._window_visible_range()
            assert start <= saved < end
    finally:
        _close_window(win)


def test_reopening_project_scrolls_segment_to_centre(app, monkeypatch,
                                                     tmp_path):
    """The restored segment is vertically centred in the viewport, not just present.

    Uses its own window rather than the shared one: the centring offset is
    computed from the viewport height at load time, and the shared window's
    size is not reliably re-applied between tests, which made the pixel
    comparison measure the wrong viewport.
    """
    from PyQt5.QtWidgets import QMessageBox
    from editor import SRTEditor as _Ed

    monkeypatch.setattr(QMessageBox, "information",
                        staticmethod(lambda *a, **k: QMessageBox.Ok))
    monkeypatch.setattr(QMessageBox, "critical",
                        staticmethod(lambda *a, **k: QMessageBox.Ok))

    win = _Ed()
    try:
        win.resize(900, 700)
        win.show()
        app.processEvents()

        win.load_project_from_path(_write_project(tmp_path, 25))
        app.processEvents()

        doc = win.text_display.document()
        para = win._display_block_paragraph(
            25, win._display_window_start_index())
        block = doc.findBlockByNumber(para)
        rect = doc.documentLayout().blockBoundingRect(block)
        viewport_height = win.text_display.viewport().height()
        scroll = win.text_display.verticalScrollBar().value()
        centre_y = rect.center().y() - scroll

        assert abs(centre_y - viewport_height / 2) < 40, (
            f"segment not centred: {centre_y:.0f} vs {viewport_height / 2:.0f}")
    finally:
        win.has_unsaved_changes = False
        win.close()


def test_undo_restores_window_anchor(app):
    """Undo after scrolling the view must bring the restored segment back."""
    win = _import_window(app)
    try:
        win.srt_blocks = _seg_blocks(30)
        win.current_block_index = 10
        win._sync_window_anchor()
        win.update_display()

        win.assign_speaker(0)
        # Scroll the window away with the wheel-equivalent anchor move.
        win._window_anchor_index = 25
        win.update_display()

        win.undo()

        assert win._window_anchor_index == win.current_block_index, (
            "undo left the restored segment outside the window")
        start, end = win._window_visible_range()
        assert start <= win.current_block_index < end
    finally:
        _close_window(win)


def test_audio_sync_moves_the_window_with_the_selection(app):
    """Auto-sync follows playback, so the window must follow too."""
    win = _import_window(app)
    try:
        win.srt_blocks = [
            {'index': i + 1,
             'start_time': f"00:00:{i * 2:02d},000",
             'end_time': f"00:00:{i * 2 + 1:02d},000",
             'text': f'SEG{i}', 'raw_text': f'SEG{i}',
             'speaker': None, 'is_turn_start': True}
            for i in range(30)
        ]
        win.file_has_timestamps = True
        win.current_block_index = 0
        win._sync_window_anchor()
        win.update_display()

        # Jump playback to segment 20 (starts at 40 s).
        win.auto_sync_with_audio(40.5)

        assert win.current_block_index == 20
        assert win._window_anchor_index == 20, (
            "auto-sync moved the selection without following it with the view")
    finally:
        _close_window(win)


def test_new_subtitle_import_starts_centred_at_top(app, monkeypatch,
                                                   tmp_path):
    """Importing a subtitle file re-anchors the view at the first segment."""
    from PyQt5.QtWidgets import QMessageBox

    _stub_questions(monkeypatch)
    monkeypatch.setattr(QMessageBox, "critical",
                        staticmethod(lambda *a, **k: QMessageBox.Ok))

    win = _import_window(app)
    try:
        win.srt_blocks = _seg_blocks(30)
        win.current_block_index = 20
        win._sync_window_anchor()
        win.update_display()

        win._import_subtitle_file(_write_srt(str(tmp_path)))
        app.processEvents()

        assert win.current_block_index == 0
        assert win._window_anchor_index == 0, (
            "view stayed anchored on the old position after import")
    finally:
        _close_window(win)


# ── waveform failure reporting / project-load message timing ─────

def test_audio_load_failure_emits_loading_failed_not_complete(app):
    """An unreadable audio file must report failure, not success.

    loading_complete used to fire on failure as well, so a caller could not
    tell a rendered waveform from a failed one -- and a "Success" message
    could appear for a waveform that never loaded.
    """
    from widgets import WaveformViewer, _AudioLoaderWorker

    viewer = WaveformViewer()
    failed, completed = [], []
    viewer.loading_failed.connect(lambda reason: failed.append(reason))
    viewer.loading_complete.connect(lambda: completed.append(True))

    worker = _AudioLoaderWorker("/definitely/not/a/real/file.wav")
    worker.finished.connect(viewer._on_audio_loaded)
    worker.run()
    app.processEvents()

    assert failed, "loading_failed was not emitted for unreadable audio"
    assert not completed, "loading_complete fired for a failed audio load"
    assert failed[0], "failure carried no reason"
    viewer.deleteLater()
    app.processEvents()


def test_peaks_failure_emits_loading_failed(app):
    """A failure while computing peaks is reported, not left hanging.

    The peaks step is the end of waveform rendering; an uncaught exception
    there would never emit anything and leave the spinner running forever.
    """
    from widgets import WaveformViewer, _PeaksWorker

    viewer = WaveformViewer()
    failed, completed = [], []
    viewer.loading_failed.connect(lambda reason: failed.append(reason))
    viewer.loading_complete.connect(lambda: completed.append(True))

    worker = _PeaksWorker(None, 44100, 1.0, 100, 0.0, 1.0)  # raises
    worker.finished.connect(viewer._on_peaks_computed)
    worker.run()
    app.processEvents()

    assert failed, "loading_failed was not emitted for a peaks failure"
    assert not completed
    viewer.deleteLater()
    app.processEvents()


def test_peaks_success_still_emits_loading_complete(app):
    """The happy path is unchanged."""
    import numpy as np
    from widgets import WaveformViewer, _PeaksWorker

    viewer = WaveformViewer()
    failed, completed = [], []
    viewer.loading_failed.connect(lambda reason: failed.append(reason))
    viewer.loading_complete.connect(lambda: completed.append(True))

    data = np.zeros(44100, dtype="float32")
    worker = _PeaksWorker(data, 44100, 1.0, 50, 0.0, 1.0)
    worker.finished.connect(viewer._on_peaks_computed)
    worker.run()
    app.processEvents()

    assert completed, "loading_complete was not emitted on success"
    assert not failed
    viewer.deleteLater()
    app.processEvents()


def test_waveform_failure_raises_a_warning(app, monkeypatch):
    """The failure handler surfaces a visible warning with the reason."""
    from PyQt5.QtWidgets import QMessageBox

    warnings_seen = []
    monkeypatch.setattr(
        QMessageBox, "warning",
        staticmethod(lambda *a, **k: warnings_seen.append(a[1:])
                     or QMessageBox.Ok))

    win = _import_window(app)
    try:
        win._on_waveform_failed("boom: unsupported codec")
        assert warnings_seen, "no warning shown for a waveform failure"
        title, text = warnings_seen[0][0], warnings_seen[0][1]
        assert "unsupported codec" in text, f"{title}: {text}"
    finally:
        _close_window(win)


def test_project_load_message_is_not_deferred(app, monkeypatch, tmp_path):
    """The success dialog shows during load, not later from a waveform signal.

    It used to be deferred until the waveform finished rendering, so it could
    pop up long after the user had moved on to other work.
    """
    from PyQt5.QtWidgets import QMessageBox

    infos = []
    monkeypatch.setattr(
        QMessageBox, "information",
        staticmethod(lambda *a, **k: infos.append(str(a[1:])) or QMessageBox.Ok))
    monkeypatch.setattr(
        QMessageBox, "critical",
        staticmethod(lambda *a, **k: QMessageBox.Ok))

    # The source must no longer defer the message onto loading_complete.
    import editor as _editor_module
    source = open(_editor_module.__file__, encoding="utf-8").read()
    assert "_on_waveform_ready" not in source, (
        "project-load success dialog is deferred again")

    win = _import_window(app)
    try:
        infos.clear()
        win.load_project_from_path(_write_project(tmp_path, 0))
        app.processEvents()
        assert len(infos) == 1, f"expected one success box, saw {infos}"
    finally:
        _close_window(win)


def test_setup_shortcuts_survives_already_disconnected_shortcuts(app):
    """setup_shortcuts must not raise when a stale QShortcut is disconnected.

    QShortcut.disconnect() raises TypeError("disconnect() of all signals
    failed") when the shortcut has no connections left. That exception used to
    abort the caller -- project loading swallowed it and bailed out before
    restoring the window anchor, leaving the reopened project uncentred.
    """
    from PyQt5.QtWidgets import QShortcut

    win = _import_window(app)
    try:
        # Leave shortcuts alive but disconnected, as happens when
        # deleteLater() has not run yet after an earlier setup_shortcuts().
        for shortcut in win.findChildren(QShortcut):
            try:
                shortcut.disconnect()
            except TypeError:
                pass

        win.setup_shortcuts()          # must not raise
    finally:
        _close_window(win)


def test_ctrl_wheel_zooms_and_does_not_page(app):
    """Ctrl+wheel must reach QTextEdit's native font zoom.

    The plain-wheel handler consumed every wheel event, which silently
    removed CapsQual's long-standing Ctrl+wheel zoom. Ctrl+wheel is now
    passed through to the widget untouched.
    """
    from PyQt5.QtCore import Qt, QPoint, QPointF
    from PyQt5.QtGui import QWheelEvent

    win = _import_window(app)
    try:
        win.resize(900, 700)
        win.srt_blocks = _seg_blocks(20)
        win.current_block_index = 5
        win._sync_window_anchor()
        win.update_display()
        app.processEvents()

        display = win.text_display
        viewport = display.viewport()

        def font_pt():
            return display.document().defaultFont().pointSizeF()

        def ctrl_wheel(dy):
            app.sendEvent(viewport, QWheelEvent(
                QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, dy),
                Qt.NoButton, Qt.ControlModifier, Qt.NoScrollPhase, False))
            app.processEvents()

        size_before = font_pt()
        anchor_before = win._window_anchor_index

        ctrl_wheel(120)
        assert font_pt() > size_before, "Ctrl+wheel did not zoom in"
        assert win._window_anchor_index == anchor_before, \
            "Ctrl+wheel paged the transcript instead of zooming"

        size_zoomed = font_pt()
        ctrl_wheel(-120)
        assert font_pt() < size_zoomed, "Ctrl+wheel did not zoom out"
    finally:
        _close_window(win)


def test_plain_wheel_does_not_zoom(app):
    """Paging must not disturb the font size."""
    from PyQt5.QtCore import Qt, QPoint, QPointF
    from PyQt5.QtGui import QWheelEvent

    win = _import_window(app)
    try:
        win.srt_blocks = _seg_blocks(20)
        win.current_block_index = 5
        win._sync_window_anchor()
        win.update_display()
        app.processEvents()

        display = win.text_display
        font_before = display.document().defaultFont().pointSizeF()
        anchor_before = win._window_anchor_index

        app.sendEvent(display.viewport(), QWheelEvent(
            QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, -120),
            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
        app.processEvents()

        assert display.document().defaultFont().pointSizeF() == font_before
        assert win._window_anchor_index != anchor_before, "plain wheel did not page"
    finally:
        _close_window(win)


def test_wheel_clamps_at_transcript_ends(app):
    """Wheel paging stops at the first and last segment."""
    from PyQt5.QtCore import Qt, QPoint, QPointF
    from PyQt5.QtGui import QWheelEvent

    win = _import_window(app)
    try:
        win.srt_blocks = _seg_blocks(8)
        win.current_block_index = 0
        win._sync_window_anchor()
        win.update_display()
        app.processEvents()

        viewport = win.text_display.viewport()
        for _ in range(10):                     # scroll far up
            app.sendEvent(viewport, QWheelEvent(
                QPointF(10, 10), QPointF(10, 10), QPoint(0, 0),
                QPoint(0, 120), Qt.NoButton, Qt.NoModifier,
                Qt.NoScrollPhase, False))
        app.processEvents()
        assert win._window_anchor_index == 0

        for _ in range(10):                     # scroll far down
            app.sendEvent(viewport, QWheelEvent(
                QPointF(10, 10), QPointF(10, 10), QPoint(0, 0),
                QPoint(0, -120), Qt.NoButton, Qt.NoModifier,
                Qt.NoScrollPhase, False))
        app.processEvents()
        assert win._window_anchor_index == 7
    finally:
        _close_window(win)


def test_anchor_clamped_when_blocks_shrink(app):
    """A stale anchor must not render an empty window."""
    win = _import_window(app)
    try:
        win.srt_blocks = _seg_blocks(30)
        win.current_block_index = 20
        win._sync_window_anchor()
        win.update_display()

        # Simulate a wholesale replacement (import/undo) without a reset.
        win.srt_blocks = _seg_blocks(5)
        win.current_block_index = 0
        win.update_display()
        app.processEvents()

        start, end = win._window_visible_range()
        assert start < len(win.srt_blocks)
        assert end > start, "empty window with a stale anchor"
    finally:
        _close_window(win)


def test_context_menu_merge_disabled_on_last_segment(app, monkeypatch):
    """Merge has nothing to merge with on the final segment."""
    import editor as editor_module

    win = _import_window(app)
    try:
        win.srt_blocks = _seg_blocks(4)
        win.current_block_index = 3
        win.update_display()

        state = {}

        class _Action(str):
            def setEnabled(self, flag):
                state[str(self)] = flag

        class _RecordingMenu:
            def __init__(self, parent=None):
                pass

            def addAction(self, text):
                return _Action(text)

            def addSeparator(self):
                pass

            def exec_(self, *a):
                return None

        monkeypatch.setattr(editor_module, "QMenu", _RecordingMenu)
        win._show_segment_context_menu(_para_point(win, 6))

        assert state.get("Merge with following") is False
    finally:
        _close_window(win)


def test_delete_confirmation_dialog_remembers_for_session(app, monkeypatch):
    """Ticking 'don't ask again' suppresses the prompt for the session."""
    from PyQt5.QtWidgets import QDialog
    import editor as editor_module

    win = _import_window(app)
    try:
        win.srt_blocks = _seg_blocks(4)
        win.current_block_index = 1
        assert win.skip_delete_confirmation is False

        shown = []

        class _FakeDialog:
            def __init__(self, preview, parent=None):
                shown.append(preview)

            def exec_(self):
                return QDialog.Accepted

            def dont_ask_again(self):
                return True

        monkeypatch.setattr(editor_module, "DeleteSegmentDialog", _FakeDialog)
        win.delete_current_block()
        assert len(shown) == 1, "confirmation dialog was not shown"
        assert win.skip_delete_confirmation is True

        # Second delete must not prompt again.
        win.current_block_index = 0
        win.delete_current_block()
        assert len(shown) == 1, "prompt reappeared despite 'don't ask again'"
    finally:
        _close_window(win)


def test_delete_cancelled_keeps_segment(app, monkeypatch):
    """Cancelling the confirmation must leave the transcript untouched."""
    from PyQt5.QtWidgets import QDialog
    import editor as editor_module

    win = _import_window(app)
    try:
        win.srt_blocks = _seg_blocks(4)
        win.current_block_index = 1

        class _FakeDialog:
            def __init__(self, preview, parent=None):
                pass

            def exec_(self):
                return QDialog.Rejected

            def dont_ask_again(self):
                return False

        monkeypatch.setattr(editor_module, "DeleteSegmentDialog", _FakeDialog)
        win.delete_current_block()

        assert len(win.srt_blocks) == 4
        assert win.srt_blocks[1]['text'] == 'SEG1'
    finally:
        _close_window(win)


# ── insert pauses for gaps: speaker-turn skipping ────────────────

def _pause_blocks(speakers):
    """Blocks with 5 s gaps, one per speaker entry."""
    out = []
    for i, spk in enumerate(speakers):
        out.append({
            'index': i + 1,
            'start_time': f"00:00:{i * 10:02d},000",
            'end_time': f"00:00:{i * 10 + 5:02d},000",
            'text': f'S{i}', 'raw_text': f'S{i}',
            'speaker': spk, 'is_turn_start': True,
        })
    return out


def _run_insert_pauses(editor, monkeypatch, mode="attach", threshold=4.0,
                       skip_turns=True, min_gap=0.05):
    """Drive insert_pauses_for_gaps with a canned settings payload."""
    import editor as editor_module
    from PyQt5.QtWidgets import QDialog, QMessageBox

    settings = {
        'convention': 'gat2', 'use_measured': False, 'measured_threshold': 2,
        'min_gap': min_gap, 'mode': mode, 'threshold': threshold,
        'skip_speaker_turns': skip_turns,
    }

    class _FakeDialog:
        def __init__(self, *a, **k):
            pass

        def exec_(self):
            return QDialog.Accepted

        def get_settings(self):
            return settings

    monkeypatch.setattr(editor_module, "InsertPausesDialog", _FakeDialog)
    # The completion message is modal; stub it so the test cannot hang.
    monkeypatch.setattr(QMessageBox, "information",
                        staticmethod(lambda *a, **k: QMessageBox.Ok))
    editor.insert_pauses_for_gaps()


def test_pause_skip_turns_default_is_on(app):
    """The checkbox exists, is labelled as requested, and defaults to on."""
    from dialogs import InsertPausesDialog

    dialog = InsertPausesDialog()
    try:
        # Label wording lives in dialogs.py; assert on the substance (it is
        # the speaker-turn checkbox) rather than exact phrasing, so a copy
        # tweak does not fail this test.
        assert "speaker turn" in dialog.skip_turn_check.text().lower()
        assert dialog.skip_turn_check.isChecked() is True
        assert dialog.get_settings()['skip_speaker_turns'] is True

        dialog.skip_turn_check.setChecked(False)
        assert dialog.get_settings()['skip_speaker_turns'] is False
    finally:
        dialog.close()


def test_attach_mode_skips_pauses_at_speaker_turns(editor, monkeypatch):
    """A change of speaker suppresses the prepended pause, but only there."""
    _wire_undo_widgets(editor)
    # A -> B is a turn; B -> B is not; B -> None is unassigned, not a turn.
    editor.srt_blocks = _pause_blocks([0, 1, 1, None])
    editor.current_block_index = 0

    _run_insert_pauses(editor, monkeypatch, mode="attach", skip_turns=True)

    texts = [b['text'] for b in editor.srt_blocks]
    assert texts[1] == 'S1', "pause was prepended at a speaker turn"
    assert texts[2].startswith('('), "pause missing for same-speaker gap"
    assert texts[3].startswith('('), "pause missing for unassigned neighbour"


def test_attach_mode_without_skipping_inserts_at_turns(editor, monkeypatch):
    """Unchecking the box restores the old behaviour."""
    _wire_undo_widgets(editor)
    editor.srt_blocks = _pause_blocks([0, 1, 1, None])
    editor.current_block_index = 0

    _run_insert_pauses(editor, monkeypatch, mode="attach", skip_turns=False)

    texts = [b['text'] for b in editor.srt_blocks]
    assert texts[1].startswith('(')
    assert texts[2].startswith('(')
    assert texts[3].startswith('(')


def test_separate_mode_ignores_skip_turns(editor, monkeypatch):
    """Pauses on their own line are always inserted, even at speaker turns."""
    _wire_undo_widgets(editor)
    editor.srt_blocks = _pause_blocks([0, 1, 1, None])
    editor.current_block_index = 0

    _run_insert_pauses(editor, monkeypatch, mode="separate", skip_turns=True)

    pause_blocks = [b for b in editor.srt_blocks if b.get('is_pause')]
    assert len(pause_blocks) == 3, (
        f"expected 3 separate pause lines, got {len(pause_blocks)}")
    # The turn gap must still have produced one.
    texts = [b['text'] for b in editor.srt_blocks]
    assert texts[1].startswith('('), "separate pause at a turn was skipped"


def test_threshold_mode_leaves_separate_branch_unaffected(editor, monkeypatch):
    """Gaps above the threshold get their own line regardless of the box."""
    _wire_undo_widgets(editor)
    editor.srt_blocks = _pause_blocks([0, 1, 1, None])
    editor.current_block_index = 0

    # Every 5 s gap exceeds a 4 s threshold -> all separate.
    _run_insert_pauses(editor, monkeypatch, mode="threshold",
                       threshold=4.0, skip_turns=True)

    pause_blocks = [b for b in editor.srt_blocks if b.get('is_pause')]
    assert len(pause_blocks) == 3


def test_threshold_mode_attaches_are_skipped(editor, monkeypatch):
    """Gaps below the threshold fall through to the attach branch and skip."""
    _wire_undo_widgets(editor)
    editor.srt_blocks = _pause_blocks([0, 1, 1, None])
    editor.current_block_index = 0

    # Threshold above every gap -> all attach -> the A->B turn is skipped.
    _run_insert_pauses(editor, monkeypatch, mode="threshold",
                       threshold=999.0, skip_turns=True)

    texts = [b['text'] for b in editor.srt_blocks]
    assert texts[1] == 'S1', "attach-phase pause at a turn was not skipped"
    assert texts[2].startswith('(')
    assert texts[3].startswith('(')


def test_threshold_mode_attaches_not_skipped_when_disabled(editor, monkeypatch):
    """With the box unchecked, attach-phase pauses appear at turns too."""
    _wire_undo_widgets(editor)
    editor.srt_blocks = _pause_blocks([0, 1, 1, None])
    editor.current_block_index = 0

    _run_insert_pauses(editor, monkeypatch, mode="threshold",
                       threshold=999.0, skip_turns=False)

    texts = [b['text'] for b in editor.srt_blocks]
    assert texts[1].startswith('(')
    assert texts[2].startswith('(')
    assert texts[3].startswith('(')


def test_is_speaker_turn_helper(editor):
    """Only two different, *assigned* speakers count as a turn."""
    turn = SRTEditor._is_speaker_turn

    assert turn({'speaker': 0}, {'speaker': 1}) is True
    assert turn({'speaker': 0}, {'speaker': 0}) is False
    assert turn({'speaker': None}, {'speaker': 1}) is False
    assert turn({'speaker': 0}, {'speaker': None}) is False
    assert turn({'speaker': None}, {'speaker': None}) is False
    # Missing keys must not raise.
    assert turn({}, {'speaker': 1}) is False


# ── JSON import options ──────────────────────────────────────────

WHISPER_LIKE = {
    "tokens": ["Hel", "lo ", "world", " again", " friend"],
    # A large gap before "friend" is what auto-segmentation keys off.
    "timestamps": [0.0, 0.5, 1.0, 6.0, 6.5],
}


def test_json_has_tokens_detection(editor):
    """Only Whisper-style token payloads offer segmentation options."""
    assert SRTEditor._json_has_tokens(WHISPER_LIKE) is True
    assert SRTEditor._json_has_tokens({"text": "hi"}) is False
    assert SRTEditor._json_has_tokens([{"text": "hi"}]) is False
    # Half a payload is not enough.
    assert SRTEditor._json_has_tokens({"tokens": ["a"]}) is False


def test_json_import_prompts_and_honours_one_block(editor):
    """Choosing 'one continuous block' collapses the whole payload."""
    blocks = parse_json(WHISPER_LIKE, import_option="one_block")
    assert len(blocks) == 1
    assert blocks[0]['text'] == "Hello world again friend"


def test_json_import_tokens_option(editor):
    """'tokens' yields one block per token, with per-token timestamps."""
    blocks = parse_json(WHISPER_LIKE, import_option="tokens")
    assert len(blocks) == len(WHISPER_LIKE["tokens"])
    assert blocks[0]['text'] == "Hel"
    assert blocks[0]['start_time'] == "00:00:00,000"


def test_json_import_auto_segment_option(editor):
    """'auto_segment' splits on pauses rather than per token."""
    blocks = parse_json(WHISPER_LIKE, import_option="auto_segment")
    assert 1 < len(blocks) < len(WHISPER_LIKE["tokens"])
    joined = "".join(b['text'] for b in blocks)
    assert joined.replace(" ", "") == "Hello world again friend".replace(" ", "")


def test_json_default_without_option_is_one_block(editor):
    """Documents the regression: omitting import_option collapses the file.

    The editor used to call parse_json(content) with no option after parsing
    was extracted to parsers.py, which silently defaulted every JSON file to
    a single block instead of showing the import-options dialog.
    """
    blocks = parse_json(WHISPER_LIKE)
    assert len(blocks) == 1, "default changed; update the editor call site"


def test_non_token_json_skips_the_dialog(editor):
    """A plain payload must not pop a dialog with nothing to choose."""
    plain = {"text": "just one line"}
    # No dialog can be answered here; if the code tried to show one this
    # would hang rather than fail, so assert on the detection helper instead.
    assert SRTEditor._json_has_tokens(plain) is False
    blocks = parse_json(plain)
    assert len(blocks) == 1
    assert blocks[0]['text'] == "just one line"


def _answer_json_dialog(app, accept_option=None):
    """Timer callback that answers the modal JsonImportDialog.

    Returns a one-element list that records whether the dialog was seen, so a
    missing dialog is reported as a failure instead of hanging the test.
    """
    from PyQt5.QtCore import QTimer
    from dialogs import JsonImportDialog

    seen = []

    def _handler():
        from PyQt5.QtWidgets import QApplication
        inst = QApplication.instance()
        for widget in inst.topLevelWidgets():
            if isinstance(widget, JsonImportDialog):
                seen.append(True)
                if accept_option is None:
                    widget.reject()
                else:
                    {
                        "one_block": widget.one_block_radio,
                        "tokens": widget.tokens_radio,
                        "auto_segment": widget.auto_radio,
                    }[accept_option].setChecked(True)
                    widget.accept()
                return

    QTimer.singleShot(20, _handler)
    return seen


def test_json_import_shows_options_dialog(app):
    """Loading a token JSON file must ask how to segment it.

    This is the regression guard for the dropped dialog: parsing was moved to
    parsers.py and the call site became a bare ``parse_json(content)``, which
    defaulted every file to one block and never prompted.
    """
    win = _import_window(app)
    try:
        seen = _answer_json_dialog(app, accept_option="tokens")

        blocks = win._load_json_with_options(WHISPER_LIKE)
        app.processEvents()

        assert seen, "the JSON import-options dialog was never shown"
        assert blocks is not None
        assert len(blocks) == len(WHISPER_LIKE["tokens"]), (
            "chosen 'tokens' option was not honoured")
    finally:
        win.has_unsaved_changes = False
        win.close()


def test_json_import_cancel_leaves_transcript_untouched(app):
    """Cancelling the dialog must not disturb the open transcript."""
    win = _import_window(app)
    try:
        win.srt_blocks = _blocks(1)
        win.srt_blocks[0]['text'] = "ORIGINAL"
        win.srt_blocks[0]['raw_text'] = "ORIGINAL"
        win.current_block_index = 0

        _answer_json_dialog(app, accept_option=None)   # cancel
        result = win._load_json_with_options(WHISPER_LIKE)
        app.processEvents()

        assert result is None, "cancel should signal 'no blocks'"
        assert len(win.srt_blocks) == 1
        assert win.srt_blocks[0]['text'] == "ORIGINAL"
    finally:
        win.has_unsaved_changes = False
        win.close()


def test_seek_without_audio_player_is_noop(editor):
    """Transport methods must not raise when no audio is loaded."""
    editor.seek_interval = 5.0
    editor.audio_player = None
    editor.rewind_audio()
    editor.forward_audio()

# ── configurable volume ──────────────────────────────────────────

class _VolumePlayer:
    """Fake player that records the volume it was given."""

    def __init__(self):
        self.received = None

    def set_volume(self, volume):
        self.received = volume
        return True

    def cleanup(self):
        pass


def test_volume_defaults_to_full(editor):
    """With no stored preference the volume is unity gain (100)."""
    assert editor._load_volume(_FakeSettings(present=False)) == 100


def test_volume_reads_stored_value(editor):
    """A stored numeric preference is honoured."""
    assert editor._load_volume(_FakeSettings(80)) == 80


def test_volume_accepts_string_value(editor):
    """QSettings hands back strings for hand-written keys."""
    assert editor._load_volume(_FakeSettings("65")) == 65


def test_volume_falls_back_on_junk(editor):
    """An unreadable preference must not crash startup."""
    assert editor._load_volume(_FakeSettings("garbage")) == 100


def test_volume_falls_back_on_nan(editor):
    """NaN/inf parse as floats but are not usable volumes."""
    assert editor._load_volume(_FakeSettings(float("nan"))) == 100
    assert editor._load_volume(_FakeSettings(float("inf"))) == 100


def test_volume_is_clamped_to_range(editor):
    """Out-of-range stored values are clamped, not obeyed."""
    from utils import VOLUME_MIN, VOLUME_MAX
    assert editor._load_volume(_FakeSettings(250)) == VOLUME_MAX
    assert editor._load_volume(_FakeSettings(-5)) == VOLUME_MIN


def test_apply_volume_pushes_to_player(editor):
    """The configured volume reaches the live player."""
    editor.volume = 72
    editor.audio_player = _VolumePlayer()
    editor._apply_volume()
    assert editor.audio_player.received == 72


def test_apply_volume_without_player_is_noop(editor):
    """No audio loaded must not raise."""
    editor.volume = 72
    editor.audio_player = None
    editor._apply_volume()


def test_apply_volume_tolerates_player_without_set_volume(editor):
    """A player lacking set_volume must not raise (older/alternative players)."""
    class _NoVolumePlayer:
        """Has cleanup() (teardown needs it) but not set_volume()."""

        def cleanup(self):
            pass

    editor.volume = 72
    editor.audio_player = _NoVolumePlayer()
    editor._apply_volume()


def test_settings_dialog_seek_slider(app):
    """The dialog slider round-trips the interval and pluralises its label."""
    from PyQt5.QtGui import QFont
    from dialogs import SettingsDialog

    dialog = SettingsDialog(QFont("Arial", 12), "light", False, "",
                            seek_interval=12.0)
    try:
        assert dialog.seek_slider.value() == 12
        assert dialog.get_seek_interval() == 12.0
        assert dialog.seek_value_label.text() == "12 seconds"

        dialog.seek_slider.setValue(1)
        assert dialog.seek_value_label.text() == "1 second"

        dialog.seek_slider.setValue(60)
        assert dialog.get_seek_interval() == 60.0
    finally:
        dialog.close()


def test_settings_dialog_clamps_incoming_value(app):
    """A wild stored preference cannot push the slider out of range."""
    from PyQt5.QtGui import QFont
    from dialogs import SettingsDialog
    from utils import SEEK_INTERVAL_MIN, SEEK_INTERVAL_MAX

    for stored, expected in [(-10, SEEK_INTERVAL_MIN),
                             (9999, SEEK_INTERVAL_MAX),
                             (float("nan"), 5),
                             ("junk", 5)]:
        dialog = SettingsDialog(QFont("Arial", 12), "light", False, "",
                                seek_interval=stored)
        try:
            assert dialog.get_seek_interval() == expected
        finally:
            dialog.close()


def test_settings_dialog_defaults_without_seek_arg(app):
    """The seek parameter is optional so existing callers keep working."""
    from PyQt5.QtGui import QFont
    from dialogs import SettingsDialog

    dialog = SettingsDialog(QFont("Arial", 12), "light", False, "")
    try:
        assert dialog.get_seek_interval() == 5.0
        assert dialog.get_volume() == 100
    finally:
        dialog.close()


def test_player_set_volume_clamps_and_caches(app):
    """VlcAudioPlayer clamps to 0-100 and caches the value.

    Constructed normally on purpose. ``VlcAudioPlayer`` extends ``QThread``,
    so fabricating one with ``__new__`` to dodge the VLC import leaves the Qt
    base uninitialised -- which PyQt turns into a fail-fast interpreter abort
    (exit 0xC0000409) rather than a normal test failure.
    """
    from audio_players import VlcAudioPlayer

    player = VlcAudioPlayer()
    try:
        # The cache is the contract that matters: a level chosen before any
        # media is loaded must survive until a file is opened.
        player.volume = 100
        player.set_volume(80)
        assert player.get_volume() == 80

        player.set_volume(150)
        assert player.get_volume() == 100
        player.set_volume(-10)
        assert player.get_volume() == 0

        # Non-numeric input leaves the previous value untouched.
        player.set_volume("junk")
        assert player.get_volume() == 0

        if player.vlc_available:
            # With a real backend the clamped level is applied for real.
            assert player.set_volume(80) is True
            assert player.get_volume() == 80
    finally:
        player.cleanup()


def test_settings_dialog_volume_slider(app):
    """The dialog volume slider round-trips and formats as a percentage."""
    from PyQt5.QtGui import QFont
    from dialogs import SettingsDialog

    dialog = SettingsDialog(QFont("Arial", 12), "light", False, "", volume=80)
    try:
        assert dialog.volume_slider.value() == 80
        assert dialog.get_volume() == 80
        assert dialog.volume_value_label.text() == "80%"

        dialog.volume_slider.setValue(0)
        assert dialog.volume_value_label.text() == "0%"
        dialog.volume_slider.setValue(100)
        assert dialog.get_volume() == 100
    finally:
        dialog.close()


def test_settings_dialog_volume_clamps_incoming(app):
    """A wild stored volume cannot push the slider out of range."""
    from PyQt5.QtGui import QFont
    from dialogs import SettingsDialog
    from utils import VOLUME_MIN, VOLUME_MAX

    for stored, expected in [(-20, VOLUME_MIN),
                             (250, VOLUME_MAX),
                             (float("nan"), 100),
                             ("junk", 100)]:
        dialog = SettingsDialog(QFont("Arial", 12), "light", False, "",
                                volume=stored)
        try:
            assert dialog.get_volume() == expected
        finally:
            dialog.close()


def _button_order(dialog):
    """Return the dialog's buttons ordered by on-screen x position."""
    return [text for _, text in sorted(
        (btn.x(), btn.text())
        for btn in (dialog.apply_button, dialog.ok_button, dialog.cancel_button))]


def test_settings_dialog_has_apply_button_left_of_ok(app):
    """Apply sits immediately left of OK, with Cancel rightmost."""
    from PyQt5.QtGui import QFont
    from dialogs import SettingsDialog

    dialog = SettingsDialog(QFont("Arial", 12), "light", False, "")
    try:
        dialog.show()
        app.processEvents()

        assert _button_order(dialog) == ["Apply", "OK", "Cancel"], (
            f"unexpected order: {_button_order(dialog)}")

        assert dialog.apply_button.x() < dialog.ok_button.x() < dialog.cancel_button.x()
    finally:
        dialog.close()


def test_button_order_survives_styling_and_resize(app):
    """The order must not be re-sorted by Qt after construction.

    This is the regression guard for the QDialogButtonBox approach, whose
    internal re-layout silently restored its own per-style order on the
    native Windows style.
    """
    from PyQt5.QtGui import QFont
    from dialogs import SettingsDialog

    dialog = SettingsDialog(QFont("Arial", 12), "light", False, "")
    try:
        dialog.show()
        app.processEvents()
        # Force the events that made QDialogButtonBox re-sort itself.
        dialog.resize(520, 560)
        app.processEvents()
        dialog.setStyleSheet("")
        app.processEvents()

        assert _button_order(dialog) == ["Apply", "OK", "Cancel"], (
            f"order changed after repolish: {_button_order(dialog)}")
    finally:
        dialog.close()


def test_apply_disabled_until_something_changes(app):
    """Apply starts disabled so a stray click cannot write preferences."""
    from PyQt5.QtGui import QFont
    from PyQt5.QtWidgets import QDialogButtonBox
    from dialogs import SettingsDialog

    dialog = SettingsDialog(QFont("Arial", 12), "light", False, "")
    try:
        assert not dialog.apply_button.isEnabled()

        dialog.volume_slider.setValue(42)
        assert dialog.apply_button.isEnabled()
    finally:
        dialog.close()


def test_apply_enabled_by_theme_and_seek_and_cjk(app):
    """Every control that can change a setting enables Apply."""
    from PyQt5.QtGui import QFont
    from PyQt5.QtWidgets import QDialogButtonBox
    from dialogs import SettingsDialog

    for mutate in (
        lambda d: d.seek_slider.setValue(30),
        lambda d: d.cjk_checkbox.setChecked(True),
        lambda d: d.theme_toggle.set_dark(not d.theme_toggle.is_dark()),
    ):
        dialog = SettingsDialog(QFont("Arial", 12), "light", False, "")
        try:
            assert not dialog.apply_button.isEnabled()
            mutate(dialog)
            assert dialog.apply_button.isEnabled()
        finally:
            dialog.close()


def test_apply_emits_and_keeps_dialog_open(app):
    """Apply fires the signal and does NOT accept/close the dialog."""
    from PyQt5.QtGui import QFont
    from PyQt5.QtWidgets import QDialogButtonBox, QDialog
    from dialogs import SettingsDialog

    dialog = SettingsDialog(QFont("Arial", 12), "light", False, "")
    try:
        dialog.show()
        app.processEvents()
        fired = []
        dialog.apply_requested.connect(lambda: fired.append(True))

        apply_btn = dialog.apply_button
        # Apply is disabled until something changes, and a disabled button
        # emits no clicked() -- so make a change first.
        dialog.volume_slider.setValue(33)
        assert apply_btn.isEnabled()

        apply_btn.click()
        app.processEvents()

        assert fired, "apply_requested was not emitted"
        assert dialog.isVisible(), "Apply must not close the dialog"
        assert dialog.result() != QDialog.Accepted
    finally:
        dialog.close()


def test_apply_settings_is_idempotent(app):
    """Re-applying identical values must not repeat side effects.

    Apply can be pressed any number of times, and OK applies again on top,
    so _apply_settings has to be safe to call repeatedly.
    """
    from PyQt5.QtGui import QFont
    from editor import SRTEditor
    from transcript import Transcript
    from dialogs import SettingsDialog

    editor = SRTEditor.__new__(SRTEditor)
    editor.transcript = Transcript()      # backs the cjk_mode property
    editor.text_display_font = QFont("Arial", 12)
    editor.cjk_mode = False
    editor.seek_interval = 5.0
    editor.volume = 80

    counts = {"volume": 0, "tooltips": 0, "display": 0, "mark": 0}
    editor.apply_viewer_theme = lambda theme: None
    editor.text_display = type("D", (), {"setFont": lambda s, f: None})()
    editor._apply_volume = lambda: counts.__setitem__("volume", counts["volume"] + 1)
    editor._update_audio_button_tooltips = (
        lambda: counts.__setitem__("tooltips", counts["tooltips"] + 1))
    editor.update_display = (
        lambda: counts.__setitem__("display", counts["display"] + 1))
    editor.mark_unsaved_changes = (
        lambda: counts.__setitem__("mark", counts["mark"] + 1))

    dialog = SettingsDialog(QFont("Arial", 12), "light", False, "",
                            seek_interval=5.0, volume=80)
    try:
        # Nothing changed: no side effects at all.
        editor._apply_settings(dialog, "")
        assert counts == {"volume": 0, "tooltips": 0, "display": 0, "mark": 0}

        # Change volume: exactly one volume application.
        dialog.volume_slider.setValue(40)
        editor._apply_settings(dialog, "")
        assert editor.volume == 40
        assert counts["volume"] == 1

        # Apply the identical state again: still just the one.
        editor._apply_settings(dialog, "")
        assert counts["volume"] == 1
    finally:
        dialog.close()


def test_audio_settings_has_both_sliders_and_no_hint_labels(app):
    """Audio Settings shows Volume above Seek interval, with no help text."""
    from PyQt5.QtGui import QFont
    from PyQt5.QtWidgets import QGroupBox, QLabel, QSlider
    from dialogs import SettingsDialog

    dialog = SettingsDialog(QFont("Arial", 12), "light", False, "")
    try:
        # Geometry is only meaningful once the widget has been laid out.
        dialog.show()
        app.processEvents()

        groups = [g for g in dialog.findChildren(QGroupBox)
                  if g.title() == "Audio Settings"]
        assert len(groups) == 1
        audio = groups[0]

        assert len(audio.findChildren(QSlider)) == 2

        # Order matters: volume is the upper row, seek the lower one.
        volume_y = dialog.volume_slider.mapTo(
            dialog, dialog.volume_slider.rect().topLeft()).y()
        seek_y = dialog.seek_slider.mapTo(
            dialog, dialog.seek_slider.rect().topLeft()).y()
        assert volume_y < seek_y

        # Only the two captions and two readouts -- no hint labels.
        labels = [l.text() for l in audio.findChildren(QLabel)]
        assert len(labels) == 4, f"unexpected labels: {labels}"
    finally:
        dialog.close()
