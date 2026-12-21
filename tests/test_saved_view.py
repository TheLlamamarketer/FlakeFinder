"""Exercise the saved-data entry point with a real Tk window and offline fixtures."""

import tkinter as tk
from tkinter import font, ttk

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
        listing_font = font.nametofont(listing.cget('font'), root=window)
        document_font = font.nametofont(document.cget('font'), root=window)
        initial_sizes = [abs(f.cget('size')) for f in (listing_font, document_font)]
        buttons = {button.cget('text'): button for button in widgets(window, ttk.Button)}
        buttons['A+'].invoke()
        assert all(abs(f.cget('size')) > before
                   for f, before in zip((listing_font, document_font), initial_sizes, strict=True))
        buttons['A−'].invoke()
        assert [abs(f.cget('size')) for f in (listing_font, document_font)] == initial_sizes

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
