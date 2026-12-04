"""Bulk File Renamer: safe, preview-first Tkinter batch renaming utility."""
from __future__ import annotations

import json
import os
import re
import tkinter as tk
import uuid
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

APP_TITLE = "Bulk File Renamer"
LOG_NAME = "rename_history.jsonl"


def split_name(filename: str) -> tuple[str, str]:
    """Keep compound extensions as supplied by pathlib's suffix behavior."""
    suffix = Path(filename).suffix
    return filename[:-len(suffix)] if suffix else filename, suffix


def transform(name: str, index: int, opts: dict) -> str:
    stem, extension = split_name(name)
    if opts['regex']:
        stem = re.sub(opts['find'], opts['replace'], stem) if opts['find'] else stem
    elif opts['find']:
        stem = stem.replace(opts['find'], opts['replace'])
    case = opts['case']
    if case == 'lowercase':
        stem = stem.lower()
    elif case == 'UPPERCASE':
        stem = stem.upper()
    elif case == 'Title Case':
        stem = stem.title()
    if opts['number']:
        number = str(opts['start'] + index * opts['step']).zfill(opts['padding'])
        stem = f"{stem}{opts['separator']}{number}" if stem else number
    return f"{opts['prefix']}{stem}{opts['suffix']}{extension}"


def validate_target(name: str) -> None:
    if not name or name in ('.', '..') or '/' in name or '\\' in name or '\x00' in name:
        raise ValueError(f"Invalid filename: {name!r}")
    if os.name == 'nt':
        if re.search(r'[<>:"|?*\x00-\x1f]', name) or name.endswith((' ', '.')):
            raise ValueError(f"Invalid Windows filename: {name!r}")
        if re.match(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)', name, re.I):
            raise ValueError(f"Reserved Windows filename: {name!r}")


def execute_renames(pairs: list[tuple[Path, Path]]) -> None:
    """Two-phase renaming handles swaps/cycles; best-effort rollback on failure."""
    changes = [(src, dst) for src, dst in pairs if src != dst]
    if not changes:
        return
    sources = {src.name for src, _ in changes}
    targets = [dst.name for _, dst in changes]
    if len(set(os.path.normcase(t) for t in targets)) != len(targets):
        raise ValueError("Multiple files would receive the same name.")
    for src, dst in changes:
        if not src.is_file() or src.is_symlink():
            raise FileNotFoundError(f"Source missing or unsupported: {src}")
        if dst.exists() and dst.name not in sources:
            raise FileExistsError(f"Target already exists: {dst}")
    staged = []
    completed = []
    try:
        for src, dst in changes:
            temp = src.with_name(f".__bulkrename_{uuid.uuid4().hex}.tmp")
            src.rename(temp)
            staged.append((src, temp, dst))
        for src, temp, dst in staged:
            temp.rename(dst)
            completed.append((src, temp, dst))
    except Exception:
        # Undo committed moves first, using temporary names to avoid cycles.
        for src, temp, dst in reversed(completed):
            if dst.exists():
                dst.rename(temp)
        for src, temp, dst in reversed(staged):
            if temp.exists():
                temp.rename(src)
        raise


