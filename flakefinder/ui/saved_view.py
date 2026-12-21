"""Browse one saved measurement folder without opening the instrument service."""

from contextlib import contextmanager
from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog, font, ttk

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


@contextmanager
def dpi_aware():
    """Set DPI awareness before creating Tk windows on this thread."""
    get_dpi = None
    previous = None
    if sys.platform == 'win32':
        import ctypes

        user32 = ctypes.WinDLL('user32')
        try:
            set_context = user32.SetThreadDpiAwarenessContext
            get_window_dpi = user32.GetDpiForWindow
        except AttributeError:
            pass
        else:
            set_context.argtypes = [ctypes.c_void_p]
            set_context.restype = ctypes.c_void_p
            get_window_dpi.argtypes = [ctypes.c_void_p]
            get_window_dpi.restype = ctypes.c_uint
            per_monitor_v2 = -4
            system_aware = -2
            previous = set_context(per_monitor_v2) or set_context(system_aware)
            get_dpi = get_window_dpi
    try:
        yield get_dpi
    finally:
        if previous is not None:
            set_context(previous)


def show(source):
    with dpi_aware() as get_dpi:
        show_window(source, get_dpi)


def show_window(source, get_dpi):
    window = tk.Tk()
    window.title('FlakeFinder · Saved measurements')
    window.geometry('1150x750')
    window.minsize(650, 400)
    folder = tk.StringVar()
    info = tk.StringVar()
    paths = []
    picture = None
    ui_font = font.nametofont('TkDefaultFont', root=window).copy()
    document_font = font.nametofont('TkFixedFont', root=window).copy()
    text_scale = 100
    rendered_scale = None
    style = ttk.Style(window)
    style.configure('Saved.TButton', font=ui_font)
    style.configure('Saved.TLabel', font=ui_font)

    def update_fonts(event=None):
        nonlocal rendered_scale
        if event is not None and event.widget is not window:
            return
        dpi = (get_dpi(window.winfo_id()) if get_dpi else 0) or window.winfo_fpixels('1i')
        if rendered_scale != (dpi, text_scale):
            ui_font.configure(size=-round(10 * dpi * text_scale / 7200))
            document_font.configure(size=-round(11 * dpi * text_scale / 7200))
            rendered_scale = (dpi, text_scale)

    def resize_text(step=None):
        nonlocal text_scale
        text_scale = 100 if step is None else min(180, max(80, text_scale + step))
        update_fonts()
        return 'break'

    toolbar = ttk.Frame(window, padding=8)
    toolbar.pack(fill='x')
    ttk.Button(toolbar, text='Up', style='Saved.TButton',
               command=lambda: load(Path(folder.get()).parent)).pack(side='left', padx=(0, 6))
    ttk.Button(toolbar, text='Open folder…', style='Saved.TButton', command=lambda: browse()).pack(side='left')
    ttk.Button(toolbar, text='Open file…', style='Saved.TButton', command=lambda: browse(file=True)).pack(side='left', padx=6)
    ttk.Button(toolbar, text='A+', width=4, style='Saved.TButton', command=lambda: resize_text(10)).pack(side='right')
    ttk.Button(toolbar, text='A−', width=4, style='Saved.TButton', command=lambda: resize_text(-10)).pack(side='right')
    ttk.Label(toolbar, text='Text size', style='Saved.TLabel').pack(side='right', padx=6)
    ttk.Entry(window, textvariable=folder, font=ui_font, state='readonly').pack(fill='x', padx=8, pady=(0, 6))

    panels = ttk.Panedwindow(window, orient='horizontal')
    panels.pack(fill='both', expand=True, padx=8)
    sidebar = ttk.Frame(panels)
    panels.add(sidebar, weight=1)
    listing = tk.Listbox(sidebar, width=30, font=ui_font, exportselection=False)
    list_scroll = ttk.Scrollbar(sidebar, command=listing.yview)
    listing.configure(yscrollcommand=list_scroll.set)
    list_scroll.pack(side='right', fill='y')
    listing.pack(side='left', fill='both', expand=True)
    area = ttk.Frame(panels)
    panels.add(area, weight=4)
    image = tk.Canvas(area, background='#202020', highlightthickness=0, width=1, height=1)
    displayed = image.create_image(0, 0)
    document = ttk.Frame(area)
    body = tk.Text(document, wrap='word', state='disabled', font=document_font, padx=10, pady=8)
    doc_scroll = ttk.Scrollbar(document, command=body.yview)
    body.configure(yscrollcommand=doc_scroll.set)
    doc_scroll.pack(side='right', fill='y')
    body.pack(side='left', fill='both', expand=True)
    ttk.Label(window, textvariable=info, padding=8, style='Saved.TLabel').pack(anchor='w')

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
    window.bind('<Configure>', update_fonts)
    window.bind('<Control-plus>', lambda _: resize_text(10))
    window.bind('<Control-equal>', lambda _: resize_text(10))
    window.bind('<Control-minus>', lambda _: resize_text(-10))
    window.bind('<Control-0>', lambda _: resize_text())
    update_fonts()
    load(source)
    window.mainloop()
