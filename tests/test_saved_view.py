"""Exercise the saved-data entry point with a real Tk window and offline fixtures."""

import tkinter as tk

import numpy as np
import pytest

from flakefinder import cli, runtime
from flakefinder.imaging.images import write_tiff


def test_saved_view_displays_image_and_journal_without_runtime(tmp_path, monkeypatch):
    image = tmp_path / 'frame.tif'
    write_tiff(image, np.full((80, 120), 512, dtype=np.uint16))
    original = image.read_bytes()
    (tmp_path / 'stack.json').write_text('{"accepted": false}', encoding='utf8')
    (tmp_path / 'related').mkdir()
    try:
        window = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')

    def widgets(root, widget_type):
        for child in root.winfo_children():
            if isinstance(child, widget_type):
                yield child
            yield from widgets(child, widget_type)

    def inspect():
        window.update()
        listing, = widgets(window, tk.Listbox)
        canvas, = widgets(window, tk.Canvas)
        assert listing.get(0, 'end') == ('related/', 'frame.tif', 'stack.json')
        assert int(canvas.photo.width()) == 120
        listing.selection_clear(0, 'end')
        listing.selection_set(2)
        listing.event_generate('<<ListboxSelect>>')
        document, = widgets(window, tk.Text)
        assert document.get('1.0', 'end-1c') == '{"accepted": false}'
        assert document.cget('state') == 'disabled'

    def unexpected_runtime():
        pytest.fail('The saved-data viewer accessed the live runtime database')

    monkeypatch.setattr(tk, 'Tk', lambda: window)
    monkeypatch.setattr(window, 'mainloop', inspect)
    monkeypatch.setattr(runtime, 'connection', unexpected_runtime)
    monkeypatch.setenv('FLAKEFINDER_HISTORY', str(tmp_path))
    try:
        assert cli.main(['view', '--saved']) == 0
        assert image.read_bytes() == original
    finally:
        window.destroy()
