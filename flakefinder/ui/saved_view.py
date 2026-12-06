"""Browse one saved measurement folder without opening the instrument service."""

from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk

from PIL import Image, ImageTk

from flakefinder.imaging.images import preview_pixels, read_image


IMAGE_TYPES = {'.png', '.tif', '.tiff'}
DOCUMENT_TYPES = {'.json', '.jsonl', '.csv', '.md', '.txt'}
DOCUMENT_LIMIT = 512 * 1024


def files(source):
    """List compatible siblings without scanning other acquisition folders."""
    folder = source if source.is_dir() else source.parent
    entries = []
    for path in folder.iterdir():
        if path.is_dir():
            entries.append((0, path))
        elif path.suffix.lower() in IMAGE_TYPES | DOCUMENT_TYPES and path.is_file():
            entries.append((1 if path.suffix.lower() in IMAGE_TYPES else 2, path))
    return sorted(entries, key=lambda entry: (entry[0], entry[1].name.casefold()))


def preview(path):
    if path.suffix.lower() == '.png':
        # Derived plots can have an alpha channel. Composite them for display.
        with Image.open(path) as png:
            if 'A' in png.getbands() or 'transparency' in png.info:
                overlay = png.convert('RGBA')
                canvas = Image.new('RGBA', overlay.size, 'white')
                canvas.alpha_composite(overlay)
                return canvas.convert('RGB'), f'{png.width} × {png.height} · PNG with transparency'
    pixels = read_image(path)
    height, width = pixels.shape[:2]
    return Image.fromarray(preview_pixels(pixels)), f'{width} × {height} · {pixels.dtype}'


def show(source):
    window = tk.Tk()
    window.title('FlakeFinder · Saved measurements')
    window.geometry('1150x750')
    window.minsize(650, 400)
    folder = tk.StringVar()
    info = tk.StringVar()
    paths = []
    picture = None

    toolbar = ttk.Frame(window, padding=8)
    toolbar.pack(fill='x')
    ttk.Button(toolbar, text='Up', command=lambda: load(Path(folder.get()).parent)).pack(side='left', padx=(0, 6))
    ttk.Button(toolbar, text='Open folder…', command=lambda: browse()).pack(side='left')
    ttk.Button(toolbar, text='Open file…', command=lambda: browse(file=True)).pack(side='left', padx=6)
    ttk.Label(toolbar, textvariable=folder).pack(side='left', padx=8)

    panels = ttk.Panedwindow(window, orient='horizontal')
    panels.pack(fill='both', expand=True, padx=8)
    sidebar = ttk.Frame(panels)
    panels.add(sidebar, weight=1)
    listing = tk.Listbox(sidebar, width=30, exportselection=False)
    list_scroll = ttk.Scrollbar(sidebar, command=listing.yview)
    listing.configure(yscrollcommand=list_scroll.set)
    list_scroll.pack(side='right', fill='y')
    listing.pack(side='left', fill='both', expand=True)
    area = ttk.Frame(panels)
    panels.add(area, weight=4)
    image = tk.Canvas(area, background='#202020', highlightthickness=0, width=1, height=1)
    displayed = image.create_image(0, 0)
    document = ttk.Frame(area)
    body = tk.Text(document, wrap='word', state='disabled')
    doc_scroll = ttk.Scrollbar(document, command=body.yview)
    body.configure(yscrollcommand=doc_scroll.set)
    doc_scroll.pack(side='right', fill='y')
    body.pack(side='left', fill='both', expand=True)
    ttk.Label(window, textvariable=info, padding=8).pack(anchor='w')

    def fit(_=None):
        if picture is not None:
            width, height = image.winfo_width(), image.winfo_height()
            if min(width, height) < 2:
                return
            thumbnail = picture.copy()
            thumbnail.thumbnail((width, height), Image.Resampling.LANCZOS)
            image.photo = ImageTk.PhotoImage(thumbnail, master=window)
            image.coords(displayed, width // 2, height // 2)
            image.itemconfigure(displayed, image=image.photo)

    def clear():
        nonlocal picture
        picture = None
        image.itemconfigure(displayed, image='')
        image.photo = None
        image.pack_forget()
        document.pack_forget()

    def select(_=None):
        nonlocal picture
        if not listing.curselection():
            return
        kind, path = paths[listing.curselection()[0]]
        clear()
        if kind == 0:
            info.set(f'{path.name} · double-click or press Enter to open folder')
            return
        try:
            if path.suffix.lower() in IMAGE_TYPES:
                picture, geometry = preview(path)
                info.set(f'{path.name} · {geometry} · display preview')
                image.pack(fill='both', expand=True)
                fit()
            else:
                with path.open('rb') as stream:
                    raw = stream.read(DOCUMENT_LIMIT + 1)
                content = raw[:DOCUMENT_LIMIT].decode('utf-8-sig', errors='replace')
                body.configure(state='normal')
                body.delete('1.0', 'end')
                body.insert('1.0', content)
                body.configure(state='disabled')
                document.pack(fill='both', expand=True)
                info.set(path.name + (' · first 512 KiB' if len(raw) > DOCUMENT_LIMIT else ''))
        except (OSError, ValueError, RuntimeError, Image.DecompressionBombError) as exc:
            info.set(f'Could not display {path.name}. {exc}')

    def load(path):
        path = path.resolve()
        try:
            entries = files(path)
        except OSError as exc:
            info.set(f'Could not read {path}. {exc}')
            return
        paths[:] = entries
        clear()
        folder.set(str(path if path.is_dir() else path.parent))
        listing.delete(0, 'end')
        for kind, item in paths:
            listing.insert('end', item.name + ('/' if kind == 0 else ''))
        index = next((i for i, (kind, item) in enumerate(paths)
                      if item == path or (path.is_dir() and kind == 1)), None)
        if index is None and path.is_dir() and paths:
            index = 0
        if index is not None:
            listing.selection_set(index)
            listing.see(index)
            select()
        else:
            info.set('Choose a folder with TIFF, PNG, JSON, JSONL, CSV, Markdown or text files.')

    def browse(*, file=False):
        dialog = filedialog.askopenfilename if file else filedialog.askdirectory
        selected = dialog(parent=window, initialdir=folder.get() or str(source.parent))
        if selected:
            load(Path(selected))

    def open_selected(_):
        if listing.curselection():
            kind, path = paths[listing.curselection()[0]]
            if kind == 0:
                load(path)

    listing.bind('<<ListboxSelect>>', select)
    listing.bind('<Double-Button-1>', open_selected)
    listing.bind('<Return>', open_selected)
    image.bind('<Configure>', fit)
    load(source)
    window.mainloop()
