"""Locate the one official ModGen localisation registry in a candidate."""
from pathlib import Path
import re


def authored_build_name(root):
    root = Path(root).resolve()
    folder = root / 'Gen/NDF/Localisation'
    modern = [path.parent for path in folder.glob('*/DicoDef.txn')]
    if modern:
        if len(modern) != 1 or not re.fullmatch(r'WarnoAGF[A-Za-z0-9_]*Build[A-Za-z0-9_]*', modern[0].name):
            raise ValueError('Ambiguous ModGen transaction registry')
        return modern[0].name
    matches = [path for path in folder.glob('*.ndfbin')
               if re.fullmatch(r'WarnoAGF[A-Za-z0-9_]*Build[A-Za-z0-9_]*', path.stem)]
    if len(matches) != 1:
        raise ValueError('Expected exactly one official AGF ModGen localisation registry')
    name = matches[0].stem
    return name


def authored_registry_path(root):
    folder = Path(root).resolve() / 'Gen/NDF/Localisation'
    name = authored_build_name(root)
    current = folder / name / 'DicoDef.txn'
    return current if current.is_file() else folder / (name + '.ndfbin')


def cluster(gen, name):
    base = Path(gen) / 'NDF' / name
    modern = base.with_suffix('.txn')
    return modern if modern.is_file() else base.with_suffix('.ndfbin')