class BulkRenamer(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry('1100x740')
        self.minsize(850, 600)
        self.folder = tk.StringVar()
        self.prefix = tk.StringVar()
        self.suffix = tk.StringVar()
        self.find = tk.StringVar()
        self.replace = tk.StringVar()
        self.case = tk.StringVar(value='Keep Original')
        self.number = tk.BooleanVar(value=False)
        self.regex = tk.BooleanVar(value=False)
        self.start = tk.StringVar(value='1')
        self.step = tk.StringVar(value='1')
        self.padding = tk.StringVar(value='3')
        self.separator = tk.StringVar(value='_')
        self.filter = tk.StringVar(value='*')
        self.status = tk.StringVar(value='Choose a folder to begin.')
        self.files: list[Path] = []
        self.plan: list[tuple[Path, Path]] = []
        self.undo_pairs: list[tuple[Path, Path]] = []
        self._build()

    def _build(self):
        frame = ttk.Frame(self, padding=14)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text=APP_TITLE, font=('Arial', 20, 'bold')).pack(anchor='w', pady=(0, 10))
        folder_row = ttk.Frame(frame)
        folder_row.pack(fill='x', pady=5)
        ttk.Label(folder_row, text='Folder:').pack(side='left')
        ttk.Entry(folder_row, textvariable=self.folder).pack(side='left', fill='x', expand=True, padx=8)
        ttk.Button(folder_row, text='Browse', command=self.browse).pack(side='left', padx=3)
        ttk.Button(folder_row, text='Load Files', command=self.load_files).pack(side='left')

        settings = ttk.LabelFrame(frame, text='Rename Settings', padding=10)
        settings.pack(fill='x', pady=10)
        for c in range(4):
            settings.columnconfigure(c, weight=1)
        fields = [
            ('Prefix', self.prefix, 0, 0), ('Suffix', self.suffix, 0, 2),
            ('Find', self.find, 1, 0), ('Replace with', self.replace, 1, 2),
            ('Start number', self.start, 2, 0), ('Number padding', self.padding, 2, 2),
            ('Number step', self.step, 3, 0), ('Number separator', self.separator, 3, 2),
        ]
        for label, var, row, col in fields:
            ttk.Label(settings, text=label).grid(row=row, column=col, sticky='w', pady=5)
            ttk.Entry(settings, textvariable=var).grid(row=row, column=col + 1, sticky='ew', padx=(5, 12), pady=5)
        ttk.Checkbutton(settings, text='Add numbering', variable=self.number).grid(row=4, column=0, sticky='w', pady=6)
        ttk.Checkbutton(settings, text='Regex find', variable=self.regex).grid(row=4, column=1, sticky='w')
        ttk.Label(settings, text='Case').grid(row=4, column=2, sticky='w')
        ttk.Combobox(settings, textvariable=self.case, state='readonly', values=['Keep Original', 'lowercase', 'UPPERCASE', 'Title Case']).grid(row=4, column=3, sticky='ew')
        filter_row = ttk.Frame(frame)
        filter_row.pack(fill='x', pady=5)
        ttk.Label(filter_row, text='Extension filter (*, .jpg, .pdf):').pack(side='left')
        ttk.Entry(filter_row, textvariable=self.filter, width=16).pack(side='left', padx=8)
        ttk.Button(filter_row, text='Preview Changes', command=self.preview).pack(side='left', padx=4)
        ttk.Button(filter_row, text='Rename Files', command=self.rename_files).pack(side='left', padx=4)
        ttk.Button(filter_row, text='Undo Last Batch', command=self.undo).pack(side='left', padx=4)

        columns = ('old', 'new', 'result')
        self.table = ttk.Treeview(frame, columns=columns, show='headings', selectmode='extended')
        for key, label in [('old', 'Original Filename'), ('new', 'New Filename'), ('result', 'Status')]:
            self.table.heading(key, text=label)
        self.table.column('old', width=330)
        self.table.column('new', width=330)
        self.table.column('result', width=180)
        table_frame = ttk.Frame(frame)
        table_frame.pack(fill='both', expand=True, pady=8)
        self.table.pack(in_=table_frame, side='left', fill='both', expand=True)
        scrollbar = ttk.Scrollbar(table_frame, orient='vertical', command=self.table.yview)
        scrollbar.pack(side='right', fill='y')
        self.table.configure(yscrollcommand=scrollbar.set)
        ttk.Label(frame, textvariable=self.status).pack(anchor='w', pady=5)
        ttk.Label(frame, text='Tip: Preview first. Extensions are preserved. Only files in the selected folder are renamed.', foreground='#666').pack(anchor='w')

    def browse(self):
        selected = filedialog.askdirectory(title='Choose a folder')
        if selected:
            self.folder.set(selected)
            self.load_files()

    def load_files(self):
        path = Path(self.folder.get()).expanduser()
        if not path.is_dir():
            messagebox.showerror('Invalid folder', 'Please select an existing folder.')
            return
        try:
            ext = self.filter.get().strip().lower()
            if ext not in ('', '*') and not ext.startswith('.'):
                ext = '.' + ext
            self.files = sorted((p for p in path.iterdir() if p.is_file() and not p.is_symlink() and (ext in ('', '*') or p.suffix.lower() == ext)), key=lambda p: p.name.lower())
        except OSError as exc:
            messagebox.showerror('Read error', str(exc))
            return
        self.plan = []
        self.table.delete(*self.table.get_children())
        for p in self.files:
            self.table.insert('', 'end', values=(p.name, '', 'Loaded'))
        self.status.set(f'{len(self.files)} files loaded. Click Preview Changes.')

    def options(self):
        start, step, padding = int(self.start.get()), int(self.step.get()), int(self.padding.get())
        if step < 1 or not 1 <= padding <= 12:
            raise ValueError('Step must be >= 1 and padding must be between 1 and 12.')
        return dict(prefix=self.prefix.get(), suffix=self.suffix.get(), find=self.find.get(), replace=self.replace.get(), case=self.case.get(), number=self.number.get(), regex=self.regex.get(), start=start, step=step, padding=padding, separator=self.separator.get())

    def preview(self):
        if not self.files:
            self.load_files()
        if not self.files:
            return
        try:
            opts = self.options()
            proposed = [(src, src.with_name(transform(src.name, i, opts))) for i, src in enumerate(self.files)]
            for _, dst in proposed:
                validate_target(dst.name)
            changed = [(a, b) for a, b in proposed if a != b]
            keys = [os.path.normcase(dst.name) for _, dst in proposed]
            if len(keys) != len(set(keys)):
                raise ValueError('Two or more files would have the same target filename.')
            source_names = {src.name for src, _ in changed}
            for _, dst in changed:
                if dst.exists() and dst.name not in source_names:
                    raise FileExistsError(f'Existing file would be overwritten: {dst.name}')
            self.plan = proposed
        except (ValueError, re.error, OSError) as exc:
            self.plan = []
            messagebox.showerror('Preview error', str(exc))
            self.status.set('Preview failed. Correct the settings.')
            return
        self.table.delete(*self.table.get_children())
        for src, dst in self.plan:
            self.table.insert('', 'end', values=(src.name, dst.name, 'Unchanged' if src == dst else 'Ready'))
        self.status.set(f'Preview ready: {len(changed)} changes, {len(self.plan) - len(changed)} unchanged.')

    def write_log(self, action, pairs):
        try:
            path = Path.home() / '.bulk_file_renamer' / LOG_NAME
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('a', encoding='utf-8') as f:
                f.write(json.dumps({'time': datetime.now().isoformat(timespec='seconds'), 'action': action, 'changes': [{'from': str(a), 'to': str(b)} for a, b in pairs]}) + '\n')
        except OSError:
            pass  # Log failures must not invalidate a completed rename.

    def rename_files(self):
        if not self.plan:
            messagebox.showinfo('Preview required', 'Click Preview Changes before renaming.')
            return
        changes = [(a, b) for a, b in self.plan if a != b]
        if not changes:
            messagebox.showinfo('No changes', 'All filenames are already unchanged.')
            return
        if not messagebox.askyesno('Confirm rename', f'Rename {len(changes)} files?'):
            return
        try:
            execute_renames(changes)
        except Exception as exc:
            messagebox.showerror('Rename failed', f'{exc}\nNo successful batch was recorded. Check the folder before retrying.')
            self.load_files()
            return
        self.undo_pairs = [(dst, src) for src, dst in changes]
        self.write_log('rename', changes)
        self.load_files()
        self.status.set(f'Successfully renamed {len(changes)} files. Undo is available.')
        messagebox.showinfo('Complete', f'Successfully renamed {len(changes)} files.')

    def undo(self):
        if not self.undo_pairs:
            messagebox.showinfo('Nothing to undo', 'No rename batch is available to undo in this session.')
            return
        if not messagebox.askyesno('Confirm undo', f'Restore {len(self.undo_pairs)} original filenames?'):
            return
        try:
            execute_renames(self.undo_pairs)
        except Exception as exc:
            messagebox.showerror('Undo failed', str(exc))
            return
        self.write_log('undo', self.undo_pairs)
        count = len(self.undo_pairs)
        self.undo_pairs = []
        self.load_files()
        self.status.set(f'Undid {count} renames.')
        messagebox.showinfo('Undo complete', f'Restored {count} filenames.')


if __name__ == '__main__':
    BulkRenamer().mainloop()
